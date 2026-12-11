/* The market calendar (P2-3, pv's AV-9; docs/contracts/market-calendar.md): earnings releases filed and expected, 10-K
   and 10-Q due dates, late notices, IPO pricings and lock-up ends, splits, across every company. A filed item links its
   sec.gov/Archives filing; a derived one (expected, due, lock-up end) says its rule in words and never looks filed.
   Without a key: the keyless window (7 days back to 30 ahead). With a saved key: any range of up to 92 days. The iCal
   link never carries a key. State (view, date, kinds) lives in the URL. Text goes in through textContent only. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var el = function (tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { var v = attrs[k]; if (v == null || v === false) return; if (k === 'text') n.textContent = v; else n.setAttribute(k, v); });
    (kids || []).forEach(function (c) { if (c != null && c !== '') n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  };
  var ARCHIVE = /^https:\/\/www\.sec\.gov\/Archives\//;
  var KINDS = [['earnings', 'Earnings'], ['filing_deadline', 'Filing deadlines'], ['late_notice', 'Late notices'], ['ipo', 'IPOs'], ['split', 'Splits']];
  var TIME = { 'pre-market': 'before the market opened', 'during-market': 'during market hours', 'market-hours': 'during market hours', 'post-market': 'after the market closed' };
  var MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' '), DAYS = 'Mon Tue Wed Thu Fri Sat Sun'.split(' ');
  var iso = function (d) { return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); };
  var parse = function (s) { var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || ''); return m ? new Date(+m[1], m[2] - 1, +m[3]) : null; };
  var add = function (d, n) { var x = new Date(d); x.setDate(x.getDate() + n); return x; };
  var day = function (s) { var d = parse(String(s || '').slice(0, 10)); return d ? d.getDate() + ' ' + MON[d.getMonth()] + ' ' + d.getFullYear() : s || ''; };
  var humanDates = function (t) { return String(t || '').replace(/\b(\d{4}-\d{2}-\d{2})\b/g, function (m) { return day(m); }); };
  var key = function () { try { var k = localStorage.getItem('prv_api_key'); return k && k !== 'demo' ? k : null; } catch (e) { return null; } };
  var today = parse(iso(new Date()));
  var WIN = [add(today, -7), add(today, 30)]; // the keyless window, as the .ics

  // state from the URL: ?view=week|month|list&date=YYYY-MM-DD&kinds=a,b
  var q = new URLSearchParams(location.search);
  var S = { view: /^(week|month|list)$/.test(q.get('view') || '') ? q.get('view') : (matchMedia('(max-width: 760px)').matches ? 'list' : 'week'),
    at: parse(q.get('date')) || today, kinds: null };
  var qk = (q.get('kinds') || '').split(',').filter(function (k) { return KINDS.some(function (x) { return x[0] === k; }); });
  S.kinds = qk.length ? qk : KINDS.map(function (x) { return x[0]; });

  function range() {
    var a, b;
    if (S.view === 'month') { a = new Date(S.at.getFullYear(), S.at.getMonth(), 1); b = new Date(S.at.getFullYear(), S.at.getMonth() + 1, 0); }
    else if (S.view === 'week') { a = add(S.at, -((S.at.getDay() + 6) % 7)); b = add(a, 6); }
    else { a = add(S.at, -((S.at.getDay() + 6) % 7)); b = add(a, 13); } // the list: two weeks from the week's Monday
    return [a, b];
  }
  function clamp(r) { return key() ? r : [r[0] < WIN[0] ? WIN[0] : r[0], r[1] > WIN[1] ? WIN[1] : r[1]]; }

  var cache = {};
  function load(r) {
    var f = iso(r[0]), t = iso(r[1]), k = key(), id = f + '|' + t + '|' + (k ? 'k' : 'p');
    if (cache[id]) return cache[id];
    var url = (k ? '/v1/calendar/market' : '/v1/public/calendar/market') + '?from=' + f + '&to=' + t + '&limit=1000';
    var h = { Accept: 'application/json' }; if (k) h['X-API-Key'] = k;
    cache[id] = fetch(url, { headers: h }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (b) { if (!res.ok) { delete cache[id]; } return { ok: res.ok, status: res.status, b: b }; });
    }).catch(function () { delete cache[id]; return { ok: false, status: 0, b: {} }; });
    return cache[id];
  }

  /* one item: what it is, the company, and its filing or its rule */
  function label(x) {
    if (x.kind === 'earnings') return x.expected ? 'Expected' : 'Earnings';
    if (x.kind === 'filing_deadline') return 'Due';
    if (x.kind === 'late_notice') return 'Late notice';
    if (x.kind === 'ipo') return x.derived ? 'Lock-up ends' : 'IPO priced';
    if (x.kind === 'split') return 'Split';
    return x.kind;
  }
  function what(x) {
    if (x.kind === 'filing_deadline') return humanDates(x.title);
    if (x.kind === 'earnings') return x.expected ? 'Earnings release expected' : 'Earnings release' + (TIME[x.time_of_day] ? ', ' + TIME[x.time_of_day] : '');
    if (x.kind === 'split') return (x.ratio ? x.ratio + ' ' : '') + (x.title || 'stock split');
    return humanDates(x.title);
  }
  function item(x, full) {
    var s = x.source || {}, c = x.company;
    var src = s.source_url && ARCHIVE.test(s.source_url)
      ? el('a', { href: s.source_url, target: '_blank', rel: 'noopener', class: 'cal-src', text: (x.expected ? 'last year’s ' : '') + (s.form || 'filing') + ' filed ' + day(s.filed_date) })
      : (s.form ? el('span', { class: 'cal-src', text: s.form + (s.filed_date ? ' filed ' + day(s.filed_date) : '') }) : null);
    var who = c ? el('a', { href: '/companies/' + parseInt(c.cik, 10), class: 'cal-co', text: c.name + (c.ticker ? ' (' + c.ticker + ')' : '') }) : null;
    var met = x.kind === 'filing_deadline' && !x.upcoming && x.met != null && x.companies != null ? el('span', { class: 'cal-met', text: x.met + ' of ' + x.companies + ' filed' }) : null; // the title already counts those due
    var basis = x.derived && x.basis ? (full ? el('p', { class: 'cal-basis', text: humanDates(x.basis) }) : null) : null;
    return el('li', { class: 'cal-item ' + (x.derived ? 'is-derived' : 'is-filed'), 'data-kind': x.kind, title: x.derived && x.basis && !full ? humanDates(x.basis) : null }, [
      el('span', { class: 'cal-k ' + (x.derived ? 'is-derived' : 'is-filed'), text: label(x) }),
      el('span', { class: 'cal-what' }, [who, who ? ' · ' : '', what(x), met ? ' · ' : '', met]),
      src, basis]);
  }
  var shown = function (d) { return (d.data || []).filter(function (x) { return S.kinds.indexOf(x.kind) >= 0; }); };
  var byDate = function (rows) { var m = {}; rows.forEach(function (x) { (m[x.date] = m[x.date] || []).push(x); }); return m; };
  // in a day, the rarer kinds first, then earnings; filed before expected
  var ORDER = { late_notice: 0, ipo: 1, split: 2, filing_deadline: 3, earnings: 4 };
  var sortDay = function (a, b) { return (ORDER[a.kind] - ORDER[b.kind]) || ((a.expected ? 1 : 0) - (b.expected ? 1 : 0)) || String((a.company || {}).name || '').localeCompare(String((b.company || {}).name || '')); };

  var low = function (k) { return k.toLowerCase().replace(/^ipo/, 'IPO'); };
  function dayHead(d) { return DAYS[(d.getDay() + 6) % 7] + ' ' + d.getDate() + ' ' + MON[d.getMonth()]; }
  function more(ul, rows, cap) {
    if (rows.length <= cap) return null;
    var b = el('button', { type: 'button', class: 'linkish cal-more', 'aria-expanded': 'false', text: '+ ' + (rows.length - cap) + ' more' });
    b.addEventListener('click', function () { rows.slice(cap).forEach(function (x) { ul.appendChild(item(x, false)); }); b.remove(); });
    return b;
  }
  function week(rows, r) {
    var m = byDate(rows), grid = el('div', { class: 'cal-week' });
    for (var i = 0; i < 7; i++) {
      var d = add(r[0], i), list = (m[iso(d)] || []).sort(sortDay), ul = el('ul', { class: 'cal-list' }, list.slice(0, 8).map(function (x) { return item(x, false); }));
      grid.appendChild(el('section', { class: 'cal-day' + (iso(d) === iso(today) ? ' is-today' : ''), 'aria-label': dayHead(d) }, [
        el('h3', { text: dayHead(d) }), list.length ? ul : el('p', { class: 'cal-none', text: 'Nothing' }), more(ul, list, 8)]));
    }
    return grid;
  }
  function month(rows, r) {
    var m = byDate(rows), first = add(r[0], -((r[0].getDay() + 6) % 7)), grid = el('div', { class: 'cal-month', role: 'grid', 'aria-label': MON[r[0].getMonth()] + ' ' + r[0].getFullYear() });
    grid.appendChild(el('div', { class: 'cal-mhead', role: 'row' }, DAYS.map(function (n) { return el('span', { role: 'columnheader', text: n }); })));
    for (var d = first; d <= r[1] || (d.getDay() + 6) % 7 !== 0; d = add(d, 1)) {
      var list = m[iso(d)] || [], inMonth = d.getMonth() === r[0].getMonth(), counts = {};
      list.forEach(function (x) { var k = label(x); counts[k] = (counts[k] || 0) + 1; });
      var cell = el('button', { type: 'button', role: 'gridcell', class: 'cal-mday' + (inMonth ? '' : ' is-out') + (iso(d) === iso(today) ? ' is-today' : ''), 'data-date': iso(d),
        'aria-label': dayHead(d) + ': ' + (list.length ? Object.keys(counts).map(function (k) { return counts[k] + ' ' + low(k); }).join(', ') : 'nothing') }, [
        el('b', { text: String(d.getDate()) }),
        el('span', { class: 'cal-mcounts' }, Object.keys(counts).map(function (k) { return el('span', { class: 'cal-k ' + (k === 'Expected' || k === 'Due' || k === 'Lock-up ends' ? 'is-derived' : 'is-filed'), text: counts[k] + ' ' + low(k) }); }))]);
      cell.addEventListener('click', function () { S.view = 'list'; S.at = parse(this.getAttribute('data-date')); go(true); });
      grid.appendChild(cell);
    }
    return grid;
  }
  // the chosen day (a month cell, or today) keeps its place in the list even when nothing is dated on it
  function listView(rows, pick) {
    var m = byDate(rows), dates = Object.keys(m).sort();
    if (!dates.length) return null;
    if (!m[pick]) { m[pick] = []; dates = dates.concat(pick).sort(); }
    return el('div', { class: 'cal-days' }, dates.map(function (k) {
      if (!m[k].length) return el('section', { class: 'cal-lday' + (k === iso(today) ? ' is-today' : ''), id: 'd-' + k }, [el('h3', { text: dayHead(parse(k)) + ' ' + parse(k).getFullYear() }), el('p', { class: 'cal-none', text: 'Nothing dated on this day.' })]);
      var list = m[k].sort(sortDay), ul = el('ul', { class: 'cal-list' }, list.slice(0, 40).map(function (x) { return item(x, true); }));
      return el('section', { class: 'cal-lday' + (k === iso(today) ? ' is-today' : ''), id: 'd-' + k }, [el('h3', { text: dayHead(parse(k)) + ' ' + parse(k).getFullYear() }), ul, more(ul, list, 40)]);
    }));
  }

  function chips(d) {
    var box = $('cal-kinds'); box.textContent = '';
    KINDS.forEach(function (k) {
      var n = d && d.counts ? d.counts[k[0]] : null;
      var b = el('button', { type: 'button', class: 'cal-chip', 'aria-pressed': String(S.kinds.indexOf(k[0]) >= 0), 'data-kind': k[0] }, [k[1], n != null ? el('span', { class: 'cal-n', text: String(n) }) : null]);
      b.addEventListener('click', function () {
        var on = S.kinds.indexOf(k[0]) >= 0;
        if (on && S.kinds.length === 1) return; // at least one kind stays shown
        S.kinds = on ? S.kinds.filter(function (x) { return x !== k[0]; }) : S.kinds.concat(k[0]);
        go(false);
      });
      box.appendChild(b);
    });
  }
  function title(r) {
    if (S.view === 'month') return MON[r[0].getMonth()] + ' ' + r[0].getFullYear();
    return day(iso(r[0])) + ' to ' + day(iso(r[1]));
  }
  function links(r) {
    var all = S.kinds.length === KINDS.length, ks = all ? '' : 'kinds=' + S.kinds.join(',');
    $('cal-ics').href = '/v1/calendar/market.ics' + (ks ? '?' + ks : ''); // never a key: a calendar app stores and syncs this URL
  }
  // CSV is keyed like every CSV (the demo key's row cap is said from the response's own notes)
  function csv(r, notes) {
    var box = $('cal-csv'), ks = S.kinds.length === KINDS.length ? '' : '&kinds=' + S.kinds.join(',');
    box.textContent = '';
    if (window.prvCsv) box.appendChild(window.prvCsv('calendar-' + iso(r[0]), '/v1/calendar/market?from=' + iso(r[0]) + '&to=' + iso(r[1]) + ks, notes));
    if (window.prvCsv && !key()) box.appendChild(el('span', { class: 'muted small', text: ' Without a key the file uses the demo key, which caps the rows.' }));
  }
  function sync() {
    var p = new URLSearchParams(); p.set('view', S.view); if (iso(S.at) !== iso(today)) p.set('date', iso(S.at));
    if (S.kinds.length !== KINDS.length) p.set('kinds', S.kinds.join(','));
    try { history.replaceState(null, '', location.pathname + '?' + p.toString() + location.hash); } catch (e) {}
    document.querySelectorAll('.cal-views [data-view]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-view') === S.view)); });
  }

  var seq = 0;
  function go(scroll) {
    sync();
    var want = range(), r = clamp(want), body = $('cal-body'), n = ++seq;
    $('cal-range').textContent = title(want);
    links(r);
    if (r[0] > r[1]) { chips(null); body.setAttribute('aria-busy', 'false'); body.replaceChildren(el('p', { class: 'state' }, ['Without a key the calendar covers 7 days back to 30 ahead. ', el('a', { href: '/account/', text: 'Get a free key' }), ' for any range of up to 92 days.'])); return; }
    body.setAttribute('aria-busy', 'true');
    load(r).then(function (res) {
      if (n !== seq) return;
      body.setAttribute('aria-busy', 'false');
      if (!res.ok) {
        chips(null);
        var again = el('button', { type: 'button', class: 'btn small', text: 'Try again' }); again.addEventListener('click', function () { go(false); });
        body.replaceChildren(el('p', { class: 'state' }, [res.status === 429 ? 'Too many requests this minute. ' : 'The calendar could not load just now. ', again]));
        return;
      }
      var d = res.b, rows = shown(d);
      chips(d);
      var view = S.view === 'week' ? week(rows, r) : S.view === 'month' ? month(rows, want) : listView(rows, iso(S.at));
      var cut = want[0] < r[0] || want[1] > r[1] ? el('p', { class: 'cal-cut' }, ['Without a key the calendar covers ' + day(iso(WIN[0])) + ' to ' + day(iso(WIN[1])) + '. ', el('a', { href: '/account/', text: 'Get a free key' }), ' for any range of up to 92 days.']) : null;
      body.replaceChildren.apply(body, [cut, view || el('p', { class: 'state', text: 'Nothing in these dates for the kinds shown.' })].filter(Boolean));
      $('cal-notes').textContent = (d.notes || []).join(' ');
      csv(r, d.notes);
      if (scroll && S.view === 'list') { var t = $('d-' + iso(S.at)); if (t) t.scrollIntoView(); }
    });
  }

  document.querySelectorAll('.cal-views [data-view]').forEach(function (b) { b.addEventListener('click', function () { S.view = b.getAttribute('data-view'); go(false); }); });
  var step = function (dir) { S.at = S.view === 'month' ? new Date(S.at.getFullYear(), S.at.getMonth() + dir, 1) : add(S.at, 7 * dir * (S.view === 'list' ? 2 : 1)); go(false); };
  $('cal-prev').addEventListener('click', function () { step(-1); });
  $('cal-next').addEventListener('click', function () { step(1); });
  $('cal-today').addEventListener('click', function () { S.at = today; go(false); });
  go(false); // the page opens at its top; a day chosen in the month scrolls to it
})();
