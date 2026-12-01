/* Value it at your price (P-01b, docs/plan-competitive.md §4), shared by the company page and the Explorer, loaded
   only when shown. The reader types a price; the multiples are worked out here from filed figures
   (/v1/companies/{cik}/valuation-inputs). The price never leaves the browser: it is not sent, logged or stored, and a
   shared link carries it in the fragment (#price=), which browsers never send. ?price= is ignored on purpose. */
(function () {
  'use strict';
  var ARCHIVE = /^https:\/\/www\.sec\.gov\/Archives\//, cache = {}, mem = {};
  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { var v = attrs[k]; if (v == null || v === false) return; if (k === 'text') n.textContent = v; else if (k === 'on') Object.keys(v).forEach(function (e) { n.addEventListener(e, v[e]); }); else n.setAttribute(k, v); });
    (kids || []).forEach(function (c) { if (c != null && c !== '') n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  }
  if (!document.getElementById('val-css')) { var st = document.createElement('style'); st.id = 'val-css'; st.textContent = '.val{display:grid;gap:14px 28px;grid-template-columns:minmax(0,1fr) minmax(0,2fr);align-items:start}.val>.val-h{grid-column:1/-1;margin:0}.val-in{display:grid;gap:8px}.val-in label{font-weight:600}.val-f{display:flex;gap:8px;flex-wrap:wrap}.val-f input{font:600 1.25rem var(--face,inherit);width:11ch;min-height:44px;padding:4px 10px;border:1px solid var(--soft);border-radius:4px;background:var(--bg);color:var(--ink)}.val-f input[aria-invalid=true]{border-color:var(--bad)}.val-err{color:var(--bad);font-size:.88rem;margin:0}.val-say{margin:0;font-size:.85rem;color:var(--soft)}.val-out{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 24px;align-items:start;margin:0;padding:0;list-style:none}.val-g{grid-column:1/-1;margin:10px 0 2px;font-size:.78rem;font-weight:600;color:var(--soft)}.val-out li:first-child .val-g{margin-top:0}.val-out li[data-k]{border-bottom:1px solid var(--line-soft)}.val-out summary{display:flex;justify-content:space-between;gap:10px;align-items:baseline;padding:8px 0;cursor:pointer;min-height:24px}.val-out summary::marker{color:var(--soft)}.val-n{flex:1}.val-v{font-weight:700;color:var(--ink)}.val-v.none{font-weight:400;color:var(--soft)}.val-why{display:block;font-size:.8rem;color:var(--soft);padding:0 0 6px}.val-d{font-size:.85rem;padding:0 0 10px;display:grid;gap:4px}.val-d p,.val-d ul{margin:0}.val-d ul{padding-left:16px}.val-d a{color:var(--ink);text-decoration-line:underline;text-decoration-color:var(--link-line)}.val-c{color:var(--soft)}.val-no{margin:0;font-weight:600;max-width:60ch}.val-new{color:var(--ink)}.val-say a{color:var(--ink);text-decoration-line:underline;text-decoration-color:var(--link-line)}.val.val-off,.ov-grid>section.val.val-off{grid-template-columns:minmax(0,1fr)}.val-f input:disabled{border-color:var(--line);background:var(--line-soft);cursor:not-allowed}.val-f button:disabled{opacity:.55;cursor:not-allowed}.val-t{white-space:nowrap}.val-vh{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}.ov-grid>section.val{display:grid}@media(max-width:760px){.val,.ov-grid>section.val{grid-template-columns:minmax(0,1fr)}.val-out{grid-template-columns:minmax(0,1fr)}}'; document.head.appendChild(st); }
  var key = function () { try { return localStorage.getItem('prv_api_key') || 'demo'; } catch (e) { return 'demo'; } };

  // the inputs carry no price, so they load before anything is typed and never again for that company and date
  function load(cik, o) {
    o = o || {};
    var url = '/v1/companies/' + parseInt(cik, 10) + '/valuation-inputs' + (o.asOf ? '?as_of=' + o.asOf : '');
    return cache[url] || (cache[url] = fetch(url, { headers: { Accept: 'application/json', 'X-API-Key': key() } })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (b) { return { ok: r.ok, status: r.status, b: b }; }); })
      .catch(function () { delete cache[url]; return { ok: false, status: 0, b: {} }; }));
  }

  var sym = function (c) { return c === 'USD' ? '$' : c + ' '; };
  var big = function (v, c) { var a = Math.abs(v), s = a >= 1e12 ? (v / 1e12).toFixed(2) + 'T' : a >= 1e9 ? (v / 1e9).toFixed(1) + 'B' : a >= 1e6 ? (v / 1e6).toFixed(1) + 'M' : Math.round(v).toLocaleString('en-US'); return (v < 0 ? '−' : '') + sym(c) + s.replace('-', ''); };
  var num = function (v, d) { return Number(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }).replace('-', '−'); };
  var per = function (v, c) { return (v < 0 ? '−' : '') + sym(c) + num(Math.abs(v), 2); };
  var cnt = function (v) { return Math.round(v).toLocaleString('en-US'); };
  // a typed price: "1,234.50", "$150" or "150 USD"; positive and finite, else null
  function parse(s) { var t = String(s || '').replace(/[\s,$]|[A-Z]{3}/gi, ''); if (!/^\d*\.?\d+$/.test(t)) return null; var v = parseFloat(t); return v > 0 && v < 1e9 ? v : null; }
  // a shared link's price, from the fragment the caller passes (#price=150); never the query string
  function fromHash(h) { var m = /^#price=([\d.,]+)$/.exec(h || ''); return m ? parse(m[1]) : null; }
  var MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
  var day = function (s) { var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || ''); return m ? +m[3] + ' ' + MON[m[2] - 1] + ' ' + m[1] : s; };

  // the outputs: each names its formula in words and the inputs it reads (I = response inputs, p = price); a name or
  // formula may be a function of I, for the fiscal year of the per-share figures (P/E, dividend yield)
  var fy = function (I, k) { return ((I[k] || {}).period || {}).label || ''; };
  var OUT = [
    ['Size'],
    ['mcap', 'Market cap', 'price × shares outstanding', ['shares_outstanding'], function (I, p) { return { v: p * I.shares_outstanding.value, f: 'big' }; }],
    ['ev', 'Enterprise value', 'market cap + total debt − cash (derived)', ['shares_outstanding', 'total_debt', 'cash'], function (I, p) { return { v: ev(I, p), f: 'big' }; }],
    ['Earnings and book'],
    ['pe', function (I) { return 'P/E' + (fy(I, 'eps_diluted') ? ' (' + fy(I, 'eps_diluted') + ' EPS)' : ''); }, function (I) { return 'price ÷ diluted EPS of the latest fiscal year' + (fy(I, 'eps_diluted') ? ' (' + fy(I, 'eps_diluted') + ')' : ''); }, ['eps_diluted'], function (I, p) { var e = I.eps_diluted.value; return e <= 0 ? { nm: 'not meaningful: a loss' } : { v: p / e, f: 'x' }; }],
    ['ps', 'P/S', 'market cap ÷ revenue, trailing twelve months', ['shares_outstanding', 'revenue_ttm'], function (I, p) { var r = I.revenue_ttm.value; return r <= 0 ? { nm: 'not meaningful: no revenue' } : { v: p * I.shares_outstanding.value / r, f: 'x' }; }],
    ['pb', 'P/B', 'market cap ÷ total equity', ['shares_outstanding', 'total_equity'], function (I, p) { var b = I.total_equity.value; return b <= 0 ? { nm: 'not meaningful: negative equity' } : { v: p * I.shares_outstanding.value / b, f: 'x' }; }],
    ['Enterprise value multiples'],
    ['evebitda', 'EV/EBITDA', 'enterprise value ÷ EBITDA, trailing twelve months; EBITDA is operating income + depreciation and amortization (derived)', ['shares_outstanding', 'total_debt', 'cash', 'ebitda_ttm'], function (I, p) { var e = I.ebitda_ttm.value, x = ev(I, p) / e; return e <= 0 ? { nm: 'not meaningful: negative EBITDA' } : x < 0 ? { nm: 'not meaningful: negative enterprise value' } : { v: x, f: 'x' }; }],
    ['evrev', 'EV/Revenue', 'enterprise value ÷ revenue, trailing twelve months', ['shares_outstanding', 'total_debt', 'cash', 'revenue_ttm'], function (I, p) { var r = I.revenue_ttm.value, x = ev(I, p) / r; return r <= 0 ? { nm: 'not meaningful: no revenue' } : x < 0 ? { nm: 'not meaningful: negative enterprise value' } : { v: x, f: 'x' }; }],
    ['Yields'],
    ['fcfy', 'FCF yield', '(operating cash flow − capital expenditure) ÷ market cap, trailing twelve months', ['operating_cash_flow_ttm', 'capex_ttm', 'shares_outstanding'], function (I, p) { return { v: 100 * (I.operating_cash_flow_ttm.value - I.capex_ttm.value) / (p * I.shares_outstanding.value), f: '%' }; }],
    ['dy', function (I) { return 'Dividend yield' + (fy(I, 'dividends_per_share') ? ' (' + fy(I, 'dividends_per_share') + ')' : ''); }, function (I) { return 'dividends declared per share in the latest fiscal year' + (fy(I, 'dividends_per_share') ? ' (' + fy(I, 'dividends_per_share') + ')' : '') + ' ÷ price'; }, ['dividends_per_share'], function (I, p) { return { v: 100 * I.dividends_per_share.value / p, f: '%' }; }]
  ];
  var call = function (v, I) { return typeof v === 'function' ? v(I) : v; };
  function ev(I, p) { return p * I.shares_outstanding.value + I.total_debt.value - I.cash.value; }
  var NAMES = { shares_outstanding: 'Shares outstanding', revenue_ttm: 'Revenue', eps_diluted: 'Diluted EPS', operating_cash_flow_ttm: 'Operating cash flow', capex_ttm: 'Capital expenditure', depreciation_amortization_ttm: 'Depreciation and amortization', operating_income_ttm: 'Operating income', ebitda_ttm: 'EBITDA', total_equity: 'Total equity', total_debt: 'Total debt', cash: 'Cash', dividends_per_share: 'Dividends per share' };
  // an input named in a sentence: "revenue (TTM)", "diluted EPS (FY2026)", "total debt"
  var said = function (I, k) { var n = NAMES[k], q = /_ttm$/.test(k) ? 'TTM' : /^(eps|dividends)/.test(k) ? fy(I, k) : ''; return (/^[A-Z]{2}/.test(n) ? n : n[0].toLowerCase() + n.slice(1)) + (q ? ' (' + q + ')' : ''); };
  // the API's reasons, in words (PM, 1 Dec); per_class never shows (multi_class takes the "Not supported yet" line)
  var WHY = { quarter_missing: 'a quarter is missing from the filings', not_reported: 'not in the filings of the last 15 months', stale: 'the latest filed figure is more than 15 months old', unit_doubtful: 'the filed figure’s unit looks doubtful', split_since_period: 'a share split since then puts it on the old share basis', parts_missing: 'one of its parts is not filed', no_cover_count: 'the latest filings give no share count on the cover' };
  // shares blank because a later cover was read whose count we do not hold (pv af0b1a3): the outputs say so, and the
  // line under the field names that filing (PM wording, 1 Dec); WHY.stale keeps its meaning for every other input
  var newer = function (x) { return !!(x && x.value == null && x.reason === 'stale' && x.filing); };
  var whyOf = function (x) { return x ? newer(x) ? 'a newer filing gives a later share count than the one we hold' : WHY[x.reason] : null; };
  var DEBT = 'Debt here is long-term debt and its current portion; short-term borrowings and commercial paper are not included, so enterprise value may be understated.';
  var dates = function (s) { return String(s || '').replace(/\b\d{4}-\d{2}-\d{2}\b/g, day); };
  var fmtIn = function (k, x, c) { return k === 'shares_outstanding' ? cnt(x.value) + ' shares' : /per_share|eps/.test(k) ? per(x.value, c) : big(x.value, c); };
  var fmtOut = function (r, c) { return r.f === 'big' ? big(r.v, c) : r.f === '%' ? num(r.v, 1) + '%' : num(r.v, 1) + '×'; };
  var cite = function (f) { return f && ARCHIVE.test(f.source_url || '') ? el('a', { href: f.source_url, target: '_blank', rel: 'noopener', text: (f.form || 'Filing') + ' filed ' + day(f.filed_date || '') + ' ↗' }) : null; };

  // one input, as filed: its value, period and filing; a derived one lists its parts with their filings
  function inputLine(I, k, c) {
    var x = I[k];
    if (!x || x.value == null) return el('li', {}, [NAMES[k] + ': blank' + (whyOf(x) ? ' (' + whyOf(x) + ')' : '')]);
    var parts = (x.inputs || []).map(function (q, i) { var lab = q.period_label || (q.period_end ? 'to ' + day(q.period_end) : (q.period || {}).label || ''); return el('span', {}, [i ? ', ' : '', lab + ' ', ARCHIVE.test(q.source_url || '') ? el('a', { href: q.source_url, target: '_blank', rel: 'noopener', text: big(q.value, c) }) : big(q.value, c), q.derived ? ' (derived)' : '']); });
    var lab = dates((x.period || {}).label);
    return el('li', {}, [NAMES[k] + ' ', el('b', { text: fmtIn(k, x, c) }), lab ? ', ' + lab : '', x.filing ? ' · ' : '', cite(x.filing),
      x.derived ? el('span', { class: 'val-c' }, [' (derived' + (x.formula ? ': ' + x.formula : '') + (parts.length ? '; ' : ')'), parts.length ? el('span', {}, parts) : null, parts.length ? ')' : null]) : x.concept ? el('span', { class: 'val-c' }, [' · ', el('span', { class: 'val-t', text: x.concept })]) : null]);
  }

  // mount(host, response, {cik, level: 'h2' | 'h3'}): the price field and the outputs; nothing it does makes a request
  function mount(host, r, o) {
    o = o || {};
    if (r.status === 404) { host.hidden = true; return; }
    var hd = el(o.level || 'h2', { class: 'val-h', id: 'val-h-' + o.cik, text: 'Value it at your price' });
    host.setAttribute('aria-labelledby', hd.id);
    if (!r.ok) { host.hidden = false; host.replaceChildren(hd, el('p', { class: 'muted small', text: r.status === 403 ? 'The figures for this company need a free key (the demo key covers the showcase companies).' : r.status === 429 ? 'Too many requests this minute; this will load on the next view.' : 'The filed figures are unavailable right now.' })); return; }
    var b = r.b || {}, I = b.inputs || {}, c = b.currency || 'USD', id = 'val-p-' + o.cik;
    // an input with a different currency from the response is never combined with the others
    var odd = function (k) { var x = I[k]; return x && (x.reason === 'mixed_currency' || (x.currency && x.currency !== c)) ? x.currency || 'another currency' : null; };
    var fin = b.sector_basis === 'financial', FIN = { ev: 1, evebitda: 1, evrev: 1, fcfy: 1 }, none = (I.dividends_per_share || {}).reason === 'none_declared';
    var field = el('input', { id: id, type: 'text', inputmode: 'decimal', autocomplete: 'off', spellcheck: 'false', 'aria-describedby': id + '-e ' + id + '-n' });
    var err = el('p', { class: 'val-err', id: id + '-e', role: 'alert' });
    var copy = el('button', { type: 'button', class: 'btn', text: 'Copy link with this price', disabled: 'disabled' });
    var say = el('p', { class: 'val-vh', 'aria-live': 'polite' });
    var rows = {}, list = el('ul', { class: 'val-out' });
    OUT.forEach(function (d) {
      if (d.length === 1) { list.appendChild(el('li', { class: 'val-g', 'aria-hidden': 'true', text: d[0] })); return; }
      var v = el('span', { class: 'val-v none', text: '—' }), why = el('span', { class: 'val-why', hidden: 'hidden' }), name = call(d[1], I);
      // a bank or insurer's enterprise value measures are not meaningful; no dividends declared is "None", not a blank
      var fixed = fin && FIN[d[0]] ? 'Not meaningful for banks and insurers' : d[0] === 'dy' && none ? 'No dividends declared in ' + (fy(I, 'dividends_per_share') || 'the latest fiscal year') : '';
      var gone = fixed ? [d[0]] : d[3].filter(function (k) { return !I[k] || I[k].value == null || odd(k); });
      rows[d[0]] = { d: d, name: name, v: v, why: why, gone: gone };
      // the debt note qualifies an enterprise value; with none worked out it stays only in the formula
      var debt = d[0] === 'ev' && !fin;
      list.appendChild(el('li', { 'data-k': d[0] }, [el('details', {}, [el('summary', {}, [el('span', { class: 'val-n', text: name }), v]), el('div', { class: 'val-d' }, [el('p', { text: name + ' = ' + call(d[2], I) + '.' }), debt ? el('p', { class: 'val-c', text: DEBT }) : null, el('ul', {}, d[3].map(function (k) { return inputLine(I, k, c); }))])]), why, debt && !gone.length ? el('span', { class: 'val-why val-debt', text: DEBT }) : null]));
      if (fixed) { why.hidden = false; why.textContent = fixed; if (none && d[0] === 'dy') v.textContent = 'None'; }
      else if (gone.length) { var k = gone[0]; why.hidden = false; why.textContent = odd(k) ? 'Not combined: ' + said(I, k) + (odd(k) === 'another currency' ? ' is filed in another currency' : ' is in ' + odd(k) + ', the price in ' + c) : 'Needs ' + said(I, k) + ': ' + (whyOf(I[k]) || 'not in the filings'); }
    });
    var t;
    function draw(p, quiet) {
      Object.keys(rows).forEach(function (k) {
        var R = rows[k]; if (R.gone.length) return;
        var x = p ? R.d[4](I, p) : null;
        R.v.className = 'val-v' + (x && !x.nm ? '' : ' none');
        R.v.textContent = !x ? '—' : x.nm ? 'n/m' : fmtOut(x, c);
        if (x && x.nm) R.v.title = x.nm; else R.v.removeAttribute('title');
        R.why.hidden = !(x && x.nm); R.why.textContent = x && x.nm ? x.nm[0].toUpperCase() + x.nm.slice(1) : '';
      });
      copy.disabled = !p;
      mem[o.cik] = p;
      clearTimeout(t);
      if (p && !quiet) t = setTimeout(function () { say.textContent = 'At ' + per(p, c) + ': ' + ['mcap', 'pe', 'evebitda'].map(function (k) { return rows[k].name + ' ' + rows[k].v.textContent; }).join(', ') + '.'; }, 700);
    }
    field.addEventListener('input', function () {
      var s = field.value.trim(), p = parse(s), bad = s && !p;
      field.setAttribute('aria-invalid', bad ? 'true' : 'false');
      err.textContent = bad ? 'Enter a price above zero, such as 150 or 1,234.50.' : '';
      draw(bad ? null : p);
    });
    copy.addEventListener('click', function () {
      var p = parse(field.value); if (!p) return;
      var u = location.origin + location.pathname + location.search + '#price=' + p;
      try { navigator.clipboard.writeText(u).then(function () { copy.textContent = 'Link copied'; setTimeout(function () { copy.textContent = 'Copy link with this price'; }, 1600); }); } catch (e) {}
    });
    // one typed price fits one share basis: several classes or a foreign issuer's ADSs leave every output blank (spec §4)
    // a company reporting in another currency has its figures blank with not_usd (pv 79dafb1): the same, in PM words
    var nu = Object.keys(I).map(function (k) { return I[k]; }).filter(function (x) { return x && x.reason === 'not_usd'; })[0], cu = nu ? nu.currency || b.currency || 'another currency' : '';
    var nb = b.share_basis === 'multi_class' ? 'Not supported yet: ' + (o.name || 'this company') + ' has more than one share class.' : b.share_basis === 'foreign_issuer' ? 'Not supported yet: ' + (o.name || 'this company') + ' files as a foreign issuer; its shares may trade as ADSs.' : nu ? 'Figures reported in ' + cu + '; entering a price in ' + cu + ' is not supported yet.' : '';
    var so = I.shares_outstanding && (I.shares_outstanding.period || {}).end, nf = newer(I.shares_outstanding) ? I.shares_outstanding.filing : null;
    // the API's reader notes, less the disclaimer the page already states and the debt note shown under enterprise value
    var rn = (b.notes_detail || []).filter(function (n) { return n.audience === 'reader' && !/Not market data|^Debt here/.test(n.text); }).map(function (n) { return n.text; });
    host.hidden = false;
    host.replaceChildren(hd,
      el('div', { class: 'val-in' }, [
        el('label', { for: id, text: 'Price per share (' + (nu ? 'USD' : c) + ')' }),
        el('div', { class: 'val-f' }, [field, copy]), err,
        el('p', { class: 'val-say', id: id + '-n', text: 'Calculated in your browser from the price you entered and figures from the filings. Not market data. Not investment advice.' }),
        nb || !nf ? null : el('p', { class: 'val-say val-new' }, ['A newer filing (', ARCHIVE.test(nf.source_url || '') ? el('a', { href: nf.source_url, target: '_blank', rel: 'noopener', text: (nf.form || 'filing') + ', filed ' + day(nf.filed_date || '') }) : (nf.form || 'filing') + ', filed ' + day(nf.filed_date || ''), ') gives a later share count than the one we hold; see its cover.']),
        nb ? null : el('p', { class: 'val-say', text: (so && !nf ? 'Shares outstanding as of ' + day(so) + (o.asOf ? '; figures as filed by ' + day(o.asOf) : '') + '. ' : '') + 'Open any line for its formula and filings.' }),
        nb || !rn.length ? null : el('p', { class: 'val-say val-ttm', text: rn.join(' ') }),
        say
      ]), list);
    if (nb) { field.disabled = true; list.remove(); host.classList.add('val-off'); err.replaceWith(el('p', { class: 'val-no', id: id + '-x', text: nb })); field.setAttribute('aria-describedby', id + '-x ' + id + '-n'); return; }
    var p0 = fromHash(o.hash) || mem[o.cik] || null;
    if (p0) { field.value = String(p0); draw(p0, true); }
  }
  window.prvValuation = { load: load, mount: mount, parse: parse };
})();
