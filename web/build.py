#!/usr/bin/env python3
"""
Builds the static guide and tool pages of catchall.mx.

    python3 web/build.py          (writes into web/guides, web/tools, sitemap.xml, robots.txt)

The homepage (index.html) and the record builder (setup/index.html) are written
by hand and are not touched. Provider details here must stay in step with the
PROVIDERS table in setup/index.html; both were checked against the providers'
own help pages in November 2026.
"""
import html
import json
import os
import shutil
import re
from datetime import date

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = 'https://catchall.mx'
MX_HOST = 'mail.catchall.mx'
CSS_VERSION = "9"
esc = html.escape

FAVICON = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' "
           "rx='7' fill='%230a0a0a'/%3E%3Cpath d='M8 12l8 6 8-6' fill='none' stroke='%23ffffff' stroke-width='2.4' "
           "stroke-linecap='round' stroke-linejoin='round'/%3E%3Crect x='8' y='10' width='16' height='12' rx='2' fill='none' "
           "stroke='%23ffffff' stroke-width='2.4'/%3E%3C/svg%3E")

written = []
unlisted = set()   # pages kept out of the sitemap (noindex)


def crumbs_ld(items):
    """BreadcrumbList for (name, path) pairs, path like '/tools/'."""
    return {'@context': 'https://schema.org', '@type': 'BreadcrumbList',
            'itemListElement': [{'@type': 'ListItem', 'position': i, 'name': n, 'item': SITE + h}
                                for i, (n, h) in enumerate(items, 1)]}


def tool_ld(name, path, description):
    return {'@context': 'https://schema.org', '@type': 'WebApplication', 'name': name, 'url': f'{SITE}{path}',
            'description': description, 'applicationCategory': 'DeveloperApplication', 'operatingSystem': 'Any',
            'isAccessibleForFree': True, 'offers': {'@type': 'Offer', 'price': '0', 'priceCurrency': 'USD'},
            'publisher': {'@type': 'Organization', 'name': 'catchall.mx', 'url': SITE + '/'}}


def faq(items):
    """Visible Q&A section plus its FAQPage data. items = [(question, answer_html), ...]."""
    html_ = ''.join(f'\n                <h3>{q}</h3>\n                <p>{a}</p>' for q, a in items)
    ld = {'@context': 'https://schema.org', '@type': 'FAQPage',
          'mainEntity': [{'@type': 'Question', 'name': re.sub(r'<[^>]+>', '', q),
                          'acceptedAnswer': {'@type': 'Answer', 'text': re.sub(r'<[^>]+>', '', a)}} for q, a in items]}
    return sec('Questions', html_), ld


def page(path, title, description, body, here='', ld=(), index=True):
    """Write one page. path is like 'tools/mx-lookup' (no slashes at the ends)."""
    url = f'{SITE}/{path}/'
    scripts = ''.join(f'\n    <script type="application/ld+json">{json.dumps(x, ensure_ascii=False).replace("</", "<\\/")}</script>'
                      for x in ld)
    nav = ''.join(f'<a href="{h}"{" class=here" if key == here else ""}>{label}</a>'
                  for key, h, label in (('home', '/#setup', 'How it works'), ('guides', '/guides/', 'Setup guides'),
                                        ('tools', '/tools/', 'DNS tools'), ('blog', '/blog/', 'Blog')))
    doc = f'''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{esc(title)}</title>
    <meta name="description" content="{esc(description)}">
    <meta name="robots" content="{'index, follow' if index else 'noindex, follow'}">
    <link rel="canonical" href="{url}">
    <meta property="og:type" content="article">
    <meta property="og:url" content="{url}">
    <meta property="og:title" content="{esc(title)}">
    <meta property="og:description" content="{esc(description)}">
    <meta property="og:image" content="{SITE}/og-image.png">
    <meta property="og:site_name" content="CatchAll.mx">
    <meta name="twitter:card" content="summary_large_image">
    <link rel="icon" type="image/svg+xml" href="{FAVICON}">
    <link rel="alternate" type="application/rss+xml" title="catchall.mx blog" href="/blog/feed.xml">
    <link rel="stylesheet" href="/site.css?v={CSS_VERSION}">{scripts}
</head>
<body>
    <header class="top">
        <div class="wrap">
            <a class="logo" href="/"><i></i>catchall.mx</a>
            <nav>{nav}<a class="cta" href="/setup/">Record builder</a></nav>
        </div>
    </header>
    <main>
{body}
    </main>
    <footer>
        <div class="wrap">
            <span>catchall.mx is a small, free email forwarder.</span>
            <nav>
                <a href="/guides/">Setup guides</a>
                <a href="/tools/">DNS tools</a>
                <a href="/blog/">Blog</a>
                <a href="/compare/">Compare</a>
                <a href="/setup/">Record builder</a>
                <a href="/status/">Status</a>
                <a href="/privacy/">Privacy</a>
                <a href="/report">Report abuse</a>
                <a href="https://github.com/ntngyl/catchall.mx" target="_blank" rel="noopener">Source</a>
            </nav>
        </div>
    </footer>
    <script src="/tools.js?v={CSS_VERSION}" defer></script>
</body>
</html>
'''
    target = os.path.join(ROOT, path)
    os.makedirs(target, exist_ok=True)
    with open(os.path.join(target, 'index.html'), 'w') as f:
        f.write(doc)
    written.append(path)
    if not index:
        unlisted.add(path)


def head(crumbs, h1, lede, extra=''):
    trail = ' / '.join(f'<a href="{h}">{esc(t)}</a>' for t, h in crumbs)
    return f'''        <section class="head"><div class="wrap">
            <p class="crumbs">{trail}</p>
            <h1>{h1}</h1>
            <p class="lede">{lede}</p>
{extra}
        </div></section>'''


def sec(title, body, small=''):
    sm = f'<small>{small}</small>' if small else ''
    return f'''        <section class="sec"><div class="wrap">
            <h2>{title}{sm}</h2>
            <div class="body">
{body}
            </div>
        </div></section>'''


def links(items):
    return '<ul class="links">' + ''.join(
        f'<li><a href="{h}"><b>{esc(t)}</b><span>{esc(d)}</span><i>→</i></a></li>' for t, d, h in items) + '</ul>'


# ------------------------------------------------------------------ DNS tools

def tool_box(tool, button, selector=False):
    sel = ('<input type="text" id="selector" class="narrow" placeholder="selector (optional)" '
           'autocomplete="off" autocapitalize="none" spellcheck="false" aria-label="DKIM selector">') if selector else ''
    return f'''            <div class="check" data-tool="{tool}" style="margin-top:30px">
                <label for="domain">Domain to look up</label>
                <div class="input-group">
                    <input type="text" id="domain" placeholder="example.com" autocomplete="off" autocapitalize="none" spellcheck="false">
                    {sel}<button class="btn">{button}</button>
                </div>
                <div id="out" aria-live="polite"></div>
                <p class="foot">Reads public DNS only. Lookups are not saved, and there is nothing to sign up for.</p>
            </div>'''


TOOLS = [
    ('Email DNS check', 'MX, SPF, DKIM and DMARC for a domain in one go.', '/tools/'),
    ('MX lookup', 'Which servers receive mail for a domain, and whether they resolve.', '/tools/mx-lookup/'),
    ('SPF checker', 'Reads the SPF record term by term and counts its DNS lookups.', '/tools/spf-checker/'),
    ('DKIM checker', 'Finds a domain\'s DKIM keys and checks they are usable.', '/tools/dkim-checker/'),
    ('DMARC checker', 'Shows the DMARC policy and what it does to forged mail.', '/tools/dmarc-checker/'),
    ('Email tester', 'Send a real email to a test address and see SPF, DKIM, DMARC and its spam score.', '/tools/email-tester/'),
]


def other_tools(current):
    return sec('More tools', links([t for t in TOOLS if t[2] != current]
                                   + [('Free email forwarding', 'Every address at your domain, delivered to the inbox you already use.', '/')]))


def build_tools():
    crumb = [('catchall.mx', '/'), ('DNS tools', '/tools/')]

    # ---- all-in-one
    body = head(crumb[:1], 'Email DNS checker: MX, SPF, DKIM and DMARC',
                'One lookup for the four things that decide whether a domain\'s email works and is trusted: '
                'MX, SPF, DKIM and DMARC. Each problem comes with what to change.',
                tool_box('all', 'Check domain'))
    body += sec('The four records', '''
                <h3>MX: where mail is delivered</h3>
                <p>MX records name the servers that accept mail for the domain. No MX record, or one pointing at a host that does not exist, and incoming mail bounces.</p>
                <h3>SPF: which servers may send</h3>
                <p>An SPF record is a list of the servers allowed to send mail using the domain. Receivers compare the sending server against it.</p>
                <h3>DKIM: a signature on each message</h3>
                <p>The sending service signs every message, and publishes the public key in DNS so receivers can check the message was not altered or forged.</p>
                <h3>DMARC: what to do with failures</h3>
                <p>DMARC tells receivers what to do when a message passes neither SPF nor DKIM for your domain: deliver it anyway, put it in spam, or refuse it. It also asks them to send you reports.</p>''',
                'What each one is for.')
    body += sec('Tools', links(TOOLS[1:] + [('Record builder', 'Works out the exact records for catchall.mx forwarding at your DNS provider.', '/setup/')]),
                'One page per record type, with more detail.')
    body += sec('About these tools', '''
                <p>They are part of <a href="/">catchall.mx</a>, a free service that forwards every address at your domain to an inbox you already have. The same checks run on our own mail server all day, so we made them usable for any domain.</p>
                <p class="soft">Lookups go from our server straight to public DNS. We do not keep a history of what was looked up.</p>''')
    d = ('Free check of a domain\'s email DNS records. Tests MX, SPF, DKIM and DMARC together and explains '
         'every problem in plain words, with the fix. No sign-up.')
    page('tools', 'Email DNS Checker: Test MX, SPF, DKIM and DMARC Records', d, body, 'tools',
         ld=[tool_ld('Email DNS checker', '/tools/', d), crumbs_ld([('catchall.mx', '/'), ('DNS tools', '/tools/')])])

    # ---- MX
    body = head(crumb, 'MX record lookup',
                'See which mail servers receive email for a domain, in the order they are tried, and whether each one actually resolves.',
                tool_box('mx', 'Look up MX'))
    body += sec('Reading the result', '''
                <p>Each MX record has a number and a host name. The number is the priority: sending servers try the lowest number first and move to the next only if that one does not answer.</p>
                <p>The host name must be a name, not an IP address, and it must resolve to an address itself. The tool checks both and names the mail service when it recognises it.</p>''')
    body += sec('Common problems', '''
                <h3>Records for two different mail services</h3>
                <p>This happens when a new service is added without removing the old one. Mail then lands at whichever server answers, so some arrives and some seems to vanish. Keep one service's records.</p>
                <h3>The MX host does not exist</h3>
                <p>Usually a typo, or a trailing part of your own domain added by the DNS provider (<code>mail.example.net.yourdomain.com</code>). Some providers need a dot at the end of the host name to prevent that.</p>
                <h3>No MX record at all</h3>
                <p>Senders fall back to the domain's website address, which normally does not accept mail. If the domain should receive mail, it needs an MX record.</p>
                <h3>A change does not show yet</h3>
                <p>DNS answers are cached for as long as the record's TTL says, often an hour. This tool asks fresh each time the cache allows, but your own computer or provider may keep the old answer longer.</p>''')
    q_html, q_ld = faq([
        ('How do I find which mail server a domain uses?',
         'Enter the domain above. The MX records list its mail servers, and the tool names the mail service (Google Workspace, Microsoft 365, Zoho and others) when it recognises the host.'),
        ('What does the number in an MX record mean?',
         'It is the priority. Lower numbers are tried first; higher numbers are backups used only when the first server does not answer. Two records with the same number share the load.'),
        ('How long does an MX record change take to work?',
         'Usually minutes. A server that looked up the old record keeps it until its TTL runs out, which is often one hour and sometimes a day.'),
        ('Can an MX record point to an IP address?',
         'No. It must name a host, and that host needs its own A or AAAA record with the address. Some senders accept an IP anyway, but many refuse it.'),
    ])
    body += q_html
    body += other_tools('/tools/mx-lookup/')
    d = ('Free MX record lookup. Shows the mail servers for any domain in priority order, checks that each one resolves, '
         'and flags records left over from another mail service.')
    page('tools/mx-lookup', 'MX Lookup: Check a Domain\'s MX Records and Mail Servers', d, body, 'tools',
         ld=[tool_ld('MX record lookup', '/tools/mx-lookup/', d), q_ld,
             crumbs_ld([('catchall.mx', '/'), ('DNS tools', '/tools/'), ('MX lookup', '/tools/mx-lookup/')])])

    # ---- SPF
    body = head(crumb, 'SPF record checker',
                'Test and validate a domain\'s SPF record. It is read one term at a time, says what each part allows, and counts the DNS lookups against the limit of 10.',
                tool_box('spf', 'Check SPF'))
    body += sec('How SPF works', '''
                <p>SPF is one TXT record on the domain that starts with <code>v=spf1</code>. It lists who may send mail for the domain, then ends with what to do about everyone else:</p>
                <table>
                    <tr><td><code>include:_spf.google.com</code></td><td>Allow the servers this other record allows. One per mail service you send through.</td></tr>
                    <tr><td><code>ip4:203.0.113.5</code></td><td>Allow this address.</td></tr>
                    <tr><td><code>mx</code> / <code>a</code></td><td>Allow the domain's own mail servers, or its own address.</td></tr>
                    <tr><td><code>-all</code></td><td>Reject everyone not listed.</td></tr>
                    <tr><td><code>~all</code></td><td>Treat everyone not listed as suspicious. The usual choice.</td></tr>
                </table>''')
    body += sec('Common problems', '''
                <h3>Two SPF records</h3>
                <p>A domain may have only one. With two, receivers give up and SPF fails for everything. This is the most common SPF mistake: each new service's instructions say "add this TXT record" when they should say "add this include to your existing record".</p>
                <h3>More than 10 DNS lookups</h3>
                <p>Every <code>include</code>, <code>a</code>, <code>mx</code> and <code>redirect</code> costs a lookup, and includes can contain more includes. Past 10, receivers stop and return an error. The tool follows the whole chain and gives you the real number.</p>
                <h3>+all or ?all at the end</h3>
                <p><code>+all</code> lets anyone send as your domain. <code>?all</code> says you have no opinion. Either way the record protects nothing.</p>
                <h3>SPF and forwarding</h3>
                <p>When mail is forwarded, it arrives from the forwarder's server, which is not in the original sender's SPF record. That is why forwarded mail depends on DKIM, and why <a href="/">catchall.mx</a> leaves a valid DKIM signature untouched.</p>''')
    q_html, q_ld = faq([
        ('How do I check if my SPF record is valid?',
         'Enter your domain above. The checker finds the record, checks its syntax, follows every include and counts the DNS lookups. A valid record starts with v=spf1, appears only once, stays within 10 lookups and ends with ~all or -all.'),
        ('What does "too many DNS lookups" (PermError) mean?',
         'SPF allows at most 10 DNS lookups while a receiver evaluates the record. Each include, a, mx, exists and redirect costs one, and nested includes count too. Past 10 the result is PermError, which many receivers treat as a fail. Remove services you no longer use, or replace an include with the ip4 ranges it stands for.'),
        ('Should my SPF record end with ~all or -all?',
         '~all (softfail) is the common choice and is safe while you are still finding every service that sends for you. -all (fail) is stricter. With DMARC in place, receivers act on the DMARC policy either way.'),
        ('Can a domain have two SPF records?',
         'No. Two TXT records that start with v=spf1 make SPF fail with PermError. Merge them into one record that lists every include.'),
        ('Does SPF work when email is forwarded?',
         'Not on its own. A forwarded message arrives from the forwarder\'s server, which the original sender\'s SPF record does not list. Forwarded mail relies on DKIM instead.'),
    ])
    body += q_html
    body += other_tools('/tools/spf-checker/')
    d = ('Free SPF record checker. Tests and validates a domain\'s SPF record, explains each term, follows every include '
         'to count DNS lookups against the limit of 10, and catches duplicate records.')
    page('tools/spf-checker', 'SPF Checker: Test and Validate an SPF Record, Count Lookups', d, body, 'tools',
         ld=[tool_ld('SPF record checker', '/tools/spf-checker/', d), q_ld,
             crumbs_ld([('catchall.mx', '/'), ('DNS tools', '/tools/'), ('SPF checker', '/tools/spf-checker/')])])

    # ---- DKIM
    body = head(crumb, 'DKIM checker and validator',
                'Test a domain\'s DKIM record. The checker finds the DKIM keys the domain publishes and checks each one is complete and long enough. Leave the selector empty and the common ones are tried for you.',
                tool_box('dkim', 'Check DKIM', selector=True))
    body += sec('What a selector is', '''
                <p>A domain can have many DKIM keys, one per sending service. Each is published under its own name, the selector, at <code>selector._domainkey.yourdomain.com</code>.</p>
                <p>DNS has no way to list them, so a checker either needs the selector or has to guess. This one tries about thirty names the well-known mail services use, such as <code>google</code>, <code>selector1</code> and <code>k1</code>.</p>
                <h3>Finding your selector</h3>
                <p>Open any email sent from the domain, choose "Show original" or "View source", and find the <code>DKIM-Signature</code> header. The value after <code>s=</code> is the selector, and <code>d=</code> is the domain it belongs to.</p>''')
    body += sec('Common problems', '''
                <h3>The key was cut short</h3>
                <p>A 2048-bit key is longer than the 255 characters some DNS forms accept in one piece. If the end is missing, signatures fail. Providers handle long values differently; some split them for you, some need a different entry mode.</p>
                <h3>Quote marks inside the value</h3>
                <p>If your provider adds quotes itself and you paste a value that already has them, the quotes become part of the key and it stops working. Paste the value without any quote marks.</p>
                <h3>A 1024-bit key</h3>
                <p>It still verifies, but 2048 bits has been the standard for years. Keys shorter than 1024 bits are ignored by the large mailbox providers.</p>
                <h3>An empty p=</h3>
                <p>That is a revoked key. It is how a service says "do not trust signatures made with this selector any more".</p>''')
    q_html, q_ld = faq([
        ('How do I test my DKIM record?',
         'Enter your domain above, with the selector if you know it. The checker looks up <code>selector._domainkey.yourdomain</code>, checks that the key is complete, long enough and not revoked, and shows the record. Without a selector it tries about thirty common ones.'),
        ('How do I verify the DKIM signature on an email?',
         'Open the received message and view its original source (in Gmail: the three-dot menu, then <b>Show original</b>). Look for the <code>Authentication-Results</code> header: <code>dkim=pass header.d=yourdomain.com</code> means the signature verified. <code>dkim=fail</code> or <code>dkim=neutral</code> means it did not, and the <code>s=</code> value in the <code>DKIM-Signature</code> header is the selector to check here.'),
        ('Why does DKIM fail when the record looks right?',
         'Most often the published key is not the one the sending service signs with: the service rotated its key, or the record was pasted with a missing end or stray quote marks. Mail can also fail DKIM when something changes it after signing, such as a mailing list or a security gateway adding a footer.'),
        ('What is a DKIM selector and how do I find mine?',
         'The selector names which key signed a message, so a domain can have one key per sending service. It is the <code>s=</code> value in an email\'s <code>DKIM-Signature</code> header. Google Workspace uses <code>google</code> by default and Microsoft 365 uses <code>selector1</code> and <code>selector2</code>.'),
        ('Is a 1024-bit DKIM key still OK?',
         'It verifies, but 2048 bits is the current recommendation. If your provider offers 2048, switch when convenient.'),
    ])
    body += q_html
    body += other_tools('/tools/dkim-checker/')
    d = ('Free DKIM checker and validator. Tests a domain\'s DKIM record by selector, or tries the common selectors for you, '
         'and checks key length, truncation and stray quote marks.')
    page('tools/dkim-checker', 'DKIM Checker and Validator: Test a DKIM Record Online', d, body, 'tools',
         ld=[tool_ld('DKIM checker and validator', '/tools/dkim-checker/', d), q_ld,
             crumbs_ld([('catchall.mx', '/'), ('DNS tools', '/tools/'), ('DKIM checker', '/tools/dkim-checker/')])])

    # ---- DMARC
    body = head(crumb, 'DMARC record checker',
                'Shows a domain\'s DMARC record, what each part of it means, and whether forged mail using the domain is stopped or still delivered.',
                tool_box('dmarc', 'Check DMARC'))
    body += sec('How DMARC works', '''
                <p>DMARC is a TXT record at <code>_dmarc.yourdomain.com</code>. A message passes when SPF or DKIM passes <em>and</em> the domain that passed matches the one in the From line. For everything else, the record's policy applies:</p>
                <table>
                    <tr><td><code>p=none</code></td><td>Deliver as usual. Only collect reports.</td></tr>
                    <tr><td><code>p=quarantine</code></td><td>Put failing mail in the spam folder.</td></tr>
                    <tr><td><code>p=reject</code></td><td>Refuse failing mail.</td></tr>
                    <tr><td><code>rua=mailto:…</code></td><td>Where receivers send their daily summary reports.</td></tr>
                    <tr><td><code>sp=</code></td><td>A separate policy for subdomains.</td></tr>
                </table>
                <p>A subdomain without its own record uses the main domain's. The tool follows that and tells you which record applied.</p>''')
    body += sec('A safe way to turn it on', '''
                <ol>
                    <li>Start with <code>v=DMARC1; p=none; rua=mailto:you@yourdomain.com</code>. Nothing changes for your mail; you only start getting reports.</li>
                    <li>Read the reports for a couple of weeks. They list every server sending as your domain and whether it passed.</li>
                    <li>Fix the services that fail, usually by setting up DKIM for them.</li>
                    <li>Move to <code>p=quarantine</code>, and later <code>p=reject</code>.</li>
                </ol>
                <p class="soft">Gmail and Yahoo expect at least <code>p=none</code> from domains that send in volume, so having no record at all is the one state to avoid.</p>''')
    body += sec('Common problems', '''
                <h3>The record is on the wrong name</h3>
                <p>It belongs on <code>_dmarc</code>, not on the domain itself. Some DNS forms add the domain automatically, so typing the full name produces <code>_dmarc.example.com.example.com</code>.</p>
                <h3>Two DMARC records</h3>
                <p>With more than one, receivers ignore DMARC for the domain entirely.</p>
                <h3>No rua address</h3>
                <p>The policy still works, but you never see who is sending as your domain, which is most of what makes DMARC useful.</p>''')
    q_html, q_ld = faq([
        ('Where is a domain\'s DMARC record?',
         'It is a TXT record on <code>_dmarc.yourdomain.com</code>, not on the domain itself, and it starts with <code>v=DMARC1</code>.'),
        ('Which DMARC policy should I use?',
         'Start with <code>p=none</code> and a <code>rua</code> address to collect reports. Once the reports show every service sending for you passes, move to <code>p=quarantine</code> and then <code>p=reject</code>.'),
        ('Does p=none protect my domain?',
         'No. It only asks for reports; forged mail is delivered as before. It is the right first step, not the place to stay.'),
        ('Do I need DMARC?',
         'Gmail and Yahoo require a DMARC record from domains that send in bulk, and without one anyone can send mail that claims to be from your domain with nothing telling receivers to refuse it.'),
    ])
    body += q_html
    body += other_tools('/tools/dmarc-checker/')
    d = ('Free DMARC record checker. Looks up and validates the DMARC policy that applies to a domain or subdomain, '
         'explains each tag, and warns when forged mail would still be delivered.')
    page('tools/dmarc-checker', 'DMARC Checker: Look Up and Validate a DMARC Record', d, body, 'tools',
         ld=[tool_ld('DMARC record checker', '/tools/dmarc-checker/', d), q_ld,
             crumbs_ld([('catchall.mx', '/'), ('DNS tools', '/tools/'), ('DMARC checker', '/tools/dmarc-checker/')])])


# ------------------------------------------------------------------ provider guides

PROVIDERS = [
    dict(slug='cloudflare', name='Cloudflare', ns='end in <code>.ns.cloudflare.com</code>',
         open=['Log in to the Cloudflare dashboard and choose your domain.', 'Open <b>DNS</b>, then <b>Records</b>.', 'Click <b>Add record</b> for each record below.'],
         host='Name', apex='@', mx=[('Mail server', MX_HOST, True), ('Priority', '10', False), ('TTL', 'Auto', False)],
         notes=['Paste TXT values without quote marks. Cloudflare adds them itself, and pasted quotes end up inside the value.',
                'Leave TTL on Auto.',
                'If Cloudflare Email Routing is switched on for the domain, turn it off first (<b>Compute</b> → <b>Email Service</b> → <b>Email Routing</b>; older screens show it under <b>Email</b>). It manages the domain\'s MX records itself, and a domain can only have one service receiving its mail.',
                'The orange "proxied" cloud does not apply to MX or TXT records. Your website keeps working exactly as before.']),
    dict(slug='godaddy', name='GoDaddy', ns='end in <code>domaincontrol.com</code>',
         open=['Log in and open your <b>Domain Portfolio</b>.', 'Choose the domain, then <b>DNS</b>.', 'Click <b>Add New Record</b> for each record below.'],
         host='Name', apex='@', mx=[('Priority', '10', False), ('Value', MX_HOST, True)],
         notes=['The MX form has separate <b>Priority</b> and <b>Value</b> fields.',
                'If the domain has a GoDaddy email plan (Microsoft 365 or Professional Email), changing the MX records stops mail reaching those mailboxes.']),
    dict(slug='namecheap', name='Namecheap', ns='end in <code>registrar-servers.com</code>',
         open=['Log in and open <b>Domain List</b>.', 'Click <b>Manage</b> next to the domain, then the <b>Advanced DNS</b> tab.',
               'MX records live in the <b>Mail Settings</b> section of that tab. TXT records go under <b>Host Records</b>.'],
         host='Host', apex='@', mx=[('Value', MX_HOST, True), ('Priority', '10', False)],
         mx_intro='In <b>Mail Settings</b>, choose <b>Custom MX</b> from the menu, then add the record:',
         txt_intro='Under <b>Host Records</b>, click <b>Add new record</b>, choose <b>TXT Record</b>, fill it in and click <b>Save all changes</b>:',
         notes=['Choosing <b>Custom MX</b> replaces whatever mail setting was selected before, including Namecheap\'s own Email Forwarding.',
                'Nothing is saved until you click <b>Save all changes</b>.',
                'This applies when the domain uses Namecheap BasicDNS, PremiumDNS or FreeDNS. If it uses custom nameservers, the records are managed wherever those point.']),
    dict(slug='squarespace', name='Squarespace Domains', also='formerly Google Domains',
         ns='end in <code>squarespacedns.com</code> or <code>googledomains.com</code>',
         open=['Open the Squarespace domains dashboard and choose your domain.', 'Open <b>DNS</b>, then <b>DNS Settings</b>.', 'Under <b>Custom Records</b>, click <b>Add record</b> for each record below.'],
         host='Name', apex='@', mx=[('Mail Server', MX_HOST, True), ('Priority', '10', False)],
         notes=['Do not add quote marks around TXT values.',
                'If Squarespace added a mail preset (Google Workspace, Zoho or Titan), its records cannot be edited, only deleted. Delete the preset before adding the new MX record.',
                'Domains moved over from Google Domains are managed here now, with the same steps.']),
    dict(slug='porkbun', name='Porkbun', ns='end in <code>porkbun.com</code>',
         open=['Log in and open <b>Domain Management</b>.', 'Click <b>DNS</b> under your domain.', 'Use <b>Add Record</b> for each record below.'],
         host='Host', apex='', mx=[('Answer', MX_HOST, True), ('Priority', '10', False)],
         notes=['Leave the <b>Host</b> field empty for the domain itself. Do not type @.',
                'The mail server goes in <b>Answer</b>; the priority has its own field.']),
    dict(slug='ionos', name='IONOS', ns='contain <code>ui-dns</code>',
         open=['Log in and open <b>Domains &amp; SSL</b>.', 'Click the gear icon under <b>Actions</b> for your domain, then <b>DNS</b>.', 'Click <b>Add Record</b> for each record below.'],
         host='Host name', apex='@', mx=[('Points to', MX_HOST, True), ('Priority', '10', False)],
         notes=['If an existing MX record belongs to an IONOS mail product, that product has to be deactivated before the record can be removed.']),
    dict(slug='hostinger', name='Hostinger', ns='end in <code>dns-parking.com</code>',
         open=['Log in to the Hostinger dashboard and open <b>Domains</b>.', 'Click <b>Manage</b> next to your domain, then <b>DNS / Nameservers</b>.', 'Under <b>Manage DNS records</b>, add each record below.'],
         host='Name', apex='@', mx=[('Mail server (Points to)', MX_HOST, True), ('Priority', '10', False)],
         notes=['If the domain uses Hostinger Email, its MX records are already there. Delete them first; those mailboxes stop receiving once you do.']),
    dict(slug='route53', name='Amazon Route 53', short='Route 53', ns='contain <code>awsdns</code>',
         open=['Open the Route 53 console and go to <b>Hosted zones</b>.', 'Choose your domain.', 'Click <b>Create record</b> for each record below.'],
         host='Record name', apex='', mx=[('Value', '10 ' + MX_HOST, True)], txt_quoted=True,
         notes=['Leave <b>Record name</b> empty for the domain itself. Do not type @.',
                'The priority is part of the MX value: <code>10 mail.catchall.mx</code>.',
                'TXT values need double quotes around them, as written above.',
                'Route 53 keeps all values of one type on one name in a single record. If the domain already has a TXT record (an SPF record, for example), edit it and put the new value on its own line instead of creating a second record.']),
    dict(slug='ovh', name='OVHcloud', ns='end in <code>ovh.net</code>, <code>ovh.ca</code> or <code>anycast.me</code>',
         open=['Log in to the OVHcloud Manager and open <b>Web Cloud</b>.', 'Go to <b>Domains &amp; DNS</b>, then <b>Portfolio</b>, and choose your domain.', 'Open the <b>DNS zone</b> tab and click <b>Create a record</b> for each record below.'],
         host='Subdomain', apex='@', mx=[('Priority', '10', False), ('Target', MX_HOST, True)],
         notes=['The form adds the final dot to the mail server name itself; type it without one.',
                'The normal form limits a TXT value to 255 characters. That is plenty for these records, but a DKIM key is longer: if you add DKIM later, use <b>Modify zone</b> (text mode) for that one record.']),
]


# What each provider offers by itself. Shown first on its guide, because someone searching
# "<provider> catch-all" wants the provider's own way; catchall.mx follows as the other option.
# has=False: the provider has no catch-all, and `none` explains what it has instead.
NATIVE = {
    'cloudflare': dict(
        has=True, product='Email Routing', cost='Free on every plan',
        dns='Must be at Cloudflare', multi='One inbox (more needs a Worker)', routes='Yes, up to 200 rules',
        intro='Cloudflare has a free catch-all built in, as part of <b>Email Routing</b>. It forwards to one inbox you verify, and works only for domains whose DNS is at Cloudflare.',
        steps=[
            ('Open Email Routing.', 'In the Cloudflare dashboard go to <b>Compute</b> → <b>Email Service</b> → <b>Email Routing</b>. Older screens and many tutorials show it under the domain\'s <b>Email</b> menu instead.'),
            ('Onboard the domain (first time only).', 'Click <b>Onboard Domain</b>, choose the domain, review the records Cloudflare adds (MX, SPF and DKIM) and click <b>Done</b>. If the domain still has MX records from another mail service, Cloudflare stops here until you delete them.'),
            ('Add and verify your inbox.', 'Under <b>Destination addresses</b>, add the address you read mail at. Cloudflare emails it a link: click <b>Verify email address</b>. Rules cannot point at an address that is not verified.'),
            ('Turn on the catch-all.', 'Open <b>Routing Rules</b>, switch <b>Catch-all rule</b> to <b>Active</b>, set <b>Action</b> to <b>Send to an email</b>, choose your inbox and click <b>Save</b>.'),
            ('Test it.', 'From a different account, send to an address you never created, such as <code>test-123@yourdomain.com</code>.'),
        ],
        notes=[
            'The catch-all goes to <b>one</b> address. Sending to several inboxes needs a Cloudflare Worker.',
            'Addresses with their own rule take priority over the catch-all. A domain can have up to 200 rules.',
            'It only receives. Cloudflare says Email Routing does not support sending or replying from your domain.',
            'Cloudflare rejects incoming mail that fails the sender\'s DMARC policy, or fails both SPF and DKIM.',
            'While Email Routing is on, its MX and SPF records are locked so they are not changed by accident.',
        ],
        sources=[('Cloudflare: Email Routing addresses and catch-all', 'https://developers.cloudflare.com/email-routing/setup/email-routing-addresses/'),
                 ('Cloudflare: Email Routing limits', 'https://developers.cloudflare.com/email-routing/limits/')],
        pick='Your DNS is already at Cloudflare and everything should go to one inbox. It is free and built in, and there is no reason to look further.',
        pick_us='You want different addresses to go to different inboxes, a list of blocked addresses, or mail signed with your own domain\'s DKIM, all set with DNS records. Or you would rather not move the domain\'s DNS to Cloudflare.',
        checked='December 2026'),
    'namecheap': dict(
        has=True, product='Email Forwarding', cost='Free',
        dns='Must use Namecheap DNS', multi='One inbox for the catch-all', routes='Yes, up to 100 forwarders',
        intro='Namecheap\'s free <b>Email Forwarding</b>, set up in the <b>Redirect Email</b> section of the domain page, includes a catch-all that redirects every address to one inbox. (Namecheap\'s paid Private Email has a separate <b>Catch-all Mailbox</b> setting.)',
        steps=[
            ('Switch the domain to Email Forwarding.', 'Open <b>Domain List</b>, click <b>Manage</b> next to the domain and go to <b>Advanced DNS</b>. Under <b>Mail Settings</b> choose <b>Email Forwarding</b> and click <b>Save all changes</b>. Namecheap sets the MX records itself.'),
            ('Add the catch-all.', 'Back on the <b>Domain</b> tab, scroll to <b>Redirect Email</b> and click <b>Add catch all</b>.'),
            ('Enter your inbox.', 'Type the address in <b>Forward to</b> and click the check mark to save.'),
            ('Wait, then test.', 'New forwarders can take about an hour to work. Test from an account other than the destination: Namecheap notes that mail sent from the destination address itself will most likely not arrive.'),
        ],
        notes=[
            'The catch-all forwards to <b>one</b> address only. Single addresses can go to several.',
            'The domain must use Namecheap BasicDNS, PremiumDNS or FreeDNS.',
            'Keep the SPF record Namecheap adds for forwarding.',
            'Email Forwarding cannot run alongside Private Email or another mail service on the same domain.',
            'It only receives; sending as your domain needs Private Email.',
        ],
        sources=[('Namecheap: set up a catch-all (wildcard) address', 'https://namecheap.com/support/knowledgebase/article.aspx/310/2214/how-to-set-up-a-catchall-wildcard-email-address'),
                 ('Namecheap: set up free email forwarding', 'https://www.namecheap.com/support/knowledgebase/article.aspx/308/2214/how-to-set-up-free-email-forwarding')],
        pick='The domain uses Namecheap DNS and one inbox is enough. It is free and two clicks.',
        pick_us='You want rules by address (this one to work, that one blocked), mail signed with your own domain\'s DKIM, or the domain\'s DNS is not at Namecheap.',
        checked='December 2026'),
    'porkbun': dict(
        has=False, product='Email Forwarding', cost='Free, 20 addresses',
        none='Porkbun has <b>no catch-all</b>. Its own help says wildcard or catch-all forwarding addresses are not supported: every address has to be created one by one, and a domain gets 20 free forwards.',
        closest=[
            ('Open email forwarding.', 'Go to <b>Account</b> → <b>Domain Management</b> and click the envelope icon in the <b>Email</b> column for the domain.'),
            ('Create one address.', 'Under <b>Porkbun Email Forwarding</b> → <b>Create a New Forwarding Address</b>, enter the part before the @ and the inbox to send to, then <b>Create Email Forward</b>.'),
            ('Repeat for every address you know of.', 'Mail to any address you did not create bounces.'),
        ],
        sources=[('Porkbun: how to set up email forwarding', 'https://kb.porkbun.com/article/10-how-to-set-up-email-forwarding')],
        pick_us='You want every address at the domain to arrive, including ones you never thought of. The steps below work with the domain\'s DNS staying at Porkbun.',
        checked='December 2026'),
    'squarespace': dict(
        has=True, product='Email Forwarding', cost='Free with a Squarespace domain',
        dns='Squarespace-managed domain', multi='One inbox per rule', routes='Yes, up to 100 aliases',
        intro='Squarespace Domains includes free <b>Email Forwarding</b>, and a forwarding rule from <code>*</code> catches every address at the domain.',
        steps=[
            ('Open the domain\'s email settings.', 'In the domains dashboard, click the domain, then <b>Email</b>, and scroll to <b>Email Forwarding</b>.'),
            ('Add a rule.', 'Click <b>Add rule</b>. Squarespace asks for your password or two-factor code; then click <b>Continue</b>.'),
            ('Forward from *.', 'In <b>Forward from</b> type a single asterisk, <code>*</code>. Squarespace: this forwards mail sent to any alias at the domain to the same address.'),
            ('Choose your inbox and save.', 'Enter the address in <b>Forward to</b> and click <b>Save</b>.'),
            ('Verify.', 'Click the link Squarespace emails to that inbox. Until then the rule shows <b>Verification pending</b>, and forwarding can take 24 to 48 hours to start.'),
        ],
        notes=[
            'Each rule forwards to one address. A rule for a specific alias wins over the <code>*</code> rule.',
            'Squarespace does not forward to some providers: aol.com, yahoo.com, icloud.com, me.com, mac.com and centurylink.net.',
            'Delete any existing DMARC record first, or setup fails. Squarespace adds its own MX, TXT and DMARC records.',
            'It cannot be used while the domain has another email service, such as Google Workspace.',
            'It only receives; there is no sending as the alias.',
        ],
        sources=[('Squarespace: email forwarding with a Squarespace domain', 'https://support.squarespace.com/hc/en-us/articles/19000909092237-Email-forwarding-with-a-Squarespace-domain')],
        pick='The domain is managed at Squarespace and your inbox is not at iCloud, Yahoo or AOL.',
        pick_us='Your inbox is at iCloud, Yahoo or AOL, you want different addresses to go to different inboxes, or you want mail signed with your own domain\'s DKIM.',
        checked='December 2026'),
    'hostinger': dict(
        has=True, product='Hostinger Email', cost='Needs a paid Hostinger Email mailbox',
        dns='Mail must be with Hostinger', multi='One Hostinger mailbox', routes='Forwarders, 5 to 50 by plan',
        intro='Hostinger has a catch-all in <b>Hostinger Email</b>, its paid mailbox service. Stray mail goes into one of your Hostinger mailboxes, not straight to an outside inbox.',
        steps=[
            ('Open the mailboxes.', 'In hPanel, go to <b>Emails</b> and click <b>Mailboxes</b> next to the domain.'),
            ('Create the catch-all.', 'In the left menu choose <b>Catch-all email</b>, then <b>Create catch-all email</b>.'),
            ('Pick the mailbox.', 'Choose the existing Hostinger mailbox that should receive stray mail, and click <b>Create</b>.'),
            ('Verify.', 'Click the verification link Hostinger sends to that mailbox.'),
        ],
        notes=[
            'The catch-all delivers into a Hostinger mailbox. To read it in Gmail or Outlook you also need a forwarder from that mailbox, and forwarders are limited by plan.',
            'Hostinger warns that forwarded mail from senders with a strict DMARC policy (banks, PayPal) can fail.',
            'One catch-all per domain. Expect a lot of spam: every guessed address arrives.',
        ],
        sources=[('Hostinger: how to set up a catch-all for Hostinger Email', 'https://www.hostinger.com/support/1583450-how-to-set-up-a-catch-all-for-hostinger-email/'),
                 ('Hostinger: email limits', 'https://www.hostinger.com/support/4625828-parameters-and-limits-of-hostinger-email/')],
        pick='You already have a Hostinger Email mailbox and read mail there.',
        pick_us='You have no Hostinger Email plan, or you want the mail in the inbox you already use without paying for a mailbox in between.',
        checked='December 2026'),
    'godaddy': dict(
        has=True, product='Professional Email', cost='Needs a paid Professional Email mailbox',
        dns='Mail must be with GoDaddy', multi='One mailbox', routes='Forwarding limited by plan',
        intro='GoDaddy\'s catch-all is part of <b>Professional Email</b> (powered by Titan), its paid mailbox service: one mailbox can be made the catch-all for the domain. <b>Microsoft 365 from GoDaddy has no catch-all</b>, and GoDaddy\'s free forwarding was retired with Workspace Email.',
        steps=[
            ('Open the Email &amp; Office Dashboard.', 'Sign in to GoDaddy and open the <b>Email &amp; Office Dashboard</b>.'),
            ('Choose the mailbox.', 'Select <b>Manage</b> next to the user who should receive stray mail.'),
            ('Make it the catch-all.', 'Under <b>Account information</b>, select <b>Edit</b> and turn on <b>Set up this account as the catch-all for this domain</b>. If another mailbox was the catch-all, confirm the change.'),
            ('Save.', 'Select <b>Save</b>, then test from an outside account.'),
        ],
        notes=[
            'GoDaddy still lists "creating a catch-all account" as supported for Professional Email, but its step-by-step article was taken down in late 2026; the steps above are from its last published version. Ask GoDaddy support if the screen differs.',
            'Forwarding the catch-all to an outside inbox depends on the plan: one forwarder on Pro Light, up to seven on Ultra.',
            'On Microsoft 365 from GoDaddy, the closest thing is a shared mailbox and a mail rule; see the <a href="/guides/catch-all-email-microsoft-365/">Microsoft 365 guide</a>.',
        ],
        sources=[('GoDaddy: statement of support, Professional Email', 'https://www.godaddy.com/help/statement-of-support-professional-email-powered-by-titan-40096'),
                 ('GoDaddy: catch-all account (archived copy)', 'https://web.archive.org/web/20260720041948/https://www.godaddy.com/help/create-a-catch-all-account-40688')],
        pick='You already pay for a Professional Email mailbox and read mail there.',
        pick_us='The domain has no GoDaddy mailbox, or you want the mail in the inbox you already use.',
        checked='December 2026'),
    'ionos': dict(
        has=True, product='Mail Basic or Mail Business', cost='Uses one mailbox in your IONOS mail plan',
        dns='Mail must be with IONOS', multi='One mailbox, can forward on', routes='Each address is its own mailbox',
        intro='IONOS does a catch-all with an ordinary mailbox whose name is an asterisk: <code>*@yourdomain.com</code>. It works on <b>Mail Basic</b> and <b>Mail Business</b>, and takes up one of the plan\'s mailboxes.',
        steps=[
            ('Open your email addresses.', 'Log in, click <b>Menu</b>, then <b>Email</b>. If you have several contracts, choose the one with the domain.'),
            ('Create a mailbox.', 'Click <b>Create another mailbox</b> and choose the mail product, for example Mail Basic.'),
            ('Name it *.', 'In the address field type a single <code>*</code>, choose the domain and set a password.'),
            ('Forward it if you want.', 'To read the mail in another inbox, click <b>Add Forwarding Target</b> and enter that address. Otherwise read it in IONOS Webmail.'),
            ('Save.', 'Agree and save. It can take a few minutes before mail arrives.'),
        ],
        notes=[
            'The catch-all is a full mailbox, so the plan needs a free mailbox slot. Without one, IONOS offers to sell you another.',
            'It does not work if the domain\'s mail goes to an outside server such as Microsoft 365.',
            'To pause it, rename the address; it then works as a normal address. Deleting it deletes the mailbox and its mail.',
        ],
        sources=[('IONOS: creating, using and deactivating a catch-all address', 'https://www.ionos.com/help/email/general-topics/creating-using-and-deactivating-a-catch-all-email-address/'),
                 ('IONOS: creating an IONOS email address', 'https://www.ionos.com/help/email/setting-up-mail-basic/creating-an-ionos-email-address/')],
        pick='You already pay for an IONOS mail plan with a spare mailbox.',
        pick_us='The domain has no IONOS mail plan, or you would rather not spend a mailbox on it. Mail goes straight to the inbox you already use.',
        checked='December 2026'),
    'ovh': dict(
        has=False, product='Redirections (MX Plan or Redirect)', cost='Free with a domain',
        none='OVHcloud\'s current email guides <b>do not offer a catch-all</b>. Users on OVHcloud\'s community forum report that the old MX Plan catch-all was switched off long ago, and that an alias with an empty name is refused. What OVHcloud has is a redirection for each address.',
        closest=[
            ('Open the redirections.', 'In the OVHcloud Manager go to <b>Web Cloud</b> → <b>Emails</b> → <b>MX Plan</b>, choose the service and the domain, and open the <b>Redirections</b> tab. A domain without an email plan gets the free <b>Redirect</b> offer, with the same steps.'),
            ('Create one redirection.', 'Click <b>Create a redirection</b>, fill in <b>From address</b> and <b>To address</b>, and click <b>Create</b>.'),
            ('Repeat for every address you know of.', 'Mail to any other address is not delivered.'),
        ],
        sources=[('OVHcloud: using email aliases and redirections', 'https://docs.ovhcloud.com/en/guides/web-cloud/email-and-collaborative-solutions/common-email-features/feature-redirections.md')],
        pick_us='You want every address at the domain to arrive, not only the ones you set up. The steps below keep the domain\'s DNS at OVHcloud.',
        checked='December 2026'),
    'route53': dict(
        has=False, product='Amazon SES email receiving', cost='Pay per message, plus code you maintain',
        none='Route 53 only hosts DNS; it does not handle mail. The AWS way is <b>Amazon SES email receiving</b>: a receipt rule can match every address at a domain, but SES has no "forward" action. You store each message in S3 and write a Lambda function that sends it on through SES, with the IAM permissions, sending limits and DMARC handling that come with it. Amazon WorkMail is closing (no new customers since April 2026), so it is not an option.',
        closest=[
            ('Receive with SES.', 'Verify the domain in SES, in one of the regions that support email receiving, and point the MX record at <code>inbound-smtp.&lt;region&gt;.amazonaws.com</code>.'),
            ('Match every address.', 'Under <b>Email Receiving</b> → <b>Receipt rule sets</b>, create a rule whose recipient condition is the domain itself, such as <code>example.com</code>, which matches every address there.'),
            ('Store and forward.', 'Add a <b>Deliver to S3 bucket</b> action, then a Lambda function you write that reads the message and re-sends it through SES. New SES accounts can send only 200 messages a day until AWS grants production access.'),
        ],
        sources=[('AWS: receipt rules in the SES console', 'https://docs.aws.amazon.com/ses/latest/dg/receiving-email-receipt-rules-console-walkthrough.html'),
                 ('AWS: WorkMail end of support', 'https://docs.aws.amazon.com/workmail/latest/adminguide/workmail-end-of-support.html')],
        pick_us='You want a catch-all without writing and running code. Two records in the hosted zone and it works.',
        checked='December 2026'),
}


def fields(rows):
    out = '<div class="fields">'
    for label, value, copy, *rest in rows:
        attr = f' data-fwd="{esc(rest[0])}"' if rest else ''
        shown = esc(value) if value else '<span style="all:unset;color:var(--faint);font-family:var(--sans)">leave empty</span>'
        btn = f'<button class="copy" data-copy="{esc(value)}">Copy</button>' if copy else ''
        out += f'<div><span>{esc(label)}</span><code{attr}>{shown}</code>{btn}</div>'
    return out + '</div>'


def plain_steps(items):
    return '<ol class="steps">' + ''.join(f'<li><b>{t}</b><p>{d}</p></li>' for t, d in items) + '</ol>'


def lc(s):
    return s[0].lower() + s[1:]


def native_sections(p, n):
    """The provider's own way (or the lack of one), shown before the catchall.mx steps."""
    short = p.get('short', p['name'])
    cite = ('<p class="soft">Checked against ' + ', '.join(f'<a href="{u}">{esc(t)}</a>' for t, u in n['sources'])
            + f' in {n["checked"]}. Menus get renamed now and then; if a label differs, the order of the steps stays the same.</p>')
    if n['has']:
        table = f'''
                <p>{n["intro"]}</p>
                <table>
                    <tr><td></td><td><b>{esc(short)} {esc(n["product"])}</b></td><td><b>catchall.mx</b></td></tr>
                    <tr><td>Cost</td><td>{esc(n["cost"])}</td><td>Free</td></tr>
                    <tr><td>DNS</td><td>{esc(n["dns"])}</td><td>Any DNS provider, including {esc(short)}</td></tr>
                    <tr><td>Inboxes</td><td>{esc(n["multi"])}</td><td>Any, chosen per address</td></tr>
                    <tr><td>Rules by address</td><td>{esc(n["routes"])}</td><td>Yes, with extra TXT records</td></tr>
                </table>
                <p><b>Use {esc(short)}'s own</b> if {lc(n["pick"])}</p>
                <p><b>Use catchall.mx</b> if {lc(n["pick_us"])}</p>'''
        out = sec('Two ways to do it', table, 'Both are below.')
        notes = '<ul>' + ''.join(f'<li>{x}</li>' for x in n['notes']) + '</ul>'
        out += sec(f"Option 1: {esc(short)}'s own catch-all",
                   plain_steps(n['steps']) + '\n                <h3>Good to know</h3>' + notes + '\n                ' + cite,
                   esc(n['product']) + '.')
    else:
        body = f'''
                <p>{n["none"]}</p>
                <h3>The closest thing at {esc(short)}</h3>
                {plain_steps(n["closest"])}
                {cite}
                <div class="tip"><b>When catchall.mx is the better fit.</b> {n["pick_us"]}</div>'''
        out = sec(f'Does {esc(short)} have a catch-all?', body, 'Short answer: no.')
    return out


def build_guides():
    crumb = [('catchall.mx', '/'), ('Setup guides', '/guides/')]
    for p in PROVIDERS:
        name, short = p['name'], p.get('short', p['name'])
        also = f' ({p["also"]})' if p.get('also') else ''
        txt_value = '"catchall-forward=you@example.com"' if p.get('txt_quoted') else 'catchall-forward=you@example.com'
        txt_tpl = '"catchall-forward={a}"' if p.get('txt_quoted') else 'catchall-forward={a}'
        apex_words = f'<code>{p["apex"]}</code>' if p['apex'] else 'left empty'
        mx_rows = [('Type', 'MX', False), (p['host'], p['apex'], False)] + p['mx']
        txt_rows = [('Type', 'TXT', False), (p['host'], p['apex'], False), ('Value', txt_value, True, txt_tpl)]

        n = NATIVE.get(p['slug'])
        if n and n['has']:
            lede = (f'{esc(short)}{esc(also)} has a catch-all of its own, in {esc(n["product"])}. This page shows how to turn it on, '
                    f'and a second way that works with any DNS provider: catchall.mx, free, two DNS records, no account.')
        elif n:
            lede = (f'{esc(short)}{esc(also)} has no catch-all of its own. This page shows what it offers instead, and how to get a real catch-all '
                    f'for free with two DNS records at {esc(short)}, in about two minutes.')
        else:
            lede = (f'Send every address at your domain, including ones you never set up, to the inbox you already use. It takes two DNS records at {esc(short)}{esc(also)} '
                    f'and about two minutes. Free, and there is no account to create.')
        body = head(crumb, f'Catch-all email for a domain on {esc(name)}', lede)
        if n:
            body += native_sections(p, n)
        opt = ('Option 2: catchall.mx' if n['has'] else 'Catch-all with catchall.mx') if n else 'Before you start'

        body += sec(opt, f'''
                <ul>
                    <li><b>The domain's DNS is at {esc(short)}.</b> Its nameservers {p["ns"]}. If you are not sure, the <a href="/setup/">record builder</a> looks it up and detects the provider for you.</li>
                    <li><b>You know where the mail should go.</b> Any inbox you already read: Gmail, Outlook, iCloud, a work address.</li>
                    <li><b>Nothing else needs this domain's mail.</b> Forwarding replaces whatever receives it now. Mailboxes at Google Workspace, Microsoft 365 or your host stop receiving once the MX record changes.</li>
                </ul>
                <div class="tip"><b>Type your inbox address here</b> and the records below are filled in for you. It stays in your browser.
                    <div class="field-row"><input type="email" id="fwd" placeholder="you@example.com" autocomplete="email" autocapitalize="none" spellcheck="false" aria-label="Your inbox address"></div>
                </div>''', 'Before you start.' if n else '')

        open_steps = ' '.join(p['open'][:-1])
        mx_intro = p.get('mx_intro', f'This tells the world that catchall.mx receives the domain\'s mail. {p["host"]} is {apex_words}, which means the domain itself.')
        txt_intro = p.get('txt_intro', 'This tells us where to send the mail. Use the address where you actually read email.')
        steps = f'''
                <ol class="steps">
                    <li><b>Open the DNS records.</b>
                        <p>{open_steps} {p["open"][-1]}</p></li>
                    <li><b>Delete the MX records that are already there.</b>
                        <p>A domain should have one mail service. If old MX records stay, some mail keeps going to the old place. Leave every other record alone; your website is not affected.</p></li>
                    <li><b>Add the MX record.</b>
                        <p>{mx_intro}</p>
                        {fields(mx_rows)}</li>
                    <li><b>Add the TXT record.</b>
                        <p>{txt_intro}</p>
                        {fields(txt_rows)}</li>
                    <li><b>Check it and confirm once.</b>
                        <p>Enter the domain below. When both records are right, a button appears that emails a confirmation link to your inbox. Click the link and forwarding starts. The confirmation exists so nobody can point a domain at your address and flood you. Setting up several domains? <a href="/confirm/">Confirm them all with one email</a>.</p>
                        <div class="field-row"><input type="text" id="check-domain" placeholder="yourdomain.com" autocomplete="off" autocapitalize="none" spellcheck="false" aria-label="Your domain"><button class="btn" id="check-go">Check</button></div></li>
                </ol>'''
        body += sec('The catchall.mx steps' if n else 'The steps', steps, f'What to click and type at {esc(short)}.')

        body += sec(f'Things to know at {esc(short)}', '<ul>' + ''.join(f'<li>{n}</li>' for n in p['notes']) + '</ul>'
                    + f'\n                <p class="soft">Menu names were checked against {esc(short)}\'s own help pages in November 2026. If a screen looks different, the <a href="/setup/">record builder</a> reads your domain\'s current records and tells you exactly what to add, change or delete.</p>')

        body += sec('If something is off', f'''
                <h3>The checker still shows the old records</h3>
                <p>DNS changes are usually visible within a few minutes, but an old answer can be cached for as long as the record's previous TTL, often an hour. Wait and check again before changing anything.</p>
                <h3>The confirmation email did not arrive</h3>
                <p>Look in the spam folder first. The link is valid for 24 hours, and the checker can send it again after ten minutes.</p>
                <h3>Mail from some senders is missing</h3>
                <p>Look for leftover MX records from a previous mail service; the <a href="/tools/mx-lookup/">MX lookup</a> shows all of them. Mail that arrives before you confirm is held for 24 hours and delivered once you do.</p>
                <h3>You want to stop</h3>
                <p>Delete the two records. Nothing else needs undoing, and there is no account to close.</p>''')

        body += sec('After it works', '''
                <h3>Different addresses to different inboxes</h3>
                <p>More TXT records can send single addresses elsewhere, block addresses that get spam, or accept only a list you choose. The <a href="/setup/">record builder</a> writes them for you.</p>
                <h3>Sign forwarded mail as your domain</h3>
                <p>Adding one DKIM record lets forwarded mail be signed by your own domain, which helps it reach the inbox. It is optional, and the builder covers it too.</p>
                <h3>Check the rest of your email DNS</h3>
                <p>The <a href="/tools/">DNS check</a> looks at MX, SPF, DKIM and DMARC together.</p>''', 'Optional extras.')

        others = [(q['name'], f'Catch-all email forwarding for a domain on {q.get("short", q["name"])}.', f'/guides/{q["slug"]}/')
                  for q in PROVIDERS if q['slug'] != p['slug']]
        body += sec('Other providers', links(others))
        if n and n['has']:
            title = f'{short} Catch-All Email: How to Set It Up (2 Ways)'
            desc = (f'How to turn on a catch-all at {short} with {n["product"]}, step by step, what it can and cannot do, '
                    f'and a free alternative that forwards every address with two DNS records.')
        elif n:
            title = f'{short} Catch-All Email: No Built-In Option, and a Free Fix'
            desc = (f'{short} has no catch-all setting. What it offers instead, and how to forward every address at a domain on {short} '
                    f'to Gmail, Outlook or any inbox for free with two DNS records.')
        else:
            title = f'{short} Catch-All Email: Forward Every Address for Free'
            desc = (f'Set up a catch-all for a domain on {name}: every address forwarded to Gmail, Outlook or any inbox. '
                    f'Two DNS records, the exact fields to fill in at {short}. Free, no account.')
        page(f'guides/{p["slug"]}', title, desc,
             body, 'guides',
             ld=[crumbs_ld([('catchall.mx', '/'), ('Setup guides', '/guides/'), (short, f'/guides/{p["slug"]}/')])])

    # ---- index
    body = head(crumb[:1], 'Catch-all email setup guides by DNS provider',
                'Each guide shows the provider\'s own catch-all, if it has one, and how to set up catchall.mx there instead: same two records everywhere, different menus.')
    body += sec('Providers', links([(p['name'] + (f' ({p["also"]})' if p.get('also') else ''),
                                     (f'Built in: {NATIVE[p["slug"]]["product"]}. Or catchall.mx with two DNS records.' if NATIVE.get(p['slug'], {}).get('has')
                                      else 'No built-in catch-all. catchall.mx works with two DNS records.'),
                                     f'/guides/{p["slug"]}/') for p in PROVIDERS]))
    svc = load_articles('guides')
    if svc:
        body += sec('Already have mailboxes?', links([(re.sub(r'<[^>]+>', '', a['h1']), a['description'][:110].rsplit(' ', 1)[0] + '…',
                                                      f'/guides/{a["slug"]}/') for a in svc]),
                    'Catch-all inside the email service you already pay for.')
    body += sec('Somewhere else?', f'''
                <p>Any provider that lets you add MX and TXT records works. The records are:</p>
                <div class="rec"><span class="t">MX</span><span class="v">{MX_HOST} &nbsp;priority 10</span><button class="copy" data-copy="{MX_HOST}">Copy</button></div>
                <div class="rec"><span class="t">TXT</span><span class="v">catchall-forward=you@example.com</span><button class="copy" data-copy="catchall-forward=you@example.com">Copy</button></div>
                <p style="margin-top:16px">Both go on the domain itself, which most providers write as <code>@</code>. The <a href="/setup/">record builder</a> reads what your domain has now and lists what to add, change or delete. It also knows DigitalOcean, Gandi and Name.com.</p>''',
                'The general version.')
    page('guides', 'Catch-All Email Setup Guides by DNS Provider',
         'How to set up free catch-all email forwarding at Cloudflare, GoDaddy, Namecheap, Squarespace, Porkbun, IONOS, Hostinger, Route 53 and OVHcloud: the exact menus and fields.',
         body, 'guides', ld=[crumbs_ld([('catchall.mx', '/'), ('Setup guides', '/guides/')])])


# ------------------------------------------------------------------ articles (blog posts and service guides)
#
# Each article is one file: web/content/blog/<slug>.html -> /blog/<slug>/
#                           web/content/guides/<slug>.html -> /guides/<slug>/
# The file starts with "key: value" lines (title, h1, description, published, updated, optional
# draft: yes), then a line with three dashes, then the article body as HTML.

SECTIONS = {'blog': ('Blog', '/blog/'), 'guides': ('Setup guides', '/guides/')}


def load_articles(section, drafts=False):
    folder = os.path.join(ROOT, 'content', section)
    out = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.endswith('.html'):
            continue
        text = open(os.path.join(folder, name)).read()
        meta_txt, body = text.split('\n---\n', 1)
        meta = dict(line.split(':', 1) for line in meta_txt.strip().splitlines())
        meta = {k.strip(): v.strip() for k, v in meta.items()}
        if (meta.get('draft') == 'yes') != drafts:
            continue
        meta.setdefault('h1', meta['title'])
        meta.setdefault('updated', meta['published'])
        meta['slug'], meta['body'], meta['section'] = name[:-5], body.strip(), section
        out.append(meta)
    return sorted(out, key=lambda a: a['published'], reverse=True)


def nice_date(iso):
    d = date.fromisoformat(iso)
    return f'{d.day} {d.strftime("%B %Y")}'


def build_article(a, draft=False):
    label, home = SECTIONS[a['section']]
    path = f'drafts/{a["section"]}-{a["slug"]}' if draft else f'{a["section"]}/{a["slug"]}'
    when = f'<time datetime="{a["published"]}">{nice_date(a["published"])}</time>'
    if a['updated'] != a['published']:
        when += f' · updated <time datetime="{a["updated"]}">{nice_date(a["updated"])}</time>'
    body = f'''        <section class="post-head"><div class="wrap">
            <p class="crumbs"><a href="/">catchall.mx</a> / <a href="{home}">{label}</a></p>
            <h1>{a["h1"]}</h1>
            <p class="lede">{a["description"]}</p>
            <p class="meta">{when}</p>
        </div></section>
        <article class="post"><div class="wrap prose">
{a["body"]}
        </div></article>'''
    ld = [{'@context': 'https://schema.org', '@type': 'BlogPosting' if a['section'] == 'blog' else 'TechArticle',
           'headline': re.sub(r'<[^>]+>', '', a['h1']), 'description': a['description'],
           'datePublished': a['published'], 'dateModified': a['updated'], 'mainEntityOfPage': f'{SITE}/{path}/',
           'image': f'{SITE}/og-image.png', 'inLanguage': 'en',
           'author': {'@type': 'Organization', 'name': 'catchall.mx', 'url': SITE + '/'},
           'publisher': {'@type': 'Organization', 'name': 'catchall.mx', 'url': SITE + '/'}},
          crumbs_ld([('catchall.mx', '/'), (label, home), (re.sub(r'<[^>]+>', '', a['h1']), f'/{path}/')])]
    if draft:   # review copy: unlisted, noindex, clearly marked
        body = body.replace('<section class="post-head"><div class="wrap">',
                            '<section class="post-head"><div class="wrap"><p class="draft-note">Draft for review. Not published, not in the sitemap, not indexed.</p>', 1)
    page(path, a['title'], a['description'], body, a['section'], ld=ld, index=not draft)


def build_articles():
    posts = load_articles('blog')
    for a in posts + load_articles('guides'):
        build_article(a)
    if os.path.isdir(os.path.join(ROOT, 'drafts')):
        shutil.rmtree(os.path.join(ROOT, 'drafts'))     # a published or deleted draft leaves no old copy
    for section in SECTIONS:
        for a in load_articles(section, drafts=True):
            build_article(a, draft=True)
    items = ''.join(f'<li><a href="/blog/{a["slug"]}/">{a["h1"]}</a><p>{a["description"]}</p>'
                    f'<time datetime="{a["published"]}">{nice_date(a["published"])}</time></li>' for a in posts)
    body = head([('catchall.mx', '/')], 'Blog',
                'Notes on email DNS, deliverability and running a free email forwarder: what breaks, why, and how to fix it.')
    body += f'''        <section class="post"><div class="wrap">
            <ul class="posts">{items}</ul>
            <p class="soft" style="margin-top:28px">New posts also arrive by <a href="/blog/feed.xml">RSS</a>.</p>
        </div></section>'''
    page('blog', 'Blog: Email DNS, Deliverability and Forwarding Notes',
         'Practical notes on SPF, DKIM, DMARC, catch-all email and keeping forwarded mail out of spam, from the people who run catchall.mx.',
         body, 'blog', ld=[crumbs_ld([('catchall.mx', '/'), ('Blog', '/blog/')])])
    # RSS
    from email.utils import format_datetime
    from datetime import datetime, timezone
    def rfc(d):
        return format_datetime(datetime.fromisoformat(d).replace(tzinfo=timezone.utc))
    rss = ''.join(f'''  <item><title>{esc(re.sub(r"<[^>]+>", "", a["h1"]))}</title><link>{SITE}/blog/{a["slug"]}/</link>
    <guid>{SITE}/blog/{a["slug"]}/</guid><pubDate>{rfc(a["published"])}</pubDate><description>{esc(a["description"])}</description></item>
''' for a in posts)
    with open(os.path.join(ROOT, 'blog', 'feed.xml'), 'w') as f:
        f.write(f'''<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>catchall.mx blog</title><link>{SITE}/blog/</link>
  <description>Email DNS, deliverability and forwarding notes from catchall.mx</description><language>en</language>
{rss}</channel></rss>
''')
    return posts


# ------------------------------------------------------------------ comparisons

CHECKED = '25 November 2026'
OURS = {
    'Price': 'Free. There is no paid plan.',
    'Account': 'None. Nothing to sign up for.',
    'Domains': 'No limit',
    'Addresses': 'Every address at the domain (catch-all), plus up to 25 single-address routes',
    'Volume': '300 emails a day per domain (subdomains included); established domains can ask for more. While the service is small there is also a shared hourly cap per mailbox provider.',
    'Message size': '20 MB',
    'Send as your domain': 'No. Forwarding only.',
    'Setup': '1 MX record and 1 TXT record',
    'DNS provider': 'Any',
    'Where settings live': 'In your own DNS, as TXT records. That means the destination address is publicly visible in DNS.',
    'Confirmation': 'One email confirms each domain, or many domains at once',
    'Mail and logs': 'Mail is not kept after delivery. Mail for an unconfirmed mailbox waits up to 24 hours. Logs are kept 7 days at most.',
    'Source code': 'Open source (MIT)',
    'Extras': 'Block and allow lists, optional DKIM signing as your domain, record builder',
    'Support': 'One small server and no uptime promise. Issues go through GitHub.',
}

RIVALS = [
    dict(slug='improvmx', name='ImprovMX',
         verdict='ImprovMX is a polished, long-running forwarder with a dashboard, an API and paid plans that add sending. CatchAll.mx is smaller and plainer: no account, no paid tier, and every setting is a DNS record.',
         theirs={
             'Price': 'Free plan, then Light at $50 a year, Premium at $9 a month, Pro at $24 a month',
             'Account': 'Required',
             'Domains': '1 on the free plan; 5 to 100 on paid plans',
             'Addresses': '25 aliases on the free plan. A catch-all alias is created by default.',
             'Volume': '500 emails forwarded a day on the free plan',
             'Message size': 'Up to 50 MB per email',
             'Send as your domain': 'Yes, over SMTP, on paid plans only',
             'Setup': '2 MX records and 1 SPF record, then aliases in the dashboard',
             'DNS provider': 'Any that can hold MX and TXT records',
             'Where settings live': 'In your ImprovMX account',
             'Confirmation': 'Not stated on the pages we read',
             'Mail and logs': 'Email logs are kept 7 days by default; paid plans can extend this up to 180 days',
             'Source code': 'Not open source',
             'Extras': 'API on every plan; webhooks and routing rules on paid plans; up to 5 recipients per alias',
             'Support': 'Email and chat support; 99% uptime guarantee on the free plan',
         },
         them=['You want to send mail as your domain, not only receive it.',
               'You need attachments over 20 MB, more than 300 emails a day from day one, or a delivery log to look at.',
               'You want an API, webhooks, or support you can write to.',
               'You would rather not have your destination address visible in DNS.'],
         us=['You have several domains and do not want to pay to forward more than one.',
             'You do not want another account and password for something this small.',
             'You want settings you can read, copy and version alongside the rest of your DNS.',
             'You want to be able to read the code that handles your mail.'],
         leave='Delete the two ImprovMX MX records (<code>mx1.improvmx.com</code> and <code>mx2.improvmx.com</code>). The SPF record that includes <code>spf.improvmx.com</code> is not needed for CatchAll.mx; remove that include unless you send through ImprovMX.',
         sources=[('Pricing', 'https://improvmx.com/pricing/'), ('Sending and receiving limits', 'https://improvmx.com/guides/sending-receiving-limits/'),
                  ('Attachments', 'https://improvmx.com/guides/what-are-the-allowed-attachments/'), ('DNS configuration', 'https://improvmx.com/guides/generic-dns-configuration/'),
                  ('Logging levels', 'https://improvmx.com/guides/privacy-logging-levels/'), ('Why not open source', 'https://improvmx.com/guides/why-are-you-not-open-source/')]),
    dict(slug='forward-email', name='Forward Email',
         checked='4 December 2026',
         verdict='Forward Email is the closest thing to CatchAll.mx: its free plan is also configured with DNS TXT records. It does far more on top, including sending, mailboxes, regular expressions and webhooks, with paid plans from $3 a month.',
         theirs={
             'Price': 'Free plan, then Enhanced Protection $3, Team $9 and Enterprise $250 a month',
             'Account': 'Their quick start begins with creating an account',
             'Domains': 'Unlimited on the free plan, with exceptions: a domain that expired in the last 90 days, was in use before, was transferred, or ends in .cc, .id, .jp, .online, .ws or .xyz needs a paid plan until it is 90 days old',
             'Addresses': 'Catch-all and single addresses on the free plan, with regular-expression matching',
             'Volume': 'Unlimited inbound on the free plan',
             'Message size': '50 MB attachment limit',
             'Send as your domain': 'Yes, SMTP on all paid plans, starting at 300 messages a day (900 on Team) and rising with the domain\'s sending reputation. The free plan is forwarding only.',
             'Setup': '2 MX records and TXT records in the form forward-email=…',
             'DNS provider': 'Any; they publish steps for many registrars',
             'Where settings live': 'Free plan: public DNS TXT records, so forwarding addresses are publicly searchable. Paid plans keep them private.',
             'Confirmation': 'Not stated on the pages we read',
             'Mail and logs': 'Forwarded mail is handled in memory and not stored. Error logs keep the envelope and headers, not the body, for 7 days; server logs are kept up to 30 days.',
             'Source code': 'Published on GitHub under BUSL-1.1 and MPL-2.0',
             'Extras': 'Several recipients per address and webhooks on the free plan; IMAP mailboxes and API on paid plans',
             'Support': 'Priority support from the $9 plan',
         },
         them=['You want to send as your domain or have real mailboxes later, without changing provider.',
               'You need regular expressions, several recipients for one address, or webhooks.',
               'You want your forwarding addresses hidden from public DNS (their paid plans do this; neither free option does).',
               'You receive attachments larger than 20 MB.'],
         us=['You want forwarding only, with nothing to sign up for and no plan to outgrow.',
             'Your domain is brand new, was registered again after expiring, or ends in .xyz, .online or a similar ending: there is no waiting period here.',
             'You want the mailbox owner to confirm before any mail is sent to them.',
             'You prefer plain rules (<code>catchall-route</code>, <code>catchall-block</code>, <code>catchall-only</code>) over regular expressions.',
             'You want a permissive licence (MIT) on the code.'],
         leave='Delete the two Forward Email MX records (<code>mx1.forwardemail.net</code> and <code>mx2.forwardemail.net</code>) and the <code>forward-email=</code> TXT records.',
         sources=[('Pricing', 'https://forwardemail.net/en/pricing'), ('FAQ', 'https://forwardemail.net/en/faq'),
                  ('Privacy policy', 'https://forwardemail.net/en/privacy'), ('Source code', 'https://github.com/forwardemail/forwardemail.net')]),
    dict(slug='cloudflare-email-routing', name='Cloudflare Email Routing', short='Cloudflare',
         verdict='If your domain already uses Cloudflare for DNS, Cloudflare Email Routing is free, has no stated inbound limit and takes slightly larger messages. It only works for domains on Cloudflare DNS, and it is managed from a Cloudflare account. CatchAll.mx works with any DNS provider and needs no account.',
         theirs={
             'Price': 'Free for inbound routing. Sending to arbitrary recipients needs the Workers Paid plan.',
             'Account': 'A Cloudflare account',
             'Domains': 'Any domain that uses Cloudflare DNS',
             'Addresses': 'Up to 200 routing rules per domain, including a catch-all rule',
             'Volume': 'Inbound is listed as unlimited',
             'Message size': '25 MiB',
             'Send as your domain': 'Through Workers, an API or SMTP. On the free plan only to verified destination addresses.',
             'Setup': 'Cloudflare adds the MX, SPF and DKIM records itself; rules are made in the dashboard',
             'DNS provider': 'Cloudflare DNS only',
             'Where settings live': 'In your Cloudflare account',
             'Confirmation': 'Each destination address must be verified; up to 200 per account',
             'Mail and logs': 'Retention is not stated on the pages we read',
             'Source code': 'Not open source',
             'Extras': 'Email Workers for custom processing; one destination per rule unless a Worker forwards to several',
             'Support': 'Run on Cloudflare\'s network',
         },
         them=['Your domain is already on Cloudflare DNS and you are happy to manage mail there.',
               'You need more than a few dozen emails a day.',
               'You want to process mail in code with Email Workers.',
               'You want the backing of a large network over a small independent service.'],
         us=['Your DNS is somewhere else and you do not want to move nameservers just to forward mail.',
             'You want the same setup to work on every domain you own, whichever provider each one uses.',
             'You do not want mail routing tied to an account.',
             'You want mail from senders with weak authentication forwarded with a safe From line; Cloudflare rejects mail that fails both SPF and DKIM.'],
         leave='Turn off Email Routing for the domain in the Cloudflare dashboard so its MX records are removed, then add the two CatchAll.mx records. Our <a href="/guides/cloudflare/">Cloudflare guide</a> has the exact fields.',
         sources=[('Pricing', 'https://developers.cloudflare.com/email-service/platform/pricing/'), ('Limits', 'https://developers.cloudflare.com/email-service/platform/limits/'),
                  ('Getting started', 'https://developers.cloudflare.com/email-service/get-started/route-emails/'), ('Destination addresses', 'https://developers.cloudflare.com/email-service/configuration/destination-addresses/'),
                  ('Postmaster', 'https://developers.cloudflare.com/email-routing/postmaster/')]),
]


def cmp_table(names, columns):
    rows = ''.join('<tr><th scope="row">' + esc(k) + '</th>' + ''.join(f'<td>{esc(c[k])}</td>' for c in columns) + '</tr>' for k in OURS)
    return (f'<div class="cmp-wrap"><table class="cmp cmp{len(names)}"><thead><tr><th></th>' + ''.join(f'<th scope="col">{esc(n)}</th>' for n in names)
            + f'</tr></thead><tbody>{rows}</tbody></table></div>')


def build_compare():
    crumb = [('catchall.mx', '/'), ('Compare', '/compare/')]
    for rv in RIVALS:
        name, short = rv['name'], rv.get('short', rv['name'])
        body = head(crumb, f'CatchAll.mx and {esc(name)} compared', esc(rv['verdict']))
        checked = rv.get('checked', CHECKED)
        body += sec('Side by side', cmp_table(['CatchAll.mx', name], [OURS, rv['theirs']])
                    + f'\n                <p class="soft">{esc(short)} details were read from their own website on {checked} and will change. Their site is the authority; the sources are listed below.</p>',
                    f'Checked {checked}.')
        body += sec('Which one fits', f'''
                <h3>{esc(short)} is the better choice if</h3>
                <ul>{''.join(f'<li>{x}</li>' for x in rv['them'])}</ul>
                <h3>CatchAll.mx is the better choice if</h3>
                <ul>{''.join(f'<li>{x}</li>' for x in rv['us'])}</ul>''', 'An honest read.')
        body += sec(f'Moving from {esc(short)}', f'''
                <ol>
                    <li>{rv['leave']}</li>
                    <li>Add an MX record for <code>{MX_HOST}</code> with priority 10, and a TXT record <code>catchall-forward=you@example.com</code>. The <a href="/setup/">record builder</a> reads your domain and lists exactly what to add and delete.</li>
                    <li>Check the domain on the <a href="/">homepage</a> and send the confirmation email to your inbox.</li>
                </ol>
                <p class="soft">Mail sent during the switch is not lost: sending servers retry for days, and mail that arrives before you confirm waits up to 24 hours.</p>''')
        body += sec('Sources', links([(f'{short}: {t}', u.split('//')[1], u) for t, u in rv['sources']]
                                     + [('CatchAll.mx: source code', 'github.com/ntngyl/catchall.mx', 'https://github.com/ntngyl/catchall.mx')]),
                    'Where each fact comes from.')
        others = [(f'CatchAll.mx and {q["name"]}', q['verdict'].split('. ')[0] + '.', f'/compare/{q["slug"]}/') for q in RIVALS if q is not rv]
        body += sec('Other comparisons', links(others))
        page(f'compare/{rv["slug"]}', f'CatchAll.mx vs {name}: free email forwarding compared',
             f'An honest comparison of CatchAll.mx and {name} for forwarding email on your own domain: price, limits, accounts, setup, privacy and when each is the better choice.',
             body)

    body = head(crumb[:1], 'How CatchAll.mx compares',
                'There are good ways to forward mail for your own domain, and some will suit you better than this one. '
                'Here is what each offers for free, read from their own websites.')
    body += sec('The free options', cmp_table(['CatchAll.mx'] + [r.get('short', r['name']) for r in RIVALS], [OURS] + [r['theirs'] for r in RIVALS])
                + f'\n                <p class="soft">Details of other services were read from their own websites on {CHECKED} and will change. Each comparison page lists its sources.</p>',
                f'Checked {CHECKED}.').replace('<section class="sec">', '<section class="sec wide">', 1)
    body += sec('The short version', '''
                <ul>
                    <li><b>You want to send mail as your domain too:</b> ImprovMX or Forward Email, on a paid plan.</li>
                    <li><b>Your DNS is already at Cloudflare and you want no limits to think about:</b> Cloudflare Email Routing.</li>
                    <li><b>You want forwarding and nothing else, with no account, on any DNS provider:</b> CatchAll.mx.</li>
                </ul>''')
    body += sec('One by one', links([(f'CatchAll.mx and {r["name"]}', r['verdict'].split('. ')[0] + '.', f'/compare/{r["slug"]}/') for r in RIVALS]))
    page('compare', 'CatchAll.mx compared with ImprovMX, Forward Email and Cloudflare Email Routing',
         'Free email forwarding services compared side by side: CatchAll.mx, ImprovMX, Forward Email and Cloudflare Email Routing. Limits, accounts, setup and privacy, with sources.',
         body)



def build_llms():
    """Plain-text descriptions of the service for AI assistants (llms.txt convention)."""
    intro = f"""# CatchAll.mx

> CatchAll.mx is a free catch-all email forwarding service for custom domains. It is configured entirely with DNS records: one MX record and one TXT record forward every address at a domain to an existing inbox such as Gmail or Outlook. There is no account, no dashboard and no paid plan, and mail is not stored after delivery. The code is open source (MIT).

Facts on this page were last reviewed on {CHECKED}.
"""
    pages = f"""
## Main pages

- [Homepage and domain checker]({SITE}/): what the service does, setup in three steps, privacy, common questions
- [Record builder]({SITE}/setup/): reads a domain's current DNS and lists the exact records to add, change or delete
- [Setup guides by DNS provider]({SITE}/guides/): {", ".join(p["name"] for p in PROVIDERS)}
- [Comparison with other forwarders]({SITE}/compare/): {", ".join(r["name"] for r in RIVALS)}
- [Free email DNS tools]({SITE}/tools/): MX lookup, SPF checker, DKIM checker, DMARC checker, and an [email tester]({SITE}/tools/email-tester/) that grades a real message (SPF, DKIM, DMARC, spam score)
- [Inbound email webhooks]({SITE}/docs/webhooks/): receive a domain's email as signed JSON POSTs, free, with one DNS record
- [Blog]({SITE}/blog/):
{"".join(f"  - [{re.sub(r'<[^>]+>', '', x['h1'])}]({SITE}/blog/{x['slug']}/)" + chr(10) for x in load_articles("blog")).rstrip()}
- Catch-all in other email services: {"; ".join(f"{SITE}/guides/{x['slug']}/" for x in load_articles("guides"))}
- [Source code](https://github.com/ntngyl/catchall.mx)
- [Full reference for AI assistants]({SITE}/llms-full.txt)
"""
    with open(os.path.join(ROOT, 'llms.txt'), 'w') as f:
        f.write(intro + pages)

    facts = '\n'.join(f'- **{k}:** {v}' for k, v in OURS.items())
    rivals = ''
    for r in RIVALS:
        rivals += f'\n### CatchAll.mx compared with {r["name"]}\n\n{r["verdict"]}\n\n'
        rivals += f'{r["name"]} is the better choice if:\n' + ''.join('- ' + re.sub(r'<[^>]+>', '', x) + '\n' for x in r['them'])
        rivals += '\nCatchAll.mx is the better choice if:\n' + ''.join('- ' + re.sub(r'<[^>]+>', '', x) + '\n' for x in r['us'])
        rivals += f'\nDetails: {SITE}/compare/{r["slug"]}/\n'
    full = intro + f"""
## How to set it up

1. At the domain's DNS provider, delete any existing MX records. A domain's mail can go to only one service.
2. Add an MX record on the domain itself (host `@`): value `{MX_HOST}`, priority 10.
3. Add a TXT record on the domain itself (host `@`): value `catchall-forward=you@example.com`, using the inbox that should receive the mail.
4. Open {SITE}/ and check the domain. When both records are found, a button sends a confirmation email to that inbox. Click the link in it. Forwarding starts immediately.

The confirmation exists so that nobody can point a domain at someone else's mailbox. Someone with many domains can list them at {SITE}/confirm/ and confirm them all with one email; the link confirms exactly the listed domains. A mailbox receives at most five confirmation emails a day. The link is valid for 24 hours. Mail that arrives before confirmation is held for up to 24 hours and delivered when the mailbox confirms.

Developers can add catchall-webhook=https://... to have each email POSTed as signed JSON (sender, subject, text, HTML, attachments), with or without a forward address, and catchall-route=orders:https://... to post a single address to its own webhook; see {SITE}/docs/webhooks/.

To stop using the service, delete the two records. There is no account to close.

## All DNS records

Every setting is a TXT record on the domain itself.

| Record | Meaning |
|---|---|
| `catchall-forward=you@example.com` | Default destination for every address at the domain. Required unless the domain uses `catchall-webhook`. |
| `catchall-webhook=https://yourapp.com/hook` | POST every email as signed JSON to this URL (before forwarding, if there is a forward address too). |
| `catchall-route=sales:team@example.com` | Send one address to a different mailbox, or to its own webhook (`orders:https://yourapp.com/orders`). `*` works as a wildcard, for example `shop-*:orders@example.com`. Up to 25 routes. |
| `catchall-block=old,promo-*` | Refuse mail to these addresses. Senders get a "550 address not accepted" reply. |
| `catchall-only=hello,billing` | Accept only the listed addresses and refuse all others. |
| `catchall-limit=200` | Emails forwarded per day for the domain, to set a lower limit. Default and maximum 300 (subdomains share it); established domains can ask postmaster@catchall.mx for more. |
| `catchall-spam=strict` | Spam filtering level: `strict`, `moderate` (default) or `off`. |
| `catchall-size=5` | Lower the largest accepted message, in MB. Default and maximum 20. |

Order of evaluation for an incoming address: block list, then allow list, then single-address routes, then the default destination. A `+tag` in the address is ignored when matching.

Optional DKIM: publishing one TXT record at `catchall._domainkey.<domain>` (the value is shown at {SITE}/dkim/setup) lets forwarded mail that needs re-signing be signed by the user's own domain.

## Facts and limits

{facts}

## How forwarded mail is handled

- If the original message has a valid DKIM signature from its own From domain (mail from Gmail, Outlook, Yahoo and most companies does), it is forwarded unchanged and the sender appears exactly as sent.
- If it has no such signature, forwarding it unchanged would fail authentication at the receiving mailbox. The From line is then rewritten to `"Sender Name - user at example.com via CatchAll" <forwarded@...>`, the original sender is put in Reply-To so replies reach the right person, and the message is DKIM-signed by CatchAll.mx or by the user's own domain if DKIM is set up.
- Mail that fails the sender's own DMARC policy is not vouched for.
- Sending mail as the domain is not possible. The service only receives and forwards.

## Privacy

A message arrives, the domain's DNS is read to find the destination, the message passes a spam filter on the same server, is forwarded, and the copy is deleted once the destination provider accepts it. Message content is not sent to any third party. Stored: confirmed status per domain (mailboxes as fingerprints), a daily count per domain, delivery logs for 7 days, mail waiting for an unconfirmed mailbox for at most 24 hours, and suspected forgeries for at most 7 days. The website has no analytics and no cookies.

## Who it suits and who it does not

Suits: people with one or several custom domains who want mail to any address delivered to an inbox they already use; developers and side projects; anyone who wants a separate address per shop or newsletter to trace leaks.

Does not suit: anyone who needs to send as the domain, needs messages over 20 MB, needs high daily volume, wants a delivery dashboard or guaranteed uptime, or does not want the destination address visible in public DNS.

## Alternatives
{rivals}
## Setup guides for specific DNS providers

""" + ''.join(f'- {p["name"]}: {SITE}/guides/{p["slug"]}/\n' for p in PROVIDERS) + pages
    with open(os.path.join(ROOT, 'llms-full.txt'), 'w') as f:
        f.write(full)


def build_sitemap():
    today = date.today().isoformat()
    urls = [''] + ['setup/'] + [p + '/' for p in written if p not in unlisted]
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for u in urls:
        xml += f'  <url><loc>{SITE}/{u}</loc><lastmod>{today}</lastmod></url>\n'
    xml += '</urlset>\n'
    with open(os.path.join(ROOT, 'sitemap.xml'), 'w') as f:
        f.write(xml)
    with open(os.path.join(ROOT, 'robots.txt'), 'w') as f:
        ai = ''.join(f'User-agent: {b}\n' for b in ('GPTBot', 'OAI-SearchBot', 'ChatGPT-User', 'ClaudeBot', 'Claude-SearchBot',
                                                     'Claude-User', 'PerplexityBot', 'Perplexity-User', 'Google-Extended',
                                                     'Applebot-Extended', 'CCBot', 'Bingbot'))
        rules = 'Allow: /\nDisallow: /api/\nDisallow: /verify/\nDisallow: /quarantine\n'
        f.write(f'# AI assistants and search engines are welcome. A plain-text summary is at /llms.txt\n'
                f'{ai}{rules}\nUser-agent: *\n{rules}\nSitemap: {SITE}/sitemap.xml\n')
    build_llms()


# ------------------------------------------------------------------ confirm many domains at once

CONFIRM_JS = """
        <script>
        (function () {
            const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g,
                (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
            const TEXT = {
                sent: ['good', 'Listed in the email to'],
                confirmed: ['good', 'Already confirmed for'],
                recent: ['', 'An email went out a few minutes ago to'],
                limit: ['bad', "Today's confirmation emails are used up for"],
                declined: ['bad', 'Blocked by'],
                'not-ready': ['bad', 'Records not complete yet. Check it on the homepage.'],
                invalid: ['bad', 'Not a domain name.'],
                failed: ['bad', 'Could not send. Try again in a moment. Inbox:'],
            };
            const ta = document.getElementById('bulk-domains'), btn = document.getElementById('bulk-go'), out = document.getElementById('bulk-out');
            const q = new URLSearchParams(location.search).get('domains');
            if (q) ta.value = q.split(/[\\s,;]+/).join('\\n');
            btn.addEventListener('click', async () => {
                if (!ta.value.trim()) { ta.focus(); return; }
                btn.disabled = true; btn.textContent = 'Checking…';
                out.innerHTML = '<p class="soft">Reading DNS records for each domain…</p>';
                try {
                    const res = await fetch('/api/confirm-bulk', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                                                 body: JSON.stringify({domains: ta.value})});
                    const data = await res.json();
                    if (data.error) { out.innerHTML = `<p style="color:var(--bad)">${esc(data.error)}</p>`; return; }
                    const sent = [...new Set(data.results.filter((x) => x.state === 'sent').map((x) => x.address))];
                    let h = sent.length ? `<div class="tip"><b>Check your inbox.</b> One email went to ${sent.map((a) => `<span class="mono">${esc(a)}</span>`).join(', ')}. Click <b>Accept all</b> in it. Look in spam too.</div>` : '';
                    h += '<table>' + data.results.map((x) => {
                        const t = TEXT[x.state] || TEXT.failed;
                        const color = t[0] === 'good' ? 'var(--good)' : (t[0] === 'bad' ? 'var(--bad)' : 'var(--soft)');
                        const who = x.address && !['not-ready', 'invalid'].includes(x.state) ? ` <span class="mono">${esc(x.address)}</span>` : '';
                        return `<tr><td class="mono">${esc(x.domain)}</td><td style="color:${color}">${esc(t[1])}${who}</td></tr>`;
                    }).join('') + '</table>';
                    out.innerHTML = h;
                } catch (e) {
                    out.innerHTML = '<p style="color:var(--bad)">The request did not go through. Please try again.</p>';
                } finally { btn.disabled = false; btn.textContent = 'Send one confirmation email'; }
            });
        })();
        </script>"""

CONFIRM_FORM = """
                <textarea id="bulk-domains" rows="8" spellcheck="false" autocapitalize="none" aria-label="Your domains"
                    style="width:100%;padding:12px 14px;font:15px var(--mono);border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--ink);resize:vertical"
                    placeholder="example.com&#10;example.net&#10;my-side-project.dev"></textarea>
                <p class="soft" style="margin-top:6px">One per line, or separated by spaces or commas. Up to 50 at a time.</p>
                <div class="field-row"><button class="btn" id="bulk-go">Send one confirmation email</button></div>
                <div id="bulk-out" style="margin-top:18px"></div>"""

CONFIRM_HOW = """
                <ul>
                    <li>We check every domain's MX and TXT records. Domains that are not ready are listed, and left out.</li>
                    <li>Each inbox that receives mail gets <b>one</b> email with the list. <b>Accept all</b> confirms those domains and no others; <b>Block all</b> refuses them.</li>
                    <li>Domains that are already confirmed are skipped. The link works once, for 24 hours.</li>
                    <li>An inbox gets at most five confirmation emails a day, so nobody can flood an address by pointing domains at it.</li>
                </ul>"""


def build_confirm():
    crumb = [('catchall.mx', '/')]
    body = head(crumb, 'Confirm many domains at once',
                'Set up the two DNS records on every domain first. Then list them here: each inbox gets one email naming '
                'exactly those domains, and one click confirms them all.')
    body += sec('Your domains', CONFIRM_FORM, 'Each one must already point here.')
    body += sec('How it works', CONFIRM_HOW)
    body += CONFIRM_JS
    page('confirm', 'Confirm Many Domains at Once: One Email, One Click',
         'Set up catch-all forwarding on many domains, then confirm them all with a single email. Free, no account.',
         body, '', ld=[crumbs_ld([('catchall.mx', '/'), ('Confirm many domains', '/confirm/')])], index=False)


# ------------------------------------------------------------------ email tester

TESTER_BOX = """
                <div class="tool" id="tester">
                    <div class="field-row"><button class="btn" id="tester-start">Get a test address</button></div>
                    <div id="tester-out"></div>
                </div>"""

TESTER_HOW = """
                <ol class="steps">
                    <li><b>Get a test address.</b><p>It is made for you alone and works for 24 hours. You also get a report link, so a late delivery still shows up.</p></li>
                    <li><b>Send a normal email to it.</b><p>From the mailbox, app or newsletter tool you want to check. Write it like a real message; an empty one scores worse than real mail would.</p></li>
                    <li><b>Read the result.</b><p>SPF, DKIM and DMARC as a receiving server sees them, the sending server's reverse DNS, blocklists, and a spam score, each with what to change.</p></li>
                </ol>"""


def build_tester():
    crumb = [('catchall.mx', '/'), ('DNS tools', '/tools/')]
    body = head(crumb, 'Email tester: check SPF, DKIM and DMARC on a real email',
                'Send one email to a test address and see exactly how a receiving server judges it: '
                'SPF, DKIM, DMARC, the sending server and the spam score. Free, no sign-up.',
                TESTER_BOX)
    body += sec('How it works', TESTER_HOW)
    q_html, q_ld = faq([
        ('Why test a real email instead of the DNS records?',
         'The records only say what should happen. A real message shows what does: which server actually sent it, '
         'whether your provider signs it with DKIM, and whether the domain in the From address lines up with the one SPF '
         'and DKIM checked. That last part, DMARC alignment, is where most setups go wrong and only shows up on a real message.'),
        ('Is my email stored?',
         'No. The message is read once, in memory, and thrown away. Only the result (pass or fail for each check, the '
         'sending domain and server, the spam score) is kept, and it is deleted when the test address expires, 24 hours after you created it.'),
        ('Nothing shows up. What now?',
         'Some senders take minutes or hours; keep the report link and open it later. Check that you sent to the exact address, and that it has not expired. If your server is on a major blocklist, '
         'our server refuses the connection before the message arrives; that alone tells you the problem is the sending server.'),
        ('SPF passes but DMARC fails. Why?',
         'SPF checks the bounce address, which many services set to their own domain. DMARC needs SPF or DKIM to pass for '
         'the domain in the From address. The fix is usually to turn on DKIM signing for your own domain at the service you send with.'),
        ('What spam score is good?',
         'Under 6 is fine. From 6, many filters put mail in spam; from 15, most reject it. The table lists the rules '
         'that added the most points, which is where to start.'),
    ])
    body += q_html
    body += other_tools('/tools/email-tester/')
    body += '\n        <script src="/tester.js?v=2" defer></script>'
    d = ('Free email tester: send an email to a test address and see its SPF, DKIM and DMARC results, '
         'reverse DNS, blocklists and spam score, with what to fix. Nothing is stored.')
    page('tools/email-tester', 'Email Tester: Check SPF, DKIM and DMARC on a Real Email', d, body, 'tools',
         ld=[tool_ld('Email tester', '/tools/email-tester/', d), q_ld,
             crumbs_ld([('catchall.mx', '/'), ('DNS tools', '/tools/'), ('Email tester', '/tools/email-tester/')])])


# ------------------------------------------------------------------ webhook docs

WEBHOOK_PAYLOAD = '''{
  "event": "email.received",
  "id": "4Dk2x7Q1-9f3a2b1c",
  "domain": "yourdomain.com",
  "recipient": "orders@yourdomain.com",
  "envelope_from": "ann@example.org",
  "from": {"name": "Ann", "address": "ann@example.org"},
  "to": [{"name": "", "address": "orders@yourdomain.com"}],
  "cc": [],
  "reply_to": [],
  "subject": "Order #1042",
  "date": "Tue, 01 Dec 2026 14:00:00 +0000",
  "message_id": "&lt;CAJb...@mail.gmail.com&gt;",
  "in_reply_to": null,
  "headers": [["From", "Ann &lt;ann@example.org&gt;"], ["Subject", "Order #1042"]],
  "text": "Hi, here is my order...",
  "html": "&lt;p&gt;Hi, here is my order...&lt;/p&gt;",
  "attachments": [
    {"filename": "order.pdf", "content_type": "application/pdf", "size": 18231,
     "content_id": null, "content_base64": "JVBERi0xLjQK..."}
  ],
  "auth": {"spf": "...", "dkim": "...", "passed": true, "suspicious_score": null},
  "size": 24712,
  "received_at": 1796134091
}'''

WEBHOOK_PY = '''import hashlib, hmac, json, os, time
from flask import Flask, request, abort

app = Flask(__name__)
SECRET = os.environ.get("CATCHALL_SECRET", "")

@app.post("/inbound-mail")
def inbound():
    raw = request.get_data()
    data = json.loads(raw)
    if data.get("type") == "url_verification":
        if not SECRET:
            print("catchall.mx signing secret:", data["secret"])   # copy it into CATCHALL_SECRET once
        return {"challenge": data["challenge"]}

    sig = dict(p.split("=", 1) for p in request.headers.get("X-Catchall-Signature", "").split(",") if "=" in p)
    expected = hmac.new(SECRET.encode(), sig.get("t", "").encode() + b"." + raw, hashlib.sha256).hexdigest()
    if not SECRET or not hmac.compare_digest(expected, sig.get("v1", "")) or abs(time.time() - int(sig.get("t", 0))) > 300:
        abort(401)

    print(data["recipient"], data["subject"])   # your code here
    return "", 204'''

WEBHOOK_JS = '''import crypto from "node:crypto";
import express from "express";

const app = express();
const SECRET = process.env.CATCHALL_SECRET || "";

app.post("/inbound-mail", express.raw({ type: "application/json", limit: "40mb" }), (req, res) => {
  const data = JSON.parse(req.body);
  if (data.type === "url_verification") {
    if (!SECRET) console.log("catchall.mx signing secret:", data.secret);   // copy it into CATCHALL_SECRET once
    return res.json({ challenge: data.challenge });
  }

  const sig = Object.fromEntries((req.get("X-Catchall-Signature") || "").split(",").map((p) => p.split("=")));
  const expected = crypto.createHmac("sha256", SECRET).update(`${sig.t}.`).update(req.body).digest("hex");
  const fresh = Math.abs(Date.now() / 1000 - Number(sig.t)) < 300;
  const same = sig.v1 && sig.v1.length === expected.length &&
               crypto.timingSafeEqual(Buffer.from(expected), Buffer.from(sig.v1));
  if (!SECRET || !fresh || !same) return res.sendStatus(401);

  console.log(data.recipient, data.subject);   // your code here
  res.sendStatus(204);
});

app.listen(3000);'''


def build_webhook_docs():
    crumb = [('catchall.mx', '/')]
    body = head(crumb, 'Webhooks: receive email as JSON',
                'Add one DNS record and every email to your domain is POSTed to your URL as JSON: sender, subject, '
                'text, HTML and attachments. Free, no account, nothing stored.')
    body += sec('Set it up', f'''
                <ol class="steps">
                    <li><b>Point the domain\'s mail here.</b><p>An MX record: host <code>@</code>, value <code>{MX_HOST}</code>, priority 10.</p></li>
                    <li><b>Add the webhook record.</b><p>A TXT record on the domain itself:</p>
                        <div class="rec"><span class="t">TXT</span><span class="v">catchall-webhook=https://yourapp.com/inbound-mail</span><button class="copy" data-copy="catchall-webhook=https://yourapp.com/inbound-mail">Copy</button></div>
                        <p>With no <code>catchall-forward</code> record, mail goes only to the webhook. With both, each email is posted to the webhook and also forwarded to the inbox.</p>
                        <p>Only some addresses? Route them: <code>catchall-route=orders:https://yourapp.com/orders</code> posts mail for <code>orders@</code> to that URL (and only there), while the rest of the domain is forwarded as usual. The <a href="/setup/">record builder</a> writes these records for you.</p></li>
                    <li><b>Answer the challenge once.</b><p>Check the domain on the <a href="/">homepage</a> and click <b>Verify webhook</b> (or just send it an email). We POST a one-time challenge; your endpoint answers with it, as in the code below. It also brings your signing secret.</p></li>
                    <li><b>Send a test.</b><p>The homepage checker then offers <b>Send me a test email</b>, which goes through the real mail path to your endpoint.</p></li>
                </ol>''')
    body += sec('The verification request', '''
                <p>A POST with <code>X-Catchall-Event: url_verification</code> and this body:</p>
                <pre><code>{"type": "url_verification", "domain": "yourdomain.com",
 "challenge": "q3Vf...", "secret": "whsec_...", "docs": "https://catchall.mx/docs/webhooks/"}</code></pre>
                <p>Answer HTTP 200 with a body that contains the <code>challenge</code> value, for example <code>{"challenge": "q3Vf..."}</code>. Copy the <code>secret</code> into your app's configuration once: it signs every delivery and never changes for this domain and URL. After that, ignore the <code>secret</code> field of any later verification request, since anyone can send your public endpoint a request that looks like one. Verification lasts 30 days and renews with every delivery your endpoint accepts.</p>''',
                'Proves the endpoint wants this domain\'s mail.')
    body += sec('Each email', f'''
                <p>A POST with <code>Content-Type: application/json</code>, <code>X-Catchall-Event: email.received</code>, <code>X-Catchall-Delivery</code> (the <code>id</code>, the same on retries) and <code>X-Catchall-Signature</code>.</p>
                <pre><code>{WEBHOOK_PAYLOAD}</code></pre>
                <ul>
                    <li><code>text</code> and <code>html</code> are <code>null</code> when the message has no such part.</li>
                    <li>Attachments are included in full, base64-encoded. Messages are at most 20 MB.</li>
                    <li><code>headers</code> keeps every header, in order, as name/value pairs.</li>
                    <li><code>envelope_from</code> is the sender\'s bounce address; <code>from</code> is what a mail program shows.</li>
                </ul>''', 'The payload.')
    body += sec('Check the signature', f'''
                <p><code>X-Catchall-Signature: t=&lt;unix time&gt;,v1=&lt;hex&gt;</code>, where <code>v1</code> is HMAC-SHA256 of <code>"&lt;t&gt;." + raw request body</code> with your secret. Compute it over the raw bytes, before parsing the JSON, and reject old timestamps.</p>
                <h3>Python (Flask)</h3>
                <pre><code>{esc(WEBHOOK_PY)}</code></pre>
                <h3>Node.js (Express)</h3>
                <pre><code>{esc(WEBHOOK_JS)}</code></pre>''')
    body += sec('Delivery and retries', '''
                <ul>
                    <li>Any 2xx answer counts as delivered. Anything else, a timeout (15 seconds) or a connection error, and the email is retried: after a few minutes, then less often, for up to 5 days. The sender gets a bounce only if every retry fails.</li>
                    <li>Retries carry the same <code>id</code>, so you can ignore duplicates.</li>
                    <li>With a forward address too, the webhook is posted first; the inbox copy goes out once the webhook has accepted it.</li>
                    <li>The URL must be <code>https://</code> on port 443, use a host name (not an IP) that resolves to public addresses only. Redirects are not followed.</li>
                    <li>Address rules (<code>catchall-block</code>, <code>catchall-only</code>) and the daily limit apply as for forwarding. Obvious spam is dropped; doubtful mail is delivered with <code>auth.passed: false</code> and a <code>suspicious_score</code>, so you decide.</li>
                    <li>Nothing is stored on our side: the email is posted and gone. While it waits for a retry it sits only in the mail server\'s own queue.</li>
                </ul>''')
    q_html, q_ld = faq([
        ('Is there a limit?', 'The same as forwarding: 300 emails a day per domain, subdomains included. Established domains can ask for more.'),
        ('Can different addresses go to different webhooks?', 'Yes. Add catchall-route=orders:https://yourapp.com/orders (comma-separate several, * works as a wildcard). Mail for a routed address goes only to its own webhook; every other address follows catchall-webhook or catchall-forward. Each URL answers its own challenge and gets its own secret.'),
        ('How do I change the URL?', 'Change the TXT record. A new URL gets its own challenge and its own secret.'),
        ('Can I reply to the emails?', 'This only receives. Reply from your own mail system to the address in from or reply_to.'),
    ])
    body += q_html
    page('docs/webhooks', 'Inbound Email Webhook: Receive Email as JSON, Free',
         'Receive email at your domain as a JSON webhook: one DNS record, signed requests, attachments included, retries for 5 days. Free, no account.',
         body, '', ld=[q_ld, crumbs_ld([('catchall.mx', '/'), ('Webhooks', '/docs/webhooks/')])])



# ------------------------------------------------------------------ privacy and status (trust pages)

PRIVACY_REVIEWED = '3 December 2026'

PRIVACY_KEPT = [
    ('Mail on its way through', 'While a message is being delivered it sits in the mail server\'s queue. Normally that is seconds. If the receiving side is down, it waits there and is retried for up to 5 days, then returned to the sender.'),
    ('Mail for a mailbox that has not confirmed yet', 'Kept until the mailbox owner clicks the confirmation link, then delivered. Deleted after 24 hours if nobody does.'),
    ('Suspected forgeries', 'A message that fails the sender checks <em>and</em> looks like spam is held back instead of forwarded, for 7 days at most, then deleted. Only the confirmed mailbox for that domain can release it.'),
    ('Mail to our own addresses', 'Mail to privacy@, abuse@ and postmaster@catchall.mx is forwarded to the administrator\'s inbox and handled there.'),
    ('Mail-server logs', 'For each message: sender and recipient addresses, the forwarding address, the sending server\'s IP address, size, time and result. Used to fix delivery problems and stop abuse. Deleted after 7 days.'),
    ('Which domains are set up', 'The domain name and when it was confirmed. Each confirmed mailbox is stored as a fingerprint (a one-way hash), not as the address. Until a confirmation link is clicked, the pending link and the address it went to are kept, for 24 hours at most.'),
    ('Counters', 'How many emails each domain and each mailbox received today, for the limits; mailboxes are counted by fingerprint. Counters expire after a day or less. Rate limits on the website count by a fingerprint of your IP address, for an hour.'),
    ('Blocks and abuse reports', 'When a mailbox owner clicks Block, that domain and mailbox are kept so the block keeps working. Abuse reports sent through the site (the domain, what you wrote, and the email address you gave) are kept for review, the most recent 500. Domains and forwarding addresses blocked for abuse are kept on a block list.'),
    ('DKIM keys', 'If you turn on signing with your domain\'s own key, the private key is kept on the server, because signing needs it.'),
    ('Webhooks', 'A fingerprint of the domain and URL, for 30 days after the last delivery, to remember that the endpoint answered its challenge. The signing secret is calculated each time, not stored.'),
    ('Email tester', 'The verdict for your test (SPF, DKIM, DMARC, spam score), for 24 hours, so the report link works. The message itself is analysed and discarded.'),
    ('Website visits', 'The web server logs each request: a shortened IP address (1.2.3.4 is logged as 1.2.3.0), the page, the time, the browser\'s name and the referring page. These logs feed private visitor counts and are deleted after 90 days.'),
    ('Backups', 'The configuration and the database of domains, confirmations, blocks and counters described above are backed up nightly to an offline copy kept by the administrator. Backups never contain mail or mail-server logs.'),
]

# privacy@, abuse@ and postmaster@ are aliased in Postfix (/etc/postfix/catchall_aliases)
PRIVACY_CONTACT = ('                    <li><b>Ask what we hold, or ask us to delete it:</b> email <a href="mailto:privacy@catchall.mx">privacy@catchall.mx</a>. '
                   'As there are no accounts, we will ask you to show that the domain or mailbox is yours, usually by adding a TXT record or replying from the mailbox.</li>\n'
                   '                    <li><b>Report abuse:</b> use the <a href="/report">report form</a>, or email <a href="mailto:abuse@catchall.mx">abuse@catchall.mx</a>.</li>')

PRIVACY_NOT = [
    'Read, analyse or keep what your mail says. Spam filtering is automatic and happens on our own server.',
    'Add tracking pixels, rewrite links or insert anything into the message, apart from the standard headers forwarding requires.',
    'Sell, share or rent addresses, domains or anything else. There are no advertisers and no partners.',
    'Use analytics scripts, tracking cookies or third-party code on this site. The only cookie is the administrator\'s sign-in for the private stats page.',
    'Ask for an account, a name or a password, so there is no profile to leak.',
]


def build_privacy():
    crumb = [('catchall.mx', '/')]
    body = head(crumb, 'Privacy',
                'catchall.mx forwards mail; it does not keep it. This page lists everything the service does keep, '
                f'why, and for how long. Last reviewed {PRIVACY_REVIEWED}.')
    rows = ''.join(f'<tr><td><b>{k}</b></td><td>{v}</td></tr>' for k, v in PRIVACY_KEPT)
    body += sec('What is kept, and for how long', f'''
                <p>Mail passes through: we look up your domain\'s DNS to see where a message goes, check the sender, forward it,
                and delete our copy once the receiving mail server has accepted it. Everything that stays behind, even briefly, is in this table.</p>
                <table>{rows}</table>''', 'The complete list.')
    body += sec('What we do not do', '<ul>' + ''.join(f'<li>{x}</li>' for x in PRIVACY_NOT) + '</ul>')
    body += sec('Who else sees anything', '''
                <p>No one receives your messages from us, apart from the mailbox or webhook you set up. Two kinds of lookups do leave the server, as with any mail server that filters spam:</p>
                <ul>
                    <li><b>Blocklists.</b> The sending server\'s IP address, and the domains of links in a message, are looked up in public blocklists (Spamhaus, SpamCop, Mailspike and others) over DNS.</li>
                    <li><b>Spam fingerprints.</b> The spam filter (rspamd) compares one-way fingerprints of message text and attachments with rspamd.com\'s shared database of known spam. The fingerprints cannot be turned back into the text, and the text itself is never sent.</li>
                </ul>
                <p>The server is a virtual machine rented from RackNerd, in the United States. Like any hosting company, they could in principle access what is on it.</p>''')
    body += sec('Your rights, without an account', f'''
                <ul>
                    <li><b>Stop forwarding:</b> remove the <code>catchall-forward</code> or <code>catchall-webhook</code> record, or point the MX record elsewhere. Nothing new arrives from that moment.</li>
                    <li><b>Refuse a domain\'s mail:</b> use the Block link in the confirmation email. That domain can then never forward to your mailbox.</li>
{PRIVACY_CONTACT}
                </ul>''')
    body += sec('Open source', '''
                <p>You do not have to take this page on trust: the code that handles mail is <a href="https://github.com/ntngyl/catchall.mx">public on GitHub</a>, and the service\'s current state is on the <a href="/status/">status page</a>. If this policy changes, the date at the top changes, and the change is in the code history.</p>''')
    page('privacy', 'Privacy: What catchall.mx Keeps and for How Long',
         'Everything the free email forwarder keeps, why and for how long: mail passes through, logs last 7 days, mailboxes are stored as fingerprints, no tracking.',
         body, '', ld=[crumbs_ld([('catchall.mx', '/'), ('Privacy', '/privacy/')])])


# Incidents are written by hand, newest first: (date, title, what happened).
INCIDENTS = [
    ('2026-12-01', 'Planned restart for security updates',
     'The server was restarted to apply kernel and security updates. Mail arriving in those few minutes was retried by the senders and delivered afterwards.'),
    ('2026-11-24', 'Moved to a new server',
     'The service moved to the server it runs on now.'),
]

STATUS_JS = '''
        <script>
        (function () {
            const $ = (id) => document.getElementById(id);
            const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
            const ago = (secs) => secs < 90 ? 'just now' : secs < 5400 ? `${Math.round(secs / 60)} minutes ago` : secs < 172800 ? `${Math.round(secs / 3600)} hours ago` : `${Math.round(secs / 86400)} days ago`;
            const dur = (s) => s >= 86400 ? `${Math.floor(s / 86400)} days` : s >= 3600 ? `${Math.floor(s / 3600)} hours` : `${Math.floor(s / 60)} minutes`;
            async function load() {
                let d;
                try { d = await (await fetch('/status.json', {cache: 'no-store'})).json(); }
                catch (e) { $('st-head').className = 'res-head warning'; $('st-title').textContent = 'Could not load the status data.'; return; }
                const age = Math.round(Date.now() / 1000 - d.updated);
                const stale = age > 300;
                const ok = d.ok && !stale;
                $('st-head').className = 'res-head ' + (ok ? 'success' : 'error');
                $('st-ic').textContent = ok ? '✓' : '✗';
                $('st-title').textContent = stale ? 'Status checks have stopped reporting. Something may be wrong.'
                    : ok ? 'All systems working.' : 'Some parts are not working right now.';
                $('st-when').textContent = `Checked ${ago(age)}. Server running for ${dur(d.server_uptime)}.`;
                $('st-checks').innerHTML = d.checks.map((c) =>
                    `<div class="note ${c.ok ? 'success' : 'error'}"><span class="ic">${c.ok ? '✓' : '✗'}</span><div><b>${esc(c.name)}</b> ${c.ok ? 'Working.' : 'Not responding.'}</div></div>`).join('');
                const q = d.queue || {};
                $('st-queue').innerHTML = q.waiting == null ? '' :
                    `<div class="note ${q.deferred > 20 ? 'warning' : 'success'}"><span class="ic">${q.deferred > 20 ? '!' : '✓'}</span><div><b>Mail queue</b> ${q.waiting} message${q.waiting === 1 ? '' : 's'} in transit, ${q.deferred} waiting for a retry.</div></div>`;
                const hist = (d.history || []).filter((h) => h.checks);
                const total = hist.reduce((a, h) => a + h.checks, 0);
                const up = total ? hist.reduce((a, h) => a + h.checks * h.uptime / 100, 0) / total * 100 : null;
                $('st-uptime').textContent = up == null ? 'Measured since 2 December 2026.' : `${up.toFixed(2)}% of checks passed over the last ${hist.length} day${hist.length === 1 ? '' : 's'} (measured since 2 December 2026).`;
                $('st-bars').innerHTML = (d.history || []).map((h) => {
                    const cls = h.uptime == null ? 'none' : h.uptime >= 99.5 ? 'good' : h.uptime >= 95 ? 'warn' : 'bad';
                    return `<span class="bar ${cls}" title="${esc(h.day)}: ${h.uptime == null ? 'no data' : h.uptime + '%'}"></span>`;
                }).join('');
                const max = Math.max(1, ...d.days.map((x) => x.delivered + x.refused));
                $('st-days').innerHTML = '<tr><th>Day</th><th>Delivered</th><th>Refused or dropped</th></tr>' + d.days.map((x) =>
                    `<tr><td>${esc(x.day)}</td><td>${x.delivered}</td><td>${x.refused}</td></tr>`).join('');
                $('st-last').textContent = d.last_delivery ? `Last email delivered: ${d.last_delivery} UTC.` : '';
            }
            load(); setInterval(load, 60000);
        })();
        </script>'''


def build_status():
    crumb = [('catchall.mx', '/')]
    body = head(crumb, 'Status',
                'Is catchall.mx working right now? Each part of the service is checked every minute, and this page shows the results.')
    body += sec('Right now', '''
                <div class="res"><div class="res-head" id="st-head"><span class="ic" id="st-ic">…</span><div><b id="st-title">Loading…</b><span class="kind" id="st-when"></span></div></div>
                <div id="st-checks"></div><div id="st-queue"></div></div>
                <p class="soft">This page runs on the same server as the service. If it does not load at all, the server itself is down: mail sent meanwhile waits at the sending servers and is delivered when it is back.</p>''')
    body += sec('Last 30 days', '''
                <div class="bars" id="st-bars"></div>
                <p class="soft" id="st-uptime"></p>''', 'Share of checks that passed, per day.')
    body += sec('Last 7 days', '''
                <table id="st-days"></table>
                <p class="soft" id="st-last"></p>
                <p class="soft">Refused or dropped: mail turned away by the spam and blocklist checks, sent to addresses a domain does not accept, or dropped as spam. Only these totals are published; nothing about individual messages.</p>''', 'Emails handled per day.')
    items = ''.join(f'<h3>{esc(t)}</h3><p><time datetime="{d}">{nice_date(d)}</time>. {esc(x)}</p>' for d, t, x in INCIDENTS)
    body += sec('Incidents and maintenance', items or '<p>None so far.</p>', 'Written up by hand, newest first.')
    body += sec('About these numbers', '''
                <p>Checked every minute: that the server accepts mail, the domain rules check answers, the spam filter, the database,
                DNS lookups (needed to find where mail goes) and the website. The code is <a href="https://github.com/ntngyl/catchall.mx/blob/main/status_check.py">status_check.py</a>; the raw data is at <a href="/status.json">/status.json</a>.
                For what is kept about mail, see <a href="/privacy/">Privacy</a>.</p>''')
    body += STATUS_JS
    page('status', 'Status: Is catchall.mx Working?',
         'Live status of the free catchall.mx email forwarder: each part checked every minute, uptime for the last 30 days, emails handled per day and incidents.',
         body, '', ld=[crumbs_ld([('catchall.mx', '/'), ('Status', '/status/')])])

if __name__ == '__main__':
    build_tools()
    build_tester()
    build_webhook_docs()
    build_confirm()
    build_privacy()
    build_status()
    build_guides()
    build_compare()
    build_articles()
    build_sitemap()
    print(f'{len(written)} pages written:', ', '.join(written))
