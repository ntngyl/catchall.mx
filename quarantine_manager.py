#!/usr/bin/env python3
"""
Quarantine management for CatchAll.mx
Stores suspicious emails separately from verification queue.
"""

import os
import hashlib
import time
import logging
import redis

QUARANTINE_DIR = '/var/spool/catchall/quarantine'
MAX_QUARANTINE_SIZE = 500
KEEP_SECONDS = 7 * 86400          # privacy promise: held mail is gone after 7 days

logging.basicConfig(
    filename='/var/log/catchall/quarantine.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

r = redis.Redis(decode_responses=True)


def _total_held():
    """Number of held emails, counted from the per-domain lists (not the meta hashes)."""
    total = 0
    for k in r.scan_iter("quarantine:*", count=500):
        if not k.startswith("quarantine:meta:"):
            total += r.llen(k)
    return total


def quarantine_email(domain, email_content, reason='spam', score=0, target=None):
    """
    Store suspicious email to quarantine and track in Redis.
    target is the mailbox it would have gone to, used if it is released.
    Returns email_id or None if quarantine full.
    """
    q_key = f"quarantine:{domain}"
    total_size = _total_held()

    if total_size >= MAX_QUARANTINE_SIZE:
        logging.warning("Global quarantine full, dropping oldest")
        _drop_oldest()

    email_id = hashlib.md5(
        f"quarantine:{domain}{time.time()}".encode()
    ).hexdigest()

    domain_dir = os.path.join(QUARANTINE_DIR, domain)
    os.makedirs(domain_dir, exist_ok=True)
    try:
        os.chmod(domain_dir, 0o2770)   # the pipe (nobody) writes, the web service (group) reads
    except OSError:
        pass

    email_path = os.path.join(domain_dir, f"{email_id}.eml")
    with open(email_path, 'w', encoding='utf-8', errors='surrogateescape') as f:
        f.write(email_content)
    try:
        os.chmod(email_path, 0o660)
    except OSError:
        pass

    # Track in Redis with metadata
    r.rpush(q_key, email_id)
    r.hset(f"quarantine:meta:{email_id}", mapping={
        'domain': domain,
        'reason': reason,
        'score': str(score),
        'timestamp': str(int(time.time())),
        'status': 'pending',
        'target': target or '',
    })
    r.expire(f"quarantine:meta:{email_id}", KEEP_SECONDS + 86400)
    r.expire(q_key, KEEP_SECONDS)

    logging.info(f"Quarantined {email_id} for {domain}: {reason} (score={score})")
    return email_id


def get_quarantined_emails(domain=None):
    """List quarantined emails. If domain is None, list all."""
    results = []
    if domain:
        domains = [domain]
    else:
        domains = [d for d in os.listdir(QUARANTINE_DIR) if os.path.isdir(os.path.join(QUARANTINE_DIR, d))]

    for d in domains:
        q_key = f"quarantine:{d}"
        email_ids = r.lrange(q_key, 0, -1)
        for eid in email_ids:
            meta = r.hgetall(f"quarantine:meta:{eid}") or {}
            email_path = os.path.join(QUARANTINE_DIR, d, f"{eid}.eml")
            if os.path.exists(email_path):
                meta['email_id'] = eid
                meta['domain'] = d
                meta['path'] = email_path
                results.append(meta)

    return sorted(results, key=lambda x: x.get('timestamp', '0'), reverse=True)


def release_target(email_id):
    """Where a held email may go: the mailbox recorded when it was held, and only
    if the domain's DNS still forwards there and that mailbox confirmed.
    Returns (address, None) or (None, reason)."""
    from routing import load_config, has_consent
    meta = r.hgetall(f"quarantine:meta:{email_id}")
    if not meta:
        return None, "Email not found"
    domain, target = meta.get('domain', ''), meta.get('target', '')
    if not target:
        return None, "This email was held before its destination was recorded; it cannot be released."
    cfg = load_config(domain)
    if cfg.lookup_failed:
        return None, "Could not read the domain's DNS. Try again in a minute."
    if target.lower() not in [t.lower() for t in cfg.targets()]:
        return None, "The domain no longer forwards to the address this email was meant for."
    if not has_consent(domain, target, cfg.forward):
        return None, "That mailbox has not confirmed this domain."
    return target, None


def release_email(email_id, forward_to):
    """Release a quarantined email and forward it."""
    meta = r.hgetall(f"quarantine:meta:{email_id}")
    if not meta:
        return False, "Email not found"

    domain = meta.get('domain', '')
    email_path = os.path.join(QUARANTINE_DIR, domain, f"{email_id}.eml")

    if not os.path.exists(email_path):
        return False, "Email file missing"

    with open(email_path, 'r', encoding='utf-8', errors='surrogateescape') as f:
        email_content = f.read()

    # Forward via existing forwarder
    from forwarder import forward_email
    success = forward_email(email_content, forward_to, f"quarantine-release@{domain}", domain)

    if success:
        r.hset(f"quarantine:meta:{email_id}", 'status', 'released')
        os.remove(email_path)
        r.lrem(f"quarantine:{domain}", 0, email_id)
        logging.info(f"Released {email_id} to {forward_to}")
        return True, "Released and forwarded"
    else:
        return False, "Failed to forward"


def delete_email(email_id):
    """Delete a quarantined email permanently."""
    meta = r.hgetall(f"quarantine:meta:{email_id}")
    if not meta:
        return False, "Email not found"

    domain = meta.get('domain', '')
    email_path = os.path.join(QUARANTINE_DIR, domain, f"{email_id}.eml")

    if os.path.exists(email_path):
        os.remove(email_path)

    r.lrem(f"quarantine:{domain}", 0, email_id)
    r.delete(f"quarantine:meta:{email_id}")
    logging.info(f"Deleted quarantined email {email_id}")
    return True, "Deleted"


def get_email_content(email_id):
    """Read full content of a quarantined email."""
    meta = r.hgetall(f"quarantine:meta:{email_id}")
    if not meta:
        return None

    domain = meta.get('domain', '')
    email_path = os.path.join(QUARANTINE_DIR, domain, f"{email_id}.eml")
    if os.path.exists(email_path):
        with open(email_path, 'r', encoding='utf-8', errors='replace') as f:
            return f.read()
    return None


def _drop_oldest():
    """Remove oldest quarantined email to make room."""
    all_emails = get_quarantined_emails()
    if all_emails:
        oldest = all_emails[-1]
        delete_email(oldest['email_id'])


def cleanup_expired():
    """Remove held emails older than 7 days. Goes by the files on disk, so an
    email whose Redis entry expired first is still removed."""
    cutoff = time.time() - KEEP_SECONDS
    if not os.path.isdir(QUARANTINE_DIR):
        return
    for d in os.listdir(QUARANTINE_DIR):
        path = os.path.join(QUARANTINE_DIR, d)
        if not os.path.isdir(path):
            continue
        for name in os.listdir(path):
            f = os.path.join(path, name)
            if name.endswith('.eml') and os.path.getmtime(f) < cutoff:
                eid = name[:-4]
                os.remove(f)
                r.lrem(f"quarantine:{d}", 0, eid)
                r.delete(f"quarantine:meta:{eid}")
                logging.info(f"Cleaned up expired quarantine {eid}")
        if not os.listdir(path):
            os.rmdir(path)


if __name__ == '__main__':
    cleanup_expired()
