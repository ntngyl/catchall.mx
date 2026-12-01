#!/usr/bin/env python3
"""
CatchAll.mx - webhooks: each email at a domain is POSTed as JSON to a URL.

DNS (TXT on the domain):   catchall-webhook=https://example.com/inbound-mail

Consent: before the first email, the URL gets a one-time challenge and must
answer with it (like Slack's url_verification). That proves whoever runs the
endpoint wants this domain's mail, so nobody can aim a domain at someone
else's server. The same request carries the signing secret, so only the
endpoint ever sees it. Verification lasts 30 days and renews with each
successful delivery.

Every delivery is signed:  X-Catchall-Signature: t=<unix time>,v1=<hex HMAC-SHA256
of "<t>.<raw body>" with the secret>.

Safety: https only, port 443, the host must resolve to public addresses only, and
the connection goes to the address that was checked (no DNS rebinding). Redirects
are not followed. Nothing is stored: on failure the message stays in Postfix's
own queue and is retried there.
"""
import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import secrets
import socket
import ssl
import time
from email import message_from_bytes, policy
from email.utils import getaddresses, parseaddr
from urllib.parse import urlsplit

import redis

r = redis.Redis(decode_responses=True)

KEY_FILE = '/etc/catchall/webhook.key'
VERIFIED_TTL = 30 * 86400
RETRY_VERIFY_AFTER = 300           # a failed challenge is tried again after 5 minutes
TIMEOUT = 15
USER_AGENT = 'catchall.mx-webhook/1 (+https://catchall.mx/docs/webhooks/)'
MAX_RESPONSE = 4096


class WebhookError(Exception):
    pass


# --- URL checks -------------------------------------------------------------

def check_url(url):
    """(host, path) for an acceptable webhook URL; raises WebhookError otherwise."""
    if not url or len(url) > 500:
        raise WebhookError('The webhook URL is missing or too long.')
    p = urlsplit(url)
    if p.scheme != 'https':
        raise WebhookError('The webhook URL must start with https://.')
    if p.username or p.password:
        raise WebhookError('The webhook URL must not contain a user name or password.')
    if p.port not in (None, 443):
        raise WebhookError('The webhook URL must use the standard HTTPS port (443).')
    host = (p.hostname or '').lower()
    if not host or '.' not in host:
        raise WebhookError('The webhook URL needs a full host name.')
    try:
        ipaddress.ip_address(host)
        raise WebhookError('Use a host name in the webhook URL, not an IP address.')
    except ValueError:
        pass
    if host == 'catchall.mx' or host.endswith('.catchall.mx'):
        raise WebhookError('The webhook URL cannot point at catchall.mx.')
    path = (p.path or '/') + (f'?{p.query}' if p.query else '')
    return host, path


def public_address(host):
    """One public IP for host; raises if it has none or any address is private."""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise WebhookError(f'{host} does not resolve.')
    addrs = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise WebhookError(f'{host} resolves to a private or reserved address.')
        addrs.append(str(ip))
    if not addrs:
        raise WebhookError(f'{host} does not resolve.')
    v4 = [a for a in addrs if ':' not in a]
    return (v4 or addrs)[0]


class _PinnedHTTPS(http.client.HTTPSConnection):
    """HTTPS to a fixed, already-checked IP, with SNI and certificate checks for the host name."""
    def __init__(self, host, ip, **kw):
        super().__init__(host, 443, timeout=TIMEOUT, context=ssl.create_default_context(), **kw)
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, 443), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _post(url, body, headers):
    host, path = check_url(url)
    ip = public_address(host)
    conn = _PinnedHTTPS(host, ip)
    try:
        conn.request('POST', path, body=body, headers={
            'Content-Type': 'application/json', 'User-Agent': USER_AGENT, **headers})
        resp = conn.getresponse()
        return resp.status, resp.read(MAX_RESPONSE).decode('utf-8', 'replace')
    except (OSError, http.client.HTTPException, ssl.SSLError) as e:
        raise WebhookError(f'Could not reach {host}: {e.__class__.__name__}.')
    finally:
        conn.close()


# --- secrets and verification ----------------------------------------------

def _master():
    with open(KEY_FILE, 'rb') as f:
        return f.read().strip()


def _id(domain, url):
    return hashlib.sha256(f"{domain.lower()}|{url}".encode()).hexdigest()[:32]


def secret_for(domain, url):
    """Signing secret for (domain, url). Derived, so nothing secret is stored."""
    return 'whsec_' + hmac.new(_master(), f"{domain.lower()}|{url}".encode(), hashlib.sha256).hexdigest()


def is_verified(domain, url):
    return bool(r.exists(f"webhook:ok:{_id(domain, url)}"))


def verify(domain, url):
    """Send the challenge. Returns (ok, message)."""
    try:
        check_url(url)
    except WebhookError as e:
        return False, str(e)
    challenge = secrets.token_urlsafe(24)
    body = json.dumps({'type': 'url_verification', 'domain': domain, 'challenge': challenge,
                       'secret': secret_for(domain, url),
                       'docs': 'https://catchall.mx/docs/webhooks/'}).encode()
    try:
        status, text = _post(url, body, {'X-Catchall-Event': 'url_verification'})
    except WebhookError as e:
        return False, str(e)
    if not 200 <= status < 300:
        return False, f'The endpoint answered HTTP {status}. It must answer 200 with the challenge.'
    if challenge not in text:
        return False, 'The endpoint answered, but without the challenge. Reply with the "challenge" value from the request.'
    r.setex(f"webhook:ok:{_id(domain, url)}", VERIFIED_TTL, int(time.time()))
    r.delete(f"webhook:try:{_id(domain, url)}")
    return True, 'The endpoint answered the challenge. Mail for this domain is posted to it from now on.'


def ensure_verified(domain, url):
    """For the mail path: verified already, or try now (at most every 5 minutes)."""
    if is_verified(domain, url):
        return True
    if not r.set(f"webhook:try:{_id(domain, url)}", 1, nx=True, ex=RETRY_VERIFY_AFTER):
        return False
    ok, _ = verify(domain, url)
    return ok


# --- payload and delivery ---------------------------------------------------

def _addrs(values):
    return [{'name': n, 'address': a} for n, a in getaddresses(values or []) if a]


def build_payload(raw, domain, recipient, envelope_from, delivery_id, auth=None):
    msg = message_from_bytes(raw, policy=policy.default)
    text = html = None
    try:
        part = msg.get_body(preferencelist=('plain',))
        text = part.get_content() if part else None
        part = msg.get_body(preferencelist=('html',))
        html = part.get_content() if part else None
    except Exception:
        pass
    attachments = []
    for part in msg.iter_attachments():
        try:
            data = part.get_payload(decode=True) or b''
        except Exception:
            continue
        attachments.append({'filename': part.get_filename(), 'content_type': part.get_content_type(),
                            'size': len(data), 'content_id': (part.get('Content-ID') or '').strip('<>') or None,
                            'content_base64': base64.b64encode(data).decode()})
    sender_name, sender_addr = parseaddr(str(msg.get('From', '')))
    return {
        'event': 'email.received',
        'id': delivery_id,
        'domain': domain,
        'recipient': recipient,
        'envelope_from': envelope_from,
        'from': {'name': sender_name, 'address': sender_addr},
        'to': _addrs(msg.get_all('To')),
        'cc': _addrs(msg.get_all('Cc')),
        'reply_to': _addrs(msg.get_all('Reply-To')),
        'subject': str(msg.get('Subject', '')),
        'date': str(msg.get('Date', '')),
        'message_id': str(msg.get('Message-ID', '')).strip(),
        'in_reply_to': str(msg.get('In-Reply-To', '')).strip() or None,
        'headers': [[k, str(v)] for k, v in msg.items()],
        'text': text,
        'html': html,
        'attachments': attachments,
        'auth': auth or {},
        'size': len(raw),
        'received_at': int(time.time()),
    }


def sign(secret, ts, body):
    return hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()


def deliver(domain, url, payload):
    """POST one email. Returns (ok, message). The caller defers the mail on failure."""
    body = json.dumps(payload).encode()   # ASCII-escaped, so odd bytes in mail can never break the request
    ts = int(time.time())
    headers = {'X-Catchall-Event': 'email.received', 'X-Catchall-Delivery': payload.get('id', ''),
               'X-Catchall-Signature': f"t={ts},v1={sign(secret_for(domain, url), ts, body)}"}
    try:
        status, _ = _post(url, body, headers)
    except WebhookError as e:
        return False, str(e)
    if 200 <= status < 300:
        r.expire(f"webhook:ok:{_id(domain, url)}", VERIFIED_TTL)
        return True, f'HTTP {status}'
    return False, f'HTTP {status}'
