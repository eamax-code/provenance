/* The site shell (GH #11, #12): header menus, the current page, the footer's live figures, and the
   reader's theme in chat and the Explorer. Every page loads it; it needs nothing else. */
(function () {
  'use strict';
  var doc = document.documentElement;
  doc.classList.add('js');
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var canHover = window.matchMedia('(hover: hover)').matches;
  var EXPO = 'cubic-bezier(0.16, 1, 0.3, 1)';

  /* themes (#12) */
  var THEMES = [
    { id: 'dark', name: 'Dark', note: 'The site theme', sw: ['#141719', '#20252a', '#f3e04c'] },
    { id: 'light', name: 'Light', note: 'Grey paper, charcoal ink', sw: ['#eef2f5', '#ffffff', '#f3e04c'] },
    { id: 'ledger', name: 'Ledger', note: 'Warm paper, serif headings', sw: ['#f4efe6', '#fffcf6', '#eed43a'] },
    { id: 'terminal', name: 'Terminal', note: 'Dense, fixed-width figures', sw: ['#0d1117', '#161d26', '#f3e04c'] }
  ];
  var STORE = 'prv-theme';
  var valid = function (t) { return THEMES.some(function (x) { return x.id === t; }); };
  function current() { return doc.getAttribute('data-theme') || 'dark'; }
  function apply(t) {
    if (!valid(t)) t = 'dark';
    if (t === 'dark') doc.removeAttribute('data-theme'); else doc.setAttribute('data-theme', t);
    try { localStorage.setItem(STORE, t); } catch (e) { /* storage blocked */ }
    document.dispatchEvent(new CustomEvent('shell:theme', { detail: { theme: t } }));
    return t;
  }
  /* P2-8: a reading page whose head declares <meta name="color-scheme" content="dark light"> (developers, docs, legal),
     and a company page opened for print or the brief, follows a light system scheme with the light theme's tokens,
     live; every other public page stays dark */
  var scheme = document.querySelector('meta[name="color-scheme"]');
  if ((scheme && /\blight\b/.test(scheme.content) || /^\/companies\/\d+$/.test(location.pathname) && /^#(print|brief)$/.test(location.hash)) && window.matchMedia) {
    var lightQ = window.matchMedia('(prefers-color-scheme: light)'), follow = function () { if (lightQ.matches) doc.setAttribute('data-theme', 'light'); else doc.removeAttribute('data-theme'); };
    follow(); if (lightQ.addEventListener) lightQ.addEventListener('change', follow);
  }
  /* the saved choice */
  function stored() { try { var t = localStorage.getItem(STORE); return valid(t) ? t : 'dark'; } catch (e) { return 'dark'; } }
  function remember(t) {
    try { localStorage.setItem(STORE, t); } catch (e) { /* storage blocked */ }
    document.dispatchEvent(new CustomEvent('shell:theme', { detail: { theme: t } }));
  }
  /* A list of radio choices; onPick(theme) runs after the theme is applied. With
     opts.keepPage the choice is only saved, for chat and the Explorer, and this page stays dark. */
  function picker(host, onPick, opts) {
    opts = opts || {};
    var chosen = opts.keepPage ? (opts.value || stored()) : current();
    var fs = document.createElement('fieldset');
    fs.className = 'theme-pick';
    var lg = document.createElement('legend'); lg.textContent = 'Theme'; fs.appendChild(lg);
    var name = 'theme-' + Math.random().toString(36).slice(2, 8);
    THEMES.forEach(function (t) {
      var lab = document.createElement('label'), inp = document.createElement('input'), sw = document.createElement('span'), txt = document.createElement('span');
      inp.type = 'radio'; inp.name = name; inp.value = t.id; inp.checked = chosen === t.id;
      sw.className = 'sw'; sw.setAttribute('aria-hidden', 'true');
      t.sw.forEach(function (c) { var i = document.createElement('i'); i.style.background = c; sw.appendChild(i); });
      txt.textContent = t.name;
      var sm = document.createElement('small'); sm.textContent = t.note; txt.appendChild(sm);
      inp.addEventListener('change', function () {
        if (!inp.checked) return;
        if (opts.keepPage) remember(t.id); else apply(t.id);
        if (onPick) onPick(t.id);
      });
      lab.appendChild(inp); lab.appendChild(sw); lab.appendChild(txt); fs.appendChild(lab);
    });
    document.addEventListener('shell:theme', function (e) {
      fs.querySelectorAll('input').forEach(function (i) { i.checked = i.value === e.detail.theme; });
    });
    host.appendChild(fs);
    return fs;
  }
  /* the theme saved with the key */
  function profile(key, body) {
    if (!key) return Promise.resolve(null);
    var opts = { headers: { 'X-API-Key': key, Accept: 'application/json' } };
    if (body) { opts.method = 'PATCH'; opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch('/v1/developer/profile', opts).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; });
  }
  function syncTheme(key) {
    return profile(key).then(function (p) { if (p && p.ui_theme && p.ui_theme !== current()) apply(p.ui_theme); return p; });
  }
  function saveTheme(key, t) { return profile(key, { ui_theme: t }); }
  window.Shell = { THEMES: THEMES, theme: current, stored: stored, setTheme: apply, picker: picker, syncTheme: syncTheme, saveTheme: saveTheme };

  /* ---------- header ---------- */
  function roll(el) {
    var t = el.textContent.trim();
    if (!t || el.querySelector('.roll')) return;
    var r = document.createElement('span'), a = document.createElement('span'), b = document.createElement('span');
    r.className = 'roll'; a.textContent = t; b.textContent = t; b.setAttribute('aria-hidden', 'true');
    r.appendChild(a); r.appendChild(b); el.replaceChildren(r);
  }
  function cascade(nodes) {
    if (reduce || !document.body.animate) return;
    Array.prototype.forEach.call(nodes, function (n, i) {
      n.animate([{ opacity: 0, transform: 'translateY(12px)' }, { opacity: 1, transform: 'none' }], { duration: 650, delay: 40 + i * 30, easing: EXPO, fill: 'backwards' });
    });
  }
  function header() {
    var btn = document.getElementById('site-menu-btn'), nav = document.getElementById('site-nav');
    if (!btn || !nav) return;
    var groups = Array.prototype.slice.call(nav.querySelectorAll('.site-group'));
    var desktop = window.matchMedia('(min-width: 981px)');
    /* current page */
    var bare = function (x) { return x.replace(/\/$/, ''); };
    var here = bare(location.pathname.replace(/^\/companies\/\d+.*$/, '/companies/'));
    document.querySelectorAll('.site-bar a[href]').forEach(function (a) {
      var p = a.getAttribute('href');
      if (p.charAt(0) !== '/' || p.indexOf('#') >= 0 || p === '/') return;
      if (bare(p) === here) { a.setAttribute('aria-current', 'page'); var g = a.closest('.site-group'); if (g) g.classList.add('here'); }
    });
    if (!reduce) document.querySelectorAll('.site-link, .site-bar .site-wrap > .site-button').forEach(roll);
    var syncPill = function () {};
    var setMenu = function (open) {
      nav.classList.toggle('open', open); btn.setAttribute('aria-expanded', String(open)); btn.textContent = open ? 'Close' : 'Menu';
      document.body.style.overflow = open && !desktop.matches ? 'hidden' : '';
    };
    var closeGroups = function (except) {
      groups.forEach(function (g) { if (g !== except) { g.classList.remove('open'); g.querySelector('.site-group-btn').setAttribute('aria-expanded', 'false'); } });
      syncPill();
    };
    function unfold(g, dir) {
      var m = g.querySelector('.site-menu');
      if (reduce || !m.animate || !desktop.matches) return;
      m.animate(dir
        ? [{ opacity: 0, transform: 'translateX(' + dir * 28 + 'px)' }, { opacity: 1, transform: 'none' }]
        : [{ opacity: 0, transform: 'translateY(-8px)', clipPath: 'inset(0 0 100% 0 round 6px)' }, { opacity: 1, transform: 'none', clipPath: 'inset(0 0 0 0 round 6px)' }],
        { duration: dir ? 500 : 600, easing: EXPO });
      cascade(m.querySelectorAll('li'));
    }
    btn.addEventListener('click', function () { setMenu(!nav.classList.contains('open')); });
    Array.prototype.forEach.call(nav.children, function (el, i) { el.style.setProperty('--i', i); });
    groups.forEach(function (g, gi) {
      var b = g.querySelector('.site-group-btn');
      b.addEventListener('click', function () {
        var was = groups.findIndex(function (x) { return x.classList.contains('open'); });
        var open = !g.classList.contains('open');
        closeGroups(g); g.classList.toggle('open', open); b.setAttribute('aria-expanded', String(open));
        if (open) unfold(g, was >= 0 && was !== gi ? (gi > was ? 1 : -1) : 0);
        syncPill();
      });
      /* menu-bar hover */
      b.addEventListener('pointerenter', function () { if (canHover && desktop.matches && !g.classList.contains('open') && nav.querySelector('.site-group.open')) b.click(); });
      g.addEventListener('focusout', function (e) { if (!g.contains(e.relatedTarget)) { g.classList.remove('open'); b.setAttribute('aria-expanded', 'false'); syncPill(); } });
    });
    nav.addEventListener('click', function (e) { if (e.target.closest('a')) { setMenu(false); closeGroups(null); } });
    document.addEventListener('click', function (e) { if (!e.target.closest('.site-group')) closeGroups(null); });
    desktop.addEventListener('change', function () { setMenu(false); closeGroups(null); });
    if (canHover && !reduce) {
      var pill = document.createElement('span');
      pill.className = 'site-pill'; pill.setAttribute('aria-hidden', 'true');
      nav.insertBefore(pill, nav.firstChild); nav.classList.add('has-pill');
      var pillTo = function (el) {
        if (!el || !desktop.matches) { pill.classList.remove('on'); return; }
        var nr = nav.getBoundingClientRect(), r = el.getBoundingClientRect(), appearing = !pill.classList.contains('on');
        if (appearing) pill.style.transition = 'none';
        pill.style.setProperty('--x', (r.left - nr.left) + 'px'); pill.style.setProperty('--y', (r.top - nr.top) + 'px');
        pill.style.setProperty('--w', r.width + 'px'); pill.style.setProperty('--h', r.height + 'px');
        if (appearing) { void pill.offsetWidth; pill.style.transition = ''; }
        pill.classList.add('on');
      };
      var openBtn = function () { var g = nav.querySelector('.site-group.open'); return g ? g.querySelector('.site-group-btn') : null; };
      nav.addEventListener('pointerover', function (e) { var t = e.target.closest('.site-group-btn, .site-link'); if (t) pillTo(t); });
      nav.addEventListener('pointerleave', function () { pillTo(openBtn()); });
      syncPill = function () { if (!nav.matches(':hover')) pillTo(openBtn()); };
    }
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape') return;
      var openG = nav.querySelector('.site-group.open');
      if (openG) { closeGroups(null); openG.querySelector('.site-group-btn').focus(); return; }
      if (nav.classList.contains('open')) { setMenu(false); btn.focus(); }
    });
  }

  /* ---------- footer: live coverage from /v1/stats ---------- */
  function stats() {
    // a data page's compact footer has no figures tile: the load still runs once there
    var box = document.getElementById('live-facts');
    var fmt = function (n) { return Number(n).toLocaleString('en-US'); };
    var set = function (name, v) { if (box) box.querySelectorAll('[data-stat="' + name + '"]').forEach(function (el) { el.textContent = v; }); };
    var show = function (id, on) { var el = document.getElementById(id); if (el) el.hidden = !on; };
    function load() {
      fetch(box ? box.getAttribute('data-source') : '/v1/stats', { headers: { Accept: 'application/json' } })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) {
          set('companies', fmt(d.companies.ingested)); set('filings', fmt(d.filings.total)); set('facts', fmt(d.facts.total));
          show('status-empty', !d.companies.ingested); show('status-error', false);
          var note = document.getElementById('live-note');
          if (note) note.textContent = 'Live from /v1/stats, ' + d.generated_at.replace('T', ' ').slice(0, 16) + ' UTC. Latest filing ' + (d.filings.latest_filing_date || 'none') + '.';
          // one mapping version on every page: each [data-mapping] says what /v1/stats says
          document.documentElement.classList.toggle('chat-on', !!(d.features && d.features.chat));
          // payments and agent sign-in (PM, 23 Dec): data-when="billing" shows only while /v1/stats says that switch is
          // true, data-when="!mcp_anonymous_demo" only while it says false; data-unless hides on the same tests. A flag
          // /v1/stats does not send (today) matches neither way, so the pages stay as written
          var F = d.features || {}, is = function (x) { return x.charAt(0) === '!' ? F[x.slice(1)] === false : F[x] === true; };
          document.querySelectorAll('[data-when]').forEach(function (e) { e.hidden = !is(e.getAttribute('data-when')); });
          document.querySelectorAll('[data-unless]').forEach(function (e) { e.hidden = is(e.getAttribute('data-unless')); });
          Shell.last = d; document.querySelectorAll('[data-mapping]').forEach(function (e) { e.textContent = d.mapping_version; });
          document.dispatchEvent(new CustomEvent('shell:stats', { detail: d }));
        })
        .catch(function () { show('status-error', true); document.dispatchEvent(new CustomEvent('shell:stats', { detail: null })); });
    }
    // once on every page (the mapping version, the shell:stats listeners); again every minute (the API caches it for 60 s) only while the figures
    // show and the tab is in view (P1-7)
    load(); if (box) setInterval(function () { if (!document.hidden && box.offsetParent) load(); }, 60000);
  }

  /* data-origin: this host for {{BASE}} */
  function origins() {
    document.querySelectorAll('[data-origin]').forEach(function (el) { el.textContent = el.textContent.split('{{BASE}}').join(location.origin); });
    // a sign-in link on the server-rendered sign-in pages (consent, device code, upgrade) returns here after the email link
    document.querySelectorAll('a[data-next]').forEach(function (a) { a.href = '/account/?next=' + encodeURIComponent(location.pathname + location.search); });
  }
  function start() { header(); stats(); origins(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
  /* UI-F: the button or "/" loads search.js once */
  var ssP = null;
  // a page with its own company search (the Explorer's jump box) takes the button and "/" instead: one search per page,
  // one listener, never two boxes (owner and PM, 22 Dec)
  function ss() {
    if (window.prvSearchHook && window.prvSearchHook()) return;
    ssP = ssP || new Promise(function (ok, no) { var t = document.createElement('script'); t.src = '/shell/search.js'; t.onload = ok; t.onerror = function () { ssP = null; no(); }; document.head.appendChild(t); });
    ssP.then(function () { window.prvSiteSearch.open(); }, function () {});
  }
  document.addEventListener('click', function (e) { if (e.target.closest && e.target.closest('[data-ss]')) ss(); });
  document.addEventListener('keydown', function (e) { var a = document.activeElement; if (e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey && !(a && (/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) || a.isContentEditable))) { e.preventDefault(); ss(); } });
})();
