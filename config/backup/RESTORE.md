# Restoring catchall.mx from a backup

The backup is one file, `catchall-backup.tar.gpg`, encrypted with the passphrase kept in
`/root/.catchall-backup-passphrase` on the old server (and wherever the owner saved a copy).

## 1. Decrypt and unpack (on any machine)

    gpg --decrypt catchall-backup.tar.gpg > bundle.tar      # asks for the passphrase
    mkdir restore && tar -xf bundle.tar -C restore
    cat restore/MANIFEST.txt                                # date, Redis key count, file list

`restore/files.tar.gz` holds the configuration and keys, with their original paths.
`restore/redis-dump.rdb` is the Redis data.

## 2. New server

1. Ubuntu 24.04. Install: `postfix postsrsd redis-server rspamd nginx certbot python3-certbot-nginx
   python3-flask python3-redis python3-dnspython python3-dkim gunicorn fail2ban rsync`.
2. `git clone https://github.com/ntngyl/catchall.mx /opt/catchall`
3. Stop the services: `systemctl stop postfix nginx redis-server rspamd`
4. Unpack the files over the new system: `tar -xzf restore/files.tar.gz -C /`
   (review `/etc/ssh/sshd_config.d` and `/etc/postfix/main.cf` for the new hostname/IP first).
5. Redis: with redis stopped, delete `/var/lib/redis/appendonlydir`, copy `redis-dump.rdb` to
   `/var/lib/redis/dump.rdb` (owner redis:redis), start redis, check `redis-cli dbsize` matches
   the manifest, then `redis-cli config set appendonly yes` (writes a fresh append-only file).
6. Recreate the service users if missing: `catchall` (groups adm, systemd-journal) and `bkpull`.
7. `systemctl daemon-reload` and start: redis-server, rspamd, postsrsd, postfix, nginx,
   catchall-web, catchall-policy, and the timers (catchall-*.timer).
8. Point DNS (`mail.catchall.mx`, `catchall.mx`, `www`) at the new IP; set reverse DNS (PTR)
   for the new IP to `mail.catchall.mx`; update the SPF record `v=spf1 ip4:<new IP> -all`.
9. Run `/root/post-reboot-check.sh` if it was restored, then send a test from the homepage.

Mail is never in the backup (by design): anything that was in the queue or quarantine on the
old server is gone, and senders retry mail that was not accepted yet.
