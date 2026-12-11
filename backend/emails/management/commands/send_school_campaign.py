"""
Phased, throttled school claim outreach campaign sender supporting:
  - console : Safe local preview (default)
  - titan   : GoDaddy Professional Email (Titan) SMTP for Day 1 warm-up (30-50/day)
  - ses     : Amazon SES (ap-south-1 Mumbai) for scaled daily batches

Safety guarantees:
  - Strict --limit cap per run (never blasts all 32,000 schools at once)
  - Refuses to send to unverified emails by default (unless --allow-unverified is explicitly passed)
  - Never emails suppressed addresses (EmailSuppression) or already-claimed schools
  - Unique (campaign, recipient_email) log guarantees zero duplicates across daily runs
  - Automatic circuit breaker pauses campaign if bounce > 3% or complaint > 0.08%
  - RFC 8058 List-Unsubscribe + List-Unsubscribe-Post headers attached to every email

Examples:
  # 1. Inspect campaign stats
  python manage.py send_school_campaign --stats

  # 2. Send 1 test email to YOUR OWN inbox via Titan SMTP
  python manage.py send_school_campaign --provider titan --test-to info@joinacadworld.com

  # 3. Preview next 30 IB schools without sending
  python manage.py send_school_campaign --board IB --limit 30 --dry-run

  # 4. Day 1 warm-up batch (30 verified IB schools via Titan SMTP, ~65s apart)
  python manage.py send_school_campaign --provider titan --board IB --limit 30

  # 5. Scaled daily batch via Amazon SES once Production Access is approved
  python manage.py send_school_campaign --provider ses --board IB,IGCSE --limit 100
"""
import random
import time
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Q
from django.utils import timezone

from emails.models import (
    EmailSuppression,
    EmailVerificationStatus,
    OutreachCampaign,
    OutreachEvent,
    OutreachSendLog,
)
from emails.outreach import (
    build_mime_message,
    check_campaign_health,
    render_school_claim_email,
    send_via_amazon_ses,
    send_via_titan_smtp,
)
from emails.tokens import build_school_claim_context
from institutions.models import Institution

FREE_EMAIL_DOMAINS = (
    'gmail.com',
    'yahoo.com',
    'yahoo.co.in',
    'rediffmail.com',
    'hotmail.com',
    'outlook.com',
    'live.com',
    'ymail.com',
)


class Command(BaseCommand):
    help = 'Send phased, throttled school claim outreach emails via Titan SMTP or Amazon SES.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--provider',
            choices=['console', 'titan', 'ses'],
            default='console',
            help='Delivery provider: console (preview), titan (GoDaddy Titan SMTP), or ses (Amazon SES).',
        )
        parser.add_argument(
            '--campaign',
            default='school-claim-2026',
            help='Campaign slug/name (default: school-claim-2026).',
        )
        parser.add_argument(
            '--board',
            default='IB',
            help='Board filter: IB, IGCSE, ICSE, CBSE, ALL, or comma-separated (e.g. IB,IGCSE). Default: IB',
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=30,
            help='Maximum number of emails to send in this run (default: 30).',
        )
        parser.add_argument(
            '--delay',
            type=float,
            default=None,
            help='Seconds to wait between sends (defaults: 65s for titan, 1.2s for ses, 0s for console).',
        )
        parser.add_argument(
            '--allow-unverified',
            action='store_true',
            help='Allow sending to emails not yet verified as VALID (NOT recommended beyond tiny manual tests).',
        )
        parser.add_argument(
            '--custom-domain-only',
            action='store_true',
            help='Prioritize schools with custom school domains (skip Gmail/Yahoo/Rediffmail).',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='List eligible recipients and sample links without actually sending.',
        )
        parser.add_argument(
            '--test-to',
            default='',
            help='Send 1 real rendered sample email to this test address (does not log to campaign).',
        )
        parser.add_argument(
            '--stats',
            action='store_true',
            help='Print live campaign stats and exit.',
        )

    def _get_or_create_campaign(self, name: str) -> OutreachCampaign:
        campaign, _ = OutreachCampaign.objects.get_or_create(
            name=name,
            defaults={
                'from_email': getattr(settings, 'OUTREACH_FROM_EMAIL', 'AcadWorld Team <info@joinacadworld.com>'),
                'reply_to': getattr(settings, 'OUTREACH_REPLY_TO', 'info@joinacadworld.com'),
            },
        )
        return campaign

    def _print_stats(self, campaign: OutreachCampaign):
        since_24h = timezone.now() - timedelta(hours=24)
        logs = campaign.logs.all()
        sent_qs = logs.exclude(status='FAILED')
        total = sent_qs.count()
        sent_24h = sent_qs.filter(sent_at__gte=since_24h).count()
        delivered = sent_qs.filter(delivered_at__isnull=False).count()
        clicked = sent_qs.filter(first_clicked_at__isnull=False).count()
        claimed = sent_qs.filter(status='CLAIMED').count()
        unsubscribed = sent_qs.filter(status='UNSUBSCRIBED').count()
        bounced = sent_qs.filter(status='BOUNCED').count()
        complained = sent_qs.filter(status='COMPLAINED').count()
        failed = logs.filter(status='FAILED').count()

        verified_valid = EmailVerificationStatus.objects.filter(status='VALID').count()
        suppressed = EmailSuppression.objects.count()

        ctr_pct = (clicked / total * 100) if total else 0.0
        claim_pct = (claimed / total * 100) if total else 0.0
        click_to_claim = (claimed / clicked * 100) if clicked else 0.0
        bounce_pct = (bounced / total * 100) if total else 0.0
        complaint_pct = (complained / total * 100) if total else 0.0
        unsub_pct = (unsubscribed / total * 100) if total else 0.0

        self.stdout.write(self.style.MIGRATE_HEADING(f'=== Campaign Metrics: {campaign.name} ==='))
        self.stdout.write(f'Status             : {"PAUSED (" + campaign.pause_reason + ")" if campaign.is_paused else "ACTIVE"}')
        self.stdout.write(f'From               : {campaign.from_email}')
        self.stdout.write(f'Sent (last 24h)    : {sent_24h}')
        self.stdout.write(f'Total sent         : {total}  (failed: {failed}, SES delivered: {delivered})')
        self.stdout.write(f'Clicked claim page : {clicked}  (CTR: {ctr_pct:.1f}%)')
        self.stdout.write(f'Claimed school     : {claimed}  (overall: {claim_pct:.2f}% | click->claim: {click_to_claim:.1f}%)')
        self.stdout.write(f'Hot drop-offs      : {max(0, clicked - claimed)}  (clicked claim link, not yet submitted)')
        self.stdout.write(f'Unsubscribed       : {unsubscribed}  ({unsub_pct:.2f}%)')
        self.stdout.write(f'Bounced            : {bounced}  ({bounce_pct:.2f}% | pause limit: 3.00%)')
        self.stdout.write(f'Complained         : {complained}  ({complaint_pct:.3f}% | pause limit: 0.080%)')
        self.stdout.write(f'List hygiene       : {verified_valid} VALID verified | {suppressed} globally suppressed')

        by_board = (
            sent_qs.values('board')
            .annotate(
                sent=Count('id'),
                clicked=Count('id', filter=Q(first_clicked_at__isnull=False)),
                claimed=Count('id', filter=Q(status='CLAIMED')),
                bounced=Count('id', filter=Q(status='BOUNCED')),
            )
            .order_by('-sent')
        )
        if by_board:
            self.stdout.write(self.style.MIGRATE_HEADING('\n--- Breakdown by Board ---'))
            self.stdout.write(f'{"Board":<10} {"Sent":>6} {"Clicked":>8} {"CTR":>7} {"Claimed":>8} {"Bounced":>8}')
            for row in by_board:
                b = row['board'] or 'OTHER'
                s = row['sent']
                c = row['clicked']
                ctr = (c / s * 100) if s else 0.0
                self.stdout.write(f'{b:<10} {s:>6} {c:>8} {ctr:>6.1f}% {row["claimed"]:>8} {row["bounced"]:>8}')

    def _dispatch(self, provider: str, msg, from_addr: str, to_email: str) -> str:
        if provider == 'titan':
            return send_via_titan_smtp(msg, from_addr, to_email)
        if provider == 'ses':
            return send_via_amazon_ses(msg, from_addr, to_email)
        # console preview
        self.stdout.write(f'[CONSOLE] To: {to_email} | Subject: {msg["Subject"]}')
        return msg['Message-ID']

    def _send_test(self, campaign: OutreachCampaign, provider: str, test_to: str, boards: list[str]):
        qs = Institution.objects.exclude(official_email='').order_by('-profile_completion_percentage')
        if boards:
            qs = qs.filter(sub_type__in=boards)
        sample_inst = qs.first()
        if not sample_inst:
            raise CommandError('No sample institution found in database.')

        context = build_school_claim_context(sample_inst, test_to)
        subject, text_body, html_body = render_school_claim_email(context, campaign.subject_template)
        msg, _ = build_mime_message(
            subject=f'[TEST] {subject}',
            from_email=campaign.from_email,
            reply_to=campaign.reply_to,
            to_email=test_to,
            html_body=html_body,
            text_body=text_body,
            one_click_unsub_url=context['one_click_unsub_url'],
            unsubscribe_mailto=campaign.reply_to,
        )

        self.stdout.write(f'Sample school  : {context["school_name"]} ({sample_inst.sub_type})')
        self.stdout.write(f'Claim URL      : {context["claim_url"]}')
        self.stdout.write(f'Unsubscribe URL: {context["unsubscribe_url"]}')

        msg_id = self._dispatch(provider, msg, campaign.reply_to, test_to)
        self.stdout.write(
            self.style.SUCCESS(f'Test email dispatched via {provider.upper()} to {test_to} (Message-ID: {msg_id})')
        )

    def handle(self, *args, **options):
        campaign = self._get_or_create_campaign(options['campaign'])
        provider = options['provider']
        board_arg = (options['board'] or 'IB').strip().upper()
        boards = [] if board_arg == 'ALL' else [b.strip() for b in board_arg.split(',') if b.strip()]

        if options['stats']:
            self._print_stats(campaign)
            return

        if options['test_to']:
            self._send_test(campaign, provider, options['test_to'].strip().lower(), boards)
            return

        healthy, reason = check_campaign_health(campaign)
        if not healthy:
            raise CommandError(f'Campaign "{campaign.name}" is paused: {reason}')

        limit = max(1, int(options['limit']))
        if provider == 'titan' and limit > 50 and not options['dry_run']:
            raise CommandError(
                'Safety cap: Titan SMTP is intended for warm-up batches of at most 50 emails per run. '
                'Use --limit 50 (or lower) on Titan, or switch to --provider ses once AWS Production Access is approved.'
            )

        delay = options['delay']
        if delay is None:
            delay = 65.0 if provider == 'titan' else (1.2 if provider == 'ses' else 0.0)

        suppressed = set(EmailSuppression.objects.values_list('email', flat=True))
        already_sent = set(
            OutreachSendLog.objects.filter(campaign=campaign).values_list('recipient_email', flat=True)
        )

        valid_emails = None
        if not options['allow_unverified']:
            valid_emails = set(
                EmailVerificationStatus.objects.filter(status='VALID').values_list('email', flat=True)
            )
            if not valid_emails:
                raise CommandError(
                    'No VALID verified emails found in EmailVerificationStatus.\n'
                    'Run these 2 steps first so your bounce rate stays under 2%:\n'
                    '  1) python manage.py export_school_emails --board IB --output wave1_ib.csv\n'
                    '  2) Verify wave1_ib.csv (MillionVerifier/ZeroBounce) and import:\n'
                    '     python manage.py import_verified_emails verified_wave1_ib.csv\n'
                    '(Or pass --allow-unverified ONLY for a small manually verified test batch.)'
                )

        qs = (
            Institution.objects.filter(admins__isnull=True)
            .exclude(official_email__isnull=True)
            .exclude(official_email='')
            .order_by('-profile_completion_percentage', 'name')
        )
        if boards:
            qs = qs.filter(sub_type__in=boards)

        candidates = []
        seen_in_batch = set()
        for inst in qs.iterator(chunk_size=1000):
            email = (inst.official_email or '').strip().lower()
            if not email or '@' not in email:
                continue
            if email in seen_in_batch or email in suppressed or email in already_sent:
                continue
            if valid_emails is not None and email not in valid_emails:
                continue
            if options['custom_domain_only'] and email.split('@')[-1] in FREE_EMAIL_DOMAINS:
                continue

            seen_in_batch.add(email)
            candidates.append((inst, email))
            if len(candidates) >= limit:
                break

        if not candidates:
            self.stdout.write(self.style.WARNING('No eligible unsent schools matched your filters.'))
            return

        self.stdout.write(
            self.style.MIGRATE_HEADING(
                f'Campaign="{campaign.name}" | Provider={provider.upper()} | Board={board_arg} | '
                f'Batch={len(candidates)} | Delay={delay}s | DryRun={options["dry_run"]}'
            )
        )

        if options['dry_run']:
            for idx, (inst, email) in enumerate(candidates, 1):
                ctx = build_school_claim_context(inst, email)
                subj = campaign.subject_template.format(
                    school_name=ctx['school_name'], platform_name=ctx['platform_name']
                )
                self.stdout.write(f'{idx:3d}. {email} | {ctx["school_name"]} ({inst.sub_type}) | Subject: {subj}')
                if idx == 1:
                    self.stdout.write(f'     Sample Claim URL      : {ctx["claim_url"]}')
                    self.stdout.write(f'     Sample Unsubscribe URL: {ctx["unsubscribe_url"]}')
            self.stdout.write(self.style.SUCCESS(f'Dry run complete ({len(candidates)} eligible schools).'))
            return

        sent_count = 0
        failed_count = 0

        try:
            for idx, (inst, email) in enumerate(candidates, 1):
                # Re-check circuit breaker before each email
                healthy, reason = check_campaign_health(campaign)
                if not healthy:
                    self.stderr.write(self.style.ERROR(f'Stopping batch: {reason}'))
                    break

                ctx = build_school_claim_context(inst, email)
                subject, text_body, html_body = render_school_claim_email(ctx, campaign.subject_template)
                msg, _ = build_mime_message(
                    subject=subject,
                    from_email=campaign.from_email,
                    reply_to=campaign.reply_to,
                    to_email=email,
                    html_body=html_body,
                    text_body=text_body,
                    one_click_unsub_url=ctx['one_click_unsub_url'],
                    unsubscribe_mailto=campaign.reply_to,
                )

                domain_type = 'free_webmail' if email.split('@')[-1] in FREE_EMAIL_DOMAINS else 'custom_domain'
                try:
                    msg_id = self._dispatch(provider, msg, campaign.reply_to, email)
                    log_obj = OutreachSendLog.objects.create(
                        campaign=campaign,
                        institution=inst,
                        recipient_email=email,
                        board=inst.sub_type or '',
                        email_domain_type=domain_type,
                        provider=provider,
                        message_id=msg_id,
                        status='SENT',
                    )
                    OutreachEvent.objects.create(
                        campaign=campaign,
                        send_log=log_obj,
                        institution=inst,
                        recipient_email=email,
                        event_type='SENT',
                        metadata={'provider': provider, 'board': inst.sub_type or ''},
                    )
                    sent_count += 1
                    self.stdout.write(f'[{idx}/{len(candidates)}] SENT -> {email} ({ctx["school_name"]})')
                except Exception as exc:
                    failed_count += 1
                    log_obj = OutreachSendLog.objects.create(
                        campaign=campaign,
                        institution=inst,
                        recipient_email=email,
                        board=inst.sub_type or '',
                        email_domain_type=domain_type,
                        provider=provider,
                        status='FAILED',
                        error_message=str(exc)[:500],
                    )
                    OutreachEvent.objects.create(
                        campaign=campaign,
                        send_log=log_obj,
                        institution=inst,
                        recipient_email=email,
                        event_type='FAILED',
                        metadata={'provider': provider, 'error': str(exc)[:200]},
                    )
                    self.stderr.write(self.style.ERROR(f'[{idx}/{len(candidates)}] FAILED -> {email}: {exc}'))

                # Throttle between sends (with small random jitter on Titan SMTP)
                if idx < len(candidates) and delay > 0:
                    sleep_s = delay * random.uniform(0.85, 1.15) if provider == 'titan' else delay
                    time.sleep(sleep_s)
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING('\nInterrupted by user — all sent emails are safely logged.'))

        self.stdout.write(
            self.style.SUCCESS(
                f'Batch complete: sent={sent_count}, failed={failed_count}, provider={provider.upper()}.'
            )
        )
