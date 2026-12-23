/* Key statistics (ticket 11b, UX review §4.1): about thirty filed figures from /v1/companies/{cik}/overview?view=compact
   (AV-8), grouped, each with its period and a link to its filing on sec.gov/Archives. Derived figures say so and give
   their formula; a figure older than the latest fiscal year reads "last reported FY…". No market figure: the reason
   is the API's own, and "Value it at your price" sits below. Loaded only when the company page shows it. */
(function () {
  'use strict';
  var ARCHIVE = /^https:\/\/www\.sec\.gov\/Archives\//;
  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { var v = attrs[k]; if (v == null || v === false) return; if (k === 'text') n.textContent = v; else n.setAttribute(k, v); });
    (kids || []).forEach(function (c) { if (c != null && c !== '') n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  }
  var key = function () { try { return localStorage.getItem('prv_api_key') || 'demo'; } catch (e) { return 'demo'; } };
  var down = function (host, id, title, r) { return window.CompanyPage.down(host, id, title, r); };
  var GROUPS = [
    ['Income', ['revenue', 'gross_profit', 'operating_income', 'net_income', 'eps_diluted']],
    ['Margins and returns', ['gross_margin', 'operating_margin', 'net_margin', 'return_on_assets', 'return_on_equity', 'debt_to_equity', 'current_ratio', 'book_value_per_share']],
    ['Cash', ['operating_cash_flow', 'capex', 'free_cash_flow', 'share_repurchases', 'dividends_paid']],
    ['Balance sheet', ['total_assets', 'stockholders_equity', 'long_term_debt', 'cash_and_equivalents']],
    ['Trailing twelve months', ['revenue_ttm', 'operating_income_ttm', 'net_income_ttm', 'ebitda_ttm', 'operating_cash_flow_ttm', 'capex_ttm']],
    ['Per share and shares', ['dividends_per_share', 'shares_outstanding']]
  ];
  var MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
  var day = function (s) { var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || ''); return m ? +m[3] + ' ' + MON[m[2] - 1] + ' ' + m[1] : s || ''; };
  var dates = function (s) { return String(s || '').replace(/\b\d{4}-\d{2}-\d{2}\b/g, day); };
  function fmt(r, cur) {
    var v = r.value, u = r.unit || '', a = Math.abs(v), sym = cur === 'USD' ? '$' : cur + ' ', neg = v < 0 ? '−' : '';
    if (u === '%') return v.toFixed(1) + '%';
    if (u === 'x') return v.toFixed(2) + '×';
    if (u === 'shares') return a >= 1e9 ? (v / 1e9).toFixed(2) + 'B' : a >= 1e6 ? (v / 1e6).toFixed(1) + 'M' : Math.round(v).toLocaleString('en-US');
    if (/\/share/.test(u)) return neg + sym + a.toFixed(2);
    return neg + sym + (a >= 1e12 ? (a / 1e12).toFixed(2) + 'T' : a >= 1e9 ? (a / 1e9).toFixed(1) + 'B' : a >= 1e6 ? (a / 1e6).toFixed(1) + 'M' : Math.round(a).toLocaleString('en-US'));
  }
  // the period shows under a value only when it differs from the heading's ("FY2026, as filed"): a stale figure,
  // a trailing twelve months, a cover date (launch pass, PM 17 Dec); every value keeps its link to the filing
  function row(r, cur, head) {
    var v = fmt(r, cur), when = r.stale ? 'last reported ' + r.period_label : r.period_label && r.period_label === head ? '' : dates(r.period_label);
    var title = (r.derived ? 'Derived' + (r.formula ? ': ' + r.formula : '') + '. ' : '') + (r.form ? r.form + ' filed ' + day(r.filed_date) : '');
    var fig = r.source_url && ARCHIVE.test(r.source_url) ? el('a', { class: 'ks-v', href: r.source_url, target: '_blank', rel: 'noopener', title: title, text: v }) : el('span', { class: 'ks-v', title: title, text: v });
    return el('div', { class: 'ks-r' + (r.stale ? ' ks-stale' : ''), 'data-f': r.field }, [
      el('dt', {}, [r.label.charAt(0).toUpperCase() + r.label.slice(1), r.derived ? el('span', { class: 'ks-d', title: r.formula || 'Derived', text: ' d' }) : null]),
      el('dd', {}, [fig, r.yoy_pct != null ? el('span', { class: 'ks-y', text: (r.yoy_pct > 0 ? '+' : r.yoy_pct < 0 ? '−' : '') + Math.abs(r.yoy_pct).toFixed(1) + '%' }) : null, when ? el('span', { class: 'ks-p', text: when }) : null])
    ]);
  }
  function mount(host, cik, o) {
    o = o || {};
    var url = '/v1/companies/' + parseInt(cik, 10) + '/overview?view=compact' + (o.asOf ? '&as_of=' + o.asOf : '');
    return fetch(url, { headers: { Accept: 'application/json', 'X-API-Key': key() } }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (b) { return { ok: r.ok, status: r.status, b: b }; }); }).then(function (r) {
      var b = r.b || {}, rows = b.rows || [], by = {};
      if (!r.ok && down(host, 't-ks', 'Key statistics', r)) return;
      if (!r.ok || !rows.length) { host.hidden = true; return; }
      rows.forEach(function (x) { by[x.field] = x; });
      var cur = b.reporting_currency || 'USD', lfy = b.latest_fiscal_year || {};
      var groups = GROUPS.map(function (g) {
        var rs = g[1].filter(function (f) { return by[f] && by[f].value != null; }).map(function (f) { return row(by[f], cur, lfy.label); });
        return rs.length ? el('div', { class: 'ks-g' }, [el('h3', { text: g[0] }), el('dl', {}, rs)]) : null;
      });
      host.hidden = false;
      host.replaceChildren.apply(host, [
        el('div', { class: 'ks-h' }, [el('h2', { id: 't-ks', text: 'Key statistics' }), el('p', { class: 'muted small', text: (lfy.label ? lfy.label + ', ' : '') + 'as filed; each figure opens its filing. "d" marks a figure worked out from two filed ones.' + (cur !== 'USD' ? ' In ' + cur + ', as reported.' : '') }),
          window.prvCsv ? window.prvCsv('key-statistics-' + parseInt(cik, 10), url, b.notes) : null]),
        el('div', { class: 'ks-grid' }, groups),
        b.not_provided_reason ? el('p', { class: 'muted small ks-np', text: 'No market figures (price, market cap, P/E): ' + b.not_provided_reason.replace(/ Use \/v1\S+ .*$/, '') + ' Type a price in "Value it at your price" below.' }) : null].filter(Boolean));
    }).catch(function () { down(host, 't-ks', 'Key statistics', null); });
  }
  window.prvKeyStats = { mount: mount };
})();
