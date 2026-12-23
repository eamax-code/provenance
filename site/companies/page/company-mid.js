/* The company page's middle sections (budget item 1, 8 Dec): the financial statements, events, filings and the
   "Get this via API" panel. company.js loads this once the first screen is drawn and calls it on every render. */
(function () {
  'use strict';
  var P = window.CompanyPage, $ = P.$, el = P.ui.el, fmt = P.ui.fmt, srcLink = P.ui.srcLink, DOT = P.ui.DOT, dv = P.ui.dv, anchor = P.ui.anchor;
  var narrow = window.matchMedia('(max-width: 760px)'), data = null;
  var tab = 'income', filingFilter = 'reports', eventFilter = 'all', eventsAll = false;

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
    if (tab === 'income') { var dh = el('section', { class: 'dv', 'aria-label': 'Dividends' }); box.appendChild(dh); dv().then(function (D) { return D.load(P.cik, { asOf: d.as_of }).then(function (r) { if (!dh.isConnected) return; D.block(dh, r, { cols: idx.map(function (i) { return st.fiscal_years[i]; }), basis: 'as_reported', period: 'annual', newestFirst: narrow.matches }); anchor(dh); }); }).catch(function () { if (dh.isConnected && P.lost) P.lost(dh); }); }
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

  // P2-16: what a Form 25 removed, as filed; only common or depositary speaks to the shares (form25.md)
  var CLASS = { common: 'common stock', preferred: 'preferred stock', depositary: 'depositary shares', debt: 'debt', warrants: 'warrants', rights: 'rights', units: 'units', fund: 'fund shares' };
  var WHY = { not_read: 'The filing is read the day after it is filed.', paper: 'A paper filing, with no document to read.', missing: 'The document is not in the SEC Archives.' };
  function removed(s) {
    if (!s) return null;
    var c = s.classes || [], names = c.map(function (k) { return CLASS[k] || k; });
    var t = s.description ? 'Removed: “' + s.description + '”' + (names.length ? ' (' + names.join(', ') + ')' : '') + (s.exchange ? ', from ' + s.exchange : '') + '.' : WHY[s.reason] || 'The filing does not describe the security.';
    return c.length && c.indexOf('common') < 0 && c.indexOf('depositary') < 0 ? t + ' This filing does not name the common stock.' : t;
  }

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
          e.linked_event && e.linked_event.source_url ? ['. Announced in ', srcLink('an 8-K (item 4.01) on ' + P.date(e.linked_event.filing_date), e.linked_event.source_url, 'Opens the filing on sec.gov'), '.'] : []).concat(
          e.security ? ['. ', el('span', { class: 'ev-sec', text: removed(e.security) })] : []))]),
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

  window.CompanyMid = function (d) { data = d; apiPanel(d.company); statements(d); events(d); filings(d); };
})();
