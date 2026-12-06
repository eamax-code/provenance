/* The company stub page (P1-9, pv's /v1/public/companies/{cik}/stub): a company outside the showcase, or one the
   public overview does not cover, shows who it is and its latest filings without a key, never a dead end. No figures:
   those need a key. Links only to sec.gov/Archives; the API's notes word for word. Loaded by company.js on a 404/403. */
(function () {
  'use strict';
  var P = window.CompanyPage, el = P.el, A = /^https:\/\/www\.sec\.gov\/Archives\//, DOT = ' · ';
  var CSS = '.stub{color:var(--ink);gap:28px}.stub .co-head{margin-bottom:4px}.stub-key{display:grid;gap:12px;justify-items:start;padding:18px 20px;border-radius:4px;background:var(--surface);max-width:72ch;font-size:16px}'
    + '.stub-key b{font-size:18px}.stub .co-sec h2{font-size:22px;font-weight:800;letter-spacing:-0.02em}.stub ul{margin:0;padding-left:18px}.stub li{margin:2px 0}.stub-d{white-space:nowrap;width:9rem}';
  var link = function (url, text) { return A.test(url || '') ? el('a', { href: url, target: '_blank', rel: 'noopener', text: text }) : el('span', { text: text }); };
  var month = function (mmdd) { var m = /^(\d{2})\d{2}$/.exec(mmdd || ''); return m ? new Date(2000, +m[1] - 1, 1).toLocaleString('en-US', { month: 'long' }) : null; };
  function fail(host, cik, r) {
    var gone = r.status === 404, again = el('button', { type: 'button', class: 'btn small', text: 'Try again' });
    again.addEventListener('click', function () { window.prvStub(host, cik); });
    host.replaceChildren(el('h1', { class: 'state-title', text: gone ? 'No company with this CIK in the data' : r.status === 429 ? 'Too many requests this minute' : 'This page could not load the company' }),
      gone ? el('p', {}, ['Find a company by name or ticker on ', el('a', { href: '/companies/', text: 'Companies' }), '.']) : el('p', {}, [r.status === 429 ? 'Wait a moment, then try again. ' : 'The service did not answer just now. ', again]));
  }
  window.prvStub = function (host, cik) {
    if (!document.getElementById('stub-css')) document.head.appendChild(el('style', { id: 'stub-css', text: CSS }));
    return fetch('/v1/public/companies/' + parseInt(cik, 10) + '/stub', { headers: { Accept: 'application/json' } }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (b) { return { ok: r.ok, status: r.status, b: b }; });
    }).then(function (r) {
      if (!r.ok) return fail(host, cik, r);
      var s = r.b, n = parseInt(s.cik, 10), name = P.orgName ? P.orgName(s.name) : s.name;
      var chips = (s.tickers || []).map(function (t, i) { return el('span', { class: 'chip', text: t + (s.exchanges && s.exchanges[i] ? DOT + s.exchanges[i] : '') }); });
      var meta = [s.sic && s.sic.label, s.state_of_incorporation && 'incorporated in ' + (P.state(s.state_of_incorporation) || s.state_of_incorporation), month(s.fiscal_year_end) && 'fiscal year ends ' + month(s.fiscal_year_end), 'CIK ' + s.cik].filter(Boolean).join(DOT);
      var rows = (s.filings || []).map(function (f) {
        return el('tr', {}, [el('td', { class: 'stub-d', text: P.date(f.filed_date) }), el('td', {}, [link(f.source_url, f.form_label || f.form)])]);
      });
      host.className = 'state stub';
      host.replaceChildren.apply(host, [
        el('header', { class: 'co-head' }, [el('div', { class: 'co-title' }, [el('h1', { text: name }), chips.length ? el('p', { class: 'co-chips' }, chips) : null, el('p', { class: 'co-meta', text: meta })].filter(Boolean)),
          el('div', { class: 'co-actions' }, [el('a', { class: 'btn', href: '/app/?c=' + n, text: 'Open in the Explorer' }), link('https://www.sec.gov/Archives/edgar/data/' + n + '/', 'EDGAR filings')])]),
        el('div', { class: 'stub-key' }, [el('b', { text: 'Figures for this company need a free key' }), el('p', {}, ['Public pages cover the showcase companies. With a free key, the ', el('a', { href: '/app/?c=' + n, text: 'Explorer' }), ' and the ', el('a', { href: '/docs/', text: 'API' }), ' cover every company that files with the SEC.']), el('a', { class: 'btn primary', href: '/account/', text: 'Get a free key' })]),
        rows.length ? el('section', { class: 'co-sec', 'aria-labelledby': 't-stub-f' }, [el('h2', { id: 't-stub-f', text: 'Latest filings' }), el('div', { class: 'tw' }, [el('table', {}, [el('thead', {}, [el('tr', {}, ['Filed', 'Filing'].map(function (h) { return el('th', { scope: 'col', text: h }); }))]), el('tbody', {}, rows)])])]) : null,
        (s.former_names || []).length ? el('section', { class: 'co-sec', 'aria-labelledby': 't-stub-n' }, [el('h2', { id: 't-stub-n', text: 'Former names' }), el('ul', {}, s.former_names.map(function (f) { return el('li', { text: f.name + (f.from ? ', ' + P.date(f.from) + (f.to && f.to !== f.from ? ' to ' + P.date(f.to) : '') : '') }); }))]) : null,
        (s.notes || []).length ? el('p', { class: 'muted small', text: s.notes.join(' ') }) : null
      ].filter(Boolean));
      var ea = host.querySelector('.co-actions a[href^="https:"]'); if (ea) ea.className = 'btn';
    }).catch(function () { fail(host, cik, { status: 0 }); });
  };
})();
