"""
Zero-cost pre-send email hygiene checks:
  1. Strict email syntax check
  2. Common Indian school domain typo detection (e.g., gamil.com, cbsesiksha.in)
  3. Cached live DNS MX record verification (rejects dead/unregistered domains)
"""
import functools
import re
import subprocess

EMAIL_RE = re.compile(r'^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$')

FREE_WEBMAIL_DOMAINS = frozenset({
    'gmail.com',
    'yahoo.com',
    'yahoo.co.in',
    'yahoo.in',
    'rediffmail.com',
    'hotmail.com',
    'outlook.com',
    'live.com',
    'ymail.com',
    'icloud.com',
    'msn.com',
})

# High-frequency typos seen in Indian school directory datasets
KNOWN_TYPO_DOMAINS = frozenset({
    'gamil.com',
    'gmial.com',
    'gmal.com',
    'gnail.com',
    'gmaill.com',
    'gmail.co',
    'gmail.con',
    'gmail.cm',
    'gmail.in',
    'gamil.co.in',
    'yaho.com',
    'yahooo.com',
    'yhoo.com',
    'yahoo.co',
    'yahoo.con',
    'yahoo.co.n',
    'redifmail.com',
    'rediffmal.com',
    'rediffmai.com',
    'rediffmail.co',
    'rediffmail.con',
    'hotmal.com',
    'hotmial.com',
    'outlok.com',
    'cbsesiksha.in',
    'cbseshikha.in',
    'cbceshiksha.in',
})

# Major domains known to always have valid MX (skip redundant DNS calls)
TRUSTED_MX_DOMAINS = FREE_WEBMAIL_DOMAINS | frozenset({'cbseshiksha.in'})


def get_domain_type(email: str) -> str:
    domain = (email or '').strip().lower().split('@')[-1]
    return 'free_webmail' if domain in FREE_WEBMAIL_DOMAINS else 'custom_domain'


@functools.lru_cache(maxsize=4096)
def domain_has_mx(domain: str) -> tuple[bool, str]:
    """
    Verify that `domain` has at least one non-empty MX record via DNS.
    Returns (has_mx, reason). Fails closed on NXDOMAIN / empty MX, fails open only on local dig absence.
    """
    domain = (domain or '').strip().lower().rstrip('.')
    if not domain:
        return False, 'empty_domain'
    if domain in KNOWN_TYPO_DOMAINS:
        return False, f'known_typo_domain:{domain}'
    if domain in TRUSTED_MX_DOMAINS:
        return True, 'trusted_domain'

    try:
        proc = subprocess.run(
            ['dig', '+short', '+time=3', '+tries=2', 'MX', domain],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
        # Reject null MX ("0 .") and empty results
        valid_mx = [ln for ln in lines if not ln.endswith(' .') and ln != '.']
        if valid_mx:
            return True, 'mx_ok'
        return False, f'no_mx_record:{domain}'
    except FileNotFoundError:
        # `dig` not installed (e.g., minimal container) — fallback to syntax/typo check only
        return True, 'dig_unavailable'
    except subprocess.TimeoutExpired:
        return False, f'dns_timeout:{domain}'
    except Exception as exc:
        return False, f'dns_error:{type(exc).__name__}'


def validate_email_hygiene(email: str, check_mx: bool = True) -> tuple[bool, str]:
    """
    Run syntax + typo-domain + (optional) live DNS MX check on an email address.
    Returns (is_valid, reason).
    """
    norm = (email or '').strip().lower()
    if not norm or not EMAIL_RE.match(norm):
        return False, 'invalid_syntax'

    domain = norm.split('@')[-1]
    if domain in KNOWN_TYPO_DOMAINS:
        return False, f'known_typo_domain:{domain}'

    if check_mx:
        ok, reason = domain_has_mx(domain)
        if not ok:
            return False, reason

    return True, 'ok'
