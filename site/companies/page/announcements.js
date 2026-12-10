/* The company page's Announcements (AV-14, docs/contracts/announcements.md): what the company announced in its own
   8-K, newest first. A title is the release's own heading as filed; where none could be read it is the 8-K item's
   name, and says so (title_basis item_label), never a headline we wrote. The excerpt is the release's first words, or
   nothing (null). No score, sentiment or ranking. Links only to sec.gov/Archives. Loaded near the screen by company.js. */
(function () {
  'use strict';
  var P = window.CompanyPage, el = P.ui.el, DOT = P.ui.DOT, ARCHIVE = /^https:\/\/www\.sec\.gov\/Archives\//, LIMIT = 8;
  var key = function () { try { return localStorage.getItem('prv_api_key') || 'demo'; } catch (e) { return 'demo'; } };
  if (!document.getElementById('an-css')) {
    var st = document.createElement('style'); st.id = 'an-css';
    st.textContent = '.an-list{list-style:none;margin:0;padding:0;display:grid;gap:18px}.an-list li{display:grid;gap:4px;max-width:90ch}'
      + '.an-title{margin:0;font-size:1.05rem;font-weight:700;line-height:1.35}.an-title a{color:var(--ink)}'
      + '.an-title.an-item{font-size:.95rem;font-weight:600;color:var(--muted)}.an-title .tag{margin-right:6px}'
      + '.an-ex{margin:0;color:var(--ink);font-size:.95rem}.an-meta{margin:0;color:var(--muted);font-size:.85rem}.an-meta a{color:var(--muted)}';
    document.head.appendChild(st);
  }
  function load(cik, o) {
    o = o || {};
    var q = '/v1/companies/' + parseInt(cik, 10) + '/news?limit=' + LIMIT + '&offset=' + (o.offset || 0) + (o.asOf ? '&as_of=' + o.asOf : '');
    return fetch(q, { headers: { Accept: 'application/json', 'X-API-Key': key() } })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (b) { return { ok: r.ok, status: r.status, b: b }; }); })
      .catch(function () { return { ok: false, status: 0, b: {} }; });
  }
  var link = function (text, url) { return ARCHIVE.test(url || '') ? el('a', { href: url, target: '_blank', rel: 'noopener', text: text + ' ↗' }) : text; };
  function item(x) {
    var doc = x.document || {}, items = x.items || [], labels = x.item_labels || [];
    var title = x.title_basis === 'exhibit_heading'
      ? el('h3', { class: 'an-title' }, [link(x.title, doc.url)])
      : el('h3', { class: 'an-title an-item' }, [el('span', { class: 'tag', title: 'No heading could be read from the release, so this is the 8-K item it reports', text: '8-K item' }), x.title]);
    var what = (x.form || '8-K') + (items.length ? ', item' + (items.length > 1 ? 's ' : ' ') + items.join(', ') : '');
    return el('li', {}, [
      title,
      x.excerpt ? el('p', { class: 'an-ex', text: x.excerpt }) : null,
      el('p', { class: 'an-meta' }, [el('time', { datetime: x.filed_date, text: 'Filed ' + P.date(x.filed_date) }), DOT,
        el('span', { title: labels.join('; '), text: what }), DOT, link(doc.type === '8-K' || !doc.type ? 'The 8-K' : 'Exhibit ' + doc.type.replace(/^EX-/, ''), doc.url), DOT, link('Filing index', x.source_url)])
    ]);
  }
  function notes(b) { return (b.notes_detail ? b.notes_detail.filter(function (n) { return n.audience === 'reader'; }).map(function (n) { return n.text; }) : b.notes || []).join(' '); }
  // host: <section id="news"> with its head; r: a load() result; o.more(offset): the next page
  function mount(host, r, o) {
    var head = host.querySelector('.sec-head');
    if (r.status === 404) { host.hidden = true; return; } // the route is not on this server
    host.hidden = false;
    if (!r.ok) {
      host.replaceChildren(head, el('p', { class: 'muted', text: r.status === 403 ? 'Announcements for this company need a free key (the demo key covers the showcase companies).' : r.status === 429 ? 'Too many requests this minute; announcements will load on the next view.' : 'Announcements are unavailable right now.' }));
      return;
    }
    var b = r.b || {}, data = b.data || [], list = el('ol', { class: 'an-list' }, data.map(item)), next = data.length;
    var more = el('button', { type: 'button', class: 'linkish', text: 'Show more announcements' });
    more.hidden = !(b.meta || {}).has_more;
    more.addEventListener('click', function () {
      more.disabled = true;
      o.more(next).then(function (r2) {
        var d2 = r2.ok ? (r2.b || {}).data || [] : [];
        d2.forEach(function (x) { list.appendChild(item(x)); }); next += d2.length;
        more.disabled = false; more.hidden = !d2.length || !((r2.b || {}).meta || {}).has_more;
      });
    });
    host.replaceChildren(head, data.length ? list : el('p', { class: 'muted', text: 'No announcement read for this company yet.' }), more, el('p', { class: 'notes', text: notes(b) }));
  }
  window.prvNews = { load: load, mount: mount };
})();
