"""
Tests for outreach campaign models, signed tokens, /claim, /unsubscribe,
SES SNS webhook + circuit breaker, and rendered templates.
"""
import json
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from emails.models import (
    EmailSuppression,
    EmailVerificationStatus,
    OutreachCampaign,
    OutreachSendLog,
)
from emails.outreach import render_school_claim_email
from emails.tokens import (
    build_school_claim_context,
    generate_claim_token,
    generate_unsubscribe_token,
)
from institutions.models import Institution

User = get_user_model()


class OutreachCampaignFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.school = Institution.objects.create(
            name="St. Xavier's International School",
            slug='st-xaviers-intl-test',
            institution_type='SCHOOL',
            sub_type='IB',
            city='Mumbai',
            state='Maharashtra',
            establishment_year=2004,
            registration_number='IN412',
            website='https://stxaviers.edu.in',
            official_email='admin@stxaviers.edu.in',
            poc_name='Dr. Meera Deshmukh',
            status='PENDING',
        )
        self.campaign = OutreachCampaign.objects.create(
            name='school-claim-test',
            from_email='AcadWorld Team <info@joinacadworld.com>',
            reply_to='info@joinacadworld.com',
        )

    def test_template_has_no_personal_name_and_renders_school_details(self):
        ctx = build_school_claim_context(self.school, self.school.official_email)
        subject, text_body, html_body = render_school_claim_email(ctx, self.campaign.subject_template)

        self.assertIn("St. Xavier's International School", subject)
        self.assertIn('Dear Dr. Meera Deshmukh,', html_body)
        self.assertIn('AcadWorld Team', html_body)
        self.assertIn('AcadWorld Team', text_body)
        self.assertIn('/claim/', html_body)
        self.assertIn('/unsubscribe?token=', html_body)
        # Ensure personal founder name never appears anywhere
        self.assertNotIn('nirav', html_body.lower())
        self.assertNotIn('nirav', text_body.lower())
        self.assertNotIn('ganatra', html_body.lower())
        self.assertNotIn('ganatra', text_body.lower())

    def test_claim_school_get_and_post_creates_verified_admin(self):
        OutreachSendLog.objects.create(
            campaign=self.campaign,
            institution=self.school,
            recipient_email=self.school.official_email,
            provider='titan',
            status='SENT',
        )
        token = generate_claim_token(self.school.id, self.school.official_email)

        # GET preview
        res_get = self.client.get(f'/api/emails/claim/{token}/')
        self.assertEqual(res_get.status_code, 200)
        self.assertEqual(res_get.data['email'], 'admin@stxaviers.edu.in')
        self.assertEqual(res_get.data['institution']['slug'], 'st-xaviers-intl-test')
        self.assertFalse(res_get.data['account_exists'])

        # POST claim
        res_post = self.client.post(
            f'/api/emails/claim/{token}/',
            {
                'password': 'StrongSchoolPassword#2026',
                'full_name': 'Dr. Meera Deshmukh',
                'designation': 'Principal',
            },
            format='json',
        )
        self.assertEqual(res_post.status_code, 200)
        self.assertIn('access', res_post.data)
        self.assertIn('refresh', res_post.data)

        self.school.refresh_from_db()
        self.assertEqual(self.school.status, 'VERIFIED')
        self.assertEqual(self.school.admins.count(), 1)
        admin_user = self.school.admins.first()
        self.assertEqual(admin_user.email, 'admin@stxaviers.edu.in')
        self.assertTrue(admin_user.is_verified)

        log = OutreachSendLog.objects.get(campaign=self.campaign, recipient_email='admin@stxaviers.edu.in')
        self.assertEqual(log.status, 'CLAIMED')
        self.assertIsNotNone(log.claimed_at)

    def test_unsubscribe_token_and_rfc8058_one_click(self):
        token = generate_unsubscribe_token('admin@stxaviers.edu.in')

        res_get = self.client.get(f'/api/emails/unsubscribe/?token={token}')
        self.assertEqual(res_get.status_code, 200)
        self.assertEqual(res_get.data['email'], 'admin@stxaviers.edu.in')
        self.assertFalse(res_get.data['already_unsubscribed'])

        res_post = self.client.post(
            f'/api/emails/unsubscribe/?token={token}',
            data='List-Unsubscribe=One-Click',
            content_type='application/x-www-form-urlencoded',
        )
        self.assertEqual(res_post.status_code, 200)
        self.assertTrue(res_post.data['unsubscribed'])
        supp = EmailSuppression.objects.get(email='admin@stxaviers.edu.in')
        self.assertEqual(supp.reason, 'UNSUBSCRIBED')
        self.assertEqual(supp.source, 'rfc8058_one_click')

    def test_ses_sns_webhook_suppresses_hard_bounce_and_triggers_circuit_breaker(self):
        # Create 20 send logs so circuit breaker activates on >3% bounce
        for i in range(20):
            OutreachSendLog.objects.create(
                campaign=self.campaign,
                recipient_email=f'school{i}@example.org',
                provider='ses',
                message_id=f'ses-msg-{i}',
                status='SENT',
            )

        sns_body = {
            'Type': 'Notification',
            'Message': json.dumps({
                'eventType': 'Bounce',
                'mail': {'messageId': 'ses-msg-0'},
                'bounce': {
                    'bounceType': 'Permanent',
                    'bouncedRecipients': [
                        {'emailAddress': 'school0@example.org', 'diagnosticCode': '550 5.1.1 User unknown'}
                    ],
                },
            }),
        }
        res = self.client.post(
            '/api/emails/ses-webhook/',
            data=json.dumps(sns_body),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(EmailSuppression.objects.filter(email='school0@example.org', reason='BOUNCE_HARD').exists())

        # 1/20 = 5% bounce rate > 3% threshold -> campaign auto-paused
        self.campaign.refresh_from_db()
        self.assertTrue(self.campaign.is_paused)
        self.assertIn('bounce rate', self.campaign.pause_reason)

    def test_export_import_and_dry_run_commands(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            export_csv = Path(tmpdir) / 'ib.csv'
            call_command('export_school_emails', '--board', 'IB', '--output', str(export_csv))
            content = export_csv.read_text(encoding='utf-8')
            self.assertIn('admin@stxaviers.edu.in', content)

            verified_csv = Path(tmpdir) / 'verified.csv'
            verified_csv.write_text(
                'email,result\nadmin@stxaviers.edu.in,ok\ndead@school.org,invalid\n',
                encoding='utf-8',
            )
            call_command('import_verified_emails', str(verified_csv), '--provider', 'millionverifier')

            self.assertTrue(
                EmailVerificationStatus.objects.filter(email='admin@stxaviers.edu.in', status='VALID').exists()
            )
            self.assertTrue(
                EmailSuppression.objects.filter(email='dead@school.org', reason='INVALID').exists()
            )

            # Dry run should succeed cleanly with 1 verified IB school
            call_command(
                'send_school_campaign',
                '--campaign', 'school-claim-test',
                '--board', 'IB',
                '--limit', '10',
                '--dry-run',
            )
