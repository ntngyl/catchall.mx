#!/usr/bin/env python3
"""
Email verification handling - Spam prevention
Uses Accumbamail SMTP for sending verification emails
"""

import secrets
import logging
import hmac
import json
import hashlib
import redis
import time
import smtplib
import dns.resolver
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import email.utils
import settings

logging.basicConfig(
    filename='/var/log/catchall/verification.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

r = redis.Redis(decode_responses=True)

# Mail submission: verification email is submitted to the LOCAL Postfix MTA
# (localhost:25), which queues it and relays to the recipient's MX. The former
# Accumbamail SMTP relay was dropped after its login started failing with
# "535 Authentication failed" (dead credentials; see forwarder.log from
# 2026-11-04 onward). NOTE: final delivery to Gmail destinations depends on the
# box's outbound reverse DNS (IPv6 PTR) being in place.
LOCAL_SMTP_HOST = "localhost"
LOCAL_SMTP_PORT = 10026  # outbound-only listener (master.cf); port 25 routes everything to catchall-pipe
FROM_EMAIL = settings.VERIFY_FROM
FROM_NAME = "CatchAll.mx" if settings.NAME == "catchall.mx" else settings.NAME

# One mailbox gets at most this many confirmation emails a day, across all
# domains, so nobody can flood an inbox by pointing many domains at it.
# A bulk confirmation counts once however many domains it lists.
CONFIRM_PER_MAILBOX_DAY = 5
BULK_MAX_DOMAINS = 50


def _same(a, b):
    return hmac.compare_digest((a or '').encode(), (b or '').encode())


def confirm_quota(target):
    """Count one confirmation email to target. False when today's allowance is used up."""
    from routing import mailbox_hash
    key = f"confirm-cap:{mailbox_hash(target)}:{time.strftime('%Y-%m-%d')}"
    n = r.incr(key)
    if n == 1:
        r.expire(key, 86400)
    if n > CONFIRM_PER_MAILBOX_DAY:
        logging.info("Confirmation email skipped: daily allowance for the mailbox used up")
        return False
    return True

def trigger_verification(domain, recipient_email, key=None, counted=False):
    """Send verification email and mark it as pending.

    key is the queue/verification name: the bare domain for the default
    destination, domain~<hash> for a routed destination (see routing.py).
    """
    key = key or domain

    # Check if already pending
    if r.exists(f"verify:{key}"):
        logging.info(f"Verification already pending for {key}")
        return False

    if not counted and not confirm_quota(recipient_email):
        return False

    # Generate secure token
    token = secrets.token_urlsafe(32)

    # Get queue count
    queue_count = str(r.llen(f"queue:{key}") or 0)

    # Send verification email FIRST. Only persist the 7-day pending key if the
    # send actually succeeded; otherwise a transient/credential SMTP failure
    # would leave the key in place and block every retry for a day (the key
    # existence check in forward_email.py and above returns early).
    sent = send_verification_email(domain, recipient_email, token, queue_count, key)
    if not sent:
        logging.error(
            f"Verification email send FAILED for {domain}; not setting pending "
            f"key so the next inbound email can retry"
        )
        return False

    # Store verification status with token and recipient
    verify_data = f"pending:{token}:{recipient_email}"
    r.setex(
        f"verify:{key}",
        24 * 3600,  # 24 hours, the same as the queue lifetime
        verify_data
    )

    logging.info(f"Verification triggered for {domain}")
    return True

def request_confirmation(domain, target, default_target):
    """
    Send the confirmation email on request from the website, before any mail
    has arrived. Returns one of: confirmed, declined, recent, limit, sent, failed.
    """
    from routing import has_consent, queue_name, is_blocked

    if r.exists(f"active:{domain}") and has_consent(domain, target, default_target):
        return 'confirmed'
    if is_blocked(domain, target):
        return 'declined'

    qname = queue_name(domain, target, default_target)
    sent_key = f"verify-sent:{qname}"
    if r.exists(sent_key):
        return 'recent'          # one email per destination every 10 minutes
    if not confirm_quota(target):
        return 'limit'

    pending = r.get(f"verify:{qname}") or ''
    parts = pending.split(":", 2)
    if len(parts) == 3 and parts[0] == 'pending' and parts[2].strip().lower() == target.strip().lower():
        # A link is already out: send the same one again rather than invalidating it
        queue_count = str(r.llen(f"queue:{qname}") or 0)
        ok = send_verification_email(domain, target, parts[1], queue_count, qname)
    else:
        r.delete(f"verify:{qname}")
        ok = trigger_verification(domain, target, key=qname, counted=True)

    if ok:
        r.setex(sent_key, 600, "1")
        return 'sent'
    return 'failed'

def send_verification_email(domain, recipient, token, queue_count, key=None):
    """Send verification email via Accumbamail SMTP"""

    key = key or domain
    accept_url = f"{settings.WEB_URL}/verify/{key}?token={token}&action=accept"
    block_url = f"{settings.WEB_URL}/verify/{key}?token={token}&action=block"

    # Create email message
    msg = MIMEMultipart('alternative')
    msg['Subject'] = f"Confirm email forwarding from {domain}"
    msg['From'] = f"{FROM_NAME} <{FROM_EMAIL}>"
    msg['To'] = recipient
    msg['Message-ID'] = email.utils.make_msgid(domain=settings.SERVICE_DOMAIN)
    msg['Date'] = email.utils.formatdate(localtime=True)

    # Wording depends on whether mail is already waiting or the owner asked
    # for the confirmation from the website before any mail arrived.
    if str(queue_count) == "0":
        intro_text = (f"The domain {domain} has been set up to forward its email to your address "
                      f"({recipient}), and a confirmation was requested on {settings.NAME}.")
        intro_html = (f"The domain <strong>{domain}</strong> has been set up to forward its email to "
                      f"your address, and a confirmation was requested on {settings.NAME}:")
    else:
        intro_text = (f"Someone sent {queue_count} email(s) to an address at {domain}, which is "
                      f"configured to forward to your email ({recipient}).")
        intro_html = (f"Someone sent <strong>{queue_count}</strong> email(s) to an address at "
                      f"<strong>{domain}</strong>, which is configured to forward to your email:")

    # Plain text version
    text_body = f"""
Hi,

{intro_text}

To prevent spam, please confirm:

ACCEPT: {accept_url}
(Forward these and future emails from {domain})

BLOCK: {block_url}
(Block emails from {domain} - they will NOT be forwarded)

If you don't recognize {domain}, please click BLOCK.

This link expires in 24 hours. Emails waiting for it are deleted after that.

— CatchAll.mx
"""

    # HTML version
    html_body = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px; background-color: #f5f5f5;">
    <div style="background: white; border-radius: 8px; padding: 40px; box-shadow: 0 2px 4px rgba(0,0,0,0.1);">
        <h2 style="color: #333; margin-bottom: 20px;">Confirm Email Forwarding</h2>
        <p style="color: #666; font-size: 16px; line-height: 1.6;">
            {intro_html}
        </p>
        <p style="background: #f5f5f5; padding: 15px; border-left: 4px solid #2196F3; margin: 20px 0;">
            {recipient}
        </p>

        <p style="margin-top: 30px; font-size: 16px; font-weight: bold;">To prevent spam, please choose:</p>

        <div style="text-align: center; margin: 40px 0;">
            <a href="{accept_url}"
               style="background: #4CAF50; color: white; padding: 16px 40px;
                      text-decoration: none; border-radius: 6px; display: inline-block; margin: 10px;
                      font-weight: bold; font-size: 16px;">
                ✓ Accept &amp; Forward
            </a>
            <br><br>
            <a href="{block_url}"
               style="background: #f44336; color: white; padding: 16px 40px;
                      text-decoration: none; border-radius: 6px; display: inline-block; margin: 10px;
                      font-weight: bold; font-size: 16px;">
                ✕ Block {domain}
            </a>
        </div>

        <div style="background: #f9f9f9; padding: 15px; border-radius: 4px; margin: 20px 0;">
            <p style="color: #666; font-size: 14px; margin: 5px 0;">
                <strong>Accept:</strong> Forward these {queue_count} email(s) and all future emails from {domain}
            </p>
            <p style="color: #666; font-size: 14px; margin: 5px 0;">
                <strong>Block:</strong> Reject emails from {domain} - they will NOT be forwarded to you
            </p>
        </div>

        <p style="color: #999; font-size: 12px; margin-top: 30px;">
            If you don't recognize <strong>{domain}</strong>, please click <strong>Block</strong>.
        </p>

        <p style="color: #666; font-size: 12px; margin-top: 20px;">This link expires in 24 hours. Emails waiting for it are deleted after that.</p>
        <hr style="margin-top: 30px; border: none; border-top: 1px solid #ddd;">
        <p style="color: #999; font-size: 11px; text-align: center;">
            CatchAll.mx - Spam-free email forwarding
        </p>
    </div>
</body>
</html>
"""

    msg.attach(MIMEText(text_body, 'plain'))
    msg.attach(MIMEText(html_body, 'html'))

    try:
        logging.info(f"Sending verification to {recipient} via local Postfix")

        # Submit to the local Postfix MTA. 127.0.0.1 is in mynetworks, so the
        # message is accepted without auth/STARTTLS and bypasses postscreen;
        # Postfix then queues it and relays it to the recipient's MX.
        server = smtplib.SMTP(LOCAL_SMTP_HOST, LOCAL_SMTP_PORT, timeout=30)
        server.send_message(msg)
        server.quit()

        logging.info(f"Verification email accepted by local Postfix for {recipient}")
        return True

    except Exception as e:
        logging.error(f"Failed to submit verification email to local Postfix: {str(e)}")
        return False

def verify_domain_token(name, provided_token, action):
    """
    Verify with token and accept/block.
    name is the bare domain (default destination) or domain~<hash> (a routed
    destination). Returns (success, message)
    """
    from routing import load_config, split_queue_name, grant_consent, block

    if name == 'bulk':
        return verify_bulk_token(provided_token, action)
    domain, _ = split_queue_name(name)

    # Get stored verification data
    verify_data = r.get(f"verify:{name}")
    if not verify_data or not verify_data.startswith("pending:"):
        notice = r.get(f"notice:{name}")
        if notice:
            return _handle_notice(name, domain, notice, provided_token, action)
        return False, "This confirmation link has already been used or has expired."

    # Parse: pending:token:recipient_email
    parts = verify_data.split(":", 2)
    if len(parts) != 3:
        return False, "This confirmation link is not valid."

    stored_token = parts[1]
    recipient_email = parts[2]

    # Verify token matches
    if not _same(provided_token, stored_token):
        return False, "This confirmation link is not valid. Use the newest email we sent you."

    # Handle action
    if action == 'block':
        # Block this domain for this recipient
        block(domain, recipient_email)
        r.delete(f"verify:{name}")
        r.delete(f"queue:{name}")

        logging.info(f"Domain {domain} BLOCKED by its destination")
        return True, f"<strong>{domain}</strong> is blocked from forwarding to you."

    elif action == 'accept':
        from queue_manager import flush_queue

        # The address that clicked must still be a destination in the domain's DNS
        cfg = load_config(domain)
        if cfg.lookup_failed:
            return False, "Could not read the domain's DNS records. Please try the link again in a few minutes."
        if recipient_email.strip().lower() not in [t.lower() for t in cfg.targets()]:
            return False, "The domain's DNS no longer forwards to this address."

        # Mark as verified, and record that this destination agreed
        r.delete(f"verify:{name}")
        r.set(f"active:{domain}", int(time.time()))
        grant_consent(domain, recipient_email)

        # Flush the mail that was waiting for this destination
        count = flush_queue(name, recipient_email)

        logging.info(f"Domain {domain} ACCEPTED by its destination, forwarded {count} emails")
        if count:
            return True, f"Mail for <strong>{domain}</strong> is now forwarded to you. The <strong>{count}</strong> message{'s' if count != 1 else ''} that arrived while it was waiting {'have' if count != 1 else 'has'} just been sent on."
        return True, f"Mail for <strong>{domain}</strong> is now forwarded to you."

    else:
        return False, "Invalid action"


# --- notices from the former trusted-mailbox feature -------------------------
# Their Block links (30 days) keep working until they expire.

def _handle_notice(name, domain, notice, provided_token, action):
    parts = notice.split(":", 2)
    if len(parts) != 3 or not _same(provided_token, parts[1]):
        return False, "This link is not valid. Use the newest email we sent you."
    recipient = parts[2]
    if action == 'block':
        from routing import revoke_consent, block
        block(domain, recipient)
        revoke_consent(domain, recipient)
        r.delete(f"notice:{name}")
        logging.info(f"Domain {domain} BLOCKED from a new-domain notice")
        return True, f"<strong>{domain}</strong> is blocked from forwarding to you."
    if action == 'accept':
        return True, f"Mail for <strong>{domain}</strong> is already forwarded to you."
    return False, "Invalid action"


# --- bulk confirmation: many domains, one email, one click -----------------
#
# The owner lists their domains on the website. Every domain whose DNS is
# complete gets grouped by destination mailbox, and each mailbox receives ONE
# email naming exactly those domains. Accept confirms those domains and no
# others; Block blocks them all. The link works once, for 24 hours.

BULK_TTL = 24 * 3600


def _bulk_key(token):
    return "bulk:" + hashlib.sha256(token.encode()).hexdigest()[:32]


def request_bulk_confirmation(domains):
    """Returns a list of {domain, address?, state} with state one of:
    sent, confirmed, declined, recent, limit, not-ready, invalid, failed."""
    from concurrent.futures import ThreadPoolExecutor
    from dns_check import check_domain
    from abuse import is_abuse_blocked
    from routing import queue_name, is_blocked, mailbox_hash, _norm

    names = []
    for d in domains:
        d = (d or '').strip().lower().rstrip('.')
        if d and d not in names:
            names.append(d)
    names = names[:BULK_MAX_DOMAINS]

    with ThreadPoolExecutor(max_workers=8) as pool:
        checks = list(pool.map(lambda d: check_domain(d, is_abuse_blocked=is_abuse_blocked), names))

    results, groups = [], {}
    from dns_check import DOMAIN_RE
    for raw, check in zip(names, checks):
        d = check.get('domain') or raw
        if check.get('error') or '.' not in d or not DOMAIN_RE.fullmatch(d):
            results.append({'domain': raw, 'state': 'invalid'})
            continue
        if check.get('status') != 'ready':
            results.append({'domain': d, 'state': 'not-ready'})
            continue
        default = check['txt_records']['catchall-forward']['value']
        for t in check.get('targets') or []:
            a = t['address']
            if t.get('confirmed'):
                results.append({'domain': d, 'address': a, 'state': 'confirmed'})
            elif is_blocked(d, a) or is_abuse_blocked(d, a):
                results.append({'domain': d, 'address': a, 'state': 'declined'})
            else:
                groups.setdefault(_norm(a), [a, []])[1].append((d, queue_name(d, a, default)))

    for target, items in groups.values():
        sent_key = f"bulk-sent:{mailbox_hash(target)}"
        if r.exists(sent_key):
            state = 'recent'
        elif not confirm_quota(target):
            state = 'limit'
        else:
            token = secrets.token_urlsafe(32)
            r.setex(_bulk_key(token), BULK_TTL, json.dumps({'target': target, 'items': items}))
            if send_bulk_email(target, [d for d, _ in items], token):
                r.setex(sent_key, 600, "1")
                state = 'sent'
            else:
                r.delete(_bulk_key(token))
                state = 'failed'
        results += [{'domain': d, 'address': target, 'state': state} for d, _ in items]
    logging.info(f"Bulk confirmation for {len(names)} domains: "
                 f"{sum(1 for x in results if x['state'] == 'sent')} listed in {len(groups)} email(s)")
    return results


def send_bulk_email(recipient, domains, token):
    from html import escape
    accept_url = f"{settings.WEB_URL}/verify/bulk?token={token}&action=accept"
    block_url = f"{settings.WEB_URL}/verify/bulk?token={token}&action=block"
    n = len(domains)
    label = f"{n} domain{'s' if n != 1 else ''}"

    msg = MIMEMultipart('alternative')
    msg['Subject'] = f"Confirm email forwarding for {label}"
    msg['From'] = f"{FROM_NAME} <{FROM_EMAIL}>"
    msg['To'] = recipient
    msg['Message-ID'] = email.utils.make_msgid(domain=settings.SERVICE_DOMAIN)
    msg['Date'] = email.utils.formatdate(localtime=True)

    listing = "\n".join(f"  - {d}" for d in domains)
    text_body = f"""Hi,

A confirmation was requested on {settings.NAME} for these {label}, which forward
their email to you ({recipient}):

{listing}

ACCEPT ALL: {accept_url}
(Forward mail from exactly these domains. Nothing else is confirmed.)

BLOCK ALL: {block_url}
(None of these domains will forward to you.)

If you don't recognize them, click BLOCK ALL.
This link works once and expires in 24 hours.

— {settings.NAME}
"""
    rows = "".join(f'<li style="font:14px ui-monospace,Menlo,monospace;padding:3px 0">{escape(d)}</li>' for d in domains)
    html_body = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"></head>
<body style="margin:0;padding:24px;background:#f6f6f7;font-family:system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;color:#0a0a0a">
  <div style="max-width:560px;margin:0 auto;background:#fff;border:1px solid #e7e8eb;border-radius:10px;padding:32px">
    <p style="font-size:20px;font-weight:700;margin:0 0 16px">Confirm forwarding for {label}</p>
    <p style="font-size:15px;line-height:1.6;margin:0 0 12px">A confirmation was requested on {settings.NAME} for these domains, which forward their email to <b>{escape(recipient)}</b>:</p>
    <ul style="margin:0 0 24px;padding-left:20px">{rows}</ul>
    <a href="{accept_url}" style="display:inline-block;background:#0f7a3d;color:#fff;text-decoration:none;font-weight:600;padding:12px 22px;border-radius:8px;margin:0 8px 8px 0">Accept all {n}</a>
    <a href="{block_url}" style="display:inline-block;background:#fff;color:#c4281c;text-decoration:none;font-weight:600;padding:11px 21px;border-radius:8px;border:1px solid #c4281c">Block all</a>
    <p style="font-size:13.5px;line-height:1.6;margin:24px 0 0;color:#5c6068">Accept confirms exactly the domains listed here and nothing else. If you don't recognize them, click Block all.</p>
    <p style="font-size:12.5px;line-height:1.6;margin:12px 0 0;color:#8b9099">The link works once and expires in 24 hours. {settings.NAME}, free email forwarding.</p>
  </div>
</body></html>"""
    msg.attach(MIMEText(text_body, 'plain'))
    msg.attach(MIMEText(html_body, 'html'))
    try:
        server = smtplib.SMTP(LOCAL_SMTP_HOST, LOCAL_SMTP_PORT, timeout=30)
        server.send_message(msg)
        server.quit()
        logging.info(f"Bulk confirmation email accepted by local Postfix ({n} domains)")
        return True
    except Exception as e:
        logging.error(f"Failed to submit bulk confirmation email: {e}")
        return False


def verify_bulk_token(token, action):
    """Accept or block every domain listed in one bulk confirmation email."""
    from html import escape
    from routing import load_config, grant_consent, block
    from queue_manager import flush_queue

    key = _bulk_key(token or '')
    raw = r.get(key)
    if not raw:
        return False, "This confirmation link has already been used or has expired."
    data = json.loads(raw)
    target, items = data['target'], data['items']

    if action == 'block':
        r.delete(key)
        for d, q in items:
            block(d, target)
            r.delete(f"verify:{q}", f"queue:{q}")
        logging.info(f"Bulk confirmation: {len(items)} domains BLOCKED by their destination")
        return True, f"<strong>{len(items)}</strong> domain{'s are' if len(items) != 1 else ' is'} blocked from forwarding to you."
    if action != 'accept':
        return False, "Invalid action"

    r.delete(key)
    ok, skipped, flushed = [], [], 0
    for d, q in items:
        cfg = load_config(d)
        if cfg.lookup_failed or target.strip().lower() not in [t.lower() for t in cfg.targets()]:
            skipped.append(d)
            continue
        r.delete(f"verify:{q}")
        r.set(f"active:{d}", int(time.time()))
        grant_consent(d, target)
        try:
            flushed += flush_queue(q, target) or 0
        except Exception as e:
            logging.error(f"Flush after bulk confirmation failed for {d}: {e}")
        ok.append(d)
    logging.info(f"Bulk confirmation: {len(ok)} domains ACCEPTED, {len(skipped)} skipped, {flushed} waiting emails sent")
    msg = (f"Mail for <strong>{len(ok)}</strong> domain{'s' if len(ok) != 1 else ''} is now forwarded to you: "
           + ", ".join(f"<strong>{escape(d)}</strong>" for d in ok) + ".")
    if flushed:
        msg += f" {flushed} message{'s' if flushed != 1 else ''} that were waiting have just been sent on."
    if skipped:
        msg += (" Not confirmed, because their DNS no longer forwards to you or could not be read: "
                + ", ".join(escape(d) for d in skipped) + ".")
    return bool(ok), msg
