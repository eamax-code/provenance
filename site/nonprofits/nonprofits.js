/* Nonprofit search (ticket 12; pv's NP-4, docs/contracts/nonprofits.md): US exempt organizations (IRS) and Canadian
   registered charities (CRA) by name, EIN or BN. Each row opens its profile. Status and designation as the API says
   them; the reader notes word for word from notes_detail. The key goes in a header, never a URL (the demo key without
   one). Nothing is summed. Text goes in through textContent only. */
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
  var ein = function (e) { return e && e.length === 9 ? e.slice(0, 2) + '-' + e.slice(2) : e; };
  var title = function (s) { return s && s === s.toUpperCase() ? s.toLowerCase().replace(/\b([a-z])/g, function (m) { return m.toUpperCase(); }) : s; };
  var COUNTRY = { US: 'United States', CA: 'Canada' };
  // a search row's designation is the bare CRA code (contract: NpSearchRow.designation: str); the profile's labels
  var DESIG = { A: 'Public foundation', B: 'Private foundation', C: 'Charitable organization' };
  var LOOSE = { looser: 1, cut_name: 1 }; // NP-5c: a response found by dropping or cutting words says so (PM); match is per response, never mixed
  var rows = [], next = null, seq = 0;

  function notes(b) {
    var r = (b.notes_detail || []).filter(function (n) { return n.audience === 'reader'; }).map(function (n) { return n.text; });
    $('np-notes').replaceChildren.apply($('np-notes'), r.map(function (t) { return el('li', { text: t }); }));
  }
  function row(x) {
    var id = x.country === 'US' ? 'EIN ' + ein(x.ein) : 'BN ' + x.bn, place = [title(x.city), x.region].filter(Boolean).join(', ');
    var status = x.country === 'US' ? (x.status && x.status.text) : (x.designation ? (DESIG[x.designation] ? DESIG[x.designation] + ' (' + x.designation + ')' : 'CRA designation ' + x.designation) : null);
    return el('li', {}, [el('a', { href: '/nonprofits/org/?id=' + encodeURIComponent(x.np_key) }, [
      el('b', { text: title(x.name) }),
      el('span', { class: 'np-meta', text: [id, place, COUNTRY[x.country] || x.country].filter(Boolean).join(' · ') }),
      el('span', { class: 'np-tag', text: [status, x.latest_year_with_financials ? 'figures to ' + x.latest_year_with_financials : null].filter(Boolean).join(' · ') })])]);
  }
  function params(off) {
    var p = new URLSearchParams();
    ['q', 'country', 'region', 'status', 'designation'].forEach(function (k) { var v = $('np-' + k).value.trim(); if (v && $('np-' + k).closest('label').hidden !== true) p.set(k, k === 'region' ? v.toUpperCase() : v); });
    p.set('limit', '20'); if (off) p.set('offset', String(off));
    return p;
  }
  function search(off) {
    var p = params(off), my = ++seq;
    if (!p.get('q') && !p.get('country') && !p.get('region') && !off) { $('np-sum').textContent = 'Type a name, an EIN or a BN, or choose a country.'; return; }
    try { var u = new URLSearchParams(p); u.delete('limit'); u.delete('offset'); history.replaceState(null, '', location.pathname + (u.toString() ? '?' + u : '')); } catch (e) {}
    if (!off) { rows = []; $('np-results').textContent = ''; $('np-sum').textContent = 'Searching…'; }
    $('np-more').hidden = true;
    fetch('/v1/nonprofits/search?' + p, { headers: { Accept: 'application/json', 'X-API-Key': key() } }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (b) { return { ok: r.ok, status: r.status, b: b }; });
    }).then(function (r) {
      if (my !== seq) return;
      if (!r.ok) {
        $('np-sum').textContent = r.status === 404 ? 'Nonprofit data is not available on this server yet.' : r.status === 429 ? 'Too many requests this minute. Try again in a moment.' : r.status === 422 ? ((r.b.error && r.b.error.message) || 'Those filters are not valid.') : 'Search is unavailable right now.';
        return;
      }
      var d = r.b.data || [], m = r.b.meta || {};
      rows = rows.concat(d); next = m.has_more ? m.next_offset : null;
      d.forEach(function (x) { $('np-results').appendChild(row(x)); });
      $('np-sum').textContent = rows.length ? (next != null ? 'The first ' + rows.length + ' matches.' : rows.length + ' match' + (rows.length === 1 ? '' : 'es') + '.') + (key() === 'demo' ? ' Without a key the demo key caps the rows; a free key shows every match.' : '') : 'No organization matches.';
      if (LOOSE[r.b.match] && rows.length) $('np-sum').append(' ', el('span', { class: 'np-loose', text: 'Looser match: some words ignored' }));
      $('np-more').hidden = next == null;
      notes(r.b);
    }).catch(function () { if (my === seq) $('np-sum').textContent = 'Search is unavailable right now.'; });
  }
  // IRS status filters only US rows and CRA designation only Canadian ones: each shows for its country
  function scope() { var c = $('np-country').value; document.querySelector('.np-us').hidden = c === 'CA'; document.querySelector('.np-ca').hidden = c === 'US'; }
  $('np-country').addEventListener('change', scope);
  $('np-form').addEventListener('submit', function (e) { e.preventDefault(); search(0); });
  $('np-more').addEventListener('click', function () { if (next != null) search(next); });
  // a shared link (?q=&country=…) runs its search
  var q = new URLSearchParams(location.search);
  ['q', 'country', 'region', 'status', 'designation'].forEach(function (k) { if (q.get(k)) $('np-' + k).value = q.get(k); });
  scope();
  if (q.get('q') || q.get('country') || q.get('region')) search(0);
})();
