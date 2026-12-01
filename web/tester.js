// catchall.mx - email tester: one-time address, then SPF / DKIM / DMARC / spam verdict for the message sent to it.
(function () {
    const box = document.getElementById('tester');
    if (!box) return;
    const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g,
        (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
    const ICON = {success: '✓', error: '✗', warning: '!', info: '→'};
    const startBtn = document.getElementById('tester-start');
    const out = document.getElementById('tester-out');
    let timer = null, since = Date.now();
    const left = (secs) => secs >= 5400 ? `${Math.round(secs / 3600)} hours` : `${Math.max(1, Math.round(secs / 60))} minutes`;
    const reportLink = (token) => `${location.origin}${location.pathname}#${token}`;
    const linkRow = (token) => `<div class="rec"><span class="t">Report link</span><span class="v">${esc(reportLink(token))}</span><button class="copy" data-copy="${esc(reportLink(token))}">Copy</button></div>`;

    const SPF = {
        pass: ['success', (d) => `The sending server is allowed by the SPF record of ${d}.`],
        fail: ['error', (d) => `${d}'s SPF record does not list the server that sent this, and says to reject it.`, 'Add the service you send with to the SPF record (usually an include:).'],
        softfail: ['warning', (d) => `${d}'s SPF record does not list the server that sent this (~all).`, 'Add the service you send with to the SPF record.'],
        neutral: ['warning', (d) => `${d}'s SPF record takes no position on this server (?all).`, 'List your sending services and end the record with ~all or -all.'],
        none: ['warning', (d) => `${d || 'The sender'} has no SPF record.`, 'Publish one: v=spf1 include:<your provider> ~all'],
        permerror: ['error', (d) => `${d}'s SPF record is broken, so it counts as no SPF at all.`, 'Usually more than 10 DNS lookups or a syntax error. The SPF checker shows which.'],
        temperror: ['warning', (d) => `${d}'s SPF record could not be read right now (DNS timeout).`],
    };
    const DKIM = {
        pass: ['success', 'The message is DKIM-signed and the signature checks out.'],
        fail: ['error', 'The DKIM signature does not verify: the message changed after signing, or the public key in DNS does not match.', 'Check that the selector\'s DNS record matches the key your provider signs with.'],
        none: ['warning', 'The message is not DKIM-signed.', 'Turn on DKIM signing at your email provider and publish the record they give you.'],
        temperror: ['warning', 'The DKIM key could not be fetched right now (DNS timeout).'],
        unknown: ['warning', 'The DKIM signature could not be checked.'],
    };
    const DMARC = {
        pass: ['success', (d) => `DMARC passes for ${d}: SPF or DKIM passed for a domain that matches the From address.`],
        fail: ['error', (d, p) => `DMARC fails for ${d}${p ? `, and its policy (p=${p}) tells receivers to ${p === 'reject' ? 'reject' : p === 'quarantine' ? 'send it to spam' : 'just report'} such mail` : ''}.`, 'SPF or DKIM must pass for the domain in the From address, not only for your provider\'s domain.'],
        none: ['warning', (d) => `${d || 'The sender'} has no DMARC record.`, 'Start with: _dmarc TXT "v=DMARC1; p=none; rua=mailto:you@yourdomain"'],
        error: ['error', (d) => `${d}'s DMARC record is not valid.`],
        temperror: ['warning', (d) => `${d}'s DMARC record could not be read right now.`],
    };

    const item = (level, title, text, fix) =>
        `<div class="note ${level}"><span class="ic">${ICON[level]}</span><div><b>${esc(title)}</b> ${esc(text)}${fix ? `<span class="fix">${esc(fix)}</span>` : ''}</div></div>`;

    function render(d) {
        const dom = d.from_domain || d.spf.domain;
        const spf = SPF[d.spf.result] || SPF.none;
        const dk = DKIM[d.dkim.result] || DKIM.unknown;
        const dm = DMARC[d.dmarc.result] || DMARC.none;
        const levels = [spf[0], dk[0], dm[0]];
        const spam = d.spam || {};
        const spamLevel = spam.verdict === 'spam' ? 'error' : spam.verdict === 'likely-spam' ? 'warning' : 'success';
        levels.push(spamLevel);
        const overall = levels.includes('error') ? 'error' : levels.includes('warning') ? 'warning' : 'success';
        const headline = {success: 'This message would be trusted.', warning: 'This message gets through, with things to fix.',
                          error: 'This message is likely to land in spam or be rejected.'}[overall];

        let h = `<div class="res"><div class="res-head ${overall}"><span class="ic">${ICON[overall]}</span><div>` +
                `<span class="kind">Result for mail from ${esc(dom || 'an unknown domain')}</span><b>${esc(headline)}</b></div></div>`;
        h += item(spf[0], `SPF ${d.spf.result}.`, spf[1](d.spf.domain), spf[2]);
        if (d.spf.domain && dom && d.spf.domain !== dom) {
            h += item('info', 'Envelope domain differs.', `SPF was checked for ${d.spf.domain} (the bounce address), while readers see ${dom}. For DMARC, the two need to belong to the same domain, or DKIM has to pass for ${dom}.`);
        }
        const sigs = (d.dkim.signatures || []).map((s) => `${s.domain} (selector ${s.selector}): ${s.result}`).join('; ');
        h += item(dk[0], `DKIM ${d.dkim.result}.`, dk[1] + (sigs ? ` Signatures: ${sigs}.` : ''), dk[2]);
        h += item(dm[0], `DMARC ${d.dmarc.result}.`, dm[1](d.dmarc.domain, d.dmarc.policy), dm[2]);

        const srv = d.server || {};
        if (!srv.name) h += item('warning', 'No reverse DNS.', `The sending server ${srv.ip || ''} has no PTR record. Many receivers distrust servers without one.`, 'Ask whoever runs the server (or your VPS provider) to set reverse DNS to its hostname.');
        else if (!srv.confirmed) h += item('warning', 'Reverse DNS does not match.', `${srv.ip} points to ${srv.name}, but ${srv.name} does not point back to ${srv.ip}.`, 'Make the hostname\'s A record match the IP.');
        else h += item('success', 'Sending server.', `${srv.ip} is ${srv.name}, and the name points back to it.`);

        if (spam.score == null) h += item('warning', 'Spam check unavailable.', 'The spam filter did not answer for this message.');
        else h += item(spamLevel, `Spam score ${spam.score}.`, spamLevel === 'success' ? 'Below the level where filters start to act (6).'
            : spam.verdict === 'spam' ? 'High enough that most filters would reject it (15 or more).' : 'High enough that many filters would put it in spam (6 or more).');
        if ((spam.blocklists || []).length) h += item('error', 'On a blocklist.', `Listed: ${spam.blocklists.join(', ')}. Mail from this server or its links is widely distrusted.`, 'Find out why it was listed, fix that, then request removal from the list.');
        if ((spam.issues || []).length) {
            h += '<table>' + spam.issues.map((i) => `<tr><td class="mono">${esc(i.name)}</td><td>+${esc(i.score)}${i.description ? ` · ${esc(i.description)}` : ''}</td></tr>`).join('') + '</table>';
        }
        const hd = d.headers || {};
        if (!hd.message_id) h += item('warning', 'No Message-ID header.', 'Normal mail always has one; its absence is a spam signal.');
        if (!hd.date) h += item('warning', 'No Date header.', 'Normal mail always has one; its absence is a spam signal.');
        if (hd.list_unsubscribe && !hd.one_click_unsubscribe) h += item('info', 'Unsubscribe without one-click.', 'Gmail and Yahoo ask bulk senders for List-Unsubscribe-Post: List-Unsubscribe=One-Click as well.');
        h += '</div>';
        if (dom) h += `<p class="soft" style="margin-top:14px">Look at the records themselves: <a href="/tools/spf-checker/?domain=${encodeURIComponent(dom)}">SPF</a> · <a href="/tools/dkim-checker/?domain=${encodeURIComponent(dom)}">DKIM</a> · <a href="/tools/dmarc-checker/?domain=${encodeURIComponent(dom)}">DMARC</a> for ${esc(dom)}.</p>`;
        if (d.token) h += `<div style="margin-top:14px">${linkRow(d.token)}</div>`;
        h += `<p class="soft">Only this result is kept: open the link above to see it again. It is deleted ${left(d.expires_in || 0)} from now. The message itself was not stored. <a href="#" id="tester-again">Test another message</a></p>`;
        out.innerHTML = h;
        const again = document.getElementById('tester-again');
        if (again) again.onclick = (e) => { e.preventDefault(); history.replaceState(null, '', location.pathname); start(); };
    }

    function waiting(token, address, expiresIn) {
        out.innerHTML = `<div class="res"><div class="rec"><span class="t">Send to</span><span class="v">${esc(address)}</span><button class="copy" data-copy="${esc(address)}">Copy</button></div>` +
            `<div class="note info"><span class="ic">…</span><div><b>Waiting for your message.</b> Send a normal email to this address from the account or service you want to test. The result appears here by itself, usually within a few seconds of it arriving.</div></div>` +
            `<div class="note info"><span class="ic">→</span><div><b>Delivery can be slow.</b> Keep this link and open it any time in the next ${left(expiresIn)} to see the report:</div></div>${linkRow(token)}</div>`;
    }

    async function poll(token) {
        clearTimeout(timer);
        try {
            const d = await (await fetch(`/api/tester/${encodeURIComponent(token)}`)).json();
            if (d.state === 'done') { d.token = token; render(d); return; }
            if (d.state === 'expired' || d.error) {
                out.innerHTML = '<div class="res plain warning">This test address has expired. Get a new one to try again.</div>';
                startBtn.hidden = false; history.replaceState(null, '', location.pathname); return;
            }
        } catch (e) { /* network blip: keep polling */ }
        // every 4 s at first; after 10 minutes every 30 s (the report link works for 24 hours anyway)
        timer = setTimeout(() => poll(token), Date.now() - since > 600000 ? 30000 : 4000);
    }

    async function start() {
        startBtn.disabled = true; startBtn.textContent = 'Creating…';
        try {
            const d = await (await fetch('/api/tester/new', {method: 'POST'})).json();
            if (d.error) { out.innerHTML = `<div class="res plain error">${esc(d.error)}</div>`; return; }
            history.replaceState(null, '', location.pathname + '#' + d.token);
            startBtn.hidden = true; since = Date.now();
            waiting(d.token, d.address, d.expires_in);
            poll(d.token);
        } catch (e) {
            out.innerHTML = '<div class="res plain error">Could not create a test address. Please try again.</div>';
        } finally { startBtn.disabled = false; startBtn.textContent = 'Get a test address'; }
    }

    startBtn.addEventListener('click', start);
    // A reload keeps the same test: the token sits in the address bar after #
    const t = location.hash.slice(1).toLowerCase();
    if (/^[a-z2-7]{10}$/.test(t)) {
        startBtn.hidden = true;
        fetch(`/api/tester/${t}`).then((r) => r.json()).then((d) => {
            if (d.state === 'done') { d.token = t; render(d); }
            else if (d.state === 'waiting') { waiting(t, `test-${t}@catchall.mx`, d.expires_in); poll(t); }
            else { startBtn.hidden = false; history.replaceState(null, '', location.pathname); }
        }).catch(() => { startBtn.hidden = false; });
    }
})();
