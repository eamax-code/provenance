/* Provenance Explorer: framework-free client for the Provenance API. The API key lives in
   this browser only (localStorage) and is sent as X-API-Key to the same origin. */
(function () {
  'use strict';
  var KEY = 'prv_api_key';
  var state = { key: null, company: null, filingsOffset: 0, polling: null, view: 'explore', tab: 'facts' };
  var $ = function (id) { return document.getElementById(id); };
  var el = function (tag, attrs, children) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { if (k === 'text') n.textContent = attrs[k]; else n.setAttribute(k, attrs[k]); });
    (children || []).forEach(function (c) { n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  };
  var fmtNum = function (v) {
    if (v == null) return 'null';
    var n = Number(v); if (!isFinite(n)) return String(v);
    var abs = Math.abs(n);
    if (abs >= 1e9) return (n / 1e9).toFixed(2) + 'B'; if (abs >= 1e6) return (n / 1e6).toFixed(2) + 'M'; if (abs >= 1e3) return (n / 1e3).toFixed(1) + 'K';
    return n.toLocaleString('en-US');
  };
  /* a value in its own unit: money in B/M, percentages, multiples, per-share dollars, share counts */
  var fmtUnit = function (v, unit) {
    if (v == null) return 'not reported';
    var n = Number(v);
    if (unit === '%') return n.toFixed(1) + '%';
    if (unit === 'x') return n.toFixed(2) + '×';
    // reporting currency as filed, never converted: "$" for USD, the ISO code otherwise ("EUR 36.8B")
    var cm = /^([A-Z]{3})(\/shares)?$/.exec(unit || ''), cp = cm && (cm[1] === 'USD' ? '$' : cm[1] + '\u00a0');
    if (cm && cm[2]) return (n < 0 ? '−' : '') + cp + Math.abs(n).toFixed(2);
    if (cm) return (n < 0 ? '−' : '') + cp + fmtNum(Math.abs(n));
    return fmtNum(n) + (unit && unit !== 'shares' ? ' ' + unit : '');
  };
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var day = function (iso) { var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ''); return m ? +m[3] + ' ' + MON[+m[2] - 1] + ' ' + m[1] : (iso || '—'); };
  var fmtTs = function (s) { return s ? s.replace('T', ' ').replace(/\.\d+Z$/, 'Z').replace('Z', ' UTC') : 'null'; };
  var toastTimer;
  function toast(msg, kind) {
    var t = $('toast'); t.textContent = msg; t.className = 'toast ' + (kind || ''); t.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { t.hidden = true; }, 6000);
  }
  // keyed search has only the EDGAR name (often in capitals): tidy it as the workspace does
  function shownName(c) { var n = c.display_name || c.legal_name; return n && window.Workspace ? window.Workspace.orgName(n) : n; }
  function storage(get, value) { try { if (get) return localStorage.getItem(KEY); if (value === null) localStorage.removeItem(KEY); else localStorage.setItem(KEY, value); } catch (e) { return null; } }

  /* ---- API ---- */
  function api(path, opts) {
    opts = opts || {};
    var headers = Object.assign({ Accept: 'application/json' }, opts.headers || {});
    if (state.key) headers['X-API-Key'] = state.key;
    if (opts.body) headers['Content-Type'] = 'application/json';
    return fetch(path, { method: opts.method || 'GET', headers: headers, body: opts.body ? JSON.stringify(opts.body) : undefined }).then(function (r) {
      return r.text().then(function (text) {
        var body = null; try { body = text ? JSON.parse(text) : null; } catch (e) { body = null; }
        if (r.status === 401) { signOut('Your API key was rejected. Paste a valid key.'); throw new Error('unauthorized'); }
        if (r.status === 429) { var ra = r.headers.get('Retry-After'); toast('Rate limited. Retry in ' + (ra || 'a few') + ' seconds.', 'error'); throw new Error('rate_limited'); }
        if (!r.ok && r.status !== 202) { var msg = body && body.error ? body.error.message + ' (' + body.error.code + ', ' + body.error.request_id + ')' : 'HTTP ' + r.status; toast(msg, 'error'); throw new Error(msg); }
        return { status: r.status, body: body, headers: r.headers };
      });
    });
  }

  /* Shared with the connections graph (graph.js), which opens companies in this Explorer. */
  // P2-6: the views load on first use, each script once and in order (graph.js does the same for Connections)
  var got = {};
  function need(srcs) { return srcs.reduce(function (p, src) { return p.then(function () { return got[src] || (got[src] = new Promise(function (ok, no) { var s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = function () { delete got[src]; no(); }; document.body.appendChild(s); })); }); }, Promise.resolve()); }
  // the console (usage, keys) and the alerts (the watches) share console.js; it loads once per key (PM, 22 Dec)
  var conFor = null;
  var conLoad = function () { if (!state.key || conFor === state.key) return; conFor = state.key; window.ProvenanceConsole.load(api, toast); };
  var VIEWS = { console: [['/app/console.js'], conLoad], listings: [['/app/listings.js'], function () { window.ProvenanceListings.load(api, toast); }],
    screener: [['/app/raises.js', '/app/screener.js'], function () { window.ProvenanceScreener.load(); }], watchlists: [['/app/calendar.js', '/app/watchlists.js'], function () { window.ProvenanceWatchlists.load(); }] };
  window.ProvenanceExplorer = {
    need: need,
    api: function (p, o) { return api(p, o); },
    open: function (cik) { openCompany(cik); try { window.scrollTo({ top: 0, behavior: 'smooth' }); } catch (e) {} },
    toast: function (m, k) { toast(m, k); },
    hasKey: function () { return !!state.key; },
    key: function () { return state.key; },
    // a company opened from another view: the workspace pushes the company's own address, one history entry (QA F-052)
    showExplore: function () { showView('explore', 'none'); },
    // a plain read for the workspace: no toast or sign-out, the caller words its own message
    raw: function (path, key) {
      var headers = { Accept: 'application/json' }; if (key || state.key) headers['X-API-Key'] = key || state.key;
      return fetch(path, { headers: headers }).then(function (r) { return r.text().then(function (t) { var b = null; try { b = t ? JSON.parse(t) : null; } catch (e) {} return { ok: r.ok, status: r.status, body: b }; }); });
    },
    // the keyed tabs (filings, connections, freshness, observations) read the keyed company record
    legacy: function (cik, tab) {
      if (!state.key) return;
      state.tab = tab;
      if (state.company && String(parseInt(state.company.cik, 10)) === String(cik)) { loadTab(); return; }
      api('/v1/companies/' + encodeURIComponent(cik)).then(function (res) { state.company = res.body; loadTab(); }).catch(function () {});
    }
  };

  /* ---- session ---- */
  function setKey(key) {
    state.key = key; storage(false, key);
    $('gate').hidden = true; $('signout').hidden = false;
    // no character of the key is ever shown, not even its prefix: the key's label, else the first 8 characters of its
    // public id (the profile's key_id, docs/contracts/keys.md), else "Key connected" (security, PM 18 Dec)
    $('key-pill').classList.add('on'); $('key-label').textContent = 'Key connected'; $('key-input').value = '';
    window.Shell.syncTheme(key).then(function (p) {
      var name = p && (p.label || (p.key_id ? String(p.key_id).slice(0, 8) : '')) || 'Key connected';
      $('key-label').textContent = name;
      if (p) $('profile-who').textContent = name + ' · ' + p.plan + ' plan';
    });
    showView(state.view, false);
  }
  function signOut(message) {
    state.key = null; storage(false, null); state.company = null;
    $('gate').hidden = false; $('signout').hidden = true; $('key-pill').classList.remove('on'); $('key-label').textContent = 'no key';
    $('profile-who').textContent = 'Not connected. Your theme is kept in this browser.';
    $('console').hidden = true; $('listings').hidden = true; $('explore').hidden = false;
    document.querySelectorAll('.view-btn').forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-view') === 'explore')); });
    if (message) { $('gate-status').textContent = message; }
    if (window.Workspace) window.Workspace.reload();
    conFor = null; if (state.view === 'watchlists' && wlCur === 'alerts') alertsShow();
  }
  $('key-form').addEventListener('submit', function (e) {
    e.preventDefault();
    var key = $('key-input').value.trim(); if (!key) return;
    if (key === 'demo') { $('key-input').value = ''; $('gate-status').textContent = 'The demo key is for the playground. The showcase companies below open here without any key; a free key opens every company.'; return; }
    $('gate-status').textContent = 'Checking key…';
    state.key = key;
    api('/v1/developer/usage').then(function (res) {
      $('gate-status').textContent = '';
      setKey(key);
      toast('Connected. Plan: ' + res.body.plan.plan + ' · ' + res.body.plan.monthly_requests_used + '/' + res.body.plan.monthly_request_quota + ' requests this month.', 'ok');
      $('key-input').value = '';
    }).catch(function () { state.key = null; if (!$('gate-status').textContent) $('gate-status').textContent = 'Could not verify the key.'; });
  });
  $('signout').addEventListener('click', function () { signOut('Signed out. The key was removed from this browser.'); });
  /* the key banner: dismissed once, it stays one slim line in this browser (owner and PM, 22 Dec); storage can fail */
  (function () {
    var slim = false; try { slim = localStorage.getItem('prv-keybar') === 'slim'; } catch (e) {}
    var set = function (on, keep) { $('gate-slim').hidden = !on; $('gate-full').hidden = on; $('gate').classList.toggle('is-slim', on); $('gate-open').setAttribute('aria-expanded', String(!on)); if (keep) { try { localStorage.setItem('prv-keybar', on ? 'slim' : 'full'); } catch (e) {} } };
    set(slim, false);
    $('gate-x').addEventListener('click', function () { set(true, true); $('gate-open').focus(); });
    $('gate-open').addEventListener('click', function () { set(false, false); $('key-input').focus(); });
  })();

  /* ---- profile: the theme, saved with the key when one is connected (#12) ---- */
  var pbtn = $('profile-btn'), pmenu = $('profile-menu');
  function setProfile(open) { pmenu.hidden = !open; pbtn.setAttribute('aria-expanded', String(open)); }
  pbtn.addEventListener('click', function () { setProfile(pmenu.hidden); });
  document.addEventListener('click', function (e) { if (!e.target.closest('.profile')) setProfile(false); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !pmenu.hidden) { setProfile(false); pbtn.focus(); } });
  window.Shell.picker($('theme-host'), function (t) {
    if (!state.key) { $('theme-note').textContent = 'Saved in this browser.'; return; }
    window.Shell.saveTheme(state.key, t).then(function (p) {
      $('theme-note').textContent = p ? 'Saved to your profile; it follows this key to other browsers.' : 'Saved in this browser only.';
    });
  });

  /* ---- without a key: the keyless showcase companies ---- */
  // one request for the showcase list, shared with the workspace landing (P1-10)
  (window.prvPubCos = window.prvPubCos || fetch('/v1/public/companies', { headers: { Accept: 'application/json' } }).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; })).then(function (d) {
    var list = $('gate-cards'); if (!list) return; list.innerHTML = '';
    if (!d || !d.data.length) { list.appendChild(el('li', { class: 'muted', text: 'No showcase companies are loaded yet.' })); return; }
    d.data.forEach(function (c) {
      var rev = c.latest_annual_revenue;
      var link = el('a', { href: '/app/?c=' + parseInt(c.cik, 10), text: shownName(c) });
      link.addEventListener('click', function (e) { if (window.Workspace && !e.metaKey && !e.ctrlKey) { e.preventDefault(); window.Workspace.open(c.cik); } });
      list.appendChild(el('li', {}, [
        el('span', {}, [link, el('span', { class: 'muted', text: ' · ' + [c.ticker, c.exchange].filter(Boolean).join(' · ') })]),
        el('span', { text: rev ? 'Revenue ' + fmtUnit(rev.value, rev.unit) + ', ' + (rev.period_label || 'year ended ' + day(rev.period_end)) : 'No annual revenue mapped yet' })
      ]));
    });
  }).catch(function () { var list = $('gate-cards'); if (list) { list.innerHTML = ''; list.appendChild(el('li', { class: 'muted', text: 'Showcase companies are unavailable right now.' })); } });

  /* ---- views & tabs ---- */
  // the views (owner and PM, 22 Dec): Company, Screener, Watchlists & alerts. A view is the address's hash, pushed, so
  // Back returns to the view before; the open company (?c=) stays in the address and Company returns to it. Usage and
  // keys (#console) opens from the Profile menu. An old #listings link goes to the public listings page.
  var TITLES = { screener: 'Screener', watchlists: 'Watchlists and alerts', console: 'Usage and keys' };
  function showView(name, push) {
    if (name === 'listings') { location.replace('/listings/'); return; }
    if (name === 'alerts') { name = 'watchlists'; wlTab('alerts'); }
    state.view = name;
    document.querySelectorAll('.view-btn').forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-view') === name)); });
    $('explore').hidden = name !== 'explore'; $('console').hidden = name !== 'console'; $('listings').hidden = name !== 'listings'; $('screener').hidden = name !== 'screener'; $('watchlists-view').hidden = name !== 'watchlists';
    // the note under the view names the source of what it shows
    var note = $('page-note');
    if (note) {
      if (!note._sec) note._sec = Array.prototype.slice.call(note.childNodes);
      if (!note._listings) note._listings = [document.createTextNode('Listings from the ESMA and FCA FIRDS registers, issuer identity from GLEIF. Provenance is independent and not affiliated with ESMA, the FCA or GLEIF. Not investment advice. '), el('a', { href: '/legal/data-sources/', text: 'Data sources' })];
      note.replaceChildren.apply(note, name === 'listings' ? note._listings : note._sec);
    }
    if (VIEWS[name]) need(VIEWS[name][0]).then(function () { if (state.view === name) VIEWS[name][1](); }).catch(function () { toast('This view could not load. Check the connection and try again.', 'err'); });
    if (name === 'explore' && window.Workspace) window.Workspace.landing();
    if (name === 'watchlists' && wlCur === 'alerts') alertsShow();
    // Company returns to the open company's own address; another view keeps the address it has, with its name
    var url = name === 'explore' ? (window.Workspace && window.Workspace.url && window.Workspace.url()) || location.pathname + location.search : location.pathname + location.search + '#' + (name === 'watchlists' && wlCur === 'alerts' ? 'alerts' : name);
    if (push === 'none') {} // the caller writes the address (Workspace.open)
    else if (push !== false && url !== location.pathname + location.search + location.hash) { try { history.pushState({ view: name }, '', url); } catch (e) {} }
    else if (push === false && url !== location.pathname + location.search + location.hash) { try { history.replaceState(history.state, '', url); } catch (e) {} }
    if (TITLES[name]) document.title = TITLES[name] + ' · Explorer · Provenance';
    else if (window.Workspace && window.Workspace.title) window.Workspace.title();
  }
  // Back and Forward between views (the workspace reads the rest of the address itself)
  addEventListener('popstate', function () {
    var h = (location.hash || '').replace('#', ''), v = VIEWH[h] || 'explore';
    if (h === 'watchlists' && wlCur !== 'lists') { wlTab('lists'); showView('watchlists', false); return; }
    if (v !== state.view || (h === 'alerts' && wlCur !== 'alerts')) showView(v === 'explore' ? 'explore' : h, false);
  });
  var VIEWH = { screener: 'screener', watchlists: 'watchlists', alerts: 'watchlists', console: 'console', listings: 'listings' };
  /* Watchlists & alerts: two tabs, Lists and Alerts; Alerts are the watches, set up with a key (a locked note without one) */
  var wlCur = 'lists';
  function wlTab(t) {
    wlCur = t;
    [['lists', 'wl-tab-lists', 'wl-lists'], ['alerts', 'wl-tab-alerts', 'wl-alerts']].forEach(function (x) { var on = x[0] === t, b = $(x[1]); if (!b) return; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; $(x[2]).hidden = !on; });
  }
  function alertsShow() {
    $('alerts-locked').hidden = !!state.key; $('alerts-panels').hidden = !state.key;
    if (state.key) need(['/app/console.js']).then(conLoad).catch(function () { toast('Alerts could not load. Check the connection and try again.', 'err'); });
  }
  (function () {
    var tabs = [$('wl-tab-lists'), $('wl-tab-alerts')]; if (!tabs[0]) return;
    tabs.forEach(function (b, i) {
      b.addEventListener('click', function () { wlTab(i ? 'alerts' : 'lists'); showView('watchlists', true); });
      // arrow keys to the other tab, Home and End to the first and last (QA F-073)
      b.addEventListener('keydown', function (e) {
        var o = e.key === 'ArrowRight' || e.key === 'ArrowLeft' ? tabs[1 - i] : e.key === 'Home' ? tabs[0] : e.key === 'End' ? tabs[1] : null;
        if (!o) return; e.preventDefault(); o.focus(); o.click();
      });
    });
  })();
  $('profile-usage').addEventListener('click', function () { setProfile(false); if (state.key) showView('console', true); else { $('gate-status').textContent = 'Usage and keys need a key. Connect a free key above.'; $('key-input').focus(); } });
  // the workspace and the screener work without a key (showcase, demo key); listings and the console need one
  document.querySelectorAll('.view-btn').forEach(function (b) { b.addEventListener('click', function () { showView(b.getAttribute('data-view'), true); }); });
  // company tabs are handled by workspace.js (deep links, keyless overview)

  /* ---- search ---- */
  $('search-form').addEventListener('submit', function (e) {
    e.preventDefault();
    var q = $('q').value.trim(); if (!q) return;
    var list = $('results'); list.innerHTML = ''; list.appendChild(el('li', { class: 'skeleton', text: 'Searching…' }));
    (state.key ? api('/v1/companies/search?q=' + encodeURIComponent(q) + '&limit=10') : window.ProvenanceExplorer.raw('/v1/public/companies/search?q=' + encodeURIComponent(q)).then(function (r) { if (!r.ok) throw new Error('search'); r.body.data = (r.body.data || []).filter(function (c) { return c.is_public_page; }); return r; })).then(function (res) {
      list.innerHTML = '';
      var data = res.body.data;
      if (!data.length) {
        list.appendChild(el('li', { class: 'skeleton', text: state.key ? 'No match in this deployment. If you know the CIK, open it directly:' : 'No showcase company matches. Connect a free key to search every company.' }));
        if (!state.key) return;
        if (/^\d{1,10}$/.test(q)) { var open = el('button', { class: 'btn small', type: 'button', text: 'Open CIK ' + q }); open.addEventListener('click', function () { openCompany(q); }); list.appendChild(el('li', {}, [open])); }
        return;
      }
      data.forEach(function (c) {
        var li = el('li', {}, [
          el('div', {}, [el('strong', { text: shownName(c) || '(name pending ingestion)' }), ' ', el('span', { class: 'mono', text: (c.ticker || '—') + ' · ' + (c.exchange || '—') + ' · CIK ' + c.cik })]),
          c.ingestion_status ? el('span', { class: 'badge ' + (c.ingestion_status === 'complete' ? 'ok' : c.ingestion_status), text: (c.match_type || '') + ' · ' + c.ingestion_status }) : el('span', { class: 'mono', text: (c.match_type || '').replace(/_/g, ' ') })
        ]);
        li.addEventListener('click', function () { openCompany(c.cik); });
        list.appendChild(li);
      });
    }).catch(function () { list.innerHTML = ''; });
  });

  /* ---- company ---- */
  function openCompany(cik) {
    if (window.Workspace) { $('results').innerHTML = ''; window.Workspace.open(cik); return; }
    clearTimeout(state.polling);
    $('company').hidden = false; $('results').innerHTML = '';
    $('c-name').textContent = 'Loading…'; $('c-cik').textContent = 'CIK ' + cik; $('c-meta').textContent = ''; $('c-badges').innerHTML = '';
    api('/v1/companies/' + encodeURIComponent(cik)).then(function (res) {
      var c = res.body;
      state.company = c;
      $('c-cik').textContent = 'CIK ' + c.cik;
      $('c-name').textContent = c.legal_name || 'Ingesting from the SEC…';
      $('c-meta').textContent = [c.ticker, c.exchange, c.sic_description, c.state_of_incorporation ? 'inc. ' + c.state_of_incorporation : null, c.fiscal_year_end ? 'FYE ' + c.fiscal_year_end : null].filter(Boolean).join(' · ');
      var badges = $('c-badges'); badges.innerHTML = '';
      badges.appendChild(el('span', { class: 'badge ' + c.ingestion_status, text: c.ingestion_status }));
      badges.appendChild(el('span', { class: 'badge ' + c.quality_status, text: 'quality ' + c.quality_status }));
      badges.appendChild(el('span', { class: 'badge', text: (c.filings_count || 0) + ' filings · ' + (c.facts_count || 0) + ' facts' }));
      var src = el('a', { class: 'badge', href: c.filings_url, target: '_blank', rel: 'noopener', text: 'SEC filings ↗' }); badges.appendChild(src);
      if (res.status === 202) {
        var wait = parseInt(res.headers.get('Retry-After') || '10', 10) * 1000;
        toast('This company is being ingested from the SEC. Refreshing in ' + Math.round(wait / 1000) + 's…');
        state.polling = setTimeout(function () { openCompany(cik); }, wait);
        return;
      }
      loadTab();
    }).catch(function (e) { if (String(e.message).indexOf('not_found') !== -1 || /404/.test(e.message)) $('c-name').textContent = 'Not found'; });
  }
  function loadTab() {
    if (!state.company || state.company.ingestion_status !== 'complete') return;
    if (state.tab === 'facts') loadFacts(); else if (state.tab === 'filings') { state.filingsOffset = 0; loadFilings(false); }
    else if (state.tab === 'connections') { var co = state.company; graphLib().then(function (G) { if (state.tab === 'connections' && state.company === co) G.load(co); }).catch(function () {}); } else loadFreshness();
  }
  // X-22: the connections graph (graph.js) loads only when Connections first opens; one request, then cached
  var graphP = null;
  function graphLib() {
    if (window.ProvenanceGraph) return Promise.resolve(window.ProvenanceGraph);
    return graphP || (graphP = new Promise(function (ok, no) {
      var s = document.createElement('script'); s.src = '/app/graph.js';
      s.onload = function () { window.ProvenanceGraph ? ok(window.ProvenanceGraph) : no(); };
      s.onerror = function () { graphP = null; var p = $('g-stage'); if (p) p.textContent = 'The graph could not load. Check the connection and open Connections again.'; no(); };
      document.head.appendChild(s);
    }));
  }

  /* ---- facts ---- */
  ['f-metric', 'f-period', 'f-derived', 'f-all'].forEach(function (id) { $(id).addEventListener('change', loadFacts); });
  function loadFacts() {
    var c = state.company; if (!c) return;
    var params = new URLSearchParams({ metric: $('f-metric').value, period: $('f-period').value, limit: '100', include_derived: String($('f-derived').checked), include_all_observations: String($('f-all').checked) });
    $('facts-note').textContent = 'Loading…';
    api('/v1/companies/' + c.cik + '/facts?' + params).then(function (res) {
      var rows = res.body.data;
      $('facts-note').textContent = res.body.notes.join(' ') + (res.body.meta.total_matched != null ? ' Showing ' + rows.length + ' of ' + res.body.meta.total_matched + '.' : '');
      drawChart(rows.slice().reverse());
      var tb = $('facts-table').querySelector('tbody'); tb.innerHTML = '';
      if (!rows.length) tb.appendChild(el('tr', {}, [el('td', { colspan: '9', class: 'skeleton', text: 'No facts for this metric and period. Missing facts mean the SEC company-facts API did not expose a mappable value, not that the issuer has none.' })]));
      rows.forEach(function (f) {
        tb.appendChild(el('tr', {}, [
          el('td', { text: (f.period_start ? day(f.period_start) + ' to ' : '') + day(f.period_end) }),
          el('td', { text: (f.period_label || f.period_class) + (f.calendar_period ? ' · ' + f.calendar_period : ''), title: 'Fiscal period from the dates reported' + (f.fiscal_year ? '; filed in the FY' + f.fiscal_year + ' report' : '') }),
          el('td', { class: 'num', text: fmtUnit(f.value, f.unit), title: f.value == null ? 'not reported' : String(f.value) }),
          el('td', { text: f.unit }),
          el('td', { text: f.form_type || '—' }),
          el('td', { text: day(f.filed_date) }),
          el('td', { class: 'mono wrap', text: f.source_tag + (f.revision_count > 1 ? ' · ' + f.revision_count + ' obs' : '') }),
          el('td', {}, [el('span', { class: 'badge ' + f.quality_status, text: f.quality_status + (f.derived ? ' (derived)' : '') })]),
          el('td', {}, [el('a', { href: f.source_url, target: '_blank', rel: 'noopener', text: f.accession_number || 'source' })])
        ]));
      });
    }).catch(function () { $('facts-note').textContent = ''; });
  }
  function drawChart(rows) {
    var svg = $('chart'); while (svg.firstChild) svg.removeChild(svg.firstChild);
    var NS = 'http://www.w3.org/2000/svg';
    var mk = function (tag, attrs) { var n = document.createElementNS(NS, tag); Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); }); return n; };
    var pts = rows.filter(function (r) { return r.value != null; }).slice(-24);
    var W = 800, H = 260, padL = 64, padR = 12, padT = 14, padB = 44;
    if (!pts.length) { var t = mk('text', { x: W / 2, y: H / 2, 'text-anchor': 'middle' }); t.textContent = 'No numeric values to chart'; svg.appendChild(t); return; }
    var vals = pts.map(function (p) { return Number(p.value); });
    var max = Math.max(0, Math.max.apply(null, vals)), min = Math.min(0, Math.min.apply(null, vals));
    var span = (max - min) || 1, iw = W - padL - padR, ih = H - padT - padB;
    var y = function (v) { return padT + (max - v) / span * ih; };
    var ticks = 4;
    for (var i = 0; i <= ticks; i++) {
      var v = min + span * i / ticks, yy = y(v);
      svg.appendChild(mk('line', { x1: padL, x2: W - padR, y1: yy, y2: yy, class: 'grid' }));
      var lbl = mk('text', { x: padL - 8, y: yy + 4, 'text-anchor': 'end' }); lbl.textContent = fmtUnit(v, pts[0].unit); svg.appendChild(lbl);
    }
    svg.appendChild(mk('line', { x1: padL, x2: W - padR, y1: y(0), y2: y(0), class: 'axis' }));
    var bw = iw / pts.length;
    pts.forEach(function (p, idx) {
      var v = Number(p.value), x = padL + idx * bw + bw * 0.15, h = Math.abs(y(v) - y(0));
      var rect = mk('rect', { x: x, y: Math.min(y(v), y(0)), width: Math.max(2, bw * 0.7), height: Math.max(1, h), rx: 2, class: 'bar' + (p.derived ? ' derived' : '') + (v < 0 ? ' neg' : '') + (idx === pts.length - 1 ? ' latest' : '') });
      var title = document.createElementNS(NS, 'title'); title.textContent = (p.period_label || day(p.period_end)) + ': ' + fmtUnit(p.value, p.unit) + (p.derived ? ' (derived)' : '') + ' · ' + p.quality_status; rect.appendChild(title);
      svg.appendChild(rect);
      if (pts.length <= 12 || idx % Math.ceil(pts.length / 12) === 0) { var xl = mk('text', { x: x + bw * 0.35, y: H - padB + 16, 'text-anchor': 'middle' }); xl.textContent = p.period_label || p.period_end.slice(0, 7); svg.appendChild(xl); }
    });
    var cap = mk('text', { x: W - padR, y: H - 6, 'text-anchor': 'end' }); cap.textContent = $('f-metric').value + ' · ' + (pts[0].unit || '') + ' · grey = derived by subtraction, red = latest'; svg.appendChild(cap);
  }

  /* ---- filings ---- */
  $('fl-apply').addEventListener('click', function () { state.filingsOffset = 0; loadFilings(false); });
  $('fl-more').addEventListener('click', function () { loadFilings(true); });
  function loadFilings(append) {
    var c = state.company; if (!c) return;
    var params = new URLSearchParams({ limit: '50', offset: String(state.filingsOffset) });
    if ($('fl-form').value.trim()) params.set('form_type', $('fl-form').value.trim());
    if ($('fl-since').value) params.set('since', $('fl-since').value);
    api('/v1/companies/' + c.cik + '/filings?' + params).then(function (res) {
      var tb = $('filings-table').querySelector('tbody'); if (!append) tb.innerHTML = '';
      if (!res.body.data.length && !append) tb.appendChild(el('tr', {}, [el('td', { colspan: '6', class: 'skeleton', text: 'No filings match.' })]));
      res.body.data.forEach(function (f) {
        tb.appendChild(el('tr', {}, [
          el('td', { class: 'mono', text: f.filing_date || 'null' }), el('td', { text: f.form_type }), el('td', { class: 'mono', text: f.accession_number }),
          el('td', { class: 'mono', text: fmtTs(f.accepted_at) }),
          el('td', {}, [el('span', { class: 'badge ' + f.quality_status, text: f.quality_status })]),
          el('td', {}, [el('a', { href: f.source_url, target: '_blank', rel: 'noopener', text: 'SEC index ↗' })])
        ]));
      });
      $('fl-more').hidden = !res.body.meta.has_more;
      if (res.body.meta.has_more) state.filingsOffset = res.body.meta.next_offset;
    });
  }

  /* ---- freshness ---- */
  function loadFreshness() {
    var c = state.company; if (!c) return;
    api('/v1/companies/' + c.cik + '/freshness').then(function (res) {
      var d = res.body, grid = $('fresh-grid'); grid.innerHTML = '';
      var kv = function (k, v, cls) { grid.appendChild(el('div', { class: 'kv' }, [el('div', { class: 'k', text: k }), el('div', { class: 'v' + (cls ? ' ' + cls : ''), text: v })])); };
      kv('status', d.status); kv('last successful SEC fetch', fmtTs(d.last_successful_fetch_at)); kv('fetch age (s)', d.last_successful_fetch_age_seconds == null ? 'null' : String(d.last_successful_fetch_age_seconds));
      kv('last fetch error', d.last_fetch_error || 'none');
      if (d.latest_filing) {
        var lf = d.latest_filing;
        kv('latest filing', lf.form_type + ' ' + lf.accession_number); kv('filing date', lf.filing_date || 'null'); kv('SEC accepted_at', fmtTs(lf.accepted_at));
        kv('processed', fmtTs(lf.processed_at));
        kv('publication → detection (s)', lf.publication_to_detection_seconds == null ? 'null (SEC gives no publication time)' : String(lf.publication_to_detection_seconds));
        kv('acceptance → detection (s)', lf.acceptance_to_detection_seconds == null ? 'null' : String(lf.acceptance_to_detection_seconds));
        kv('processing (s)', lf.processing_seconds == null ? 'null' : String(lf.processing_seconds));
      }
      kv('poll interval (s)', String(d.ingestion.poll_interval_seconds)); kv('last run', (d.ingestion.last_run_status || 'none') + ' · ' + fmtTs(d.ingestion.last_run_finished_at));
      var notes = $('fresh-notes'); notes.innerHTML = ''; d.notes.forEach(function (n) { notes.appendChild(el('li', { text: n })); });
    });
  }

  /* ---- a row of tabs wider than the screen scrolls sideways; while more lies past its right edge the row carries
     sx-r, which fades that edge, so a cut name reads as "scrolls on" (the views, the tab row, the Ownership sections;
     PM, 18 Dec, as the company page's tables) ---- */
  (function scrollCue() {
    var SEL = 'nav.views, #ws-top, #ws-sub, .wl-tabs', pend = 0; // the six tabs and their sub-tabs (owner and PM, 22 Dec)
    function cue(t) {
      t.classList.toggle('sx-r', t.scrollWidth - t.clientWidth - t.scrollLeft > 1);
      var m = t.id && document.querySelector('[data-more="' + t.id + '"]'); if (m) m.hidden = t.hidden || !t.classList.contains('sx-r');
    }
    document.addEventListener('click', function (e) { var m = e.target.closest && e.target.closest('.ws-more'); if (!m) return; var t = document.getElementById(m.getAttribute('data-more')); if (t) t.scrollBy({ left: Math.round(t.clientWidth * 0.7), behavior: reduceMotion() ? 'auto' : 'smooth' }); });
    function reduceMotion() { return window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches; }
    function scan() {
      pend = 0;
      document.querySelectorAll(SEL).forEach(function (t) { if (!t.prvCue) { t.prvCue = 1; t.addEventListener('scroll', function () { cue(t); }, { passive: true }); } cue(t); });
    }
    var later = function () { if (!pend) pend = requestAnimationFrame(scan); };
    new MutationObserver(later).observe(document.body, { childList: true, subtree: true });
    addEventListener('resize', later); scan();
  })();

  /* ---- boot ---- */
  var saved = storage(true);
  if (saved) { state.key = saved; api('/v1/developer/usage').then(function () { setKey(saved); }).catch(function () {}); }
  var h = (location.hash || '').replace('#', ''); if (h === 'listings') { location.replace('/listings/'); return; }
  if (VIEWH[h]) state.view = h === 'alerts' ? 'watchlists' : h;
  if (h === 'alerts') wlTab('alerts');
  if (!saved) { if (VIEWH[h] && h !== 'console') showView(h, false); else $('explore').hidden = false; }
})();
