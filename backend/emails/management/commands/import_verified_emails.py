"""
Import third-party email verification results (MillionVerifier, ZeroBounce,
NeverBounce, Debounce, or generic email,status CSV) into EmailVerificationStatus.

Invalid & disposable addresses are automatically added to EmailSuppression
so they can never be emailed.

Usage:
    python manage.py import_verified_emails verified_wave1.csv --provider millionverifier
"""
import csv
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from emails.models import EmailSuppression, EmailVerificationStatus

EMAIL_COL_CANDIDATES = ('email', 'email_address', 'official_email', 'address')
STATUS_COL_CANDIDATES = ('result', 'status', 'zb_status', 'verification_status', 'quality', 'resultcode')

VALID_VALUES = {'ok', 'valid', 'deliverable', 'good', 'safe', '1'}
INVALID_VALUES = {'invalid', 'undeliverable', 'bad', 'bounce', 'bounced', 'spamtrap', 'abuse', 'do_not_mail', '6'}
CATCH_ALL_VALUES = {'catch_all', 'catch-all', 'catchall', 'accept_all', 'accept-all', 'risky', '2'}
DISPOSABLE_VALUES = {'disposable', 'temporary', '5'}


def _normalize_status(raw: str) -> str:
    val = (raw or '').strip().lower().replace(' ', '_')
    if val in VALID_VALUES:
        return 'VALID'
    if val in DISPOSABLE_VALUES:
        return 'DISPOSABLE'
    if val in INVALID_VALUES:
        return 'INVALID'
    if val in CATCH_ALL_VALUES:
        return 'CATCH_ALL'
    return 'UNKNOWN'


class Command(BaseCommand):
    help = 'Import third-party email verification CSV into EmailVerificationStatus and auto-suppress invalid emails.'

    def add_arguments(self, parser):
        parser.add_argument('csv_path', help='Path to the verified CSV file.')
        parser.add_argument(
            '--provider',
            default='verifier_csv',
            help='Verification provider name (e.g., millionverifier, zerobounce, neverbounce).',
        )
        parser.add_argument(
            '--email-col',
            default='',
            help='Optional explicit CSV column name for email.',
        )
        parser.add_argument(
            '--status-col',
            default='',
            help='Optional explicit CSV column name for verification status.',
        )

    def handle(self, *args, **options):
        csv_file = Path(options['csv_path'])
        if not csv_file.exists():
            raise CommandError(f'File not found: {csv_file}')

        provider = options['provider'].strip() or 'verifier_csv'

        with csv_file.open('r', encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                raise CommandError('CSV file has no header row.')

            lower_map = {col.strip().lower(): col for col in reader.fieldnames}

            email_col = options['email_col'].strip() or next(
                (lower_map[c] for c in EMAIL_COL_CANDIDATES if c in lower_map), None
            )
            status_col = options['status_col'].strip() or next(
                (lower_map[c] for c in STATUS_COL_CANDIDATES if c in lower_map), None
            )

            if not email_col or not status_col:
                raise CommandError(
                    f'Could not detect email/status columns in {reader.fieldnames}. '
                    f'Pass --email-col and --status-col explicitly.'
                )

            counts = {'VALID': 0, 'INVALID': 0, 'CATCH_ALL': 0, 'DISPOSABLE': 0, 'UNKNOWN': 0}

            for row in reader:
                email = (row.get(email_col) or '').strip().lower()
                if not email or '@' not in email:
                    continue
                norm = _normalize_status(row.get(status_col))
                counts[norm] = counts.get(norm, 0) + 1

                EmailVerificationStatus.objects.update_or_create(
                    email=email,
                    defaults={'status': norm, 'provider': provider},
                )

                if norm in ('INVALID', 'DISPOSABLE'):
                    EmailSuppression.objects.update_or_create(
                        email=email,
                        defaults={
                            'reason': 'INVALID',
                            'source': f'verifier:{provider}',
                            'details': f'Marked {norm} by {provider}',
                        },
                    )

        self.stdout.write(
            self.style.SUCCESS(
                f'Imported verification results from {csv_file.name}: '
                f'VALID={counts["VALID"]}, INVALID={counts["INVALID"]} (auto-suppressed), '
                f'DISPOSABLE={counts["DISPOSABLE"]} (auto-suppressed), '
                f'CATCH_ALL={counts["CATCH_ALL"]}, UNKNOWN={counts["UNKNOWN"]}.'
            )
        )
