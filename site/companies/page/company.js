/* The company page: /v1/public/companies/{cik}/overview, optionally as of a date. Every figure links to its filing;
   missing values say "not reported"; derived values say so. Events and leadership are information, not signals. */
(function () {
  'use strict';
  var P = window.CompanyPage, $ = P.$, el = P.el;
  function anchor(after) { var h = /^#([a-z][\w-]*)$/.exec(location.hash), t = h && $(h[1]); if (t && (!after || after.compareDocumentPosition(t) & 4)) t.scrollIntoView(); }
  var narrow = window.matchMedia('(max-width: 760px)');
  var data = null, tab = 'income', filingFilter = 'reports', eventFilter = 'all', eventsAll = false;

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

  /* plain names for the forms people meet most */
  var FORMS = {
    '10-K': 'Annual report', '10-K/A': 'Annual report, amended', '10-Q': 'Quarterly report', '8-K': 'Current report', '8-K/A': 'Current report, amended',
    '20-F': 'Annual report (foreign issuer)', '40-F': 'Annual report (Canadian issuer)', '6-K': 'Foreign issuer report',
    'DEF 14A': 'Proxy statement', 'DEFA14A': 'Proxy material', '3': 'Insider, first holding', '4': 'Insider trade', '5': 'Insider, yearly', '144': 'Planned insider sale',
    'S-1': 'IPO registration', 'S-1/A': 'IPO registration, amended', 'F-1': 'IPO registration (foreign)', '424B4': 'Final prospectus', '424B2': 'Prospectus supplement', '424B3': 'Prospectus', 'FWP': 'Free-writing prospectus', 'S-3': 'Shelf registration', 'S-8': 'Employee plan registration',
    'SC 13G': '5% holder report', 'SC 13G/A': '5% holder report, amended', 'SC 13D': '5% holder report (active)', 'SC 13D/A': '5% holder report (active), amended',
    '25-NSE': 'Form 25: a security removed from listing', '11-K': 'Employee plan annual report', 'SD': 'Conflict minerals report'
  };
  var GROUPS = {
    reports: { label: 'Reports and events', test: function (f) { return /^(10-K|10-Q|8-K|20-F|40-F|6-K|DEF 14A|11-K|25|NT )/.test(f); } },
    insiders: { label: 'Insiders', test: function (f) { return /^(3|4|5|144)(\/A)?$/.test(f) || /^SC 13[DG]/.test(f); } },
    offerings: { label: 'Offerings', test: function (f) { return /^(S-|F-|424B|FWP)/.test(f); } },
    all: { label: 'All', test: function () { return true; } }
  };

  // helpers the lower sections (company-lower.js, loaded later) use too
  P.ui = { el: el, fmt: fmt, srcLink: srcLink, humanDates: humanDates, DOT: DOT };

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
    apiPanel(c);
  }

  /* ---- get this via API ---- */
  function apiPanel(c) {
    var cik = String(parseInt(c.cik, 10)), base = location.origin, asof = data && data.as_of ? '&as_of=' + data.as_of : '';
    var key = null; try { key = localStorage.getItem('prv_api_key'); } catch (e) {}
    var k = key ? '$PROVENANCE_API_KEY' : 'demo';
    var samples = {
      curl: 'curl -s "' + base + '/v1/companies/' + cik + '/facts?metric=revenue&period=annual' + asof + '" \\\n  -H "X-API-Key: ' + k + '"',
      python: 'from provenance_client import Client\n\nclient = Client(api_key="' + (key ? 'YOUR_KEY' : 'demo') + '", base_url="' + base + '")\nfor f in client.facts("' + cik + '", metric="revenue", period="annual"' + (asof ? ', as_of="' + data.as_of + '"' : '') + '):\n    print(f["period_label"], f["value"], f["source_url"])',
      mcp: 'Ask your agent, with Provenance added as a tool:\n"What were ' + (c.ticker || c.display_name) + '\'s revenue and operating income in each of the last five years, and which filings report them?"'
    };
    var pre = $('api-code'), tabs = $('api-tabs');
    var show = function (name) {
      pre.textContent = samples[name];
      tabs.querySelectorAll('button').forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-k') === name)); });
    };
    tabs.onclick = function (e) { var b = e.target.closest('button'); if (b) show(b.getAttribute('data-k')); };
    $('api-copy').onclick = function () { try { navigator.clipboard.writeText(pre.textContent).then(function () { $('api-copy').textContent = 'Copied'; setTimeout(function () { $('api-copy').textContent = 'Copy'; }, 1400); }); } catch (e) {} };
    $('api-key').hidden = !!key;
    show('curl');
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
  // lazy sections (11b, UI-C)
  var lazy = function (src) { return new Promise(function (ok, no) { var sc = document.createElement('script'); sc.src = src; sc.onload = ok; sc.onerror = no; document.head.appendChild(sc); }); }, mods = {};
  function mod(src, run) { (mods[src] = mods[src] || (window.prvCsv ? Promise.resolve() : lazy('/csv.js')).then(function () { return lazy(src); })).then(run).then(function () { anchor(); }).catch(function () {}); }
  function keystats(d) { if ($('keystats')) mod('/companies/page/keystats.js', function () { return window.prvKeyStats.mount($('keystats'), P.cik, { asOf: d.as_of }); }); }
  function history(d) { mod('/companies/page/history.js', function () { return Promise.all(['earnings', 'shares'].map(function (k) { return $(k) && window.prvHistory[k]($(k), P.cik, { asOf: d.as_of }); })); }); }
  /* ---- financial statements ---- */
  // P-01b: value it at the reader's price, a shared module; the price stays in the browser (a shared link carries #price=)
  function value(d) { var h = $('value'); lzs('/app/valuation.js', 'prvValuation').then(function (V) { return V.load(P.cik, { asOf: d.as_of }).then(function (r) { if (data === d) V.mount(h, r, { cik: P.cik, level: 'h2', asOf: d.as_of, hash: location.hash, name: d.company.display_name }); }); }).catch(function () {}); }

  // Q-05 fund holders, lazy near the screen
  function funds(d) {
    var h = $('funds'), head = h.firstElementChild, at = { asOf: d.as_of }, go = function (sort) { at.sort = sort; lzs('/app/funds.js', 'prvFunds').then(function (F) { return F.load(P.cik, at).then(function (r) { if (data === d) F.block(h, r, { head: head, sort: sort, onSort: go, name: P.orgName, more: function (off) { return F.load(P.cik, Object.assign({}, at, { offset: off, limit: 25 })); } }); }); }).catch(function () {}); };
    if (!window.IntersectionObserver) return go('value');
    var io = new IntersectionObserver(function (es) { if (es.some(function (e) { return e.isIntersecting; })) { io.disconnect(); go('value'); } }, { rootMargin: '800px 0px' });
    h.hidden = false; io.observe(h);
  }
  var lzP = {}; function lzs(src, g) { return lzP[src] || (lzP[src] = new Promise(function (ok, no) { if (window[g]) return ok(window[g]); var sc = document.createElement('script'); sc.src = src; sc.onload = function () { window[g] ? ok(window[g]) : no(); }; sc.onerror = function () { delete lzP[src]; no(); }; document.head.appendChild(sc); })); }

  function statements(d) {
    var st = d.statements, box = $('fin-table'), tabs = $('fin-tabs');
    if (!st || !st.sections || !st.sections.length) { $('financials').hidden = true; return; }
    $('financials').hidden = false;
    tabs.textContent = '';
    if (!st.sections.some(function (s) { return s.key === tab; })) tab = st.sections[0].key;
    st.sections.forEach(function (s) {
      var b = el('button', { type: 'button', role: 'tab', 'aria-selected': String(s.key === tab), 'aria-controls': 'fin-table', text: s.title });
      b.addEventListener('click', function () { tab = s.key; statements(d); tabs.querySelector('[aria-selected="true"]').focus(); });
      tabs.appendChild(b);
    });
    var sec = st.sections.filter(function (s) { return s.key === tab; })[0];
    var idx = st.fiscal_years.map(function (_, i) { return i; });
    if (narrow.matches) idx.reverse(); // newest year first on a phone
    var currencies = {}; sec.rows.forEach(function (r) { if (r.currency) currencies[r.currency] = 1; });
    $('fin-note').textContent = 'Annual, as reported' + (Object.keys(currencies).length ? DOT + 'in ' + Object.keys(currencies).join(', ') : '') + DOT + 'quarterly and trailing twelve months with a free key';
    var t = el('table', { class: 'fin' });
    t.appendChild(el('caption', { class: 'vh', text: sec.title + ', ' + st.fiscal_years[0] + ' to ' + st.fiscal_years[st.fiscal_years.length - 1] }));
    var hr = el('tr', {}, [el('th', { scope: 'col', class: 'fin-name', text: sec.key === 'ratios' ? 'Ratio' : 'Line item' })]);
    idx.forEach(function (i) { hr.appendChild(el('th', { scope: 'col', class: 'n', text: st.fiscal_years[i] })); });
    t.appendChild(el('thead', {}, [hr]));
    var tb = el('tbody'), predCiks = {};
    sec.rows.forEach(function (r) {
      var name = el('th', { scope: 'row', class: 'fin-name' }, [r.label]);
      if (r.derived) name.appendChild(el('span', { class: 'tag', title: (r.formula || 'Derived') + '. Computed here from two reported figures of the same fiscal year.', text: 'derived' }));
      if (r.currency && Object.keys(currencies).length > 1) name.appendChild(el('span', { class: 'tag', text: r.currency }));
      var tr = el('tr', {}, [name]);
      idx.forEach(function (i) {
        var c = r.cells[i], v = c ? fmt(c.value, r.unit) : null;
        if (!c || v == null) { tr.appendChild(el('td', { class: 'n na', text: 'not reported' })); return; }
        var title = r.derived
          ? (r.formula || '') + (c.inputs ? ': ' + c.inputs.map(function (x) { return x.metric.replace(/_/g, ' ') + ' ' + P.money(x.value) + ' (' + x.accession_number + ')'; }).join(', ') : '')
          : (c.form_type || '') + ' filed ' + P.date(c.filed_date) + DOT + 'accession ' + (c.accession_number || '') + DOT + 'period ended ' + P.date(c.period_end);
        var link = c.source_url || (c.inputs && c.inputs[0] && c.inputs[0].source_url);
        if (c.predecessor) { title = (c.registrant_label || 'Reported by predecessor registrant (CIK ' + c.registrant_cik + ')') + DOT + title; predCiks[c.registrant_cik] = 1; }
        var kids = [srcLink(v, link, title)];
        if (c.quality_status && c.quality_status !== 'ok') kids.push(el('span', { class: 'tag', title: 'Quality: ' + c.quality_status.replace(/_/g, ' ') + '. Check the filing before relying on it.', text: c.quality_status === 'ambiguous_mapping' ? 'ambiguous' : c.quality_status.replace(/_/g, ' ') }));
        if (c.derived && !r.derived) kids.push(el('span', { class: 'tag', text: 'derived' }));
        tr.appendChild(el('td', { class: 'n' + (c.predecessor ? ' pred' : '') }, kids));
      });
      tb.appendChild(tr);
    });
    t.appendChild(tb);
    var pc = Object.keys(predCiks);
    box.replaceChildren(t);
    if (tab === 'income') { var dh = el('section', { class: 'dv', 'aria-label': 'Dividends' }); box.appendChild(dh); dv().then(function (D) { return D.load(P.cik, { asOf: d.as_of }).then(function (r) { if (!dh.isConnected) return; D.block(dh, r, { cols: idx.map(function (i) { return st.fiscal_years[i]; }), basis: 'as_reported', period: 'annual', newestFirst: narrow.matches }); anchor(dh); }); }).catch(function () {}); }
    // K-05d: a year the successor reports keeps its own figures only; a figure it left out is blank, and the note says
    // where the predecessor's as-filed figure is (the API's words, its name linking its page)
    var gaps = sec.gap_notes || [];
    if (gaps.length) t.after(el('ul', { class: 'gap-notes' }, gaps.map(function (g) {
      var t = g.text || '', at = g.predecessor_name ? t.indexOf(g.predecessor_name) : -1, cik = parseInt(g.predecessor_cik, 10);
      return el('li', {}, at < 0 || !cik ? [t] : [t.slice(0, at), el('a', { href: '/companies/' + cik, text: g.predecessor_name }), t.slice(at + g.predecessor_name.length)]);
    })));
    if (pc.length) {
      var who = (d.company.predecessors || []).filter(function (p) { return pc.indexOf(String(p.cik)) > -1 || pc.indexOf(String(parseInt(p.cik, 10))) > -1; })[0];
      box.appendChild(el('p', { class: 'pred-note' }, [el('span', { class: 'pred-swatch', 'aria-hidden': 'true' }), 'Shaded figures were reported by the predecessor registrant' + (who ? ', ' + P.orgName(who.display_name || who.name) : '') + ' (CIK ' + pc.join(', ') + '), each linked to its own filing.']));
    }
  }
  narrow.addEventListener && narrow.addEventListener('change', function () { if (data) statements(data); });

  /* ---- events timeline ---- */
  function events(d) {
    var list = d.events || [], box = $('event-list'), chips = $('event-chips');
    $('events').hidden = !list.length;
    if (!list.length) return;
    var types = []; list.forEach(function (e) { if (types.indexOf(e.short_label) < 0) types.push(e.short_label); });
    chips.textContent = '';
    ['all'].concat(types).forEach(function (t) {
      var b = el('button', { type: 'button', 'aria-pressed': String(eventFilter === t), text: t === 'all' ? 'All' : t });
      b.addEventListener('click', function () { eventFilter = t; events(d); });
      chips.appendChild(b);
    });
    box.textContent = '';
    var shown = list.filter(function (e) { return eventFilter === 'all' || e.short_label === eventFilter; });
    var more = $('event-more');
    more.hidden = eventsAll || shown.length <= 8;
    more.textContent = 'Show all ' + shown.length + ' events';
    more.onclick = function () { eventsAll = true; events(d); };
    shown.slice(0, eventsAll ? shown.length : 8).forEach(function (e) {
      box.appendChild(el('li', {}, [
        el('time', { datetime: e.date, text: P.date(e.date) }),
        el('span', { class: 'ev-what' }, [el('b', { text: e.short_label }), el('span', { class: 'muted' }, [e.label].concat(
          // an auditor change in the annual report links the 8-K item 4.01 that announced it, as one event
          e.linked_event && e.linked_event.source_url ? ['. Announced in ', srcLink('an 8-K (item 4.01) on ' + P.date(e.linked_event.filing_date), e.linked_event.source_url, 'Opens the filing on sec.gov'), '.'] : []))]),
        srcLink(e.form_type, e.filing_url, 'Opens the filing on sec.gov')
      ]));
    });
  }

  /* ---- filings with filters ---- */
  function filings(d) {
    var chips = $('filing-chips'), t = $('filings');
    chips.textContent = '';
    Object.keys(GROUPS).forEach(function (k) {
      var n = d.filings.filter(function (f) { return GROUPS[k].test(f.form_type); }).length;
      var b = el('button', { type: 'button', 'aria-pressed': String(filingFilter === k), text: GROUPS[k].label + ' ' + n });
      b.addEventListener('click', function () { filingFilter = k; filings(d); });
      chips.appendChild(b);
    });
    var rows = d.filings.filter(function (f) { return GROUPS[filingFilter].test(f.form_type); }).slice(0, 12);
    var tb = el('tbody');
    rows.forEach(function (f) {
      var about = f.items && f.items.length ? 'Items ' + f.items.map(function (i) { return i.label || i.code; }).join(', ') : (f.report_date ? 'period ' + P.date(f.report_date) : '');
      tb.appendChild(el('tr', {}, [
        el('td', { class: 'nw', text: P.date(f.filing_date) }),
        el('td', {}, [srcLink(f.form_type, f.source_url, 'Opens the filing'), el('span', { class: 'muted', text: f.form_label ? DOT + f.form_label : (FORMS[f.form_type] ? DOT + FORMS[f.form_type] : '') })]),
        el('td', { class: 'muted', text: about })
      ]));
    });
    if (!rows.length) tb.appendChild(el('tr', {}, [el('td', { colspan: '3', class: 'muted', text: 'None among the latest filings loaded.' })]));
    t.replaceChildren(el('thead', {}, [el('tr', {}, [el('th', { scope: 'col', text: 'Filed' }), el('th', { scope: 'col', text: 'Form' }), el('th', { scope: 'col', text: 'About' })])]), tb);
  }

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
        // P0-6: only "not found" or "not public" says so; a limit or a failure says what happened and offers a retry
        var gone = e.status === 404 || e.status === 403;
        st.appendChild(el('h1', { class: 'state-title', text: gone ? 'This company is not on the public pages' : e.status === 429 ? 'Too many requests this minute' : 'This page could not load its figures' }));
        if (gone) st.appendChild(el('p', {}, ['Public pages cover the showcase companies. With a free key, the ', el('a', { href: '/app/?c=' + parseInt(P.cik, 10), text: 'Explorer' }), ' and the ', el('a', { href: '/docs/', text: 'API' }), ' cover every company that files with the SEC.']));
        else { var again = el('button', { type: 'button', class: 'btn small', text: 'Try again' }); again.addEventListener('click', function () { loadAt(asOf); }); st.appendChild(el('p', {}, [e.status === 429 ? 'Wait a moment, then try again. ' : 'The service did not answer just now. ', again])); }
        return;
      }
      $('asof-error').textContent = e.message;
    }).then(function () { $('page').classList.remove('is-loading'); });
  }
  $('asof-form').addEventListener('submit', function (e) { e.preventDefault(); loadAt($('asof').value || null); });
  $('asof-latest').addEventListener('click', function () { $('asof').value = ''; loadAt(null); });

  function render(d) {
    P.cur = (d.company && d.company.reporting_currency) || 'USD';
    header(d); story(d); keystats(d); value(d); statements(d); history(d); events(d); filings(d); renderLower(d); funds(d);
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
  $('print-btn').onclick = function () { print(); }; $('brief-btn').onclick = brief;
  function head() { $('print-head').textContent = 'As filed, from SEC EDGAR. Printed ' + P.date(new Date().toLocaleDateString('en-CA')) + ' from ' + location.origin + '/companies/' + P.cik + (data && data.as_of ? ', as of ' + P.date(data.as_of) : '') + '.';
    [].forEach.call(document.querySelectorAll('td a[title], a.ks-v[title]'), pf); }
  addEventListener('beforeprint', head);
  var NOTE = { '#print': ['Print this page for the report.', 'Print', function () { print(); }], '#brief': ['One HTML file: the key figures and latest events, each linked to its filing.', 'Download brief', brief] };
  function note() { var n = NOTE[location.hash], h = $('co-note'), b; h.hidden = !n; if (n) { b = el('button', { type: 'button', class: 'btn primary', text: n[1] }); b.onclick = n[2]; h.replaceChildren(n[0], b); } }
  addEventListener('hashchange', note);

  var first = new URLSearchParams(location.search).get('as_of');
  loadAt(/^\d{4}-\d{2}-\d{2}$/.test(first || '') ? first : null).then(function () { if (data) { P.openFromHash(data); head(); note(); } });
})();
