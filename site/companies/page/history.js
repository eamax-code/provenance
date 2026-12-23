/* Earnings, and Shares and splits (UI-C; pv AV-5..7), lazy. Reported figures only, each linked to its filing; counts
   never adjusted, each with its share basis; an unknown basis is never called current; splits quote their filing. */
(function () {
  'use strict';
  var ARCHIVE = /^https:\/\/www\.sec\.gov\/Archives\//;
  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { var v = attrs[k]; if (v == null || v === false) return; if (k === 'text') n.textContent = v; else n.setAttribute(k, v); });
    (kids || []).forEach(function (c) { if (c != null && c !== '') n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  }
  var key = function () { try { return localStorage.getItem('prv_api_key') || 'demo'; } catch (e) { return 'demo'; } };
  var get = function (url) { return fetch(url, { headers: { Accept: 'application/json', 'X-API-Key': key() } }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (b) { return { ok: r.ok, status: r.status, b: b }; }); }); };
  var down = function (host, id, title, r) { return window.CompanyPage.down(host, id, title, r); };
  var MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
  var day = function (s) { var m = /^(\d{4})-(\d{2})(?:-(\d{2}))?/.exec(s || ''); return m ? (m[3] ? +m[3] + ' ' : '') + MON[m[2] - 1] + ' ' + m[1] : s || ''; };
  var link = function (url, text, title) { return url && ARCHIVE.test(url) ? el('a', { href: url, target: '_blank', rel: 'noopener', title: title, text: text }) : el('span', { title: title, text: text }); };
  var money = function (v, cur) { var a = Math.abs(v), s = cur === 'USD' ? '$' : cur + ' '; return (v < 0 ? '−' : '') + s + (a >= 1e9 ? (a / 1e9).toFixed(1) + 'B' : a >= 1e6 ? (a / 1e6).toFixed(1) + 'M' : a.toFixed(2)); };
  var count = function (v) { return v >= 1e9 ? (v / 1e9).toFixed(2) + 'B' : v >= 1e6 ? (v / 1e6).toFixed(1) + 'M' : Math.round(v).toLocaleString('en-US'); };
  var TIME = { 'pre-market': 'before the market opened', 'market-hours': 'during market hours', 'post-market': 'after the market closed' };
  var note = function (b) { return ((b.notes_detail || []).filter(function (n) { return n.audience === 'reader'; }).map(function (n) { return n.text; }).join(' ')) || ''; };
  var csv = function (view, url, b) { return window.prvCsv ? window.prvCsv(view, url, b.notes) : null; };
  var th = function (hs) { return el('thead', {}, [el('tr', {}, hs.map(function (h, i) { return el('th', { scope: 'col', class: i ? 'n' : null, text: h }); }))]); };

  function earnings(host, cik, o) {
    var url = '/v1/companies/' + cik + '/earnings?limit=8' + (o.asOf ? '&as_of=' + o.asOf : '');
    return get(url).then(function (r) {
      var b = r.b || {}, rows = b.data || [], cur = b.currency || 'USD';
      if (!r.ok && down(host, 't-earn', 'Earnings', r)) return;
      if (!r.ok || !rows.length) { host.hidden = true; return; }
      host.hidden = false;
      host.replaceChildren(el('h2', { id: 't-earn', text: 'Earnings' }),
        el('p', { class: 'muted small' }, [(b.labels && b.labels.disclaimer) || 'Reported figures only.', ' Each quarter’s diluted EPS as its earnings release stated it, and when that release reached EDGAR.']),
        el('div', { class: 'tw' }, [el('table', { class: 'fin h-earn' }, [th(['Quarter', 'Diluted EPS', 'Revenue', 'Results filed', 'When']), el('tbody', {}, rows.map(function (x) {
          var rel = x.release || {}, e = x.eps_diluted || x.eps_diluted_filed || {}, ef = x.eps_diluted_filed || {}, rv = x.revenue || {};
          var eps = e.value != null ? link(e.release_url || e.source_url, (e.value < 0 ? '−$' : '$') + Math.abs(e.value).toFixed(2), e.evidence ? '“' + e.evidence + '”' : (e.form ? e.form + ' filed ' + day(e.filed_date) : '')) : el('span', { class: 'muted', text: 'not reported' });
          return el('tr', {}, [el('th', { scope: 'row', title: day(x.period_start) + ' to ' + day(x.period_end), text: x.period_label }),
            el('td', { class: 'n' }, [eps, ef.restated_later ? el('span', { class: 'muted small', title: 'A later filing changed this figure; the first one is shown', text: ' restated later' }) : null]),
            el('td', { class: 'n' }, [rv.value != null ? link(rv.source_url, money(rv.value, cur), rv.form ? rv.form + ' filed ' + day(rv.filed_date) : '') : el('span', { class: 'muted', text: 'not reported' })]),
            el('td', { class: 'n' }, [rel.filed_date ? link(rel.source_url, (rel.form || '8-K') + ' filed ' + day(rel.filed_date)) : el('span', { class: 'muted', text: 'no release found' }), rel.filed_date && rel.matched === false ? el('span', { class: 'muted small', title: 'No line in this release states the figure; it is the first results release filed after the quarter', text: ' by date' }) : null]),
            el('td', { class: 'n', title: rel.time_basis || null, text: TIME[rel.time_of_day] || '' })]);
        }))])]),
        el('p', { class: 'small' }, [csv('earnings-' + cik, url, b), ' ', note(b)]));
    }).catch(function () { down(host, 't-earn', 'Earnings', null); });
  }

  function basis(x) {
    if (x.split_basis === 'pre_split') return 'before the ' + (x.splits_since || []).join(', ') + ' split' + ((x.splits_since || []).length > 1 ? 's' : '') + (x.factor_to_current ? ' (×' + x.factor_to_current + ' to compare)' : '');
    if (x.split_basis === 'unknown') { var p = x.possible_split, d = Array.isArray(p) ? p : p ? [p.from || p.after || p.start, p.to || p.before || p.end] : []; return 'possible split' + (d[0] ? ' between ' + day(d[0]) + ' and ' + day(d[1]) : '') + '; not comparable'; }
    return 'current';
  }
  function shares(host, cik, o) {
    var q = o.asOf ? '?as_of=' + o.asOf : '', url = '/v1/companies/' + cik + '/shares?period=annual' + (o.asOf ? '&as_of=' + o.asOf : '');
    return Promise.all([get(url), get('/v1/companies/' + cik + '/splits' + q)]).then(function (rs) {
      var b = rs[0].b || {}, rows = (b.data || []).slice(), sp = rs[1].ok ? (rs[1].b.data || []) : [];
      if (!rs[0].ok && down(host, 't-shares', 'Shares and splits', rs[0])) return;
      if (!rs[0].ok || !rows.length) { host.hidden = true; return; }
      rows.sort(function (a, c) { return a.date < c.date ? 1 : a.date > c.date ? -1 : 0; });
      // a split marker sits where it took effect, between the figures around it, quoting the filing that states it
      var body = [], si = 0, marker = function (s) {
        var dc = s.disclosed || {};
        body.push(el('tr', { class: 'h-split' }, [el('td', { colspan: '4' }, [el('b', { text: s.ratio + ' ' + (s.kind || '') + ' split, effective ' + day(s.effective_date) }), ' · “' + (dc.evidence || '') + '” · ', link(dc.source_url, (dc.form || 'filing') + ' filed ' + day(dc.filed_date))])]));
      };
      rows.slice(0, 16).forEach(function (x) {
        while (si < sp.length && sp[si].effective_date > x.date) marker(sp[si++]);
        var v = x.kind === 'cover' ? count(x.shares) : count(x.diluted || x.basic) + ' diluted';
        body.push(el('tr', { class: x.split_basis === 'unknown' ? 'h-unknown' : null, 'data-basis': x.split_basis }, [
          el('th', { scope: 'row', text: day(x.date) }),
          el('td', { class: 'n', text: x.kind === 'cover' ? 'Cover count' : 'Weighted average, ' + (x.period_label || '') }),
          el('td', { class: 'n' }, [link(x.source_url, v, x.form ? x.form + ' filed ' + day(x.filed_date) : '')]),
          el('td', { class: 'n' + (x.split_basis === 'current' ? '' : ' muted'), text: basis(x) })]));
      });
      while (si < sp.length) marker(sp[si++]); // splits older than every row shown
      var cl = b.latest_cover_classes && b.latest_cover_classes.classes;
      host.hidden = false;
      host.replaceChildren.apply(host, [el('h2', { id: 't-shares', text: 'Shares and splits' }),
        el('p', { class: 'muted small', text: 'Share counts as filed, never adjusted. Each says which share basis it is on; a split shows where it took effect, quoting the filing.' }),
        el('div', { class: 'tw' }, [el('table', { class: 'fin h-shares' }, [th(['Date', 'Figure', 'Shares', 'Basis']), el('tbody', {}, body)])]),
        cl && cl.length ? el('p', { class: 'small' }, ['Classes on the latest cover (', link(b.latest_cover_classes.source_url, (b.latest_cover_classes.form || 'filing') + ' filed ' + day(b.latest_cover_classes.filed_date)), '): ' + cl.map(function (c) { return (c.class || c.title || c.name) + ' ' + count(c.shares != null ? c.shares : c.value); }).join(' · ') + (b.latest_cover_classes.scale ? ' (cover in ' + b.latest_cover_classes.scale + ')' : '')]) : null,
        el('p', { class: 'small' }, [csv('shares-' + cik, url, b), ' ', note(b)])].filter(Boolean));
    }).catch(function () { down(host, 't-shares', 'Shares and splits', null); });
  }
  window.prvHistory = { earnings: earnings, shares: shares };
})();
