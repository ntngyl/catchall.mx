#!/bin/bash
# catchall self-hosted install: a catch-all email forwarder configured by DNS records.
#
#   sudo SERVICE_DOMAIN=fwd.example.org ADMIN_EMAIL=you@example.com ./selfhost/install.sh
#
# Fresh Ubuntu 24.04 server with a public IPv4 address and outbound port 25 open.
# Safe to run again: it re-applies the configuration and keeps keys and data.
# Read SELF-HOSTING.md first; it lists the DNS records and what each step does.
#
# Settings (environment variables, or kept from /etc/catchall/catchall.conf on a re-run):
#   SERVICE_DOMAIN  domain the service sends from (verify@, forwarded@). Use a domain or
#                   subdomain that has no other mail, e.g. fwd.example.org.      (required)
#   ADMIN_EMAIL     your own address: postmaster@/abuse@ forward here, and Let's Encrypt
#                   uses it for certificate notices.                              (required)
#   MAIL_HOST       host name users point their MX at.     default: mail.$SERVICE_DOMAIN
#   NAME            name shown in emails and on the page.   default: $SERVICE_DOMAIN
#   REPO            git repository to install from. default: https://github.com/ntngyl/catchall.mx
#   SKIP_TLS=1      do not request a Let's Encrypt certificate (e.g. DNS not ready yet)
set -euo pipefail

APP=/opt/catchall
CONF=/etc/catchall/catchall.conf
REPO=${REPO:-https://github.com/ntngyl/catchall.mx}
say()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
note() { printf '   %s\n' "$*"; }
die()  { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- preflight
[ "$(id -u)" = 0 ] || die "run as root (sudo)."
. /etc/os-release
[ "${ID:-}" = ubuntu ] && [ "${VERSION_ID:-}" = "24.04" ] || die "this installer supports Ubuntu 24.04 only (found ${PRETTY_NAME:-unknown})."

conf_get() { [ -f "$CONF" ] && sed -n "s/^$1=//p" "$CONF" | tail -1 || true; }
SERVICE_DOMAIN=${SERVICE_DOMAIN:-$(conf_get SERVICE_DOMAIN)}
ADMIN_EMAIL=${ADMIN_EMAIL:-$(conf_get ADMIN_EMAIL)}
[ -n "$SERVICE_DOMAIN" ] || die "set SERVICE_DOMAIN, e.g. SERVICE_DOMAIN=fwd.example.org"
[ -n "$ADMIN_EMAIL" ] || die "set ADMIN_EMAIL to your own address"
SERVICE_DOMAIN=$(echo "$SERVICE_DOMAIN" | tr 'A-Z' 'a-z')
MAIL_HOST=$(echo "${MAIL_HOST:-$(conf_get MAIL_HOST)}" | tr 'A-Z' 'a-z'); MAIL_HOST=${MAIL_HOST:-mail.$SERVICE_DOMAIN}
NAME=${NAME:-$(conf_get NAME)}; NAME=${NAME:-$SERVICE_DOMAIN}
WEB_URL="https://$MAIL_HOST"
[[ "$SERVICE_DOMAIN" =~ ^[a-z0-9.-]+\.[a-z]{2,}$ ]] || die "SERVICE_DOMAIN '$SERVICE_DOMAIN' is not a domain name"
[[ "$ADMIN_EMAIL" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[a-z]{2,}$ ]] || die "ADMIN_EMAIL '$ADMIN_EMAIL' is not an email address"
case "$ADMIN_EMAIL" in *@"$SERVICE_DOMAIN"|*@"$MAIL_HOST") die "ADMIN_EMAIL must be a mailbox elsewhere, not at $SERVICE_DOMAIN (mail to it would loop)";; esac

PUBLIC_IP=$(curl -4 -fsS --max-time 10 https://api.ipify.org || true)
[ -n "$PUBLIC_IP" ] || PUBLIC_IP=$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')

say "Installing catchall: $NAME"
note "service domain: $SERVICE_DOMAIN    mail host: $MAIL_HOST    public IPv4: $PUBLIC_IP"
note "admin inbox:    $ADMIN_EMAIL"

# ---------------------------------------------------------------- packages
say "Packages"
export DEBIAN_FRONTEND=noninteractive
echo "postfix postfix/main_mailer_type select Internet Site" | debconf-set-selections
echo "postfix postfix/mailname string $MAIL_HOST" | debconf-set-selections
apt-get update -qq
apt-get install -y -qq postfix postsrsd redis-server rspamd unbound nginx certbot python3-certbot-nginx \
    python3-flask python3-redis python3-dnspython python3-dkim python3-requests python3-cryptography \
    fail2ban git rsync gnupg curl netcat-openbsd dnsutils ssl-cert publicsuffix >/dev/null
note "done"

# ---------------------------------------------------------------- code
say "Code in $APP"
if [ -d "$APP/.git" ]; then
    git -C "$APP" pull -q --ff-only || note "git pull skipped (local changes); using the code as it is"
else
    git clone -q "$REPO" "$APP"
fi
chmod 755 "$APP" "$APP"/*.py
T="$APP/selfhost/templates"
sedq() { printf '%s' "$1" | sed -e 's/[\\|&]/\\&/g'; }    # escape for a sed replacement
render() {   # render TEMPLATE > FILE, replacing @VARS@
    sed -e "s|@SERVICE_DOMAIN@|$(sedq "$SERVICE_DOMAIN")|g" -e "s|@MAIL_HOST@|$(sedq "$MAIL_HOST")|g" \
        -e "s|@NAME@|$(sedq "$NAME")|g" -e "s|@ADMIN_EMAIL@|$(sedq "$ADMIN_EMAIL")|g" \
        -e "s|@TLS_CERT@|$(sedq "${TLS_CERT:-}")|g" -e "s|@TLS_KEY@|$(sedq "${TLS_KEY:-}")|g" "$1"
}

# ---------------------------------------------------------------- users, folders, settings
say "Users, folders and settings"
id catchall >/dev/null 2>&1 || useradd --system --home-dir /nonexistent --shell /usr/sbin/nologin catchall
usermod -aG adm,systemd-journal catchall
usermod -aG nogroup www-data            # the web app reads the webhook key and quarantine
id bkpull >/dev/null 2>&1 || adduser --system --group --home /var/lib/bkpull --shell /bin/sh bkpull >/dev/null

install -d -m 755 -o root -g root /etc/catchall /etc/catchall/dkim /var/log/catchall /var/www/catchall
install -d -m 755 -o nobody -g nogroup /var/spool/catchall /var/spool/catchall/queue
install -d -m 2770 -o nobody -g nogroup /var/spool/catchall/quarantine
install -d -m 2750 -o www-data -g nogroup "$APP/dkim_keys"
install -d -m 755 -o catchall -g catchall /var/lib/catchall-status
install -d -m 750 -o root -g bkpull /var/backups/catchall
for f in forwarder quarantine queue cleanup; do touch /var/log/catchall/$f.log; chown nobody:nogroup /var/log/catchall/$f.log; done
for f in policy bounce_monitor; do touch /var/log/catchall/$f.log; chown catchall:catchall /var/log/catchall/$f.log; done
for f in verification dkim; do touch /var/log/catchall/$f.log; chown www-data:www-data /var/log/catchall/$f.log; done
chmod 664 /var/log/catchall/quarantine.log

cat > "$CONF" <<EOF
# catchall instance settings (read by $APP/settings.py). Re-run install.sh after changing them.
SERVICE_DOMAIN=$SERVICE_DOMAIN
MAIL_HOST=$MAIL_HOST
WEB_URL=$WEB_URL
NAME=$NAME
ADMIN_EMAIL=$ADMIN_EMAIL
EOF
chmod 644 "$CONF"

if [ ! -s /etc/catchall/webhook.key ]; then
    head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > /etc/catchall/webhook.key
fi
chown root:nogroup /etc/catchall/webhook.key; chmod 640 /etc/catchall/webhook.key
note "done"

# ---------------------------------------------------------------- DNS resolver
say "Local DNS resolver (unbound)"
render "$T/unbound.conf" > /etc/unbound/unbound.conf.d/catchall.conf
systemctl enable -q --now unbound; systemctl restart unbound
if [ -L /etc/resolv.conf ] || ! grep -q '^nameserver 127.0.0.1' /etc/resolv.conf; then
    rm -f /etc/resolv.conf
    printf 'nameserver 127.0.0.1\nnameserver 1.1.1.1\noptions timeout:2 attempts:2\n' > /etc/resolv.conf
fi
note "blocklist lookups go through this server's own resolver (public resolvers get refused)"

# ---------------------------------------------------------------- Redis
say "Redis"
sed -i -E 's/^#?\s*appendonly .*/appendonly yes/; s/^#?\s*appendfsync .*/appendfsync everysec/' /etc/redis/redis.conf
systemctl enable -q --now redis-server; systemctl restart redis-server
note "done"

# ---------------------------------------------------------------- DKIM key for the service domain
say "DKIM key for $SERVICE_DOMAIN"
KEY=/var/lib/rspamd/dkim/$SERVICE_DOMAIN.rs1.key
install -d -m 755 -o _rspamd -g _rspamd /var/lib/rspamd/dkim
if [ ! -s "$KEY" ]; then
    rspamadm dkim_keygen -s rs1 -d "$SERVICE_DOMAIN" -b 2048 -k "$KEY" > "/var/lib/rspamd/dkim/$SERVICE_DOMAIN.rs1.txt"
    chown _rspamd:_rspamd "$KEY" "/var/lib/rspamd/dkim/$SERVICE_DOMAIN.rs1.txt"; chmod 600 "$KEY"
fi
# copies for the accounts that sign rewritten forwards (Postfix pipe: nobody; web app: www-data)
install -m 400 -o nobody -g root "$KEY" /etc/catchall/dkim/rs1.nobody.key
install -m 400 -o www-data -g root "$KEY" /etc/catchall/dkim/rs1.www-data.key
note "done"

# ---------------------------------------------------------------- rspamd
say "Spam filter (rspamd, observe-only)"
for f in "$T"/rspamd/*; do render "$f" > "/etc/rspamd/local.d/$(basename "$f")"; done
rspamadm configtest >/dev/null || die "rspamd configuration test failed"
systemctl enable -q --now rspamd; systemctl restart rspamd
note "scores and adds headers; it never rejects (actions.conf)"

# ---------------------------------------------------------------- Postfix and SRS
say "Postfix and SRS"
sed -i -E "s/^SRS_DOMAIN=.*/SRS_DOMAIN=$SERVICE_DOMAIN/" /etc/default/postsrsd
grep -q '^SRS_DOMAIN=' /etc/default/postsrsd || echo "SRS_DOMAIN=$SERVICE_DOMAIN" >> /etc/default/postsrsd
systemctl enable -q --now postsrsd; systemctl restart postsrsd

echo '/^.*$/ OK' > /etc/postfix/virtual_domains
echo '/^.*@.*$/ dummy' > /etc/postfix/virtual_mailbox
{
    echo "# Service addresses of $SERVICE_DOMAIN (RFC 5321 requires postmaster@)"
    for a in postmaster abuse privacy; do echo "$a@$SERVICE_DOMAIN    $ADMIN_EMAIL"; done
    for a in postmaster abuse; do echo "$a@$MAIL_HOST    $ADMIN_EMAIL"; done
} > /etc/postfix/catchall_aliases
echo "$ADMIN_EMAIL    smtp:" > /etc/postfix/catchall_transport
postmap /etc/postfix/catchall_aliases /etc/postfix/catchall_transport

TLS_CERT=/etc/ssl/certs/ssl-cert-snakeoil.pem; TLS_KEY=/etc/ssl/private/ssl-cert-snakeoil.key
if [ -s "/etc/letsencrypt/live/$MAIL_HOST/fullchain.pem" ]; then
    TLS_CERT=/etc/letsencrypt/live/$MAIL_HOST/fullchain.pem; TLS_KEY=/etc/letsencrypt/live/$MAIL_HOST/privkey.pem
fi
postconf -e \
    "myhostname = $MAIL_HOST" "mydomain = $SERVICE_DOMAIN" 'myorigin = $mydomain' 'mydestination =' 'relay_domains =' \
    'inet_interfaces = all' 'inet_protocols = ipv4' 'mynetworks = 127.0.0.0/8 [::1]/128' \
    'maillog_file = /var/log/mail.log' 'message_size_limit = 20971520' \
    'virtual_mailbox_domains = regexp:/etc/postfix/virtual_domains' 'virtual_mailbox_maps = regexp:/etc/postfix/virtual_mailbox' \
    'virtual_transport = catchall-pipe' 'catchall-pipe_destination_recipient_limit = 1' \
    'virtual_alias_maps = hash:/etc/postfix/catchall_aliases' 'transport_maps = hash:/etc/postfix/catchall_transport' \
    'sender_canonical_maps = tcp:localhost:10001' 'sender_canonical_classes = envelope_sender' \
    'recipient_canonical_maps = tcp:localhost:10002' 'recipient_canonical_classes = envelope_recipient, header_recipient' \
    'smtpd_milters = inet:127.0.0.1:11332' 'milter_default_action = accept' 'milter_protocol = 6' \
    'milter_mail_macros = i {mail_addr} {client_addr} {client_name} {auth_authen}' \
    'smtpd_helo_required = yes' 'smtpd_helo_restrictions = permit_mynetworks, reject_invalid_helo_hostname' \
    'smtpd_sender_restrictions = permit_mynetworks, reject_non_fqdn_sender' \
    'smtpd_relay_restrictions = permit_mynetworks, reject_unauth_destination' \
    'smtpd_recipient_restrictions = permit_mynetworks, check_policy_service inet:127.0.0.1:10032' \
    "smtpd_tls_cert_file = $TLS_CERT" "smtpd_tls_key_file = $TLS_KEY" 'smtpd_tls_security_level = may' 'smtp_tls_security_level = may' \
    'postscreen_access_list = permit_mynetworks' 'postscreen_greet_action = enforce' 'postscreen_dnsbl_action = enforce' \
    'postscreen_dnsbl_threshold = 3' \
    'postscreen_dnsbl_sites = bl.spamcop.net*2 psbl.surriel.com*2 bl.mailspike.net*2 dnsbl.dronebl.org*1 zen.spamhaus.org=127.0.0.[2..11]*0'
echo "$MAIL_HOST" > /etc/mailname

# master.cf: postscreen on port 25, plus the pipe and two local-only listeners (one block, replaced on re-run)
MC=/etc/postfix/master.cf
sed -i '/^# --- catchall: begin/,/^# --- catchall: end ---/d' "$MC"
sed -i -E 's/^smtp(\s+)inet(\s+)n(\s+)-(\s+)y(\s+)-(\s+)-(\s+)smtpd$/smtp      inet  n       -       y       -       1       postscreen/' "$MC"
grep -qE '^smtpd\s+pass' "$MC" || sed -i '/postscreen$/a smtpd     pass  -       -       y       -       -       smtpd\ndnsblog   unix  -       -       y       -       0       dnsblog\ntlsproxy  unix  -       -       y       -       0       tlsproxy' "$MC"
cat "$T/master.cf.append" >> "$MC"
postfix check || die "postfix configuration check failed"
note "done"

# ---------------------------------------------------------------- services
say "catchall services"
cp "$APP"/config/systemd/catchall-{web,policy,bounce-monitor,quarantine-cleanup,status,backup}.service /etc/systemd/system/
cp "$APP"/config/systemd/catchall-{bounce-monitor,quarantine-cleanup,status,backup}.timer /etc/systemd/system/
for d in "$APP"/config/systemd/catchall-*.service.d; do
    n=$(basename "$d"); [ "$n" = catchall-stats.service.d ] && continue
    install -d "/etc/systemd/system/$n"; cp "$d"/*.conf "/etc/systemd/system/$n/"
done
install -m 750 "$APP/config/backup/catchall-backup-prepare" /usr/local/sbin/catchall-backup-prepare
[ -s /root/.catchall-backup-passphrase ] || (umask 077; head -c 32 /dev/urandom | base64 | tr -d '/+=' | cut -c1-40 > /root/.catchall-backup-passphrase)
install -m 640 -o root -g bkpull "$APP/config/backup/RESTORE.md" /var/backups/catchall/RESTORE.txt
cp "$APP/config/cron" /etc/cron.d/catchall; chmod 644 /etc/cron.d/catchall
systemctl daemon-reload
systemctl enable -q --now catchall-policy catchall-web
systemctl restart catchall-policy catchall-web
systemctl enable -q --now catchall-bounce-monitor.timer catchall-quarantine-cleanup.timer catchall-status.timer catchall-backup.timer
systemctl restart postfix
note "done"

# ---------------------------------------------------------------- logs and privacy
say "Logs (7 days for mail, shortened IPs for the website)"
sed -n '1,/^}/p' "$APP/config/logrotate" > /etc/logrotate.d/catchall
sed -n '/^# Zero-data-retention policy: Postfix log/,$p' "$APP/config/logrotate" > /etc/logrotate.d/catchall-maillog
sed -i 's|^\*\.\*;auth,authpriv\.none\t\t-/var/log/syslog|*.*;auth,authpriv.none;mail.none\t\t-/var/log/syslog|' /etc/rsyslog.d/50-default.conf
install -d /etc/systemd/journald.conf.d; cp "$APP/config/journald/retention.conf" /etc/systemd/journald.conf.d/
systemctl restart rsyslog systemd-journald
render "$T/fail2ban-jail.local" > /etc/fail2ban/jail.local
systemctl enable -q --now fail2ban; systemctl restart fail2ban
note "done"

# ---------------------------------------------------------------- website and TLS
say "Website and TLS certificate for $MAIL_HOST"
render "$T/index.html" > /var/www/catchall/index.html
cp "$APP/config/nginx/stats-log.conf" /etc/nginx/conf.d/stats-log.conf
rm -f /etc/nginx/sites-enabled/default
render "$T/nginx-site.conf" > /etc/nginx/sites-available/catchall
ln -sf /etc/nginx/sites-available/catchall /etc/nginx/sites-enabled/catchall
nginx -t -q && systemctl reload nginx

if [ "${SKIP_TLS:-0}" != 1 ] && [ ! -s "/etc/letsencrypt/live/$MAIL_HOST/fullchain.pem" ]; then
    if [ "$(dig +short A "$MAIL_HOST" @1.1.1.1 | tail -1)" = "$PUBLIC_IP" ]; then
        certbot certonly --webroot -w /var/www/catchall -d "$MAIL_HOST" -m "$ADMIN_EMAIL" --agree-tos -n -q \
            && note "certificate issued" || note "certificate request failed: re-run install.sh once DNS is right"
    else
        note "skipped: $MAIL_HOST does not point to $PUBLIC_IP yet. Add the A record, then run install.sh again."
    fi
fi
if [ -s "/etc/letsencrypt/live/$MAIL_HOST/fullchain.pem" ]; then
    TLS_CERT=/etc/letsencrypt/live/$MAIL_HOST/fullchain.pem; TLS_KEY=/etc/letsencrypt/live/$MAIL_HOST/privkey.pem
    postconf -e "smtpd_tls_cert_file = $TLS_CERT" "smtpd_tls_key_file = $TLS_KEY"
    render "$T/nginx-site.conf" > /etc/nginx/sites-available/catchall
    printf '#!/bin/sh\nsystemctl reload nginx postfix\n' > /etc/letsencrypt/renewal-hooks/deploy/catchall-reload
    chmod 755 /etc/letsencrypt/renewal-hooks/deploy/catchall-reload
    nginx -t -q && systemctl reload nginx; systemctl reload postfix
fi

# ---------------------------------------------------------------- self-check
say "Self-check"
sleep 3
systemctl start catchall-status.service || true
ok=1
for s in postfix postsrsd redis-server rspamd unbound nginx catchall-policy catchall-web; do
    if systemctl is-active -q "$s"; then note "ok      $s"; else note "FAILED  $s"; ok=0; fi
done
python3 -c "import json;d=json.load(open('/var/lib/catchall-status/status.json'));[print('   ', 'ok     ' if c['ok'] else 'FAILED ', c['name']) for c in d['checks']]" || ok=0

# ---------------------------------------------------------------- DNS records to add
DKIM_TXT=$(tr -d '\n' < "/var/lib/rspamd/dkim/$SERVICE_DOMAIN.rs1.txt" | sed -E 's/.*\( *"//; s/" *\).*//; s/"[[:space:]]*"//g')
cat <<EOF

=====================================================================
 DNS records for $SERVICE_DOMAIN  (add them at your DNS provider)
=====================================================================
 A     $MAIL_HOST                      $PUBLIC_IP
 MX    $SERVICE_DOMAIN                 10 $MAIL_HOST
 TXT   $SERVICE_DOMAIN                 v=spf1 ip4:$PUBLIC_IP -all
 TXT   $MAIL_HOST                      v=spf1 a -all
 TXT   rs1._domainkey.$SERVICE_DOMAIN  $DKIM_TXT
 TXT   _dmarc.$SERVICE_DOMAIN          v=DMARC1; p=none

 At your server provider: reverse DNS (PTR) of $PUBLIC_IP -> $MAIL_HOST
 Port 25 outbound must be open; many providers block it until you ask.

 Then, for each domain you want to forward:
 MX    @   10 $MAIL_HOST
 TXT   @   catchall-forward=you@example.com

 Check a domain:   $WEB_URL/
 Settings:         $CONF        Guide: $APP/SELF-HOSTING.md
 Backup passphrase (keep a copy elsewhere): /root/.catchall-backup-passphrase
=====================================================================
EOF
[ $ok = 1 ] && echo "Install finished." || { echo "Install finished with problems: see FAILED above."; exit 1; }
