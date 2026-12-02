#!/usr/bin/env python3
"""
CatchAll.mx - Web API with DKIM Support
Handles DNS checking, verification, and DKIM management
"""

from flask import Flask, request, jsonify, render_template_string
import dns.resolver
import redis
import requests
import os
from verification import verify_domain_token
from dkim_manager import generate_dkim_key, verify_dkim_dns, is_dkim_enabled, get_dns_record
from quarantine_manager import get_quarantined_emails, release_email, delete_email, get_email_content
import logging
from html import escape as html_escape
import settings
HOME_NAME = "CatchAll.mx" if settings.NAME == "catchall.mx" else settings.NAME

logging.basicConfig(
    filename='/var/log/catchall/verification.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

app = Flask(__name__)


@app.after_request
def add_shared_stylesheet(response):
    """Give every server-rendered page the site look (served by nginx from /app.css)"""
    try:
        if response.mimetype == 'text/html' and not response.direct_passthrough:
            html = response.get_data(as_text=True)
            if '</head>' in html and '/app.css' not in html:
                response.set_data(html.replace(
                    '</head>', '<link rel="stylesheet" href="/app.css?v=4"></head>', 1))
    except Exception:
        pass
    return response
r = redis.Redis(decode_responses=True)


def _domain_arg(raw):
    """A well-formed domain name, or '' (so nothing odd is ever echoed into a page)."""
    from dns_check import clean_domain, DOMAIN_RE
    d = clean_domain(raw or '')
    return d if d and len(d) <= 253 and DOMAIN_RE.fullmatch(d) else ''


def _over_limit(name, per_hour):
    """Per-visitor hourly counter; True once the visitor is past per_hour."""
    import hashlib
    ip = request.headers.get('X-Real-IP') or request.remote_addr or ''
    key = f"rl:{name}:" + hashlib.sha256(ip.encode()).hexdigest()[:16]
    n = r.incr(key)
    if n == 1:
        r.expire(key, 3600)
    return n > per_hour


def _mx_points_here(domain):
    try:
        return any(str(mx.exchange).rstrip('.').lower() == settings.MAIL_HOST
                   for mx in dns.resolver.resolve(domain, 'MX'))
    except Exception:
        return False

@app.route('/api/check-dns')
def check_dns():
    """Check domain DNS configuration and name the specific mistake, if any"""
    from dns_check import check_domain
    from abuse import is_abuse_blocked

    raw = request.args.get('domain', '')
    if not raw.strip():
        return jsonify({'error': 'Domain parameter required'}), 400

    return jsonify(check_domain(raw, is_dkim_enabled=is_dkim_enabled,
                                is_abuse_blocked=is_abuse_blocked))

@app.route('/api/tools/<tool>')
def api_tools(tool):
    """Free DNS tools: MX, SPF, DKIM and DMARC lookups for any domain. Nothing is stored."""
    import hashlib
    from dns_tools import run

    raw = request.args.get('domain', '')
    if not raw.strip():
        return jsonify({'error': 'Enter a domain first.'}), 400
    ip = request.headers.get('X-Real-IP') or request.remote_addr or ''
    rl_key = "rl:tools:" + hashlib.sha256(ip.encode()).hexdigest()[:16]
    if r.incr(rl_key) == 1:
        r.expire(rl_key, 3600)
    if int(r.get(rl_key) or 0) > 120:
        return jsonify({'error': 'Too many lookups from your connection. Please try again in an hour.'}), 429
    result = run(tool, raw[:300], request.args.get('selector', '')[:80])
    return jsonify(result), (400 if 'error' in result else 200)


@app.route('/api/confirm', methods=['POST'])
def api_confirm():
    """Send the confirmation email to a domain's unconfirmed destinations, on request.

    Only works for a domain whose DNS already points here, only to addresses
    named in that DNS, and at most one email per destination every 10 minutes.
    """
    import hashlib
    from dns_check import check_domain
    from abuse import is_abuse_blocked
    from verification import request_confirmation

    data = request.get_json(silent=True) or {}
    raw = (data.get('domain') or request.form.get('domain') or '').strip()
    if not raw:
        return jsonify({'error': 'Domain is required.'}), 400

    # Per-visitor limit; the address is only kept as a short-lived hash
    ip = request.headers.get('X-Real-IP') or request.remote_addr or ''
    rl_key = "rl:confirm:" + hashlib.sha256(ip.encode()).hexdigest()[:16]
    if r.incr(rl_key) == 1:
        r.expire(rl_key, 3600)
    if int(r.get(rl_key) or 0) > 20:
        return jsonify({'error': 'Too many requests. Please try again in an hour.'}), 429

    check = check_domain(raw, is_abuse_blocked=is_abuse_blocked)
    if check.get('status') != 'ready':
        return jsonify({'error': 'The DNS records are not complete yet. Finish the setup first.',
                        'status': check.get('status')}), 400

    domain = check['domain']
    default_target = check['txt_records']['catchall-forward']['value']
    results = []
    for t in (check.get('targets') or [])[:10]:
        address = t['address']
        if is_abuse_blocked(domain, address):
            state = 'declined'
        else:
            state = request_confirmation(domain, address, default_target)
        results.append({'address': address, 'state': state})
    logging.info(f"Confirmation requested from the website for {domain}: "
                 f"{[x['state'] for x in results]}")
    return jsonify({'domain': domain, 'results': results})


@app.route('/api/confirm-bulk', methods=['POST'])
def api_confirm_bulk():
    """One confirmation email per mailbox for many domains at once.

    Each listed domain must already point here; the email names exactly those
    domains, and its link confirms those and no others.
    """
    import re as _re
    from verification import request_bulk_confirmation, BULK_MAX_DOMAINS

    data = request.get_json(silent=True) or {}
    raw = data.get('domains') or ''
    if isinstance(raw, list):
        raw = ' '.join(str(x) for x in raw)
    names = [x for x in _re.split(r'[\s,;]+', str(raw)[:20000]) if x]
    if not names:
        return jsonify({'error': 'Enter at least one domain.'}), 400
    if len(names) > BULK_MAX_DOMAINS:
        return jsonify({'error': f'At most {BULK_MAX_DOMAINS} domains at a time.'}), 400
    if _over_limit('bulk', 5):
        return jsonify({'error': 'Too many requests from your connection. Please try again in an hour.'}), 429
    return jsonify({'results': request_bulk_confirmation(names)})


@app.route('/api/webhook/verify', methods=['POST'])
def api_webhook_verify():
    """Send the one-time challenge to a domain's webhook now and say how it answered."""
    import webhook
    from routing import load_config
    data = request.get_json(silent=True) or {}
    domain = _domain_arg(data.get('domain', ''))
    if not domain:
        return jsonify({'error': 'Enter the domain name, for example example.com.'}), 400
    if _over_limit('webhookverify', 20):
        return jsonify({'error': 'Too many attempts from your connection. Please try again in an hour.'}), 429
    if not _mx_points_here(domain):
        return jsonify({'error': f"Point the domain's MX record to {settings.MAIL_HOST} first."}), 400
    cfg = load_config(domain)
    hooks = cfg.webhooks()
    if not hooks:
        return jsonify({'error': 'This domain has no webhook (catchall-webhook, or a catchall-route to an https:// URL).'}), 400
    todo = [(u, n) for u, n in hooks if not webhook.is_verified(domain, u)][:5]
    if not todo:
        return jsonify({'ok': True, 'message': 'Already verified. Mail is posted to the webhook.'})
    results = [(u, n) + webhook.verify(domain, u) for u, n in todo]
    ok = all(x[2] for x in results)
    logging.info(f"Webhook verification from the website for {domain}: {sum(x[2] for x in results)}/{len(results)} ok")
    if len(results) == 1:
        return jsonify({'ok': ok, 'message': results[0][3]})
    lines = [f"{u}: {'verified.' if good else msg}" for u, _, good, msg in results]
    return jsonify({'ok': ok, 'message': ' '.join(lines)})


@app.route('/api/tester/new', methods=['POST'])
def api_tester_new():
    """A one-time address for the email tester, valid 24 hours."""
    import mail_tester
    if _over_limit('tester', 20):
        return jsonify({'error': 'Too many test addresses from your connection. Please try again in an hour.'}), 429
    token = mail_tester.new_test()
    return jsonify({'token': token, 'address': mail_tester.address(token), 'expires_in': mail_tester.TTL})


@app.route('/api/tester/<token>')
def api_tester_get(token):
    """The tester's verdict for one address: waiting, done, or gone after 24 hours."""
    import mail_tester
    if _over_limit('testerpoll', 1500):
        return jsonify({'error': 'Too many requests. Please try again later.'}), 429
    data = mail_tester.get(token.lower())
    if not data:
        return jsonify({'state': 'expired'})
    return jsonify(data)


@app.route('/api/check-address')
def api_check_address():
    """What happens to mail for one address at a domain, under its DNS rules. Nothing is stored."""
    import hashlib
    from routing import load_config, resolve

    domain = (request.args.get('domain') or '').strip().lower().rstrip('.')[:253]
    local = (request.args.get('address') or '').strip().lower()
    if '@' in local:
        local, _, at_domain = local.rpartition('@')
        domain = domain or at_domain
    if not domain or not local or len(local) > 64:
        return jsonify({'error': 'Enter the part before the @, for example sales.'}), 400

    ip = request.headers.get('X-Real-IP') or request.remote_addr or ''
    rl_key = "rl:tools:" + hashlib.sha256(ip.encode()).hexdigest()[:16]
    if r.incr(rl_key) == 1:
        r.expire(rl_key, 3600)
    if int(r.get(rl_key) or 0) > 120:
        return jsonify({'error': 'Too many lookups from your connection. Please try again in an hour.'}), 429

    cfg = load_config(domain)
    address = f"{local}@{domain}"
    if cfg.lookup_failed:
        return jsonify({'address': address, 'ok': False, 'text': 'The DNS lookup failed. Please try again in a moment.'})
    if not (cfg.forward or cfg.webhook):
        return jsonify({'address': address, 'ok': False, 'text': 'This domain has no catchall-forward or catchall-webhook record, so nothing is delivered.'})
    action, value = resolve(cfg, local)
    texts = {
        'blocked': 'Refused: it matches a catchall-block rule. The sender gets a bounce.',
        'not-listed': 'Refused: the domain has an allow-list (catchall-only) and this address is not on it. The sender gets a bounce.',
    }
    if action == 'forward':
        text = f'Posted to the webhook {cfg.webhook}, then forwarded to {value}.' if cfg.webhook else f'Forwarded to {value}.'
        return jsonify({'address': address, 'ok': True, 'to': value, 'text': text})
    if action == 'webhook':
        return jsonify({'address': address, 'ok': True, 'to': value, 'text': f'Posted to the webhook {value}.'})
    return jsonify({'address': address, 'ok': False, 'text': texts.get(value, 'Refused by the domain\'s rules.')})


@app.route('/api/send-test', methods=['POST'])
def api_send_test():
    """Send a real test email to a made-up address at a confirmed domain.

    Only for a domain whose DNS is complete and whose mailboxes have confirmed, so the
    test can only reach an inbox that already agreed to this domain's mail.
    Limits: 10 per visitor per hour; per domain one a minute and 20 a day.
    """
    import hashlib
    from datetime import date
    from dns_check import check_domain
    from abuse import is_abuse_blocked
    from send_test import send_test

    data = request.get_json(silent=True) or {}
    raw = (data.get('domain') or '').strip()
    if not raw:
        return jsonify({'error': 'Domain is required.'}), 400

    ip = request.headers.get('X-Real-IP') or request.remote_addr or ''
    rl_key = "rl:test:" + hashlib.sha256(ip.encode()).hexdigest()[:16]
    if r.incr(rl_key) == 1:
        r.expire(rl_key, 3600)
    if int(r.get(rl_key) or 0) > 10:
        return jsonify({'error': 'Too many tests from your connection. Please try again in an hour.'}), 429

    check = check_domain(raw, is_abuse_blocked=is_abuse_blocked)
    if check.get('status') != 'ready':
        return jsonify({'error': 'The DNS records are not complete yet. Finish the setup first.'}), 400
    if not check.get('verified'):
        return jsonify({'error': 'Confirm the mailbox (or verify the webhook) first. The test only goes where the owner has agreed.'}), 400

    domain = check['domain']
    if not r.set(f"rl:test:dom:{domain}", 1, nx=True, ex=60):
        return jsonify({'error': 'A test went out less than a minute ago. Give it a moment to arrive.'}), 429
    day_key = f"rl:test:day:{domain}:{date.today().isoformat()}"
    if r.incr(day_key) == 1:
        r.expire(day_key, 86400)
    if int(r.get(day_key) or 0) > 20:
        return jsonify({'error': 'This domain has had 20 tests today. Try again tomorrow.'}), 429

    result = send_test(domain)
    logging.info(f"Test email requested from the website for {domain}: {result['state']}")
    if result['state'] != 'sent':
        msg = {'no-address': 'Your rules refuse every address we could test with. Send yourself a message to an address you allow instead.'}
        return jsonify({'error': msg.get(result['state'], 'Could not send the test. Please try again in a moment.')}), 400
    return jsonify({'domain': domain, 'address': result['address'], 'to': result['to']})


@app.route('/api/dkim')
def api_dkim():
    """DKIM record for a domain, for the record builder.

    Returns the TXT record the domain should publish and what it publishes
    now. generate=1 creates the key if the domain has none yet. When the
    published record matches, signing is switched on.
    """
    from dns_check import clean_domain, DOMAIN_RE
    from dkim_manager import DKIM_SELECTOR

    domain = clean_domain(request.args.get('domain', ''))
    if not domain or len(domain) > 253 or not DOMAIN_RE.fullmatch(domain):
        return jsonify({'error': 'That does not look like a domain name.'}), 400

    host = f"{DKIM_SELECTOR}._domainkey"
    published = []
    try:
        res = dns.resolver.Resolver()
        res.lifetime = 6
        for rdata in res.resolve(f"{host}.{domain}", 'TXT'):
            published.append(b''.join(rdata.strings).decode('utf-8', 'replace'))
    except Exception:
        pass

    ok, info = get_dns_record(domain)
    if not ok and request.args.get('generate') == '1':
        if _over_limit('dkimgen', 10):
            return jsonify({'error': 'Too many new keys from your connection. Please try again in an hour.'}), 429
        if not _mx_points_here(domain):
            return jsonify({'error': f"Point the domain's MX record to {settings.MAIL_HOST} first; the key is made after that."}), 400
        ok, info = generate_dkim_key(domain)

    matches, problem = False, None
    if ok and published:
        matches, message = verify_dkim_dns(domain)
        if not matches:
            problem = message

    return jsonify({
        'domain': domain,
        'host': host,
        'value': info['value'] if ok else None,
        'published': published,
        'matches': bool(matches),
        'enabled': bool(is_dkim_enabled(domain)),
        'problem': problem,
    })

@app.route('/dkim/setup')
def dkim_setup():
    """Generate DKIM key and show DNS record to add"""

    domain = _domain_arg(request.args.get('domain', ''))

    if not domain:
        return """
<!DOCTYPE html>
<html>
<head>
    <title>DKIM Setup - CatchAll.mx</title>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 50px auto; padding: 20px; }
        input { padding: 12px; font-size: 16px; width: 300px; border: 2px solid #ddd; border-radius: 6px; }
        button { padding: 12px 24px; background: #667eea; color: white; border: none; border-radius: 6px; font-size: 16px; cursor: pointer; }
        button:hover { background: #5a67d8; }
    </style>
</head>
<body>
    <h1>DKIM Setup</h1>
    <p>Enter your domain to generate a DKIM key:</p>
    <form action="/dkim/setup" method="get">
        <input type="text" name="domain" placeholder="example.com" required>
        <button type="submit">Generate DKIM Key</button>
    </form>
    <p style="margin-top: 30px; color: #666;">
        <a href="/">Back to """ + HOME_NAME + """</a>
    </p>
</body>
</html>
"""

    # Generate DKIM key (an existing key is returned as it is)
    success, result = get_dns_record(domain)
    if not success:
        if _over_limit('dkimgen', 10):
            success, result = False, 'Too many new keys from your connection. Please try again in an hour.'
        elif not _mx_points_here(domain):
            success, result = False, f"Point the domain's MX record to {settings.MAIL_HOST} first; the key is made after that."
        else:
            success, result = generate_dkim_key(domain)

    if not success:
        return f"""
<!DOCTYPE html>
<html>
<head>
    <title>DKIM Setup Error - CatchAll.mx</title>
    <meta charset="UTF-8">
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 50px auto; padding: 20px; }}
        .error {{ background: #fee; border: 1px solid #fcc; padding: 20px; border-radius: 8px; color: #c00; }}
    </style>
</head>
<body>
    <h1>DKIM Setup Error</h1>
    <div class="error">
        <p>{html_escape(str(result))}</p>
    </div>
    <p><a href="/dkim/setup">Try again</a></p>
</body>
</html>
""", 500

    # Show DNS record to add
    return f"""
<!DOCTYPE html>
<html>
<head>
    <title>DKIM Setup - {domain} - CatchAll.mx</title>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 800px; margin: 50px auto; padding: 20px; }}
        .success {{ background: #e8f5e9; border: 1px solid #a5d6a7; padding: 20px; border-radius: 8px; color: #2e7d32; margin-bottom: 30px; }}
        .dns-record {{ background: #f5f5f5; padding: 20px; border-radius: 8px; margin: 20px 0; }}
        .dns-record .field {{ position: relative; margin: 15px 0; }}
        .dns-record .label {{ font-weight: bold; color: #333; margin-bottom: 5px; }}
        .dns-record code {{ display: block; background: #fff; padding: 15px; padding-right: 80px; border-radius: 4px; word-break: break-all; font-size: 13px; border: 1px solid #ddd; }}
        .copy-btn {{ position: absolute; right: 8px; top: 50%; transform: translateY(-50%); padding: 6px 12px; background: #667eea; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 12px; }}
        .copy-btn:hover {{ background: #5a67d8; }}
        .copy-btn.copied {{ background: #10b981; }}
        .verify-btn {{ display: inline-block; padding: 12px 24px; background: #667eea; color: white; text-decoration: none; border-radius: 6px; margin-top: 20px; }}
        .verify-btn:hover {{ background: #5a67d8; }}
        .steps {{ background: #fff3e0; padding: 20px; border-radius: 8px; margin: 20px 0; }}
        .steps ol {{ margin: 0; padding-left: 20px; }}
        .steps li {{ margin: 10px 0; }}
    </style>
</head>
<body>
    <h1>DKIM Key Generated</h1>

    <div class="success">
        <strong>DKIM key generated for {domain}</strong>
    </div>

    <div class="steps">
        <h3>Steps to Enable DKIM:</h3>
        <ol>
            <li>Add the DNS record below to your domain</li>
            <li>Wait for DNS propagation (usually 5-15 minutes)</li>
            <li>Click "Verify DKIM" to activate signing</li>
        </ol>
    </div>

    <div class="dns-record">
        <div class="field">
            <div class="label">Type:</div>
            <code>TXT</code>
        </div>

        <div class="field" style="position: relative;">
            <div class="label">Host / Name:</div>
            <code id="host-value">{result['host']}</code>
            <button class="copy-btn" onclick="copyToClipboard('host-value', this)">Copy</button>
        </div>

        <div class="field" style="position: relative;">
            <div class="label">Value:</div>
            <code id="dkim-value">{result['value']}</code>
            <button class="copy-btn" onclick="copyToClipboard('dkim-value', this)">Copy</button>
        </div>
    </div>

    <p style="color: #666; font-size: 14px;">
        <strong>Note:</strong> The full DNS record will be: <code>{result['full_host']}</code>
    </p>

    <a href="/dkim/verify?domain={domain}" class="verify-btn">Verify DKIM</a>

    <p style="margin-top: 30px; color: #666;">
        <a href="/">Back to {HOME_NAME}</a>
    </p>

    <script>
    function copyToClipboard(elementId, btn) {{
        const text = document.getElementById(elementId).innerText;
        navigator.clipboard.writeText(text).then(() => {{
            btn.innerText = 'Copied!';
            btn.classList.add('copied');
            setTimeout(() => {{
                btn.innerText = 'Copy';
                btn.classList.remove('copied');
            }}, 2000);
        }});
    }}
    </script>
</body>
</html>
"""

@app.route('/dkim/verify')
def dkim_verify():
    """Verify DKIM DNS record and enable signing"""

    domain = _domain_arg(request.args.get('domain', ''))

    if not domain:
        return """
<!DOCTYPE html>
<html>
<head>
    <title>DKIM Verify - CatchAll.mx</title>
    <meta charset="UTF-8">
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 50px auto; padding: 20px; }
        input { padding: 12px; font-size: 16px; width: 300px; border: 2px solid #ddd; border-radius: 6px; }
        button { padding: 12px 24px; background: #667eea; color: white; border: none; border-radius: 6px; font-size: 16px; cursor: pointer; }
    </style>
</head>
<body>
    <h1>Verify DKIM</h1>
    <form action="/dkim/verify" method="get">
        <input type="text" name="domain" placeholder="example.com" required>
        <button type="submit">Verify DKIM</button>
    </form>
</body>
</html>
"""

    success, message = verify_dkim_dns(domain)

    if success:
        return f"""
<!DOCTYPE html>
<html>
<head>
    <title>DKIM Verified - {domain} - CatchAll.mx</title>
    <meta charset="UTF-8">
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 50px auto; padding: 20px; text-align: center; }}
        .success {{ background: #e8f5e9; border: 1px solid #a5d6a7; padding: 40px; border-radius: 12px; }}
        .icon {{ font-size: 64px; margin-bottom: 20px; }}
        h1 {{ color: #2e7d32; }}
        .home-link {{ display: inline-block; margin-top: 30px; padding: 12px 24px; background: #667eea; color: white; text-decoration: none; border-radius: 6px; }}
    </style>
</head>
<body>
    <div class="success">
        <div class="icon"></div>
        <h1>DKIM Enabled!</h1>
        <p>{html_escape(str(message))}</p>
        <p style="margin-top: 20px; color: #666;">
            All emails forwarded from <strong>*@{domain}</strong> will now be signed with DKIM.
        </p>
    </div>
    <a href="/" class="home-link">Back to {HOME_NAME}</a>
</body>
</html>
"""
    else:
        return f"""
<!DOCTYPE html>
<html>
<head>
    <title>DKIM Verification Failed - CatchAll.mx</title>
    <meta charset="UTF-8">
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 50px auto; padding: 20px; text-align: center; }}
        .error {{ background: #ffebee; border: 1px solid #ffcdd2; padding: 40px; border-radius: 12px; }}
        .icon {{ font-size: 64px; margin-bottom: 20px; }}
        h1 {{ color: #c62828; }}
        .retry-link {{ display: inline-block; margin-top: 20px; padding: 12px 24px; background: #667eea; color: white; text-decoration: none; border-radius: 6px; }}
        .setup-link {{ display: inline-block; margin-top: 10px; color: #667eea; }}
    </style>
</head>
<body>
    <div class="error">
        <div class="icon"></div>
        <h1>Verification Failed</h1>
        <p>{html_escape(str(message))}</p>
        <p style="margin-top: 20px; color: #666;">
            DNS propagation can take up to 24 hours. Please try again later.
        </p>
    </div>
    <a href="/dkim/verify?domain={domain}" class="retry-link">Try Again</a>
    <br>
    <a href="/dkim/setup?domain={domain}" class="setup-link">View DNS Record</a>
</body>
</html>
"""

@app.route('/api/dkim-status')
def dkim_status():
    """Check DKIM status for a domain"""

    domain = request.args.get('domain', '').lower().strip()

    if not domain:
        return jsonify({'error': 'Domain parameter required'}), 400

    enabled = is_dkim_enabled(domain)

    # Check if key exists
    success, record = get_dns_record(domain)

    return jsonify({
        'domain': domain,
        'enabled': enabled,
        'key_generated': success,
        'dns_record': record if success else None
    })

@app.route('/verify/<domain>')
def verify_route(domain):
    """Handle verification link clicks with accept/block"""

    token = request.args.get('token', '')
    action = request.args.get('action', 'accept')

    success, message = verify_domain_token(domain, token, action)

    shown = domain.split('~')[0]
    if domain == 'bulk':
        shown = ''
    if success and action == 'block':
        title, tone = 'Blocked', 'bad'
        steps = ('<p class="soft">Nothing from this domain will be sent to your address. '
                 'If it was used to send you unwanted mail, you can also <a href="/report">report it</a>.</p>')
        button = f'<a class="btn" href="/">Go to {settings.NAME}</a>'
    elif success and not shown:
        title, tone = 'Forwarding is on', 'good'
        steps = (f'<p class="soft">To try it, check any of these domains on {settings.NAME} and click '
                 '"Send me a test email", or send to an address at one of them from a different mailbox.</p>')
        button = '<a class="btn" href="/">Check a domain</a>'
    elif success:
        title, tone = 'Forwarding is on', 'good'
        steps = (f'<p class="soft">To try it, send an email to any address at {html_escape(shown)} from a different '
                 'mailbox. It should arrive in a few seconds; if it is not in the inbox, look in spam.</p>')
        button = (f'<a class="btn" href="/setup/?domain={html_escape(shown)}">Add rules or DKIM</a>'
                  f'<a class="btn ghost" href="/">Go to {settings.NAME}</a>')
    else:
        title, tone = 'This link did not work', 'bad'
        steps = ('<p class="soft">Confirmation links work once and expire after 24 hours. '
                 'Check the domain again to see its current state or to send a new link.</p>')
        button = (f'<a class="btn" href="/?domain={html_escape(shown)}">Check the domain</a>' if shown
                  else '<a class="btn" href="/confirm/">Confirm your domains again</a>')

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="robots" content="noindex">
    <title>{title} - CatchAll.mx</title>
    <link rel="stylesheet" href="/site.css?v=3">
    <!-- own stylesheet; /app.css is not used on this page -->
    <style>
        .result {{ max-width: 620px; padding: 72px 0 96px; }}
        .result .state {{ font: 600 13px var(--mono); letter-spacing: .05em; text-transform: uppercase; margin-bottom: 14px; }}
        .result .state.good {{ color: var(--good); }} .result .state.bad {{ color: var(--bad); }}
        .result .msg {{ margin: 18px 0 14px; font-size: 18.5px; line-height: 1.55; }}
        .result .actions {{ margin-top: 28px; display: flex; gap: 10px; flex-wrap: wrap; }}
        .btn.ghost {{ background: var(--bg); color: var(--ink); box-shadow: inset 0 0 0 1px var(--line); }}
    </style>
</head>
<body>
    <header class="top"><div class="wrap">
        <a class="logo" href="/"><i></i>{settings.NAME}</a>
        <nav><a class="cta" href="/setup/">Record builder</a></nav>
    </div></header>
    <main><div class="wrap"><div class="result">
        <p class="state {tone}">{'Confirmed' if success and action != 'block' else ('Blocked' if success else 'Not confirmed')}</p>
        <h1>{title}</h1>
        <p class="msg">{message}</p>
        {steps}
        <div class="actions">{button}</div>
    </div></div></main>
</body>
</html>
"""

    return html

@app.route('/report', methods=['GET', 'POST'])
def report_abuse():
    """
    Abuse reporting endpoint.
    GET: Show reporting form.
    POST: Submit abuse report and auto-block domain.
    """
    if request.method == 'GET':
        domain = _domain_arg(request.args.get('domain', ''))
        return f"""
<!DOCTYPE html>
<html>
<head>
    <title>Report Abuse - CatchAll.mx</title>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 50px auto; padding: 20px; }}
        input, textarea, select {{ padding: 12px; font-size: 16px; width: 100%; border: 2px solid #ddd; border-radius: 6px; margin-bottom: 15px; box-sizing: border-box; }}
        button {{ padding: 12px 24px; background: #667eea; color: white; border: none; border-radius: 6px; font-size: 16px; cursor: pointer; }}
        button:hover {{ background: #5a67d8; }}
        .notice {{ background: #fff3e0; padding: 20px; border-radius: 8px; margin-bottom: 20px; border-left: 4px solid #ff9800; }}
    </style>
</head>
<body>
    <h1>Report Abuse</h1>
    <div class="notice">
        <p><strong>Use this form to report spam or abuse from a domain using CatchAll.mx.</strong></p>
        <p>We review every report and block domains that are used for abuse.</p>
    </div>
    <form method="post" action="/report">
        <label>Domain using CatchAll.mx:</label>
        <input type="text" name="domain" placeholder="example.com" value="{domain}" required>

        <label>Your email (optional):</label>
        <input type="email" name="reporter" placeholder="you@example.com">

        <label>Type of abuse:</label>
        <select name="type" required>
            <option value="spam">Spam / Unsolicited email</option>
            <option value="phishing">Phishing / Fraud</option>
            <option value="spoofing">Email spoofing</option>
            <option value="other">Other</option>
        </select>

        <label>Details:</label>
        <textarea name="details" rows="4" placeholder="Describe the abuse..."></textarea>

        <button type="submit">Submit Report</button>
    </form>
    <p style="margin-top: 30px; color: #666;">
        <a href="/">Back to {HOME_NAME}</a>
    </p>
</body>
</html>
"""

    # POST handler
    domain = _domain_arg(request.form.get('domain', ''))
    one_line = lambda v, n: ' '.join((v or '').split())[:n]   # no newlines in logs or the review list
    reporter = one_line(request.form.get('reporter', ''), 200)
    abuse_type = one_line(request.form.get('type', 'other'), 40)
    details = one_line(request.form.get('details', ''), 1000)

    if not domain:
        return jsonify({'error': 'Enter the domain name, for example example.com.'}), 400
    if _over_limit('report', 5):
        return jsonify({'error': 'Too many reports from your connection. Please try again in an hour.'}), 429

    # Validate domain is actually using our service
    try:
        answers = dns.resolver.resolve(domain, 'MX')
        mx_hosts = [str(mx.exchange).rstrip('.') for mx in answers]
        if settings.MAIL_HOST not in mx_hosts:
            return f"""
<!DOCTYPE html>
<html><body style="font-family:sans-serif;max-width:600px;margin:50px auto;padding:20px;">
<h1 style="color:#c62828;">Domain Not Using CatchAll.mx</h1>
<p>The domain <strong>{domain}</strong> does not point its MX record to {settings.MAIL_HOST}.</p>
<p>If this is incorrect, please try again.</p>
<a href="/report">Back</a>
</body></html>
""", 400
    except Exception as e:
        return f"""
<!DOCTYPE html>
<html><body style="font-family:sans-serif;max-width:600px;margin:50px auto;padding:20px;">
<h1 style="color:#c62828;">DNS Lookup Failed</h1>
<p>Could not verify MX records for <strong>{domain}</strong>.</p>
<a href="/report">Back</a>
</body></html>
""", 400

    # Queue the report for review (shown on /quarantine); blocking is a manual decision
    import json, time as _t
    r.lpush("abuse:reports", json.dumps({'domain': domain, 'type': abuse_type, 'reporter': reporter,
                                         'details': details, 'at': int(_t.time())}))
    r.ltrim("abuse:reports", 0, 499)
    logging.warning(f"ABUSE REPORT: {domain} | type={abuse_type}")

    return f"""
<!DOCTYPE html>
<html>
<head><title>Report Submitted - CatchAll.mx</title>
<meta charset="UTF-8">
<style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 50px auto; padding: 20px; text-align: center; }}
    .success {{ background: #e8f5e9; border: 1px solid #a5d6a7; padding: 40px; border-radius: 12px; }}
    h1 {{ color: #2e7d32; }}
</style>
</head>
<body>
    <div class="success">
        <h1>Report Submitted</h1>
        <p>Thank you. We have received your report for <strong>{domain}</strong>.</p>
        <p>We review every report. Domains used for abuse are blocked.</p>
        <a href="/" style="display:inline-block;margin-top:20px;padding:12px 24px;background:#667eea;color:white;text-decoration:none;border-radius:6px;">Back to {HOME_NAME}</a>
    </div>
</body>
</html>
"""


@app.route('/quarantine')
def quarantine_dashboard():
    """
    Simple quarantine review dashboard.
    Shows quarantined emails with release/delete actions.
    """
    domain_filter = request.args.get('domain', '')
    emails = get_quarantined_emails(domain_filter if domain_filter else None)

    rows = ""
    for email in emails:
        ts = int(email.get('timestamp', 0))
        time_str = __import__('datetime').datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M')
        rows += f"""
        <tr>
            <td>{html_escape(email.get('domain', ''))}</td>
            <td>{html_escape(email.get('reason', ''))}</td>
            <td>{html_escape(email.get('score', '0'))}</td>
            <td>{time_str}</td>
            <td>{html_escape(email.get('status', 'pending'))}</td>
            <td>
                <a href="/quarantine/view?id={email['email_id']}" target="_blank">View</a>
                <form method="post" action="/quarantine/release" style="display:inline;">
                    <input type="hidden" name="id" value="{email['email_id']}">
                    <button type="submit" style="padding:4px 8px;font-size:12px;">Release</button>
                </form>
                <form method="post" action="/quarantine/delete" style="display:inline;">
                    <input type="hidden" name="id" value="{email['email_id']}">
                    <button type="submit" style="padding:4px 8px;font-size:12px;background:#c62828;">Delete</button>
                </form>
            </td>
        </tr>
        """

    if not rows:
        rows = '<tr><td colspan="6" style="text-align:center;padding:20px;color:#666;">No quarantined emails.</td></tr>'

    # Abuse reports from /report, newest first, for review
    import json as _json, datetime as _dt
    reports = ''
    for raw in r.lrange("abuse:reports", 0, 49):
        try:
            x = _json.loads(raw)
        except ValueError:
            continue
        when = _dt.datetime.fromtimestamp(int(x.get('at', 0))).strftime('%Y-%m-%d %H:%M')
        reports += (f"<tr><td>{html_escape(x.get('domain', ''))}</td><td>{html_escape(x.get('type', ''))}</td>"
                    f"<td>{when}</td><td>{html_escape(x.get('reporter', ''))}</td><td>{html_escape(x.get('details', ''))}</td></tr>")
    if not reports:
        reports = '<tr><td colspan="5" style="text-align:center;padding:20px;color:#666;">No reports.</td></tr>'

    return f"""
<!DOCTYPE html>
<html>
<head>
    <title>Quarantine - CatchAll.mx</title>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 1200px; margin: 0 auto; padding: 20px; }}
        h1 {{ margin-bottom: 20px; }}
        table {{ width: 100%; border-collapse: collapse; margin-top: 20px; }}
        th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #ddd; }}
        th {{ background: #f5f5f5; font-weight: 600; }}
        tr:hover {{ background: #f9f9f9; }}
        button {{ cursor: pointer; border: none; border-radius: 4px; background: #667eea; color: white; }}
        button:hover {{ background: #5a67d8; }}
        .filter {{ margin-bottom: 20px; }}
        .filter input {{ padding: 8px; border: 2px solid #ddd; border-radius: 4px; }}
        .filter button {{ padding: 8px 16px; background: #667eea; color: white; border: none; border-radius: 4px; }}
    </style>
</head>
<body>
    <h1>Quarantine Dashboard</h1>
    <div class="filter">
        <form method="get" action="/quarantine">
            <input type="text" name="domain" placeholder="Filter by domain..." value="{html_escape(domain_filter)}">
            <button type="submit">Filter</button>
            <a href="/quarantine" style="margin-left:10px;color:#667eea;">Clear</a>
        </form>
    </div>
    <table>
        <thead>
            <tr>
                <th>Domain</th>
                <th>Reason</th>
                <th>Score</th>
                <th>Time</th>
                <th>Status</th>
                <th>Actions</th>
            </tr>
        </thead>
        <tbody>
            {rows}
        </tbody>
    </table>
    <h2 style="margin-top:40px">Abuse reports</h2>
    <p style="color:#666">From the public report form. Nothing is blocked automatically; block a domain or address with abuse.py after checking.</p>
    <table>
        <thead><tr><th>Domain</th><th>Type</th><th>Time</th><th>Reporter</th><th>Details</th></tr></thead>
        <tbody>{reports}</tbody>
    </table>
    <p style="margin-top:30px;color:#666;">
        <a href="/">Back to {HOME_NAME}</a>
    </p>
</body>
</html>
"""


@app.route('/quarantine/view')
def quarantine_view():
    """View raw content of a quarantined email."""
    email_id = request.args.get('id', '')
    content = get_email_content(email_id)
    if content is None:
        return "Email not found", 404

    # Escape HTML for safe display
    import html
    safe_content = html.escape(content)

    return f"""
<!DOCTYPE html>
<html>
<head><title>Quarantined Email - CatchAll.mx</title>
<meta charset="UTF-8">
<style>
    body {{ font-family: monospace; max-width: 900px; margin: 20px auto; padding: 20px; background: #1e1e1e; color: #d4d4d4; }}
    pre {{ white-space: pre-wrap; word-break: break-word; background: #252526; padding: 20px; border-radius: 8px; overflow-x: auto; }}
    a {{ color: #667eea; }}
</style>
</head>
<body>
    <h2>Quarantined Email</h2>
    <pre>{safe_content}</pre>
    <p><a href="/quarantine">Back to Quarantine</a></p>
</body>
</html>
"""


@app.route('/quarantine/release', methods=['POST'])
def quarantine_release():
    """Release a quarantined email."""
    email_id = request.form.get('id', '')
    if not email_id:
        return jsonify({'error': 'Email ID required'}), 400

    # Only to the mailbox recorded when the email was held, never an address
    # taken from the message itself (the sender wrote those headers)
    from quarantine_manager import release_target
    forward_to, why = release_target(email_id)
    if not forward_to:
        return jsonify({'error': why}), 400

    success, message = release_email(email_id, forward_to)
    if success:
        return f"""
<!DOCTYPE html>
<html><body style="font-family:sans-serif;max-width:600px;margin:50px auto;padding:20px;">
<h1 style="color:#2e7d32;">Released</h1>
<p>Email released and forwarded to <strong>{html_escape(forward_to)}</strong>.</p>
<a href="/quarantine">Back</a>
</body></html>
"""
    else:
        return f"""
<!DOCTYPE html>
<html><body style="font-family:sans-serif;max-width:600px;margin:50px auto;padding:20px;">
<h1 style="color:#c62828;">Failed</h1>
<p>Could not release email: {html_escape(str(message))}</p>
<a href="/quarantine">Back</a>
</body></html>
""", 500


@app.route('/quarantine/delete', methods=['POST'])
def quarantine_delete():
    """Delete a quarantined email permanently."""
    email_id = request.form.get('id', '')
    if not email_id:
        return jsonify({'error': 'Email ID required'}), 400

    success, message = delete_email(email_id)
    if success:
        return f"""
<!DOCTYPE html>
<html><body style="font-family:sans-serif;max-width:600px;margin:50px auto;padding:20px;">
<h1 style="color:#2e7d32;">Deleted</h1>
<p>Email permanently deleted.</p>
<a href="/quarantine">Back</a>
</body></html>
"""
    else:
        return f"""
<!DOCTYPE html>
<html><body style="font-family:sans-serif;max-width:600px;margin:50px auto;padding:20px;">
<h1 style="color:#c62828;">Failed</h1>
<p>Could not delete email: {html_escape(str(message))}</p>
<a href="/quarantine">Back</a>
</body></html>
""", 500


# ---- Private visitor statistics: sign-in form (nginx asks /stats/auth before serving /stats/) ----
STATS_CONF = '/etc/catchall-stats.json'
STATS_COOKIE = 'stats_session'
STATS_DAYS = 30


def _stats_conf():
    import json
    with open(STATS_CONF) as f:
        return json.load(f)


def _stats_sign(expires, secret):
    import hmac, hashlib
    return hmac.new(bytes.fromhex(secret), str(expires).encode(), hashlib.sha256).hexdigest()


def _stats_signed_in():
    import hmac, time
    try:
        expires, sig = request.cookies.get(STATS_COOKIE, '').split('.', 1)
        return int(expires) > time.time() and hmac.compare_digest(sig, _stats_sign(int(expires), _stats_conf()['secret']))
    except Exception:
        return False


@app.route('/stats/auth')
def stats_auth():
    return ('', 204) if _stats_signed_in() else ('', 401)


@app.route('/stats/logout', methods=['POST'])
def stats_logout():
    resp = app.make_response(('', 303, {'Location': '/stats/login'}))
    resp.delete_cookie(STATS_COOKIE, path='/stats/')  # cookies set before it covered /quarantine
    resp.delete_cookie(STATS_COOKIE, path='/')
    return resp


@app.route('/stats/login', methods=['GET', 'POST'])
def stats_login():
    import hashlib, hmac, time
    error = ''
    if request.method == 'GET' and _stats_signed_in():
        return '', 303, {'Location': '/stats/'}
    if request.method == 'POST':
        ip = request.headers.get('X-Real-IP') or request.remote_addr or ''
        rl_key = "rl:statslogin:" + hashlib.sha256(ip.encode()).hexdigest()[:16]
        if int(r.get(rl_key) or 0) >= 10:
            error = 'Too many attempts. Please try again in an hour.'
        else:
            conf = _stats_conf()
            given = hashlib.pbkdf2_hmac('sha256', request.form.get('password', '')[:200].encode(),
                                        bytes.fromhex(conf['salt']), 200000).hex()
            if hmac.compare_digest(given, conf['hash']):
                expires = int(time.time()) + STATS_DAYS * 86400
                resp = app.make_response(('', 303, {'Location': '/stats/'}))
                resp.set_cookie(STATS_COOKIE, f"{expires}.{_stats_sign(expires, conf['secret'])}",
                                max_age=STATS_DAYS * 86400, path='/', secure=True, httponly=True, samesite='Lax')
                return resp
            if r.incr(rl_key) == 1:
                r.expire(rl_key, 3600)
            error = 'That password is not right.'
    err = f'<p class="err" role="alert">{html_escape(error)}</p>' if error else ''
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="robots" content="noindex">
    <title>Sign in - CatchAll.mx stats</title>
    <link rel="stylesheet" href="/site.css?v=5">
    <!-- own stylesheet; /app.css is not used on this page -->
    <style>
        .signin {{ max-width: 380px; padding: 72px 0 96px; }}
        .signin h1 {{ margin-bottom: 8px; }}
        .signin label {{ display: block; font: 600 14px var(--sans); margin: 26px 0 8px; }}
        .signin input {{ width: 100%; box-sizing: border-box; padding: 12px 14px; font: 16px var(--sans); color: var(--ink);
                         background: var(--bg); border: 1px solid var(--line); border-radius: 9px; }}
        .signin input:focus {{ outline: 2px solid var(--ink); outline-offset: 1px; }}
        .signin .btn {{ margin-top: 16px; width: 100%; }}
        .signin .err {{ color: var(--bad); margin: 18px 0 0; font-size: 15px; }}
    </style>
</head>
<body>
    <header class="top"><div class="wrap">
        <a class="logo" href="/"><i></i>{settings.NAME}</a>
    </div></header>
    <main><div class="wrap"><div class="signin">
        <h1>Visitor stats</h1>
        <p class="soft">Private page. Sign in to continue.</p>
        {err}
        <form method="post" action="/stats/login">
            <label for="password">Password</label>
            <input id="password" name="password" type="password" autocomplete="current-password" required autofocus>
            <button class="btn" type="submit">Sign in</button>
        </form>
    </div></div></main>
</body>
</html>
"""
    return html, (401 if error else 200), {'Cache-Control': 'no-store'}


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=False)
