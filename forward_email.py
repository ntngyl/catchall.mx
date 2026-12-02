#!/usr/bin/env python3
"""
CatchAll.mx - Main Email Processor with DKIM Signing
Called by Postfix for each incoming email
"""
import sys
import smtplib
import redis
import time
import dns.resolver
import logging
import os
from spam_detector import should_block_spam, should_quarantine, validate_sender_authenticity
from abuse import is_abuse_blocked
from from_rewrite import prepare_for_forward
from routing import load_config, resolve, has_consent, queue_name, revoke_all_consent, is_blocked as _is_blocked
import settings

# Postfix pipe(8) treats this exit status as a temporary failure: the message
# stays in the Postfix queue and is retried instead of being bounced/lost.
EX_TEMPFAIL = 75

# Outbound SMTP must leave over IPv4: SPF for catchall.mx lists only the IPv4
# address and the IPv6 address has no PTR. Binding to an IPv4 wildcard makes
# smtplib skip the AAAA results and connect over IPv4.
IPV4_ONLY = ('0.0.0.0', 0)

logging.basicConfig(
    filename='/var/log/catchall/forwarder.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

r = redis.Redis(host='localhost', port=6379, decode_responses=True)

def log(message):
    logging.info(message)

def get_forward_address(domain):
    """Get forward address from DNS TXT record"""
    try:
        answers = dns.resolver.resolve(domain, 'TXT')
        for rdata in answers:
            txt = rdata.to_text().strip('"')
            if 'catchall-forward=' in txt:
                return txt.split('catchall-forward=')[1].split()[0]
    except:
        pass
    return None

def get_mx_servers(domain):
    """Get MX servers for a domain, sorted by priority"""
    try:
        answers = dns.resolver.resolve(domain, 'MX')
        return sorted([(r.preference, str(r.exchange).rstrip('.')) for r in answers])
    except:
        return []

def is_blocked(domain, recipient_email):
    """Check if domain is blocked by the recipient (case-insensitive)"""
    return _is_blocked(domain, recipient_email)

def is_verified(domain):
    """Check if domain is verified and not inactive"""
    active_ts = r.get(f"active:{domain}")
    if not active_ts:
        return False

    last_active = int(active_ts)
    inactive_seconds = time.time() - last_active
    inactive_days = inactive_seconds / 86400

    if inactive_days > 30:
        log(f"Domain {domain} inactive for {int(inactive_days)} days, requiring re-verification")
        r.delete(f"active:{domain}")
        revoke_all_consent(domain)
        return False

    return True

def is_dkim_enabled(domain):
    """Check if DKIM is enabled for a domain"""
    return r.exists(f"dkim:{domain}")

def queue_email_and_verify(domain, forward_to, email_content, qname):
    """Hold the email and ask the destination to confirm forwarding"""
    from queue_manager import queue_email
    from verification import trigger_verification

    email_id = queue_email(qname, email_content)
    if not email_id:
        log(f"Failed to queue email for {domain} - queue full, deferring")
        sys.exit(EX_TEMPFAIL)

    log(f"Queued email {email_id} for unconfirmed destination of {domain}")

    if not r.exists(f"verify:{qname}"):
        if trigger_verification(domain, forward_to, key=qname):
            log(f"Triggered verification for {domain}")

    sys.exit(0)

def forward_email_now(domain, forward_to, email_content):
    """Forward email immediately via SMTP with optional DKIM signing"""

    # Keep the From: header DMARC-aligned. When the original sender's DKIM
    # cannot carry alignment, From is rewritten and the message is signed
    # with the domain's own DKIM key if enabled, else as catchall.mx.
    signed_content = prepare_for_forward(email_content, domain)

    dest_domain = forward_to.split('@')[1]
    mx_servers = get_mx_servers(dest_domain)

    if not mx_servers:
        log(f"No MX servers found for {dest_domain} - deferring for retry")
        sys.exit(EX_TEMPFAIL)

    for priority, mx_host in mx_servers:
        try:
            log(f"Connecting to {mx_host} for {dest_domain}")

            server = smtplib.SMTP(mx_host, 25, timeout=30, source_address=IPV4_ONLY)
            server.ehlo(settings.MAIL_HOST)

            try:
                server.starttls()
                server.ehlo(settings.MAIL_HOST)
            except:
                pass

            # Send signed email
            if isinstance(signed_content, bytes):
                server.sendmail(
                    settings.FORWARD_FROM,
                    [forward_to],
                    signed_content
                )
            else:
                server.sendmail(
                    settings.FORWARD_FROM,
                    [forward_to],
                    signed_content.encode('utf-8')
                )
            server.quit()

            log(f"Successfully forwarded to {forward_to} via {mx_host}")

            # Update activity timestamp
            r.set(f"active:{domain}", int(time.time()))

            sys.exit(0)

        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError, smtplib.SMTPSenderRefused) as e:
            code = getattr(e, 'smtp_code', None)
            if code is None and isinstance(e, smtplib.SMTPRecipientsRefused):
                code = min((c for c, _ in e.recipients.values()), default=None)
            if code and 500 <= code < 600:
                # A permanent refusal: retrying for days or bouncing to a possibly
                # forged sender would only make noise. Drop it and log the reason.
                log(f"Destination refused the message permanently ({code}) via {mx_host} - not retrying")
                sys.exit(0)
            log(f"Temporary refusal via {mx_host}: {str(e)}")
            continue
        except Exception as e:
            log(f"Failed to send via {mx_host}: {str(e)}")
            continue

    log(f"Failed to forward to {forward_to} - all MX servers failed, deferring for retry")
    sys.exit(EX_TEMPFAIL)

def deliver_to_webhook(domain, url, recipient, email_content, auth_result):
    """POST the email to the domain's webhook, or defer the whole delivery."""
    import hashlib
    import webhook
    from mail_tester import unsrs
    extra = dict(a.split('=', 1) for a in sys.argv[2:] if '=' in a)
    if not webhook.ensure_verified(domain, url):
        log(f"Webhook for {domain} has not answered its challenge yet - deferring")
        sys.exit(EX_TEMPFAIL)
    raw = email_content.encode('utf-8', 'surrogateescape')
    delivery_id = f"{extra.get('qid', 'x')}-{hashlib.sha256(recipient.lower().encode()).hexdigest()[:8]}"
    auth = {'spf': auth_result.get('spf_reason'), 'dkim': auth_result.get('dkim_reason'),
            'passed': bool(auth_result.get('overall_pass')),
            'suspicious_score': auth_result.get('suspicious_score')}
    payload = webhook.build_payload(raw, domain, recipient, unsrs(extra.get('sender', '')), delivery_id, auth)
    ok, why = webhook.deliver(domain, url, payload)
    if not ok:
        log(f"Webhook delivery for {domain} failed ({why}) - deferring for retry")
        sys.exit(EX_TEMPFAIL)
    log(f"Posted to webhook for {domain} ({why})")


def main():
    if len(sys.argv) < 2:
        log("Error: No recipient specified")
        sys.exit(1)

    recipient = sys.argv[1]
    local, domain = recipient.rsplit('@', 1)
    domain = domain.lower()

    # Email tester: test-<token>@catchall.mx is analysed, never forwarded or stored
    if domain == settings.SERVICE_DOMAIN:
        from mail_tester import token_from_local, handle
        if token_from_local(local):
            extra = dict(a.split('=', 1) for a in sys.argv[2:] if '=' in a)
            raw = sys.stdin.buffer.read()
            state = handle(local, raw, extra.get('sender', ''), extra.get('ip', ''), extra.get('helo', ''))
            log(f"Email tester message: {state}")
            sys.exit(0)

    log(f"Processing email for {domain}")

    # Rules come from the domain's DNS: default forward, per-address routes,
    # blocked addresses and the optional allow-list (see routing.py)
    cfg = load_config(domain)
    if cfg.lookup_failed:
        log(f"DNS lookup failed for {domain} - deferring for retry")
        sys.exit(EX_TEMPFAIL)
    if not cfg.forward and not cfg.webhook:
        log(f"No forward address found for {domain}")
        sys.exit(0)

    action, forward_to = resolve(cfg, local)
    if action == 'reject':
        log(f"Address not accepted by {domain} rules ({forward_to}) - discarding email")
        sys.exit(0)
    # A webhook-only domain, or an address routed to its own webhook: no mailbox.
    # Otherwise the domain webhook (if any) gets a copy before the mail is forwarded.
    webhook_only = action == 'webhook'
    hook_url = forward_to if webhook_only else cfg.webhook
    if webhook_only:
        forward_to = None
        log(f"Webhook delivery for {domain}" + ("" if hook_url == cfg.webhook else " (routed)"))
    else:
        routed = forward_to.lower() != (cfg.forward or '').lower()
        log(f"Forward address: {forward_to}" + (" (routed)" if routed else ""))

    if is_abuse_blocked(domain, forward_to):
        log(f"Domain {domain} / target {forward_to} is on the abuse blocklist - discarding email")
        sys.exit(0)

    if not webhook_only and is_blocked(domain, forward_to):
        log(f"Domain {domain} is BLOCKED by {forward_to} - discarding email")
        sys.exit(0)

    # Read raw bytes: mail is not always valid UTF-8, and a strict decode
    # would crash the forwarder (surrogateescape round-trips every byte).
    email_content = sys.stdin.buffer.read().decode('utf-8', 'surrogateescape')

    # Parse subject for spam detection
    subject = ''
    for line in email_content.split('\n'):
        if line.lower().startswith('subject:'):
            subject = line.split(':', 1)[1].strip()
            break

    # Get spam level from DNS
    spam_level = 'moderate'
    try:
        answers = dns.resolver.resolve(domain, 'TXT')
        for rdata in answers:
            txt = str(rdata).strip('"')
            if txt.startswith('catchall-spam='):
                spam_level = txt.split('=', 1)[1].strip()
                break
    except:
        pass

    # Block obvious spam/phishing
    if should_block_spam(email_content, subject, spam_level):
        log(f"SPAM/PHISHING detected for {domain}, discarding")
        sys.exit(0)

    # Check sender authenticity (SPF + DKIM)
    auth_result = validate_sender_authenticity(email_content)
    if not auth_result['overall_pass']:
        log(f"Sender auth failed for {domain}: SPF={auth_result['spf_reason']}, DKIM={auth_result['dkim_reason']}")
        quarantine, score = should_quarantine(email_content, subject, spam_level)
        auth_result['suspicious_score'] = score
        if quarantine and not webhook_only:   # webhook receivers get the verdict in the payload instead
            log(f"Quarantining email for {domain} (score={score})")
            from quarantine_manager import quarantine_email
            quarantine_email(domain, email_content, reason='sender_auth_fail', score=score, target=forward_to)
            sys.exit(0)

    # Webhook first: if it fails, the whole delivery is retried by Postfix, so
    # mail is never forwarded without also reaching the webhook
    if hook_url:
        deliver_to_webhook(domain, hook_url, recipient, email_content, auth_result)
    if webhook_only:
        sys.exit(0)

    # Forward only to a destination that confirmed it wants this domain's mail
    qname = queue_name(domain, forward_to, cfg.forward)
    if not (is_verified(domain) and has_consent(domain, forward_to, cfg.forward)):
        log(f"Destination for {domain} not confirmed yet - queueing email")
        queue_email_and_verify(domain, forward_to, email_content,
                               queue_name(domain, forward_to, cfg.forward))
    else:
        dkim_status = "with DKIM" if is_dkim_enabled(domain) else "without DKIM"
        log(f"Domain {domain} verified - forwarding immediately {dkim_status}")
        forward_email_now(domain, forward_to, email_content)

if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        # Redis or DNS trouble, a full disk...: let Postfix keep the message and
        # retry, instead of bouncing it (with a traceback) to the sender.
        logging.exception(f"Unexpected error, deferring for retry: {e}")
        sys.exit(EX_TEMPFAIL)
