#!/usr/bin/env python3
"""
CatchAll.mx - instance settings.

The defaults are those of the public service at catchall.mx. A self-hosted instance
sets its own in /etc/catchall/catchall.conf (written by install.sh), one KEY=value
per line; environment variables CATCHALL_<KEY> override both (handy for tests).

    SERVICE_DOMAIN  the domain the service sends from: verify@, forwarded@, test@<it>
    MAIL_HOST       the host users point their domains' MX record at; also the HELO name
    WEB_URL         where the confirmation links and the API are served (no trailing /)
    NAME            the name shown in emails and on pages
    DKIM_SELECTOR   selector of SERVICE_DOMAIN's own DKIM key (rspamd keeps the key)
"""
import os

CONF_FILE = '/etc/catchall/catchall.conf'

_DEFAULTS = {
    'SERVICE_DOMAIN': 'catchall.mx',
    'MAIL_HOST': 'mail.catchall.mx',
    'WEB_URL': 'https://catchall.mx',
    'NAME': 'catchall.mx',
    'DKIM_SELECTOR': 'rs1',
}


def _load():
    values = dict(_DEFAULTS)
    try:
        with open(CONF_FILE) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, value = (p.strip() for p in line.split('=', 1))
                if key in values and value:
                    values[key] = value.strip('"\'')
    except OSError:
        pass
    for key in values:
        env = os.environ.get(f'CATCHALL_{key}')
        if env:
            values[key] = env
    values['SERVICE_DOMAIN'] = values['SERVICE_DOMAIN'].lower()
    values['MAIL_HOST'] = values['MAIL_HOST'].lower()
    values['WEB_URL'] = values['WEB_URL'].rstrip('/')
    return values


_v = _load()
SERVICE_DOMAIN = _v['SERVICE_DOMAIN']
MAIL_HOST = _v['MAIL_HOST']
WEB_URL = _v['WEB_URL']
NAME = _v['NAME']
DKIM_SELECTOR = _v['DKIM_SELECTOR']
DKIM_KEY = f'/var/lib/rspamd/dkim/{SERVICE_DOMAIN}.{DKIM_SELECTOR}.key'

FORWARD_FROM = f'forwarded@{SERVICE_DOMAIN}'    # From of rewritten forwards
VERIFY_FROM = f'verify@{SERVICE_DOMAIN}'        # confirmation emails
TEST_FROM = f'test@{SERVICE_DOMAIN}'            # "Send me a test"


def is_ours(host):
    """True for the service's own domain, the mail host, and anything under them."""
    host = (host or '').lower().rstrip('.')
    return any(host == d or host.endswith('.' + d) for d in (SERVICE_DOMAIN, MAIL_HOST))
