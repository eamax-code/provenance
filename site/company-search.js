/* Company finder (keyless /v1/public/companies/search?view=compact, AV-10): hits in the API's order (the score is the
   order, never shown). A US company opens its page or stub (P1-9); an EU/UK listing is identity only, by venue, unlinked.
   Text via textContent only. */
(function () {
  'use strict';
  var el = function (tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { if (attrs[k] == null) return; if (k === 'text') n.textContent = attrs[k]; else n.setAttribute(k, attrs[k]); });
    (kids || []).forEach(function (c) { if (c != null) n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  };
  var get = function (q, scope) { return fetch('/v1/public/companies/search?view=compact&scope=' + scope + '&q=' + encodeURIComponent(q), { headers: { Accept: 'application/json' } }).then(function (r) { if (!r.ok) { var e = new Error('search ' + r.status); e.status = r.status; throw e; } return r.json(); }); };
  // a failed search is said, never shown as "no match" (QA sweep, 23 Dec: a 5xx read as an empty answer)
  var failed = function (e) { return 'Search could not load right now' + (e && e.status === 429 ? '; try again in a minute.' : '.'); };
  document.querySelectorAll('form[data-company-search]').forEach(function (form) {
    var input = form.querySelector('input'), list = form.parentNode.querySelector('[data-results]'), timer = null, seq = 0, first = null;
    if (!input || !list) return;
    var to = function (r) { return r.cik ? '/companies/' + parseInt(r.cik, 10) : null; };
    var VENUE = { XLON: 'London', XPAR: 'Euronext Paris', XAMS: 'Euronext Amsterdam', XETR: 'Xetra', XMIL: 'Milan', XMAD: 'Madrid', XSWX: 'SIX Swiss' };
    var venue = function (m) { return m ? (VENUE[m] ? VENUE[m] + ' (' + m + ')' : m) : ''; };
    var render = function (rows, q) {
      var firstCo = rows.filter(function (r) { return r.cik; })[0];
      first = firstCo ? to(firstCo) : null;
      if (!rows.length) { list.replaceChildren(el('li', { class: 'cs-empty', text: 'No company matches "' + q + '". Try a ticker, a former name or the CIK.' })); return; }
      list.replaceChildren.apply(list, rows.map(function (r) {
        if (!r.cik) { // EU/UK listing
          return el('li', {}, [el('div', { class: 'cs-row' }, [
            el('b', { text: r.name }),
            el('span', { class: 'cs-meta', text: [venue(r.mic), r.isin, r.listings && r.listings.length > 1 ? 'also ' + r.listings.filter(function (m) { return m !== r.mic; }).join(', ') : null].filter(Boolean).join(' · ') }),
            el('span', { class: 'cs-tag', text: (r.region === 'uk' ? 'UK' : 'EU') + ' listing, identity only' })])]);
        }
        var former = /former/.test(r.match_type || '') ? r.matched_name : null;
        return el('li', {}, [
          el('a', { href: to(r) }, [
            el('b', { text: r.name }),
            el('span', { class: 'cs-meta', text: [r.ticker, r.exchange, 'CIK ' + parseInt(r.cik, 10)].filter(Boolean).join(' · ') + (former ? (r.match_type === 'former_ticker' ? ' · formerly traded as ' : ' · formerly ') + former : '') }),
            el('span', { class: 'cs-tag', text: r.is_public_page ? 'Public page, with figures' : 'Filings and identity' })
          ])
        ]);
      }));
    };
    var search = function () {
      var q = input.value.trim(), mine = ++seq;
      if (q.length < 2) { list.replaceChildren(); first = null; return; }
      get(q, 'all').then(function (d) { if (mine === seq) render(d.data || [], q); })
        .catch(function (e) { if (mine === seq) list.replaceChildren(el('li', { class: 'cs-empty', text: failed(e) })); });
    };
    input.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(search, 220); });
    form.addEventListener('submit', function (e) { e.preventDefault(); if (first) location.href = first; else search(); });
  });
  // pick mode (P1-5): input[data-company-pick] takes the chosen ticker (or CIK) and fires change; choices in the next [data-results]
  document.querySelectorAll('input[data-company-pick]').forEach(function (input) {
    var list = input.closest('label').nextElementSibling, timer = null, seq = 0;
    if (!list || !list.hasAttribute('data-results')) return;
    var pick = function (r) { input.value = r.ticker || String(parseInt(r.cik, 10)); list.replaceChildren(); input.dispatchEvent(new Event('change')); };
    input.addEventListener('input', function () {
      clearTimeout(timer); var q = input.value.trim(), mine = ++seq;
      if (q.length < 2 || /^\d+$/.test(q)) { list.replaceChildren(); return; }
      timer = setTimeout(function () {
        get(q, 'us').then(function (d) {
          if (mine !== seq) return;
          if (!(d.data || []).length) { list.replaceChildren(el('li', { class: 'cs-empty', text: 'No company matches.' })); return; }
          list.replaceChildren.apply(list, (d.data || []).slice(0, 6).map(function (r) {
            var b = el('button', { type: 'button', class: 'cs-pick' }, [el('b', { text: r.name }), el('span', { class: 'cs-meta', text: ' ' + [r.ticker, 'CIK ' + parseInt(r.cik, 10)].filter(Boolean).join(' · ') })]);
            b.addEventListener('click', function () { pick(r); });
            return el('li', {}, [b]);
          }));
        }).catch(function (e) { if (mine === seq) list.replaceChildren(el('li', { class: 'cs-empty', text: failed(e) })); });
      }, 220);
    });
  });
})();
