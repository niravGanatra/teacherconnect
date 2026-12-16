"""
Scan Titan Email (GoDaddy IMAP) inbox for asynchronous bounce/delivery-failure
notifications and sync them into EmailSuppression, OutreachSendLog, and OutreachEvent.

Usage:
    python manage.py sync_titan_bounces
    python manage.py sync_titan_bounces --dry-run
"""
import email
import imaplib
import re
import ssl
from email.header import decode_header

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from emails.models import EmailSuppression, OutreachEvent, OutreachSendLog

BOUNCE_KEYWORDS = (
    'mailer-daemon',
    'mail delivery',
    'delivery status notification',
    'undeliverable',
    'failure notice',
    'returned mail',
    'postmaster',
)

EMAIL_EXTRACT_RE = re.compile(r'[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}')


def _decode_hdr(val: str) -> str:
    if not val:
        return ''
    out = []
    for part, enc in decode_header(val):
        if isinstance(part, bytes):
            out.append(part.decode(enc or 'utf-8', errors='replace'))
        else:
            out.append(str(part))
    return ''.join(out)


class Command(BaseCommand):
    help = 'Scan Titan IMAP inbox for bounce notifications and sync them into the database.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show detected bounces without writing to the database.',
        )

    def handle(self, *args, **options):
        user = getattr(settings, 'TITAN_SMTP_USER', 'info@joinacadworld.com')
        password = getattr(settings, 'TITAN_SMTP_PASSWORD', '')
        if not user or not password:
            raise CommandError('TITAN_SMTP_USER and TITAN_SMTP_PASSWORD must be configured.')

        try:
            import certifi
            ssl_ctx = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            ssl_ctx = ssl.create_default_context()

        imap_host = getattr(settings, 'TITAN_IMAP_HOST', 'imap.secureserver.net')
        mail = imaplib.IMAP4_SSL(imap_host, 993, ssl_context=ssl_ctx)
        mail.login(user, password)

        own_addrs = {
            user.lower(),
            getattr(settings, 'OUTREACH_REPLY_TO', 'info@joinacadworld.com').lower(),
        }
        known_sent = set(OutreachSendLog.objects.values_list('recipient_email', flat=True))

        detected: dict[str, str] = {}

        for folder in ('INBOX', 'Spam'):
            typ, _ = mail.select(folder, readonly=True)
            if typ != 'OK':
                continue
            _, data = mail.search(None, 'ALL')
            for mid in data[0].split():
                _, raw = mail.fetch(mid, '(RFC822)')
                msg = email.message_from_bytes(raw[0][1])
                frm = _decode_hdr(msg.get('From', ''))
                subj = _decode_hdr(msg.get('Subject', ''))
                low = f'{frm} {subj}'.lower()
                if not any(k in low for k in BOUNCE_KEYWORDS):
                    continue

                body_chunks = []
                for part in msg.walk():
                    if part.get_content_type() in ('text/plain', 'message/delivery-status'):
                        pl = part.get_payload(decode=True)
                        if pl:
                            body_chunks.append(pl.decode('utf-8', errors='replace'))
                body_text = '\n'.join(body_chunks)

                # Extract bounced recipient emails that match our sent logs
                candidates = {m.lower() for m in EMAIL_EXTRACT_RE.findall(body_text)}
                candidates -= own_addrs
                matched = [c for c in candidates if c in known_sent]
                for addr in matched:
                    snippet = ' '.join(body_text.split())[:350]
                    detected[addr] = snippet

        mail.logout()

        if not detected:
            self.stdout.write(self.style.SUCCESS('No bounced outreach recipients found in Titan IMAP.'))
            return

        self.stdout.write(f'Found {len(detected)} bounced outreach recipients in Titan IMAP:')
        synced = 0
        now = timezone.now()

        for addr, snippet in sorted(detected.items()):
            self.stdout.write(f'  - {addr}')
            if options['dry_run']:
                continue

            EmailSuppression.objects.update_or_create(
                email=addr,
                defaults={
                    'reason': 'BOUNCE_HARD',
                    'source': 'titan_imap_bounce',
                    'details': snippet,
                },
            )
            logs = OutreachSendLog.objects.filter(recipient_email=addr).exclude(status='BOUNCED')
            for log in logs:
                log.status = 'BOUNCED'
                log.bounced_at = now
                log.error_message = snippet
                log.save(update_fields=['status', 'bounced_at', 'error_message'])
                OutreachEvent.objects.create(
                    campaign=log.campaign,
                    send_log=log,
                    institution=log.institution,
                    recipient_email=addr,
                    event_type='BOUNCED',
                    metadata={'source': 'titan_imap_bounce', 'diagnostic': snippet[:200]},
                )
                synced += 1

        if options['dry_run']:
            self.stdout.write(self.style.WARNING('Dry run — no database writes made.'))
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    f'Synced {len(detected)} suppressed addresses and updated {synced} send log rows to BOUNCED.'
                )
            )
