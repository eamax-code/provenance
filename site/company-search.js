/* Find a company by name, ticker, former name or CIK (keyless /v1/public/companies/search).
   Any form with data-company-search gets live results in its [data-results] list; Enter opens the
   first. Showcase companies open their public page; every other company opens in the Explorer, where
   a free key opens it (P0-6: no link to a public page that does not exist). Text goes in through textContent only. */
(function () {
  'use strict';
  var el = function (tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { if (attrs[k] == null) return; if (k === 'text') n.textContent = attrs[k]; else n.setAttribute(k, attrs[k]); });
    (kids || []).forEach(function (c) { if (c != null) n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  };
  document.querySelectorAll('form[data-company-search]').forEach(function (form) {
    var input = form.querySelector('input'), list = form.parentNode.querySelector('[data-results]'), timer = null, seq = 0, first = null;
    if (!input || !list) return;
    var to = function (r) { var c = parseInt(r.cik, 10); return r.is_public_page ? '/companies/' + c : '/app/?c=' + c; };
    var render = function (rows, q) {
      first = rows[0] ? to(rows[0]) : null;
      if (!rows.length) { list.replaceChildren(el('li', { class: 'cs-empty', text: 'No company matches "' + q + '". Try a ticker, a former name or the CIK.' })); return; }
      list.replaceChildren.apply(list, rows.map(function (r) {
        var cik = String(parseInt(r.cik, 10));
        return el('li', {}, [
          el('a', { href: to(r) }, [
            el('b', { text: r.display_name }),
            el('span', { class: 'cs-meta', text: [r.ticker, r.exchange, 'CIK ' + cik].filter(Boolean).join(' · ') + (r.matched_former_name ? (r.match_type === 'former_ticker' ? ' · formerly traded as ' : ' · formerly ') + r.matched_former_name : '') }),
            el('span', { class: 'cs-tag', text: r.is_public_page ? 'Public page' : 'Explorer, with a free key' })
          ])
        ]);
      }));
    };
    var search = function () {
      var q = input.value.trim(), mine = ++seq;
      if (q.length < 2) { list.replaceChildren(); first = null; return; }
      fetch('/v1/public/companies/search?q=' + encodeURIComponent(q), { headers: { Accept: 'application/json' } })
        .then(function (r) { return r.ok ? r.json() : { data: [] }; })
        .then(function (d) { if (mine === seq) render(d.data || [], q); })
        .catch(function () { if (mine === seq) list.replaceChildren(el('li', { class: 'cs-empty', text: 'Search is unavailable right now.' })); });
    };
    input.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(search, 220); });
    form.addEventListener('submit', function (e) { e.preventDefault(); if (first) location.href = first; else search(); });
  });
  // pick mode (P1-5): an input[data-company-pick] fills itself with the chosen company's ticker (or CIK) and fires change,
  // for filters that take a company; the list of choices is the next [data-results] after it
  document.querySelectorAll('input[data-company-pick]').forEach(function (input) {
    var list = input.closest('label').nextElementSibling, timer = null, seq = 0;
    if (!list || !list.hasAttribute('data-results')) return;
    var pick = function (r) { input.value = r.ticker || String(parseInt(r.cik, 10)); list.replaceChildren(); input.dispatchEvent(new Event('change')); };
    input.addEventListener('input', function () {
      clearTimeout(timer); var q = input.value.trim(), mine = ++seq;
      if (q.length < 2 || /^\d+$/.test(q)) { list.replaceChildren(); return; }
      timer = setTimeout(function () {
        fetch('/v1/public/companies/search?q=' + encodeURIComponent(q), { headers: { Accept: 'application/json' } }).then(function (r) { return r.ok ? r.json() : { data: [] }; }).then(function (d) {
          if (mine !== seq) return;
          list.replaceChildren.apply(list, (d.data || []).slice(0, 6).map(function (r) {
            var b = el('button', { type: 'button', class: 'cs-pick' }, [el('b', { text: r.display_name }), el('span', { class: 'cs-meta', text: ' ' + [r.ticker, 'CIK ' + parseInt(r.cik, 10)].filter(Boolean).join(' · ') })]);
            b.addEventListener('click', function () { pick(r); });
            return el('li', {}, [b]);
          }));
        }).catch(function () {});
      }, 220);
    });
  });
})();
