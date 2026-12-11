"""
Cryptographically signed tokens and template context builders for
school claim and 1-click unsubscribe links.
"""
import re
from urllib.parse import quote
from django.conf import settings
from django.core import signing
from django.core.signing import BadSignature, SignatureExpired

CLAIM_SALT = 'acadworld-school-claim-v1'
UNSUB_SALT = 'acadworld-email-unsub-v1'

CLAIM_MAX_AGE_SECONDS = 30 * 24 * 60 * 60      # 30 days
UNSUB_MAX_AGE_SECONDS = 365 * 24 * 60 * 60     # 1 year

BOARD_DISPLAY_LABELS = {
    'IB': 'IB World School',
    'IGCSE': 'IGCSE School',
    'ICSE': 'ICSE School',
    'CBSE': 'CBSE School',
    'STATE': 'State Board School',
}


def _signing_key():
    """
    Use dedicated CLAIM_SIGNING_KEY if configured so outreach commands run
    from another environment can still produce tokens valid on production;
    otherwise default to Django's SECRET_KEY.
    """
    return getattr(settings, 'CLAIM_SIGNING_KEY', '') or None


def generate_claim_token(institution_id, email: str, slug: str = '') -> str:
    """Sign (institution_id, optional slug, normalized_email) into a clean URL-safe token."""
    payload = {'iid': str(institution_id), 'e': email.strip().lower()}
    if slug:
        payload['s'] = slug
    return signing.dumps(
        payload,
        key=_signing_key(),
        salt=CLAIM_SALT,
        compress=False,
    )


def verify_claim_token(token: str, max_age: int = CLAIM_MAX_AGE_SECONDS) -> tuple[str, str, str]:
    """
    Validate a claim token and return (institution_id, email, slug).
    Raises BadSignature or SignatureExpired on invalid/expired tokens.
    """
    data = signing.loads(token, key=_signing_key(), salt=CLAIM_SALT, max_age=max_age)
    if not isinstance(data, dict) or not data.get('iid') or not data.get('e'):
        raise BadSignature('Malformed claim token payload')
    return str(data['iid']), str(data['e']).strip().lower(), str(data.get('s') or '')


def generate_unsubscribe_token(email: str) -> str:
    """Sign a normalized email address into a clean URL-safe unsubscribe token."""
    return signing.dumps(
        {'e': email.strip().lower()},
        key=_signing_key(),
        salt=UNSUB_SALT,
        compress=False,
    )


def verify_unsubscribe_token(token: str, max_age: int = UNSUB_MAX_AGE_SECONDS) -> str:
    """Validate an unsubscribe token and return the normalized email."""
    data = signing.loads(token, key=_signing_key(), salt=UNSUB_SALT, max_age=max_age)
    if not isinstance(data, dict) or not data.get('e'):
        raise BadSignature('Malformed unsubscribe token payload')
    return str(data['e']).strip().lower()


def _school_initials(name: str) -> str:
    words = [w for w in re.split(r'[^A-Za-z0-9]+', name or '') if w]
    if not words:
        return 'AW'
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def _clean_poc_name(raw_name: str) -> str:
    name = (raw_name or '').strip()
    if not name or name.lower() in ('na', 'n/a', 'none', 'null', '-', 'principal', 'head'):
        return ''
    # Avoid ALL-CAPS shouting from raw directory imports
    if name.isupper() and len(name) > 4:
        name = name.title()
    return name


def build_school_claim_context(institution, recipient_email: str) -> dict:
    """
    Build the full rendering context for school_claim_outreach.{html,txt}.
    Guaranteed never to include any personal founder name.
    """
    site_url = getattr(settings, 'OUTREACH_FRONTEND_URL', settings.FRONTEND_URL).rstrip('/')
    api_base_url = getattr(settings, 'OUTREACH_API_URL', site_url).rstrip('/')
    platform_name = getattr(settings, 'PLATFORM_NAME', 'AcadWorld')

    school_name = (institution.brand_name or institution.name or 'Your School').strip()
    poc_name = _clean_poc_name(institution.poc_name)
    salutation = f'Dear {poc_name},' if poc_name else 'Dear School Leadership Team,'

    claim_token = generate_claim_token(institution.id, recipient_email, slug=institution.slug)
    unsub_token = generate_unsubscribe_token(recipient_email)

    claim_url = f'{site_url}/claim/{quote(claim_token, safe=":-_")}'
    unsubscribe_url = f'{site_url}/unsubscribe?token={quote(unsub_token, safe=":-_")}'
    one_click_unsub_url = f'{api_base_url}/api/emails/unsubscribe/?token={quote(unsub_token, safe=":-_")}'
    support_url = f'{site_url}/support'

    # Location & metadata line
    loc_parts = []
    city_state = ', '.join(p for p in [(institution.city or '').strip(), (institution.state or '').strip()] if p)
    if city_state:
        loc_parts.append(city_state)
    if institution.establishment_year:
        loc_parts.append(f'Est. {institution.establishment_year}')
    if (institution.registration_number or '').strip():
        loc_parts.append(f'Code: {institution.registration_number.strip()}')
    location_line = ' · '.join(loc_parts)

    board_label = BOARD_DISPLAY_LABELS.get(
        (institution.sub_type or '').upper(),
        institution.get_sub_type_display() if institution.sub_type else '',
    )

    pct = institution.profile_completion_percentage or 0
    if pct < 35:
        # Compute realistic baseline readiness from populated directory fields
        score = 35
        if city_state:
            score += 10
        if institution.sub_type:
            score += 10
        if (institution.website or '').strip():
            score += 10
        if (institution.description or '').strip():
            score += 8
        pct = min(score, 78)
    pct = max(25, min(95, int(pct)))

    display_host = site_url.replace('https://', '').replace('http://', '')
    display_url = f'{display_host}/institution/{institution.slug}'
    # Zero-width space breaks Gmail auto-linking of domain names on dark backgrounds
    safe_display_url = display_url.replace('.', '.\u200b')

    return {
        'platform_name': platform_name,
        'site_url': site_url,
        'salutation': salutation,
        'school_name': school_name,
        'school_initials': _school_initials(school_name),
        'display_url': display_url,
        'safe_display_url': safe_display_url,
        'school_url': f'{site_url}/institution/{institution.slug}',
        'location_line': location_line,
        'board_label': board_label,
        'completion_pct': pct,
        'remaining_pct': 100 - pct,
        'has_website': bool((institution.website or '').strip()),
        'claim_url': claim_url,
        'unsubscribe_url': unsubscribe_url,
        'one_click_unsub_url': one_click_unsub_url,
        'support_url': support_url,
        'claim_token': claim_token,
        'unsub_token': unsub_token,
    }
