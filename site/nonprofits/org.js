/* A nonprofit's profile (ticket 12; pv's NP-4, docs/contracts/nonprofits.md) at /nonprofits/org/?id=us:EIN or ca:BN.
   Rules (PM): figures as filed, never summed across organizations or years; derived values only as the API gives them,
   labelled; codes shown as given until labels exist; directors as a count; Schedule 3 bands as filed (ranges and
   counts, never a point value); no filer-written text; citations as text unless hand_checked; reader notes word for
   word from notes_detail. The key goes in a header (the demo key without one). Text goes in through textContent only. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var el = function (tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { var v = attrs[k]; if (v == null || v === '') return; if (k === 'text') n.textContent = v; else n.setAttribute(k, v); });
    (kids || []).forEach(function (c) { if (c != null && c !== '') n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  };
  var key = function () { try { return localStorage.getItem('prv_api_key') || 'demo'; } catch (e) { return 'demo'; } };
  var get = function (url) { return fetch(url, { headers: { Accept: 'application/json', 'X-API-Key': key() } }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (b) { return { ok: r.ok, status: r.status, b: b }; }); }); };
  var MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
  var day = function (s) { var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || ''); return m ? +m[3] + ' ' + MON[m[2] - 1] + ' ' + m[1] : s || ''; };
  var ein = function (e) { return e && e.length === 9 ? e.slice(0, 2) + '-' + e.slice(2) : e; };
  var title = function (s) { return s && s === s.toUpperCase() ? s.toLowerCase().replace(/\b([a-z])/g, function (m) { return m.toUpperCase(); }) : s; };
  var money = function (v, cur) { return v == null ? '—' : (v < 0 ? '−' : '') + (cur === 'USD' ? '$' : (cur || 'CAD') + ' ') + Math.abs(v).toLocaleString('en-US', { maximumFractionDigits: 2 }); };
  // a citation is text until it has been hand-checked; then (and only then) its link
  var cite = function (c) { if (!c) return null; return el('p', { class: 'np-cite' }, ['Source: ', c.hand_checked && c.url ? el('a', { href: c.url, target: '_blank', rel: 'noopener', text: c.text }) : c.text]); };
  var kv = function (pairs) { return el('dl', { class: 'np-kv' }, [].concat.apply([], pairs.filter(function (p) { return p[1] != null && p[1] !== ''; }).map(function (p) { return [el('dt', { text: p[0] }), el('dd', {}, [p[1]])]; }))); };
  var sec = function (id, h, kids) { return el('section', { class: 'np-sec', 'aria-labelledby': id }, [el('h2', { id: id, text: h })].concat(kids)); };
  var shown = {};
  function notes(b) {
    (b.notes_detail || []).filter(function (n) { return n.audience === 'reader'; }).forEach(function (n) { if (!shown[n.text]) { shown[n.text] = 1; $('np-notes').appendChild(el('li', { text: n.text })); } });
  }
  function fail(r, what) {
    $('np-org').setAttribute('aria-busy', 'false');
    $('np-org').replaceChildren(el('h1', { class: 'state-title', text: r.status === 404 ? 'No ' + what + ' with this number in the data' : r.status === 429 ? 'Too many requests this minute' : 'This page could not load' }),
      el('p', {}, [r.status === 404 ? 'Search again on ' : 'Try again in a moment, or go back to ', el('a', { href: '/nonprofits/', text: 'Nonprofits' }), '.']));
  }

  /* ---- a US exempt organization ---- */
  var HIST = { irs_auto_revoked: 'Exemption automatically revoked (IRS list)', irs_reinstated: 'Exemption reinstated (IRS list)', irs_terminated_990n: 'Terminated (IRS Form 990-N data)' };
  function us(id) {
    return get('/v1/nonprofits/' + encodeURIComponent(id)).then(function (r) {
      if (!r.ok) return fail(r, 'US organization');
      var b = r.b, loc = b.location || {}, c = b.classification || {}, s = b.status || {}, p = b.pub78, m = b.bmf_summary;
      document.title = title(b.name) + ' (EIN ' + ein(b.ein) + ') · Provenance';
      var parts = [
        el('header', { class: 'np-head' }, [el('h1', { text: title(b.name) }), el('p', { class: 'np-meta', text: ['EIN ' + ein(b.ein), [title(loc.city), loc.region, loc.postal_code].filter(Boolean).join(' '), 'United States'].filter(Boolean).join(' · ') })]),
        sec('t-status', 'Status', [el('p', { class: 'np-status', text: s.text + (s.as_of ? ', as of ' + day(s.as_of) : '') }), cite(s.citation),
          (b.status_history || []).length ? el('ul', { class: 'np-hist' }, b.status_history.map(function (h) { return el('li', {}, [el('b', { text: HIST[h.type] || h.type }), ' · effective ' + day(h.effective_date) + (h.posted_date ? ', posted ' + day(h.posted_date) : ''), cite(h.citation)]); })) : null]),
        sec('t-class', 'IRS classification', [el('p', { class: 'muted small', text: 'Codes as the IRS master file gives them.' }), kv([['Subsection', c.subsection ? '501(c)(' + c.subsection + ')' : null], ['Classification code', c.classification], ['Foundation code', c.foundation_code], ['NTEE code', c.ntee_code], ['Deductibility code', c.deductibility_code], ['Ruling year', c.ruling_year != null ? String(c.ruling_year) : null]]), cite(b.citation)]),
        p ? sec('t-pub78', 'Publication 78', [el('p', { text: p.text || (p.listed ? 'Listed in Publication 78' + (p.deductibility ? ' (deductibility ' + p.deductibility + ')' : '') + '.' : 'Not listed in Publication 78.') }), cite(p.citation)]) : null,
        m ? sec('t-bmf', 'IRS master file summary', [el('p', { class: 'muted small', text: m.label + '. The amounts the master file holds for one tax period, not a financial statement.' }), kv([['Assets', m.assets != null ? money(m.assets, m.currency) : null], ['Income', m.income != null ? money(m.income, m.currency) : null], ['Revenue', m.revenue != null ? money(m.revenue, m.currency) : null]]), cite(m.citation)]) : null,
        (b.epostcard_years || []).length ? sec('t-990n', 'Form 990-N (e-Postcard)', [el('p', { text: 'Filed for ' + b.epostcard_years.join(', ') + '.' })]) : null,
        b.sec_company ? sec('t-sec', 'Also an SEC filer', [el('p', {}, ['Same EIN as ', el('a', { href: '/companies/' + parseInt(b.sec_company.cik, 10), text: title(b.sec_company.name) }), '.'])]) : null
      ];
      $('np-org').setAttribute('aria-busy', 'false');
      $('np-org').replaceChildren.apply($('np-org'), parts.filter(Boolean));
      notes(b);
    });
  }

  /* ---- a Canadian registered charity ---- */
  function lineName(l) { return l.label || 'Line ' + l.line; }
  var DERIVED = { net_assets: 'Net assets', contributions: 'Contributions', government_revenue: 'Government revenue', total_revenue: 'Total revenue (line 4700 left blank)' };
  function year(y, cur, i) {
    var rows = (y.lines || []).map(function (l) {
      var differs = l.check && l.check.differs;
      return el('tr', {}, [el('th', { scope: 'row', text: lineName(l) }), el('td', { class: 'np-line', text: l.label ? l.line : '' }), el('td', { class: 'n', text: money(l.value, l.unit || cur) }),
        el('td', { class: 'np-note', text: differs ? 'The filed total differs from its lines (' + money(l.check.lines_sum, l.unit || cur) + '); both as filed' : l.concept === 'compensation_total' && !/4880/.test(l.label || '') ? 'Line 4880: total expenditure on all compensation' : l.quality_status === 'ambiguous_mapping' ? 'Line mapping ambiguous' : '' })]);
    }).concat((y.derived || []).map(function (d) {
      return el('tr', { class: 'np-derived' }, [el('th', { scope: 'row' }, [DERIVED[d.concept] || d.concept, ' ', el('span', { class: 'tag', text: 'derived' })]), el('td', { class: 'np-line', text: '' }), el('td', { class: 'n', text: money(d.value, d.unit || cur) }),
        el('td', { class: 'np-note', text: d.formula || (d.derivation ? 'Worked out here: ' + d.derivation.replace(/\bl\.(\d{4})\b/g, 'line $1') : '') + (d.quality_status === 'partial_components' ? '; some parts not filed' : '') })]);
    }));
    var b = y.bands;
    var bands = b ? el('div', { class: 'np-bands' }, [el('h4', { text: 'Compensation (Schedule 3), as filed' }),
      kv([['Full-time positions', b.full_time_positions != null ? String(b.full_time_positions) : null], ['Part-time positions', b.part_time_count != null ? String(b.part_time_count) : null], ['Part-time compensation', b.part_time_compensation != null ? money(b.part_time_compensation, cur) : null], [b.total_compensation_label || 'Total compensation', b.total_compensation != null ? money(b.total_compensation, cur) : null]]),
      el('div', { class: 'tw' }, [el('table', { class: 'np-t' }, [el('thead', {}, [el('tr', {}, [el('th', { scope: 'col', text: 'Annual compensation, ten highest-paid full-time positions' }), el('th', { scope: 'col', class: 'n', text: 'Positions' })])]),
        el('tbody', {}, (b.bands || []).map(function (x) { return el('tr', {}, [el('td', { text: x.range }), el('td', { class: 'n', text: x.count == null ? '—' : String(x.count) })]); }))])])]) : null;
    var gifts = (y.gifts_to_qualified_donees || []).length ? el('div', { class: 'np-gifts' }, [el('h4', { text: 'Gifts to qualified donees, as filed' }),
      el('div', { class: 'tw' }, [el('table', { class: 'np-t' }, [el('thead', {}, [el('tr', {}, ['Recipient', 'Where', 'Cash', 'Non-cash'].map(function (h, i) { return el('th', { scope: 'col', class: i > 1 ? 'n' : null, text: h }); }))]),
        el('tbody', {}, y.gifts_to_qualified_donees.map(function (g) {
          return el('tr', {}, [el('td', {}, [g.recipient_np_key ? el('a', { href: '/nonprofits/org/?id=' + encodeURIComponent(g.recipient_np_key), text: title(g.recipient) }) : title(g.recipient), g.recipient_bn ? el('span', { class: 'muted small', text: ' BN ' + g.recipient_bn }) : null, g.associated ? el('span', { class: 'tag', text: 'associated' }) : null]),
            el('td', { text: [title(g.city), g.region].filter(Boolean).join(', ') }), el('td', { class: 'n', text: money(g.cash, g.currency || cur) }), el('td', { class: 'n', text: g.non_cash == null ? '—' : money(g.non_cash, g.currency || cur) })]);
        }))])])]) : null;
    // the newest year open, earlier ones a click away (each as filed; nothing is added across years)
    return el('details', { class: 'np-year', open: i === 0 ? 'open' : null }, [
      el('summary', {}, [el('h3', { text: 'Fiscal period ending ' + day(y.period_end) })]),
      el('div', { class: 'tw' }, [el('table', { class: 'np-t np-fin' }, [el('thead', {}, [el('tr', {}, [el('th', { scope: 'col', text: 'T3010 line' }), el('th', { scope: 'col', text: 'Line' }), el('th', { scope: 'col', class: 'n', text: 'Amount (' + cur + ')' }), el('th', { scope: 'col', text: '' })])]), el('tbody', {}, rows)])]),
      cite(((y.lines || [])[0] || {}).citation), bands, gifts]);
  }
  function ca(id) {
    return Promise.all([get('/v1/charities/ca/' + encodeURIComponent(id)), get('/v1/charities/ca/' + encodeURIComponent(id) + '/financials')]).then(function (rs) {
      var r = rs[0], f = rs[1];
      if (!r.ok) return fail(r, 'Canadian charity');
      var b = r.b, loc = b.location || {}, d = b.designation || {}, s = b.status || {}, cur = (f.ok && f.b.currency) || 'CAD';
      document.title = title(b.name) + ' (BN ' + b.bn + ') · Provenance';
      var yrs = f.ok ? f.b.years || [] : [];
      var parts = [
        el('header', { class: 'np-head' }, [el('h1', { text: title(b.name) }), el('p', { class: 'np-meta', text: ['BN ' + b.bn, [title(loc.city), loc.region].filter(Boolean).join(', '), 'Canada', d.label ? d.label + ' (' + d.code + ')' : null].filter(Boolean).join(' · ') })]),
        sec('t-status', 'Status', [el('p', { class: 'np-status', text: s.text })]),
        sec('t-id', 'CRA registration', [kv([['Operating name', b.operating_name ? title(b.operating_name) : null], ['Designation', d.code ? d.code + ': ' + (d.label || '') : null], ['Category code', b.category ? b.category.code + (b.category.label ? ': ' + b.category.label : '') : null], ['Sub-category', b.sub_category]]), cite(b.citation)]),
        (b.returns || []).length ? sec('t-returns', 'Returns filed (T3010)', [el('div', { class: 'tw' }, [el('table', { class: 'np-t' }, [el('thead', {}, [el('tr', {}, ['Fiscal period end', 'Form', 'Directors', 'Program areas (code: share)'].map(function (h) { return el('th', { scope: 'col', text: h }); }))]),
          el('tbody', {}, b.returns.map(function (x) { return el('tr', {}, [el('td', { text: day(x.period_end) }), el('td', { text: x.form_id ? 'T3010 (' + x.form_id + ')' : 'T3010' }), el('td', { class: 'n', text: x.directors_count == null ? '—' : String(x.directors_count) }), el('td', { text: (x.program_areas || []).map(function (a) { return a.code + (a.pct != null ? ': ' + a.pct + '%' : ''); }).join(', ') })]); }))])]),
          el('p', { class: 'muted small', text: 'Directors are a count, never names; program areas are the CRA codes as filed.' })]) : null,
        sec('t-fin', 'Figures filed', yrs.length ? [el('p', { class: 'muted small', text: 'Each year as its T3010 filed it. Nothing is added across years.' })].concat(yrs.map(function (y, i) { return year(y, cur, i); })) : [el('p', { class: 'muted', text: f.ok ? 'No T3010 figures in the data for this charity.' : 'The figures could not load just now.' })])
      ];
      $('np-org').setAttribute('aria-busy', 'false');
      $('np-org').replaceChildren.apply($('np-org'), parts.filter(Boolean));
      notes(b); if (f.ok) notes(f.b);
    });
  }

  var id = new URLSearchParams(location.search).get('id') || '', m = /^(us|ca):([0-9A-Za-z]+)$/.exec(id);
  if (!m) { fail({ status: 404 }, 'organization'); return; }
  (m[1] === 'us' ? us(m[2]) : ca(m[2].toUpperCase())).catch(function () { fail({ status: 0 }, ''); });
})();
