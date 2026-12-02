#!/usr/bin/env python3
"""
CatchAll.mx - email tester.

A visitor asks for a one-time address (test-<token>@catchall.mx), sends a real
message to it, and sees how SPF, DKIM, DMARC, the sending server and the spam
filter judged it.

Privacy: the message is read once, in memory. Only the verdict is kept, in
Redis, until the address expires 24 hours after it was created. No subject,
body or addresses are stored, only the sender's domain names and IP.
"""
import json
import re
import secrets
import time
import urllib.request
from email import message_from_bytes
from email.utils import parseaddr

import dns.resolver
import dns.reversename
import redis
import settings

r = redis.Redis(decode_responses=True)

TTL = 24 * 3600      # address and report both last 24 hours, so late deliveries still show up
DOMAIN = settings.SERVICE_DOMAIN
TOKEN_RE = re.compile(r'^[a-z2-7]{10}$')
RSPAMD = 'http://127.0.0.1:11333/checkv2'
SPAM_AT, LIKELY_SPAM_AT = 15.0, 6.0      # rspamd's usual reject / add-header scores
MAX_BYTES = 10 * 1024 * 1024


def _key(token):
    return f"tester:{token}"


def new_test():
    token = ''.join(secrets.choice('abcdefghijklmnopqrstuvwxyz234567') for _ in range(10))
    r.setex(_key(token), TTL, json.dumps({'state': 'waiting', 'created': int(time.time())}))
    return token


def address(token):
    return f"test-{token}@{DOMAIN}"


def token_from_local(local):
    local = (local or '').lower()
    if local.startswith('test-') and TOKEN_RE.match(local[5:]):
        return local[5:]
    return None


def is_waiting(token):
    raw = r.get(_key(token)) if token else None
    return bool(raw) and json.loads(raw).get('state') == 'waiting'


def get(token):
    """{'state': 'waiting'|'done', ...} or None when unknown or expired."""
    if not token or not TOKEN_RE.match(token):
        return None
    raw = r.get(_key(token))
    if not raw:
        return None
    data = json.loads(raw)
    data['expires_in'] = max(0, r.ttl(_key(token)))
    return data


# --- analysis ---------------------------------------------------------------

def _rspamd(raw, ip, helo, sender, rcpt):
    req = urllib.request.Request(RSPAMD, data=raw, method='POST', headers={
        'IP': ip or '', 'Helo': helo or '', 'From': sender or '', 'Rcpt': rcpt, 'Pass': 'all'})
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode('utf-8', 'replace'))


def _sym(symbols, *names):
    for n in names:
        if n in symbols:
            return n, symbols[n]
    return None, None


def unsrs(sender):
    """Undo the SRS rewrite Postfix applies on arrival, giving the sender's real
    envelope address. SRS0=hash=tt=domain=local@ours -> local@domain;
    SRS1=hash=forwarder==SRS0... (a second hop) is unwrapped the same way."""
    s = sender or ''
    local, _, _ = s.rpartition('@')
    m = re.match(r'(?i)^SRS1[=+-][^=]+=[^=]+==(.*)$', local)
    if m:
        local = 'SRS0=' + m.group(1)
    m = re.match(r'(?i)^SRS0[=+-][^=]+=[^=]+=([^=]+)=(.+)$', local)
    if m:
        return f"{m.group(2)}@{m.group(1)}"
    return s


def _spf(symbols, sender):
    m = {'R_SPF_ALLOW': 'pass', 'R_SPF_FAIL': 'fail', 'R_SPF_SOFTFAIL': 'softfail', 'R_SPF_NEUTRAL': 'neutral',
         'R_SPF_NA': 'none', 'R_SPF_DNSFAIL': 'temperror', 'R_SPF_PERMFAIL': 'permerror'}
    name, s = _sym(symbols, *m)
    dom = sender.rpartition('@')[2].lower() if '@' in (sender or '') else ''
    return {'result': m.get(name, 'none'), 'domain': dom, 'detail': ', '.join((s or {}).get('options') or [])}


def _dkim(symbols, msg):
    sigs = []
    for h in msg.get_all('DKIM-Signature') or []:
        tags = dict(re.findall(r'\b([a-z]+)\s*=\s*([^;\s]+)', h))
        sigs.append({'domain': tags.get('d', '').lower(), 'selector': tags.get('s', ''), 'result': 'unknown'})
    # rspamd lists each checked signature as domain:+ (pass), domain:- (fail), domain:? (temp), domain:~ (perm)
    marks = {'+': 'pass', '-': 'fail', '?': 'temperror', '~': 'permerror'}
    seen = {}
    s = symbols.get('DKIM_TRACE') or {}
    for o in s.get('options') or []:
        d, _, mark = o.rpartition(':')
        seen[d.lower()] = marks.get(mark, 'unknown')
    for sig in sigs:
        sig['result'] = seen.get(sig['domain'], 'fail' if 'R_DKIM_REJECT' in symbols else sig['result'])
    if not sigs:
        overall = 'none'
    elif any(x['result'] == 'pass' for x in sigs):
        overall = 'pass'
    elif any(x['result'] == 'temperror' for x in sigs):
        overall = 'temperror'
    elif any(x['result'] in ('fail', 'permerror') for x in sigs):
        overall = 'fail'
    else:
        overall = 'unknown'
    return {'result': overall, 'signatures': sigs}


def _dmarc(symbols, from_domain):
    m = {'DMARC_POLICY_ALLOW': 'pass', 'DMARC_POLICY_ALLOW_WITH_FAILURES': 'pass', 'DMARC_POLICY_REJECT': 'fail',
         'DMARC_POLICY_QUARANTINE': 'fail', 'DMARC_POLICY_SOFTFAIL': 'fail', 'DMARC_NA': 'none',
         'DMARC_BAD_POLICY': 'error', 'DMARC_DNSFAIL': 'temperror'}
    name, s = _sym(symbols, *m)
    opts = (s or {}).get('options') or []
    policy = opts[1] if len(opts) > 1 else ''
    if name == 'DMARC_POLICY_REJECT':
        policy = policy or 'reject'
    elif name == 'DMARC_POLICY_QUARANTINE':
        policy = policy or 'quarantine'
    return {'result': m.get(name, 'none'), 'domain': from_domain, 'policy': policy}


def _ptr(ip):
    out = {'ip': ip, 'name': '', 'confirmed': False}
    if not ip:
        return out
    try:
        name = str(dns.resolver.resolve(dns.reversename.from_address(ip), 'PTR', lifetime=5)[0]).rstrip('.')
        out['name'] = name
        rtype = 'AAAA' if ':' in ip else 'A'
        out['confirmed'] = ip in [a.to_text() for a in dns.resolver.resolve(name, rtype, lifetime=5)]
    except Exception:
        pass
    return out


IGNORE = {'HFILTER_HOSTNAME_UNKNOWN'}   # judged separately under "sending server"


OUR_HEADERS = {b'arc-seal', b'arc-message-signature', b'arc-authentication-results', b'authentication-results',
               b'x-spamd-result', b'x-spam-status', b'x-spamd-bar', b'x-spam', b'x-rspamd-queue-id',
               b'x-rspamd-server', b'x-rspamd-action'}


def strip_our_headers(raw):
    """Drop the headers this server added on arrival (rspamd's ARC seal, results and
    spam headers), which sit above our own Received line, so only the sender's
    message is judged."""
    head, sep, body = raw.partition(b'\r\n\r\n')
    nl = b'\r\n'
    if not sep:
        head, sep, body = raw.partition(b'\n\n')
        nl = b'\n'
    fields, cur = [], []
    for line in head.split(nl):
        if line[:1] in (b' ', b'\t') and cur:
            cur.append(line)
        else:
            if cur:
                fields.append(cur)
            cur = [line]
    if cur:
        fields.append(cur)
    out, ours = [], True
    for f in fields:
        name = f[0].split(b':', 1)[0].strip().lower()
        if ours and name == b'received' and settings.MAIL_HOST.encode() in b' '.join(f):
            out.append(f)
            ours = False          # everything below came with the message
            continue
        if ours and name in OUR_HEADERS:
            continue
        out.append(f)
    return nl.join(nl.join(f) for f in out) + sep + body


def analyze(raw, sender, ip, helo, rcpt):
    sender = unsrs(sender)
    raw = strip_our_headers(raw)
    msg = message_from_bytes(raw)
    from_domain = parseaddr(msg.get('From', ''))[1].rpartition('@')[2].lower()
    try:
        scan = _rspamd(raw, ip, helo, sender, rcpt)
    except Exception:
        scan = {'symbols': {}, 'score': None}
    symbols = scan.get('symbols') or {}
    score = scan.get('score')

    issues = [{'name': n, 'score': round(v.get('score', 0), 1), 'description': v.get('description', '')}
              for n, v in symbols.items() if v.get('score', 0) >= 0.5 and n not in IGNORE]
    issues.sort(key=lambda x: -x['score'])
    listed = [n for n, v in symbols.items() if v.get('score', 0) > 0 and (n.startswith('RBL_') or n.startswith('RCVD_IN_')
                                                                           or n.startswith('DBL_') or n.startswith('URIBL_'))]
    if score is None:
        verdict = 'unknown'
    elif score >= SPAM_AT:
        verdict = 'spam'
    elif score >= LIKELY_SPAM_AT:
        verdict = 'likely-spam'
    else:
        verdict = 'ok'

    return {
        'state': 'done',
        'received': int(time.time()),
        'size': len(raw),
        'from_domain': from_domain,
        'helo': (helo or '')[:255],
        'server': _ptr(ip),
        'spf': _spf(symbols, sender),
        'dkim': _dkim(symbols, msg),
        'dmarc': _dmarc(symbols, from_domain),
        'spam': {'score': None if score is None else round(score, 1), 'verdict': verdict,
                 'issues': issues[:12], 'blocklists': listed},
        'headers': {
            'message_id': bool(msg.get('Message-ID')),
            'date': bool(msg.get('Date')),
            'list_unsubscribe': bool(msg.get('List-Unsubscribe')),
            'one_click_unsubscribe': 'one-click' in (msg.get('List-Unsubscribe-Post', '') or '').lower(),
        },
    }


def handle(local, raw, sender, ip, helo):
    """Called by the forwarder for mail to test-<token>@catchall.mx. Always ends the delivery."""
    token = token_from_local(local)
    if not token or not is_waiting(token):
        return 'ignored'
    if isinstance(raw, str):
        raw = raw.encode('utf-8', 'surrogateescape')
    result = analyze(raw[:MAX_BYTES], sender, ip, helo, address(token))
    created = json.loads(r.get(_key(token)) or '{}').get('created')
    result['created'] = created
    r.set(_key(token), json.dumps(result), keepttl=True)
    return 'analyzed'
