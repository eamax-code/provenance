/* One fund manager (Q-02, GET /v1/managers/{cik}): a quarter's Form 13F positions compared with the quarter before,
   what was sold out, and the value of each loaded quarter. Changes compare shares, said in words (New, Added,
   Reduced, Unchanged), never colour. Flags carry a tooltip each. No CUSIPs; links go to sec.gov/Archives or into
   the site. Holdings are as of the quarter end and filed up to 45 days later: said next to the quarter. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var ARCHIVE = /^https:\/\/www\.sec\.gov\/Archives\//, NS = 'http://www.w3.org/2000/svg';
  var CIK = (location.pathname.match(/managers\/(\d{1,10})/) || [])[1] || (/^\d{1,10}$/.test(new URLSearchParams(location.search).get('cik') || '') ? new URLSearchParams(location.search).get('cik') : null);
  var CHANGE = { new: 'New', added: 'Added', reduced: 'Reduced', unchanged: 'Unchanged' };
  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { var v = attrs[k]; if (v == null || v === false) return; if (k === 'text') n.textContent = v; else n.setAttribute(k, v); });
    (kids || []).forEach(function (c) { if (c != null && c !== '') n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  }
  var key = function () { try { return localStorage.getItem('prv_api_key') || 'demo'; } catch (e) { return 'demo'; } };
  var dmy = function (iso) { var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ''); return m ? +m[3] + ' ' + MON[+m[2] - 1] + ' ' + m[1] : ''; };
  var qn = function (iso) { var m = /^(\d{4})-(\d{2})/.exec(iso || ''); return m ? 'Q' + Math.ceil(+m[2] / 3) + ' ' + m[1] : ''; };
  var int = function (v) { return v == null ? '—' : Math.round(v).toLocaleString('en-US'); };
  var big = function (v) { if (v == null) return '—'; var a = Math.abs(v); return a >= 1e12 ? '$' + (v / 1e12).toFixed(2) + 'T' : a >= 1e9 ? '$' + (v / 1e9).toFixed(1) + 'B' : a >= 1e6 ? '$' + (v / 1e6).toFixed(1) + 'M' : '$' + Math.round(v).toLocaleString('en-US'); };
  var pct = function (v, sign) { return v == null ? '—' : (sign ? (v > 0 ? '+' : v < 0 ? '−' : '') : '') + Math.abs(v).toFixed(sign ? 1 : 2) + '%'; };
  var common = function (c) { return !c || /^common stock$/i.test(String(c).trim()); };
  // a mark cites its filing when it has one; otherwise it opens its entry on /docs/flags/ (id)
  var flag = function (text, tip, href, id) { return href && ARCHIVE.test(href) ? el('a', { class: 'mg-flag', href: href, target: '_blank', rel: 'noopener', title: tip, text: text }) : id ? el('a', { class: 'mg-flag', href: '/docs/flags/#' + id, title: tip, 'aria-label': text + ': what this means', text: text }) : el('span', { class: 'mg-flag', title: tip, text: text }); };
  var arch = function (text, href, label) { return ARCHIVE.test(href || '') ? el('a', { href: href, target: '_blank', rel: 'noopener', text: text, 'aria-label': label || null }) : text; };

  var st = { quarter: '', sort: 'value' }, off = 0, seq = 0, shown = 0;
  (function () { var u = new URLSearchParams(location.search); st.quarter = /^\d{4}-\d{2}-\d{2}$/.test(u.get('quarter') || '') ? u.get('quarter') : ''; st.sort = /^(change|name)$/.test(u.get('sort') || '') ? u.get('sort') : 'value'; })();
  function syncUrl() { var u = new URLSearchParams(); if (st.quarter) u.set('quarter', st.quarter); if (st.sort !== 'value') u.set('sort', st.sort); var s = u.toString(); history.replaceState(null, '', '/managers/' + CIK + '/' + (s ? '?' + s : '')); }
  $('mg-sort').value = st.sort;
  $('mg-sort').addEventListener('change', function () { st.sort = this.value; load(); });
  $('mg-quarter').addEventListener('change', function () { st.quarter = this.value; load(); });
  $('mg-more').addEventListener('click', function () { load(true); });

  function change(c) {
    if (!c) return [flag('Possible split; not compared', 'The shares all managers hold of this security moved as a split would, so this quarter is not compared with the one before.', null, 'possible-split')];
    var out = [el('span', { class: 'mg-ch', text: CHANGE[c.status] || c.status }), c.status === 'added' || c.status === 'reduced' ? ' ' + pct(c.shares_change_pct, true) : ''];
    if (c.split_adjusted) out.push(' ', flag('Compared after the ' + (c.split || '') + ' split', 'Shares before the split were put on the new basis before comparing.', null, 'compared-after-split'));
    return out;
  }
  function who(i) { i = i || {}; return i.cik ? [el('a', { href: '/app/?c=' + parseInt(i.cik, 10) + '&tab=ownership', text: i.name }), i.ticker ? el('span', { class: 'tag', text: i.ticker }) : null] : [el('span', { title: 'Name as filed on Forms 13F; not matched to a company here', text: i.name || '—' })]; }
  function load(append) {
    if (!CIK) { $('mg-state').textContent = 'No manager CIK in the address.'; return; }
    syncUrl(); var my = ++seq; if (!append) { off = 0; shown = 0; }
    Promise.all([fetch('/v1/managers/' + CIK + '?sort=' + st.sort + (st.quarter ? '&quarter=' + st.quarter : '') + '&limit=100&offset=' + off, { headers: { Accept: 'application/json', 'X-API-Key': key() } })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (b) { return { ok: r.ok, status: r.status, b: b }; }); }), parts()])
      .then(function (rr) {
        var r = rr[0], P = rr[1];
        if (my !== seq) return;
        var e = (r.b && r.b.error) || {};
        if (!r.ok) { $('mg-state').hidden = false; $('mg-state').textContent = r.status === 404 ? (e.message || 'No Form 13F is stored for this CIK.') : r.status === 403 && e.code === 'demo_scope' ? 'The demo key opens the showcase companies’ managers only. Connect a free key in the Explorer to open every manager’s 13F portfolio.' : r.status === 403 ? (e.message || 'This key cannot open that portfolio.') : r.status === 422 ? (e.message || 'That quarter is not loaded for this manager.') : r.status === 429 ? 'Too many requests this minute. Try again in a moment.' : 'The manager could not load. Check the connection and try again.'; return; }
        var b = r.b, m = b.manager || {}, f = b.filing || {}, t = b.totals || {}, pos = b.positions || [];
        $('mg-state').hidden = true; $('mg-page').hidden = false;
        if (!append) {
          document.title = m.name + ' · Fund manager · Provenance';
          $('mg-name').textContent = m.name;
          $('mg-meta').replaceChildren.apply($('mg-meta'), ['CIK ' + ('0000000000' + parseInt(m.cik, 10)).slice(-10) + ' · ', arch(f.form + (f.amendment_type ? ' (' + f.amendment_type.toLowerCase() + ')' : '') + ' filed ' + dmy(f.filed_date) + ' ↗', f.source_url, f.form + ' filed ' + dmy(f.filed_date) + ' on sec.gov')].concat(f.replaces ? [', replacing ', arch('the ' + (f.replaces.form || '13F-HR') + ' filed ' + dmy(f.replaces.filed_date) + ' ↗', f.replaces.source_url)] : [])
            .concat((f.amendments || []).map(function (a) { return el('span', {}, [' · ', arch(a.form + (a.amendment_type ? ' (' + a.amendment_type.toLowerCase() + ')' : '') + ' filed ' + dmy(a.filed_date) + ' ↗', a.source_url)]); }))
            .concat(m.company_cik ? [' · ', el('a', { href: '/companies/' + parseInt(m.company_cik, 10), text: 'Its company page' })] : []));
          $('mg-q').textContent = 'Quarter ending ' + dmy(b.quarter);
          if (b.labels && b.labels.disclaimer) $('mg-disc').textContent = b.labels.disclaimer;
          var sel = $('mg-quarter'); sel.replaceChildren.apply(sel, (b.history || []).map(function (h) { return el('option', { value: h.quarter, text: dmy(h.quarter) }); })); sel.value = b.quarter;
          P.flags(f);
          var tile = function (label, v, prev) { return el('div', {}, [el('b', { text: v }), el('span', { text: label + (prev ? ' · ' + prev + ' the quarter before' : '') })]); };
          P.notice(b, f);
          $('mg-totals').replaceChildren(tile('reported value of positions', big(t.value_usd), t.previous_value_usd != null ? big(t.previous_value_usd) : null), tile('positions', int(t.positions), t.previous_positions != null ? int(t.previous_positions) : null), tile('matched to companies here', int(t.matched_positions), null));
          P.hist(b.history, b.quarter);
          $('mg-pos').replaceChildren(el('caption', { class: 'sr-only', text: 'Positions, ' + qn(b.quarter) }), el('thead', {}, [el('tr', {}, [el('th', { scope: 'col', text: 'Company' }), el('th', { scope: 'col', class: 'n', text: 'Shares' }), el('th', { scope: 'col', class: 'n', text: 'Value' }), el('th', { scope: 'col', class: 'n' }, [el('span', { title: 'Derived: the position’s value over the reported value of all positions', text: '% of portfolio' })]), el('th', { scope: 'col', text: 'Change since ' + qn(b.previous_quarter) })])]), el('tbody', { id: 'mg-pos-b' }));
          P.exited(b);
          $('mg-notes').textContent = (b.notes_detail ? b.notes_detail.filter(function (n) { return n.audience === 'reader'; }).map(function (n) { return n.text; }) : b.notes || []).join(' '); // reader notes (N-01)
          var api = $('mg-api'); api.hidden = false; api.replaceChildren('The same portfolio from the API: ', el('code', { text: 'curl -H "X-API-Key: $KEY" "' + location.origin + '/v1/managers/' + CIK + '?quarter=' + b.quarter + '&sort=' + st.sort + '"' }));
          // P1-14: the first page of positions as CSV, each row with its 13F-HR (pv AV-4 filing__*); only with rows
          $('mg-csv').replaceChildren.apply($('mg-csv'), pos.length && window.prvCsv ? [prvCsv('manager-' + parseInt(m.cik, 10), '/v1/managers/' + CIK + '?quarter=' + b.quarter + '&sort=' + st.sort + '&limit=100&offset=0', b.notes)] : []);
        }
        var tb = $('mg-pos-b');
        pos.forEach(function (p) {
          tb.appendChild(el('tr', {}, [el('th', { scope: 'row' }, who(p.issuer).concat([common(p.class_label) ? null : el('span', { class: 'mg-flag', title: 'Share class as filed: ' + (p.title_of_class || p.class_label), text: p.class_label })])),
            el('td', { class: 'n', text: int(p.shares) }), el('td', { class: 'n', title: p.value_usd != null ? '$' + int(p.value_usd) : null, text: big(p.value_usd) }), el('td', { class: 'n', text: pct(p.pct_of_portfolio) }), el('td', {}, change(p.change))]));
        });
        shown += pos.length; var mm = b.meta || {}; off = mm.next_offset || off + pos.length; $('mg-more').hidden = !mm.has_more;
        $('mg-sum').textContent = shown + ' of ' + int(t.positions) + ' positions shown · ' + (st.sort === 'change' ? 'largest change first' : st.sort === 'name' ? 'by name' : 'largest value first') + ' · shares only (options and principal-amount rows are not in 13F holdings here).';
      })
      .catch(function () { if (my === seq) $('mg-state').textContent = 'The manager could not load. Check the connection and try again.'; });
  }
  // the value-by-quarter chart, the sold-out table, the notice-only block and the flags (manager-parts.js) load with
  // the first request, in parallel with it (budget item 1, 8 Dec)
  window.prvManager = { $: $, el: el, dmy: dmy, qn: qn, int: int, big: big, flag: flag, arch: arch, who: who, common: common, NS: NS };
  var partsP = null;
  function parts() { return partsP || (partsP = new Promise(function (ok, no) { var sc = document.createElement('script'); sc.src = '/managers/manager-parts.js'; sc.onload = function () { window.prvManagerParts ? ok(window.prvManagerParts) : no(); }; sc.onerror = function () { partsP = null; no(); }; document.head.appendChild(sc); })); }
  load();
})();
