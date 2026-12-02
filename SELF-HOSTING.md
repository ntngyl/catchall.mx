# Running your own catchall

catchall.mx is free, but you can run the same software on your own server: for your own
domains, for a team, or as a fallback if catchall.mx ever goes away. Everything is still
configured with DNS records on each domain; there are still no accounts.

This guide sets up a complete instance on one small server with one script.

> **Status: new (December 2026).** The installer mirrors the configuration of the live
> catchall.mx server, but it has not yet been run end to end on a fresh server. Expect rough
> edges, and please open an issue with the output if a step fails.

## What you need

- **A server with Ubuntu 24.04**, a public IPv4 address and 1 GB of RAM or more
  (2 GB is comfortable). Root access.
- **Outbound port 25 open.** Many cloud providers block it on new accounts; ask them to
  unblock it, or pick a provider that allows mail servers.
- **Reverse DNS (PTR)** for the server's IP, set at your server provider. Receiving mail
  servers distrust mail from an IP whose PTR does not match.
- **A domain for the service itself**, for example `fwd.example.org`. Confirmation emails
  come from it, and forwarded mail that has to be rewritten is sent as it. Use a domain or
  subdomain that has no other email, because its SPF record will list only this server.
- **An inbox of your own** elsewhere (`ADMIN_EMAIL`): `postmaster@` and `abuse@` of the
  service domain forward there.

## 1. Point the server's name at it

At your DNS provider, add an A record for the mail host (by default `mail.<service domain>`):

    A    mail.fwd.example.org    203.0.113.10

and set the PTR of `203.0.113.10` to `mail.fwd.example.org` at your server provider.

## 2. Run the installer

    git clone https://github.com/ntngyl/catchall.mx /opt/catchall
    cd /opt/catchall
    sudo SERVICE_DOMAIN=fwd.example.org ADMIN_EMAIL=you@example.com ./selfhost/install.sh

Optional settings: `MAIL_HOST` (default `mail.<SERVICE_DOMAIN>`), `NAME` (shown in emails and
on the instance page; default the service domain), `SKIP_TLS=1` (no certificate yet).

The installer is safe to run again: it re-applies the configuration and keeps keys and data.
Run it again after changing a setting, and after `git pull` to update.

It installs and configures, from Ubuntu's own packages:

| Part | What it does |
|---|---|
| Postfix + postscreen | Receives mail; refuses known spam sources before they send anything |
| postsrsd | Rewrites the sender of forwarded mail (SRS) so SPF keeps working |
| Policy daemon (`policy_daemon.py`) | Reads each domain's DNS rules and limits while the mail is still being received |
| Forwarder (`forward_email.py`) | Checks the sender, forwards or posts to a webhook, holds suspected forgeries |
| rspamd | Spam scoring in observe-only mode; DKIM signing and ARC sealing for the service domain |
| unbound | A local DNS resolver, so blocklist lookups are not refused |
| Redis | Confirmations, counters and limits (no mail) |
| nginx + Let's Encrypt | The instance page, the domain checker API and confirmation links, on `https://<mail host>/` |
| fail2ban | Blocks repeated failed logins and mail abuse |
| Status check | Every minute; results at `/status.json` |
| Nightly backup | One encrypted file in `/var/backups/catchall/` (see [Backups](#backups)) |

At the end it prints the DNS records to add.

## 3. Add the DNS records for the service domain

The installer prints these with your values filled in:

| Type | Name | Value | Why |
|---|---|---|---|
| A | `mail.fwd.example.org` | the server's IP | where domains send their mail |
| MX | `fwd.example.org` | `10 mail.fwd.example.org` | bounces for forwarded mail come back here |
| TXT | `fwd.example.org` | `v=spf1 ip4:<IP> -all` | lets the server send as the service domain |
| TXT | `mail.fwd.example.org` | `v=spf1 a -all` | SPF for the server's own name |
| TXT | `rs1._domainkey.fwd.example.org` | the DKIM key (printed) | signs confirmation and rewritten mail |
| TXT | `_dmarc.fwd.example.org` | `v=DMARC1; p=none` | start with `p=none`; tighten once mail flows |

If the certificate was skipped because DNS was not ready, run the installer again after the
A record works.

## 4. Forward a domain

On each domain to forward:

    MX    @    10 mail.fwd.example.org
    TXT   @    catchall-forward=you@example.com

Open `https://mail.fwd.example.org/`, check the domain, and send the confirmation email.
After the link in it is clicked, mail is forwarded. All the optional records work as on
catchall.mx: `catchall-route`, `catchall-block`, `catchall-only`, `catchall-limit`,
`catchall-spam`, `catchall-webhook` (see the [record reference](https://catchall.mx/llms-full.txt)
and the [webhook docs](https://catchall.mx/docs/webhooks/)).

## Checking that it works

- `https://<mail host>/status.json`: every check should be `"ok": true`.
- Send a test from the instance page after confirming a domain, or simply send mail to
  an address at the domain from another mailbox.
- Logs: `/var/log/mail.log` (Postfix) and `/var/log/catchall/` (forwarder, policy,
  confirmations). Both are deleted after 7 days.
- Deliverability: send a message to the [catchall.mx email tester](https://catchall.mx/tools/email-tester/)
  from the service domain to see SPF, DKIM, DMARC and reverse DNS as receivers see them.

## Backups

Every night at 02:30 UTC the server writes `/var/backups/catchall/catchall-backup.tar.gpg`:
Redis (confirmations, blocks, limits) and all configuration and keys, encrypted with the
passphrase in `/root/.catchall-backup-passphrase`. **Copy that passphrase somewhere safe**;
without it the backup cannot be opened. Mail is never in the backup.

The backup is meant to be pulled by another machine, so this server never holds credentials
for the backup storage. On the backup machine, create a key and allow it on this server for
the read-only `bkpull` user:

    # on this server, as root (replace the key and the backup machine's IP)
    install -d -m 700 -o bkpull -g bkpull /var/lib/bkpull/.ssh
    echo 'from="198.51.100.7",restrict,command="/usr/bin/rrsync -ro /var/backups/catchall/" ssh-ed25519 AAAA... backup' \
        > /var/lib/bkpull/.ssh/authorized_keys
    chown bkpull:bkpull /var/lib/bkpull/.ssh/authorized_keys; chmod 600 /var/lib/bkpull/.ssh/authorized_keys

    # on the backup machine, daily
    rsync -a -e "ssh -i ~/.ssh/catchall_pull" bkpull@mail.fwd.example.org:/ /backups/catchall/$(date +%F)/

To restore, see `config/backup/RESTORE.md`.

## Privacy defaults

The instance keeps what the public service keeps, and no more: mail passes through, mail-server
logs last 7 days, the website log stores shortened IP addresses, the system journal is limited to
7 days, and the spam filter keeps no scan history. If you change any of this, tell your users.

## Not included yet

- The visitor statistics and quarantine dashboard of catchall.mx (admin pages). Quarantined
  mail is still held 7 days and deleted.
- The catchall.mx website itself (guides, tools, blog). An instance has a single page with the
  setup steps and a domain checker.
- IPv6 for sending. The installer uses IPv4 only, as catchall.mx does.

## Updating

    cd /opt/catchall && git pull && sudo ./selfhost/install.sh

## Getting help

Open an issue on [GitHub](https://github.com/ntngyl/catchall.mx/issues). For security problems,
email `postmaster@catchall.mx` rather than opening a public issue.
