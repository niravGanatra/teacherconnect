"""
Export deduplicated, unclaimed, unsuppressed school emails to CSV
for third-party email verification (MillionVerifier, ZeroBounce, NeverBounce).

Usage:
    python manage.py export_school_emails --board IB --output wave1_ib.csv
    python manage.py export_school_emails --board IB,IGCSE --output wave1_ib_igcse.csv
    python manage.py export_school_emails --board ALL --only-unverified --output all_schools.csv
"""
import csv
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db.models import Q

from emails.models import EmailSuppression, EmailVerificationStatus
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
    help = 'Export deduplicated school emails to CSV for email verification.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--board',
            default='IB',
            help='Board filter: IB, IGCSE, ICSE, CBSE, ALL, or comma-separated (e.g. IB,IGCSE). Default: IB',
        )
        parser.add_argument(
            '--output',
            default='',
            help='Output CSV file path. Defaults to school_emails_<board>.csv in current directory.',
        )
        parser.add_argument(
            '--only-unverified',
            action='store_true',
            help='Exclude emails that already have a status in EmailVerificationStatus.',
        )
        parser.add_argument(
            '--custom-domain-only',
            action='store_true',
            help='Export only schools using custom school domains (exclude Gmail/Yahoo/Rediffmail/etc.).',
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=0,
            help='Optional max number of unique emails to export (0 = unlimited).',
        )

    def handle(self, *args, **options):
        board_arg = (options['board'] or 'IB').strip().upper()
        boards = [] if board_arg == 'ALL' else [b.strip() for b in board_arg.split(',') if b.strip()]

        qs = (
            Institution.objects.filter(admins__isnull=True)
            .exclude(official_email__isnull=True)
            .exclude(official_email='')
        )
        if boards:
            qs = qs.filter(sub_type__in=boards)

        qs = qs.order_by('-profile_completion_percentage', 'name')

        suppressed = set(EmailSuppression.objects.values_list('email', flat=True))
        already_checked = set()
        if options['only_unverified']:
            already_checked = set(EmailVerificationStatus.objects.values_list('email', flat=True))

        output_path = options['output'].strip() or f'school_emails_{board_arg.lower().replace(",", "_")}.csv'
        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)

        seen_emails = set()
        exported = 0
        skipped_dup = 0
        skipped_suppressed = 0
        skipped_free = 0

        with output_file.open('w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow([
                'email',
                'institution_id',
                'school_name',
                'board',
                'city',
                'state',
                'poc_name',
                'slug',
                'domain_type',
            ])

            for inst in qs.iterator(chunk_size=1000):
                email = (inst.official_email or '').strip().lower()
                if not email or '@' not in email:
                    continue
                if email in seen_emails:
                    skipped_dup += 1
                    continue
                if email in suppressed or email in already_checked:
                    skipped_suppressed += 1
                    continue

                domain = email.split('@')[-1]
                is_free = domain in FREE_EMAIL_DOMAINS
                if options['custom_domain_only'] and is_free:
                    skipped_free += 1
                    continue

                seen_emails.add(email)
                writer.writerow([
                    email,
                    str(inst.id),
                    inst.brand_name or inst.name,
                    inst.sub_type,
                    inst.city,
                    inst.state,
                    inst.poc_name,
                    inst.slug,
                    'free_webmail' if is_free else 'custom_domain',
                ])
                exported += 1

                if options['limit'] and exported >= options['limit']:
                    break

        self.stdout.write(
            self.style.SUCCESS(
                f'Exported {exported} unique emails to {output_file.resolve()} '
                f'(skipped {skipped_dup} duplicates, {skipped_suppressed} suppressed/checked, {skipped_free} free-webmail).'
            )
        )
