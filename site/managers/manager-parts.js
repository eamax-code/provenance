/* One fund manager: the value-by-quarter chart, the flags on the filing, the notice-only block and the sold-out table,
   loaded by manager.js with its first request (budget item 1, 8 Dec). Text nodes only; links only to sec.gov/Archives
   or into the site. */
(function () {
  'use strict';
  var M = window.prvManager, $ = M.$, el = M.el, dmy = M.dmy, qn = M.qn, int = M.int, big = M.big, flag = M.flag, arch = M.arch, who = M.who, common = M.common, NS = M.NS;
  function hist(h, cur) {
    var fig = $('mg-hist'), rows = (h || []).slice().reverse(); fig.hidden = rows.length < 2; if (fig.hidden) return;
    var W = 560, H = 120, pad = 18, bw = Math.min(56, (W - 8) / rows.length - 8), max = Math.max.apply(null, rows.map(function (r) { return r.value_usd || 0; })) || 1;
    var svg = document.createElementNS(NS, 'svg'); svg.setAttribute('viewBox', '0 0 ' + W + ' ' + (H + pad)); svg.setAttribute('class', 'mg-hchart'); svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', 'Reported value by quarter: ' + rows.map(function (r) { return qn(r.quarter) + ' ' + (r.value_usd == null ? 'not added up' : big(r.value_usd)); }).join(', '));
    rows.forEach(function (r, i) {
      var x = 4 + i * (bw + 8), v = r.value_usd, h2 = v == null ? 0 : Math.max(2, (H - 16) * v / max), g = document.createElementNS(NS, 'g');
      var rect = document.createElementNS(NS, 'rect'); rect.setAttribute('x', x); rect.setAttribute('y', H - h2); rect.setAttribute('width', bw); rect.setAttribute('height', h2); rect.setAttribute('rx', 2); rect.setAttribute('class', 'mg-bar' + (r.quarter === cur ? ' cur' : ''));
      var t = document.createElementNS(NS, 'title'); t.textContent = qn(r.quarter) + ': ' + (v == null ? 'values look reported in thousands; not added up' : big(v)) + ', ' + int(r.positions) + ' positions'; rect.appendChild(t); g.appendChild(rect);
      var lab = document.createElementNS(NS, 'text'); lab.setAttribute('x', x + bw / 2); lab.setAttribute('y', H + 13); lab.setAttribute('text-anchor', 'middle'); lab.setAttribute('class', 'mg-ax'); lab.textContent = rows.length <= 6 ? qn(r.quarter) : !i || r.quarter.slice(0, 4) !== rows[i - 1].quarter.slice(0, 4) ? r.quarter.slice(0, 4) : ''; g.appendChild(lab); // more than six quarters: each year once
      if (v != null && r.quarter === cur) { var vl = document.createElementNS(NS, 'text'); vl.setAttribute('x', x + bw / 2); vl.setAttribute('y', H - h2 - 4); vl.setAttribute('text-anchor', 'middle'); vl.setAttribute('class', 'mg-val'); vl.textContent = big(v); g.appendChild(vl); }
      svg.appendChild(g);
    });
    fig.replaceChildren(fig.querySelector('figcaption') || el('figcaption', { text: 'Reported value by quarter' }), svg);
  }
  function flags(f) {
    var fl = [];
    if (f.value_scale_suspect) fl.push(flag('Values look reported in thousands; left out of totals', 'This 13F’s values look 1,000 times too small, as if still reported in thousands after 2023. They are shown as filed and left out of totals, shares of the portfolio and rankings.', null, 'thousands'));
    if (f.confidential_omitted) fl.push(flag('Some positions confidential; missing here as on EDGAR', 'The manager asked the SEC for confidential treatment of some positions, so they are not in this 13F.'));
    $('mg-flags').replaceChildren.apply($('mg-flags'), fl); $('mg-flags').hidden = !fl.length;
  }
  function notice(b, f) {
    // a quarter with only a 13F notice: its holdings are on the managers the notice names (PM copy)
    var nt = !!b.notice_only, nb = $('mg-notice');
    nb.hidden = !nt; $('mg-totals').hidden = nt; $('mg-portfolio').hidden = nt;
    if (nt) nb.replaceChildren(el('p', {}, [el('b', { text: 'Files notices only. Its holdings are reported by:' }), ' ', el('a', { href: '/docs/flags/#notice-only', text: 'What this means' })]),
      el('ul', {}, (b.reported_by || []).map(function (x) { return el('li', {}, [x.cik && x.files_holdings_here ? el('a', { href: '/managers/' + parseInt(x.cik, 10) + '/', text: x.name }) : x.name]); })),
      el('p', {}, ['The notice: ', arch((f.form || '13F-NT') + ' filed ' + dmy(f.filed_date) + ' ↗', f.source_url, (f.form || '13F-NT') + ' on sec.gov')]));
  }
  function exited(b) {
    var ex = b.exited || [];
    $('mg-exited-s').hidden = !ex.length;
    $('mg-ex-sum').textContent = ex.length + ' position' + (ex.length === 1 ? '' : 's') + ' held at ' + dmy(b.previous_quarter) + ' and not at ' + dmy(b.quarter) + '.';
    $('mg-exited').replaceChildren(el('thead', {}, [el('tr', {}, [el('th', { scope: 'col', text: 'Company' }), el('th', { scope: 'col', class: 'n', text: 'Shares before' }), el('th', { scope: 'col', class: 'n', text: 'Value before' })])]),
      el('tbody', {}, ex.map(function (x) { return el('tr', {}, [el('th', { scope: 'row' }, who(x.issuer).concat([common(x.class_label) ? null : el('span', { class: 'mg-flag', title: 'Share class', text: x.class_label })])), el('td', { class: 'n', text: int(x.shares_previous) }), el('td', { class: 'n', text: big(x.value_previous_usd) })]); })));
  }
  window.prvManagerParts = { hist: hist, flags: flags, notice: notice, exited: exited };
})();
