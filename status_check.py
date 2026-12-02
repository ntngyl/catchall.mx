#!/usr/bin/env python3
"""
CatchAll.mx - public status: checks each part of the service and writes status.json
for https://catchall.mx/status/.

Runs every minute (catchall-status.timer) as the unprivileged catchall user.
Publishes only aggregate numbers: no addresses, domains or IPs leave this script.
Uptime history is one pair of counters per day in Redis (checks run / checks all-OK),
kept 100 days.
"""
import glob
import gzip
import json
import os
import re
import socket
import subprocess
import time
import urllib.request
from datetime import date, datetime, timedelta

import dns.resolver
import redis

OUT = '/var/lib/catchall-status/status.json'
HISTORY_DAYS = 30
r = redis.Redis(decode_responses=True, socket_timeout=3)


def _tcp_banner(port, expect=None):
    with socket.create_connection(('127.0.0.1', port), timeout=5) as s:
        if expect:
            s.settimeout(10)
            return s.recv(200).decode('ascii', 'replace').startswith(expect)
        return True


def _http(url, expect=None):
    with urllib.request.urlopen(url, timeout=5) as resp:
        body = resp.read(200).decode('utf-8', 'replace')
        return resp.status < 500 and (expect is None or expect in body)


def _dns():
    res = dns.resolver.Resolver()
    res.lifetime = 5
    return bool(res.resolve('gmail.com', 'MX'))


CHECKS = [
    ('smtp', 'Receiving mail', lambda: _tcp_banner(25, '220')),
    ('policy', 'Domain rules check', lambda: _tcp_banner(10032)),
    ('spam', 'Spam filter', lambda: _http('http://127.0.0.1:11333/ping', 'pong')),
    ('db', 'Database', lambda: r.ping()),
    ('dns', 'DNS lookups', _dns),
    ('web', 'Website and API', lambda: _http('http://127.0.0.1:5000/api/tester/aaaaaaaaaa')),
]


def run_checks():
    out = []
    for key, name, fn in CHECKS:
        try:
            ok = bool(fn())
        except Exception:
            ok = False
        out.append({'key': key, 'name': name, 'ok': ok})
    return out


def mail_queue():
    """(waiting, deferred) in Postfix's queue. Counts only."""
    try:
        lines = subprocess.run(['postqueue', '-j'], capture_output=True, text=True, timeout=20).stdout.splitlines()
    except Exception:
        return None, None
    deferred = sum(1 for line in lines if '"queue_name": "deferred"' in line)
    return len(lines), deferred


def _read_all(pattern):
    """Lines from a log and its rotated copies (7 days of them)."""
    for path in sorted(glob.glob(pattern)):
        try:
            opener = gzip.open if path.endswith('.gz') else open
            with opener(path, 'rt', errors='replace') as f:
                yield from f
        except OSError:
            continue


def daily_counts():
    """Per day for the last 7 days: emails delivered, and mail refused or dropped as unwanted."""
    days = [(date.today() - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    delivered = dict.fromkeys(days, 0)
    refused = dict.fromkeys(days, 0)
    last_delivery = None
    for line in _read_all('/var/log/catchall/forwarder.log*'):
        day = line[:10]
        if 'Successfully forwarded' in line or 'Posted to webhook' in line:
            if day in delivered:
                delivered[day] += 1
            last_delivery = max(last_delivery or '', line[:19])
        elif 'SPAM/PHISHING' in line or 'Quarantining' in line or 'not accepted by' in line:
            if day in refused:
                refused[day] += 1
    year = date.today().year
    for line in _read_all('/var/log/mail.log*'):
        if 'NOQUEUE: reject' in line or re.search(r'postscreen\[\d+\]: (DNSBL rank|PREGREET|COMMAND PIPELINING|BARE NEWLINE|NON-SMTP)', line):
            try:
                if line[:4].isdigit():                       # ISO timestamps
                    day = line[:10]
                else:                                        # "Dec 02 00:03:09"
                    day = datetime.strptime(f"{year} {line[:6]}", '%Y %b %d').date().isoformat()
            except ValueError:
                continue
            if day in refused:
                refused[day] += 1
    return [{'day': d, 'delivered': delivered[d], 'refused': refused[d]} for d in days], last_delivery


def record_history(all_ok):
    today = date.today().isoformat()
    pipe = r.pipeline()
    pipe.incr(f"status:checks:{today}")
    if all_ok:
        pipe.incr(f"status:ok:{today}")
    pipe.expire(f"status:checks:{today}", 100 * 86400)
    pipe.expire(f"status:ok:{today}", 100 * 86400)
    pipe.execute()


def history():
    days = [(date.today() - timedelta(days=i)).isoformat() for i in range(HISTORY_DAYS - 1, -1, -1)]
    out = []
    for d in days:
        checks = int(r.get(f"status:checks:{d}") or 0)
        ok = int(r.get(f"status:ok:{d}") or 0)
        out.append({'day': d, 'checks': checks, 'uptime': round(100 * ok / checks, 2) if checks else None})
    return out


def main():
    checks = run_checks()
    all_ok = all(c['ok'] for c in checks)
    try:
        record_history(all_ok)
        hist = history()
    except Exception:
        hist = []
    waiting, deferred = mail_queue()
    days, last_delivery = daily_counts()
    with open('/proc/uptime') as f:
        server_up = int(float(f.read().split()[0]))
    data = {
        'updated': int(time.time()),
        'ok': all_ok,
        'checks': checks,
        'queue': {'waiting': waiting, 'deferred': deferred},
        'days': days,
        'last_delivery': last_delivery,
        'server_uptime': server_up,
        'history': hist,
    }
    tmp = OUT + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(data, f)
    os.chmod(tmp, 0o644)
    os.replace(tmp, OUT)


if __name__ == '__main__':
    main()
