/* The brief (P2-1, in place of the Dossier layout): one HTML file built in the browser from the overview the page
   already holds: who it is, the key figures with their filings, the latest events. No request, nothing stored, no key.
   Links only to sec.gov/Archives; the saved file is provenance-brief-<ticker or cik>-<yyyy-mm-dd>.html. */
(function () {
  'use strict';
  var P = window.CompanyPage, A = /^https:\/\/www\.sec\.gov\/Archives\//;
  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); };
  var a = function (url, text) { return A.test(url || '') ? '<a href="' + esc(url) + '">' + esc(text) + '</a>' : esc(text); };
  var row = function (cells) { return '<tr>' + cells.map(function (x, i) { return (i ? '<td>' : '<th scope="row">') + x + (i ? '</td>' : '</th>'); }).join('') + '</tr>'; };
  var CSS = 'body{font:15px/1.5 system-ui,-apple-system,"Segoe UI",Helvetica,Arial,sans-serif;max-width:880px;margin:32px auto;padding:0 16px;color:#1b1f23;background:#fff}'
    + 'h1{font-size:30px;margin:0 0 4px}h2{font-size:18px;margin:28px 0 8px}p{margin:0 0 10px}a{color:#0b57a4}.m{color:#555;font-size:13px}'
    + 'table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #ddd;vertical-align:top}th{font-weight:600}'
    + 'thead th{color:#555;font-size:13px}td.n{text-align:right;white-space:nowrap}ul{padding-left:18px}li{margin:4px 0}'
    + '@media (prefers-color-scheme:dark){body{background:#141719;color:#e7ebee}a{color:#9fc6ef}.m,thead th{color:#a0a9b1}th,td{border-color:#2f363d}}';

  window.prvBrief = function (d) {
    var c = d.company, today = new Date().toLocaleDateString('en-CA'), cik = +c.cik, cur = c.reporting_currency || 'USD';
    var page = location.origin + '/companies/' + cik + (d.as_of ? '?as_of=' + d.as_of : '');
    var cites = {}; ((d.summary || {}).citations || []).forEach(function (x) { cites[x.n] = x; });
    var story = d.summary && d.summary.text ? esc(P.humanDates(d.summary.text)).replace(/\[(\d+)\]/g, function (m, n) { var x = cites[n]; return x && A.test(x.url) ? '<sup>[<a href="' + esc(x.url) + '" title="' + esc(P.humanDates(x.label)) + '">' + n + '</a>]</sup>' : m; }) : '';
    var tickers = (c.tickers.length ? c.tickers : [c.ticker]).filter(Boolean).map(function (t, i) { return t + (c.exchanges[i] ? ' (' + c.exchanges[i] + ')' : ''); }).join(', ');
    var who = [['Tickers', esc(tickers)], ['SEC CIK', esc(c.cik)], ['Industry', esc(c.sic_description ? c.sic_description + ' (SIC ' + c.sic_code + ')' : '')],
      ['Incorporated in', c.incorporation ? a(c.incorporation.source_url, P.state(c.incorporation.code) || c.incorporation.code) : esc(P.state(c.state_of_incorporation))],
      ['Fiscal year ends', esc(c.fiscal_year_end_month)], ['Filer category', esc(c.filer_category)], ['Business address', esc((P.address(c.business_address) || []).join(', '))]
    ].filter(function (r) { return r[1]; });
    var figs = (d.key_figures || []).filter(function (k) { return k.value != null; }).map(function (k) {
      return row([esc(P.LABELS[k.metric] || k.metric.replace(/_/g, ' ')), esc(P.money(k.value, 1, /^[A-Z]{3}$/.test(k.unit) ? k.unit : cur)),
        esc(k.change_pct != null ? P.pct(k.change_pct, true) : ''), esc(k.fiscal_label + ', ended ' + P.date(k.period_end)), a(k.source_url, k.form_type + ' filed ' + P.date(k.filed_date))]);
    });
    var evs = (d.events || []).slice(0, 10).map(function (e) { return '<li>' + esc(P.date(e.date)) + ': ' + esc(e.label) + ' · ' + a(e.filing_url || e.source_url, e.form_type || 'Filing') + '</li>'; });
    var name = 'provenance-brief-' + String(c.ticker || cik).toLowerCase().replace(/[^a-z0-9.-]/g, '') + '-' + today + '.html';
    var html = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
      + '<title>' + esc(c.display_name) + (c.ticker ? ' (' + esc(c.ticker) + ')' : '') + ': brief · Provenance</title><style>' + CSS + '</style></head><body>'
      + '<h1>' + esc(c.display_name) + '</h1><p class="m">As filed, from SEC EDGAR' + (d.as_of ? ', as of ' + esc(P.date(d.as_of)) : '') + '. Made ' + esc(P.date(today)) + ' from <a href="' + esc(page) + '">' + esc(page) + '</a>.</p>'
      + (story ? '<h2>In short</h2><p>' + story + '</p>' : '')
      + '<h2>Who it is</h2><table><tbody>' + who.map(row).join('') + '</tbody></table>'
      + (figs.length ? '<h2>Key figures</h2><table><thead><tr><th scope="col">Figure</th><th scope="col">Value</th><th scope="col">On the year before</th><th scope="col">Period</th><th scope="col">Filing</th></tr></thead><tbody>' + figs.join('') + '</tbody></table>' : '')
      + (evs.length ? '<h2>Latest events</h2><ul>' + evs.join('') + '</ul>' : '')
      + '<h2>Notes</h2>' + P.notes(d).map(function (n) { return '<p class="m">' + esc(n) + '</p>'; }).join('')
      + '<p class="m">Each figure links to the filing it came from. Information, not signals. Not investment advice.</p></body></html>';
    window.prvBriefLast = { name: name, html: html };
    var link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([html], { type: 'text/html' })); link.download = name;
    document.body.appendChild(link); link.click(); link.remove();
    setTimeout(function () { URL.revokeObjectURL(link.href); }, 4000);
  };
})();
