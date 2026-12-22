/* Fund holders (Q-05, docs/contracts/fund-holders.md), shared by the company page and the Explorer's Ownership tab,
   loaded only when shown. Which registered funds and ETFs reported holding the company on Form N-PORT: one row per
   holding as filed, each with its own report date; never summed across rows, so no "held by funds" total. The data
   set file is named as text with its quarter (not an Archives document, so no link); each row links its filing on
   sec.gov/Archives. No CUSIP is ever shown. Text nodes only. */
(function () {
  'use strict';
  var MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' '), ARCHIVE = /^https:\/\/www\.sec\.gov\/Archives\//;
  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { var v = attrs[k]; if (v == null || v === false) return; if (k === 'text') n.textContent = v; else if (k === 'on') Object.keys(v).forEach(function (e) { n.addEventListener(e, v[e]); }); else n.setAttribute(k, v); });
    (kids || []).forEach(function (c) { if (c != null && c !== '') n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  }
  // phones: each figure under its own small label, so a twelve-digit value never pushes the row past its card (QA F-013, 22 Dec)
  if (!document.getElementById('fh-css')) { var st = document.createElement('style'); st.id = 'fh-css'; st.textContent = '#pane-ownership #funds{grid-column:1/-1}.fh-p{margin:0;max-width:80ch;font-size:.9rem;color:var(--soft)}.fh-dates{margin:4px 0 0;font-weight:600}.fh-bar{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;margin:10px 0 6px;font-size:.9rem}.fh-sort{display:inline-flex;gap:4px}.fh-sort button{min-height:32px;padding:0 10px;border:1px solid var(--line);border-radius:4px;background:transparent;color:var(--ink);font:inherit;cursor:pointer}.fh-sort button[aria-pressed=true]{background:var(--surface-2);font-weight:600}.fh-t{width:100%;min-width:0;border-collapse:collapse;font-size:.9rem}.fh-t th,.fh-t td{padding:7px 12px 7px 0;border-bottom:1px solid var(--line-soft);text-align:left;vertical-align:top}.fh-t thead th{font-size:.75rem;color:var(--soft);font-weight:600}.fh-t .n{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}.fh-t td:first-child{white-space:normal;overflow-wrap:anywhere}.fh-f{font-weight:600}.fh-r,.fh-c{display:block;font-size:.8rem;color:var(--soft);font-weight:400}.fh-tag{display:inline-block;margin-left:6px;padding:0 6px;border:1px solid var(--line);border-radius:4px;font-size:.75rem;font-weight:600;background:var(--surface-2)}.fh-t a{color:var(--ink);text-decoration-line:underline;text-decoration-color:var(--link-line);white-space:nowrap}.fh-more{margin:8px 0 0}.fh-src{margin:8px 0 0;font-size:.82rem;color:var(--soft)}@media(max-width:600px){.fh-t thead{display:none}.fh-t tr{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:2px 12px;padding:8px 0;border-bottom:1px solid var(--line-soft)}.fh-t td{border:0;padding:0}.fh-t td:first-child{grid-column:1/-1}.fh-t td.n{text-align:left}.fh-t td[data-l]::before{content:attr(data-l);display:block;color:var(--soft);font-size:.75rem}}'; document.head.appendChild(st); }
  var key = function () { try { return localStorage.getItem('prv_api_key') || 'demo'; } catch (e) { return 'demo'; } };
  var dmy = function (s) { var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || ''); return m ? +m[3] + ' ' + MON[m[2] - 1] + ' ' + m[1] : ''; };
  var usd = function (v) { if (v == null) return '—'; var a = Math.abs(v); return (v < 0 ? '−$' : '$') + (a >= 1e9 ? (a / 1e9).toFixed(1) + 'B' : a >= 1e6 ? (a / 1e6).toFixed(1) + 'M' : a >= 1e3 ? (a / 1e3).toFixed(1) + 'K' : a.toFixed(0)); };
  var qty = function (v) { return v == null ? '—' : Number(v).toLocaleString('en-US', { maximumFractionDigits: 3 }).replace('-', '−'); };
  var pct = function (v) { return v == null ? '—' : ((Math.abs(v) >= 0.01 ? Number(v).toFixed(2) : Number(v).toPrecision(2)) + '%').replace('-', '−'); };
  // a data set file as text with its quarter: "2026q3_nport.zip" -> "2026 Q3 (2026q3_nport.zip)"
  var qtr = function (f) { var m = /^(\d{4})q([1-4])_nport\.zip$/.exec(f || ''); return m ? m[1] + ' Q' + m[2] : ''; };
  var notes = function (b) { return b.notes_detail ? b.notes_detail.filter(function (n) { return n.audience === 'reader'; }).map(function (n) { return n.text; }) : b.notes || []; };
  // the two lead notes come from the response, word for word (pv 6ffe7bc); these are only the fallback, so the page
  // and the API cannot drift apart
  var DISC = 'Information about what funds reported, not signals. Not investment advice.', DATES = 'Each fund reports as of its own date; rows are not one point in time. Values are as each fund filed them, never added together.';
  var pick = function (ns, re, d) { return ns.filter(function (t) { return re.test(t); })[0] || d; };

  function load(cik, o) {
    o = o || {};
    var q = '/v1/companies/' + parseInt(cik, 10) + '/fund-holders?sort=' + (o.sort || 'value') + '&limit=' + (o.limit || 10) + '&offset=' + (o.offset || 0) + (o.asOf ? '&as_of=' + o.asOf : '');
    return fetch(q, { headers: { Accept: 'application/json', 'X-API-Key': key() } })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (b) { return { ok: r.ok, status: r.status, b: b }; }); })
      .catch(function () { return { ok: false, status: 0, b: {} }; });
  }

  // names as filed are often in capitals; the caller's formatter (the 13F table's) makes them readable
  function row(x, nm) {
    var f = x.fund || {}, g = x.filing || {}, src = (x.source || {}).file, ds = (x.source || {}).dataset || qtr(src);
    // the issue as filed shows where it may not be the common stock: a preferred, or a match on the issuer only
    var cls = x.class_label && (x.asset_category !== 'common' || x.identified_by === 'issuer') ? el('span', { class: 'fh-c', text: 'Issue as filed: ' + x.class_label }) : null;
    return el('tr', {}, [
      el('td', {}, [el('span', { class: 'fh-f', text: nm(f.series_name || f.registrant_name || '') || 'Fund not named in the filing' }), x.payoff === 'short' ? el('a', { class: 'fh-tag', href: '/docs/flags/#fund-short', title: 'The fund reported a short position (a short sale), not a holding', text: 'Short' }) : null,
        f.series_name && f.registrant_name && f.registrant_name.toLowerCase() !== f.series_name.toLowerCase() ? el('span', { class: 'fh-r', text: nm(f.registrant_name) }) : null, cls]),
      el('td', { 'data-l': 'As of', text: dmy(x.report_date) }),
      el('td', { class: 'n', 'data-l': x.unit === 'other' ? 'Balance' : 'Shares', text: qty(x.shares) + (x.unit === 'other' ? ' (other units)' : '') }),
      el('td', { class: 'n', 'data-l': 'Value', text: usd(x.value_usd) }),
      el('td', { class: 'n', 'data-l': '% of fund', text: pct(x.pct_of_fund) }),
      el('td', {}, [ARCHIVE.test(g.source_url || '') ? el('a', { href: g.source_url, target: '_blank', rel: 'noopener', title: (g.form || 'NPORT-P') + ' filed ' + dmy(g.filed_date) + (g.amends ? ', replacing ' + g.amends : '') + (src ? ' · data set ' + (ds ? ds + ' (' + src + ')' : src) : ''), text: (g.form || 'NPORT-P') + ' ↗' }) : null])
    ]);
  }

  // block(host, response, {head, sort, onSort(sort), more(offset) -> Promise<response>, onCount(total), name(s) -> s})
  function block(host, r, o) {
    o = o || {};
    if (r.status === 404) { host.hidden = true; return; }
    host.hidden = false;
    if (!r.ok) { host.replaceChildren(o.head, el('p', { class: 'muted', text: r.status === 403 ? 'Fund holders for this company need a free key (the demo key covers the showcase companies).' : r.status === 429 ? 'Too many requests this minute; fund holders will load on the next view.' : 'Fund holders are unavailable right now.' })); return; }
    var b = r.b || {}, data = b.data || [], total = b.total || 0, ns = notes(b), cov = b.coverage || {};
    var disc = pick(ns, /^Information about what funds reported/, DISC), dates = pick(ns, /^Each fund reports as of its own date/, DATES);
    var rest = ns.filter(function (t) { return t !== disc && t !== dates; });
    if (o.onCount) o.onCount(total);
    var src = (cov.files || []).length ? el('p', { class: 'fh-src', text: 'Source: the SEC’s Form N-PORT data sets, ' + (cov.files.length > 1 ? qtr(cov.files[0]) + ' to ' + qtr(cov.files[cov.files.length - 1]) : qtr(cov.files[0])) + ' (' + cov.files.join(', ') + '), as filed.' + (data.length ? ' Each row opens its filing.' : '') }) : null;
    if (!data.length) { host.replaceChildren.apply(host, [o.head, el('p', { class: 'fh-p', text: disc })].concat(rest.map(function (t) { return el('p', { class: 'fh-p fh-dates', text: t }); }), src ? [src] : [])); return; }
    var sort = o.sort || 'value', shown = data.length, has = !!(b.meta || {}).has_more, nm = o.name || String;
    var body = el('tbody', {}, data.map(function (x) { return row(x, nm); }));
    var sorter = el('span', { class: 'fh-sort', role: 'group', 'aria-label': 'Sort funds' }, [['value', 'Value'], ['pct_of_fund', '% of fund']].map(function (s) {
      return el('button', { type: 'button', 'aria-pressed': String(s[0] === sort), text: s[1], on: { click: function () { if (s[0] !== sort && o.onSort) o.onSort(s[0]); } } });
    }));
    var count = el('span', { text: Number(total).toLocaleString('en-US') + (total === 1 ? ' fund and lot' : ' funds and lots') });
    var more = el('button', { type: 'button', class: 'linkish fh-more' });
    var label = function () { more.textContent = 'Show more (' + shown.toLocaleString('en-US') + ' of ' + Number(total).toLocaleString('en-US') + ')'; more.hidden = !has || shown >= total || !o.more; };
    more.addEventListener('click', function () {
      more.disabled = true;
      o.more(shown).then(function (r2) {
        more.disabled = false;
        var d2 = r2 && r2.ok ? (r2.b || {}).data || [] : [];
        d2.forEach(function (x) { body.appendChild(row(x, nm)); }); shown += d2.length; has = !!((r2.b || {}).meta || {}).has_more;
        if (!d2.length) more.hidden = true; else label();
      });
    });
    label();
    host.replaceChildren.apply(host, [o.head, el('p', { class: 'fh-p', text: disc }), el('p', { class: 'fh-p fh-dates', text: dates }),
      el('div', { class: 'fh-bar' }, [count, el('span', {}, ['Sort by ', sorter])]),
      el('div', { class: 'tw' }, [el('table', { class: 'fh-t' }, [el('thead', {}, [el('tr', {}, ['Fund', 'Report date', 'Shares', 'Value (USD)', '% of fund', 'Filing'].map(function (h, i) { return el('th', { scope: 'col', class: i > 1 && i < 5 ? 'n' : null, text: h }); }))]), body])]),
      more].concat(rest.map(function (t) { return el('p', { class: 'fh-p', text: t }); }), src ? [src] : []));
  }
  window.prvFunds = { load: load, block: block };
})();
