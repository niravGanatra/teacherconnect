"""
Public API views for school page claiming, 1-click unsubscribe (RFC 8058),
and Amazon SES SNS bounce/complaint webhooks.
"""
import json
import logging
import re

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.signing import BadSignature, SignatureExpired
from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import UserType
from accounts.serializers import UserSerializer
from accounts.views import set_auth_cookies
from institutions.models import Institution
from profiles.models import InstitutionProfile

from .models import EmailSuppression, OutreachCampaign, OutreachSendLog
from .outreach import check_campaign_health
from .tokens import (
    BOARD_DISPLAY_LABELS,
    verify_claim_token,
    verify_unsubscribe_token,
)

logger = logging.getLogger('emails')
User = get_user_model()


def _unique_username_from_email(email: str) -> str:
    base = re.sub(r'[^a-zA-Z0-9_]', '_', email.split('@')[0])[:24] or 'school'
    candidate = base
    counter = 1
    while User.objects.filter(username=candidate).exists():
        candidate = f'{base}_{counter}'
        counter += 1
    return candidate


class SchoolClaimView(APIView):
    """
    GET  /api/emails/claim/<token>/  -> Preview school details & claim eligibility
    POST /api/emails/claim/<token>/  -> Claim admin ownership & sign in
    """

    permission_classes = [AllowAny]

    def _resolve(self, token: str):
        try:
            institution_id, email, slug = verify_claim_token(token)
        except SignatureExpired:
            return None, None, Response(
                {'error': 'This claim link has expired. Reply to our email and we will send a fresh link.'},
                status=status.HTTP_410_GONE,
            )
        except BadSignature:
            return None, None, Response(
                {'error': 'Invalid claim link. Please check the URL from your email.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        institution = Institution.objects.filter(id=institution_id).first()
        if not institution and slug:
            institution = Institution.objects.filter(slug=slug).first()
        if not institution:
            return None, None, Response(
                {'error': 'School profile not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        return institution, email, None

    def get(self, request, token: str):
        institution, email, err = self._resolve(token)
        if err:
            return err

        existing_user = User.objects.filter(email__iexact=email).first()
        already_claimed = institution.admins.exists()
        claimed_by_this_email = bool(
            existing_user and institution.admins.filter(id=existing_user.id).exists()
        )

        return Response({
            'institution': {
                'id': str(institution.id),
                'name': institution.brand_name or institution.name,
                'slug': institution.slug,
                'city': institution.city,
                'state': institution.state,
                'board': institution.sub_type,
                'board_label': BOARD_DISPLAY_LABELS.get((institution.sub_type or '').upper(), institution.sub_type),
                'establishment_year': institution.establishment_year,
                'registration_number': institution.registration_number,
                'website': institution.website,
                'profile_completion_percentage': institution.profile_completion_percentage,
                'status': institution.status,
            },
            'email': email,
            'poc_name': institution.poc_name,
            'account_exists': existing_user is not None,
            'already_claimed': already_claimed,
            'claimed_by_this_email': claimed_by_this_email,
        })

    @transaction.atomic
    def post(self, request, token: str):
        institution, email, err = self._resolve(token)
        if err:
            return err

        password = (request.data.get('password') or '').strip()
        full_name = (request.data.get('full_name') or '').strip()
        designation = (request.data.get('designation') or '').strip()

        if not password:
            return Response(
                {'error': 'Please enter a password.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        existing_user = User.objects.filter(email__iexact=email).first()

        if existing_user:
            # Never overwrite an existing account's password — verify credentials instead
            authed = authenticate(request, username=existing_user.email, password=password)
            if not authed:
                return Response(
                    {
                        'error': 'An account with this email already exists. Please enter your existing AcadWorld password to claim this page.',
                        'code': 'existing_account_password_mismatch',
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user = authed
            if not user.is_verified:
                user.is_verified = True
                user.save(update_fields=['is_verified'])
        else:
            # Validate password strength for new school admin account
            try:
                validate_password(password)
            except DjangoValidationError as exc:
                return Response(
                    {'error': ' '.join(exc.messages)},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            first_name, last_name = '', ''
            if full_name:
                parts = full_name.split(None, 1)
                first_name = parts[0][:150]
                last_name = parts[1][:150] if len(parts) > 1 else ''
            elif institution.poc_name:
                parts = institution.poc_name.strip().split(None, 1)
                first_name = parts[0][:150]
                last_name = parts[1][:150] if len(parts) > 1 else ''

            user = User.objects.create_user(
                username=_unique_username_from_email(email),
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
                user_type=UserType.INSTITUTION,
                is_verified=True,  # Verified via signed link delivered to official directory email
            )

        # Ensure InstitutionProfile exists for the dashboard
        InstitutionProfile.objects.get_or_create(
            user=user,
            defaults={
                'institution_name': (institution.brand_name or institution.name)[:200],
                'institution_type': institution.institution_type or 'SCHOOL',
                'website_url': institution.website or '',
            },
        )

        # Grant admin ownership & mark verified
        institution.admins.add(user)
        update_fields = []
        if institution.status != 'VERIFIED' and institution.status != 'PREMIUM':
            institution.status = 'VERIFIED'
            update_fields.append('status')
        if full_name and not institution.poc_name:
            institution.poc_name = full_name[:100]
            update_fields.append('poc_name')
        if designation:
            institution.poc_designation = designation[:100]
            update_fields.append('poc_designation')
        if update_fields:
            institution.save(update_fields=update_fields)

        # Mark outreach send logs as CLAIMED
        OutreachSendLog.objects.filter(
            institution=institution,
            recipient_email__iexact=email,
        ).update(status='CLAIMED', claimed_at=timezone.now())

        # Issue JWT tokens so the admin lands directly in their dashboard
        refresh = RefreshToken.for_user(user)
        access = refresh.access_token

        response = Response({
            'message': f'You now manage {institution.brand_name or institution.name} on AcadWorld!',
            'access': str(access),
            'refresh': str(refresh),
            'user': UserSerializer(user).data,
            'institution_slug': institution.slug,
        }, status=status.HTTP_200_OK)

        set_auth_cookies(response, access, refresh)
        return response


@method_decorator(csrf_exempt, name='dispatch')
class UnsubscribeView(APIView):
    """
    GET  /api/emails/unsubscribe/?token=...  -> Validate token and return email
    POST /api/emails/unsubscribe/?token=...  -> Suppress email (supports RFC 8058 One-Click)
    """

    permission_classes = [AllowAny]

    def _extract_email(self, request) -> tuple[str | None, str | None]:
        token = (request.query_params.get('token') or request.data.get('token') or '').strip()
        if token:
            try:
                return verify_unsubscribe_token(token), 'signed_token'
            except (BadSignature, SignatureExpired):
                return None, 'invalid_token'

        raw_email = (request.data.get('email') or request.query_params.get('email') or '').strip().lower()
        if raw_email and '@' in raw_email and '.' in raw_email.split('@')[-1]:
            return raw_email, 'direct_email'

        return None, None

    def get(self, request):
        email, mode = self._extract_email(request)
        if mode == 'invalid_token':
            return Response(
                {'error': 'Invalid or expired unsubscribe link. You can still enter your email address below.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not email:
            return Response({'email': '', 'already_unsubscribed': False})

        already = EmailSuppression.objects.filter(email=email).exists()
        return Response({'email': email, 'already_unsubscribed': already})

    def post(self, request):
        email, mode = self._extract_email(request)
        if mode == 'invalid_token':
            return Response(
                {'error': 'Invalid or expired unsubscribe link. Please enter your email address manually.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not email:
            return Response(
                {'error': 'Please provide a valid email address.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        is_one_click = 'List-Unsubscribe' in request.data or 'One-Click' in str(request.body)
        source = 'rfc8058_one_click' if is_one_click else (mode or 'web_unsubscribe')

        EmailSuppression.objects.update_or_create(
            email=email,
            defaults={
                'reason': 'UNSUBSCRIBED',
                'source': source,
                'details': 'Opted out via unsubscribe endpoint',
            },
        )
        OutreachSendLog.objects.filter(
            recipient_email=email,
            status='SENT',
        ).update(status='UNSUBSCRIBED')

        logger.info('Email unsubscribed | email="%s" source="%s"', email, source)
        return Response({
            'message': f'{email} has been unsubscribed and will no longer receive outreach emails from AcadWorld.',
            'email': email,
            'unsubscribed': True,
        })


@method_decorator(csrf_exempt, name='dispatch')
class SesSnsWebhookView(APIView):
    """
    POST /api/emails/ses-webhook/
    Receives Amazon SNS notifications from Amazon SES (Bounces & Complaints),
    adds offending addresses to EmailSuppression, updates OutreachSendLog,
    and triggers the campaign auto-pause circuit breaker if needed.
    """

    permission_classes = [AllowAny]
    throttle_classes = []

    def post(self, request):
        try:
            payload = json.loads(request.body.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return Response({'error': 'Invalid JSON payload'}, status=status.HTTP_400_BAD_REQUEST)

        msg_type = payload.get('Type', '')

        if msg_type == 'SubscriptionConfirmation':
            subscribe_url = payload.get('SubscribeURL', '')
            logger.warning('AWS SNS SubscriptionConfirmation received | SubscribeURL=%s', subscribe_url)
            return Response({'status': 'confirmation_logged', 'subscribe_url_received': bool(subscribe_url)})

        if msg_type != 'Notification':
            return Response({'status': 'ignored', 'type': msg_type})

        try:
            event = json.loads(payload.get('Message', '{}'))
        except ValueError:
            return Response({'status': 'ignored_non_json_message'})

        event_type = (event.get('eventType') or event.get('notificationType') or '').lower()
        mail_meta = event.get('mail') or {}
        message_id = mail_meta.get('messageId', '')

        affected_campaigns = set()

        if event_type == 'bounce':
            bounce = event.get('bounce') or {}
            bounce_type = (bounce.get('bounceType') or '').lower()
            reason = 'BOUNCE_HARD' if bounce_type == 'permanent' else 'BOUNCE_SOFT'
            for rec in bounce.get('bouncedRecipients') or []:
                addr = (rec.get('emailAddress') or '').strip().lower()
                if not addr:
                    continue
                if reason == 'BOUNCE_HARD':
                    EmailSuppression.objects.update_or_create(
                        email=addr,
                        defaults={
                            'reason': reason,
                            'source': 'ses_sns',
                            'details': (rec.get('diagnosticCode') or bounce_type)[:500],
                        },
                    )
                logs = OutreachSendLog.objects.filter(recipient_email=addr)
                if message_id:
                    exact = logs.filter(message_id=message_id)
                    if exact.exists():
                        logs = exact
                for log in logs:
                    log.status = 'BOUNCED'
                    log.error_message = (rec.get('diagnosticCode') or bounce_type)[:500]
                    log.save(update_fields=['status', 'error_message'])
                    affected_campaigns.add(log.campaign_id)

        elif event_type == 'complaint':
            complaint = event.get('complaint') or {}
            feedback = complaint.get('complaintFeedbackType') or 'complaint'
            for rec in complaint.get('complainedRecipients') or []:
                addr = (rec.get('emailAddress') or '').strip().lower()
                if not addr:
                    continue
                EmailSuppression.objects.update_or_create(
                    email=addr,
                    defaults={
                        'reason': 'COMPLAINT',
                        'source': 'ses_sns',
                        'details': feedback[:500],
                    },
                )
                logs = OutreachSendLog.objects.filter(recipient_email=addr)
                if message_id:
                    exact = logs.filter(message_id=message_id)
                    if exact.exists():
                        logs = exact
                for log in logs:
                    log.status = 'COMPLAINED'
                    log.error_message = feedback[:500]
                    log.save(update_fields=['status', 'error_message'])
                    affected_campaigns.add(log.campaign_id)

        # Evaluate circuit breaker for any impacted campaign
        for campaign in OutreachCampaign.objects.filter(id__in=affected_campaigns):
            healthy, reason = check_campaign_health(campaign)
            if not healthy:
                logger.error('Outreach campaign paused by circuit breaker | campaign=%s reason=%s', campaign.name, reason)

        return Response({'status': 'processed', 'event_type': event_type})
