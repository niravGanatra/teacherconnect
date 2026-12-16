"""
Outreach email delivery backends (GoDaddy/Titan SMTP, Amazon SES, Console)
and campaign health / circuit-breaker checks.

Completely isolated from transactional Resend emails (acadworld.com).
"""
import logging
import smtplib
import ssl
from email import policy
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid

from django.conf import settings
from django.template.loader import render_to_string

from .models import OutreachCampaign, OutreachSendLog

logger = logging.getLogger('emails')

MAX_BOUNCE_RATE = 0.03       # Auto-pause above 3.0% bounce rate (AWS warning starts at 5%)
MAX_COMPLAINT_RATE = 0.0008  # Auto-pause above 0.08% complaint rate (AWS warning starts at 0.1%)
MIN_SENDS_FOR_CIRCUIT_BREAKER = 20


def build_mime_message(
    *,
    subject: str,
    from_email: str,
    reply_to: str,
    to_email: str,
    html_body: str,
    text_body: str,
    one_click_unsub_url: str,
    unsubscribe_mailto: str = '',
    plain_only: bool = False,
):
    """
    Build an RFC-compliant email with RFC 8058 one-click List-Unsubscribe headers.
    When plain_only=True, builds a pure text/plain message (best Gmail Primary inbox placement).
    """
    msg_id = make_msgid(domain='joinacadworld.com')

    if plain_only or not html_body:
        msg = MIMEText(text_body, 'plain', 'utf-8')
    else:
        msg = MIMEMultipart('alternative')
        # Plain-text first, HTML second (RFC 2046)
        msg.attach(MIMEText(text_body, 'plain', 'utf-8'))
        msg.attach(MIMEText(html_body, 'html', 'utf-8'))

    msg['Subject'] = subject
    msg['From'] = from_email
    msg['To'] = to_email
    msg['Reply-To'] = reply_to
    msg['Date'] = formatdate(localtime=True)
    msg['Message-ID'] = msg_id
    msg['Auto-Submitted'] = 'no'

    unsub_entries = []
    if one_click_unsub_url:
        unsub_entries.append(f'<{one_click_unsub_url}>')
    if unsubscribe_mailto:
        unsub_entries.append(f'<mailto:{unsubscribe_mailto}?subject=Unsubscribe>')
    if unsub_entries:
        msg['List-Unsubscribe'] = ', '.join(unsub_entries)
        if one_click_unsub_url:
            msg['List-Unsubscribe-Post'] = 'List-Unsubscribe=One-Click'

    return msg, msg_id


def render_school_claim_email(context: dict, subject_template: str, variant: str = 'html') -> tuple[str, str, str]:
    """
    Render (subject, text_body, html_body) for a school claim email.
    variant='plain' renders a short Primary-inbox text/plain email (html_body='').
    variant='html' renders the mobile-first HTML card + text fallback.
    """
    if variant == 'plain':
        subject = f"{context['school_name']} on {context['platform_name']}"
        text_body = render_to_string('emails/school_claim_plain.txt', context)
        return subject, text_body, ''

    subject = subject_template.format(
        school_name=context['school_name'],
        platform_name=context['platform_name'],
    )
    html_body = render_to_string('emails/school_claim_outreach.html', context)
    text_body = render_to_string('emails/school_claim_outreach.txt', context)
    return subject, text_body, html_body


def send_via_titan_smtp(msg: MIMEMultipart, from_addr: str, to_email: str) -> str:
    """
    Send one MIME message through GoDaddy Professional Email (Titan) SMTP.
    Default host: smtpout.secureserver.net (port 465 SSL or 587 STARTTLS).
    """
    host = getattr(settings, 'TITAN_SMTP_HOST', 'smtpout.secureserver.net')
    port = int(getattr(settings, 'TITAN_SMTP_PORT', 465))
    use_ssl = getattr(settings, 'TITAN_SMTP_USE_SSL', True)
    username = getattr(settings, 'TITAN_SMTP_USER', '')
    password = getattr(settings, 'TITAN_SMTP_PASSWORD', '')

    if not username or not password:
        raise ValueError(
            'TITAN_SMTP_USER and TITAN_SMTP_PASSWORD must be set in backend/.env to send via Titan SMTP.'
        )

    raw_bytes = msg.as_bytes(policy=policy.SMTP)
    try:
        import certifi
        ssl_ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ssl_ctx = ssl.create_default_context()

    if use_ssl or port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=30, context=ssl_ctx) as server:
            server.login(username, password)
            server.sendmail(from_addr, [to_email], raw_bytes)
    else:
        with smtplib.SMTP(host, port, timeout=30) as server:
            server.ehlo()
            server.starttls(context=ssl_ctx)
            server.ehlo()
            server.login(username, password)
            server.sendmail(from_addr, [to_email], raw_bytes)

    return msg['Message-ID']


def send_via_amazon_ses(msg: MIMEMultipart, from_addr: str, to_email: str) -> str:
    """
    Send one MIME message through Amazon SES (ap-south-1 Mumbai) using boto3
    send_raw_email with the configured ConfigurationSetName.
    """
    import boto3

    region = getattr(settings, 'AWS_SES_REGION', 'ap-south-1')
    access_key = getattr(settings, 'AWS_SES_ACCESS_KEY_ID', '')
    secret_key = getattr(settings, 'AWS_SES_SECRET_ACCESS_KEY', '')
    config_set = getattr(settings, 'AWS_SES_CONFIGURATION_SET', 'acadworld-outreach')

    client_kwargs = {'region_name': region}
    if access_key and secret_key:
        client_kwargs['aws_access_key_id'] = access_key
        client_kwargs['aws_secret_access_key'] = secret_key

    client = boto3.client('ses', **client_kwargs)
    send_kwargs = {
        'Source': from_addr,
        'Destinations': [to_email],
        'RawMessage': {'Data': msg.as_bytes(policy=policy.SMTP)},
    }
    if config_set:
        send_kwargs['ConfigurationSetName'] = config_set

    response = client.send_raw_email(**send_kwargs)
    return response.get('MessageId', msg['Message-ID'])


def check_campaign_health(campaign: OutreachCampaign) -> tuple[bool, str]:
    """
    Safety circuit breaker: evaluates bounce & complaint rates for a campaign.
    Automatically pauses the campaign if thresholds are breached.
    Returns (is_healthy, reason).
    """
    if campaign.is_paused:
        return False, campaign.pause_reason or 'Campaign is paused.'

    logs = campaign.logs.exclude(status='FAILED')
    total = logs.count()
    if total < MIN_SENDS_FOR_CIRCUIT_BREAKER:
        return True, ''

    bounces = logs.filter(status='BOUNCED').count()
    complaints = logs.filter(status='COMPLAINED').count()

    bounce_rate = bounces / total
    complaint_rate = complaints / total

    if bounce_rate > MAX_BOUNCE_RATE:
        reason = f'Auto-paused: bounce rate {bounce_rate:.2%} exceeded {MAX_BOUNCE_RATE:.1%} ({bounces}/{total}).'
        campaign.is_paused = True
        campaign.pause_reason = reason
        campaign.save(update_fields=['is_paused', 'pause_reason', 'updated_at'])
        return False, reason

    if complaint_rate > MAX_COMPLAINT_RATE:
        reason = f'Auto-paused: complaint rate {complaint_rate:.3%} exceeded {MAX_COMPLAINT_RATE:.2%} ({complaints}/{total}).'
        campaign.is_paused = True
        campaign.pause_reason = reason
        campaign.save(update_fields=['is_paused', 'pause_reason', 'updated_at'])
        return False, reason

    return True, ''
