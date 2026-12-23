/* Explorer workspace (plan-explorer-chat X-01, X-10, X-11): one company on one screen, every number a
   door to its filing, the whole view in the URL, a ⌘K palette. Works without a key for the showcase
   companies (the public overview, which never fetches from the SEC); a key opens any company.
   Text goes in through textContent only; links are sec.gov/Archives filings or our own pages. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var actLink = location.hash === '#activists', ftdLink = location.hash === '#ftd'; // the URL sync drops the hash before the section draws: remembered here, used once
  // P-01b: a shared link's price (#price=, never the query string) belongs to the company it was opened with
  var priceHash = /^#price=/.test(location.hash) ? location.hash : '', priceCik = new URLSearchParams(location.search).get('c');
  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k]; if (v == null || v === false) return;
      if (k === 'text') n.textContent = v; else if (k === 'on') Object.keys(v).forEach(function (e) { n.addEventListener(e, v[e]); }); else n.setAttribute(k, v);
    });
    (kids || []).forEach(function (c) { if (c != null && c !== '') n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  }
  // the company's seal (brand, /shell/seal.js): decorative, seeded by the CIK; nothing when the script is missing
  function seal(cik) { return window.prvSeal ? el('span', { class: 'ws-seal' }, [window.prvSeal(cik)]) : null; }
  var NS = 'http://www.w3.org/2000/svg';
  function sv(tag, attrs, text) { var n = document.createElementNS(NS, tag); Object.keys(attrs || {}).forEach(function (k) { if (attrs[k] != null) n.setAttribute(k, attrs[k]); }); if (text != null) n.textContent = text; return n; }
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  // S-05: a fiscal column's header says what it covers and how the company names it (label_basis on statements)
  function colLabel(c) { return String(c.period_label || c.key || '').replace(/\d{4}-\d{2}-\d{2}/, function (d) { return day(d); }); }
  function fyTip(c, basis) {
    if (c.transition) return colLabel(c) + (/\bQ\d/.test(c.period_label || '') ? ', a quarter of the transition period after a year-end change' : '') + (c.transition_form ? ', reported on Form ' + c.transition_form : '') + (/\bQ\d/.test(c.period_label || '') ? '.' : '. A part year: no year-on-year change.');
    var l = c.period_label || c.key || '', q = /^Q\d/.test(l); if (!c.period_end) return '';
    return l + ': the ' + (q ? 'quarter' : 'year') + ' ended ' + day(c.period_end) + (!/FY\d{4}/.test(l) || !basis ? '.' : /10-K/.test(basis) ? ', named as in the company\u2019s 10-K.' : q ? ', named by the year its fiscal year ends in.' : ', named by the year it ends in.');
  }
  function day(iso) { var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ''); return m ? +m[3] + ' ' + MON[+m[2] - 1] + ' ' + m[1] : '—'; }
  var ARCHIVE = /^https:\/\/www\.sec\.gov\/Archives\//;
  function money(v, cur, d) {
    if (v == null) return '—';
    var a = Math.abs(v), p = (v < 0 ? '−' : '') + (!cur || cur === 'USD' ? '$' : cur + ' '); d = d == null ? 1 : d;
    if (a >= 1e12) return p + (a / 1e12).toFixed(d) + 'T'; if (a >= 1e9) return p + (a / 1e9).toFixed(d) + 'B';
    if (a >= 1e6) return p + (a / 1e6).toFixed(d) + 'M'; if (a >= 1e3) return p + (a / 1e3).toFixed(0) + 'K'; return p + a.toFixed(0);
  }
  function pct(v, sign) { if (v == null || !isFinite(v)) return '—'; var r = Math.abs(v).toFixed(1); return (r === '0.0' ? '' : sign && v > 0 ? '+' : v < 0 ? '−' : '') + r + '%'; }
  function count(v) { var a = Math.abs(v); return a >= 1e9 ? (v / 1e9).toFixed(2) + 'B' : a >= 1e6 ? (v / 1e6).toFixed(1) + 'M' : Number(v).toLocaleString('en-US'); }
  /* a value in its row's unit: currency codes as filed, never converted */
  function fmtv(v, unit, cur) {
    if (v == null) return '—';
    if (unit === '%') return pct(v); if (unit === 'x') return Number(v).toFixed(2) + '×'; if (unit === 'shares') return count(v);
    var ps = /^([A-Z]{3})\/shares$/.exec(unit || ''); if (ps) return (v < 0 ? '−' : '') + (ps[1] === 'USD' ? '$' : ps[1] + ' ') + Math.abs(v).toFixed(2);
    return money(v, /^[A-Z]{3}$/.test(unit || '') ? unit : cur);
  }

  var X = window.ProvenanceExplorer;
  var TABS = ['overview', 'statements', 'chart', 'timeline', 'calendar', 'ownership', 'people', 'segments', 'compare', 'filings', 'connections', 'freshness', 'facts'];
  var KEYED = { filings: 1, connections: 1, freshness: 1, facts: 1 };
  var SUBS = ['ownership', 'funds', 'above5', 'activists', 'insiders', 'plans', 'sales', 'ftd', 'changes', 'tree', 'subs', 'graph', 'dividends'];
  var S = { sub: null, fst: 'income', cmp: [], cik: null, d: null, tab: 'overview', m: ['revenue', 'operating_margin'], p: 'annual', scale: 'linear', mk: ['8k', 'officer', 'auditor'], st: 'income', show: 'values', as_of: null, asofNote: '' };

  /* ---- one state, one URL (X-10). Every parameter is validated; a key never goes in a URL. ---- */
  var METRIC = /^[a-z_]{2,40}$/;
  function readURL() {
    var q = new URLSearchParams(location.search), o = { fromURL: true };
    var c = q.get('c'); o.cik = c && /^\d{1,10}$/.test(c) ? String(parseInt(c, 10)) : null;
    var t = q.get('tab'); o.tab = TABS.indexOf(t) > -1 ? t : 'overview';
    var m = (q.get('m') || '').split(',').filter(function (x) { return METRIC.test(x); }).slice(0, 3); o.m = m.length ? m : ['revenue', 'operating_margin'];
    o.p = q.get('p') === 'quarterly' ? 'quarterly' : 'annual';
    o.scale = q.get('scale') === 'log' ? 'log' : 'linear';
    var mk = q.get('mk'); o.mk = mk == null ? ['8k', 'officer', 'auditor'] : mk.split(',').filter(function (x) { return ['8k', 'officer', 'auditor'].indexOf(x) > -1; });
    o.cmp = (q.get('cmp') || '').split(',').filter(function (x) { return /^\d{1,10}$/.test(x); }).map(function (x) { return String(parseInt(x, 10)); }).filter(function (x, i, a) { return x !== o.cik && a.indexOf(x) === i; }).slice(0, 4);
    o.st = ['income', 'balance', 'cash_flow', 'ratios'].indexOf(q.get('st')) > -1 ? q.get('st') : 'income';
    o.show = ['values', 'yoy', 'common'].indexOf(q.get('show')) > -1 ? q.get('show') : 'values';
    // the newer views' own states (polish: every state has a link): split basis, People section, calendar view,
    // What changed section and open item (and which 10-K), the Filings section, the tree shown in full
    o.adj = q.get('adj') === 'split' ? 'split' : 'filed';
    o.sec = ['officers', 'pay', 'plans', 'sales', 'letters', 'raises'].indexOf(q.get('sec')) > -1 ? q.get('sec') : null;
    o.cv = q.get('cv') === 'month' ? 'month' : 'list';
    o.cm = /^\d{4}-(0[1-9]|1[0-2])$/.test(q.get('cm') || '') ? q.get('cm') : null;
    o.ck = (q.get('ck') || '').split(',').filter(function (k) { return /^[a-z_]{3,30}$/.test(k); }).slice(0, 8);
    o.chs = q.get('chs') === 'mdna' ? 'mdna' : 'risk_factors';
    o.cho = /^\d{1,3}$/.test(q.get('cho') || '') ? +q.get('cho') : null;
    o.acc = /^\d{10}-\d{2}-\d{6}$/.test(q.get('acc') || '') ? q.get('acc') : null;
    o.ta = q.get('ta') === '1';
    // the section a sub-tab opens (owner and PM, 22 Dec); an old ownership link names it in the hash (#funds, #ftd)
    o.sub = SUBS.indexOf(q.get('sub')) > -1 ? q.get('sub') : null;
    var hs = (location.hash || '').slice(1); if (!o.sub && o.tab === 'ownership' && ['ownership', 'funds', 'above5', 'activists', 'insiders', 'ftd'].indexOf(hs) > -1) o.sub = hs;
    o.fst = ['income', 'balance', 'cash_flow', 'ratios'].indexOf(q.get('fst')) > -1 ? q.get('fst') : 'income';
    // the trading plans and Form 144 notices moved from People to Ownership > Insider trades: an old link goes there
    if (o.tab === 'people' && (o.sec === 'plans' || o.sec === 'sales')) { o.tab = 'ownership'; o.sub = o.sec; o.sec = null; }
    var a = q.get('as_of'); o.as_of = null; o.asofNote = '';
    if (a) { if (/^\d{4}-\d{2}-\d{2}$/.test(a) && !isNaN(Date.parse(a)) && a >= '1993-01-01' && a <= new Date().toISOString().slice(0, 10)) o.as_of = a; else o.asofNote = 'The date "' + a.slice(0, 20) + '" in the link isn’t a valid past date, so this shows the latest data.'; }
    return o;
  }
  function writeURL(push) {
    var q = query();
    if (priceHash && S.cik !== priceCik) priceHash = '';
    // the Company view's address carries no other view's name (#screener and the rest), so Back returns to that view
    var hash = /^#(screener|watchlists|alerts|console)$/.test(location.hash) && !$('explore').hidden ? '' : location.hash || '';
    var url = location.pathname + (q.toString() ? '?' + q.toString() : '') + (/^#price=/.test(hash) && !priceHash ? '' : hash);
    if (url === location.pathname + location.search + location.hash) return;
    try { history[push ? 'pushState' : 'replaceState']({ ws: 1 }, '', url); } catch (e) {}
  }
  // the company's own address, for a view switch back to it (owner and PM, 22 Dec: views keep the company)
  function ownURL() { var q = query(); return location.pathname + (q.toString() ? '?' + q.toString() : ''); }
  function query() {
    var q = new URLSearchParams();
    if (S.cik) q.set('c', S.cik);
    if (S.tab !== 'overview') q.set('tab', S.tab);
    if (S.tab === 'chart') { q.set('m', S.m.join(',')); if (S.scale === 'log') q.set('scale', 'log'); if (S.mk.join(',') !== '8k,officer,auditor') q.set('mk', S.mk.join(',')); }
    if (S.tab === 'compare' && S.cmp.length) q.set('cmp', S.cmp.join(','));
    if (S.tab === 'statements') { if (S.st !== 'income') q.set('st', S.st); if (S.show !== 'values') q.set('show', S.show); }
    if ((S.tab === 'chart' || S.tab === 'statements') && S.p === 'quarterly') q.set('p', 'quarterly');
    if (S.tab === 'statements' && S.adj === 'split') q.set('adj', 'split');
    if ((S.tab === 'people' || S.tab === 'filings') && S.sec) q.set('sec', S.sec);
    if (S.tab === 'calendar') { if (S.cv === 'month') q.set('cv', 'month'); if (S.cv === 'month' && S.cm) q.set('cm', S.cm); if (S.ck && S.ck.length) q.set('ck', S.ck.join(',')); }
    if (S.tab === 'filings') { if (S.acc) q.set('acc', S.acc); if (S.chs === 'mdna') q.set('chs', 'mdna'); if (S.cho) q.set('cho', String(S.cho)); }
    if (S.tab === 'connections' && S.ta) q.set('ta', '1');
    if (S.sub && ['ownership', 'filings', 'connections', 'statements'].indexOf(S.tab) > -1) q.set('sub', S.sub);
    if (S.tab === 'chart' && S.fst !== 'income') q.set('fst', S.fst);
    if (S.as_of) q.set('as_of', S.as_of);
    return q;
  }
  window.addEventListener('popstate', function () { apply(readURL(), false); });

  // a view inside a tab changed its own state: keep it in the address (replace, so Back leaves the tab)
  function keep(patch) { Object.assign(S, patch); writeURL(false); }
  function apply(o, push) {
    // a different company (from the palette or a link inside the page) starts its views fresh; a URL keeps them
    if (!o.fromURL && o.cik !== S.cik) Object.assign(o, { acc: null, cho: null, sec: null, sub: null, ta: false, ck: [], cm: null, chs: 'risk_factors' });
    delete o.fromURL;
    var reload = o.cik !== S.cik || o.as_of !== S.as_of;
    Object.assign(S, o);
    if (!S.cik) { showEmpty(); return; }
    if (reload) load(push); else { renderTab(); writeURL(push); }
  }

  /* ---- data: the keyed overview opens any company; without a key, the public showcase overview ---- */
  var seq = 0;
  function load(push) {
    var my = ++seq, cik = S.cik;
    $('explore').hidden = false; $('company').hidden = false; $('ws-empty').hidden = true;
    $('ws-head').replaceChildren(el('p', { class: 'muted', text: 'Loading CIK ' + cik + '…' }));
    // P1-20: the linked tab is current at once, and its own data (Statements) starts now, not after the overview
    showPanes(S.tab);
    if (S.tab === 'statements' && S.st !== 'ratios' && bulk[bulkKey()] === undefined) bulkFetch(bulkKey());
    var qs = S.as_of ? '?as_of=' + S.as_of : '';
    var keyed = X.hasKey();
    var path = (keyed ? '/v1/companies/' : '/v1/public/companies/') + cik + '/overview' + qs;
    X.raw(path).then(function (r) {
      if (my !== seq) return;
      if (r.status === 404 && keyed) return X.raw('/v1/public/companies/' + cik + '/overview' + qs).then(function (r2) { return done(r2); });
      return done(r);
    }).catch(function () { if (my === seq) $('ws-head').replaceChildren(el('p', { class: 'muted', text: 'Could not load this company. Check the connection and try again.' })); });
    function done(r) {
      if (my !== seq) return;
      if (!r.ok) {
        var msg = r.status === 404 ? (keyed ? 'No company with CIK ' + cik + ' in this deployment.' : 'Without a key the Explorer opens the showcase companies. Connect a key to open CIK ' + cik + '.') : r.status === 429 ? 'Too many requests just now. Try again in a minute.' : 'Could not load this company (HTTP ' + r.status + ').';
        $('ws-head').replaceChildren(el('p', { class: 'muted', text: msg })); showPanes(null); return;
      }
      S.d = r.body; renderHead(); renderTab(); writeURL(push); reveal(S.sub); // a link to a sub-tab's section lands on it
      recent({ cik: S.cik, name: r.body.company.display_name || r.body.company.legal_name });
      if (KEYED[S.tab] && X.legacy) X.legacy(cik, S.tab);
    }
  }

  /* ---- the provenance card (§2.2): every number is a door; the card itself is shared with chat ---- */
  function door(text, info, cls) { return window.ProvCard.door(text, info, cls); }
  function closeCard() { return window.ProvCard.close(); }
  window.ProvCard.configure({
    asOf: function () { return S.as_of; },
    actions: function (i, close) {
      return [el('a', { class: 'btn small', href: chatLink((i.label || '') + (i.fiscal_label ? ' ' + i.fiscal_label : '')), text: 'Ask about this' }),
        i.metric ? el('button', { type: 'button', class: 'btn small', text: 'Chart it', on: { click: function () { close(); S.m = [i.metric]; go('chart'); } } }) : null];
    }
  });

  function chatLink(q) {
    var p = new URLSearchParams(); p.set('q', q.trim()); if (S.cik) p.set('cik', S.cik); if (S.as_of) p.set('as_of', S.as_of);
    return '/chat/?' + p.toString();
  }
  function cellInfo(row, c, cur) { return Object.assign({ label: row.label, metric: row.metric, currency: cur, formula: row.formula }, c); }

  /* ---- header: the company, its currency, and (Overview only) its identity strip ---- */
  function renderHead() {
    var d = S.d, c = d.company, cur = c.reporting_currency || 'USD', id = d.identity || {};
    var tick = (c.tickers && c.tickers.length ? c.tickers : [c.ticker]).filter(Boolean).map(function (t, i) { return t + (c.exchanges && c.exchanges[i] ? ' · ' + c.exchanges[i] : ''); });
    // many listed classes (JPM's preferreds): the first two, then '+N more' with the rest on hover and focus
    var tickChips = tick.slice(0, tick.length > 3 ? 2 : 3).map(function (t) { return el('span', { class: 'chip', text: t }); });
    if (tick.length > 3) tickChips.push(el('span', { class: 'chip quiet', tabindex: '0', title: tick.slice(2).join(', '), 'aria-label': (tick.length - 2) + ' more listings: ' + tick.slice(2).join(', '), text: '+' + (tick.length - 2) + ' more' }));
    var chips = el('p', { class: 'ws-chips' }, tickChips.concat([
      el('span', { class: 'chip', title: 'Figures are in the currency the company reports in, never converted', text: cur }),
      fyEnds(d) ? el('span', { class: 'chip', text: 'FY ends ' + fyEnds(d) }) : null,
      c.filer_category ? el('span', { class: 'chip quiet', text: c.filer_category }) : null,
      S.as_of ? el('span', { class: 'chip asof', text: 'As known on ' + day(S.as_of) }) : null
    ]));
    var acts = el('div', { class: 'ws-acts' }, [
      el('a', { class: 'btn small', href: chatLink('Tell me about ' + (c.display_name || '')), text: 'Ask about ' + (c.ticker || 'this company') }),
      el('button', { type: 'button', class: 'btn small', text: '+ Watchlist', title: 'Add to your watchlist', on: { click: function () { X.need(['/app/calendar.js', '/app/watchlists.js']).then(function () { window.ProvenanceWatchlists.add(c.cik); }); } } }),
      el('button', { type: 'button', class: 'btn small', id: 'ws-compare', 'aria-pressed': String(S.tab === 'compare'), text: 'Compare', title: 'Compare with up to four other companies', on: { click: function () { go('compare'); } } }),
      el('span', { class: 'ws-ds' }, [el('button', { type: 'button', class: 'btn small', id: 'ws-status', 'aria-pressed': String(S.tab === 'freshness'), 'aria-expanded': 'false', 'aria-controls': 'ws-ds-pop', title: 'When the SEC accepted the latest filing, when we read it and when we last checked', on: { click: function (e) { dataStatus(e.currentTarget); } } }, ['Data status', lockMark('freshness')])]),
      el('a', { class: 'btn small', href: '/companies/' + parseInt(c.cik, 10) + (S.as_of ? '?as_of=' + S.as_of : ''), text: 'Company page' })
    ]);
    var strip = null;
    if (S.tab === 'overview') {
      var bits = [el('span', { text: 'CIK ' + c.cik })];
      var lei = id.lei || c.lei; if (lei) bits.push(el('span', { title: id.evidence || '', text: 'LEI ' + lei + (id.match_method === 'override' ? ' · checked by hand' : id.confidence === 'medium' ? ' · matched by name' : '') }));
      var inc = c.incorporation; if (inc && inc.code) bits.push(el('span', {}, ['Incorporated ' + (stateName(inc.code) || inc.code), inc.source_url && ARCHIVE.test(inc.source_url) ? el('a', { href: inc.source_url, target: '_blank', rel: 'noopener', text: ' · cover ↗' }) : '']));
      var au = d.auditor && d.auditor.current; if (au) bits.push(el('span', {}, ['Auditor ', au.latest_report && ARCHIVE.test(au.latest_report.source_url) ? el('a', { href: au.latest_report.source_url, target: '_blank', rel: 'noopener', text: au.name }) : au.name, au.since_basis === 'observed_change' && au.since ? ' since FY' + au.since : '']));
      if (c.sic_description) bits.push(el('span', { text: c.sic_description }));
      strip = el('p', { class: 'ws-ident', id: 'ws-ident' }, bits);
      parentBit(strip, S.cik);
    }
    var itog = strip ? el('button', { type: 'button', class: 'linkish ws-ident-t', 'aria-expanded': 'false', 'aria-controls': 'ws-ident', text: 'Identity: CIK, LEI, incorporation, auditor', on: { click: function () { var o = strip.classList.toggle('open'); itog.setAttribute('aria-expanded', String(o)); } } }) : null;
    $('ws-head').replaceChildren.apply($('ws-head'), [el('div', { class: 'ws-title' }, [seal(c.cik), el('h2', { text: c.display_name || (c.legal_name ? orgName(c.legal_name) : 'CIK ' + c.cik) }), chips, acts]), inactiveLine(c), itog, strip,
      S.asofNote ? el('p', { class: 'ws-note', role: 'status', text: S.asofNote }) : null].filter(Boolean));
    var ai = $('ws-asof'); if (ai) ai.value = S.as_of || ''; var ab = $('ws-asof-btn'); if (ab) ab.lastChild.textContent = S.as_of ? day(S.as_of) : 'latest';
    document.title = (c.display_name || 'Company') + (c.ticker ? ' (' + c.ticker + ')' : '') + ' · Explorer · Provenance';
  }
  /* Data status (owner and PM, 22 Dec): three plain lines under the header button, from the company's freshness
     record (a key reads it); "Full data status" opens the whole table. Esc or a click elsewhere closes it. */
  function ago(iso) { var t = Date.parse(iso); if (!isFinite(t)) return null; var m = Math.round((Date.now() - t) / 6e4); return m < 2 ? 'just now' : m < 90 ? m + ' minutes ago' : m < 36 * 60 ? Math.round(m / 60) + ' hours ago' : 'on ' + day(iso); }
  function span(sec) { if (sec == null || !isFinite(sec) || sec < 0) return null; var m = Math.round(sec / 60); return m < 1 ? 'within a minute' : m < 90 ? m + (m === 1 ? ' minute' : ' minutes') + ' later' : Math.round(m / 60) + ' hours later'; }
  function dataStatus(btn) {
    var old = $('ws-ds-pop'); if (old) { old.remove(); btn.setAttribute('aria-expanded', 'false'); return; }
    var cik = S.cik, pop = el('div', { class: 'ws-ds-pop', id: 'ws-ds-pop', role: 'dialog', 'aria-label': 'Data status', tabindex: '-1' }, [el('p', { class: 'muted small', text: 'Reading the data status…' })]);
    var full = el('button', { type: 'button', class: 'linkish', text: 'Full data status', on: { click: function () { close(); go('freshness'); } } });
    var close = function () { pop.remove(); btn.setAttribute('aria-expanded', 'false'); document.removeEventListener('keydown', esc, true); document.removeEventListener('click', out, true); btn.focus(); };
    var esc = function (e) { if (e.key === 'Escape') { e.preventDefault(); close(); } };
    var out = function (e) { if (!pop.contains(e.target) && e.target !== btn && !btn.contains(e.target)) close(); };
    btn.parentNode.appendChild(pop); btn.setAttribute('aria-expanded', 'true'); pop.focus();
    document.addEventListener('keydown', esc, true); setTimeout(function () { document.addEventListener('click', out, true); }, 0);
    if (!X.hasKey()) { pop.replaceChildren(el('p', { text: 'With a free key this says when the SEC accepted the company’s latest filing, how soon we read it, and when we last checked.' }), el('p', {}, [el('a', { href: '/account/', text: 'Create a free key' }), ' · ', full])); return; }
    X.raw('/v1/companies/' + cik + '/freshness').then(function (r) {
      if (!pop.isConnected || S.cik !== cik) return;
      var d = r.ok && r.body, lf = d && d.latest_filing, lines = [];
      if (!d) { pop.replaceChildren(el('p', { class: 'muted', text: 'The data status could not be read just now.' }), el('p', {}, [full])); return; }
      if (lf) {
        lines.push('The SEC accepted its latest filing, ' + (lf.form_type ? 'Form ' + lf.form_type : 'a filing') + ', ' + (ago(lf.accepted_at) || 'on ' + day(lf.filing_date)) + '.');
        var sp = span(lf.acceptance_to_detection_seconds); if (sp) lines.push('We read it ' + sp + '.');
      } else lines.push('No filing of this company has been read yet.');
      var lc = ago(d.last_successful_fetch_at); lines.push(lc ? 'We last checked the SEC for it ' + lc + '.' : 'We have not checked the SEC for it yet.');
      pop.replaceChildren.apply(pop, lines.map(function (t) { return el('p', { text: t }); }).concat([el('p', {}, [full])]));
    }).catch(function () { if (pop.isConnected) pop.replaceChildren(el('p', { class: 'muted', text: 'The data status could not be read just now.' }), el('p', {}, [full])); });
  }
  // D-01: no 10-K, 10-Q, 20-F or 40-F of its own in 18 months, said quietly (approved copy; as the company pages say it),
  // with its successor: K-05's reviewed one first, else the one its own filings name (D-01b succeeded_by), quote in the tooltip
  // the month the latest fiscal year actually ended, else the company record's (QA F-002: Algoma moved its year end)
  function fyEnds(d) {
    var M = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
    var ly = (d.years || []).filter(function (y) { return y.period_end; }).slice(-1)[0];
    return ly ? M[+ly.period_end.slice(5, 7) - 1] : (d.company || {}).fiscal_year_end_month || null;
  }
  function inactiveLine(c) {
    var lp = c.last_periodic_report, at = S.as_of;
    if (c.periodic_active !== false || (at && lp && (lp.filed_date > at || (Date.parse(at) - Date.parse(lp.filed_date)) / 864e5 <= 548))) return null;
    var k = c.successor, sb = c.succeeded_by, L = { acquired: 'Acquired by', merged: 'Merged into', succeeded: 'Succeeded by' }, s = null;
    if (k) s = { cik: k.cik, name: k.display_name || k.name, label: 'Succeeded by', quote: k.quote, form: (k.evidence || {}).form_type, url: k.quote_url || (k.evidence || {}).source_url };
    else if (sb && (sb.display_name || sb.name || sb.name_as_filed)) s = { cik: sb.cik, name: sb.display_name || sb.name || sb.name_as_filed, label: L[sb.kind] || 'Succeeded by', quote: sb.quote, form: sb.form, date: sb.filed_date, url: sb.document_url || sb.filing_url };
    var t = lp ? 'No periodic report since ' + lp.form + ' filed ' + day(lp.filed_date) : 'Files no periodic reports of its own (offerings only)';
    var kids = [el('a', { href: '/docs/flags/#' + (lp ? 'no-periodic' : 'offerings-only'), 'aria-label': t + ': what this means', text: t })]; // the mark explains itself
    if (s) {
      var why = (s.quote ? '“' + s.quote + '” ' : '') + [s.form, s.date && 'filed ' + day(s.date)].filter(Boolean).join(' '), sc = s.cik ? String(parseInt(s.cik, 10)) : null;
      kids.push(' · ' + s.label + ' ', sc ? el('a', { href: '/app/?c=' + sc, title: why, text: orgName(s.name), on: { click: function (e) { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); window.Workspace.open(sc); } } } }) : el('span', { title: why, text: orgName(s.name) }));
      if (ARCHIVE.test(s.url || '')) kids.push(' ', el('a', { href: s.url, target: '_blank', rel: 'noopener', title: why, text: (s.form || 'Filing') + ' ↗' }));
    }
    return el('p', { class: 'ws-inactive', id: 'ws-inactive' }, kids);
  }
  // X-21: the parent from the corporate tree (GLEIF Level 2), in the identity strip, once the endpoint exists
  var treeCache = {};
  function parentBit(strip, cik) {
    apiHas('/v1/companies/{cik}/corporate-tree').then(function (y) {
      if (!y) return;
      treeCache[cik] = treeCache[cik] || keyedOrDemo('/v1/companies/' + cik + '/corporate-tree?children_limit=1&subsidiaries_limit=1');
      treeCache[cik].then(function (r) {
        if (!r || !r.ok || S.cik !== cik || !strip.isConnected) { if (!r || !r.ok) delete treeCache[cik]; return; }
        var P = r.body.parents || {}, top = P.ultimate || P.direct, ex = (P.exceptions || [])[0];
        if (!r.body.entity || !r.body.entity.lei) return;
        var ck = top && top.cik ? String(parseInt(top.cik, 10)) : null;
        strip.appendChild(el('span', { title: 'GLEIF Level 2 relationship data' }, top ? ['Parent ', ck ? el('a', { href: '/app/?c=' + ck, text: top.name }) : top.name, ' (GLEIF)'] : [ex ? (function () { var w = window.ProvenanceRecords && window.ProvenanceRecords.exception ? window.ProvenanceRecords.exception(ex) : { head: 'Parent: ' + ex.reason, detail: '' }; return el('span', { title: w.detail, 'aria-label': w.head + '. ' + w.detail, text: w.head }); })() : 'No parent reported to GLEIF']));
      });
    });
  }
  var STATES = { DE: 'Delaware', CA: 'California', NY: 'New York', NV: 'Nevada', TX: 'Texas', MD: 'Maryland', PA: 'Pennsylvania', OH: 'Ohio', NJ: 'New Jersey', WA: 'Washington', MA: 'Massachusetts', FL: 'Florida', IL: 'Illinois', VA: 'Virginia', GA: 'Georgia', MN: 'Minnesota', NC: 'North Carolina', MI: 'Michigan', IN: 'Indiana', CO: 'Colorado', MO: 'Missouri', WI: 'Wisconsin', OR: 'Oregon', TN: 'Tennessee', AZ: 'Arizona', UT: 'Utah', CT: 'Connecticut', M0: 'Japan', '2M': 'Germany', F5: 'Taiwan', X0: 'United Kingdom', V8: 'Switzerland', P7: 'Netherlands', L2: 'Ireland', D0: 'Bermuda', E9: 'Cayman Islands', K3: 'Hong Kong', F4: 'China', I0: 'France', A6: 'Ontario, Canada' };
  function stateName(code) { return STATES[code] || null; }

  /* ---- tabs ---- */
  function go(tab, push) { if (TABS.indexOf(tab) < 0) return; if (tab !== S.tab) S.sub = null; S.tab = tab; renderHead(); renderTab(); writeURL(push !== false); if (KEYED[tab] && X.legacy) X.legacy(S.cik, tab); }
  function showPanes(tab) {
    TABS.forEach(function (t) { var p = $('pane-' + t); if (p) p.hidden = t !== tab; });
    tabBars();
  }

  /* ---- six tabs, each with its sub-tabs (owner and PM, 22 Dec: 13 tabs in four groups were not intuitive). They choose
     among the panes and their sections; every ?tab= link (and its st, sec, sub) still opens the same place. ---- */
  var TOP = [
    ['overview', 'Overview', null],
    ['financials', 'Financials', [['income', 'Income statement', { tab: 'statements', st: 'income' }], ['balance', 'Balance sheet', { tab: 'statements', st: 'balance' }],
      ['cash', 'Cash flow', { tab: 'statements', st: 'cash_flow' }], ['ratios', 'Ratios', { tab: 'statements', st: 'ratios' }], ['segments', 'Segments', { tab: 'segments' }],
      ['dividends', 'Dividends', { tab: 'statements', st: 'income', sub: 'dividends' }], ['facts', 'All facts (XBRL)', { tab: 'facts' }]]],
    ['ownership', 'Ownership', [['institutions', 'Institutions (13F)', { tab: 'ownership', sub: 'ownership' }], ['funds', 'Funds (N-PORT)', { tab: 'ownership', sub: 'funds' }],
      ['holders', '5% holders (13D/G)', { tab: 'ownership', sub: 'above5' }], ['activists', 'Activists', { tab: 'ownership', sub: 'activists' }],
      ['insiders', 'Insider trades', { tab: 'ownership', sub: 'insiders' }], ['ftd', 'Fails to deliver', { tab: 'ownership', sub: 'ftd' }]]],
    ['people', 'People', [['officers', 'Officers and directors', { tab: 'people', sec: 'officers' }], ['pay', 'Pay versus performance', { tab: 'people', sec: 'pay' }]]],
    ['filings', 'Filings', [['all', 'All filings', { tab: 'filings', sec: null }], ['timeline', 'Timeline', { tab: 'timeline' }], ['upcoming', 'Upcoming', { tab: 'calendar' }],
      ['changed', 'What changed (10-K)', { tab: 'filings', sec: null, sub: 'changes' }], ['letters', 'Comment letters', { tab: 'filings', sec: 'letters' }], ['raises', 'Private raises (Form D)', { tab: 'filings', sec: 'raises' }]]],
    ['structure', 'Structure', [['tree', 'Corporate tree', { tab: 'connections', sub: 'tree' }], ['subs', 'Subsidiaries', { tab: 'connections', sub: 'subs' }], ['graph', 'Graph', { tab: 'connections', sub: 'graph' }]]]
  ];
  var STKEY = { income: 'income', balance: 'balance', cash_flow: 'cash', ratios: 'ratios' };
  // where the reader is, as [top, sub]; Compare and Data status are header buttons, not tabs
  function where() {
    var t = S.tab, b = S.sub;
    if (t === 'statements') return ['financials', b === 'dividends' ? 'dividends' : STKEY[S.st] || 'income'];
    if (t === 'chart') return ['financials', STKEY[S.fst] || 'income'];
    if (t === 'segments' || t === 'facts') return ['financials', t];
    if (t === 'ownership') return ['ownership', { funds: 'funds', above5: 'holders', activists: 'activists', insiders: 'insiders', plans: 'insiders', sales: 'insiders', ftd: 'ftd' }[b] || 'institutions'];
    if (t === 'people') return S.sec === 'plans' || S.sec === 'sales' ? ['ownership', 'insiders'] : ['people', S.sec === 'pay' ? 'pay' : 'officers'];
    if (t === 'filings') return ['filings', S.sec === 'letters' ? 'letters' : S.sec === 'raises' ? 'raises' : b === 'changes' ? 'changed' : 'all'];
    if (t === 'timeline') return ['filings', 'timeline'];
    if (t === 'calendar') return ['filings', 'upcoming'];
    if (t === 'connections') return ['structure', { subs: 'subs', graph: 'graph' }[b] || 'tree']; // the tree heads the pane
    if (t === 'overview') return ['overview', null];
    return [null, null];
  }
  // a locked item says so: a small lock and "free key", and it still opens and shows what the key unlocks
  function lockMark(tab) {
    if (!KEYED[tab] || X.hasKey()) return null;
    var g = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); g.setAttribute('viewBox', '0 0 16 16'); g.setAttribute('aria-hidden', 'true'); g.setAttribute('class', 'tab-lock');
    var pth = document.createElementNS('http://www.w3.org/2000/svg', 'path'); pth.setAttribute('d', 'M4 7V5a4 4 0 0 1 8 0v2h1v8H3V7h1zm2 0h4V5a2 2 0 0 0-4 0v2z'); pth.setAttribute('fill', 'currentColor'); g.appendChild(pth);
    return el('span', { class: 'tab-key', title: 'Opens with a free key' }, [g, el('span', { text: 'free key' })]);
  }
  var calOK = false;
  function subGo(spec) {
    var o = Object.assign({}, spec), tab = o.tab; delete o.tab;
    if (tab === 'chart' || tab === 'statements' && 'st' in o) S.fst = o.st || S.fst;
    var sub = 'sub' in o ? o.sub : null; delete o.sub;
    // another section of the pane already drawn: no redraw, only the section brought up
    var same = tab === S.tab && Object.keys(o).every(function (k) { return S[k] === o[k]; });
    Object.assign(S, o); S.tab = tab; S.sub = sub;
    if (same) { tabBars(); writeURL(true); } else { renderHead(); renderTab(); writeURL(true); if (KEYED[tab] && X.legacy) X.legacy(S.cik, tab); }
    reveal(sub);
  }
  // a sub-tab that is a section of a pane brings it to the top once it has drawn (one scroll, never held)
  var revealT = 0;
  function reveal(sub) {
    clearTimeout(revealT); if (!sub) return;
    var find = function () {
      if (sub === 'changes') return $('chg-host'); if (sub === 'tree') return $('ct-host'); if (sub === 'graph') return document.querySelector('#pane-connections .g-controls');
      if (sub === 'subs') return [].filter.call(document.querySelectorAll('#ct-host h4.ct-k'), function (h) { return /^Subsidiaries/.test(h.textContent); })[0];
      if (sub === 'dividends') return document.querySelector('#pane-statements .dv .dv-h');
      return $(sub);
    };
    // once it is there and the page above it has stopped growing (its height the same for 300 ms; at most 5 s)
    var n = 0, h = -1, still = 0, tick = function () {
      var e = find(), H = document.documentElement.scrollHeight; still = H === h ? still + 1 : 0; h = H;
      if (e && !e.hidden && e.getClientRects().length && (still >= 2 || n >= 33)) { e.scrollIntoView({ block: 'start', behavior: 'instant' }); return; }
      if (++n < 34) revealT = setTimeout(tick, 150);
    };
    tick();
  }
  function tabBars() {
    var top = $('ws-top'), row = $('ws-sub'); if (!top || !row) return;
    var w = where(), cur = TOP.filter(function (x) { return x[0] === w[0]; })[0];
    var mk = function (host, items, sel, onPick, idp) {
      var btns = items.map(function (x) {
        var on = x[0] === sel, b = el('button', { type: 'button', class: 'tab', role: 'tab', id: idp + x[0], 'data-top': idp === 'wt-' ? x[0] : null, 'data-sub': idp === 'ws-' ? x[0] : null, 'aria-selected': String(on), 'aria-controls': 'pane-' + (x[2] ? (x[2].tab || x[2][0][2].tab) : 'overview'), tabindex: on ? '0' : '-1', on: { click: function () { onPick(x); } } }, [x[1]]);
        // the corporate tree and its subsidiaries open without a key; the graph needs one
        var lk = x[2] && x[2].tab && !(x[2].tab === 'connections' && x[2].sub !== 'graph') ? lockMark(x[2].tab) : null; if (lk) b.appendChild(lk);
        if (x[2] && x[2].tab === 'calendar' && !calOK) b.hidden = true;
        return b;
      });
      if (!btns.some(function (b) { return b.tabIndex === 0; }) && btns[0]) btns[0].tabIndex = 0;
      host.replaceChildren.apply(host, btns);
    };
    mk(top, TOP, w[0], function (x) { if (!x[2]) go('overview'); else { var first = x[0] === w[0] ? null : x[2][0]; if (first) subGo(first[2]); } }, 'wt-');
    row.hidden = !cur || !cur[2];
    row.setAttribute('aria-label', cur ? cur[1] + ' sections' : 'Sections');
    if (cur && cur[2]) mk(row, cur[2], w[1], function (x) { subGo(x[2]); }, 'ws-');
    // Financials: a table or a chart of the same statement (beside the tab row, not in it)
    var tc = $('ws-tc'); if (tc) tc.replaceChildren();
    if (tc && cur && cur[0] === 'financials' && STKEY[S.tab === 'chart' ? S.fst : S.st] && (S.tab === 'statements' || S.tab === 'chart') && S.sub !== 'dividends') {
      var CH = { income: ['revenue', 'net_income'], balance: ['total_assets', 'total_liabilities'], cash_flow: ['operating_cash_flow', 'capex'], ratios: ['operating_margin', 'net_margin'] };
      var asChart = S.tab === 'chart', stn = asChart ? S.fst : S.st;
      tc.appendChild(el('div', { class: 'seg-btns', role: 'group', 'aria-label': 'Show as' }, [['table', 'Table'], ['chart', 'Chart']].map(function (v) {
        return el('button', { type: 'button', 'aria-pressed': String((v[0] === 'chart') === asChart), text: v[1], on: { click: function () { if (v[0] === 'chart' && !asChart) subGo({ tab: 'chart', m: CH[stn] || S.m }); else if (v[0] === 'table' && asChart) subGo({ tab: 'statements', st: S.fst }); } } });
      })));
    }
    var cb = $('ws-compare'); if (cb) cb.setAttribute('aria-pressed', String(S.tab === 'compare'));
    var sb = $('ws-status'); if (sb) sb.setAttribute('aria-pressed', String(S.tab === 'freshness'));
  }
  // arrow keys move along a tab row, Home and End to its ends (the tabs follow focus)
  document.addEventListener('keydown', function (e) {
    var t = e.target; if (!t || !t.closest || !t.closest('#ws-top, #ws-sub') || t.getAttribute('role') !== 'tab') return;
    var list = [].filter.call(t.parentNode.querySelectorAll('[role="tab"]'), function (b) { return !b.hidden; }), i = list.indexOf(t), j = -1;
    if (e.key === 'ArrowRight') j = (i + 1) % list.length; else if (e.key === 'ArrowLeft') j = (i - 1 + list.length) % list.length; else if (e.key === 'Home') j = 0; else if (e.key === 'End') j = list.length - 1;
    if (j < 0) return; e.preventDefault(); var id = list[j].id; list[j].click(); var nb = $(id); if (nb) nb.focus();
  });
  function renderTab() {
    if (!S.d) return;
    showPanes(S.tab);
    var kn = $('pane-' + S.tab) && $('pane-' + S.tab).querySelector('.ws-keyneeded'); if (kn && X.hasKey()) kn.remove(); // a key was connected since
    if (KEYED[S.tab] && !X.hasKey()) { var p = $('pane-' + S.tab); if (S.tab === 'filings') publicFilings(p); else keyNeeded(p); if (S.tab === 'filings') changesSection(); if (S.tab === 'connections') treeSection(); return; }
    if (S.tab === 'filings') changesSection(); if (S.tab === 'connections') treeSection();
    if (S.tab === 'overview') overview(); else if (S.tab === 'chart') chartTab(); else if (S.tab === 'statements') statementsTab(); else if (S.tab === 'timeline') timelineTab(); else if (S.tab === 'calendar') calendarTab(); else if (S.tab === 'people') peopleTab(); else if (S.tab === 'ownership') ownershipTab(); else if (S.tab === 'segments') segmentsTab(); else if (S.tab === 'compare') compareTab();
  }
  // dividends (Q-04): a shared module, loaded only when a view shows them
  // a lazy script, loaded once: lz('/app/x.js', 'globalName') resolves with window[globalName]
  var lzP = {}; function lz(src, g) { return lzP[src] || (lzP[src] = new Promise(function (ok, no) { if (window[g]) return ok(window[g]); var sc = document.createElement('script'); sc.src = src; sc.onload = function () { window[g] ? ok(window[g]) : no(); }; sc.onerror = function () { delete lzP[src]; no(); }; document.head.appendChild(sc); })); }
  var acP; function ac() { return acP || (acP = new Promise(function (ok, no) { if (window.prvActivists) return ok(window.prvActivists); var sc = document.createElement('script'); sc.src = '/app/activists.js'; sc.onload = function () { window.prvActivists ? ok(window.prvActivists) : no(); }; sc.onerror = function () { acP = null; no(); }; document.head.appendChild(sc); })); }
  var dvP; function dv() { return dvP || (dvP = new Promise(function (ok, no) { if (window.prvDividends) return ok(window.prvDividends); var sc = document.createElement('script'); sc.src = '/app/dividends.js'; sc.onload = function () { window.prvDividends ? ok(window.prvDividends) : no(); }; sc.onerror = function () { dvP = null; no(); }; document.head.appendChild(sc); })); }
  // P1-22: signed out, Filings lists the overview's latest filings (each on sec.gov/Archives) instead of an empty keyed
  // table; the keyed table, its filters and Load more stay for a key
  function publicFilings(p) {
    if (!p) return; var fs = (S.d && S.d.filings) || [], box = p.querySelector('.pub-filings') || el('section', { class: 'pub-filings', 'aria-labelledby': 'pubf-h' });
    [p.querySelector('.controls'), $('filings-table') && $('filings-table').closest('.table-wrap'), $('fl-more') && $('fl-more').parentNode].forEach(function (n) { if (n) n.hidden = true; });
    var arc = function (f) { return /^https:\/\/www\.sec\.gov\/Archives\//.test(f.source_url || '') ? el('a', { href: f.source_url, target: '_blank', rel: 'noopener', text: f.accession_number + ' ↗' }) : f.accession_number; };
    box.replaceChildren(el('h3', { id: 'pubf-h', text: 'Latest filings' }), fs.length ? el('div', { class: 'tw' }, [el('table', { class: 'ov-table' }, [el('thead', {}, [el('tr', {}, ['Filed', 'Form', 'Filing'].map(function (h) { return el('th', { scope: 'col', text: h }); }))]),
      el('tbody', {}, fs.map(function (f) { return el('tr', {}, [el('td', { class: 'nw', text: day(f.filing_date) }), el('td', { text: f.form_label || f.form_type }), el('td', {}, [arc(f)])]); }))])]) : el('p', { class: 'muted', text: 'No filings in the overview.' }),
      el('p', { class: 'muted small' }, ['The ' + fs.length + ' most recent. A free key lists every filing, filtered by form and date; connect it above.']));
    if (!box.parentNode) p.prepend(box);
  }
  function keyNeeded(p) {
    if (!p) return; var n = p.querySelector('.ws-keyneeded');
    if (!n) p.prepend(el('p', { class: 'ws-keyneeded muted', text: 'This tab reads the keyed API. Connect a free key above to use it.' }));
  }

  /* ---- series: ten fiscal years from years[], statement rows for the rest ---- */
  function statementRows() { var out = {}; ((S.d.statements || {}).sections || []).forEach(function (s) { s.rows.forEach(function (r) { out[r.metric] = r; }); }); return out; }
  var YEARLY = { revenue: 'Revenue', operating_income: 'Operating income', net_income: 'Net income', operating_cash_flow: 'Operating cash flow', total_assets: 'Total assets', operating_margin: 'Operating margin' };
  function series(metric) {
    var d = S.d, cur = (d.company || {}).reporting_currency || 'USD', rows = statementRows();
    if (YEARLY[metric]) {
      var key = metric === 'operating_margin' ? 'operating_margin_pct' : metric;
      var pts = (d.years || []).filter(function (y) { return y[key] != null; }).map(function (y) {
        var src = y.sources && y.sources[metric === 'operating_margin' ? 'operating_income' : metric], pv = y.provenance && y.provenance[metric === 'operating_margin' ? 'operating_income' : metric];
        var info = { label: YEARLY[metric], metric: metric, fiscal_label: y.fiscal_label, period_end: y.period_end, currency: cur, source_url: src, predecessor: y.predecessor, registrant_cik: y.registrant_cik };
        if (pv) Object.assign(info, { accession_number: pv.accession_number, source_tag: pv.source_tag, mapping_version: pv.mapping_version, quality_status: pv.quality_status });
        if (metric === 'operating_margin') { info.derived = true; info.formula = 'operating income ÷ revenue'; info.source_tag = null; }
        var srow = rows[metric] && rows[metric].cells.filter(function (c) { return c && c.fiscal_label === y.fiscal_label; })[0];
        if (srow) Object.assign(info, { form_type: srow.form_type, filed_date: srow.filed_date, accession_number: srow.accession_number, quality_status: srow.quality_status, source_tag: srow.source_tag, mapping_version: srow.mapping_version, inputs: srow.inputs });
        return { x: y.fiscal_label, v: y[key], info: info };
      });
      if (pts.length) return { metric: metric, label: YEARLY[metric], unit: metric === 'operating_margin' ? '%' : cur, pts: pts };
    }
    var r = rows[metric]; if (!r) return null;
    var fy = (d.statements || {}).fiscal_years || [];
    return { metric: metric, label: r.label, unit: r.unit === '%' || /margin|return_on/.test(metric) ? '%' : r.unit, pts: r.cells.map(function (c, i) { return c && c.value != null ? { x: fy[i], v: c.value, info: cellInfo(r, c, cur) } : null; }).filter(Boolean) };
  }

  /* ---- X-01 Overview ---- */
  var KEYS = [['revenue', 'Revenue'], ['gross_profit', 'Gross profit'], ['operating_income', 'Operating income'], ['net_income', 'Net income'], ['eps_diluted', 'EPS, diluted'], ['operating_cash_flow', 'Operating cash flow'], ['free_cash_flow', 'Free cash flow'], ['cash_and_equivalents', 'Cash and equivalents'], ['total_assets', 'Total assets'], ['long_term_debt', 'Long-term debt'], ['stockholders_equity', 'Stockholders’ equity'], ['capex', 'Capital expenditure'], ['shares_diluted_weighted', 'Diluted shares'], ['return_on_equity', 'Return on equity']];
  var OPTIONAL = { capex: 1, shares_diluted_weighted: 1 }; // shown only when the company reports them
  var MARGIN = { gross_profit: 1, operating_income: 1, net_income: 1, operating_cash_flow: 1, free_cash_flow: 1 };
  // green and red only where more is plainly more (flows); balance-sheet lines and ratios stay neutral
  var FLOW = { revenue: 1, gross_profit: 1, operating_income: 1, net_income: 1, eps_diluted: 1, operating_cash_flow: 1, free_cash_flow: 1 };
  function tone(metric, v) { return v == null || !FLOW[metric] || Math.abs(v) < 0.05 ? 'muted' : v > 0 ? 'up' : 'down'; }
  function growth(a, b) { return a != null && b != null && b > 0 && a >= 0 ? 100 * (a - b) / b : null; }
  /* growth over fiscal years, from the periods' own end dates (QA F-002, 22 Dec: years were counted as columns, so a
     missing year made the rate too steep). One rule for Overview and Compare: the span is (end - start) in days /
     365.25 and is shown with the rate; no rate when either end is missing, not positive or not "ok". */
  var OKQ = function (q) { return !q || q === 'ok'; };
  function yearsBetween(a, b) { var t = Date.parse(b) - Date.parse(a); return isFinite(t) ? t / 864e5 / 365.25 : null; }
  function cagrOf(v0, end0, q0, v1, end1, q1) {
    var y = yearsBetween(end0, end1);
    if (!(v0 > 0) || !(v1 > 0) || !OKQ(q0) || !OKQ(q1) || y == null || y < 0.75) return null;
    return { pct: 100 * (Math.pow(v1 / v0, 1 / y) - 1), years: y };
  }
  function spanText(y) { var r = Math.round(y * 10) / 10; return (Math.abs(r - Math.round(r)) < 0.05 ? String(Math.round(r)) : r.toFixed(1)) + 'y'; }
  // year on year only between two fiscal years that follow each other (about twelve months apart, never 2023 to 2025)
  function yoyOf(v0, end0, v1, end1) { var y = yearsBetween(end0, end1); return y != null && y > 0.75 && y < 1.25 ? growth(v1, v0) : null; }
  // the API's own year-on-year for a key figure, when it gives one (null: it found no prior year to compare)
  function kfChange(d, metric) { var k = (d.key_figures || []).filter(function (x) { return x.metric === metric; })[0]; return k && 'change_pct' in k ? (k.change_pct == null ? null : Number(k.change_pct)) : undefined; }
  function overview() {
    var d = S.d, cur = (d.company || {}).reporting_currency || 'USD', rows = statementRows(), fy = (d.statements || {}).fiscal_years || [];
    var last = fy.length - 1, rev = rows.revenue;
    // TTM comes with each key figure (key_figures[].ttm), only when four consecutive quarters exist
    var ttm = {}; (d.key_figures || []).forEach(function (k) { if (k.ttm && k.ttm.value != null) ttm[k.metric] = Object.assign({}, k.ttm, { value: Number(k.ttm.value), fiscal_label: 'TTM to ' + day(k.ttm.period_end) }); });
    var hasTTM = KEYS.some(function (k) { return ttm[k[0]]; });
    var head = el('tr', {}, [el('th', { scope: 'col', text: 'Annual, as reported' }), el('th', { scope: 'col', class: 'n', text: fy[last] || 'Latest' }), hasTTM ? el('th', { scope: 'col', class: 'n c-ttm', title: 'Trailing twelve months, from quarterly filings', text: 'TTM' }) : null, el('th', { scope: 'col', class: 'n c-yoy', text: 'YoY' }), el('th', { scope: 'col', class: 'n c-cagr', text: (last > 0 ? last : '') + 'y CAGR' }), el('th', { scope: 'col', class: 'n c-mg', text: 'Margin' }), el('th', { scope: 'col', class: 'spark-h', text: 'Trend' })]);
    var body = KEYS.map(function (k) {
      var r = rows[k[0]];
      if (!r && OPTIONAL[k[0]]) return null;
      if (!r) return el('tr', { class: 'na' }, [el('th', { scope: 'row', text: k[1] }), el('td', { class: 'n muted', colspan: hasTTM ? '6' : '5', title: 'not reported', text: '— not reported' })]);
      var cells = r.cells, c = cells[last], p = cells[last - 1], f = cells.filter(function (x) { return x && x.value != null; })[0];
      var kc = kfChange(d, k[0]), yoy = kc !== undefined ? kc : c && p ? yoyOf(p.value, p.period_end, c.value, c.period_end) : null;
      var cg = c && f && f !== c ? cagrOf(f.value, f.period_end, f.quality_status, c.value, c.period_end, c.quality_status) : null, cagr = cg && cg.pct;
      var mg = MARGIN[k[0]] && c && rev && rev.cells[last] && rev.cells[last].value > 0 ? 100 * c.value / rev.cells[last].value : null;
      var unit = r.unit === '%' || /return_on/.test(k[0]) ? '%' : r.unit;
      var s = series(k[0]);
      return el('tr', {}, [
        el('th', { scope: 'row' }, [r.label || k[1], r.derived ? el('span', { class: 'tag', title: r.formula || 'Worked out here from reported figures', text: 'derived' }) : null]),
        el('td', { class: 'n strong' }, [c && c.value != null ? door(fmtv(c.value, unit, cur), cellInfo(r, c, cur)) : el('span', { class: 'muted', title: 'not reported', text: '—' })]),
        hasTTM ? (ttm[k[0]] && ttm[k[0]].value != null ? el('td', { class: 'n c-ttm' }, [door(fmtv(ttm[k[0]].value, unit, cur), Object.assign({ label: (r.label || k[1]) + ', TTM', metric: k[0], currency: cur }, ttm[k[0]]))]) : el('td', { class: 'n c-ttm muted', title: 'not reported', text: '—' })) : null,
        el('td', { class: 'n c-yoy ' + tone(k[0], unit === '%' ? null : yoy), text: unit === '%' ? '—' : pct(yoy, true) }),
        el('td', { class: 'n c-cagr muted', title: cg ? 'over ' + spanText(cg.years).replace('y', ' years') + ', ' + (f.fiscal_label || '') + ' to ' + (c.fiscal_label || '') : null, text: unit === '%' || !cg ? '—' : pct(cagr, true) + (Math.abs(cg.years - last) > 0.15 ? ' (' + spanText(cg.years) + ')' : '') }),
        el('td', { class: 'n c-mg muted', text: mg == null ? '' : pct(mg) }),
        el('td', { class: 'spark-c' }, [s ? spark(s.pts.map(function (x) { return x.v; })) : null])
      ]);
    });
    var ovDiv = el('p', { class: 'ov-div', hidden: 'hidden' }), ovCik = S.cik;
    dv().then(function (D) { return D.load(ovCik, { asOf: S.as_of }).then(function (r) { if (S.cik === ovCik) D.line(ovDiv, r); }); }).catch(function () {});
    // a 20-F or 40-F filed whose figures SEC's data feed does not carry yet (QA F-051): said, and the filing linked
    var gap = d.latest_annual_not_in_feed, gapP = gap && gap.period_end ? el('p', { class: 'ws-note ov-gap' }, ['The annual report for the year ended ' + day(gap.period_end) + (gap.filed_at ? ' was filed on ' + day(gap.filed_at) : ' was filed') + '; its figures are not yet in SEC’s data feed. ', ARCHIVE.test(gap.archives_url || '') ? el('a', { href: gap.archives_url, target: '_blank', rel: 'noopener', text: 'Form ' + (gap.form || 'annual report') + ' ↗' }) : null]) : null;
    var figs = el('section', { class: 'ov-figs', 'aria-labelledby': 'ov-figs-h' }, [
      el('h3', { id: 'ov-figs-h', text: 'Key figures' }), gapP,
      el('div', { class: 'tw' }, [el('table', { class: 'ov-table' }, [el('thead', {}, [head]), el('tbody', {}, body)])]),
      el('p', { class: 'muted small ov-foot', text: 'In ' + cur + ', as reported. Click any figure for its filing, tag and mapping. Growth only between positive years; green and red only on flows.' }),
      ovDiv
    ]);
    // P-01b: value it at the reader's price, from filed figures; nothing typed is sent
    var val = el('section', { class: 'ov-val val', hidden: 'hidden' }), vCik = S.cik;
    // loaded as the reader nears it (PM, 15 Dec: the Explorer's first load sent 7 demo-key requests); a #price= link,
    // or no IntersectionObserver, loads it at once. It holds its place meanwhile. It sits just below the first screen, and the What's new band above it fills after the
    // observer starts, so it loads on entering the screen, not before: any margin let it load on arrival
    var vGo = function () { val.classList.remove('ov-wait'); lz('/app/valuation.js', 'prvValuation').then(function (V) { return V.load(vCik, { asOf: S.as_of }).then(function (r) { if (S.cik === vCik && val.isConnected) V.mount(val, r, { cik: vCik, level: 'h3', asOf: S.as_of, hash: priceHash, name: (d.company || {}).display_name || orgName((d.company || {}).legal_name || '') }); }); }).catch(function () {}); };
    if (!window.IntersectionObserver || /^#price=/.test(priceHash || '')) vGo();
    else { val.hidden = false; val.classList.add('ov-wait'); var vIo = new IntersectionObserver(function (es) { if (es.some(function (e) { return e.isIntersecting; })) { vIo.disconnect(); vGo(); } }, { rootMargin: '0px' }); setTimeout(function () { if (val.isConnected) vIo.observe(val); }, 0); }
  // P2-16 (docs/contracts/form25.md): what a Form 25 removed, the filing's own words and the classes it names. Only
  // common stock (or depositary shares) speaks to the shares; any other class says the filing does not name them
  var CLASS = { common: 'common stock', preferred: 'preferred stock', depositary: 'depositary shares', debt: 'debt', warrants: 'warrants', rights: 'rights', units: 'units', fund: 'fund shares' };
  var WHY = { not_read: 'The filing is read the day after it is filed.', paper: 'A paper filing, with no document to read.', missing: 'The document is not in the SEC Archives.' };
  function removed(s) {
    if (!s) return null;
    var c = s.classes || [], names = c.map(function (k) { return CLASS[k] || k; });
    var t = s.description ? 'Removed: “' + s.description + '”' + (names.length ? ' (' + names.join(', ') + ')' : '') + (s.exchange ? ', from ' + s.exchange : '') + '.' : WHY[s.reason] || 'The filing does not describe the security.';
    return c.length && c.indexOf('common') < 0 && c.indexOf('depositary') < 0 ? t + ' This filing does not name the common stock.' : t;
  }
    // events: the API's own labels (a Form 25 says what it is), information, not signals
    var evs = (d.events || []).slice(0, 7);
    var events = el('section', { class: 'ov-ev', 'aria-labelledby': 'ov-ev-h' }, [
      el('div', { class: 'ov-h' }, [el('h3', { id: 'ov-ev-h', text: 'Latest events' }), el('button', { type: 'button', class: 'linkish', text: 'Timeline', on: { click: function () { go('timeline'); } } })]),
      evs.length ? el('ul', { class: 'ov-list' }, evs.map(function (e) { return el('li', {}, [el('time', { datetime: e.date, text: day(e.date) }), el('span', {}, [e.short_label || e.label, e.security ? el('span', { class: 'muted small ov-sec', text: ' · ' + removed(e.security) }) : null]), ARCHIVE.test(e.filing_url || '') ? el('a', { href: e.filing_url, target: '_blank', rel: 'noopener', title: e.label, text: e.form_type + ' ↗' }) : null]); })) : el('p', { class: 'muted', text: 'No events in the filings loaded.' }),
      el('p', { class: 'muted small ov-foot', text: 'Information, not signals. Not investment advice.' })
    ]);
    // ownership summary
    var o = d.ownership, own;
    if (o && o.listed === false) own = [el('p', { class: 'muted', text: 'No listed common stock, so no 13F holders.' })];
    else if (o) {
      var adr = (o.classes || []).some(function (x) { return x.held_as === 'adr'; }), f2 = o.flows || {};
      own = [el('p', { class: 'ov-big' }, [o.institutional_pct != null ? door(pct(o.institutional_pct), { label: 'held by institutions (13F)', derived: true, formula: o.institutional_pct_derived && o.institutional_pct_derived.formula }) : el('span', { text: adr ? 'No %' : 'No single %' }), ' institutional · ', el('b', { text: Number(o.holders_count).toLocaleString('en-US') }), ' holders' + (o.holders_count_change != null ? ' (' + (o.holders_count_change >= 0 ? '+' : '−') + Math.abs(o.holders_count_change) + ')' : ''), adr ? el('span', { class: 'tag', text: 'held as ADRs' }) : null]),
        el('ul', { class: 'ov-list' }, (o.top_holders || []).slice(0, 4).map(function (h) { return el('li', {}, [el('span', { text: orgName(h.name) }), el('span', { class: 'n', text: h.pct_of_outstanding != null ? pct(h.pct_of_outstanding) : money(h.value_usd, 'USD') }), ARCHIVE.test(h.filing_url || '') ? el('a', { href: h.filing_url, target: '_blank', rel: 'noopener', text: '13F ↗' }) : null]); })),
        el('p', { class: 'muted small', text: [f2.new, 'new', f2.added, 'added', f2.reduced, 'reduced', f2.exited, 'exited'].reduce(function (a, v, i) { return i % 2 ? a + ' ' + v + (i < 7 ? ' · ' : '') : a + Number(v || 0).toLocaleString('en-US'); }, '') })];
    } else own = [el('p', { class: 'muted', text: S.as_of ? '13F holdings show for the latest quarter only, not for a past date.' : 'No 13F holders matched yet.' })];
    var ownership = el('section', { class: 'ov-own', 'aria-labelledby': 'ov-own-h' }, [el('div', { class: 'ov-h' }, [el('h3', { id: 'ov-own-h', text: 'Ownership' + (o && o.quarter ? ' · 13F, ' + qname(o.quarter) : '') }), el('button', { type: 'button', class: 'linkish', text: 'Holders and insiders', on: { click: function () { go('ownership'); } } })])].concat(own));
    // the main chart: revenue bars and operating margin, ten years, with event markers
    var ch = el('section', { class: 'ov-chart', 'aria-labelledby': 'ov-ch-h' }, [el('div', { class: 'ov-h' }, [el('h3', { id: 'ov-ch-h', text: 'Revenue and operating margin' }), el('button', { type: 'button', class: 'linkish', text: 'Open in Chart', on: { click: function () { S.m = ['revenue', 'operating_margin']; go('chart'); } } })])]);
    var host = el('div', { class: 'chart-host' }); ch.appendChild(host);
    // segments mini
    var seg = el('section', { class: 'ov-seg', 'aria-labelledby': 'ov-seg-h' }, [el('h3', { id: 'ov-seg-h', text: 'Segments' })]);
    var K = d.segments && (d.segments.kinds || [])[0];
    if (K && K.metrics && K.metrics.revenue) {
      var per = K.periods[0], tot = (K.metrics.revenue.consolidated || {})[per];
      seg.firstChild.textContent = 'Segments · ' + ({ business: 'business', geographic: 'geography', product: 'products' }[K.kind] || K.kind) + ', revenue, year to ' + day(per).replace(/^\d+ /, '');
      seg.appendChild(el('ul', { class: 'seg-bars' }, (K.segments || []).slice(0, 6).map(function (g) {
        var v = ((g.values || {}).revenue || {})[per]; var w = tot > 0 && v != null ? Math.max(1, Math.min(100, 100 * v / tot)) : 0;
        var bar = el('span', { class: 'sb' }); bar.style.width = w + '%';
        return el('li', {}, [el('span', { class: 'sl', text: g.label }), el('span', { class: 'st' }, [bar]), el('span', { class: 'n', text: money(v, cur) })]);
      })));
      if (K.metrics.revenue.status && K.metrics.revenue.status[per] === 'unreconciled') seg.appendChild(el('p', { class: 'muted small', text: 'Unreconciled: these lines don’t add up to the total.' }));
    } else seg.appendChild(el('p', { class: 'muted', text: d.segments && d.segments.hidden_reason ? 'No segment breakdown to show for the latest report.' : 'No segments tagged in the latest annual report.' }));
    if (K) seg.appendChild(el('p', { class: 'ov-foot' }, [el('button', { type: 'button', class: 'linkish', text: 'All breakdowns and years', on: { click: function () { go('segments'); } } })]));
    // X-21: what's new from the newer data (calendar, What changed, insiders, pay), above the key figures
    var cikN = S.cik, nmN = (d.company || {}).display_name || orgName((d.company || {}).legal_name || 'This company');
    var band = window.ProvenanceNew ? window.ProvenanceNew.band({ cik: cikN, asOf: S.as_of || '', annualForm: ((d.history || {}).latest_annual_report || {}).form, keyed: X.hasKey(), has: apiHas, go: function (t) { if (S.cik !== cikN) return; if (t === 'filings') subGo({ tab: 'filings', sec: null, sub: 'changes' }); else if (t === 'insider-trades') subGo({ tab: 'ownership', sub: 'plans' }); else if (t === 'pay') subGo({ tab: 'people', sec: 'pay' }); else go(t); },
      why: window.ProvenancePeople && window.ProvenancePeople.why ? window.ProvenancePeople.why(d, nmN, true) : null,
      load: function (path) { return keyedOrDemo(path).then(function (r) { return S.cik === cikN ? r : null; }); } }) : null;
    $('pane-overview').replaceChildren.apply($('pane-overview'), [band, el('div', { class: 'ov-grid' }, [figs, events, ownership, val, ch, seg, peersSection(d)])].filter(Boolean));
    drawChart(host, { series: [series('revenue'), series('operating_margin')].filter(Boolean), kinds: ['bar', 'line'], height: 200, compact: true });
  }
  /* ---- X-19 peers: same industry and nearest in size (the API's rule, in its own words); tick up to four, one click into Compare ---- */
  var peerPick = {};
  function peerList(d) { return ((d && d.peers || {}).companies || []).filter(function (p) { return p && /^\d{1,10}$/.test(String(parseInt(p.cik, 10))); }).slice(0, 8); }
  function peerBasis(P) {
    var b = String(P.basis || '').trim();
    if (/\.$/.test(b)) return b; // a sentence from the API
    return 'Same industry' + (b ? ': ' + b : '') + ', nearest in latest annual revenue' + (P.currency ? ' among companies reporting in ' + P.currency : '') + '.';
  }
  function peersSection(d) {
    var list = peerList(d); if (!list.length) return null;
    var locked = function (p) { return !X.hasKey() && p.is_public_page === false; }; // without a key only the showcase companies open
    var pick = peerPick[S.cik] || (peerPick[S.cik] = list.filter(function (p) { return p.ranked !== false && !locked(p); }).slice(0, 4).map(function (p) { return String(parseInt(p.cik, 10)); }));
    var me = ((d.company || {}).display_name || orgName((d.company || {}).legal_name || 'this company')).replace(/\.$/, ''), boxes = [];
    var btn = el('button', { type: 'button', class: 'btn small primary', on: { click: function () { if (btn.dataset.key) { var k = document.querySelector('#key-form input, input[placeholder^="prv_live"]'); if (k) { k.scrollIntoView({ block: 'center' }); k.focus(); } return; } S.cmp = pick.slice(0, 4); go('compare'); } } });
    function sync() {
      var allLocked = !pick.length && list.every(locked);
      btn.textContent = pick.length ? 'Compare with ' + pick.length + (pick.length === 1 ? ' peer' : ' peers') : allLocked ? 'Connect a free key to compare' : 'Tick a peer to compare';
      btn.disabled = !pick.length && !allLocked; btn.dataset.key = allLocked ? '1' : '';
      boxes.forEach(function (b) { if (b.dataset.locked) return; b.disabled = !b.checked && pick.length >= 4; b.parentNode.title = b.disabled ? 'Compare shows ' + me + ' and up to four peers' : ''; });
    }
    var items = list.map(function (p) {
      var ck = String(parseInt(p.cik, 10)), nm = orgName(p.name || 'CIK ' + ck), cur = p.currency || 'USD';
      var box = el('input', { type: 'checkbox' }); box.checked = pick.indexOf(ck) > -1; boxes.push(box);
      if (locked(p)) { box.disabled = true; box.dataset.locked = '1'; }
      box.addEventListener('change', function () { var i = pick.indexOf(ck); if (box.checked && i < 0 && pick.length < 4) pick.push(ck); else if (!box.checked && i > -1) pick.splice(i, 1); sync(); });
      var rrb = p.revenue_reported_by, info = { label: nm + ', revenue', metric: 'revenue', currency: cur, value: p.latest_revenue, period_end: p.period_end, fiscal_label: p.fiscal_label, form_type: p.form_type, filed_date: p.filed_date, source_url: p.source_url, accession_number: p.accession_number, cik: ck };
      if (rrb) Object.assign(info, { predecessor: true, registrant_cik: rrb.cik, registrant_label: rrb.note || 'Reported by the predecessor registrant, ' + orgName(rrb.name || 'CIK ' + rrb.cik) }); // a successor sized by its predecessor's revenue
      return el('li', {}, [
        el('label', { class: 'pr-name' }, [box, el('span', { class: 'pr-n', text: nm }), p.ticker ? el('span', { class: 'muted small', text: p.ticker }) : null]),
        el('span', { class: 'n' }, [p.latest_revenue != null ? door(money(p.latest_revenue, cur), info) : el('span', { class: 'muted', title: 'not reported', text: '—' })]),
        el('span', { class: 'muted small pr-fy' + (locked(p) || p.ranked === false ? ' pr-note' : ''), text: locked(p) ? 'needs a free key' : p.ranked === false ? (p.note || 'not ranked by size') : (p.fiscal_label || '') }),
        el('a', { href: '/app/?c=' + ck, class: 'pr-open', title: 'Open ' + nm, 'aria-label': 'Open ' + nm + ' in the Explorer', text: '↗' })
      ]);
    });
    sync();
    return el('section', { class: 'ov-peers', 'aria-labelledby': 'ov-pr-h' }, [
      el('div', { class: 'ov-h' }, [el('h3', { id: 'ov-pr-h', text: 'Peers' }), btn]),
      el('p', { class: 'muted small', text: peerBasis(d.peers) }),
      el('ul', { class: 'pr-list' }, items),
      el('p', { class: 'muted small ov-foot', text: 'Tick up to four to compare with ' + me + '. Revenue is each company’s latest annual figure, in its own currency.' })
    ]);
  }
  var KEEP = { LLC: 1, LP: 1, LLP: 1, PLC: 1, NA: 1, AG: 1, SA: 1, SE: 1, NV: 1, FMR: 1, UBS: 1, BNY: 1, KPMG: 1, II: 1, III: 1, USA: 1, US: 1, ADS: 1, ADR: 1, HP: 1, AT: 1, IBM: 1, CVS: 1, UPS: 1, AMD: 1, GE: 1, CSX: 1, PNC: 1, TJX: 1, CME: 1, AES: 1, NRG: 1, ITT: 1 }, LOWER = { OF: 1, AND: 1, THE: 1, FOR: 1 };
  function orgName(n) {
    n = String(n || '').replace(/\s*\/[A-Za-z]{2,3}\/?\s*$/, '').trim();
    // mixed case as filed ("CVS HEALTH Corp"): tidy only the shouted words of four letters or more, keep short acronyms
    n = n.replace(/,(?=[A-Za-z])/g, ', '); // "Cencora,Inc."
    n = n.replace(/\bJpmorgan\b/g, 'JPMorgan'); // the API's display name, cased as a title
    if (n !== n.toUpperCase()) return n.replace(/\b(?:Mc)?[A-Z]{4,}\b/g, function (w) { return KEEP[w] ? w : /^Mc/.test(w) ? 'Mc' + w.charAt(2) + w.slice(3).toLowerCase() : w.charAt(0) + w.slice(1).toLowerCase(); });
    return n.split(/(\s+|[,.&()-])/).map(function (w, i) { return !/[A-Z]/.test(w) || KEEP[w] ? w : i && LOWER[w] ? w.toLowerCase() : w === 'JPMORGAN' ? 'JPMorgan' : w.charAt(0) + w.slice(1).toLowerCase(); }).join('');
  }
  function qname(iso) { var m = /^(\d{4})-(\d{2})/.exec(iso || ''); return m ? 'Q' + Math.ceil(+m[2] / 3) + ' ' + m[1] : iso; }
  function spark(vals) {
    vals = vals.filter(function (v) { return v != null; }); if (vals.length < 2) return null;
    var w = 84, h = 22, lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals), r = hi - lo || 1;
    var pts = vals.map(function (v, i) { return (i * (w - 4) / (vals.length - 1) + 2).toFixed(1) + ',' + (h - 3 - (v - lo) / r * (h - 6)).toFixed(1); });
    var s = sv('svg', { viewBox: '0 0 ' + w + ' ' + h, width: w, height: h, class: 'spark', 'aria-hidden': 'true' });
    s.appendChild(sv('polyline', { points: pts.join(' '), fill: 'none' })); s.appendChild(sv('circle', { cx: pts[pts.length - 1].split(',')[0], cy: pts[pts.length - 1].split(',')[1], r: 2 }));
    return s;
  }

  /* ---- X-11 chart: up to three series, bars or lines, a second axis for ratios, log, event markers ---- */
  var MK = { '8k': { label: '8-K items', test: function (e) { return /^8-K/.test(e.form_type || '') && !/officer|director/i.test(e.short_label || ''); } }, officer: { label: 'Officer changes', test: function (e) { return /officer|director|5\.02/i.test((e.short_label || '') + ' ' + (e.label || '')); } }, auditor: { label: 'Auditor changes', test: function (e) { return /auditor|4\.01/i.test((e.type || '') + ' ' + (e.label || '')); } } };
  function markers() {
    var d = S.d, out = [];
    (d.events || []).forEach(function (e) { S.mk.forEach(function (k) { if (MK[k].test(e)) out.push({ kind: k, date: e.date, label: e.short_label || e.label, url: e.filing_url, form: e.form_type }); }); });
    return out;
  }
  function drawChart(host, cfg) {
    var t0 = performance.now();
    var ser = cfg.series; host.textContent = '';
    if (!ser.length || !ser[0].pts.length) { host.appendChild(el('p', { class: 'muted', text: 'No reported values to chart.' })); return; }
    var xs = []; ser.forEach(function (s) { s.pts.forEach(function (p) { if (xs.indexOf(p.x) < 0) xs.push(p.x); }); }); xs.sort();
    var W = Math.max(320, host.clientWidth || 800), H = cfg.height || 360, narrow = W < 560;
    var padL = 56, padR = ser.some(function (s) { return s.unit === '%'; }) ? 48 : 12, padT = ser.some(function (s) { return s.unit === '%'; }) && ser.some(function (s) { return s.unit !== '%'; }) ? 30 : 14, padB = cfg.compact ? 24 : 46;
    var svg = sv('svg', { viewBox: '0 0 ' + W + ' ' + H, width: W, height: H, class: 'ws-chart' + (ser.length > 1 ? ' multi' : ''), role: 'img' }); // 2+ series take the categorical palette
    var left = ser.filter(function (s) { return s.unit !== '%'; }), right = ser.filter(function (s) { return s.unit === '%'; });
    var log = S.scale === 'log' && !cfg.compact;
    function scale(list) {
      var vals = []; list.forEach(function (s) { s.pts.forEach(function (p) { vals.push(p.v); }); });
      if (!vals.length) return null;
      var lo = Math.min(0, Math.min.apply(null, vals)), hi = Math.max(0, Math.max.apply(null, vals));
      if (log && lo >= 0) { var mn = Math.min.apply(null, vals.filter(function (v) { return v > 0; })); lo = Math.pow(10, Math.floor(Math.log10(mn || 1))); hi = Math.pow(10, Math.ceil(Math.log10(hi || 1))); return { lo: lo, hi: hi, log: true, y: function (v) { return padT + (H - padT - padB) * (1 - (Math.log10(Math.max(v, lo)) - Math.log10(lo)) / (Math.log10(hi) - Math.log10(lo) || 1)); } }; }
      var raw = (hi - lo || 1) / 4, mag = Math.pow(10, Math.floor(Math.log10(raw))), u = raw / mag, tick = mag * (u <= 1.2 ? 1 : u <= 2.5 ? 2 : u <= 6 ? 5 : 10);
      hi = Math.ceil(hi / tick) * tick; lo = Math.floor(lo / tick) * tick;
      return { lo: lo, hi: hi, tick: tick, y: function (v) { return padT + (H - padT - padB) * (hi - v) / (hi - lo || 1); } };
    }
    var L = scale(left), R = scale(right), cur = (S.d.company || {}).reporting_currency || 'USD';
    var step = (W - padL - padR) / xs.length, xOf = function (x) { return padL + xs.indexOf(x) * step + step / 2; };
    // faint gridlines from the left axis, labels on both
    [L, R].forEach(function (sc, side) {
      if (!sc) return;
      var ticks = []; if (sc.log) { for (var v = sc.lo; v <= sc.hi * 1.001; v *= 10) ticks.push(v); } else for (var t = sc.lo; t <= sc.hi + sc.tick / 2; t += sc.tick) ticks.push(Math.abs(t) < sc.tick / 2 ? 0 : t);
      ticks.forEach(function (v) {
        var y = sc.y(v);
        if (!side) svg.appendChild(sv('line', { x1: padL, x2: W - padR, y1: y, y2: y, class: v === 0 ? 'zero' : 'grid' }));
        svg.appendChild(sv('text', { x: side ? W - padR + 6 : padL - 6, y: y + 4, 'text-anchor': side ? 'start' : 'end', class: 'axis' }, side ? pct(v) : (v ? money(v, cur, 0) : '0')));
      });
    });
    // two value axes (PM 24 Nov: kept, as investors expect): a key beside each axis says which series it measures
    if (L && R) ser.forEach(function (s, i) {
      var k = (cfg.kinds ? cfg.kinds[i] : s.unit === '%' ? 'line' : 'bar'), j = (s.unit === '%' ? right : left).indexOf(s);
      if (s.unit === '%') svg.appendChild(sv('path', { d: 'M' + (W - padR + 6 + j * 16) + ' ' + (padT - 16) + 'h12', class: 'line s' + i + ' axkey' }));
      else svg.appendChild(sv('rect', { x: padL - 16 - j * 14, y: padT - 20, width: 10, height: 8, rx: 1, class: (k === 'bar' ? 'bar s' : 'pt s') + i + ' axkey' }));
    });
    var nb = ser.filter(function (s, i) { return (cfg.kinds ? cfg.kinds[i] : s.unit === '%' ? 'line' : 'bar') === 'bar'; }).length, bi = 0;
    ser.forEach(function (s, i) {
      var kind = cfg.kinds ? cfg.kinds[i] : s.unit === '%' ? 'line' : 'bar', sc = s.unit === '%' ? R : L; if (!sc) return;
      var cls = 's' + i;
      if (kind === 'bar') {
        var bw = Math.min(40, step * 0.7 / Math.max(1, nb)), off = (bi++ - (nb - 1) / 2) * bw;
        s.pts.forEach(function (p) {
          var x = xOf(p.x) + off - bw / 2, y0 = sc.y(sc.log ? sc.lo : 0), y1 = sc.y(p.v);
          svg.appendChild(sv('rect', { x: x, y: Math.min(y0, y1), width: bw, height: Math.max(1, Math.abs(y0 - y1)), class: 'bar ' + cls + (p.x === xs[xs.length - 1] ? ' latest' : '') + (p.info && p.info.predecessor ? ' pred' : '') }));
        });
      } else {
        var path = s.pts.map(function (p, j) { return (j ? 'L' : 'M') + xOf(p.x).toFixed(1) + ' ' + sc.y(p.v).toFixed(1); }).join(' ');
        svg.appendChild(sv('path', { d: path, class: 'line ' + cls }));
        s.pts.forEach(function (p) { svg.appendChild(sv('circle', { cx: xOf(p.x), cy: sc.y(p.v), r: 3, class: 'pt ' + cls })); });
      }
    });
    // x labels and the event-marker strip: each marker sits in the fiscal year whose period it falls in
    var ends = {}; (S.d.years || []).forEach(function (y) { ends[y.fiscal_label] = y.period_end; });
    var every = Math.ceil(xs.length / (narrow ? 5 : 12));
    xs.forEach(function (x, i) { if (i % every === 0 || i === xs.length - 1) svg.appendChild(sv('text', { x: xOf(x), y: H - (cfg.compact ? 6 : 28), 'text-anchor': 'middle', class: 'axis' }, x.replace(/^FY(\d\d)(\d\d)$/, "'$2").replace(/^FY/, ''))); });
    function bucket(date) { for (var i = 0; i < xs.length; i++) { var e = ends[xs[i]], prev = i ? ends[xs[i - 1]] : null; if (e && date <= e && (!prev || date > prev)) return xs[i]; } return null; }
    var mks = markers(), byYear = {};
    mks.forEach(function (m) { var b = bucket(m.date); if (!b) return; (byYear[b] = byYear[b] || []).push(m); });
    if (!cfg.compact || mks.length) {
      var row = { '8k': 0, officer: 1, auditor: 2 };
      Object.keys(byYear).forEach(function (x) {
        var seen = {}; byYear[x].forEach(function (m) { if (seen[m.kind]) return; seen[m.kind] = 1; var y = H - (cfg.compact ? 18 : 14) + (cfg.compact ? 0 : 0); svg.appendChild(sv('path', { d: shape(m.kind, xOf(x) + (row[m.kind] - 1) * 9, cfg.compact ? padT + 4 : y), class: 'mk mk-' + m.kind })); });
      });
    }
    // hover and keyboard: one column at a time, its values as doors and its events listed
    var hl = sv('rect', { x: 0, y: padT, width: step, height: H - padT - padB, class: 'hl', visibility: 'hidden' }); svg.insertBefore(hl, svg.firstChild);
    var tip = el('div', { class: 'ws-tip', role: 'status', 'aria-live': 'polite' }); tip.hidden = true;
    function show(i) {
      if (i < 0 || i >= xs.length) return; var x = xs[i];
      hl.setAttribute('x', padL + i * step); hl.setAttribute('visibility', 'visible');
      var kids = [el('b', { text: x + (ends[x] ? ' · ended ' + day(ends[x]) : '') })];
      ser.forEach(function (s, k) { var p = s.pts.filter(function (q) { return q.x === x; })[0]; kids.push(el('p', { class: 'tip-s s' + k + (ser.length > 1 ? ' m' : '') }, [el('i'), s.label + ' ', p ? door(fmtv(p.v, s.unit, cur), p.info) : el('span', { class: 'muted', text: '—' })])); });
      (byYear[x] || []).slice(0, 5).forEach(function (m) { kids.push(el('p', { class: 'tip-e' }, [shapeIcon(m.kind), day(m.date) + ' ' + m.label + ' ', ARCHIVE.test(m.url || '') ? el('a', { href: m.url, target: '_blank', rel: 'noopener', text: (m.form || '') + ' ↗' }) : null])); });
      tip.replaceChildren.apply(tip, kids); tip.hidden = false;
      var tx = padL + i * step + step + 8; tip.style.left = Math.min(tx, W - 250) + 'px';
    }
    svg.addEventListener('mousemove', function (e) { var r = svg.getBoundingClientRect(), i = Math.floor(((e.clientX - r.left) * W / r.width - padL) / step); show(i); });
    svg.addEventListener('click', function (e) { var r = svg.getBoundingClientRect(), i = Math.floor(((e.clientX - r.left) * W / r.width - padL) / step); show(i); tip.classList.add('pinned'); });
    svg.setAttribute('tabindex', '0');
    var ki = xs.length - 1;
    svg.addEventListener('keydown', function (e) { if (e.key === 'ArrowLeft') { ki = Math.max(0, ki - 1); show(ki); e.preventDefault(); } if (e.key === 'ArrowRight') { ki = Math.min(xs.length - 1, ki + 1); show(ki); e.preventDefault(); } });
    svg.addEventListener('focus', function () { show(ki); });
    host.addEventListener('mouseleave', function () { if (!tip.classList.contains('pinned')) { tip.hidden = true; hl.setAttribute('visibility', 'hidden'); } });
    var lbl = ser.map(function (s) { var a = s.pts[0], b = s.pts[s.pts.length - 1]; return s.label + ' ' + a.x + ' ' + fmtv(a.v, s.unit, cur) + ' to ' + b.x + ' ' + fmtv(b.v, s.unit, cur); }).join('; ');
    svg.setAttribute('aria-label', lbl + '. Use the left and right arrow keys to read each year.');
    host.appendChild(svg); host.appendChild(tip);
    host.dataset.ms = String(Math.round(performance.now() - t0));
  }
  function shape(kind, x, y) { return kind === '8k' ? 'M' + x + ' ' + (y - 4) + 'l4 4-4 4-4-4z' : kind === 'officer' ? 'M' + (x - 3.5) + ' ' + y + 'a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0-7 0' : 'M' + x + ' ' + (y - 4) + 'l4 7h-8z'; }
  function shapeIcon(kind) { var s = sv('svg', { viewBox: '0 0 12 12', width: 12, height: 12, class: 'mk-ico', 'aria-hidden': 'true' }); s.appendChild(sv('path', { d: shape(kind, 6, 6), class: 'mk mk-' + kind })); return s; }

  function chartTab() {
    var pane = $('pane-chart'), rows = statementRows(), have = Object.keys(YEARLY).concat(Object.keys(rows).filter(function (m) { return !YEARLY[m]; }));
    S.m = S.m.filter(function (m) { return have.indexOf(m) > -1; }); if (!S.m.length) S.m = ['revenue'];
    var labelOf = function (m) { return YEARLY[m] || (rows[m] && rows[m].label) || m.replace(/_/g, ' '); };
    var chips = el('div', { class: 'ch-series' + (S.m.length > 1 ? ' multi' : '') }, S.m.map(function (m, i) {
      return el('span', { class: 'chip s' + i }, [el('i'), labelOf(m), S.m.length > 1 ? el('button', { type: 'button', class: 'x', 'aria-label': 'Remove ' + labelOf(m), text: '×', on: { click: function () { S.m.splice(i, 1); go('chart'); } } }) : null]);
    }));
    var add = el('select', { 'aria-label': 'Add a metric (up to three)', on: { change: function (e) { if (e.target.value && S.m.length < 3) { S.m.push(e.target.value); go('chart'); } } } }, [el('option', { value: '', text: S.m.length < 3 ? '+ Add a metric' : 'Three series at most' })].concat(have.filter(function (m) { return S.m.indexOf(m) < 0; }).map(function (m) { return el('option', { value: m, text: labelOf(m) }); })));
    if (S.m.length >= 3) add.disabled = true;
    var sc = el('div', { class: 'seg-btns', role: 'group', 'aria-label': 'Scale' }, ['linear', 'log'].map(function (v) { return el('button', { type: 'button', 'aria-pressed': String(S.scale === v), text: v === 'log' ? 'Log' : 'Linear', on: { click: function () { S.scale = v; go('chart'); } } }); }));
    var mk = el('div', { class: 'mk-toggles', role: 'group', 'aria-label': 'Event markers' }, Object.keys(MK).map(function (k) {
      var cb = el('input', { type: 'checkbox', on: { change: function () { S.mk = Object.keys(MK).filter(function (x) { return x === k ? cb.checked : S.mk.indexOf(x) > -1; }); go('chart'); } } }); cb.checked = S.mk.indexOf(k) > -1;
      return el('label', { class: 'check' }, [cb, shapeIcon(k), MK[k].label]);
    }));
    var copy = el('button', { type: 'button', class: 'btn small', text: 'Copy link', on: { click: function () { try { navigator.clipboard.writeText(location.href); copy.textContent = 'Copied'; } catch (e) {} } } });
    var ask = el('a', { class: 'btn small', href: chatLink(S.m.map(labelOf).join(' and ') + ' over time'), text: 'Ask about this chart' });
    var host = el('div', { class: 'chart-host big' });
    pane.replaceChildren(el('div', { class: 'ch-bar' }, [chips, add, sc, mk, el('span', { class: 'ch-acts' }, [ask, copy])]), host,
      el('p', { class: 'muted small', text: 'Annual, as reported. Ten fiscal years where the overview has them, five from the statements otherwise; quarterly and longer histories come with the statements view. Ratios use the right axis. Markers show 8-K items, officer changes and auditor changes from the events loaded. Click a year to pin it.' }));
    drawChart(host, { series: S.m.map(series).filter(Boolean), height: window.innerWidth < 600 ? 280 : 420 });
  }

  /* ---- X-02 statements: the bulk endpoint (one request per statement); the overview's five years otherwise ---- */
  var bulk = {};
  var bulkKey = function () { return [S.cik, S.st, S.p, S.as_of || '', X.hasKey() ? 'k' : 'd'].join('|'); };
  // P1-20: load() starts this beside the overview when the link opens Statements; the tab draws once both are in
  function bulkFetch(key) {
    bulk[key] = null;
    var again = function () { if (S.tab === 'statements' && S.d) statementsTab(); };
    // a core route (X-02), never gated on the spec: waiting for /openapi.json put it after the overview
    keyedOrDemo('/v1/companies/' + S.cik + '/statements/' + S.st + '?period=' + S.p + '&periods=' + (S.p === 'quarterly' ? 20 : 12) + (S.as_of ? '&as_of=' + S.as_of : '')).then(function (r) {
      bulk[key] = r.ok && r.body && r.body.rows ? r.body : (r.status === 404 && r.body && r.body.error && r.body.error.code === 'no_statement_data' ? { empty: true } : false);
      again();
    }).catch(function () { bulk[key] = false; again(); });
  }
  function statementsTab() {
    if (S.st === 'ratios') return statementsFallback();
    var key = bulkKey();
    if (bulk[key] === undefined) bulkFetch(key);
    var b = bulk[key];
    if (b === null) { $('pane-statements').replaceChildren(el('p', { class: 'muted', text: 'Loading the statement…' })); return; }
    if (b === false) return statementsFallback();
    statementsBulk(b);
  }
  // S-02b: a reviewed split names itself, when, and the filing that restated the earlier years ("10:1 split, June 2024 · restated in the 10-K filed 30 Oct 2020")
  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  function splitMeta(sb, t) {
    if (!sb || sb.reviewed !== true || !sb.ratio_hint) return null;
    var m = /^(\d{4})-(\d{2})/.exec(sb.split_date || ''), r = sb.restated_in, named = (t || '').indexOf(sb.ratio_hint + ' split') === 0; // the note may already lead with it
    var kids = named ? [] : [sb.ratio_hint + ' split' + (m ? ', ' + MONTHS[+m[2] - 1] + ' ' + m[1] : '')];
    if (r && r.filed_date) kids.push(named ? 'Restated in the ' : ' · restated in the ', ARCHIVE.test(r.source_url || '') ? el('a', { href: r.source_url, target: '_blank', rel: 'noopener', text: (r.form || 'filing') + ' filed ' + day(r.filed_date) + ' ↗' }) : (r.form || 'filing') + ' filed ' + day(r.filed_date));
    return kids.length ? el('p', { class: 'muted small st-meta' }, kids) : null;
  }
  var STN = { income: 'Income statement', balance: 'Balance sheet', cash_flow: 'Cash flow', ratios: 'Ratios' };
  var STS = { income: 'Income', balance: 'Balance', cash_flow: 'Cash flow', ratios: 'Ratios', common: 'Common' };
  // a long label for wide screens and screen readers, a short one shown on phones
  function lab(long, short) { return short ? [el('span', { class: 'l-long', text: long }), el('span', { class: 'l-short', 'aria-hidden': 'true', text: short })] : [long]; }
  function stControls(cur, note, csvRows, csvName) {
    var tabs = el('div', { class: 'seg-btns st-kinds', role: 'group', 'aria-label': 'Statement' }, Object.keys(STN).map(function (k) { return el('button', { type: 'button', 'aria-pressed': String(S.st === k), on: { click: function () { S.st = k; go('statements'); } } }, lab(STN[k], STS[k] !== STN[k] && STS[k])); }));
    var per = el('div', { class: 'seg-btns', role: 'group', 'aria-label': 'Period' }, [['annual', 'Annual'], ['quarterly', 'Quarterly']].map(function (v) { return el('button', { type: 'button', 'aria-pressed': String(S.p === v[0]), disabled: S.st === 'ratios' && v[0] === 'quarterly' ? 'disabled' : null, text: v[1], on: { click: function () { S.p = v[0]; go('statements'); } } }); }));
    var shows = el('div', { class: 'seg-btns', role: 'group', 'aria-label': 'Show' }, [['values', 'Values'], ['yoy', 'YoY %'], ['common', 'Common size']].map(function (v) { return el('button', { type: 'button', 'aria-pressed': String(S.show === v[0]), title: v[0] === 'common' ? 'Each line as a share of ' + (S.st === 'balance' ? 'total assets' : 'revenue') : null, disabled: v[0] === 'common' && S.st !== 'income' && S.st !== 'balance' ? 'disabled' : null, on: { click: function () { S.show = v[0]; go('statements'); } } }, lab(v[1], v[0] === 'common' && STS.common)); }));
    var csv = el('button', { type: 'button', class: 'btn small', text: 'CSV', on: { click: function () {
      var a = el('a', { href: URL.createObjectURL(new Blob([csvRows().join('\n')], { type: 'text/csv' })), download: csvName }); document.body.appendChild(a); a.click(); a.remove();
    } } });
    return el('div', { class: 'ch-bar st-bar' }, [tabs, per, shows, el('span', { class: 'muted small' }, [note, ' · ', el('a', { href: '/docs/flags/#statements-h', text: 'How to read the marks' })]), el('span', { class: 'ch-acts' }, [csv])]);
  }
  function statementsBulk(b) {
    var pane = $('pane-statements'), cur = b.reporting_currency || ((S.d.company || {}).reporting_currency) || 'USD';
    // nothing under this CIK (a new successor whose history the predecessor filed): the overview carries it
    if (b.empty && ((S.d.statements || {}).sections || []).length && S.p === 'annual') return statementsFallback();
    if (b.empty) { pane.replaceChildren(stControls(cur, '', function () { return []; }, 'empty.csv'), el('p', { class: 'muted', text: 'No values for this statement in the filings loaded.' })); return; }
    // columns that share a label (a cover-page date beside the quarter's balance-sheet date) merge into one
    var cols = [], idx = [], rows = b.rows || [], base = S.st === 'balance' ? 'total_assets' : 'revenue';
    (b.columns || []).forEach(function (c, i) { var k = cols.length ? cols.map(function (x) { return x.key; }).lastIndexOf(c.key) : -1; if (k > -1 && k >= cols.length - 2) idx[k].push(i); else { cols.push(c); idx.push([i]); } });
    var baseRow = rows.filter(function (r) { return r.metric === base; })[0];
    // cells align with columns by position (keys can repeat when a filer reuses a period label); values may come as strings
    // a column's figure: the first cell with a value; with none, a cell withheld with a note (M-01), value kept null
    var at0 = function (r, j) { var c = null, ci = -1, w = null; (idx[j] || []).some(function (i) { var x = (r.cells || [])[i]; if (x && x.value != null) { c = x; ci = i; return true; } if (x && !w && (x.quality_note || (x.quality_status && x.quality_status !== 'ok'))) w = x; return false; }); return c ? Object.assign({}, c, { value: Number(c.value), _i: ci }) : w ? Object.assign({}, w, { value: null }) : null; };
    // S-02: "Split-adjusted" swaps in the API's derived values (split_adjusted) where they differ from the reported ones; as reported stays the default (each cell as reported in the filing it cites, which can be a later restated one)
    // only a split confirmed from the company's own filings (split_break.reviewed) offers the switch; an unreviewed break keeps its note
    var hasAdj = rows.some(function (r) { return r.split_break && r.split_break.reviewed === true; }) && rows.some(function (r) { return r.split_adjusted && r.split_adjusted.values; }), adjOn = hasAdj && S.adj === 'split';
    var at = function (r, j) {
      var c = at0(r, j), A = r.split_adjusted; if (!c || !adjOn || !A || !A.values) return c;
      var v = A.values[c._i]; if (v == null || !isFinite(Number(v)) || Number(v) === c.value) return c;
      var s = A.source || {};
      return Object.assign({}, c, { value: Number(v), adj: true, derived: true, source_tag: null, mapping_version: null,
        formula: 'split-adjusted for the ' + A.ratio + ' split from ' + c.value.toLocaleString('en-US') + ' as reported. ' + (A.basis || '') + (s.evidence ? ' Evidence: ' + s.evidence + '.' : ''),
        inputs: ARCHIVE.test(s.source_url || '') ? [{ metric: 'the restating ' + (s.form || 'filing'), source_url: s.source_url, form_type: s.form, filed_date: s.filed_date }] : null });
    };
    // a split_break row mixes share bases: one note above those rows, a tag on each, a rule before the first column after the break
    var colAt = function (k) { for (var q = 0; q < cols.length; q++) if (cols[q].key === k || cols[q].period_label === k) return q; return -1; };
    var sbOf = function (r) { return r.split_break && r.split_break.between ? colAt(r.split_break.between[1]) : -1; };
    var sbCols = rows.map(sbOf).filter(function (q) { return q > -1; });
    // columns on an earlier share basis (split_break.pre_split_columns): they need not come first (a later filing restates
    // only the periods it shows again), so each such cell is marked and YoY only compares two cells on the same basis
    var preOf = function (r) { var ks = r.split_break && r.split_break.pre_split_columns; if (!ks) return null; var set = {}; ks.forEach(function (k) { var q = colAt(k); if (q > -1) set[q] = 1; }); return set; };
    var head = el('tr', {}, [el('th', { scope: 'col', class: 'stick' }, lab(STN[S.st], STS[S.st] !== STN[S.st] && STS[S.st]))].concat(cols.map(function (c, ci) { return el('th', { scope: 'col', class: 'n' + (sbCols.indexOf(ci) > -1 ? ' sb' : ''), title: fyTip(c, b.label_basis) }, [c.transition ? el('a', { class: 'st-tr', href: '/docs/flags/#transition-' + (/\bQ\d/.test(c.period_label || '') ? 'quarter' : 'period'), 'aria-label': colLabel(c) + ': what this means', text: colLabel(c) }) : colLabel(c)]); }))); // a transition column's label opens its entry
    // YoY compares a column with the one that ends about a year before it (S-07): a transition period, or a year that
    // overlaps the one before (a changed year end), has no like-for-like year and shows "—"
    // a quarter inside a transition is still a quarter, so it compares; only the part-year column does not
    var dn = function (d) { return Date.parse(d) / 864e5; }, back = S.p === 'quarterly' ? 4 : 1, part = function (c) { return c.transition && !/\bQ\d/.test(c.period_label || ''); };
    var prior = cols.map(function (c, i) {
      if (part(c)) return -1;
      for (var j = i - 1; j >= 0; j--) { var p = cols[j]; if (!c.period_end || !p.period_end) return i >= back ? i - back : -1; var g = dn(c.period_end) - dn(p.period_end); if (g > 385) return -1; if (!part(p) && g >= 345) return j; }
      return -1;
    });
    var body = rows.map(function (r) {
      var ratio = r.unit_kind === 'ratio' || r.unit_kind === 'percent' || r.unit_kind === 'multiple';
      return el('tr', { class: /^(gross_profit|operating_income|net_income|total_assets|total_liabilities|stockholders_equity|operating_cash_flow|free_cash_flow)$/.test(r.metric) ? 'tot' : '' }, [el('th', { scope: 'row', class: 'stick' }, [r.label, r.derived ? el('span', { class: 'tag', title: r.formula || '', text: 'derived' }) : null, adjOn && r.split_adjusted ? el('span', { class: 'tag', title: (r.split_adjusted.basis || '') + ' Ratio ' + r.split_adjusted.ratio + '.' }, lab('split-adjusted, derived', 'adjusted')) : r.split_break ? el('span', { class: 'tag tag-sb', title: r.split_break.text || '' }, lab('mixed split basis', 'split')) : null])].concat(cols.map(function (col, i) {
        var sb = sbOf(r), pre = preOf(r), adjRow = adjOn && r.split_adjusted, sbc = (sb > -1 && i === sb ? ' sb' : '') + (pre && pre[i] && !adjRow ? ' pre' : '');
        var c = at(r, i);
        // no figure: not reported, or (M-01) withheld with a note when one filing gives two that nothing else backs; the
        // mark then links its entry, since there is no figure to open (isFinite(null) is true, so null is tested first)
        if (!c || c.value == null || !isFinite(c.value)) return c && (c.quality_note || (c.quality_status && c.quality_status !== 'ok'))
          ? el('td', { class: 'n muted' + sbc }, ['—', el('a', { class: 'qf', href: '/docs/flags/#quality', title: c.quality_note || c.quality_status.replace(/_/g, ' '), 'aria-label': 'No figure: ' + (c.quality_note || c.quality_status.replace(/_/g, ' ')), text: '!' })])
          : el('td', { class: 'n muted' + sbc, title: 'not reported', text: '—' });
        var txt;
        if (S.show === 'yoy') { var j = prior[i], pc = j > -1 && !(!adjRow && (pre ? !pre[i] !== !pre[j] : sb > -1 && i >= sb && j < sb)) ? at(r, j) : null; txt = ratio ? '—' : pct(pc ? growth(c.value, pc.value) : null, true); }
        else if (S.show === 'common') { var bc = baseRow && at(baseRow, i); txt = ratio || !bc || !bc.value ? '—' : pct(100 * c.value / bc.value); }
        else txt = c.unit === 'ratio' ? pct(100 * c.value) : fmtv(c.value, c.unit, cur);
        var info = Object.assign({ label: r.label, metric: r.metric, currency: cur, fiscal_label: col.period_label || col.key, formula: r.formula }, c);
        // a quality status other than ok, or a quality_note (S-06: EPS that does not reconcile, and the shares cell it was
        // checked against): a mark on the cell and the reason in its tooltip; the value stays as filed
        var bad = c.quality_status && c.quality_status !== 'ok', flag = bad || c.quality_note;
        return el('td', { class: 'n' + (c.predecessor ? ' pred' : '') + (c.adj ? ' adj' : '') + sbc }, [door(txt, info, flag ? 'flag' : ''), flag ? el('span', { class: 'qf', title: (bad ? c.quality_status.replace(/_/g, ' ') + (c.quality_note ? ': ' : '') : '') + (c.quality_note || ''), text: '!' }) : null]);
      })));
    });
    var csvRows = function () { return [['line_item'].concat(cols.map(function (c) { return c.key; })).join(',')].concat(rows.map(function (r) { return ['"' + r.label.replace(/"/g, '""') + '"'].concat(cols.map(function (c, i) { var x = at(r, i); return x ? x.value : ''; })).join(','); })); };
    var said = [];
    body = body.reduce(function (acc, tr, ri) { var t = rows[ri].split_break && rows[ri].split_break.text; if (t && said.indexOf(t) < 0) { said.push(t); acc.push(el('tr', { class: 'st-note' }, [el('td', { colspan: String(cols.length + 1) }, [el('p', { text: adjOn && rows[ri].split_adjusted ? t.replace(/\s*They are not adjusted\.?\s*$/, '') + ' In this view, figures before the split are adjusted to the later basis (derived, in italics).' : t }), splitMeta(rows[ri].split_break, t)])])); } acc.push(tr); return acc; }, []);
    var notes = (b.notes || []).filter(function (n) { return said.indexOf(n) < 0; });
    var wrap = el('div', { class: 'tw st-wrap' }, [el('table', { class: 'st-table' }, [el('thead', {}, [head]), el('tbody', {}, body)])]);
    var ctl = stControls(cur, (S.p === 'quarterly' ? 'Quarterly' : 'Annual') + ' · in ' + cur + ' as reported' + (b.mapping_version ? ' · mapping ' + (((window.Shell && Shell.last) || b).mapping_version) : ''), csvRows, ((S.d.company || {}).ticker || S.cik) + '-' + S.st + '-' + S.p + (adjOn ? '-split-adjusted' : '') + '.csv');
    if (hasAdj) ctl.insertBefore(el('div', { class: 'seg-btns', role: 'group', 'aria-label': 'Share basis' }, [['filed', 'As reported'], ['split', 'Split-adjusted']].map(function (v) { return el('button', { type: 'button', 'aria-pressed': String((S.adj || 'filed') === v[0]), title: v[0] === 'split' ? 'Shares and per-share figures before a split, adjusted to the later basis (derived)' : null, text: v[1], on: { click: function () { keep({ adj: v[0] }); statementsTab(); } } }); })), ctl.children[3]);
    var dvHost = S.st === 'income' ? el('section', { class: 'dv', 'aria-label': 'Dividends' }) : null;
    if (dvHost) { var dvCik = S.cik, dvCols = cols.map(function (c) { return c.period_label || c.key; }), dvP2 = S.p; dv().then(function (D) { return D.load(dvCik, { period: dvP2, asOf: S.as_of }).then(function (r) { if (dvHost.isConnected) var lw = wrap.querySelector('th.stick'); D.block(dvHost, r, { cols: dvCols, basis: adjOn ? 'split_adjusted' : 'as_reported', period: dvP2, labelWidth: lw ? Math.round(lw.getBoundingClientRect().width) : 0 }); }); }).catch(function () {}); }
    // K-05d: a figure a joined successor left blank says where the predecessor's as-filed one is (the API's words)
    var gaps = (b.gap_notes || []).length ? el('ul', { class: 'st-gaps' }, b.gap_notes.map(function (g) {
      var t = g.text || '', at = g.predecessor_name ? t.indexOf(g.predecessor_name) : -1, pc = String(parseInt(g.predecessor_cik, 10));
      return el('li', {}, at < 0 || pc === 'NaN' ? [t] : [t.slice(0, at), el('a', { href: '/app/?c=' + pc, text: g.predecessor_name, on: { click: function (e) { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); window.Workspace.open(pc); } } } }), t.slice(at + g.predecessor_name.length)]);
    })) : null;
    pane.replaceChildren.apply(pane, [ctl,
      wrap, gaps, dvHost,
      adjOn ? el('p', { class: 'muted small', text: 'Split-adjusted values are derived (shown in italics): each opens its card with the split ratio, the evidence and the restating filing. Rows the API has not adjusted keep their reported values.' }) : null,
      el('p', { class: 'muted small', text: 'Click any value for its filing, tag and mapping; with the keyboard, the arrow keys move between values and Tab leaves the table. "—" means not reported. "!" marks a value whose quality isn\u2019t ok. Derived rows list their inputs; quarterly Q4s derived as the year less nine months are marked.' + (S.show === 'yoy' && S.p === 'quarterly' ? ' Quarterly YoY compares with the same quarter a year earlier.' : '') }),
      notes.length ? el('p', { class: 'muted small', text: notes.join(' ') }) : null].filter(Boolean));
    wrap.scrollLeft = wrap.scrollWidth; // open on the latest periods; earlier ones scroll in from the left
    rove(wrap.querySelector('table'));
  }
  // a statement is one Tab stop: the arrow keys move between its figures (Home and End along a row),
  // starting on the latest figure of the first row, so Tab can leave a 15 x 12 table in one press
  function rove(table) {
    if (!table || !table.tBodies[0]) return;
    var M = Array.prototype.filter.call(table.tBodies[0].rows, function (tr) { return !tr.classList.contains('st-note'); }).map(function (tr) { return Array.prototype.map.call(tr.querySelectorAll('td'), function (td) { return td.querySelector('.door'); }); });
    var start = null;
    M.some(function (r) { for (var j = r.length - 1; j >= 0; j--) if (r[j]) { start = r[j]; return true; } return false; });
    if (!start) return;
    Array.prototype.forEach.call(table.querySelectorAll('.door'), function (d) { d.tabIndex = -1; });
    start.tabIndex = 0;
    table.addEventListener('keydown', function (e) {
      var dr = { ArrowUp: -1, ArrowDown: 1 }[e.key] || 0, dc = { ArrowLeft: -1, ArrowRight: 1 }[e.key] || 0;
      if (!dr && !dc && e.key !== 'Home' && e.key !== 'End') return;
      var i = -1, j = -1;
      M.some(function (r, ri) { var k = r.indexOf(e.target); if (k > -1) { i = ri; j = k; return true; } return false; });
      if (i < 0) return;
      var t = null, row = M[i].filter(Boolean);
      if (e.key === 'Home') t = row[0]; else if (e.key === 'End') t = row[row.length - 1];
      else for (var r = i + dr, c = j + dc; r >= 0 && r < M.length && c >= 0 && c < M[r].length; r += dr, c += dc) if (M[r][c]) { t = M[r][c]; break; }
      e.preventDefault(); if (!t) return;
      e.target.tabIndex = -1; t.tabIndex = 0; t.focus(); t.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    });
  }
  function statementsFallback() {
    var pane = $('pane-statements'), d = S.d, cur = (d.company || {}).reporting_currency || 'USD', st = d.statements || {}, fy = st.fiscal_years || [];
    var KEYS2 = STN;
    var sec = (st.sections || []).filter(function (s) { return s.title === KEYS2[S.st]; })[0] || (st.sections || [])[0];
    var base = S.st === 'balance' ? 'total_assets' : 'revenue', baseRow = statementRows()[base];
    var head = el('tr', {}, [el('th', { scope: 'col', class: 'stick', text: KEYS2[S.st] })].concat(fy.map(function (y) { return el('th', { scope: 'col', class: 'n', text: y }); })));
    if (S.p === 'quarterly') S.p = 'annual';
    var body = (sec ? sec.rows : []).map(function (r) {
      var unit = r.unit === '%' || /margin|return_on/.test(r.metric) ? '%' : r.unit;
      return el('tr', { class: /^(gross_profit|operating_income|net_income|total_assets|total_liabilities|stockholders_equity|operating_cash_flow)$/.test(r.metric) ? 'tot' : '' }, [el('th', { scope: 'row', class: 'stick' }, [r.label, r.derived ? el('span', { class: 'tag', title: r.formula || '', text: 'derived' }) : null])].concat(r.cells.map(function (c, i) {
        if (!c || c.value == null) return el('td', { class: 'n muted', title: 'not reported', text: '—' });
        var txt;
        if (S.show === 'yoy') { var p = r.cells[i - 1]; txt = unit === '%' ? '—' : pct(p ? growth(c.value, p.value) : null, true); }
        else if (S.show === 'common') { var b = baseRow && baseRow.cells[i]; txt = unit === '%' || !b || !b.value ? '—' : pct(100 * c.value / b.value); }
        else txt = fmtv(c.value, unit, cur);
        return el('td', { class: 'n' + (c.predecessor ? ' pred' : '') }, [door(txt, cellInfo(r, c, cur), c.quality_status && c.quality_status !== 'ok' ? 'flag' : ''), c.quality_status && c.quality_status !== 'ok' ? el('span', { class: 'qf', title: c.quality_status.replace(/_/g, ' '), text: '!' }) : null]);
      })));
    });
    var csvRows = function () { return [['line_item'].concat(fy).join(',')].concat((sec ? sec.rows : []).map(function (r) { return ['"' + r.label.replace(/"/g, '""') + '"'].concat(r.cells.map(function (c) { return c && c.value != null ? c.value : ''; })).join(','); })); };
    pane.replaceChildren(stControls(cur, 'Annual · in ' + cur + ' as reported · last five years', csvRows, (d.company.ticker || d.company.cik) + '-' + S.st + '.csv'),
      el('div', { class: 'tw st-wrap' }, [el('table', { class: 'st-table' }, [el('thead', {}, [head]), el('tbody', {}, body)])]),
      el('p', { class: 'muted small', text: 'Click any value for its filing, tag and mapping; with the keyboard, the arrow keys move between values and Tab leaves the table. "—" means not reported. Shaded cells were reported by a predecessor registrant.' + (S.st === 'ratios' ? ' Ratios are worked out here from reported figures.' : ' Longer histories and quarters load from the statements API when it\u2019s available.') }));
    var fw = pane.querySelector('.st-wrap'); if (fw) fw.scrollLeft = fw.scrollWidth; if (fw) rove(fw.querySelector('table'));
  }

  /* ---- X-05 timeline: the timeline endpoint (types, paging); the overview's events and filings otherwise ---- */
  var TLT = [['filing', 'Filings'], ['8k_item', '8-K items'], ['officer_change', 'Officers'], ['auditor_change', 'Auditors'], ['ipo', 'IPO'], ['insider', 'Insider activity'], ['13f_quarter', '13F quarters']];
  var tl = { key: null, items: [], cursor: null, more: false, ok: null, types: TLT.map(function (t) { return t[0]; }).filter(function (t) { return t !== 'filing'; }) };
  function timelineTab() {
    var key = [S.cik, S.as_of || '', tl.types.join(','), X.hasKey() ? 'k' : 'd'].join('|');
    if (tl.key !== key) { tl.key = key; tl.items = []; tl.cursor = null; tl.more = false; tl.ok = null; tlLoad(); }
    if (tl.ok === false) return timelineFallback();
    var pane = $('pane-timeline');
    var chips = el('div', { class: 'mk-toggles', role: 'group', 'aria-label': 'Show on the timeline' }, TLT.map(function (t) {
      var cb = el('input', { type: 'checkbox', on: { change: function () { tl.types = TLT.map(function (x) { return x[0]; }).filter(function (x) { return x === t[0] ? cb.checked : tl.types.indexOf(x) > -1; }); if (!tl.types.length) tl.types = [t[0]]; timelineTab(); } } }); cb.checked = tl.types.indexOf(t[0]) > -1;
      return el('label', { class: 'check' }, [cb, t[1]]);
    }));
    var list = el('ol', { class: 'tl' }, tl.items.map(function (i) {
      // the detail adds only what the title doesn't already say
      var d = i.details || {}, t0 = String(i.title || ''), sub = i.type === 'officer_change' ? (d.change && t0.toLowerCase().indexOf(String(d.change).toLowerCase()) < 0 ? d.change : '') : i.type === 'auditor_change' && !/→| replaces /.test(t0) ? [d.from_firm, d.to_firm].filter(Boolean).join(' → ') : i.type === '13f_quarter' && d.holders_change != null ? (d.holders_change >= 0 ? '+' : '−') + Math.abs(d.holders_change) + ' on the quarter before' : i.type === 'insider' && d.signal ? d.signal.replace(/_/g, ' ') : '';
      var kind = (TLT.filter(function (t) { return t[0] === i.type; })[0] || [0, i.type])[1];
      return el('li', { class: 'tl-' + i.type + (i.upcoming ? ' upcoming' : '') }, [el('time', { datetime: i.date, text: day(i.date) }), el('span', { class: 'tag', text: i.upcoming ? 'upcoming' : kind }),
        el('span', { class: 'tl-t' }, [String(i.title || '').replace(/\b(\d{4}-\d{2}-\d{2})\b/g, function (m) { return day(m); }), sub ? el('span', { class: 'muted small', text: ' · ' + sub }) : null]),
        el('span', { class: 'tl-acts' }, [i.changes_available && i.accession_number ? el('button', { type: 'button', class: 'linkish small', text: 'What changed', title: 'Risk factors and MD&A against the previous annual report', on: { click: function () { S.acc = i.accession_number; S.chs = 'risk_factors'; S.cho = null; S.sec = null; go('filings'); } } }) : null,
          // a held 10-K (the same ones What changed reads) opens its items in the reader (Q-09)
          i.changes_available && i.accession_number ? el('a', { class: 'small', href: '/filings/' + i.accession_number + '/1A/', text: 'Risk factors' }) : null,
          i.changes_available && i.accession_number ? el('a', { class: 'small', href: '/filings/' + i.accession_number + '/7/', text: 'MD&A' }) : null,
          ARCHIVE.test(i.filing_url || '') ? el('a', { href: i.filing_url, target: '_blank', rel: 'noopener', text: (i.form_type || 'Filing') + ' ↗' }) : null])]);
    }));
    var more = tl.more ? el('button', { type: 'button', class: 'btn small', text: 'Load more', on: { click: function () { tlLoad(); } } }) : null;
    pane.replaceChildren.apply(pane, [el('div', { class: 'ch-bar' }, [chips]), el('p', { class: 'muted small', text: 'Information, not signals. Not investment advice. Newest first; every item links its filing.' }),
      tl.ok === null && !tl.items.length ? el('p', { class: 'muted', text: 'Loading the timeline…' }) : tl.items.length ? list : el('p', { class: 'muted', text: 'Nothing of these kinds in the filings loaded.' }), more].filter(Boolean)); // a null child prints "null"
  }
  function tlLoad() {
    var key = tl.key, q = '/v1/companies/' + S.cik + '/timeline?limit=' + (X.hasKey() ? 100 : 10) + '&types=' + tl.types.join(',') + (S.as_of ? '&as_of=' + S.as_of : '') + (tl.cursor ? '&cursor=' + encodeURIComponent(tl.cursor) : '');
    apiHas('/v1/companies/{cik}/timeline').then(function (has) { return has ? keyedOrDemo(q) : { ok: false }; }).then(function (r) {
      if (tl.key !== key) return;
      if (!r.ok || !r.body || !Array.isArray(r.body.data)) { if (!tl.items.length) tl.ok = false; }
      else { tl.ok = true; tl.items = tl.items.concat(r.body.data); var m = r.body.meta || {}; tl.cursor = m.next_cursor || null; tl.more = !!(m.has_more && m.next_cursor); }
      if (S.tab === 'timeline') timelineTab();
    }).catch(function () { if (tl.key === key && !tl.items.length) { tl.ok = false; if (S.tab === 'timeline') timelineTab(); } });
  }
  function timelineFallback() {
    var d = S.d, items = [];
    (d.events || []).forEach(function (e) { items.push({ date: e.date, kind: 'Event', title: e.short_label || e.label, detail: e.label, url: e.filing_url, form: e.form_type }); });
    (d.filings || []).forEach(function (f) { items.push({ date: f.filing_date || f.filed_date, kind: 'Filing', title: f.form_label || f.form_type, detail: f.form_type, url: f.source_url || f.filing_url, form: f.form_type }); });
    items.sort(function (a, b) { return a.date < b.date ? 1 : -1; });
    var seen = {}; items = items.filter(function (i) { var k = i.url + i.kind; if (seen[k]) return false; seen[k] = 1; return true; });
    $('pane-timeline').replaceChildren(el('p', { class: 'muted small', text: 'Information, not signals. Not investment advice. Filings and the events read from them, newest first.' }),
      el('ol', { class: 'tl' }, items.slice(0, 60).map(function (i) { return el('li', { class: 'tl-' + i.kind.toLowerCase() }, [el('time', { datetime: i.date, text: day(i.date) }), el('span', { class: 'tag', text: i.kind }), el('span', { class: 'tl-t', title: i.detail, text: i.title }), ARCHIVE.test(i.url || '') ? el('a', { href: i.url, target: '_blank', rel: 'noopener', text: (i.form || '') + ' ↗' }) : null]); })));
  }

  /* ---- the company page's own renderers (13F ownership, segments), so wording and ADR handling match ---- */
  var lowerP = null;
  function companyLower() {
    if (lowerP) return lowerP;
    function load(src) { return new Promise(function (ok, no) { var t = document.createElement('script'); t.src = src; t.onload = ok; t.onerror = no; document.body.appendChild(t); }); }
    lowerP = (window.CompanyPage ? Promise.resolve() : load('/companies/page/page.js')).then(function () {
      var P = window.CompanyPage;
      P.ui = P.ui || { el: P.el, DOT: ' · ', humanDates: P.humanDates, fmt: function (v, unit) { return fmtv(v, unit, P.cur); },
        srcLink: function (text, url, title) { return ARCHIVE.test(url || '') ? el('a', { href: url, target: '_blank', rel: 'noopener', title: title, text: text }) : el('span', { title: title, text: text }); } };
      return window.CompanyLower ? null : load('/companies/page/company-lower.js');
    }).then(function () { return window.CompanyLower; });
    lowerP.catch(function () { lowerP = null; });
    return lowerP;
  }
  // which API routes this deployment has (from /openapi.json, once), so a missing endpoint is never requested;
  // window.prvSpec is the one parsed spec every Explorer module shares (P1-10: one 250 KB download, not five)
  var specP = null;
  function apiHas(path) {
    specP = specP || (window.prvSpec = window.prvSpec || fetch('/openapi.json', { headers: { Accept: 'application/json' } }).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; })).then(function (j) { return j && j.paths ? j.paths : {}; }).catch(function () { return {}; });
    return specP.then(function (paths) { return !!paths[path]; });
  }
  // the keyed endpoints, or the public demo key on a showcase company (no SEC fetch; ten rows)
  function keyedOrDemo(path) { return X.raw(path, X.hasKey() ? null : 'demo'); }
  // when the shared demo key is spent, say so and offer a key: never a dead end
  // without a key, insiders and 5% holders use the shared demo key: 'spent' (today's limit) or 'busy' (everyone's traffic this minute)
  function demoSpent(r) { var m = !X.hasKey() && r && r.status === 429 && r.body && r.body.error && (r.body.error.message || ''); return !m ? false : /demo key daily limit/i.test(m) ? 'spent' : /demo key is busy/i.test(m) ? 'busy' : false; }
  function demoNote(what, kind) { return el('p', { class: 'muted' }, kind === 'busy' ? [what + ' use the shared demo key without a key, and it is busy right now. Try again in a minute, or ', el('a', { href: '/account/', text: 'connect a free key' }), '.'] : [what + ' use the shared demo key without a key, and it has reached today\u2019s limit. ', el('a', { href: '/account/', text: 'Connect a free key' }), ' to see them.']); }

  /* ---- X-15 calendar: the shared calendar (calendar.js) on this company ---- */
  var CAL = '/v1/companies/{cik}/calendar';
  function calendarTab() {
    var pane = $('pane-calendar'), cik = S.cik;
    if (!window.ProvenanceCalendar) { X.need(['/app/calendar.js']).then(function () { if (S.tab === 'calendar' && S.cik === cik) calendarTab(); }); return; }
    var C = window.ProvenanceCalendar;
    C.available(CAL).then(function (yes) {
      if (S.tab !== 'calendar' || S.cik !== cik) return;
      if (!yes) { pane.replaceChildren(el('p', { class: 'muted', text: 'The calendar is not on this server yet.' })); return; }
      var host = el('div');
      pane.replaceChildren(el('p', { class: 'muted small', text: 'Filing deadlines, late notices, lock-up and quiet-period ends. Dates marked derived are worked out from rules and the company’s own filings, and the company can file on another day. Information, not signals.' }), host);
      C.mount(host, { keyed: X.hasKey(), name: orgName, ask: chatLink, state: { view: S.cv, month: S.cm, off: S.ck }, onState: function (st) { if (S.cik === cik && S.tab === 'calendar') keep({ cv: st.view, cm: st.view === 'month' ? st.month : null, ck: st.off }); },
        load: function (p) { var q = new URLSearchParams(p).toString(); return keyedOrDemo('/v1/companies/' + cik + '/calendar' + (q ? '?' + q : '')); } });
    });
  }

  /* ---- X-14 what changed (changes.js): at the top of Filings, for the latest 10-K or the one picked on the timeline ---- */
  function changesSection() {
    var pane = $('pane-filings'), C = window.ProvenanceChanges; if (!C || !pane) return;
    var host = $('chg-host') || el('section', { id: 'chg-host', class: 'ws-sec chg', 'aria-labelledby': 'chg-h' });
    pane.prepend(host);
    var cik = S.cik, acc = S.acc;
    apiHas('/v1/companies/{cik}/changes').then(function (y) {
      host.hidden = !y; if (!y || S.cik !== cik) return;
      C.render(host, { cik: cik, accession: acc, keyed: X.hasKey(), section: S.chs, open: S.cho, ask: chatLink, name: (S.d.company || {}).display_name || orgName((S.d.company || {}).legal_name || ''),
        onState: function (st) { if (S.cik === cik && S.tab === 'filings') keep({ chs: st.section, cho: st.open }); },
        load: function (path) { return keyedOrDemo(path).then(function (r) { return S.cik === cik ? r : null; }); } });
    });
    // X-20: the SEC's comment letters, under What changed
    var R = window.ProvenanceRecords, cl = $('cl-host') || el('section', { id: 'cl-host', class: 'ws-sec cl', 'aria-labelledby': 'cl-h', hidden: 'hidden' });
    host.after(cl);
    // D-15: the company's Form D offerings, under the letters
    var pr = $('pr-host') || el('section', { id: 'pr-host', class: 'ws-sec pr', 'aria-labelledby': 'pr-h', hidden: 'hidden' });
    cl.after(pr);
    if (S.sec === 'letters' || S.sec === 'raises') { var tgt = S.sec === 'letters' ? cl : pr; setTimeout(function () { if (!tgt.hidden) { tgt.scrollIntoView({ block: 'start' }); } }, 1200); }
    apiHas('/v1/companies/{cik}/private-raises').then(function (y) { pr.hidden = !y; return y && S.cik === cik && X.need(['/app/raises.js']).then(function () { return S.cik === cik; }); }).then(function (y) { if (y) window.ProvenanceRaises.company(pr, { cik: cik, keyed: X.hasKey(), load: function (path) { return keyedOrDemo(path).then(function (r) { return S.cik === cik ? r : null; }); } }); });
    if (R) apiHas('/v1/companies/{cik}/comment-letters').then(function (y) { cl.hidden = !y; if (y && S.cik === cik) R.letters(cl, { cik: cik, keyed: X.hasKey(), load: function (path) { return keyedOrDemo(path).then(function (r) { return S.cik === cik ? r : null; }); } }); });
  }
  /* X-18: the corporate tree at the top of Connections */
  function treeSection() {
    var pane = $('pane-connections'), R = window.ProvenanceRecords; if (!R || !pane) return;
    var host = $('ct-host') || el('section', { id: 'ct-host', class: 'ws-sec ct', 'aria-labelledby': 'ct-h', hidden: 'hidden' });
    pane.prepend(host);
    var cik = S.cik, nm = (S.d.company || {}).display_name || orgName((S.d.company || {}).legal_name || '');
    apiHas('/v1/companies/{cik}/corporate-tree').then(function (y) { host.hidden = !y; if (y && S.cik === cik) R.tree(host, { cik: cik, name: nm, keyed: X.hasKey(), all: S.ta, onAll: function () { if (S.cik === cik) keep({ ta: true }); }, load: function (path) { return keyedOrDemo(path).then(function (r) { return S.cik === cik ? r : null; }); } }); });
  }

  /* ---- X-17 people (people.js): officers and directors, pay versus performance, trading plans, Form 144 ---- */
  function peopleTab() {
    if (!window.ProvenancePeople) return;
    var cik = S.cik, a = S.as_of;
    window.ProvenancePeople.render($('pane-people'), { cik: cik, d: S.d, keyed: X.hasKey(), has: apiHas, name: orgName, ask: chatLink, section: S.sec, onSection: function (k) { if (S.cik === cik) keep({ sec: k }); },
      load: function (path) { return keyedOrDemo(path + (a ? '?as_of=' + a : '')).then(function (r) { return S.cik === cik ? r : null; }); } });
  }

  /* ---- X-04 ownership: 13F, insiders (Forms 3/4/5), 5% holders ---- */
  function ownershipTab() {
    var d = S.d, cik = S.cik, pane = $('pane-ownership'), cur = (d.company || {}).reporting_currency || 'USD';
    var own = el('section', { id: 'ownership', class: 'ws-sec', 'aria-labelledby': 'own-h' }, [
      el('div', { class: 'ov-h' }, [el('h3', { id: 'own-h', text: 'Institutional holders (13F)' })]), el('p', { class: 'muted small', id: 'own-when' }),
      el('div', { class: 'own-nums', id: 'own-nums' }), el('p', { class: 'own-flag', id: 'own-flag', hidden: 'hidden' }),
      el('div', { class: 'tw' }, [el('table', { class: 'own-table', id: 'own-table' })]), el('p', { class: 'muted small', id: 'own-more', hidden: 'hidden' }), el('p', { class: 'notes small muted', id: 'own-notes' })]);
    var ins = el('section', { id: 'insiders', class: 'ws-sec', 'aria-labelledby': 'ins-h' }, [el('div', { class: 'ov-h' }, [el('h3', { id: 'ins-h', text: 'Insider transactions (Forms 3, 4, 5)' }), el('a', { class: 'linkish', href: '/insiders/', text: 'Screen all companies' })]), el('p', { class: 'muted small', text: 'Information, not signals. Not investment advice.' }), el('p', { class: 'muted', text: 'Loading…' })]);
    var big = el('section', { id: 'above5', class: 'ws-sec', 'aria-labelledby': 'big-h' }, [el('div', { class: 'ov-h' }, [el('h3', { id: 'big-h', text: 'Holders above 5% (Schedules 13D and 13G)' })]), el('p', { class: 'muted', text: 'Loading…' })]);
    // Q-07 activist stakes (Schedule 13D): a lazy module; hidden while the endpoint is not on the server
    var actHead = el('div', { class: 'ov-h' }, [el('h3', { id: 'act-h', text: 'Activist stakes (Schedule 13D)' }), el('a', { class: 'linkish', href: '/activists/', text: 'New stakes at all companies' })]);
    var act = el('section', { id: 'activists', class: 'ws-sec', 'aria-labelledby': 'act-h' }, [actHead, el('p', { class: 'muted', text: 'Loading…' })]);
    // a section list (PM, 25 Nov): five sections make a long tab; each link jumps to its section (the same anchors as the
    // deep links), a count where one is known; sticky on phones only; nothing collapses
    var nav = el('nav', { class: 'pp-nav own-nav', 'aria-label': 'Ownership sections' }, [['ownership', '13F holders'], ['insiders', 'Insiders'], ['above5', 'Above 5%'], ['funds', 'Fund holdings'], ['activists', 'Activists'], ['ftd', 'Fails to deliver']].map(function (x) {
      return el('a', { href: '?c=' + cik + '&tab=ownership#' + x[0], 'data-s': x[0], on: { click: function (e) { var t = $(x[0]); if (e.metaKey || e.ctrlKey || !t) return; e.preventDefault(); t.scrollIntoView({ block: 'start', behavior: 'smooth' }); } } }, [x[1], el('span', { class: 'own-n' })]);
    }));
    var navCount = function (id, n) { var a = nav.querySelector('[data-s="' + id + '"] .own-n'); if (a) a.textContent = n == null ? '' : count(n); };
    var navSync = function () { [].forEach.call(nav.children, function (a) { var t = $(a.getAttribute('data-s')); a.hidden = !t || t.hidden; }); };
    if (d.ownership && d.ownership.holders_count != null) navCount('ownership', d.ownership.holders_count);
    // Q-05 fund holders (Form N-PORT): a lazy module beside 13F and 13D/G; ten rows, more on request, sorted by the API
    var fhHead = el('div', { class: 'ov-h' }, [el('h3', { id: 'fh-h', text: 'Fund holders (Form N-PORT)' })]);
    var fh = el('section', { id: 'funds', class: 'ws-sec', 'aria-labelledby': 'fh-h' }, [fhHead, el('p', { class: 'muted', text: 'Loading…' })]);
    var fhDraw = function (sort) { lz('/app/funds.js', 'prvFunds').then(function (F) { var at = { sort: sort, asOf: S.as_of }; return F.load(cik, at).then(function (r) { if (S.tab !== 'ownership' || S.cik !== cik) return; F.block(fh, r, { head: fhHead, sort: sort, onSort: fhDraw, name: orgName, onCount: function (n) { navCount('funds', n); }, more: function (off) { return F.load(cik, Object.assign({}, at, { offset: off, limit: 25 })); } }); navSync(); }); }).catch(function () { fh.hidden = true; navSync(); }); };
    // Insider trades also holds the trading plans (10b5-1) and Form 144 notices (owner and PM, 22 Dec: from People)
    var insX = el('div', { class: 'ins-x' });
    pane.replaceChildren(nav, own, ins, insX, big, fh, act);
    if (window.ProvenancePeople && window.ProvenancePeople.insiders) window.ProvenancePeople.insiders(insX, { cik: cik, d: d, keyed: X.hasKey(), has: apiHas, name: orgName, ask: chatLink,
      load: function (path) { return keyedOrDemo(path + (S.as_of ? '?as_of=' + S.as_of : '')).then(function (r) { return S.cik === cik ? r : null; }); } });
    fhDraw('value');
    var actDraw = function (all) { ac().then(function (A) { return A.load('/v1/companies/' + cik + '/activists?status=' + (all ? 'all' : 'current') + (S.as_of ? '&as_of=' + S.as_of : '')).then(function (r) { if (S.tab !== 'ownership' || S.cik !== cik) return; A.block(act, r, { head: actHead, all: all, onAll: actDraw }); navSync(); if (actLink && !act.hidden) { actLink = false; anchor(act); } }); }).catch(function () { act.hidden = true; }); };
    // a deep link (#activists, from /activists/) keeps the section in view while the sections above it load, until the
    // reader scrolls, taps or types, or for 4 s at most
    var anchor = function (sec) {
      var keep = function () { sec.scrollIntoView({ block: 'start' }); }, ro = new ResizeObserver(keep), ev = ['wheel', 'touchstart', 'keydown', 'mousedown'];
      var stop = function () { ro.disconnect(); ev.forEach(function (e) { removeEventListener(e, stop, true); }); };
      keep(); ro.observe(pane); ev.forEach(function (e) { addEventListener(e, stop, true); }); setTimeout(stop, 4000);
    };
    actDraw(false);
    // Q-06 fails to deliver: a lazy module, after the activist stakes; 3 and 6 months come from the API's default 180
    // days to the latest settlement date, 1 year asks for the 365 days before that date
    var ftdHead = el('div', { class: 'ov-h' }, [el('h3', { id: 'ftd-h', text: 'Fails to deliver (SEC)' })]);
    var ftd = el('section', { id: 'ftd', class: 'ws-sec', 'aria-labelledby': 'ftd-h' }, [ftdHead, el('p', { class: 'muted', text: 'Loading…' })]);
    pane.appendChild(ftd);
    var ftdLast = null, ftdDraw = function (range) {
      var since = range === '1y' && ftdLast ? new Date(Date.parse(ftdLast) - 365 * 864e5).toISOString().slice(0, 10) : null;
      lz('/app/ftd.js', 'prvFtd').then(function (F) { return F.load(cik, { since: since, asOf: S.as_of }).then(function (r) {
        if (S.tab !== 'ownership' || S.cik !== cik) return;
        var rows = [].concat.apply([], ((r.b || {}).data || []).map(function (g) { return g.rows || []; })), d = rows.map(function (x) { return x.settlement_date; }).sort().pop(); if (d) ftdLast = d;
        F.block(ftd, r, { head: ftdHead, range: range, onRange: ftdDraw, asOf: S.as_of });
        navSync(); if (ftdLink && !ftd.hidden) { ftdLink = false; anchor(ftd); } // a deep link (#ftd, from /docs/flags/)
      }); }).catch(function () { ftd.hidden = true; });
    };
    ftdDraw('3m');
    if (d.ownership) companyLower().then(function (L) {
      if (!L || S.tab !== 'ownership') return;
      window.CompanyPage.cur = cur; L.ownership(d); var more = $('own-more'); if (more) more.hidden = true;
      // ten holders first so insiders and 5% holders show on the first screen; the rest on request
      var trs = [].slice.call(document.querySelectorAll('#own-table tbody tr'));
      if (trs.length > 10) {
        trs.slice(10).forEach(function (r) { r.classList.add('more-row'); r.hidden = true; });
        var b = el('button', { type: 'button', class: 'linkish', text: 'Show all ' + trs.length + ' holders', on: { click: function () { trs.forEach(function (r) { r.hidden = false; }); b.remove(); } } });
        $('own-table').parentNode.after(b);
      }
    });
    else own.replaceChildren(own.firstChild, el('p', { class: 'muted', text: S.as_of ? '13F holdings show for the latest quarter only, not for a past date.' : 'No 13F holders matched yet.' }));
    var asq = S.as_of ? '&as_of=' + S.as_of : '';
    keyedOrDemo('/v1/companies/' + cik + '/insider-transactions?limit=' + (X.hasKey() ? 40 : 10) + asq).then(function (r) {
      if (S.tab !== 'ownership' || S.cik !== cik) return;
      var rows = r.ok && r.body && r.body.data || [];
      var body = rows.map(function (t) {
        var sell = t.acquired_disposed === 'D', open = /open-market/.test(t.trans_code_label || '');
        // the Form 4 sits under the transaction (no Filing column): the card fits beside the 13F holders; phones stack the row
        return el('tr', {}, [el('td', { class: 'ins-d', text: day(t.trans_date) }), el('th', { scope: 'row' }, [t.owner_name, el('span', { class: 'muted small ins-role', title: t.role || '', text: t.role || '' })]),
          el('td', { class: 'ins-t' }, [el('span', { class: 'ins-tl', text: (t.trans_code_label || t.trans_code || '').replace(/^./, function (c) { return c.toUpperCase(); }) }), t.is_derivative ? el('span', { class: 'tag', text: 'derivative' }) : null, t.plan_10b5_1 ? el('span', { class: 'tag', title: 'Made under a Rule 10b5-1 trading plan set up in advance', text: '10b5-1 plan' }) : null,
            t.plan_purchase ? el('a', { class: 'tag', href: '/docs/flags/#plan-purchase', title: 'The filing says it was bought under a plan (an employee or director purchase plan, a plan trust or dividend reinvestment)', text: 'Plan purchase' }) : t.plan_inferred ? el('a', { class: 'tag', href: '/docs/flags/#plan-inferred', title: 'A fraction of a share under 100 shares, as plan purchases usually are; the filing does not say so', text: 'Likely plan purchase (not stated)' }) : null, // F-03f/g, as on /insiders/
            ARCHIVE.test(t.source_url || '') ? el('a', { class: 'ins-f', href: t.source_url, target: '_blank', rel: 'noopener', text: 'Form ' + t.form_type + ' ↗' }) : null]),
          el('td', { class: 'n ins-s' + (open ? (sell ? ' down' : ' up') : ''), 'data-l': 'Shares' }, [(sell ? '−' : '+') + count(t.shares || 0)]), el('td', { class: 'n opt2', text: t.price != null ? money(t.price, 'USD', 2).replace(/\.00$/, '') : '—' }),
          el('td', { class: 'n ins-v', 'data-l': 'Value' }, [t.value != null ? money(t.value, 'USD') : '—']), el('td', { class: 'n muted opt2', text: t.shares_after != null ? count(t.shares_after) : '—' })]);
      });
      body.forEach(function (tr, i) { if (i >= 8) { tr.hidden = true; tr.classList.add('more-row'); } });
      var allIns = body.length > 8 ? el('button', { type: 'button', class: 'linkish', text: 'Show all ' + body.length, on: { click: function () { body.forEach(function (tr) { tr.hidden = false; }); allIns.remove(); } } }) : null;
      ins.replaceChildren.apply(ins, [ins.firstChild, ins.children[1], rows.length ? el('div', { class: 'tw' }, [el('table', { class: 'ov-table ins-table' }, [el('thead', {}, [el('tr', {}, ['Date', 'Insider', 'Transaction', 'Shares', 'Price', 'Value', 'Held after'].map(function (h, i) { return el('th', { scope: 'col', class: (i >= 3 && i <= 6 ? 'n' : '') + (i === 4 || i === 6 ? ' opt2' : ''), text: h }); }))]), el('tbody', {}, body)])])
        : demoSpent(r) ? demoNote('Insider transactions', demoSpent(r)) : el('p', { class: 'muted', text: r.ok ? 'No insider transactions in the filings loaded.' : 'Insider transactions are unavailable right now.' }),
        allIns, !X.hasKey() && rows.length ? el('p', { class: 'muted small', text: 'The ten most recent; a free key shows more.' }) : null].filter(Boolean));
    });
    // /holders takes as_of and below only (AV-2 refuses any other parameter); the demo cap is the server's
    keyedOrDemo('/v1/companies/' + cik + '/holders' + (S.as_of ? '?as_of=' + S.as_of : '')).then(function (r) {
      if (S.tab !== 'ownership' || S.cik !== cik) return;
      var rows = r.ok && r.body && r.body.data || [];
      if (r.ok && !((r.body || {}).meta || {}).has_more) navCount('above5', rows.length);
      big.replaceChildren(big.firstChild, rows.length ? el('div', { class: 'tw' }, [el('table', { class: 'ov-table big-table' }, [el('thead', {}, [el('tr', {}, ['Holder', '% of class', 'Shares', 'Filing, as of'].map(function (h, i) { return el('th', { scope: 'col', class: i === 1 || i === 2 ? 'n' : '', text: h }); }))]),
        // four columns so the card fits beside the 13F holders: the type under the name, the date with the filing
        el('tbody', {}, rows.map(function (h) { var f = h.filing || {}; return el('tr', {}, [el('th', { scope: 'row' }, [orgName(h.name), h.holder_type_label ? el('span', { class: 'muted small ins-role', text: h.holder_type_label }) : null]), el('td', { class: 'n big-p' }, [h.percent != null ? pct(h.percent) : '—']), el('td', { class: 'n big-s' }, [h.shares != null ? count(h.shares) : '—']), el('td', { class: 'big-f' }, [ARCHIVE.test(f.source_url || '') ? el('a', { href: f.source_url, target: '_blank', rel: 'noopener', text: (f.form_type || h.schedule || 'Filing').replace(/^SCHEDULE /, '') + ' ↗' }) : (h.schedule || ''), el('span', { class: 'muted', text: ' ' + day(h.event_date) })])]); }))])])
        : demoSpent(r) ? demoNote('Holders above 5%', demoSpent(r)) : el('p', { class: 'muted', text: r.ok ? 'No 13D or 13G filings above 5% in the filings loaded.' : '5% holders are unavailable right now.' }));
    });
  }

  /* ---- X-03 segments: stacked bars over the report's years, then the company page's table ---- */
  function segmentsTab() {
    var d = S.d, pane = $('pane-segments'), cur = (d.company || {}).reporting_currency || 'USD';
    var stack = el('div', { class: 'chart-host seg-stack' });
    var sec = el('section', { id: 'segments', class: 'ws-sec', 'aria-labelledby': 'seg-h' }, [el('div', { class: 'ov-h' }, [el('h3', { id: 'seg-h', text: 'Segments' })]), el('p', { class: 'muted small', id: 'seg-from' }),
      el('div', { class: 'seg-btns', id: 'seg-kinds', role: 'tablist', 'aria-label': 'Segment breakdown' }), el('div', { class: 'seg-btns', id: 'seg-metrics', role: 'group', 'aria-label': 'Figure' }),
      stack, el('div', { class: 'tw fin-wrap', id: 'seg-table' }), el('p', { class: 'notes small muted', id: 'seg-notes' })]);
    pane.replaceChildren(sec);
    if (!d.segments || !(d.segments.kinds || []).length) { sec.replaceChildren(sec.firstChild, el('p', { class: 'muted', text: d.segments && d.segments.hidden_reason ? 'No segment breakdown to show for the latest report.' : 'No segments tagged in the latest annual report.' })); return; }
    companyLower().then(function (L) {
      if (!L || S.tab !== 'segments') return;
      window.CompanyPage.cur = cur; L.segments(d);
      var draw = function () {
        var kb = [].slice.call(document.querySelectorAll('#seg-kinds button')), ki = Math.max(0, kb.findIndex(function (b) { return b.getAttribute('aria-selected') === 'true'; }));
        var mb = [].slice.call(document.querySelectorAll('#seg-metrics button')), mi = mb.findIndex(function (b) { return b.getAttribute('aria-pressed') === 'true'; });
        var K = d.segments.kinds[ki], metrics = Object.keys(K.metrics || {}), m = mi > -1 ? metrics[mi] : (metrics.indexOf('revenue') > -1 ? 'revenue' : metrics[0]);
        stackChart(stack, K, m, cur);
      };
      draw(); new MutationObserver(draw).observe($('seg-table'), { childList: true });
    });
  }
  // a segment keeps its colour wherever it appears: its slot comes from its size in the latest year of the kind's main
  // figure (revenue where reported), so changing the figure or the year never repaints it; past eight, the rest fold into Other
  function segSlots(K) {
    var ms = Object.keys(K.metrics || {}), base = ms.indexOf('revenue') > -1 ? 'revenue' : ms[0], last = (K.periods || [])[0], slot = {};
    var v = function (g) { return ((g.values || {})[base] || {})[last] || 0; };
    (K.segments || []).slice().sort(function (a, b) { return v(b) - v(a); }).forEach(function (g, i) { slot[g.label] = i < 8 ? i : 8; });
    return slot;
  }
  function stackChart(host, K, m, cur) {
    var per = (K.periods || []).slice().reverse(), slot = segSlots(K), val = function (g, p) { var x = ((g.values || {})[m] || {})[p]; return x > 0 ? x : 0; };
    var items = [], other = null;
    (K.segments || []).forEach(function (g) {
      if (!per.some(function (p) { return val(g, p) > 0; })) return;
      if (slot[g.label] < 8) { items.push({ label: g.label, k: slot[g.label], v: function (p) { return val(g, p); } }); return; }
      if (!other) { other = { label: 'Other', k: 8, n: 0, gs: [] }; other.v = function (p) { return other.gs.reduce(function (a, x) { return a + val(x, p); }, 0); }; items.push(other); }
      other.gs.push(g); other.n++; other.label = 'Other (' + other.n + ')';
    });
    host.textContent = ''; if (!per.length || !items.length) return;
    items.sort(function (a, b) { return a.k - b.k; }); // the largest at the bottom of each bar
    var cls = function (it) { return 'stk ' + (it.k < 8 ? 'k' + it.k : 'other'); };
    var W = Math.max(320, host.clientWidth || 700), H = 220, padL = 56, padB = 26, padT = 10, legendW = W < 600 ? 0 : 190, labW = legendW ? 96 : 0;
    var tot = per.map(function (p) { return items.reduce(function (a, it) { return a + it.v(p); }, 0); }), hi = Math.max.apply(null, tot) || 1;
    var svg = sv('svg', { viewBox: '0 0 ' + W + ' ' + H, width: W, height: H, class: 'ws-chart', role: 'img', 'aria-label': 'Segment ' + m.replace(/_/g, ' ') + ' stacked by year' });
    var plotW = W - padL - legendW - labW - 10, step = plotW / per.length, bw = Math.min(64, step * 0.6), y = function (v) { return padT + (H - padT - padB) * (1 - v / hi); };
    [0, .5, 1].forEach(function (f) { svg.appendChild(sv('line', { x1: padL, x2: padL + plotW, y1: y(hi * f), y2: y(hi * f), class: 'grid' })); svg.appendChild(sv('text', { x: padL - 6, y: y(hi * f) + 4, 'text-anchor': 'end', class: 'axis' }, f ? money(hi * f, cur, 0) : '0')); });
    per.forEach(function (p, i) {
      var x = padL + i * step + (step - bw) / 2, acc = 0, lastBar = i === per.length - 1, prevLab = -99;
      items.forEach(function (it) {
        var v = it.v(p); if (!(v > 0)) return;
        var y1 = y(acc + v), h = Math.max(1, y(acc) - y1), r = sv('rect', { x: x, y: y1, width: bw, height: h, class: cls(it), 'data-s': it.label, 'data-p': lastBar ? 'last' : String(i) });
        r.appendChild(sv('title', {}, it.label + ', year to ' + day(p) + ': ' + money(v, cur))); svg.appendChild(r);
        // direct label on the latest bar where the segment is tall enough and clear of the one above
        if (lastBar && labW && h >= 13) { var ty = y1 + h / 2 + 4; if (Math.abs(ty - prevLab) >= 13) { prevLab = ty; svg.appendChild(sv('text', { x: x + bw + 6, y: ty, class: 'axis seglab' }, it.label.length > 13 ? it.label.slice(0, 12) + '…' : it.label)); } }
        acc += v;
      });
      svg.appendChild(sv('text', { x: x + bw / 2, y: H - 8, 'text-anchor': 'middle', class: 'axis' }, day(p).replace(/^\d+ /, '')));
    });
    var top = items.slice().reverse(); // the legend reads the stack from the top down
    if (legendW) top.forEach(function (it, j) { var ly = padT + 4 + j * 22; svg.appendChild(sv('rect', { x: W - legendW, y: ly, width: 10, height: 10, class: cls(it) })); svg.appendChild(sv('text', { x: W - legendW + 16, y: ly + 9, class: 'axis lg', 'data-lg': it.label }, it.label.length > 26 ? it.label.slice(0, 25) + '…' : it.label)); });
    host.appendChild(svg);
    if (!legendW) host.appendChild(el('ul', { class: 'seg-legend', 'aria-label': 'Segments, top of each bar first' }, top.map(function (it) { return el('li', { 'data-lg': it.label }, [el('i', { class: 'sw ' + (it.k < 8 ? 'k' + it.k : 'other') }), it.label]); })));
  }

  /* ---- X-06 compare: up to five companies, each in its own currency; growth indexed, never summed ---- */
  var cmpCache = {};
  function overviewOf(cik) {
    var key = cik + '|' + (S.as_of || '') + '|' + (X.hasKey() ? 'k' : 'p');
    if (cmpCache[key]) return cmpCache[key];
    var qs = S.as_of ? '?as_of=' + S.as_of : '';
    cmpCache[key] = X.raw((X.hasKey() ? '/v1/companies/' : '/v1/public/companies/') + cik + '/overview' + qs).then(function (r) { return r.ok ? r.body : (X.hasKey() ? X.raw('/v1/public/companies/' + cik + '/overview' + qs).then(function (r2) { return r2.ok ? r2.body : null; }) : null); });
    return cmpCache[key];
  }
  var CMP = [['revenue', 'Revenue', 'v'], ['revenue', 'Revenue growth, latest year', 'yoy'], ['revenue', 'Revenue CAGR', 'cagr'], ['operating_income', 'Operating income', 'v'], ['operating_margin', 'Operating margin', 'r'], ['net_income', 'Net income', 'v'], ['net_margin', 'Net margin', 'r'], ['free_cash_flow', 'Free cash flow', 'v'], ['total_assets', 'Total assets', 'v'], ['return_on_equity', 'Return on equity', 'r']];
  function compareTab() {
    var pane = $('pane-compare'), ciks = [S.cik].concat(S.cmp), my = ++seq2;
    var add = el('button', { type: 'button', class: 'btn small', text: ciks.length < 5 ? '+ Add a company' : 'Five companies at most', on: { click: function () { palette('compare'); } } }); if (ciks.length >= 5) add.disabled = true;
    // X-19: the suggested peers not already here, ranked ones first
    var sug = peerList(S.d).filter(function (p) { return p.ranked !== false && (X.hasKey() || p.is_public_page !== false); }).map(function (p) { return String(parseInt(p.cik, 10)); }).filter(function (c) { return ciks.indexOf(c) < 0; }).slice(0, 5 - ciks.length);
    var addPeers = sug.length ? el('button', { type: 'button', class: 'btn small', title: 'Same industry, nearest in revenue', text: '+ Add ' + sug.length + (sug.length === 1 ? ' peer' : ' peers'), on: { click: function () { S.cmp = S.cmp.concat(sug).slice(0, 4); go('compare'); } } }) : null;
    pane.replaceChildren(el('div', { class: 'ch-bar' }, [el('span', { class: 'muted small', text: 'Up to five companies, each in the currency it reports in.' }), el('span', { class: 'ch-acts' }, [addPeers, add, el('button', { type: 'button', class: 'btn small', text: 'Copy link', on: { click: function (e) { try { navigator.clipboard.writeText(location.href); e.target.textContent = 'Copied'; } catch (x) {} } } })])]), el('p', { class: 'muted', text: 'Loading…' }));
    Promise.all(ciks.map(overviewOf)).then(function (list) {
      if (my !== seq2 || S.tab !== 'compare') return;
      var cos = list.map(function (d, i) { return { cik: ciks[i], d: d }; });
      var curs = cos.filter(function (c) { return c.d; }).map(function (c) { return c.d.company.reporting_currency || 'USD'; }), mixed = curs.some(function (c) { return c !== curs[0]; });
      var head = el('tr', {}, [el('th', { scope: 'col', text: '' })].concat(cos.map(function (c, i) {
        var nm = c.d ? (c.d.company.display_name || c.d.company.legal_name) : 'CIK ' + c.cik + ' (not available' + (X.hasKey() ? ')' : ' without a key)');
        // the month the latest fiscal year actually ended (QA F-002: a company that moved its year end keeps the old month on its record)
        var ly = c.d && (c.d.years || []).filter(function (y) { return y.period_end; }).slice(-1)[0], MON3 = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
        var fye = ly ? 'FY ends ' + MON3[+ly.period_end.slice(5, 7) - 1] : c.d && c.d.company.fiscal_year_end_month ? 'FY ends ' + String(c.d.company.fiscal_year_end_month).slice(0, 3) : null;
        return el('th', { scope: 'col', class: 'n cmp-h' }, [el('a', { href: '/app/?c=' + c.cik, text: c.d && c.d.company.ticker || nm, title: nm }), c.d ? el('span', { class: 'chip', text: c.d.company.reporting_currency || 'USD' }) : null,
          i ? el('button', { type: 'button', class: 'x', 'aria-label': 'Remove ' + nm, text: '×', on: { click: function () { S.cmp = S.cmp.filter(function (x) { return x !== c.cik; }); go('compare'); } } }) : null, fye ? el('span', { class: 'muted small cmp-fye', text: fye }) : null]);
      })));
      var body = CMP.map(function (row) {
        return el('tr', {}, [el('th', { scope: 'row', text: row[1] })].concat(cos.map(function (c) {
          if (!c.d) return el('td', { class: 'n muted', text: '—' });
          var saved = S.d; S.d = c.d; var sr = series(row[0]); S.d = saved;
          var cur = c.d.company.reporting_currency || 'USD';
          if (!sr || !sr.pts.length) return el('td', { class: 'n muted', title: 'not reported', text: '—' });
          var a = sr.pts[sr.pts.length - 1], b = sr.pts[sr.pts.length - 2], f = sr.pts[0];
          if (row[2] === 'yoy') { var kc = kfChange(c.d, row[0]), g = kc !== undefined ? kc : b ? yoyOf(b.v, b.info.period_end, a.v, a.info.period_end) : null; return el('td', { class: 'n ' + tone('revenue', g), text: pct(g, true) }); }
          if (row[2] === 'cagr') { var cg = f !== a ? cagrOf(f.v, f.info.period_end, f.info.quality_status, a.v, a.info.period_end, a.info.quality_status) : null; return el('td', { class: 'n muted', title: cg ? f.x + ' to ' + a.x : null, text: cg ? pct(cg.pct, true) + ' (' + spanText(cg.years) + ')' : '—' }); }
          return el('td', { class: 'n' }, [door(fmtv(a.v, sr.unit, cur), a.info), el('span', { class: 'muted small', text: ' ' + a.x })]);
        })));
      });
      var table = el('div', { class: 'tw' }, [el('table', { class: 'ov-table cmp-table' }, [el('thead', {}, [head]), el('tbody', {}, body)])]);
      var g = el('div', { class: 'chart-host' }), m = el('div', { class: 'chart-host' });
      pane.replaceChildren.apply(pane, [pane.firstChild,
        mixed ? el('p', { class: 'ws-note cmp-banner', role: 'note', text: 'These companies report in different currencies (' + curs.filter(function (c, i, a) { return a.indexOf(c) === i; }).join(', ') + '). Each figure is in its company’s own currency; only growth and margins are compared, and nothing is summed or converted.' }) : null,
        table, el('div', { class: 'cmp-charts' }, [el('section', { class: 'ws-sec' }, [el('h3', { text: 'Revenue, indexed to 100 at the first year shown' }), g]), el('section', { class: 'ws-sec' }, [el('h3', { text: 'Operating margin' }), m])]),
        el('p', { class: 'muted small', text: 'Fiscal years as each company defines them, aligned by fiscal-year number. Click any figure for its filing.' + fyGap(cos) })].filter(Boolean)); // a null child prints "null"
      multiLine(g, cos, 'revenue', true); multiLine(m, cos, 'operating_margin', false);
    });
  }
  var seq2 = 0;
  // when fiscal years end more than three months apart, say so with the real nearest example
  function fyGap(cos) {
    var ends = cos.filter(function (c) { return c.d && (c.d.years || []).length; }).map(function (c) { var y = c.d.years[c.d.years.length - 1]; return { c: c, y: y, m: +String(y.period_end).slice(5, 7) }; });
    if (ends.length < 2) return '';
    var base = ends[0], far = null, gap = 0;
    ends.slice(1).forEach(function (e) { var d = Math.abs(e.m - base.m); d = Math.min(d, 12 - d); if (d > gap) { gap = d; far = e; } });
    if (!far || gap <= 3) return '';
    var nm = far.c.d.company.display_name || far.c.d.company.legal_name;
    return ' Fiscal years end in different months: ' + nm + '\u2019s ' + far.y.fiscal_label + ' ended ' + day(far.y.period_end).replace(/^\d+ /, '') + ', ' + (base.c.d.company.display_name || '') + '\u2019s ' + base.y.fiscal_label + ' ended ' + day(base.y.period_end).replace(/^\d+ /, '') + '.';
  }
  function multiLine(host, cos, metric, indexed) {
    var lines = cos.filter(function (c) { return c.d; }).map(function (c, i) {
      var saved = S.d; S.d = c.d; var sr = series(metric); S.d = saved; if (!sr || !sr.pts.length) return null;
      var pts = sr.pts.map(function (p) { return { fy: parseInt(String(p.x).replace(/\D/g, ''), 10), v: p.v }; }).filter(function (p) { return isFinite(p.fy); });
      if (indexed) { var b = pts.filter(function (p) { return p.v > 0; })[0]; if (!b) return null; pts = pts.filter(function (p) { return p.fy >= b.fy; }).map(function (p) { return { fy: p.fy, v: 100 * p.v / b.v }; }); }
      return { label: c.d.company.ticker || c.d.company.display_name, pts: pts, k: i };
    }).filter(Boolean);
    host.textContent = ''; if (!lines.length) { host.appendChild(el('p', { class: 'muted', text: 'Nothing to chart.' })); return; }
    var fys = []; lines.forEach(function (l) { l.pts.forEach(function (p) { if (fys.indexOf(p.fy) < 0) fys.push(p.fy); }); }); fys.sort();
    var vals = []; lines.forEach(function (l) { l.pts.forEach(function (p) { vals.push(p.v); }); });
    var lo = Math.min(indexed ? 100 : 0, Math.min.apply(null, vals)), hi = Math.max.apply(null, vals); if (hi === lo) hi = lo + 1;
    var W = Math.max(300, host.clientWidth || 600), H = 220, padL = 44, padR = 60, padT = 10, padB = 22;
    var x = function (fy) { return padL + (fys.length < 2 ? 0 : (fys.indexOf(fy)) * (W - padL - padR) / (fys.length - 1)); }, y = function (v) { return padT + (H - padT - padB) * (hi - v) / (hi - lo); };
    var svg = sv('svg', { viewBox: '0 0 ' + W + ' ' + H, width: W, height: H, class: 'ws-chart', role: 'img', 'aria-label': (indexed ? 'Revenue indexed to 100' : 'Operating margin') + ': ' + lines.map(function (l) { var e = l.pts[l.pts.length - 1]; return l.label + ' ' + (indexed ? Math.round(e.v) : pct(e.v)) + ' in FY' + e.fy; }).join('; ') });
    [lo, (lo + hi) / 2, hi].forEach(function (v) { svg.appendChild(sv('line', { x1: padL, x2: W - padR, y1: y(v), y2: y(v), class: 'grid' })); svg.appendChild(sv('text', { x: padL - 6, y: y(v) + 4, 'text-anchor': 'end', class: 'axis' }, indexed ? String(Math.round(v)) : pct(v))); });
    fys.forEach(function (fy, i) { if (i % Math.ceil(fys.length / 6) === 0 || i === fys.length - 1) svg.appendChild(sv('text', { x: x(fy), y: H - 6, 'text-anchor': 'middle', class: 'axis' }, "'" + String(fy).slice(2))); });
    var ends = [];
    lines.forEach(function (l) {
      svg.appendChild(sv('path', { d: l.pts.map(function (p, j) { return (j ? 'L' : 'M') + x(p.fy).toFixed(1) + ' ' + y(p.v).toFixed(1); }).join(' '), class: 'line c' + l.k }));
      var e = l.pts[l.pts.length - 1]; ends.push({ l: l, x: x(e.fy) + 6, y: y(e.v) + 4 });
    });
    // end labels never overlap: keep at least 12px between them, in order down the chart
    ends.sort(function (a, b) { return a.y - b.y; }).forEach(function (e, i, a) { if (i && e.y - a[i - 1].y < 12) e.y = a[i - 1].y + 12; svg.appendChild(sv('text', { x: e.x, y: e.y, class: 'axis lg c' + e.l.k }, e.l.label)); });
    host.appendChild(svg);
  }

  /* ---- empty state: the showcase companies, opened in the workspace ---- */
  function showEmpty() {
    $('company').hidden = true; $('ws-empty').hidden = false; S.d = null;
    document.title = 'Explorer · Provenance';
    landing();
  }
  /* the landing: showcase companies with live figures, recent companies, the screener's top three */
  var RKEY = 'prv_ws_recent';
  function recent(add) {
    var list = []; try { list = JSON.parse(localStorage.getItem(RKEY) || '[]').filter(function (r) { return r && /^\d{1,10}$/.test(r.cik); }); } catch (e) {}
    if (add) { list = [add].concat(list.filter(function (r) { return r.cik !== add.cik; })).slice(0, 8); try { localStorage.setItem(RKEY, JSON.stringify(list)); } catch (e) {} }
    return list;
  }
  var landed = false;
  function landing() {
    var host = $('ws-landing'); if (!host || landed || $('explore').hidden) return; landed = true; // only when Explore is showing
    var cards = el('ul', { class: 'land-cards' }), rec = recent();
    host.replaceChildren.apply(host, [
      el('p', { class: 'land-k' }, [el('kbd', { text: '⌘K' }), ' or ', el('kbd', { text: '/' }), ' jumps to any company, tab, metric or date. Every figure opens its filing.']),
      el('section', { 'aria-labelledby': 'land-sc' }, [el('div', { class: 'ov-h' }, [el('h3', { id: 'land-sc', text: 'Showcase companies' }), el('span', { class: 'muted small', text: X.hasKey() ? '' : 'Open with no key' })]), cards]),
      rec.length ? el('section', { 'aria-labelledby': 'land-rec' }, [el('h3', { id: 'land-rec', text: 'Recent' }), el('p', { class: 'land-rec' }, rec.map(function (r) { return el('a', { class: 'chip', href: '/app/?c=' + r.cik, text: r.name, on: { click: function (e) { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); window.Workspace.open(r.cik); } } } }); }))]) : null,
      el('section', { 'aria-labelledby': 'land-top', class: 'land-top' }, [el('div', { class: 'ov-h' }, [el('h3', { id: 'land-top', text: 'Largest by revenue, ' + (new Date().getFullYear() - 1) }), el('a', { class: 'linkish', href: '/app/?sm=revenue&sy=' + (new Date().getFullYear() - 1) + '#screener', text: 'Open the screener' })]), el('p', { class: 'muted', text: 'Loading…' })])].filter(Boolean));
    // P1-10: the cards come from the showcase list alone (it carries each company's latest annual revenue with its
    // filing), one request shared with app.js; no /overview per card
    (window.prvPubCos || (window.prvPubCos = X.raw('/v1/public/companies').then(function (r) { return r.ok ? r.body : null; }))).then(function (b) {
      var cos = b && b.data || [];
      cos.slice(0, 8).forEach(function (c) {
        var cik = String(parseInt(c.cik, 10)), rev = c.latest_annual_revenue;
        cards.appendChild(el('li', {}, [el('a', { class: 'land-card', href: '/app/?c=' + cik, on: { click: function (e) { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); window.Workspace.open(cik); } } } }, [el('b', { text: c.display_name || orgName(c.legal_name) }), el('span', { class: 'muted small', text: [c.ticker, c.exchange].filter(Boolean).join(' · ') })]),
          rev && rev.value != null ? el('p', { class: 'land-fig' }, [el('span', { class: 'muted small', text: 'Revenue, year ended ' + day(rev.period_end) }), el('b', { text: money(rev.value, rev.currency || rev.unit) }),
            // the list's own filed fields (pv c4b9648): YoY only against the year just before, the margin only for the same year
            c.revenue_yoy_pct != null ? el('span', { class: 'small ' + tone('revenue', c.revenue_yoy_pct), text: pct(c.revenue_yoy_pct, true) }) : null,
            c.operating_margin && c.operating_margin.value != null ? el('span', { class: 'muted small', text: 'Op. margin ' + pct(c.operating_margin.value) }) : null]) : null,
          (c.revenue_history || []).length > 1 ? spark(c.revenue_history.map(function (h) { return h.value; })) : null]));
      });
    });
    X.raw('/v1/facts/screen?metric=revenue&year=' + (new Date().getFullYear() - 1) + '&limit=3', X.hasKey() ? null : 'demo').then(function (r) {
      var box = host.querySelector('.land-top'); if (!box) return;
      var rows = r.ok && r.body && r.body.data || [];
      box.replaceChild(rows.length ? el('ol', { class: 'ov-list land-list' }, rows.map(function (x) { var cik = String(parseInt(x.cik, 10)); return el('li', {}, [el('a', { href: '/app/?c=' + cik, text: orgName(x.display_name || x.legal_name), on: { click: function (e) { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); window.Workspace.open(cik); } } } }), el('span', { class: 'muted small', text: x.ticker || '' }), door(money(x.value, (x.unit || 'USD').split('/')[0]), { label: 'Revenue', metric: 'revenue', period_end: x.period_end, form_type: x.form_type, filed_date: x.filed_date, source_url: x.source_url, accession_number: x.accession_number, source_tag: x.source_tag, mapping_version: x.mapping_version, quality_status: x.quality_status })]); })) : demoSpent(r) ? demoNote('The rankings') : el('p', { class: 'muted', text: 'The screen is unavailable right now.' }), box.lastChild);
    });
  }

  /* ---- ⌘K palette (X-10): companies, tabs, metrics, as-of ---- */
  var pal = null;
  var palMode = null;
  function palette(mode) {
    palMode = mode === 'compare' ? 'compare' : null;
    if (pal) { pal.querySelector('input').focus(); return; }
    // Compare's own picker says what it does and offers companies only (owner and PM, 22 Dec)
    var cmpMode = palMode === 'compare';
    var input = el('input', { type: 'search', 'aria-label': cmpMode ? 'Add a company to the comparison' : 'Jump to a company, tab, metric or date', placeholder: cmpMode ? 'Add to comparison: company, ticker or CIK' : 'Company, ticker or CIK · a tab · a metric · "as of 2024-06-30"', autocomplete: 'off', role: 'combobox', 'aria-expanded': 'true', 'aria-controls': 'pal-list' });
    var list = el('ul', { id: 'pal-list', role: 'listbox' }), items = [], sel = 0, timer;
    pal = el('div', { class: 'pal-back', on: { click: function (e) { if (e.target === pal) closePal(); } } }, [el('div', { class: 'pal', role: 'dialog', 'aria-modal': 'true', 'aria-label': cmpMode ? 'Add to comparison' : 'Command palette' }, [input, list, el('p', { class: 'muted small', text: '↑ ↓ to choose · Enter to open · Esc to close' })])]);
    document.body.appendChild(pal); input.focus();
    function render() {
      list.replaceChildren.apply(list, items.map(function (it, i) { var li = el('li', it.fn ? { role: 'option', id: 'pal-' + i, 'aria-selected': String(i === sel) } : { role: 'option', id: 'pal-' + i, 'aria-selected': String(i === sel), 'aria-disabled': 'true', class: 'pal-none' }, [el('span', { text: it.label }), el('span', { class: 'muted small', text: it.hint || '' })]); li.addEventListener('click', function () { sel = i; run(); }); return li; }));
      input.setAttribute('aria-activedescendant', items.length ? 'pal-' + sel : '');
    }
    function local(q) {
      var out = [], ql = q.toLowerCase();
      var a = /^(?:as of\s*)?(\d{4}-\d{2}-\d{2})$/i.exec(q.trim()); if (a) out.push({ label: 'As known on ' + day(a[1]), hint: 'set the workspace date', fn: function () { var o = readURL(); o.cik = S.cik; o.as_of = a[1]; apply(Object.assign({}, S, { as_of: a[1] }), true); } });
      if (/^latest|as of latest/.test(ql) && S.as_of) out.push({ label: 'Latest data', hint: 'clear the workspace date', fn: function () { apply(Object.assign({}, S, { as_of: null }), true); } });
      if (S.d) {
        TABS.forEach(function (t) { var n = t === 'facts' ? 'observations' : t; if (q && n.indexOf(ql) === 0) out.push({ label: 'Go to ' + n.charAt(0).toUpperCase() + n.slice(1), hint: 'tab', fn: function () { go(t); } }); });
        // the newer views by name (polish): each lands on its section, with its state in the address
        var to = function (tab, patch) { return function () { Object.assign(S, patch); go(tab); }; };
        [['What changed', 'Filings: risk factors and MD&A against the last 10-K', function () { S.cho = null; subGo({ tab: 'filings', sec: null, sub: 'changes' }); }], ['Comment letters', 'SEC review letters', to('filings', { sec: 'letters' })],
         ['Private raises', 'this company’s Form D offerings', to('filings', { sec: 'raises' })], ['Private raises screener', 'all Form D offerings, with filters', function () { location.href = '/app/?sv=raises#screener'; }],
         ['Corporate tree', 'Structure: parents and subsidiaries', function () { subGo({ tab: 'connections', sub: 'tree' }); }], ['People', 'officers and pay', to('people', { sec: null })], ['Pay versus performance', 'People', to('people', { sec: 'pay' })],
         ['Trading plans', 'Ownership: insider trades', function () { subGo({ tab: 'ownership', sub: 'plans' }); }], ['Form 144 notices', 'Ownership: insider trades', function () { subGo({ tab: 'ownership', sub: 'sales' }); }], ['Calendar', 'deadlines and dates', to('calendar', {})],
         ['Split-adjusted ' + (S.adj === 'split' ? 'off' : 'on'), 'statements: shares and EPS ' + (S.adj === 'split' ? 'as reported' : 'on the later split basis'), to('statements', { adj: S.adj === 'split' ? 'filed' : 'split' })]]
          .forEach(function (c) { var l = c[0].toLowerCase(); if (q && (l.indexOf(ql) === 0 || (ql.length > 2 && l.indexOf(ql) > -1)) && !out.some(function (x) { return x.label.toLowerCase() === 'go to ' + l; })) out.push({ label: c[0], hint: c[1], fn: c[2] }); });
        var rows = statementRows(); Object.keys(YEARLY).concat(Object.keys(rows)).forEach(function (m) { var lab = YEARLY[m] || rows[m].label; if (q.length > 1 && lab.toLowerCase().indexOf(ql) > -1 && !out.some(function (o) { return o.m === m; })) out.push({ m: m, label: 'Chart ' + lab, hint: 'metric', fn: function () { S.m = S.m.indexOf(m) > -1 ? S.m : [m].concat(S.m).slice(0, 3); go('chart'); } }); });
      }
      // ⌘K "search inside filings" (Q-01): the words go to the Search page, scoped to the open company when there is one
      out = out.slice(0, 5);
      if (q.trim().length > 2) out.push({ label: 'Search inside filings for “' + q.trim() + '”', hint: S.cik ? 'this company’s 10-K, prospectus and 8-K sections' : '10-K, prospectus and 8-K sections we hold', fn: function () { location.href = '/search/?q=' + encodeURIComponent(q.trim()) + (S.cik ? '&cik=' + parseInt(S.cik, 10) : ''); } });
      return out;
    }
    function search(q) {
      items = local(q); sel = 0; render();
      clearTimeout(timer); if (q.trim().length < 2 || /^\d{4}-/.test(q)) return; // compact search takes 2+ characters
      timer = setTimeout(function () {
        var path = (X.hasKey() ? '/v1/companies/search?view=compact&scope=us&limit=8&q=' : '/v1/public/companies/search?view=compact&scope=us&q=') + encodeURIComponent(q.trim()); // AV-10
        // a dropped connection rejects: said as a failed search too, never nothing (QA F-092)
        X.raw(path).catch(function () { return { ok: false, status: 0, body: null }; }).then(function (r) {
          if (input.value !== q) return;
          // a failed company search is said, as one line under the local rows; a 403 is a key wall, said as before (QA sweep)
          if (!r.ok) { items = (palMode === 'compare' ? [] : local(q)).concat(r.status === 403 ? [] : [{ label: 'Company search could not load right now' + (r.status === 429 ? '; try again in a minute' : ''), hint: '' }]); sel = 0; render(); return; }
          var cos = (r.body.data || []).filter(function (c) { return X.hasKey() || c.is_public_page !== false; }).slice(0, 8).map(function (c) { var nm = c.name || c.display_name || c.legal_name, fm = c.matched_former_name || (/former/.test(c.match_type || '') ? c.matched_name : null); return { label: nm ? orgName(nm) : 'CIK ' + c.cik, hint: [c.ticker, c.exchange, 'CIK ' + parseInt(c.cik, 10)].filter(Boolean).join(' · ') + (fm ? ' · formerly ' + orgName(fm) : ''), fn: function () { var ck = String(parseInt(c.cik, 10)); if (palMode === 'compare') { if (ck !== S.cik && S.cmp.indexOf(ck) < 0 && S.cmp.length < 4) S.cmp.push(ck); go('compare'); return; } apply(Object.assign({}, S, { cik: ck, tab: 'overview', as_of: S.as_of }), true); } }; });
          if (!X.hasKey() && !cos.length && /\S/.test(q)) cos.push({ label: 'Connect a key to search every company', hint: 'without a key the Explorer opens the showcase', fn: function () { var k = $('key-input'); if (k) k.focus(); } });
          items = palMode === 'compare' ? cos : cos.concat(local(q)); if (!items.length) items = [{ label: 'No matches', hint: '' }]; sel = 0; render();
        });
      }, 140);
    }
    function run() { var it = items[sel]; if (!it || !it.fn) return; closePal(); it.fn(); }
    input.addEventListener('input', function () { search(input.value); });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') { sel = Math.min(items.length - 1, sel + 1); render(); e.preventDefault(); }
      else if (e.key === 'ArrowUp') { sel = Math.max(0, sel - 1); render(); e.preventDefault(); }
      else if (e.key === 'Enter') { run(); e.preventDefault(); }
      else if (e.key === 'Escape') { closePal(); }
      // a modal: Tab stays in the palette and moves the choice, as the arrows do
      else if (e.key === 'Tab') { if (items.length) { sel = (sel + (e.shiftKey ? items.length - 1 : 1)) % items.length; render(); } e.preventDefault(); }
    });
    search('');
  }
  function closePal() { if (pal) { pal.remove(); pal = null; var b = $('ws-k'); if (b) b.focus(); } }
  document.addEventListener('keydown', function (e) {
    if ((e.metaKey || e.ctrlKey) && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); palette(); }

  });

  // the header's search button and "/" open this jump box on the Explorer (the shell's one listener asks first)
  window.prvSearchHook = function () { if (!pal) palette(); else pal.querySelector('input').focus(); return true; };
  /* ---- wiring ---- */
  function init() {
    var k = $('ws-k'); if (k) k.addEventListener('click', palette);
    // X-15: the Upcoming sub-tab (the calendar) shows once this server has the endpoint
    apiHas(CAL).then(function (y) { calOK = !!y; tabBars(); });
    var asof = $('ws-asof'), clear = $('ws-asof-clear'), btn = $('ws-asof-btn'), pop = $('ws-asof-pop');
    if (asof) {
      asof.max = new Date().toISOString().slice(0, 10);
      btn.addEventListener('click', function () { pop.hidden = !pop.hidden; btn.setAttribute('aria-expanded', String(!pop.hidden)); if (!pop.hidden) asof.focus(); });
      $('ws-asof-go').addEventListener('click', function () { var v = asof.value; pop.hidden = true; btn.setAttribute('aria-expanded', 'false'); if (S.cik && /^\d{4}-\d{2}-\d{2}$/.test(v)) apply(Object.assign({}, S, { as_of: v, asofNote: '' }), true); });
      clear.addEventListener('click', function () { asof.value = ''; pop.hidden = true; btn.setAttribute('aria-expanded', 'false'); if (S.cik) apply(Object.assign({}, S, { as_of: null, asofNote: '' }), true); });
      document.addEventListener('click', function (e) { if (!pop.hidden && !e.target.closest('.ws-asof')) { pop.hidden = true; btn.setAttribute('aria-expanded', 'false'); } });
    }
    var o = readURL(); if (asof && o.as_of) asof.value = o.as_of;
    apply(o, false);
  }
  window.Workspace = { url: function () { return S.cik ? ownURL() : null; }, title: function () { if (S.d && S.d.company) { var c = S.d.company; document.title = (c.display_name || 'Company') + (c.ticker ? ' (' + c.ticker + ')' : '') + ' · Explorer · Provenance'; } else document.title = 'Company Explorer · Provenance'; },
    landing: function () { if (!S.cik) landing(); }, orgName: function (n) { return orgName(n); }, open: function (cik) { apply(Object.assign({}, S, { cik: String(parseInt(cik, 10)), tab: 'overview' }), true); }, palette: palette, rove: rove, state: S, reload: function () { if (S.cik) { S.cik = null; apply(readURL(), false); } } };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
