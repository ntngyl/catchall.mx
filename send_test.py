#!/usr/bin/env python3
"""
CatchAll.mx - "Send me a test": a real email to a made-up address at the user's domain.

The message goes in through Postfix on port 25 (localhost is in mynetworks), so it takes
the same path as outside mail: virtual domain -> catchall-pipe -> forward_email.py ->
the user's inbox. Nothing about it is stored beyond rate-limit counters.
"""
import secrets
import smtplib
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from routing import load_config, resolve
import settings

SMTP_HOST, SMTP_PORT = '127.0.0.1', 25
FROM = settings.TEST_FROM


def pick_address(domain):
    """A made-up address the domain's rules accept. Returns (address, destination) or (None, reason)."""
    cfg = load_config(domain)
    if cfg.lookup_failed or not (cfg.forward or cfg.webhook):
        return None, 'no-config'
    candidates = [f'test-{secrets.token_hex(3)}']
    # With an allow-list, a made-up name is refused: use a listed name that is not a pattern
    candidates += [p for p in cfg.only + [n for n, _ in cfg.routes] if not any(c in p for c in '*?[')]
    for local in candidates:
        action, dest = resolve(cfg, local)
        if action in ('forward', 'webhook'):
            return f'{local}@{domain}', ('your webhook' if action == 'webhook' else dest)
    return None, 'no-address'


def build_message(address, dest):
    msg = EmailMessage()
    msg['From'] = f'{settings.NAME} test <{FROM}>'
    msg['To'] = address
    msg['Subject'] = f'It works: mail to {address} reached you'
    msg['Date'] = formatdate(localtime=False)
    msg['Message-ID'] = make_msgid(domain=settings.SERVICE_DOMAIN)
    msg['Auto-Submitted'] = 'auto-generated'
    msg.set_content(
        f"This test was sent to {address}, an address that was never set up.\n"
        f"It arrived in {dest}, so the catch-all is working.\n\n"
        "Every other address at the domain arrives here the same way.\n\n"
        f"If this landed in spam, mark it as not spam once and add {settings.FORWARD_FROM}\n"
        "to your contacts. That helps the real mail too.\n\n"
        f"You asked for this test on {settings.NAME}. Nothing else was sent, and nothing is kept.\n"
        f"{settings.WEB_URL}/\n"
    )
    return msg


def send_test(domain):
    """Send one test message. Returns {'state': 'sent', 'address', 'to'} or {'state': <reason>}."""
    address, dest = pick_address(domain)
    if not address:
        return {'state': dest}
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
            s.ehlo(settings.MAIL_HOST)
            s.send_message(build_message(address, dest), from_addr=FROM, to_addrs=[address])
    except Exception:
        return {'state': 'failed'}
    return {'state': 'sent', 'address': address, 'to': dest, 'at': int(time.time())}
