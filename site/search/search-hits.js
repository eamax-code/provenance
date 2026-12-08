/* Search inside filings: the hit renderer and the lines under the summary (exact phrase, ways to widen a search with
   no hit), loaded by search.js with the first search (budget item 1, 8 Dec). Text nodes only. */
(function () {
  'use strict';
  var S = window.prvSearch, $ = S.$, el = S.el, st = S.st, query = S.query, day = S.day, key = S.key, loose = S.loose, run = S.run, q = S.q, ARCHIVE = S.ARCHIVE;
  var lastAcc = null;
  function marked(snippet, hl) {
    var out = [], at = 0;
    (hl || []).slice().sort(function (a, b) { return a[0] - b[0]; }).forEach(function (h) {
      if (h[0] < at || h[1] > snippet.length || h[1] <= h[0]) return;
      if (h[0] > at) out.push(snippet.slice(at, h[0]));
      out.push(el('b', { class: 'fs-m', text: snippet.slice(h[0], h[1]) })); at = h[1];
    });
    if (at < snippet.length) out.push(snippet.slice(at));
    return out;
  }
  function hit(h) {
    var f = h.filing || {}, sec = h.section || {}, link = ARCHIVE.test(f.source_url || '') ? el('a', { href: f.source_url, target: '_blank', rel: 'noopener', text: 'Open the document on sec.gov ↗' }) : null;
    var same = lastAcc && lastAcc === f.accession_number; lastAcc = f.accession_number;
    var co = el('a', { href: '/app/?c=' + parseInt(h.cik, 10), class: 'fs-co', text: h.company || 'CIK ' + h.cik });
    var head = same ? el('p', { class: 'fs-head fs-also' }, ['Also in this filing · ', el('span', { text: sec.title || sec.item || '' })])
      : el('h2', { class: 'fs-head' }, [co, h.ticker ? el('span', { class: 'tag', text: h.ticker }) : null, ' · ' + (f.form || '') + ' filed ' + day(f.filed_date) + ' · ', el('span', { class: 'fs-sec', text: sec.title || sec.item || '' })]);
    return el('li', { class: 'fs-hit' + (same ? ' fs-fold' : '') }, [head,
      same ? null : el('p', { class: 'fs-meta' }, [el('span', { class: 'mono', text: f.accession_number || '' }), link ? ' · ' : '', link]),
      el('p', { class: 'fs-snip' }, marked(h.snippet || '', h.highlights)),
      /^10k:(1A|7)$/.test(sec.item || '') && f.accession_number ? el('p', { class: 'fs-read' }, [el('a', { href: '/filings/' + f.accession_number + '/' + sec.item.slice(4) + '/?q=' + encodeURIComponent(st.q) + (typeof h.section_offset === 'number' ? '&o=' + h.section_offset : ''), text: 'Read the whole section' })]) : null]);
  }
  // more than one word, unquoted, with hits: offer the exact phrase
  function exact() {
    var w = loose(), ex = $('fs-exact');
    if (ex) ex.remove();
    if (!w) return;
    var p = '"' + w.join(' ') + '"', u = query(0); u.set('q', p);
    var a = el('a', { href: '/search/?' + u.toString(), text: 'Search the exact phrase “' + w.join(' ') + '”?' });
    a.addEventListener('click', function (e) { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); st.q = q.value = p; run(); });
    $('fs-sum').after(el('p', { class: 'fs-exact', id: 'fs-exact' }, [a]));
  }
  // no hit (P1-5): the summary says what is searched; these widen it
  function recover() {
    var w = st.q.replace(/"/g, '').split(/\s+/).filter(function (t) { return t && !/^(or|-.*)$/i.test(t); }), t = [];
    var go = function (text, q, keep) { var u = keep ? query(0) : new URLSearchParams(); u.set('q', q); return el('li', {}, [el('a', { href: '/search/?' + u.toString(), text: text })]); };
    if (st.cik || st.form.length || st.section || st.filed_from || st.filed_to) t.push(go('Search again without the filters', st.q));
    if (/"/.test(st.q) && w.length > 1) t.push(go('Search the words, not the exact phrase', w.join(' '), 1));
    if (w.length > 1) t.push(go('Match any of the words', w.join(' or '), 1));
    var box = el('div', { id: 'fs-try' }, [t.length ? el('ul', { class: 'fs-ex', 'aria-label': 'Ways to widen the search' }, t) : null,
      key() === 'demo' ? el('p', { class: 'fs-exact' }, ['The demo key searches the showcase companies only. ', el('a', { href: '/account/', text: 'A free key' }), ' searches every company we hold.']) : null]);
    $('fs-sum').after(box);
  }
  window.prvSearchHits = { hit: hit, exact: exact, recover: recover, reset: function () { lastAcc = null; } };
})();
