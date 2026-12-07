/* The header search (UI-F), loaded by shell.js on first use: a dialog with a combobox over keyless
   /v1/public/companies/search?view=compact&scope=all (AV-10), in the API's order (the score is the order, never shown).
   A US company opens its page (the full page for a showcase company, its stub otherwise); an EU or UK listing is
   identity only, by venue, never a link. Arrow keys move, Enter opens, Esc closes and focus goes back to where it was.
   The count is announced. Text goes in through textContent only. */
(function () {
  'use strict';
  var d, input, list, live, timer = null, seq = 0, rows = [], at = -1, back = null;
  var VENUE = { XLON: 'London', XPAR: 'Euronext Paris', XAMS: 'Euronext Amsterdam', XETR: 'Xetra', XMIL: 'Milan', XMAD: 'Madrid', XSWX: 'SIX Swiss' };
  var CSS = '.ss-dlg{width:min(640px,calc(100vw - 24px));margin:10vh auto auto;padding:0;border:1px solid var(--line);border-radius:8px;background:var(--panel);color:var(--ink);box-shadow:var(--shadow-lg)}'
    + '.ss-dlg::backdrop{background:var(--scrim)}.ss-f{display:flex;gap:8px;padding:12px;border-bottom:1px solid var(--line)}'
    + '.ss-f input{flex:1;min-width:0;min-height:48px;font:inherit;font-size:1.05rem;padding:0 12px;border:1px solid var(--line);border-radius:4px;background:var(--bg);color:var(--ink)}'
    + '.ss-x{min-width:48px;border:0;border-radius:4px;background:var(--surface-2);color:var(--ink);font:600 1.4rem var(--face);cursor:pointer}'
    + '.ss-l{list-style:none;margin:0;padding:6px;max-height:min(60vh,480px);overflow:auto}.ss-l:empty{display:none}'
    + '.ss-o{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:2px 12px;padding:10px 12px;border-radius:4px;cursor:pointer}'
    + '.ss-o[aria-selected=true]{background:var(--surface-2);outline:2px solid var(--accent-hi);outline-offset:-2px}.ss-o[aria-disabled=true]{cursor:default}'
    + '.ss-o b{grid-column:1}.ss-m{grid-column:1;color:var(--soft);font-size:14px}.ss-t{grid-column:2;grid-row:1/span 2;align-self:center;color:var(--soft);font-size:13px}'
    + '.ss-h{margin:0;padding:8px 14px 12px;color:var(--soft);font-size:13px}.ss-vh{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}';
  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { var v = attrs[k]; if (v == null) return; if (k === 'text') n.textContent = v; else n.setAttribute(k, v); });
    (kids || []).forEach(function (c) { if (c != null) n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  }
  var href = function (r) { return r.cik ? '/companies/' + parseInt(r.cik, 10) : null; };
  function pick(i) {
    at = i;
    [].forEach.call(list.children, function (li, j) { li.setAttribute('aria-selected', String(j === i)); });
    if (i >= 0 && list.children[i]) { input.setAttribute('aria-activedescendant', list.children[i].id); list.children[i].scrollIntoView({ block: 'nearest' }); } else input.removeAttribute('aria-activedescendant');
  }
  function go(i) { var r = rows[i], u = r && href(r); if (u) location.href = u; }
  function render(q) {
    list.replaceChildren.apply(list, rows.map(function (r, i) {
      var meta = r.cik ? [r.ticker, r.exchange, 'CIK ' + parseInt(r.cik, 10)].filter(Boolean).join(' · ')
        : [r.mic ? (VENUE[r.mic] ? VENUE[r.mic] + ' (' + r.mic + ')' : r.mic) : null, r.isin].filter(Boolean).join(' · ');
      var li = el('li', { role: 'option', id: 'ss-o-' + i, class: 'ss-o', 'aria-selected': 'false', 'aria-disabled': r.cik ? null : 'true' }, [
        el('b', { text: r.name }), el('span', { class: 'ss-m', text: meta }),
        el('span', { class: 'ss-t', text: r.cik ? (r.is_public_page ? 'Public page, with figures' : 'Filings and identity') : (r.region === 'uk' ? 'UK' : 'EU') + ' listing, identity only' })]);
      li.addEventListener('mousedown', function (e) { e.preventDefault(); });
      li.addEventListener('click', function () { go(i); });
      return li;
    }));
    input.setAttribute('aria-expanded', String(rows.length > 0));
    var n = rows.filter(function (r) { return r.cik; }).length;
    live.textContent = !q ? '' : rows.length ? rows.length + ' result' + (rows.length === 1 ? '' : 's') + (n < rows.length ? ', ' + (rows.length - n) + ' listing' + (rows.length - n === 1 ? '' : 's') + ' without a page' : '') : 'No company matches “' + q + '”.';
    pick(rows.length ? rows.findIndex(function (r) { return r.cik; }) : -1);
  }
  function search() {
    var q = input.value.trim(), mine = ++seq;
    if (q.length < 2) { rows = []; render(''); return; }
    fetch('/v1/public/companies/search?view=compact&scope=all&q=' + encodeURIComponent(q), { headers: { Accept: 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : r.status === 429 ? { data: [], busy: true } : { data: [] }; })
      .then(function (b) { if (mine !== seq) return; rows = b.data || []; render(q); if (b.busy) live.textContent = 'Too many searches this minute; try again in a moment.'; })
      .catch(function () { if (mine === seq) live.textContent = 'Search is unavailable right now.'; });
  }
  function build() {
    document.head.appendChild(el('style', { id: 'ss-css', text: CSS }));
    input = el('input', { type: 'search', id: 'ss-q', role: 'combobox', 'aria-autocomplete': 'list', 'aria-expanded': 'false', 'aria-controls': 'ss-list', autocomplete: 'off', spellcheck: 'false', placeholder: 'Company, ticker, CIK, ISIN or LEI' });
    list = el('ul', { id: 'ss-list', role: 'listbox', class: 'ss-l', 'aria-label': 'Companies' });
    live = el('p', { class: 'ss-h', role: 'status' });
    var x = el('button', { type: 'button', class: 'ss-x', 'aria-label': 'Close search', text: '×' });
    d = el('dialog', { class: 'ss-dlg', 'aria-label': 'Search companies' }, [
      el('form', { class: 'ss-f', role: 'search' }, [el('label', { for: 'ss-q', class: 'ss-vh', text: 'Company name, ticker, CIK, ISIN or LEI' }), input, x]),
      list, live, el('p', { class: 'ss-h', text: '↑ ↓ to choose · Enter opens · Esc closes' })]);
    document.body.appendChild(d);
    x.addEventListener('click', function () { d.close(); });
    d.addEventListener('click', function (e) { if (e.target === d) d.close(); }); // the backdrop
    d.addEventListener('close', function () { if (back && back.focus) back.focus(); });
    d.querySelector('form').addEventListener('submit', function (e) { e.preventDefault(); go(at); });
    input.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(search, 200); });
    input.addEventListener('keydown', function (e) {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      e.preventDefault(); if (!rows.length) return;
      var step = e.key === 'ArrowDown' ? 1 : -1, i = at;
      for (var k = 0; k < rows.length; k++) { i = (i + step + rows.length) % rows.length; if (rows[i].cik) break; } // listings are not choosable
      pick(i);
    });
  }
  window.prvSiteSearch = { open: function () { if (!d) build(); if (d.open) return; back = document.activeElement; d.showModal(); input.focus(); input.select(); } };
})();
