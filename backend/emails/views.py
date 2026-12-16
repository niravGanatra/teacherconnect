"""
Public API views for school page claiming, 1-click unsubscribe (RFC 8058),
Amazon SES SNS webhooks (delivery/bounce/complaint), and Super Admin
outreach campaign analytics.
"""
import json
import logging
import re
from datetime import timedelta

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.signing import BadSignature, SignatureExpired
from django.db import transaction
from django.db.models import Count, F, Q
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt

from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import UserType
from accounts.permissions import IsAdminUser
from accounts.serializers import UserSerializer
from accounts.views import set_auth_cookies
from institutions.models import Institution
from profiles.models import InstitutionProfile

from .models import (
    EmailSuppression,
    EmailVerificationStatus,
    OutreachCampaign,
    OutreachEvent,
    OutreachSendLog,
)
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


def _pct(num: int, denom: int, digits: int = 2) -> float:
    return round((num / denom) * 100.0, digits) if denom else 0.0


class SchoolClaimView(APIView):
    """
    GET  /api/emails/claim/<token>/  -> Preview school details & record first-party click metric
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

        # Record first-party click metric (zero spam-filter penalty)
        now = timezone.now()
        matching_logs = OutreachSendLog.objects.filter(
            institution=institution,
            recipient_email__iexact=email,
        ).order_by('-sent_at')
        latest_log = matching_logs.first()
        if latest_log:
            update_kwargs = {
                'last_clicked_at': now,
                'click_count': F('click_count') + 1,
            }
            if latest_log.first_clicked_at is None:
                update_kwargs['first_clicked_at'] = now
            OutreachSendLog.objects.filter(pk=latest_log.pk).update(**update_kwargs)

        OutreachEvent.objects.create(
            campaign=latest_log.campaign if latest_log else None,
            send_log=latest_log,
            institution=institution,
            recipient_email=email,
            event_type='CLICKED_CLAIM',
            metadata={
                'user_agent': (request.META.get('HTTP_USER_AGENT') or '')[:200],
            },
        )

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
                is_verified=True,
            )

        InstitutionProfile.objects.get_or_create(
            user=user,
            defaults={
                'institution_name': (institution.brand_name or institution.name)[:200],
                'institution_type': institution.institution_type or 'SCHOOL',
                'website_url': institution.website or '',
            },
        )

        institution.admins.add(user)
        update_fields = []
        if institution.status not in ('VERIFIED', 'PREMIUM'):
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

        now = timezone.now()
        logs_qs = OutreachSendLog.objects.filter(
            institution=institution,
            recipient_email__iexact=email,
        )
        latest_log = logs_qs.order_by('-sent_at').first()
        logs_qs.update(status='CLAIMED', claimed_at=now)

        OutreachEvent.objects.create(
            campaign=latest_log.campaign if latest_log else None,
            send_log=latest_log,
            institution=institution,
            recipient_email=email,
            event_type='CLAIMED',
            metadata={'designation': designation[:100]},
        )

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


class SchoolClaimAssistView(APIView):
    """
    POST /api/emails/claim/<token>/assist/
    Zero-friction alternative for busy principals who don't want to create a password
    immediately: lets them request 1-click assisted activation or delegate to a coordinator.
    """

    permission_classes = [AllowAny]

    def post(self, request, token: str):
        try:
            institution_id, email, slug = verify_claim_token(token)
        except SignatureExpired:
            return Response(
                {'error': 'This claim link has expired. Reply to our email and we will send a fresh link.'},
                status=status.HTTP_410_GONE,
            )
        except BadSignature:
            return Response(
                {'error': 'Invalid claim link.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        institution = Institution.objects.filter(id=institution_id).first()
        if not institution and slug:
            institution = Institution.objects.filter(slug=slug).first()
        if not institution:
            return Response({'error': 'School profile not found.'}, status=status.HTTP_404_NOT_FOUND)

        coordinator_name = (request.data.get('coordinator_name') or '').strip()[:120]
        coordinator_email = (request.data.get('coordinator_email') or '').strip().lower()[:254]
        coordinator_phone = (request.data.get('coordinator_phone') or '').strip()[:30]
        notes = (request.data.get('notes') or '').strip()[:400]

        latest_log = OutreachSendLog.objects.filter(
            institution=institution,
            recipient_email__iexact=email,
        ).order_by('-sent_at').first()

        OutreachEvent.objects.create(
            campaign=latest_log.campaign if latest_log else None,
            send_log=latest_log,
            institution=institution,
            recipient_email=email,
            event_type='ASSIST_REQUESTED',
            metadata={
                'coordinator_name': coordinator_name,
                'coordinator_email': coordinator_email,
                'coordinator_phone': coordinator_phone,
                'notes': notes,
            },
        )

        logger.info(
            'Assisted claim requested | school="%s" email="%s" coordinator="%s"',
            institution.name,
            email,
            coordinator_email or coordinator_name or 'self',
        )
        return Response({
            'message': f'Received! The AcadWorld Team will activate {institution.brand_name or institution.name} and reach out shortly.',
            'requested': True,
        })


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
        now = timezone.now()

        EmailSuppression.objects.update_or_create(
            email=email,
            defaults={
                'reason': 'UNSUBSCRIBED',
                'source': source,
                'details': 'Opted out via unsubscribe endpoint',
            },
        )
        logs_qs = OutreachSendLog.objects.filter(recipient_email=email)
        latest_log = logs_qs.order_by('-sent_at').first()
        logs_qs.filter(status='SENT').update(status='UNSUBSCRIBED', unsubscribed_at=now)

        OutreachEvent.objects.create(
            campaign=latest_log.campaign if latest_log else None,
            send_log=latest_log,
            institution=latest_log.institution if latest_log else None,
            recipient_email=email,
            event_type='UNSUBSCRIBED',
            metadata={'source': source},
        )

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
    Receives Amazon SNS notifications from Amazon SES (Deliveries, Bounces & Complaints),
    updates OutreachSendLog + OutreachEvent, suppresses bounced/complained addresses,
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
        now = timezone.now()

        affected_campaigns = set()

        if event_type == 'delivery':
            delivery = event.get('delivery') or {}
            for raw_addr in delivery.get('recipients') or []:
                addr = (raw_addr or '').strip().lower()
                if not addr:
                    continue
                logs = OutreachSendLog.objects.filter(recipient_email=addr)
                if message_id:
                    exact = logs.filter(message_id=message_id)
                    if exact.exists():
                        logs = exact
                for log in logs:
                    if log.delivered_at is None:
                        log.delivered_at = now
                        log.save(update_fields=['delivered_at'])
                    OutreachEvent.objects.create(
                        campaign=log.campaign,
                        send_log=log,
                        institution=log.institution,
                        recipient_email=addr,
                        event_type='DELIVERED',
                        metadata={'smtp_response': (delivery.get('smtpResponse') or '')[:200]},
                    )

        elif event_type == 'bounce':
            bounce = event.get('bounce') or {}
            bounce_type = (bounce.get('bounceType') or '').lower()
            reason = 'BOUNCE_HARD' if bounce_type == 'permanent' else 'BOUNCE_SOFT'
            for rec in bounce.get('bouncedRecipients') or []:
                addr = (rec.get('emailAddress') or '').strip().lower()
                if not addr:
                    continue
                diag = (rec.get('diagnosticCode') or bounce_type)[:500]
                if reason == 'BOUNCE_HARD':
                    EmailSuppression.objects.update_or_create(
                        email=addr,
                        defaults={
                            'reason': reason,
                            'source': 'ses_sns',
                            'details': diag,
                        },
                    )
                logs = OutreachSendLog.objects.filter(recipient_email=addr)
                if message_id:
                    exact = logs.filter(message_id=message_id)
                    if exact.exists():
                        logs = exact
                for log in logs:
                    log.status = 'BOUNCED'
                    log.bounced_at = now
                    log.error_message = diag
                    log.save(update_fields=['status', 'bounced_at', 'error_message'])
                    affected_campaigns.add(log.campaign_id)
                    OutreachEvent.objects.create(
                        campaign=log.campaign,
                        send_log=log,
                        institution=log.institution,
                        recipient_email=addr,
                        event_type='BOUNCED',
                        metadata={'bounce_type': bounce_type, 'diagnostic': diag[:200]},
                    )

        elif event_type == 'complaint':
            complaint = event.get('complaint') or {}
            feedback = (complaint.get('complaintFeedbackType') or 'complaint')[:500]
            for rec in complaint.get('complainedRecipients') or []:
                addr = (rec.get('emailAddress') or '').strip().lower()
                if not addr:
                    continue
                EmailSuppression.objects.update_or_create(
                    email=addr,
                    defaults={
                        'reason': 'COMPLAINT',
                        'source': 'ses_sns',
                        'details': feedback,
                    },
                )
                logs = OutreachSendLog.objects.filter(recipient_email=addr)
                if message_id:
                    exact = logs.filter(message_id=message_id)
                    if exact.exists():
                        logs = exact
                for log in logs:
                    log.status = 'COMPLAINED'
                    log.complained_at = now
                    log.error_message = feedback
                    log.save(update_fields=['status', 'complained_at', 'error_message'])
                    affected_campaigns.add(log.campaign_id)
                    OutreachEvent.objects.create(
                        campaign=log.campaign,
                        send_log=log,
                        institution=log.institution,
                        recipient_email=addr,
                        event_type='COMPLAINED',
                        metadata={'feedback_type': feedback[:200]},
                    )

        for campaign in OutreachCampaign.objects.filter(id__in=affected_campaigns):
            healthy, reason = check_campaign_health(campaign)
            if not healthy:
                logger.error('Outreach campaign paused by circuit breaker | campaign=%s reason=%s', campaign.name, reason)

        return Response({'status': 'processed', 'event_type': event_type})


class OutreachMetricsView(APIView):
    """
    GET /api/emails/admin/metrics/?campaign=<name>
    Super Admin analytics dashboard API for outreach campaigns:
      - Full funnel (Sent -> Delivered -> Clicked -> Claimed) + conversion rates
      - Deliverability health (bounce/complaint/unsubscribe rates + thresholds)
      - Breakdown by Board (IB, IGCSE, ICSE, CBSE), Domain Type, and Provider
      - Hot leads (schools that clicked their claim link but haven't claimed yet)
      - 14-day daily trend & recent activity feed
    """

    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        campaign_name = (request.query_params.get('campaign') or '').strip()
        campaigns = list(OutreachCampaign.objects.order_by('-created_at'))

        selected = None
        if campaign_name:
            selected = next((c for c in campaigns if c.name == campaign_name), None)
        elif campaigns:
            selected = campaigns[0]

        logs_qs = OutreachSendLog.objects.all()
        events_qs = OutreachEvent.objects.select_related('institution', 'campaign')
        if selected:
            logs_qs = logs_qs.filter(campaign=selected)
            events_qs = events_qs.filter(Q(campaign=selected) | Q(campaign__isnull=True))

        now = timezone.now()
        since_24h = now - timedelta(hours=24)
        since_7d = now - timedelta(days=7)
        since_14d = now - timedelta(days=14)

        sent_qs = logs_qs.exclude(status='FAILED')
        total_sent = sent_qs.count()
        failed_count = logs_qs.filter(status='FAILED').count()
        sent_24h = sent_qs.filter(sent_at__gte=since_24h).count()
        sent_7d = sent_qs.filter(sent_at__gte=since_7d).count()

        delivered_count = sent_qs.filter(delivered_at__isnull=False).count()
        clicked_count = sent_qs.filter(first_clicked_at__isnull=False).count()
        claimed_count = sent_qs.filter(status='CLAIMED').count()
        unsubscribed_count = sent_qs.filter(status='UNSUBSCRIBED').count()
        bounced_count = sent_qs.filter(status='BOUNCED').count()
        complained_count = sent_qs.filter(status='COMPLAINED').count()

        bounce_rate = _pct(bounced_count, total_sent, 2)
        complaint_rate = _pct(complained_count, total_sent, 3)

        if selected and selected.is_paused:
            health_status = 'PAUSED'
        elif bounce_rate >= 3.0 or complaint_rate >= 0.08:
            health_status = 'CRITICAL'
        elif bounce_rate >= 2.0 or complaint_rate >= 0.05:
            health_status = 'WARNING'
        else:
            health_status = 'HEALTHY'

        # Breakdown helper
        def _group_breakdown(field_name: str):
            rows = (
                sent_qs.values(field_name)
                .annotate(
                    sent=Count('id'),
                    clicked=Count('id', filter=Q(first_clicked_at__isnull=False)),
                    claimed=Count('id', filter=Q(status='CLAIMED')),
                    bounced=Count('id', filter=Q(status='BOUNCED')),
                    unsubscribed=Count('id', filter=Q(status='UNSUBSCRIBED')),
                )
                .order_by('-sent')
            )
            result = []
            for r in rows:
                s = r['sent']
                result.append({
                    'key': r[field_name] or 'UNKNOWN',
                    'sent': s,
                    'clicked': r['clicked'],
                    'ctr_pct': _pct(r['clicked'], s, 1),
                    'claimed': r['claimed'],
                    'claim_pct': _pct(r['claimed'], s, 1),
                    'bounced': r['bounced'],
                    'bounce_pct': _pct(r['bounced'], s, 2),
                    'unsubscribed': r['unsubscribed'],
                })
            return result

        # Hot leads: clicked the claim link, not yet claimed or unsubscribed
        hot_leads_qs = (
            sent_qs.filter(first_clicked_at__isnull=False)
            .exclude(status__in=['CLAIMED', 'UNSUBSCRIBED'])
            .select_related('institution')
            .order_by('-last_clicked_at')[:25]
        )
        hot_leads = [
            {
                'email': log.recipient_email,
                'school_name': (log.institution.brand_name or log.institution.name) if log.institution else '',
                'slug': log.institution.slug if log.institution else '',
                'board': log.board or (log.institution.sub_type if log.institution else ''),
                'city': log.institution.city if log.institution else '',
                'state': log.institution.state if log.institution else '',
                'click_count': log.click_count,
                'first_clicked_at': log.first_clicked_at,
                'last_clicked_at': log.last_clicked_at,
                'sent_at': log.sent_at,
            }
            for log in hot_leads_qs
        ]

        # 14-day daily trend
        daily_rows = (
            sent_qs.filter(sent_at__gte=since_14d)
            .annotate(day=TruncDate('sent_at'))
            .values('day')
            .annotate(
                sent=Count('id'),
                clicked=Count('id', filter=Q(first_clicked_at__isnull=False)),
                claimed=Count('id', filter=Q(status='CLAIMED')),
                bounced=Count('id', filter=Q(status='BOUNCED')),
            )
            .order_by('day')
        )
        daily_trend = [
            {
                'date': r['day'].isoformat() if r['day'] else '',
                'sent': r['sent'],
                'clicked': r['clicked'],
                'claimed': r['claimed'],
                'bounced': r['bounced'],
            }
            for r in daily_rows
        ]

        # Verification & Suppression pool summary
        verification_counts = dict(
            EmailVerificationStatus.objects.values_list('status').annotate(c=Count('id'))
        )
        suppression_counts = dict(
            EmailSuppression.objects.values_list('reason').annotate(c=Count('id'))
        )

        # Recent activity feed (includes test clicks so admin can verify live tracking immediately)
        recent_events = [
            {
                'id': str(ev.id),
                'event_type': ev.event_type,
                'recipient_email': ev.recipient_email,
                'school_name': (ev.institution.brand_name or ev.institution.name) if ev.institution else '',
                'board': ev.institution.sub_type if ev.institution else '',
                'campaign': ev.campaign.name if ev.campaign else 'test',
                'metadata': ev.metadata,
                'created_at': ev.created_at,
            }
            for ev in events_qs[:30]
        ]

        return Response({
            'campaigns': [
                {
                    'name': c.name,
                    'from_email': c.from_email,
                    'is_paused': c.is_paused,
                    'pause_reason': c.pause_reason,
                }
                for c in campaigns
            ],
            'selected_campaign': selected.name if selected else None,
            'health': {
                'status': health_status,
                'is_paused': selected.is_paused if selected else False,
                'pause_reason': selected.pause_reason if selected else '',
                'bounce_rate_pct': bounce_rate,
                'bounce_limit_pct': 3.0,
                'complaint_rate_pct': complaint_rate,
                'complaint_limit_pct': 0.08,
            },
            'funnel': {
                'total_sent': total_sent,
                'sent_24h': sent_24h,
                'sent_7d': sent_7d,
                'failed': failed_count,
                'delivered': delivered_count,
                'delivery_rate_pct': _pct(delivered_count, total_sent, 1),
                'clicked': clicked_count,
                'ctr_pct': _pct(clicked_count, total_sent, 1),
                'claimed': claimed_count,
                'claim_rate_pct': _pct(claimed_count, total_sent, 2),
                'click_to_claim_pct': _pct(claimed_count, clicked_count, 1),
                'hot_dropoff_count': max(0, clicked_count - claimed_count),
                'assist_requested': events_qs.filter(event_type='ASSIST_REQUESTED').count(),
                'unsubscribed': unsubscribed_count,
                'unsubscribe_rate_pct': _pct(unsubscribed_count, total_sent, 2),
                'bounced': bounced_count,
                'complained': complained_count,
            },
            'by_board': _group_breakdown('board'),
            'by_domain_type': _group_breakdown('email_domain_type'),
            'by_variant': _group_breakdown('template_variant'),
            'by_provider': _group_breakdown('provider'),
            'hot_leads': hot_leads,
            'daily_trend': daily_trend,
            'list_hygiene': {
                'verified_valid': verification_counts.get('VALID', 0),
                'verified_invalid': verification_counts.get('INVALID', 0),
                'verified_catch_all': verification_counts.get('CATCH_ALL', 0),
                'verified_disposable': verification_counts.get('DISPOSABLE', 0),
                'total_suppressed': EmailSuppression.objects.count(),
                'suppression_by_reason': suppression_counts,
                'remaining_unclaimed_schools': Institution.objects.filter(admins__isnull=True)
                .exclude(official_email='')
                .count(),
            },
            'recent_events': recent_events,
        })
