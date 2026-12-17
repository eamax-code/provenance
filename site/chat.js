(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var body = document.body;
  var thread = $('cx-thread'), input = $('cx-input'), form = $('cx-form'), send = $('cx-send');
  var reduced = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  var DEMO = 'demo';
  var state = { key: DEMO, connected: false, sessionId: null, cik: null, busy: false, controller: null, context: null, history: [] };

  var KEY = 'prv_api_key'; // the site's one key store, shared with the Explorer, the playground and the data pages
  function store(k, v) { try { if (v == null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch (e) { /* storage blocked */ } }
  function load(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function sstore(k, v) { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* storage blocked */ } }
  function sload(k) { try { return JSON.parse(sessionStorage.getItem(k) || 'null'); } catch (e) { return null; } }

  // ISO dates in answers, cards and tooltips read as "26 Sep 2026" (the site's display format)
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  function human(s) { return typeof s === 'string' ? s.replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, function (m, y, mo, d) { return +d + ' ' + MON[+mo - 1] + ' ' + y; }) : s; }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = human(String(text));
    return n;
  }
  function svg(path) {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true');
    s.innerHTML = path; // static markup defined in this file only
    return s;
  }
  function link(href, text, cls) {
    var a = el('a', cls, text);
    if (/^https:\/\//.test(href || '')) { a.href = href; a.target = '_blank'; a.rel = 'noopener'; }
    return a;
  }
  // Runs a DOM update inside a view transition; resolves once the update has been applied.
  function transition(fn) {
    if (document.startViewTransition && !reduced) return document.startViewTransition(fn).updateCallbackDone;
    fn(); return Promise.resolve();
  }
  // SEC names are often upper case ("MICROSOFT CORP"); show them in title case.
  function displayName(n) {
    if (!n || n !== n.toUpperCase()) return n || '';
    return n.toLowerCase().replace(/\b([a-z])/g, function (m) { return m.toUpperCase(); })
      .replace(/\b(Inc|Corp|Co|Ltd|Plc|Llc|Lp)\b/g, function (m) { return m === 'Llc' || m === 'Plc' ? m.toUpperCase() : m; });
  }

  // ---- text rendering: paragraphs, bullet lists and [n] citation pills, all as text nodes ----
  function inline(text, byN, parent) {
    text.split(/(\[\d{1,3}\])/).forEach(function (part) {
      var m = /^\[(\d{1,3})\]$/.exec(part);
      if (m && byN[m[1]]) {
        // only sec.gov/Archives filings are links; a named source (url null: EDGAR's company record, GLEIF) is text
        var src = byN[m[1]], isFiling = /^https:\/\/www\.sec\.gov\/Archives\//.test(src.url || '');
        var a = isFiling ? link(src.url, '[' + m[1] + ']', 'cx-cite') : el('span', 'cx-cite cx-named', '[' + m[1] + ']');
        a.title = human(src.label) + (isFiling ? ' (opens on sec.gov)' : '');
        a.setAttribute('aria-label', 'Source ' + m[1] + ': ' + human(src.label)); parent.appendChild(a);
      } else if (part) parent.appendChild(document.createTextNode(human(part)));
    });
  }
  function renderText(text, citations) {
    var byN = {}; (citations || []).forEach(function (c) { byN[c.n] = c; });
    var frag = document.createDocumentFragment(), list = null;
    text.split('\n').forEach(function (line) {
      var bullet = /^\s*(?:[•\-*]|\d+\.)\s+(.*)$/.exec(line);
      if (bullet) {
        if (!list) { list = el('ul'); frag.appendChild(list); }
        var li = el('li'); inline(bullet[1], byN, li); list.appendChild(li);
      } else {
        list = null;
        if (line.trim()) { var p = el('p'); inline(line, byN, p); frag.appendChild(p); }
      }
    });
    return frag;
  }
  // Reveal text progressively, like a streamed answer. Finishes in about 1.5 s whatever the length.
  function stream(target, text, citations, done) {
    if (reduced) { target.appendChild(renderText(text, citations)); done(); return; }
    var words = text.split(/(\s+)/), i = 0, step = Math.max(2, Math.ceil(words.length / 90));
    (function tick() {
      i = Math.min(words.length, i + step);
      target.textContent = '';
      target.appendChild(renderText(words.slice(0, i).join(''), citations));
      keepScrolled();
      if (i < words.length) requestAnimationFrame(tick); else done();
    })();
  }
  function keepScrolled(force) {
    var near = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 160;
    if (force || near) thread.scrollTop = thread.scrollHeight;
  }

  // ---- leadership answers as cards with the filing's own sentence ----
  var TAGS = {
    appointment: ['Joined', 'in'], election: ['Elected', 'in'], role_change: ['New role', 'in'],
    departure: ['Leaving', 'out'], retirement: ['Retiring', 'out'],
    not_standing_for_reelection: ['Not standing again', 'out'], compensation: ['Pay', 'pay'], other: ['Other', '']
  };
  function initials(name) {
    var parts = (name || '').replace(/[^A-Za-z\s.'-]/g, '').split(/\s+/).filter(function (w) { return w && !/^(jr|sr|ii|iii|iv)\.?$/i.test(w); });
    if (!parts.length) return '·';
    return (parts[0].charAt(0) + (parts.length > 1 ? parts[parts.length - 1].charAt(0) : '')).toUpperCase();
  }
  function fact(dl, label, value) {
    if (!value) return;
    dl.appendChild(el('dt', null, label)); dl.appendChild(el('dd', null, value));
  }
  // Name first and bold, the role under it in a smaller font, then the tags and the details.
  function changeCard(f, c, byN, delay) {
    var tag = TAGS[c.change] || TAGS.other;
    var card = el('article', 'cx-change ' + tag[1]); card.style.animationDelay = delay + 's';
    var head = el('div', 'cx-change-head');
    head.appendChild(el('span', 'cx-initials', c.person ? initials(c.person) : '·'));
    var who = el('div');
    who.appendChild(el('h4', 'cx-change-who', c.person || 'Company-wide'));
    if (c.role) who.appendChild(el('p', 'cx-change-role', c.role.charAt(0).toUpperCase() + c.role.slice(1)));
    head.appendChild(who); card.appendChild(head);
    var tags = el('div', 'cx-change-tags');
    tags.appendChild(el('span', 'cx-tag ' + tag[1], tag[0]));
    tags.appendChild(el('span', 'cx-tag plain', 'Filed ' + f.filing_date));
    if (!c.verified) { var u = el('span', 'cx-tag warn', 'Unverified'); u.title = 'The quoted sentence could not be matched exactly in the filing'; tags.appendChild(u); }
    card.appendChild(tags);
    var dl = el('dl', 'cx-change-facts');
    fact(dl, 'What', c.what ? c.what.charAt(0).toUpperCase() + c.what.slice(1) : c.change_label);
    if (c.effective && (c.what || '').toLowerCase().indexOf(c.effective.toLowerCase().replace(/^the /, '')) < 0) fact(dl, 'Effective', c.effective);
    fact(dl, 'Reason', c.reason ? c.reason.charAt(0).toUpperCase() + c.reason.slice(1) : '');
    if (c.successor) fact(dl, /^(appointment|election|role_change)$/.test(c.change) ? 'Replaces' : 'Successor', c.successor);
    card.appendChild(dl);
    if (c.evidence) {
      var d = el('details'), s = el('summary', null, 'From the filing');
      d.appendChild(s);
      d.appendChild(el('blockquote', null, c.evidence));
      var src = el('div', 'cx-note'); src.appendChild(document.createTextNode('Source: '));
      inline('8-K filed ' + f.filing_date + ' [' + f.citation + ']', byN, src); d.appendChild(src);
      card.appendChild(d);
    }
    return card;
  }
  function renderLeadership(target, reply) {
    var byN = {}; (reply.citations || []).forEach(function (c) { byN[c.n] = c; });
    var lines = (reply.answer || '').split('\n');
    target.appendChild(renderText(lines[0], reply.citations));
    var box = el('div', 'cx-changes'), k = 0;
    var unread = [];
    reply.brief.leadership_filings.forEach(function (f) {
      if (!(f.changes && f.changes.length) && f.reading !== 'ok') { unread.push(f); return; }
      if (f.changes && f.changes.length) {
        f.changes.forEach(function (c) { box.appendChild(changeCard(f, c, byN, (k++) * 0.06)); });
      } else {
        var card = el('article', 'cx-change'); card.style.animationDelay = (k++) * 0.06 + 's';
        var head = el('div', 'cx-change-head');
        head.appendChild(el('span', 'cx-initials', '8-K'));
        var who = el('div');
        who.appendChild(el('h4', 'cx-change-who', f.reading === 'ok' ? 'No named change' : 'Not read yet'));
        who.appendChild(el('p', 'cx-change-role', 'Filed ' + f.filing_date));
        head.appendChild(who); card.appendChild(head);
        var t = el('div', 'cx-change-text');
        inline((f.reading === 'ok' ? 'The item names no individual director or officer change (often a pay plan or arrangement). ' : 'This filing has not been read yet. ') + '[' + f.citation + ']', byN, t);
        card.appendChild(t);
        box.appendChild(card);
      }
    });
    target.appendChild(box);
    var foot = lines.filter(function (l) { return l && !/^\s*•/.test(l); }).slice(1).join(' ');
    if (foot) target.appendChild(el('p', 'cx-note', foot));
  }
  function isLeadership(reply) {
    var hasFilings = reply.brief && (reply.brief.leadership_filings || []).length > 0;
    if (reply.intent) return reply.intent === 'leadership' && hasFilings;
    return reply.answered_by === 'data' && hasFilings; // replies saved before "intent" existed
  }

  // ---- widgets: charts and figure tiles from the cited data ----
  var chartLib = null;
  function loadChartLib() {
    if (window.Chart) return Promise.resolve(window.Chart);
    if (!chartLib) {
      chartLib = new Promise(function (resolve, reject) {
        var sc = document.createElement('script');
        sc.src = '/vendor/chartjs-4.4.7/chart.umd.min.js';
        sc.onload = function () { resolve(window.Chart); };
        sc.onerror = function () { chartLib = null; reject(new Error('chart library unavailable')); };
        document.head.appendChild(sc);
      });
    }
    return chartLib;
  }
  function css(name) { return getComputedStyle(body).getPropertyValue(name).trim(); }
  // amounts stay in the company's reporting currency: "$" for USD, the ISO code otherwise ("EUR 36.8B")
  function curOf(w) { var c = w && (w.currency || w.unit); return /^[A-Z]{3}$/.test(c || '') ? c : 'USD'; }
  function short(v, cur) {
    var p = !cur || cur === 'USD' ? '$' : cur + '\u00a0';
    var a = Math.abs(v), units = [[1e12, 'T'], [1e9, 'B'], [1e6, 'M'], [1e3, 'K']];
    for (var i = 0; i < units.length; i++) if (a >= units[i][0]) return (v < 0 ? '-' : '') + p + (a / units[i][0]).toFixed(a / units[i][0] >= 100 ? 0 : 1) + units[i][1];
    return (v < 0 ? '-' : '') + p + Math.abs(v).toFixed(0);
  }
  function delta(p) {
    if (p == null) return null;
    return el('span', 'cx-delta ' + (p >= 0 ? 'up' : 'down'), (p > 0 ? '+' : '') + p.toFixed(1) + '%');
  }
  function sparkline(values) {
    if (!values || values.length < 2) return null;
    var min = Math.min.apply(null, values), max = Math.max.apply(null, values), span = max - min || 1, w = 100, h = 30;
    var pts = values.map(function (v, i) { return [i * w / (values.length - 1), h - 3 - (v - min) / span * (h - 6)]; });
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 ' + w + ' ' + h); s.setAttribute('preserveAspectRatio', 'none'); s.setAttribute('class', 'cx-spark'); s.setAttribute('aria-hidden', 'true');
    var line = document.createElementNS(s.namespaceURI, 'polyline');
    line.setAttribute('points', pts.map(function (p) { return p[0].toFixed(1) + ',' + p[1].toFixed(1); }).join(' '));
    line.setAttribute('vector-effect', 'non-scaling-stroke');
    s.appendChild(line);
    return s;
  }
  // C-01: a figure in an answer opens the same provenance card as the Explorer
  // the card itself (prov-card.js) loads on the first figure tap, not with the page: each figure is the same door
  // (a button with its info) and opens the card once the script is in
  var pcP; function pc() { return pcP || (pcP = new Promise(function (ok, no) { if (window.ProvCard) { window.ProvCard.configure(CARD); return ok(window.ProvCard); } var sc = document.createElement('script'); sc.src = '/prov-card.js'; sc.onload = function () { var P = window.ProvCard; if (!P) return no(); P.configure(CARD); ok(P); }; sc.onerror = function () { pcP = null; no(); }; document.head.appendChild(sc); })); }
  function door(text, info) {
    var b = document.createElement('button'); b.type = 'button'; b.className = 'door'; b.textContent = text; b.setAttribute('aria-haspopup', 'dialog'); b.setAttribute('data-t', text); b._prov = info;
    // stopPropagation: the card's own outside-click handler would close it as it opens (as the card's own doors do)
    b.addEventListener('click', function (e) { e.stopPropagation(); pc().then(function (P) { if (b.getAttribute('aria-expanded') === 'true') P.close(); else P.open(b); }).catch(function () {}); });
    return b;
  }
  function chip(text, info) { return info ? door(text, info) : document.createTextNode(text); }
  function pointInfo(w, p, label) {
    return { label: label || String(w.title || '').split(' by ')[0], metric: w.metric, currency: w.currency, fiscal_label: p.label, period_end: p.period_end, form_type: p.form_type, filed_date: p.filed_date, source_url: p.source_url, accession_number: p.accession_number, source_tag: p.source_tag, mapping_version: p.mapping_version, quality_status: p.quality_status, cik: state.cik };
  }
  var CARD = {
    asOf: function () { return $('cx-asof') && $('cx-asof').value || null; },
    actions: function (i) {
      if (!i.cik) return [];
      var q = new URLSearchParams(); q.set('c', String(parseInt(i.cik, 10))); if (i.metric) { q.set('tab', 'chart'); q.set('m', i.metric); }
      var a = $('cx-asof') && $('cx-asof').value; if (/^\d{4}-\d{2}-\d{2}$/.test(a || '')) q.set('as_of', a);
      var link = document.createElement('a'); link.className = 'btn small'; link.href = '/app/?' + q.toString(); link.textContent = 'Open in Explorer';
      return [link];
    }
  };
  // a growth or CAGR tile is derived from two reported figures: the card lists both filings
  function rateInfo(w, t, p) {
    var pts = w.points || [], a, b, formula;
    if (/compound/i.test(t.label || '')) { a = pts[0]; b = pts[pts.length - 1]; formula = 'compound annual growth from ' + (a && a.label) + ' to ' + (b && b.label); }
    else if (p) { var k = pts.indexOf(p); a = pts[k - 1]; b = p; formula = 'change from ' + (a && a.label) + ' to ' + (b && b.label); }
    if (!a || !b) return null;
    var inp = function (q) { return { metric: q.label, value: q.value, source_url: q.source_url, form_type: q.form_type, filed_date: q.filed_date, accession_number: q.accession_number }; };
    return { label: t.label, metric: w.metric, currency: w.currency, derived: true, formula: formula, inputs: [inp(a), inp(b)], cik: state.cik };
  }
  function tile(t, byN, i, info) {
    var box = el('div', 'cx-tile'); box.style.animationDelay = (0.05 * i) + 's';
    // a non-USD tile names its currency, unless the value already carries the code
    var tc = /^[A-Z]{3}$/.test(t.currency || '') && t.currency !== 'USD' && String(t.value).indexOf(t.currency) < 0 ? ' · ' + t.currency : '';
    box.appendChild(el('div', 'cx-tile-label', t.label + tc));
    var v = el('div', 'cx-tile-value'); v.appendChild(chip(human(String(t.value)), info)); box.appendChild(v);
    var sub = el('div', 'cx-tile-sub');
    var d = delta(t.change_pct); if (d) sub.appendChild(d);
    if (t.sub) sub.appendChild(document.createTextNode(human(t.sub)));
    if (t.citation) inline(' [' + t.citation + ']', byN, sub);
    box.appendChild(sub);
    var sp = sparkline(t.spark); if (sp) box.appendChild(sp);
    return box;
  }
  function statsWidget(w, byN) {
    var box = el('section', 'cx-widget');
    var head = el('div', 'cx-widget-head'); head.appendChild(el('h3', null, w.title)); box.appendChild(head);
    var grid = el('div', 'cx-tiles');
    w.items.forEach(function (t, i) { grid.appendChild(tile(t, byN, i)); });
    box.appendChild(grid);
    return box;
  }
  function chartWidget(w, byN) {
    var box = el('section', 'cx-widget');
    var head = el('div', 'cx-widget-head');
    head.appendChild(el('h3', null, w.title));
    var pts = w.points;
    head.appendChild(el('span', 'cx-widget-sub', pts[0].label + ' – ' + pts[pts.length - 1].label + ' · from annual reports'));
    head.appendChild(csvButton(w.title, function () {
      return [['Fiscal year', 'Period end', 'Value', 'Unit', 'Change from prior year (%)', 'Form', 'Filed', 'Accession number', 'Filing']]
        .concat(pts.map(function (p) { return [p.label, p.period_end, p.value, curOf(w), p.change_pct == null ? '' : Math.round(p.change_pct * 10) / 10, p.form_type, p.filed_date, p.accession_number, p.source_url]; }));
    }));
    box.appendChild(head);
    var grid = el('div', 'cx-tiles');
    var byCite = {}; (w.points || []).forEach(function (p) { if (p.citation) byCite[p.citation] = p; });
    (w.stats || []).forEach(function (t, i) {
      var p = t.citation && byCite[t.citation], info = null;
      if (p && !/%$/.test(String(t.value))) info = pointInfo(w, p);
      else if (/%$/.test(String(t.value))) info = rateInfo(w, t, p);
      grid.appendChild(tile(t, byN, i, info));
    });
    box.appendChild(grid);
    var wrap = el('div', 'cx-chart'), canvas = el('canvas');
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', w.title + ': ' + pts.map(function (p) { return p.label + ' ' + p.display; }).join(', '));
    wrap.appendChild(canvas); box.appendChild(wrap);
    var legend = el('div', 'cx-legend'), l1 = el('span'), l2 = el('span');
    var i1 = el('i'); i1.style.background = css('--cat-1'); l1.appendChild(i1); l1.appendChild(document.createTextNode('Reported ' + w.title.split(' by ')[0].toLowerCase()));
    var i2 = el('i'); i2.style.background = css('--cat-2'); i2.style.borderRadius = '50%'; l2.appendChild(i2); l2.appendChild(document.createTextNode('Change from prior year'));
    legend.appendChild(l1); legend.appendChild(l2); box.appendChild(legend);
    // The figures as a table, with each year's source: also the fallback if the chart cannot load.
    var d = el('details'); d.appendChild(el('summary', null, 'Figures and sources'));
    var table = el('table', 'cx-table'), thead = el('thead'), tr = el('tr');
    ['Fiscal year ended', 'Value', 'Change', 'Source'].forEach(function (h) { tr.appendChild(el('th', null, h)); });
    thead.appendChild(tr); table.appendChild(thead);
    var tb = el('tbody');
    pts.forEach(function (p) {
      var r = el('tr');
      r.appendChild(el('td', null, p.period_end)); var vc = el('td'); vc.appendChild(chip(p.display, pointInfo(w, p))); r.appendChild(vc);
      r.appendChild(el('td', null, p.change_pct == null ? '—' : (p.change_pct > 0 ? '+' : '') + p.change_pct.toFixed(1) + '%'));
      var src = el('td'); inline(p.form_type + ' ' + p.filed_date + ' [' + p.citation + ']', byN, src); r.appendChild(src);
      tb.appendChild(r);
    });
    table.appendChild(tb); d.appendChild(table); box.appendChild(d);
    if (w.note) box.appendChild(el('p', 'cx-note', w.note));
    loadChartLib().then(function (Chart) { drawChart(Chart, canvas, w); })
      .catch(function () { wrap.remove(); legend.remove(); d.open = true; });
    return box;
  }
  function drawChart(Chart, canvas, w) {
    var pts = w.points, slate = css('--cat-1'), red = css('--cat-2'), muted = css('--muted'), line = css('--line');
    var font = { family: css('--font-body') || 'sans-serif', size: 12 };
    var ctx = canvas.getContext('2d');
    var grad = ctx.createLinearGradient(0, 0, 0, canvas.parentNode.clientHeight || 280);
    grad.addColorStop(0, slate); grad.addColorStop(1, slate);
    var chart = new Chart(canvas, {
      data: {
        labels: pts.map(function (p) { return p.label; }),
        datasets: [
          { type: 'bar', label: 'Reported', data: pts.map(function (p) { return p.value; }), backgroundColor: grad, hoverBackgroundColor: css('--slate-deep'), borderRadius: 8, maxBarThickness: 56, yAxisID: 'y', order: 2 },
          { type: 'line', label: 'Change', data: pts.map(function (p) { return p.change_pct; }), borderColor: red, backgroundColor: red, pointRadius: 4, pointHoverRadius: 6, borderWidth: 2.5, tension: 0.35, spanGaps: true, yAxisID: 'pct', order: 1 }
        ]
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        animation: reduced ? false : { duration: 900, easing: 'easeOutQuart' },
        interaction: { mode: 'index', intersect: false },
        onHover: function (e, els) { e.native.target.style.cursor = els.length ? 'pointer' : 'default'; },
        onClick: function (e, els) { if (els.length) { var p = pts[els[0].index]; if (/^https:\/\//.test(p.source_url)) window.open(p.source_url, '_blank', 'noopener'); } },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: css('--ink'), titleColor: css('--bg'), bodyColor: css('--bg'), padding: 10, cornerRadius: 10, titleFont: font, bodyFont: font,
            callbacks: {
              title: function (items) { return 'Fiscal year ended ' + human(pts[items[0].dataIndex].period_end); },
              label: function (item) {
                var p = pts[item.dataIndex];
                if (item.datasetIndex === 0) return ' ' + p.display;
                return p.change_pct == null ? null : ' ' + (p.change_pct > 0 ? '+' : '') + p.change_pct.toFixed(1) + '% from prior year';
              },
              footer: function (items) { var p = pts[items[0].dataIndex]; return p.form_type + ' filed ' + human(p.filed_date) + ' · click to open'; }
            }
          }
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: muted, font: font }, border: { color: line } },
          y: { beginAtZero: true, grid: { color: line }, border: { display: false }, ticks: { color: muted, font: font, maxTicksLimit: 5, callback: function (v) { return short(v, curOf(w)); } } },
          pct: { position: 'right', grid: { display: false }, border: { display: false }, ticks: { color: red, font: font, maxTicksLimit: 5, callback: function (v) { return v + '%'; } } }
        }
      }
    });
    canvas._chart = chart;
  }
  // Reported years as solid bars, forecast years as outlined bars with the low-to-high range.
  function forecastWidget(w, byN) {
    var box = el('section', 'cx-widget cx-forecast');
    var head = el('div', 'cx-widget-head');
    head.appendChild(el('h3', null, w.title));
    var hist = w.history, fc = w.forecast;
    head.appendChild(el('span', 'cx-widget-sub', hist[0].label + ' – ' + fc[fc.length - 1].label + ' · ' +
      (w.summary.method === 'model' ? 'forecast by ' + (w.summary.model || 'a reasoning model') : 'forecast from the trend')));
    head.appendChild(csvButton(w.title, function () {
      return [['Fiscal year', 'Kind', 'Low', 'Base', 'High', 'Unit', 'Filing']]
        .concat(hist.map(function (p) { return [p.label, 'Reported', '', p.value, '', curOf(w), p.source_url]; }))
        .concat(fc.map(function (f) { return [f.label, 'Forecast (estimate, not reported)', f.low, f.base, f.high, curOf(w), '']; }));
    }));
    box.appendChild(head);
    var grid = el('div', 'cx-tiles');
    (w.stats || []).forEach(function (t, i) { grid.appendChild(tile(t, byN, i)); });
    box.appendChild(grid);
    var wrap = el('div', 'cx-chart'), canvas = el('canvas');
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', w.title + ': ' + hist.map(function (p) { return p.label + ' ' + p.display; })
      .concat(fc.map(function (r) { return r.label + ' ' + r.base_display + ' forecast'; })).join(', '));
    wrap.appendChild(canvas); box.appendChild(wrap);
    var legend = el('div', 'cx-legend');
    [['Reported', css('--cat-1'), ''], ['Forecast, base case', 'transparent', 'dashed'], ['Low to high range', css('--cat-2'), 'band']]
      .forEach(function (x) {
        var s = el('span'), i = el('i');
        i.style.background = x[1];
        if (x[2] === 'dashed') i.style.border = '2px dashed ' + css('--cat-1');
        if (x[2] === 'band') i.style.opacity = '0.35';
        s.appendChild(i); s.appendChild(document.createTextNode(x[0])); legend.appendChild(s);
      });
    box.appendChild(legend);
    var d = el('details'); d.appendChild(el('summary', null, 'Figures and sources'));
    var table = el('table', 'cx-table'), thead = el('thead'), tr = el('tr');
    ['Fiscal year', 'Low', 'Base', 'High', 'Basis'].forEach(function (h) { tr.appendChild(el('th', null, h)); });
    thead.appendChild(tr); table.appendChild(thead);
    var tb = el('tbody');
    hist.forEach(function (p) {
      var r = el('tr'); r.appendChild(el('td', null, p.label));
      r.appendChild(el('td', null, '')); r.appendChild(el('td', null, p.display)); r.appendChild(el('td', null, ''));
      var src = el('td'); inline('Reported [' + p.citation + ']', byN, src); r.appendChild(src); tb.appendChild(r);
    });
    fc.forEach(function (f) {
      var r = el('tr', 'cx-forecast-row'); r.appendChild(el('td', null, f.label));
      ['low', 'base', 'high'].forEach(function (k) {
        r.appendChild(el('td', null, f[k + '_display'] + ' (' + (f[k + '_growth'] > 0 ? '+' : '') + f[k + '_growth'].toFixed(1) + '%)'));
      });
      r.appendChild(el('td', null, 'Forecast')); tb.appendChild(r);
    });
    table.appendChild(tb); d.appendChild(table); box.appendChild(d);
    if (w.note) box.appendChild(el('p', 'cx-note', w.note));
    loadChartLib().then(function (Chart) { drawForecast(Chart, canvas, w); })
      .catch(function () { wrap.remove(); legend.remove(); d.open = true; });
    return box;
  }
  function drawForecast(Chart, canvas, w) {
    var hist = w.history, fc = w.forecast, nh = hist.length;
    var slate = css('--cat-1'), red = css('--cat-2'), muted = css('--muted'), line = css('--line');
    var font = { family: css('--font-body') || 'sans-serif', size: 12 };
    var labels = hist.map(function (p) { return p.label; }).concat(fc.map(function (f) { return f.label; }));
    function pad(arr, before) { var a = []; for (var i = 0; i < before; i++) a.push(null); return a.concat(arr); }
    var last = hist[nh - 1].value;
    // The range starts at the last reported year so the band grows out of it.
    var low = pad([last].concat(fc.map(function (f) { return f.low; })), nh - 1);
    var high = pad([last].concat(fc.map(function (f) { return f.high; })), nh - 1);
    var ctx = canvas.getContext('2d');
    var grad = ctx.createLinearGradient(0, 0, 0, canvas.parentNode.clientHeight || 280);
    grad.addColorStop(0, slate); grad.addColorStop(1, slate);
    var chart = new Chart(canvas, {
      data: {
        labels: labels,
        datasets: [
          { type: 'bar', label: 'Reported', data: hist.map(function (p) { return p.value; }).concat(fc.map(function () { return null; })), backgroundColor: grad, borderRadius: 8, maxBarThickness: 48, grouped: false, order: 3 },
          { type: 'bar', label: 'Base case', data: pad(fc.map(function (f) { return f.base; }), nh), backgroundColor: css('--mist-soft'), borderColor: slate, borderWidth: 2, borderDash: [6, 4], borderRadius: 8, maxBarThickness: 48, grouped: false, order: 2 },
          { type: 'line', label: 'Low case', data: low, borderColor: red, borderWidth: 1.5, borderDash: [4, 4], pointRadius: 0, tension: 0.3, fill: false, spanGaps: false, order: 1 },
          { type: 'line', label: 'High case', data: high, borderColor: red, borderWidth: 1.5, borderDash: [4, 4], pointRadius: 0, tension: 0.3, fill: '-1', backgroundColor: css('--mist-soft'), spanGaps: false, order: 1 }
        ]
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        animation: reduced ? false : { duration: 900, easing: 'easeOutQuart' },
        interaction: { mode: 'index', intersect: false },
        onHover: function (e, els) { e.native.target.style.cursor = els.length && els[0].index < nh ? 'pointer' : 'default'; },
        onClick: function (e, els) { if (els.length && els[0].index < nh) { var p = hist[els[0].index]; if (/^https:\/\//.test(p.source_url)) window.open(p.source_url, '_blank', 'noopener'); } },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: css('--ink'), titleColor: css('--bg'), bodyColor: css('--bg'), padding: 10, cornerRadius: 10, titleFont: font, bodyFont: font,
            filter: function (item) { return item.raw != null && !(item.dataIndex === nh - 1 && item.datasetIndex > 1); },
            callbacks: {
              title: function (items) { var i = items[0].dataIndex; return i < nh ? 'Fiscal year ended ' + human(hist[i].period_end) : fc[i - nh].label + ' (forecast)'; },
              label: function (item) {
                var i = item.dataIndex;
                if (i < nh) return ' Reported ' + hist[i].display;
                var f = fc[i - nh], k = ['', 'base', 'low', 'high'][item.datasetIndex];
                return ' ' + k.charAt(0).toUpperCase() + k.slice(1) + ' ' + f[k + '_display'] + ' (' + (f[k + '_growth'] > 0 ? '+' : '') + f[k + '_growth'].toFixed(1) + '%)';
              },
              footer: function (items) { return items[0].dataIndex < nh ? 'From the annual report · click to open' : 'Estimate, not a reported figure'; }
            }
          }
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: muted, font: font }, border: { color: line } },
          y: { beginAtZero: true, grid: { color: line }, border: { display: false }, ticks: { color: muted, font: font, maxTicksLimit: 5, callback: function (v) { return short(v, curOf(w)); } } }
        }
      }
    });
    canvas._chart = chart;
  }
  function renderWidgets(target, reply) {
    var byN = {}; (reply.citations || []).forEach(function (c) { byN[c.n] = c; });
    (reply.widgets || []).forEach(function (w) {
      if (w.type === 'forecast' && w.history && w.forecast) target.appendChild(forecastWidget(w, byN));
      else if (w.type === 'chart' && w.points && w.points.length) target.appendChild(chartWidget(w, byN));
      else if (w.type === 'stats' && w.items && w.items.length) target.appendChild(statsWidget(w, byN));
      else if (w.type === 'table' && w.rows && w.rows.length) target.appendChild(tableWidget(w));
      else if (w.type === 'ipo_terms' && w.terms) target.appendChild(ipoWidget(w));
    });
  }
  // IPO deal terms: each value opens the prospectus sentence it came from; derived dates say so.
  function ipoWidget(w) {
    var T = w.terms || {}, v = function (k) { return T[k] && T[k].value; };
    var money = function (x) { var a = Math.abs(x); return a >= 1e9 ? '$' + (x / 1e9).toFixed(2) + 'B' : a >= 1e6 ? '$' + (x / 1e6).toFixed(1) + 'M' : '$' + x.toFixed(2); };
    var count = function (x) { var a = Math.abs(x); return a >= 1e9 ? (x / 1e9).toFixed(2) + 'B' : a >= 1e6 ? (x / 1e6).toFixed(1) + 'M' : x.toLocaleString('en-US'); };
    var box = el('section', 'cx-widget cx-ipo');
    var head = el('div', 'cx-widget-head'); head.appendChild(el('h3', null, 'Deal terms')); head.appendChild(el('span', 'cx-widget-sub', 'from the prospectus · open a value for its sentence')); box.appendChild(head);
    var grid = el('div', 'cx-ipo-grid');
    var item = function (label, key, shown) {
      var t = T[key]; if (!t || shown == null) return;
      var d = el('details', 'cx-ipo-item'), s = el('summary');
      s.appendChild(el('span', 'cx-tile-label', label)); s.appendChild(el('span', 'cx-ipo-value', shown));
      if (t.derived) s.appendChild(el('span', 'cx-tag plain', 'derived'));
      d.appendChild(s);
      d.appendChild(el('blockquote', null, t.evidence || ''));
      var src = el('p', 'cx-note'); src.appendChild(document.createTextNode((t.derived ? 'Worked out from the ' : 'From the ') + t.form_type + ' filed ' + human(t.filing_date) + ': '));
      src.appendChild(link(t.source_url, 'open it on sec.gov')); d.appendChild(src);
      grid.appendChild(d);
    };
    item('Priced at', 'price_final', v('price_final') != null ? money(v('price_final')) : null);
    if (v('price_low') != null) item('Price range', 'price_low', money(v('price_low')) + ' to ' + money(v('price_high')));
    item('Gross proceeds', 'gross_proceeds', v('gross_proceeds') != null ? money(v('gross_proceeds')) : null);
    item('Shares offered', 'shares_offered', v('shares_offered') != null ? count(v('shares_offered')) : null);
    item('Underwriting discount', 'underwriting_discount_total', v('underwriting_discount_total') != null ? money(v('underwriting_discount_total')) : null);
    item('Exchange', 'exchange', v('exchange') ? v('exchange') + (v('ticker') ? ', ' + v('ticker') : '') : null);
    item('Leads', 'lead_underwriters', v('lead_underwriters') ? v('lead_underwriters').join(' and ') : null);
    item('Lock-up ends', 'lockup_expiry', v('lockup_expiry') ? human(v('lockup_expiry')) : null);
    item('Quiet period ends', 'quiet_period_end', v('quiet_period_end') ? human(v('quiet_period_end')) : null);
    box.appendChild(grid);
    box.appendChild(el('p', 'cx-note', 'Read from the prospectus by rules. A final prospectus means the offering priced, not that shares trade. Information, not investment advice.'));
    return box;
  }
  // A list answered from the data: companies with their filings, each cell linking to its filing.
  function tableWidget(w) {
    var box = el('section', 'cx-widget');
    var head = el('div', 'cx-widget-head'); head.appendChild(el('h3', null, w.title)); box.appendChild(head);
    // the demo key gets 10 rows of a longer table: say how many there are (total), so 10 never reads as all
    var cut = w.total > w.rows.length;
    if (cut) head.appendChild(el('span', 'cx-widget-sub', w.rows.length + ' of ' + w.total.toLocaleString('en-US') + ' rows'));
    head.appendChild(csvButton(cut ? w.title + ' (first ' + w.rows.length + ' rows)' : w.title, function () {
      // each column that links a filing gets the link beside it
      var linked = w.columns.map(function (c, j) { return w.rows.some(function (r) { return r[j] && r[j].url; }); });
      var hd = []; w.columns.forEach(function (c, j) { hd.push(c); if (linked[j]) hd.push(c + ' link'); });
      return [hd].concat(w.rows.map(function (r) {
        var o = []; r.forEach(function (cell, j) { o.push(cell && cell.text); if (linked[j]) o.push(cell && /^https:\/\/www\.sec\.gov\//.test(cell.url || '') ? cell.url : ''); });
        return o;
      }));
    }));
    var wrap = el('div', 'cx-table-wrap'), table = el('table', 'cx-table cx-list-table');
    var thead = el('thead'), hr = el('tr');
    w.columns.forEach(function (c) { hr.appendChild(el('th', null, c)); });
    thead.appendChild(hr); table.appendChild(thead);
    var tbody = el('tbody'), FIRST = 8;
    w.rows.forEach(function (row, i) {
      var tr = el('tr'); if (i >= FIRST) tr.hidden = true;
      row.forEach(function (cell) {
        var td = el('td');
        if (cell.url && /^https:\/\/www\.sec\.gov\//.test(cell.url)) {
          var a = el('a', null, cell.text); a.href = cell.url; a.target = '_blank'; a.rel = 'noopener'; td.appendChild(a);
        } else td.textContent = cell.text;
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody); wrap.appendChild(table); box.appendChild(wrap);
    if (w.rows.length > FIRST) {
      var more = el('button', 'cx-chip cx-more', cut ? 'Show the other ' + (w.rows.length - FIRST) + ' of these ' + w.rows.length : 'Show all ' + w.rows.length + ' rows'); more.type = 'button';
      more.onclick = function () { tbody.querySelectorAll('tr[hidden]').forEach(function (tr) { tr.hidden = false; }); more.remove(); };
      box.appendChild(more);
    }
    if (w.note) box.appendChild(el('p', 'cx-note', w.note));
    return box;
  }

  // ---- export and permalink (C-08) ----
  function csvCell(v) {
    if (v == null) return '';
    var s = String(v);
    if (typeof v !== 'number' && /^[=+\-@\t\r]/.test(s)) s = "'" + s; // a spreadsheet must not run a cell as a formula
    return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  function slug(s) { return String(s || 'table').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'table'; }
  // a small "CSV" button for a widget's head: rows() gives the header row first, raw numbers, and full filing links
  function csvButton(title, rows) {
    var b = el('button', 'cx-dl'); b.type = 'button'; b.title = 'Download as CSV'; b.setAttribute('aria-label', 'Download ' + title + ' as CSV');
    b.appendChild(svg('<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>')); b.appendChild(el('span', null, 'CSV'));
    b.onclick = function () {
      var text = '﻿' + rows().map(function (r) { return r.map(csvCell).join(','); }).join('\r\n') + '\r\n';
      var url = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }));
      var a = el('a'); a.href = url; a.download = slug(title) + '.csv'; a.hidden = true;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
    };
    return b;
  }
  function today() { var d = new Date(), p = function (n) { return (n < 10 ? '0' : '') + n; }; return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()); }
  // the same question, company and filing date: a fresh tab asks it again and gets this answer,
  // because the answer only reads what was filed by that date
  function permalink(q, reply) {
    if (!q || (!reply.company && BACK_RE.test(q))) return null; // "their revenue" needs the previous answer
    var p = new URLSearchParams(); p.set('q', q);
    if (reply.company && /^\d{1,10}$/.test(String(parseInt(reply.company.cik, 10)))) p.set('cik', String(parseInt(reply.company.cik, 10)));
    var a = (reply.brief && reply.brief.as_of) || ($('cx-asof') && $('cx-asof').value) || reply._asked || today();
    if (/^\d{4}-\d{2}-\d{2}$/.test(a)) p.set('as_of', a);
    return location.origin + '/chat/?' + p.toString();
  }
  // a quiet action that says what it did ("Copied") for a moment, also to screen readers
  function flash(btn, done) {
    var t = btn.querySelector('.cx-act-text'), was = t.textContent;
    t.textContent = done; btn.classList.add('done');
    setTimeout(function () { t.textContent = was; btn.classList.remove('done'); }, 1800);
  }
  function copyText(text) {
    try { return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return false; }); }
    catch (e) { return Promise.resolve(false); }
  }

  // ---- messages ----
  function addUser(q) {
    var m = el('div', 'cx-msg user'); m.appendChild(el('div', 'cx-bubble', q));
    thread.appendChild(m); keepScrolled(true);
  }
  function addBot() {
    var m = el('div', 'cx-msg bot thinking');
    m.appendChild(el('div', 'cx-mark'));
    var b = el('div', 'cx-body'); m.appendChild(b);
    thread.appendChild(m); keepScrolled(true);
    return { msg: m, body: b };
  }
  function setStatus(bot, steps) {
    var i = 0, row = el('div', 'cx-status'), dots = el('span', 'cx-dots');
    dots.appendChild(el('i')); dots.appendChild(el('i')); dots.appendChild(el('i'));
    var txt = el('span', 'cx-status-text', steps[0]);
    row.appendChild(dots); row.appendChild(txt); bot.body.appendChild(row);
    var t = setInterval(function () {
      i = Math.min(steps.length - 1, i + 1);
      var n = el('span', 'cx-status-text', steps[i]); row.replaceChild(n, row.lastChild); txt = n;
    }, 1700);
    return function () { clearInterval(t); row.remove(); };
  }
  // the reply's API calls (schema 2), or for a saved version-1 reply the company and the chart's metric
  function howOf(reply) {
    if (Array.isArray(reply.how)) return reply.how.filter(function (h) { return h && /^\/v1\//.test(h.endpoint || ''); });
    var m = (reply.widgets || []).map(function (w) { return w.metric; }).filter(function (x) { return /^[a-z_]{2,40}$/.test(x || ''); })[0];
    if (!reply.company || !reply.company.cik || !m) return [];
    var a = (reply.brief && reply.brief.as_of) || null;
    return [{ endpoint: '/v1/companies/' + parseInt(reply.company.cik, 10) + '/facts', parameters: { metric: m, period: 'annual' }, as_of: a }];
  }
  // a deep link to the same view: one company's metric, a compare, the screener or the IPO page
  function explorerLink(hw) {
    var cos = [], metric = null, asOf = null;
    hw.forEach(function (h) { var m = /^\/v1\/companies\/(\d{1,10})\//.exec(h.endpoint || ''); if (m && cos.indexOf(String(parseInt(m[1], 10))) < 0) cos.push(String(parseInt(m[1], 10))); metric = metric || (h.parameters || {}).metric; asOf = asOf || h.as_of; });
    var q = new URLSearchParams(), okDate = /^\d{4}-\d{2}-\d{2}$/.test(asOf || '');
    if (cos.length > 1) { q.set('c', cos[0]); q.set('tab', 'compare'); q.set('cmp', cos.slice(1, 5).join(',')); if (okDate) q.set('as_of', asOf); return '/app/?' + q.toString(); }
    if (cos.length === 1) { q.set('c', cos[0]); if (/^[a-z_]{2,40}$/.test(metric || '')) { q.set('tab', 'chart'); q.set('m', metric); } if (okDate) q.set('as_of', asOf); return '/app/?' + q.toString(); }
    var sc = hw.filter(function (h) { return h.endpoint === '/v1/facts/screen'; })[0];
    if (sc) { var p = sc.parameters || {}; if (/^[a-z_]{2,40}$/.test(p.metric || '')) q.set('sm', p.metric); if (/^\d{4}$/.test(String(p.year || ''))) q.set('sy', p.year); return '/app/?' + q.toString() + '#screener'; }
    if (hw.some(function (h) { return /^\/v1\/(public\/)?ipos/.test(h.endpoint || ''); })) return '/ipos/';
    return null;
  }
  // figure chips (schema 2): each figure the answer states, as a door to its provenance card
  function figureChips(reply) {
    var figs = (reply.blocks || []).filter(function (b) { return b && b.type === 'figure' && b.value != null; });
    // a chart or table already makes each figure a door; chips are for answers in words
    if (!figs.length || (reply.widgets || []).length) return null;
    var cikOf = function (f) { var m = /\/edgar\/data\/(\d+)\//.exec(f.source_url || ''); return f.cik || (m && m[1]) || ''; };
    var many = figs.map(cikOf).filter(function (c, i, a) { return c && a.indexOf(c) === i; }).length > 1;
    var row = el('div', 'cx-chips');
    figs.slice(0, 12).forEach(function (f) {
      var info = { label: f.label, metric: f.metric, currency: (f.unit || '').split('/')[0], fiscal_label: f.period_label || null, period_end: f.period_end, form_type: f.form_type, filed_date: f.filed_date, source_url: f.source_url, accession_number: f.accession_number, source_tag: f.source_tag, mapping_version: f.mapping_version, quality_status: f.quality_status, derived: f.derived, inputs: f.inputs, cik: cikOf(f) || state.cik };
      var who = f.company || f.display_name || (many && cikOf(f) ? 'CIK ' + cikOf(f) : '');
      var chip = el('span', 'cx-chip'); chip.appendChild(el('span', 'cx-muted cx-small', (who ? who + ' · ' : '') + f.label + ' ')); chip.appendChild(door(human(f.display || String(f.value)), info));
      row.appendChild(chip);
    });
    return row;
  }
  function meta(bot, reply) {
    var row = el('div', 'cx-meta');
    var c = reply.checks || {};
    if (reply.answer) {
      var ok = reply.answered_by === 'data' || c.grounded;
      var problems = [];
      if ((c.unverified_numbers || []).length) problems.push('numbers not in the data: ' + c.unverified_numbers.join(', '));
      if ((c.unknown_citations || []).length) problems.push('unknown citations');
      if ((c.bare_citation_lines || []).length) problems.push('loose citations');
      if (reply.answered_by !== 'data' && !(c.citations_used || []).length) problems.push('no citations');
      var badge = el('span', 'cx-badge ' + (ok ? 'ok' : 'warn'), ok ? '✓ Checked against SEC data' : 'Check: ' + problems.join('; '));
      row.appendChild(badge);
    }
    // C-01 / C-02: 'How I got this' and 'Open in Explorer' come from the reply's how[] (schema 2);
    // a saved version-1 reply falls back to the company and the chart's metric
    var hw = howOf(reply), ox = explorerLink(hw);
    if (hw.length) {
      var how = el('details', 'cx-how'); how.appendChild(el('summary', null, 'How I got this'));
      how.appendChild(el('p', 'cx-note', hw.length > 1 ? 'The same figures in ' + hw.length + ' requests:' : 'The same figures in one request:'));
      var pre = el('pre'); hw.forEach(function (h, i) { var q = new URLSearchParams(); Object.keys(h.parameters || {}).forEach(function (k) { if (h.parameters[k] != null) q.set(k, h.parameters[k]); }); if (h.as_of) q.set('as_of', h.as_of); var code = el('code'); code.textContent = (i ? '\n' : '') + 'GET ' + h.endpoint + (q.toString() ? '?' + q.toString() : ''); pre.appendChild(code); });
      how.appendChild(pre); bot.body.appendChild(how);
    }
    if (ox) { var oa = el('a', 'cx-act cx-open', 'Open in Explorer'); oa.href = ox; row.appendChild(oa); }
    var by = reply.answered_by === 'data' ? 'Read from filings' : (reply.model ? reply.model + ' (local)' : null);
    if (by) row.appendChild(el('span', null, by + (reply.brief && reply.brief.as_of ? ' · as of ' + human(reply.brief.as_of) : '')));
    if (reply.answer) {
      var copy = el('button', 'cx-act cx-act-l'); copy.type = 'button'; copy.title = 'Copy the answer as text';
      copy.appendChild(svg('<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8"/>'));
      var ct = el('span', 'cx-act-text', 'Copy'); ct.setAttribute('aria-live', 'polite'); copy.appendChild(ct);
      copy.onclick = function () { copyText(reply.answer).then(function (ok) { flash(copy, ok ? 'Copied' : 'Copy blocked'); }); };
      row.appendChild(copy);
    }
    // C-08: a link to this answer that opens in a fresh tab
    var pl = permalink(bot.q, reply);
    if (pl) {
      var la = el('a', 'cx-act cx-act-l cx-link'); la.href = pl; la.title = 'Copy a link to this answer; it reads the filings as of ' + human(new URLSearchParams(pl.split('?')[1]).get('as_of') || '');
      la.appendChild(svg('<path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1"/><path d="M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1"/>'));
      var lt = el('span', 'cx-act-text', 'Link'); lt.setAttribute('aria-live', 'polite'); la.appendChild(lt);
      la.onclick = function (e) {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return; // open it in a new tab as usual
        e.preventDefault(); copyText(pl).then(function (ok) { flash(la, ok ? 'Link copied' : 'Copy blocked'); if (!ok) window.open(pl, '_blank', 'noopener'); });
      };
      row.appendChild(la);
    }
    bot.body.appendChild(row);
    if ((reply.follow_ups || []).length) { var fu = el('div', 'cx-chips cx-follow'); reply.follow_ups.slice(0, 3).forEach(function (f) { var b = el('button', 'cx-chip', f); b.type = 'button'; b.onclick = function () { ask(f, true); }; fu.appendChild(b); }); bot.body.appendChild(fu); }
    (reply.notes || []).slice(1).forEach(function (n) { bot.body.appendChild(el('div', 'cx-note', n)); });
  }
  function showReply(bot, reply, animate, q) {
    bot.msg.classList.remove('thinking'); bot.q = q;
    var content = el('div'); bot.body.appendChild(content);
    if (!reply.company && reply.answer) {
      // Answered from the data across companies (coverage, recent IPOs, a ranking, a follow-up
      // table): no company card; the table carries the filing links, and cited figures in the
      // text ([1], [2]: a compare or a ranking) link their filings too.
      content.appendChild(renderText(reply.answer, reply.citations || []));
      var fc0 = figureChips(reply); if (fc0) content.appendChild(fc0);
      renderWidgets(content, reply);
      (reply.notes || []).forEach(function (n) { content.appendChild(el('p', 'cx-note', n)); });
      meta(bot, reply);
      keepScrolled(); return;
    }
    if (!reply.company) {
      content.appendChild(el('p', null, (reply.notes || [])[0] || 'Which company do you mean?'));
      var chips = el('div', 'cx-chips');
      (reply.suggestions || []).forEach(function (s) {
        var chip = el('button', 'cx-chip', s.legal_name + (s.ticker ? ' · ' + s.ticker : '')); chip.type = 'button';
        chip.onclick = function () { state.cik = s.cik; ask((q || '') + ' ' + (s.ticker || s.legal_name)); };
        chips.appendChild(chip);
      });
      content.appendChild(chips);
      return;
    }
    state.cik = reply.company.cik;
    renderSide(reply);
    // SEC names are often upper case; read "Netflix Inc" rather than "NETFLIX INC" in the answer.
    if (reply.answer) reply = Object.assign({}, reply, { answer: reply.answer.split(reply.company.legal_name).join(displayName(reply.company.legal_name)) });
    if (!reply.answer) {
      content.appendChild(el('p', 'cx-note', 'The language model is not available right now; the figures for ' + displayName(reply.company.legal_name) + ' are below and in the company panel.'));
      renderWidgets(content, reply); meta(bot, reply); return;
    }
    if (isLeadership(reply)) { renderLeadership(content, reply); meta(bot, reply); keepScrolled(); return; }
    var finish = function () { var fc1 = figureChips(reply); if (fc1) content.appendChild(fc1); renderWidgets(content, reply); meta(bot, reply); keepScrolled(); };
    if (animate) stream(content, reply.answer, reply.citations, finish);
    else { content.appendChild(renderText(reply.answer, reply.citations)); finish(); }
  }

  // ---- company drawer ----
  function fmtPct(p) { return p == null ? '' : (p > 0 ? '+' : '') + p.toFixed(1) + '%'; }
  function renderSide(reply) {
    var c = reply.company, brief = reply.brief || {};
    $('side-name').textContent = displayName(c.legal_name);
    $('side-meta').textContent = [c.ticker, c.exchange, 'CIK ' + c.cik, c.sic_description].filter(Boolean).join(' · ');
    var cov = brief.coverage || {};
    $('side-coverage').textContent = (cov.filings ? 'Loaded here: ' + cov.filings + ' filings, ' + cov.first_filed + ' to ' + cov.last_filed + (cov.stale ? ' (newer filings not loaded)' : '') : 'No filings loaded for this company.') +
      (cov.prospectus ? ' Prospectus read: ' + cov.prospectus.form_type + ' filed ' + cov.prospectus.filed_date + '.' : '');
    var m = $('side-metrics'); m.textContent = '';
    (brief.metrics || []).forEach(function (x) {
      var row = el('div', 'cx-metric'), left = el('span');
      left.appendChild(link(x.source_url, x.label)); left.appendChild(el('span', 'cx-muted cx-small', ' FY' + x.period_end.slice(0, 4)));
      var right = el('span', null, x.display + ' ');
      if (x.growth_pct != null) right.appendChild(el('span', x.growth_pct >= 0 ? 'up' : 'down', fmtPct(x.growth_pct)));
      row.appendChild(left); row.appendChild(right); m.appendChild(row);
    });
    if (!m.childNodes.length) m.appendChild(el('p', 'cx-muted cx-small', 'No annual figures loaded.'));
    var lead = $('side-leaders'); lead.textContent = '';
    (brief.leadership_filings || []).forEach(function (f) {
      var li = el('li'); li.appendChild(link(f.source_url, '8-K · ' + f.filing_date));
      (f.changes || []).forEach(function (ch) { li.appendChild(el('span', 'sub', (ch.person || 'Company-wide') + ' — ' + (TAGS[ch.change] || TAGS.other)[0].toLowerCase())); });
      lead.appendChild(li);
    });
    if (!lead.childNodes.length) lead.appendChild(el('li', 'cx-muted', 'None since ' + (cov.since || 'the last three years') + '.'));
    var fl = $('side-filings'); fl.textContent = '';
    (brief.filings || []).forEach(function (f) {
      var li = el('li'); li.appendChild(link(f.source_url, f.form_type + ' · ' + f.filing_date));
      if (f.items && f.items.length) li.appendChild(el('span', 'sub', 'Items ' + f.items.map(function (i) { return i.code; }).join(', ')));
      fl.appendChild(li);
    });
    var chip = $('cx-company-chip');
    $('cx-company-chip-text').textContent = c.ticker || displayName(c.legal_name);
    chip.hidden = false;
    $('cx-title').textContent = displayName(c.legal_name);
  }
  function drawer(open) {
    body.classList.toggle('drawer-open', open);
    $('cx-drawer').setAttribute('aria-hidden', open ? 'false' : 'true');
  }

  // ---- asking ----
  var MARKET_RE = /\b(new listings?|newly listed|ipos?|went public|go(?:ne|ing)? public|largest|biggest|top \d+|who filed|how many (?:10-K|10-Q|8-K|S-1)|compare|versus|vs\.?)\b/i;
  var BACK_RE = /\b(these|those|them|their|they|the same|the list|above)\b/i;
  var LEAD_RE = /\b(leadership|ceo|cfo|coo|chief|executives?|officers?|directors?|board|resign\w*|appoint\w*|hired?|depart\w*|succession|chair\w*)\b/i;
  var TREND_RE = /\b(growth|grow\w*|grew|trend\w*|histor\w*|years|chart|graph|over time|yoy|cagr)\b/i;
  var FORECAST_RE = /\b(forecast\w*|predict\w*|projections?|outlook|estimates?|(?:next|coming|following|upcoming)\s+(?:\d{1,2}\s+|two\s+|three\s+|four\s+|five\s+)?(?:fiscal\s+)?years?)\b/i;
  function headers() { return { 'Content-Type': 'application/json', 'X-API-Key': state.key }; }

  // in a conversation the page heading is the company, or 'Chat' until one is named
  function titled() { if (!$('cx-title').textContent) $('cx-title').textContent = 'Chat'; }
  function ask(q, fresh) {
    q = (q || '').trim().slice(0, 500);
    if (!q || state.busy) return;
    state.busy = true; send.disabled = true;
    var bot;
    var go = function () { body.dataset.state = 'chat'; titled(); addUser(q); bot = addBot(); };
    (body.dataset.state === 'home' ? transition(go) : (go(), Promise.resolve())).then(function () { request(q, bot); });
  }

  function failed(bot, q, text, again) {
    bot.msg.classList.remove('thinking');
    var p = el('p', null, text), b = again ? el('button', 'cx-chip', 'Ask again') : null;
    bot.body.appendChild(p);
    if (b) { b.type = 'button'; b.onclick = function () { if (state.busy) return; p.remove(); b.remove(); bot.msg.classList.add('thinking'); state.busy = true; send.disabled = true; request(q, bot); }; bot.body.appendChild(b); }
  }
  function request(q, bot) {
    var steps = (MARKET_RE.test(q) || (state.context && state.context.ciks && state.context.ciks.length && BACK_RE.test(q)))
      ? ['Reading the filings index…', 'Building the table…']
      : FORECAST_RE.test(q)
      ? ['Finding the company…', 'Collecting annual and quarterly figures…', 'Reading the latest earnings release…', 'Scanning company and industry news…', 'Thinking it through, about a minute…']
      : LEAD_RE.test(q)
      ? ['Finding the company…', 'Reading the 8-K filings…', 'Checking names against the filing text…']
      : TREND_RE.test(q)
        ? ['Finding the company…', 'Collecting each annual report…', 'Building the chart…']
        : ['Finding the company…', 'Gathering SEC figures…', 'Writing the answer…', 'Checking every figure…'];
    var stop = setStatus(bot, steps);
    var payload = { message: q };
    if (state.cik) payload.cik = state.cik;
    if (state.context) payload.context = state.context;
    if (state.history.length && !fresh) payload.history = state.history.slice(-2);
    if ($('cx-asof').value) payload.as_of = $('cx-asof').value;
    if (state.sessionId && state.connected) payload.session_id = state.sessionId;
    state.controller = window.AbortController ? new AbortController() : null;
    fetch('/v1/chat', { method: 'POST', headers: headers(), body: JSON.stringify(payload), signal: state.controller && state.controller.signal })
      .then(function (r) { return r.json().then(function (b) { return { status: r.status, body: b }; }); })
      .then(function (res) {
        stop();
        if (res.status !== 200) {
          var er = res.body.error || {};
          // a busy model (503 model_busy) or this minute's limit passes: the same question can go again, in place
          failed(bot, q, er.message || ('Error ' + res.status), res.status === 503 || er.code === 'rate_limited');
          return;
        }
        var reply = res.body; reply._asked = payload.as_of || today();
        showReply(bot, reply, true, q);
        remember(q, reply);
        if (reply.session_id && state.connected) {
          var fresh = !state.sessionId;
          state.sessionId = reply.session_id; setHash();
          if (fresh) loadSessions();
        } else if (!state.connected) {
          var log = sload('cx_demo') || []; log.push({ q: q, reply: reply }); sstore('cx_demo', log.slice(-30));
        }
      })
      .catch(function () { stop(); failed(bot, q, 'Network error. Try again.', true); })
      .finally(function () { state.busy = false; send.disabled = !input.value.trim(); state.controller = null; });
  }

  // What the next question can refer back to: the previous answer's companies and the last two
  // exchanges. A list answer replaces the company in focus; a company answer keeps it.
  function remember(q, reply) {
    if (!reply) return;
    state.context = reply.context || null;
    if (reply.context && reply.context.ciks && reply.context.ciks.length) state.cik = null;
    state.history.push({ q: String(q || '').slice(0, 500), a: String(reply.answer || '').slice(0, 1100) });
    state.history = state.history.slice(-4);
  }

  function newChat() {
    transition(function () {
      thread.textContent = ''; state.sessionId = null; state.cik = null; state.context = null; state.history = []; setHash();
      body.dataset.state = 'home'; $('cx-company-chip').hidden = true; $('cx-title').textContent = '';
      drawer(false); markCurrent(); sstore('cx_demo', []);
    });
    closeSideOnMobile(); input.focus();
  }

  // ---- saved sessions (own API key only) ----
  function setHash() {
    var h = state.sessionId ? '#s=' + state.sessionId : '';
    if (location.hash !== h) history.replaceState(null, '', location.pathname + location.search + h);
  }
  function markCurrent() {
    document.querySelectorAll('.cx-session').forEach(function (li) { li.setAttribute('aria-current', li.dataset.id === state.sessionId ? 'true' : 'false'); });
  }
  function loadSessions() {
    var list = $('cx-session-list'), hint = $('cx-session-hint');
    if (!state.connected) { list.textContent = ''; hint.hidden = false; return; }
    hint.hidden = true;
    fetch('/v1/chat/sessions?limit=100', { headers: headers() }).then(function (r) { return r.ok ? r.json() : { data: [] }; }).then(function (b) {
      list.textContent = '';
      b.data.forEach(function (s, i) {
        var li = el('li', 'cx-session'); li.dataset.id = s.id; li.style.animationDelay = Math.min(i, 12) * 0.02 + 's';
        var open = el('button', 'open', s.title); open.type = 'button'; open.title = s.title;
        open.onclick = function () { openSession(s.id); };
        var del = el('button', 'del'); del.type = 'button'; del.setAttribute('aria-label', 'Delete chat'); del.title = 'Delete chat';
        del.appendChild(svg('<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>'));
        del.onclick = function () {
          li.style.transition = 'opacity .2s, transform .2s'; li.style.opacity = '0'; li.style.transform = 'translateX(-8px)';
          fetch('/v1/chat/sessions/' + s.id, { method: 'DELETE', headers: headers() }).then(function () {
            li.remove(); if (state.sessionId === s.id) newChat();
          });
        };
        li.appendChild(open); li.appendChild(del); list.appendChild(li);
      });
      if (!b.data.length) { hint.textContent = 'Your chats will appear here.'; hint.hidden = false; }
      markCurrent();
    });
  }
  function openSession(id) {
    fetch('/v1/chat/sessions/' + id, { headers: headers() }).then(function (r) { return r.ok ? r.json() : null; }).then(function (s) {
      if (!s) { state.sessionId = null; setHash(); return; }
      transition(function () {
        thread.textContent = ''; state.sessionId = s.id; state.cik = s.company_cik; state.context = null; state.history = []; setHash();
        body.dataset.state = 'chat'; titled(); drawer(false);
        var lastQ = '';
        s.messages.forEach(function (m) {
          if (m.role === 'user') { addUser(m.content); lastQ = m.content; }
          else if (m.reply) { var bot = addBot(); showReply(bot, m.reply, false, lastQ); remember(lastQ, m.reply); }
        });
        markCurrent(); keepScrolled(true);
      });
      closeSideOnMobile();
    });
  }

  // ---- account / API key ----
  function setAccount() {
    $('cx-account-name').textContent = state.connected ? 'Connected' : 'Demo mode';
    $('cx-account-sub').textContent = state.connected ? state.key.slice(0, 14) + '… · Profile' : 'Connect a key · Theme';
    $('cx-avatar').textContent = state.connected ? 'K' : 'D';
  }
  function connect(key) {
    return fetch('/v1/chat/sessions?limit=1', { headers: { 'X-API-Key': key } }).then(function (r) {
      if (!r.ok) throw new Error(r.status === 401 ? 'That key was not accepted.' : 'Could not check the key (HTTP ' + r.status + ').');
      state.key = key; state.connected = true; store(KEY, key); setAccount(); loadSessions();
      window.Shell.syncTheme(key).then(function (p) { state.profile = p; });
    });
  }
  // The profile: the key, and the theme for chat and the Explorer (#12), saved with the key.
  function showProfile() {
    $('cx-connected').hidden = !state.connected; $('cx-key-form').hidden = state.connected;
    if (state.connected) {
      // no character of the key is shown, not even its prefix (security, PM 18 Dec)
      $('cx-connected-name').textContent = state.profile && (state.profile.label || (state.profile.key_id ? String(state.profile.key_id).slice(0, 8) : '')) || 'Key connected';
      $('cx-connected-sub').textContent = state.profile ? state.profile.plan + ' plan' : '';
    }
    $('cx-key-error').hidden = true; $('cx-key-input').value = '';
    if (!$('cx-key-modal').open) $('cx-key-modal').showModal();
  }
  $('cx-account').onclick = showProfile;
  $('cx-profile-close').onclick = function () { $('cx-key-modal').close(); };
  $('cx-disconnect').onclick = function () {
    state.key = DEMO; state.connected = false; state.profile = null; store(KEY, null); setAccount(); loadSessions(); newChat(); showProfile();
  };
  $('cx-key-form').addEventListener('submit', function (e) {
    e.preventDefault();
    var k = $('cx-key-input').value.trim(); if (!k) return;
    $('cx-key-save').disabled = true;
    connect(k).then(function () { $('cx-key-modal').close(); newChat(); })
      .catch(function (err) { var x = $('cx-key-error'); x.textContent = err.message; x.hidden = false; })
      .finally(function () { $('cx-key-save').disabled = false; });
  });
  $('cx-key-demo').onclick = function () { $('cx-key-modal').close(); };
  window.Shell.picker($('cx-theme-host'), function (t) {
    if (!state.connected) { $('cx-theme-note').textContent = 'Saved in this browser. Connect a key to keep it on every device.'; return; }
    window.Shell.saveTheme(state.key, t).then(function (p) {
      $('cx-theme-note').textContent = p ? 'Saved to your profile; it follows this key to other browsers.' : 'Saved in this browser only.';
    });
  });

  // ---- layout controls ----
  var mobile = window.matchMedia('(max-width: 860px)');
  function closeSideOnMobile() { if (mobile.matches) { body.classList.remove('side-open'); $('cx-scrim').hidden = true; } }
  $('cx-collapse').onclick = function () { if (mobile.matches) closeSideOnMobile(); else body.classList.add('side-closed'); };
  $('cx-open-side').onclick = function () {
    if (mobile.matches) { body.classList.add('side-open'); $('cx-scrim').hidden = false; } else body.classList.remove('side-closed');
  };
  $('cx-scrim').onclick = closeSideOnMobile;
  $('cx-new').onclick = newChat;
  $('cx-company-chip').onclick = function () { drawer(!body.classList.contains('drawer-open')); };
  $('cx-drawer-close').onclick = function () { drawer(false); };
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { drawer(false); closeSideOnMobile(); } });
  $('cx-asof-btn').onclick = function () {
    var d = $('cx-asof'); d.hidden = !d.hidden; this.classList.toggle('on', !d.hidden);
    if (!d.hidden) d.focus(); else { d.value = ''; $('cx-asof-label').textContent = 'Latest data'; }
  };
  $('cx-asof').onchange = function () { $('cx-asof-label').textContent = this.value ? 'As of ' + this.value : 'Latest data'; };

  function autosize() { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 200) + 'px'; }
  input.addEventListener('input', function () { autosize(); send.disabled = state.busy || !input.value.trim(); });
  input.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit')); }
  });
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var q = input.value; if (!q.trim() || state.busy) return;
    input.value = ''; autosize(); ask(q);
  });
  document.querySelectorAll('.cx-card[data-q]').forEach(function (b) { b.addEventListener('click', function () { ask(b.getAttribute('data-q')); }); });

  // ---- start ----
  setAccount();
  // one key store for the whole site (P1-2): chat used prov_key, everything else prv_api_key. Read both once,
  // keep the key under prv_api_key only
  var saved = load(KEY) || load('prov_key');
  if (load('prov_key') != null) { if (saved) store(KEY, saved); store('prov_key', null); }
  var hashId = (/^#s=([0-9a-f-]{36})$/.exec(location.hash) || [])[1];
  var qs0 = new URLSearchParams(location.search), q0 = qs0.get('q');
  if (/^\d{1,10}$/.test(qs0.get('cik') || '')) state.cik = qs0.get('cik');
  var a0 = qs0.get('as_of'); if (/^\d{4}-\d{2}-\d{2}$/.test(a0 || '') && $('cx-asof')) { $('cx-asof').value = a0; try { $('cx-asof').dispatchEvent(new Event('change')); } catch (e) {} }
  var ready = saved && saved !== DEMO ? connect(saved).catch(function (e) { if (/not accepted/.test(e.message)) store(KEY, null); }) : Promise.resolve();
  ready.then(function () {
    loadSessions();
    if (hashId && state.connected) openSession(hashId);
    else if (!state.connected && (sload('cx_demo') || []).length) {
      body.dataset.state = 'chat'; titled();
      sload('cx_demo').forEach(function (t) { addUser(t.q); showReply(addBot(), t.reply, false, t.q); remember(t.q, t.reply); });
      keepScrolled(true);
    }
    if (q0) { ask(q0); history.replaceState(null, '', location.pathname + location.hash); }
  });
  if (mobile.matches) { body.classList.remove('side-open'); input.placeholder = 'Ask about a company…'; }
  input.focus();
})();
