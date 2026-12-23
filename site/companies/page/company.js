/* The company page: /v1/public/companies/{cik}/overview, optionally as of a date. Every figure links to its filing;
   missing values say "not reported"; derived values say so. Events and leadership are information, not signals. */
(function () {
  'use strict';
  var P = window.CompanyPage, $ = P.$, el = P.el;
  function anchor(after) { var h = /^#([a-z][\w-]*)$/.exec(location.hash), t = h && $(h[1]); if (t && (!after || after.compareDocumentPosition(t) & 4)) t.scrollIntoView(); }
  var data = null;

  /* ---- formatting ---- */
  var DOT = ' · ';
  function fmt(v, unit) {
    if (v == null) return null;
    if (unit === '%') return P.pct(v);
    var ps = /^([A-Z]{3})\/shares$/.exec(unit || '');
    if (ps) return (v < 0 ? '−' : '') + P.curPrefix(ps[1]) + Math.abs(v).toFixed(2);
    if (unit === 'shares') { var a = Math.abs(v); return a >= 1e9 ? (v / 1e9).toFixed(2) + 'B' : a >= 1e6 ? (v / 1e6).toFixed(1) + 'M' : v.toLocaleString('en-US'); }
    if (/^[A-Z]{3}$/.test(unit || '')) return P.money(v, null, unit);
    if (unit && unit.indexOf('/') < 0) return P.money(v, null, 'USD').replace('$', '') + ' ' + unit;
    return P.money(v);
  }
  var archive = function (u) { return u && u.indexOf('https://www.sec.gov/Archives/') === 0; };
  var srcLink = function (text, url, title) {
    if (!archive(url)) return el('span', { text: text, title: title });
    return pf(el('a', { href: url, target: '_blank', rel: 'noopener', text: text, title: title }));
  };
  // P2-1: a printed figure shows its filing's short form
  function pf(a) { var m = /\S+ filed \d+ \w+ \d{4}/.exec(a.title); if (m && a.textContent.indexOf(m[0]) < 0) a.setAttribute('data-pf', m[0]); return a; }
  var humanDates = P.humanDates;

  // helpers the lower sections (company-lower.js, loaded later) use too
  P.ui = { el: el, fmt: fmt, srcLink: srcLink, humanDates: humanDates, DOT: DOT, dv: dv, anchor: anchor };

  /* ---- the statements, events, filings and API panel (company-mid.js) load once the first screen is drawn ---- */
  var midP = null;
  function mid() { return midP || (midP = lazy('/companies/page/company-mid.js').catch(function (e) { midP = null; throw e; })); }
  function middle(d) { mid().then(function () { if (data === d) { window.CompanyMid(d); anchor(); history(d); conn(d); funds(d); news(d); } }).catch(function () { history(d); funds(d); news(d); }); } // Connections waits for the sections above it, so "near the screen" means near

  /* ---- the lower sections load when they come near the screen (or after a short wait) ---- */
  var LOWER = ['segments', 'people', 'ownership', 'peers', 'identity'], lowerData = null, lowerLoading = false;
  function renderLower(d) {
    lowerData = d;
    if (window.CompanyLower) { LOWER.forEach(function (k) { window.CompanyLower[k](d); }); return; }
    if (lowerLoading) return;
    lowerLoading = true;
    var go = function () {
      if (go.done) return; go.done = true;
      var s = document.createElement('script');
      s.src = '/companies/page/company-lower.js';
      // a link to a lower section (#segments) lands there once it has been drawn
      s.onload = function () { if (lowerData) renderLower(lowerData); anchor(); };
      document.body.appendChild(s);
    };
    if ('IntersectionObserver' in window) {
      var io = new IntersectionObserver(function (es) { if (es.some(function (e) { return e.isIntersecting; })) { io.disconnect(); go(); } }, { rootMargin: '800px 0px' });
      ['segments', 'events', 'people', 'ownership', 'peer-card'].forEach(function (id) { var n = $(id); if (n) io.observe(n); });
    }
    setTimeout(go, /^#[a-z][\w-]*$/.test(location.hash) ? 0 : 2500);
  }

  /* ---- header ---- */
  function header(d) {
    var c = d.company, chips = $('chips');
    document.title = c.display_name + (c.ticker ? ' (' + c.ticker + ')' : '') + ' · filings and financials · Provenance';
    $('name').textContent = c.display_name;
    chips.textContent = '';
    (c.tickers.length ? c.tickers : [c.ticker]).filter(Boolean).forEach(function (t, i) { chips.appendChild(el('span', { class: 'chip', text: t + (c.exchanges[i] ? DOT + c.exchanges[i] : '') })); });
    if (c.filer_category) chips.appendChild(el('span', { class: 'chip quiet-chip', text: c.filer_category.split('; ')[0] }));
    var ipo = d.history && d.history.ipo_prospectus;
    if (ipo) chips.appendChild(el('span', { class: 'chip quiet-chip' }, [srcLink('IPO priced ' + P.date(ipo.filing_date), ipo.source_url)]));
    if (d.as_of) chips.appendChild(el('span', { class: 'chip asof-chip', text: 'Point in time: ' + P.date(d.as_of) }));
    var addr = P.address(c.business_address);
    var succ = $('succession'); succ.textContent = ''; succ.hidden = true;
    var pred = (c.predecessors || [])[0];
    if (pred) {
      succ.hidden = false;
      succ.append('Successor to ', el('a', { href: '/companies/' + parseInt(pred.cik, 10), text: P.orgName(pred.display_name || pred.name) + ' (CIK ' + pred.cik + ')' }), ' since ' + P.date(pred.effective_date) + ', ');
      succ.appendChild(srcLink(pred.evidence ? pred.evidence.form_type : '8-K12B', pred.evidence && pred.evidence.source_url, 'The filing that made it the successor registrant'));
      succ.append('. Its earlier figures continue below.');
    }
    if (c.successor) {
      succ.hidden = false; succ.classList.add('is-old');
      succ.append('Continues as ', el('a', { href: '/companies/' + parseInt(c.successor.cik, 10), text: P.orgName(c.successor.display_name || c.successor.name) + ' (CIK ' + c.successor.cik + ')' }), ' since ' + P.date(c.successor.effective_date) + ', ');
      succ.appendChild(srcLink(c.successor.evidence ? c.successor.evidence.form_type : '8-K12B', c.successor.evidence && c.successor.evidence.source_url, 'The filing that named the successor registrant'));
      succ.append('. New filings and figures are on its page.');
    }
    var ia = $('co-inactive'); if (ia) ia.remove(); ia = P.inactive(c, d.as_of); if (ia) $('meta').after(ia);
    $('meta').textContent = [c.sic_description, P.state(c.incorporation ? c.incorporation.code : c.state_of_incorporation) && 'incorporated in ' + P.state(c.incorporation ? c.incorporation.code : c.state_of_incorporation), c.fiscal_year_end_month && 'fiscal year ends ' + c.fiscal_year_end_month, addr && addr[addr.length - 1] !== P.state(c.incorporation ? c.incorporation.code : c.state_of_incorporation) ? addr[addr.length - 1] : null, 'CIK ' + c.cik].filter(Boolean).join(DOT);
    $('ask').href = P.chatUrl(d);
    $('edgar').href = c.filings_url;
    // a 20-F or 40-F filed whose figures SEC's data feed does not carry yet (QA F-051): said, and the filing linked
    var gap = d.latest_annual_not_in_feed, gb = $('fin-gap');
    if (gb) { gb.hidden = !(gap && gap.period_end); if (!gb.hidden) gb.replaceChildren('The annual report for the year ended ' + P.date(gap.period_end) + (gap.filed_at ? ' was filed on ' + P.date(gap.filed_at) : ' was filed') + '; its figures are not yet in SEC’s data feed. ', srcLink('Form ' + (gap.form || 'annual report') + ' ↗', gap.archives_url, 'Opens the filing')); }
    var ox = $('open-explorer'); if (ox) ox.href = '/app/?c=' + parseInt(c.cik, 10) + (d.as_of ? '&as_of=' + d.as_of : '');
  }

  $('api-btn').addEventListener('click', function () {
    var open = $('api-btn').getAttribute('aria-expanded') !== 'true';
    $('api-btn').setAttribute('aria-expanded', String(open)); $('api-panel').hidden = !open;
  });

  /* ---- story and key figures ---- */
  function story(d) {
    var s = $('story'); s.textContent = '';
    // the written summary describes today, so it stays out of a point-in-time view
    var current = d.as_of && d.as_of_scope && (d.as_of_scope.current || []).indexOf('summary') > -1;
    s.hidden = !!current;
    if (d.summary && d.summary.text && !current) {
      var cites = {}; (d.summary.citations || []).forEach(function (c) { cites[c.n] = c; });
      humanDates(d.summary.text).split(/(\[\d+\])/).forEach(function (part) {
        var m = /^\[(\d+)\]$/.exec(part);
        if (m && cites[m[1]]) s.appendChild(el('sup', {}, [srcLink('[' + m[1] + ']', cites[m[1]].url, humanDates(cites[m[1]].label))]));
        else if (part) s.appendChild(document.createTextNode(part));
      });
    }
    $('finding').textContent = P.finding(d) || '';
    $('finding').hidden = !$('finding').textContent;
    var k = $('kpis'); k.textContent = '';
    var pick = ['revenue', 'operating_income', 'net_income'];
    // a registrant with no annual figures yet (a new successor, a recent listing) gets one plain line,
    // not three tiles of "not reported" and an empty chart
    var anyFig = pick.some(function (m) { return d.key_figures.some(function (x) { return x.metric === m; }); });
    k.classList.toggle('kpis-empty', !anyFig);
    var dl = $('co-div') || k.parentNode.insertBefore(el('p', { class: 'co-div', id: 'co-div', hidden: 'hidden' }), k.nextSibling);
    dv().then(function (D) { return D.load(P.cik, { asOf: d.as_of }).then(function (r) { D.line(dl, r); }); }).catch(function () {});
    $('chart').parentNode.hidden = !d.years.some(function (y) { return y.revenue != null; });
    if (!anyFig) k.appendChild(el('p', { class: 'kpi-none', text: (d.company.predecessors || []).length
      ? 'No annual report under this CIK yet; the years below were filed by its predecessor.'
      : 'No annual revenue or income filed under this CIK yet.' }));
    if (anyFig) pick.forEach(function (m) {
      var f = d.key_figures.filter(function (x) { return x.metric === m; })[0];
      var sub = f ? [f.fiscal_label + DOT, srcLink(f.form_type + ' filed ' + P.date(f.filed_date), f.source_url)] : [];
      var pct = f ? f.change_pct : null;
      if (f && pct == null) { // same rule as the server: only between two positive consecutive years
        var ys = d.years.filter(function (y) { return y[m] != null; }), a = ys[ys.length - 1], b = ys[ys.length - 2];
        if (a && b && a.fiscal_year - b.fiscal_year === 1 && b[m] > 0 && a[m] >= 0) pct = 100 * (a[m] - b[m]) / b[m];
      }
      var change = pct != null ? el('span', { class: 'kpi-ch', text: P.pct(pct, true) + ' on the year' }) : null;
      k.appendChild(el('div', { class: 'kpi' }, [
        el('p', { class: 'kpi-label' }, [P.figureButton(d, m, [P.LABELS[m]], 'fv-name')]),
        el('p', { class: f ? 'kpi-value' : 'kpi-value none' }, [f ? srcLink(P.money(f.value, null, f.currency || (/^[A-Z]{3}$/.test(f.unit || '') ? f.unit : null)), f.source_url, 'Opens the filing') : 'Not reported']),
        el('p', { class: 'kpi-sub' }, sub.concat(change ? [el('br'), change] : [])),
        P.figureButton(d, m, [P.spark(P.series(d.years, m), 120, 28)], 'fv-open kpi-spark')
      ]));
    });
    var ch = $('chart'); ch.textContent = '';
    ch.appendChild(P.revenueChart(d.years, { width: 560, height: 220, values: true }));
    $('chart-cap').textContent = 'Revenue by fiscal year; the line is operating margin. Each bar opens its annual report.' + (d.years.some(function (y) { return y.predecessor; }) ? ' Paler bars were reported by the predecessor registrant.' : '');
  }

  // dividends (Q-04), lazy; a deep link below re-anchors once drawn
  var dvP; function dv() { return dvP || (dvP = new Promise(function (ok, no) { if (window.prvDividends) return ok(window.prvDividends); var sc = document.createElement('script'); sc.src = '/app/dividends.js'; sc.onload = function () { window.prvDividends ? ok(window.prvDividends) : no(); }; sc.onerror = function () { dvP = null; no(); }; document.head.appendChild(sc); })); }
  // a lazy section whose script or answer never came (a network drop, the file not loading): one line under its heading,
  // never a heading over nothing; its own API errors are said by the section itself (QA sweep, 23 Dec)
  function lost(h) { if (!h || h.querySelector('.co-lost')) return; h.hidden = false; h.appendChild(el('p', { class: 'muted co-lost', text: 'This section could not load right now. Reload the page to try again.' })); }
  P.lost = lost;
  // lazy sections (11b, UI-C)
  var lazy = function (src) { return new Promise(function (ok, no) { var sc = document.createElement('script'); sc.src = src; sc.onload = ok; sc.onerror = no; document.head.appendChild(sc); }); }, mods = {};
  function mod(src, run) { (mods[src] = mods[src] || (window.prvCsv ? Promise.resolve() : lazy('/csv.js')).then(function () { return lazy(src); })).then(run).then(function () { anchor(); }).catch(function () {}); }
  // the sections below the fold load as the reader nears them (PM, 15 Dec: a first load sent 6 to 8 demo-key requests,
  // so a keyless visitor met the 60-a-minute limit after a few pages). Until then a section holds its place (co-wait),
  // so the page below does not jump. A deep link to it, the valuation's #price=, a print or brief view, or ?layout=
  // load it at once; Print loads every waiting section first.
  var waiting = [];
  var eager = function (h) { var m = /^#([a-z][\w-]*)/.exec(location.hash), t = m && document.getElementById(m[1]); return /^#(print|brief)$/.test(location.hash) || /[?&]layout=/.test(location.search) || (h.id === 'value' && /^#price=/.test(location.hash)) || !!(t && (t === h || h.contains(t))); };
  function near(h, go, margin) {
    if (!h) return;
    var once = function () { if (once.p) return once.p; var i = waiting.indexOf(once); if (i > -1) waiting.splice(i, 1); return (once.p = Promise.resolve().then(go).then(function () { h.classList.remove('co-wait'); }, function () { h.classList.remove('co-wait'); })); };
    if (!window.IntersectionObserver || eager(h)) return once();
    h.hidden = false; h.classList.add('co-wait'); waiting.push(once);
    var io = new IntersectionObserver(function (es) { if (es.some(function (e) { return e.isIntersecting; })) { io.disconnect(); once(); } }, { rootMargin: (margin || 600) + 'px 0px' });
    io.observe(h);
  }
  function loadWaiting() { return Promise.all(waiting.slice().map(function (f) { return f(); })); }
  window.addEventListener('beforeprint', loadWaiting);
  function keystats(d) { if ($('keystats')) mod('/companies/page/keystats.js', function () { return window.prvKeyStats.mount($('keystats'), P.cik, { asOf: d.as_of }); }); }
  function history(d) { ['earnings', 'shares'].forEach(function (k) { near($(k), function () { return new Promise(function (ok) { mod('/companies/page/history.js', function () { return Promise.resolve(data === d && $(k) && window.prvHistory[k]($(k), P.cik, { asOf: d.as_of })).then(ok, ok); }); }); }); }); }
  /* ---- financial statements ---- */
  // P-01b: value it at the reader's price, a shared module; the price stays in the browser (a shared link carries #price=)
  function value(d) { var h = $('value'); near(h, function () { return lzs('/app/valuation.js', 'prvValuation').then(function (V) { return V.load(P.cik, { asOf: d.as_of }).then(function (r) { if (data === d) { V.mount(h, r, { cik: P.cik, level: 'h2', asOf: d.as_of, hash: location.hash, name: d.company.display_name }); anchor(); } }); }).catch(function () {}); }); }

  // Q-05 fund holders, lazy near the screen
  // Connections (G-3): the graph's depth-1 families, its SVG view only, loaded when the section nears the screen
  function conn(d) {
    var h = $('connections'), go = function () { import('/companies/page/connections.js').then(function (M) { if (data === d) return M.mount(h, P.cik, d.as_of); }).catch(function () { lost(h); }); };
    $('co-graph-open').href = '/graph/?node=company:' + String(P.cik).padStart(10, '0') + (d.as_of ? '&as_of=' + d.as_of : '');
    h.hidden = false; if (!window.IntersectionObserver) return go();
    var io = new IntersectionObserver(function (es) { if (es.some(function (e) { return e.isIntersecting; })) { io.disconnect(); go(); } }, { rootMargin: '400px 0px' }); io.observe(h);
  }
  function funds(d) {
    var h = $('funds'), head = h.firstElementChild, at = { asOf: d.as_of }, go = function (sort) { at.sort = sort; lzs('/app/funds.js', 'prvFunds').then(function (F) { return F.load(P.cik, at).then(function (r) { if (data === d) F.block(h, r, { head: head, sort: sort, onSort: go, name: P.orgName, more: function (off) { return F.load(P.cik, Object.assign({}, at, { offset: off, limit: 25 })); } }); }); }).catch(function () { lost(h); }); };
    if (!window.IntersectionObserver) return go('value');
    var io = new IntersectionObserver(function (es) { if (es.some(function (e) { return e.isIntersecting; })) { io.disconnect(); go('value'); } }, { rootMargin: '800px 0px' });
    h.hidden = false; io.observe(h);
  }
  // AV-14 announcements (docs/contracts/announcements.md), lazy near the screen; a server without the route leaves it hidden
  function news(d) {
    var h = $('news'), at = { asOf: d.as_of }, go = function () { lzs('/companies/page/announcements.js', 'prvNews').then(function (N) { return N.load(P.cik, at).then(function (r) { if (data === d) { N.mount(h, r, { more: function (off) { return N.load(P.cik, Object.assign({}, at, { offset: off })); } }); anchor(h); } }); }).catch(function () { lost(h); }); };
    if (!window.IntersectionObserver) return go();
    var io = new IntersectionObserver(function (es) { if (es.some(function (e) { return e.isIntersecting; })) { io.disconnect(); go(); } }, { rootMargin: '800px 0px' });
    io.observe(h.previousElementSibling);
  }
  var lzP = {}; function lzs(src, g) { return lzP[src] || (lzP[src] = new Promise(function (ok, no) { if (window[g]) return ok(window[g]); var sc = document.createElement('script'); sc.src = src; sc.onload = function () { window[g] ? ok(window[g]) : no(); }; sc.onerror = function () { delete lzP[src]; no(); }; document.head.appendChild(sc); })); }


  /* ---- point in time ---- */
  function loadAt(asOf) {
    $('asof-error').textContent = '';
    $('page').classList.add('is-loading');
    var url = '/v1/public/companies/' + P.cik + '/overview' + (asOf ? '?as_of=' + encodeURIComponent(asOf) : '');
    return fetch(url, { headers: { Accept: 'application/json' } }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (b) { if (!r.ok) { var e = new Error((b.error && b.error.message) || ('HTTP ' + r.status)); e.status = r.status; e.code = (b.error || {}).code; throw e; } return b; });
    }).then(function (d) {
      data = d; render(d);
      try { var u = new URL(location.href); if (asOf) u.searchParams.set('as_of', asOf); else u.searchParams.delete('as_of'); history.replaceState(null, '', u.pathname + u.search + u.hash); } catch (e) {}
    }).catch(function (e) {
      if (!data) {
        var st = $('state'); st.textContent = '';
        // P1-9: not on the public pages, its stub page (lazy); P0-6: a limit or a failure says so and offers a retry
        if (e.status === 404 || e.status === 403) return lazy('/companies/page/stub.js').then(function () { return window.prvStub(st, P.cik); }, function () { st.textContent = 'This page could not load. Reload to try again.'; });
        var again = el('button', { type: 'button', class: 'btn small', text: 'Try again' }); again.addEventListener('click', function () { loadAt(asOf); });
        st.append(el('h1', { class: 'state-title', text: e.status === 429 ? 'Too many requests this minute' : 'This page could not load its figures' }), el('p', {}, [e.status === 429 ? 'Wait a moment, then try again. ' : 'The service did not answer just now. ', again]));
        return;
      }
      $('asof-error').textContent = e.message;
    }).then(function () { $('page').classList.remove('is-loading'); });
  }
  $('asof-form').addEventListener('submit', function (e) { e.preventDefault(); loadAt($('asof').value || null); });
  $('asof-latest').addEventListener('click', function () { $('asof').value = ''; loadAt(null); });

  function render(d) {
    P.cur = (d.company && d.company.reporting_currency) || 'USD';
    header(d); story(d); keystats(d); value(d); middle(d); renderLower(d);
    $('asof').value = d.as_of || '';
    var picks = $('asof-picks'); picks.textContent = '';
    var ends = d.years.map(function (y) { return y; }).filter(function (y) { return y.period_end; });
    var iso = function (dt) { return dt.toISOString().slice(0, 10); }, now = new Date();
    var options = [];
    if (ends.length > 1) { var prev = ends[ends.length - 2]; options.push(['End of ' + prev.fiscal_label, prev.period_end]); }
    var y1 = new Date(now); y1.setFullYear(now.getFullYear() - 1); options.push(['A year ago', iso(y1)]);
    var y3 = new Date(now); y3.setFullYear(now.getFullYear() - 3); options.push(['Three years ago', iso(y3)]);
    options.forEach(function (o) { var b = el('button', { type: 'button', class: 'linkish', text: o[0] }); b.addEventListener('click', function () { loadAt(o[1]); }); picks.appendChild(b); });
    $('asof-latest').hidden = !d.as_of;
    var cur = d.as_of_scope && d.as_of && d.as_of_scope.current ? 'Point in time applies to figures, filings, events and leadership; ' + d.as_of_scope.current.join(', ').replace(/_/g, ' ') + ' stay current.' : '';
    $('asof-note').textContent = cur;
    $('notes').textContent = P.notes(d).join(' ');
    $('state').hidden = true; $('page').hidden = false;
  }

  // P2-1: print is the report; the brief (lazy) exports what the page holds
  function brief() { if (data) (mods.brief = mods.brief || lazy('/companies/page/brief.js')).then(function () { window.prvBrief(data); }); }
  $('print-btn').onclick = function () { Promise.all([mid(), loadWaiting()]).then(print, print); }; $('brief-btn').onclick = brief;
  function head() { $('print-head').textContent = 'As filed, from SEC EDGAR. Printed ' + P.date(new Date().toLocaleDateString('en-CA')) + ' from ' + location.origin + '/companies/' + P.cik + (data && data.as_of ? ', as of ' + P.date(data.as_of) : '') + '.';
    [].forEach.call(document.querySelectorAll('td a[title], a.ks-v[title]'), pf); }
  addEventListener('beforeprint', head);
  var NOTE = { '#print': ['Print this page for the report.', 'Print', function () { Promise.all([mid(), loadWaiting()]).then(print, print); }], '#brief': ['One HTML file: the key figures and latest events, each linked to its filing.', 'Download brief', brief] };
  function note() { var n = NOTE[location.hash], h = $('co-note'), b; h.hidden = !n; if (n) { b = el('button', { type: 'button', class: 'btn primary', text: n[1] }); b.onclick = n[2]; h.replaceChildren(n[0], b); } }
  addEventListener('hashchange', note);

  // a deep link holds its place while the sections above it draw (cold caches draw them late): until the reader
  // scrolls, types or touches, or 12 s pass, the page re-anchors whenever it grows
  (function hold() {
    if (!/^#[a-z][\w-]*$/.test(location.hash) || !window.ResizeObserver) return;
    var ev = ['wheel', 'touchstart', 'keydown', 'pointerdown'], ro = new ResizeObserver(function () { anchor(); });
    function end() { ro.disconnect(); ev.forEach(function (e) { removeEventListener(e, end, true); }); }
    ro.observe(document.querySelector('main') || document.body); ev.forEach(function (e) { addEventListener(e, end, true); }); setTimeout(end, 12000);
  })();

  // a table wider than the screen scrolls sideways inside its box (.tw); while columns lie past the box's right
  // edge the box carries tw-r and a mask fades that edge across each wide table's rows only, so the cut reads as
  // "scrolls on", not as clipped text, and prose in the same box (the dividends notes) is never faded (PM, 17 Dec)
  (function scrollCue() {
    var page = $('page'), pend = 0;
    if (!page) return;
    var FADE = 'linear-gradient(to right, #000 calc(100% - 48px), transparent)', SOLID = 'linear-gradient(#000, #000)';
    function mask(t, v) { ['maskImage', 'maskSize', 'maskPosition', 'maskRepeat'].forEach(function (k, i) { t.style[k] = t.style['webkit' + k.charAt(0).toUpperCase() + k.slice(1)] = v ? v[i] : ''; }); }
    function cue(t) {
      var more = t.scrollWidth - t.clientWidth - t.scrollLeft > 1, top = t.getBoundingClientRect().top, H = t.clientHeight, y = 0, L = [];
      t.classList.toggle('tw-r', more);
      if (!more) return mask(t, null);
      t.querySelectorAll('table').forEach(function (x) {
        var r = x.getBoundingClientRect(), a = Math.max(r.top - top, y), b = Math.min(r.bottom - top, H);
        if (x.offsetWidth <= t.clientWidth + 1 || b <= a) return;
        if (a > y) L.push([SOLID, y, a]);
        L.push([FADE, a, b]); y = b;
      });
      if (y < H) L.push([SOLID, y, H]);
      mask(t, [L.map(function (l) { return l[0]; }).join(', '), L.map(function (l) { return '100% ' + (l[2] - l[1]) + 'px'; }).join(', '),
        L.map(function (l) { return '0 ' + l[1] + 'px'; }).join(', '), L.map(function () { return 'no-repeat'; }).join(', ')]);
    }
    var ro = window.ResizeObserver ? new ResizeObserver(function (es) { es.forEach(function (e) { cue(e.target); }); }) : null;
    function scan() {
      pend = 0;
      page.querySelectorAll('.tw').forEach(function (t) {
        if (!t.prvCue) { t.prvCue = 1; t.addEventListener('scroll', function () { cue(t); }, { passive: true }); if (ro) ro.observe(t); }
        cue(t);
      });
    }
    new MutationObserver(function () { if (!pend) pend = requestAnimationFrame(scan); }).observe(page, { childList: true, subtree: true });
    addEventListener('resize', function () { if (!pend) pend = requestAnimationFrame(scan); });
    scan();
  })();

  var first = new URLSearchParams(location.search).get('as_of');
  loadAt(/^\d{4}-\d{2}-\d{2}$/.test(first || '') ? first : null).then(function () { if (data) { P.openFromHash(data); head(); note(); } });
})();
