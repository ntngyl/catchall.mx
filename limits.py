#!/usr/bin/env python3
"""
Daily forwarding limits, counted per domain group.

A group is a registrable domain together with all of its subdomains: mail for
a.example.com, b.example.com and example.com shares one counter, so a sender
cannot multiply the limit by adding subdomains. On free subdomain hosts
(SHARED_HOSTS) each customer's subdomain is its own group.

New domains get NEW_DOMAIN_LIMIT emails a day. A domain may set a lower limit
with catchall-limit=. Once a domain has shown it is genuine, the administrator
raises its allowance:

    python3 limits.py trust example.com 1000   # allow up to 1000 a day
    python3 limits.py untrust example.com      # back to the new-domain limit
    python3 limits.py show example.com         # group, allowance, today's count
"""

import os
import sys
from datetime import datetime

import redis

NEW_DOMAIN_LIMIT = 300   # emails/day for a domain group until it is trusted
TRUST_MAX = 5000         # highest allowance the administrator can set
MINUTE_LIMIT = 10        # burst limit per group
PSL_FILE = '/usr/share/publicsuffix/public_suffix_list.dat'

r = redis.Redis(host='localhost', port=6379, decode_responses=True)

_psl = None


def _load_psl():
    global _psl
    if _psl is not None:
        return _psl
    rules, wild, exc = set(), set(), set()
    try:
        with open(PSL_FILE, encoding='utf-8') as f:
            for line in f:
                line = line.strip().lower()
                if not line or line.startswith('//'):
                    continue
                if line.startswith('!'):
                    exc.add(line[1:])
                elif line.startswith('*.'):
                    wild.add(line[2:])
                else:
                    rules.add(line)
    except OSError:
        pass
    _psl = (rules, wild, exc)
    return _psl


def registrable(domain):
    """example.co.uk for a.b.example.co.uk (public suffix list; last two labels if unavailable)."""
    labels = domain.lower().strip('.').split('.')
    rules, wild, exc = _load_psl()
    if not rules:
        return '.'.join(labels[-2:])
    suffix_len = 1
    for i in range(len(labels)):
        cand = '.'.join(labels[i:])
        parent = '.'.join(labels[i + 1:])
        if cand in exc:
            suffix_len = len(labels) - i - 1
            break
        if cand in rules or (parent and parent in wild):
            suffix_len = len(labels) - i
            break
    return '.'.join(labels[-(suffix_len + 1):]) if len(labels) > suffix_len else domain.lower()


# Free subdomain hosts not on the public suffix list: each subdomain there is a
# different owner, so the group is one label further down.
SHARED_HOSTS = {'us.ci', 'cc.cd', 'ccwu.cc', 'dpdns.org', 'publicvm.com', 'abrdns.com'}


def group_of(domain):
    """The domain whose counter this domain shares: its registrable domain."""
    domain = domain.lower().strip('.')
    base = registrable(domain)
    if base in SHARED_HOSTS and domain != base:
        labels = domain.split('.')
        base = '.'.join(labels[-(len(base.split('.')) + 1):])
    return base


def allowance(group):
    """Emails a day the group may receive: trusted value or the new-domain limit."""
    try:
        v = int(r.get(f"trust:{group}") or 0)
    except ValueError:
        v = 0
    return v if v > 0 else NEW_DOMAIN_LIMIT


def effective_limit(domain, requested=None):
    """(group, limit) for a domain; requested is its catchall-limit= value, which can only lower."""
    group = group_of(domain)
    cap = allowance(group)
    if requested:
        cap = max(1, min(int(requested), cap))
    return group, cap


def day_key(group):
    return f"limit:{group}:{datetime.now().strftime('%Y-%m-%d')}"


def used_today(group):
    return int(r.get(day_key(group)) or 0)


def check_and_count(domain, requested=None):
    """Policy check for one recipient. Returns (ok, reason, group, limit)."""
    group, limit = effective_limit(domain, requested)
    dk = day_key(group)
    if int(r.get(dk) or 0) >= limit:
        return False, 'daily', group, limit
    mk = f"limit:{group}:minute"
    if int(r.get(mk) or 0) >= MINUTE_LIMIT:
        return False, 'minute', group, limit
    pipe = r.pipeline()
    pipe.incr(dk)
    pipe.expire(dk, 2 * 86400)
    pipe.incr(mk)
    pipe.expire(mk, 60)
    pipe.execute()
    return True, 'ok', group, limit


def _main(argv):
    if len(argv) < 3 or argv[1] not in ('trust', 'untrust', 'show'):
        print(__doc__.strip().split('\n\n')[-1])
        return 1
    group = group_of(argv[2])
    if argv[1] == 'trust':
        if len(argv) != 4 or not argv[3].isdigit():
            print('usage: limits.py trust <domain> <emails per day>')
            return 1
        n = max(1, min(int(argv[3]), TRUST_MAX))
        r.set(f"trust:{group}", n)
    elif argv[1] == 'untrust':
        r.delete(f"trust:{group}")
    trusted = r.get(f"trust:{group}")
    print(f"group {group}: {allowance(group)} a day ({'trusted' if trusted else 'new-domain limit'}), "
          f"{used_today(group)} used today")
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv))
