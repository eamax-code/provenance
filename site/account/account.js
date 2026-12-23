/* The account page (GH #15): sign in by emailed link, then keys, usage, theme and sign-out.
   The session is an HttpOnly cookie; this script never sees it. Text is set with textContent. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var fmt = function (n) { return n == null ? 'unlimited' : Number(n).toLocaleString('en-US'); };
  var day = function (iso) { return iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : '—'; };
  var PLAN = { free: 'Free', analyst: 'Analyst', builder: 'Builder', pilot: 'Builder (pilot)', team: 'Team', enterprise: 'Enterprise', internal: 'Internal' };

  function api(method, path, body) {
    var opts = { method: method, credentials: 'same-origin', headers: { Accept: 'application/json' } };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch(path, opts).then(function (r) {
      if (r.status === 204) return { ok: true, status: 204, body: null };
      return r.json().catch(function () { return {}; }).then(function (b) { return { ok: r.ok, status: r.status, body: b }; });
    });
  }
  // the agents' key (MCP sign-in, payments stage 1): one key shared by every signed-in agent, shown as "Connected
  // agents"; its secret was never kept, so there is nothing to copy, only Revoke (which ends every agent at once)
  var AGENTS = 'MCP sign-in (agents)';

  /* ---- next: a sign-in page (upgrade, an agent's consent or device code) sends people here with ?next=<path>; it is
     kept in this browser for 30 minutes and followed once signed in. Only those three paths on this site; storage
     blocked or the link opened on another device: the person stays on /account/ (PM, 23 Dec) ---- */
  var NEXT = 'prv-next', NEXT_MS = 30 * 60 * 1000;
  function okNext(p) {
    if (typeof p !== 'string' || p.length > 2000 || !/^\/(account\/upgrade|oauth\/authorize|oauth\/device)(\?[^#\\]*)?$/.test(p)) return false;
    try { var u = new URL(p, location.origin); return u.origin === location.origin && u.pathname + u.search === p; } catch (e) { return false; }
  }
  function keepNext() {
    var q = new URLSearchParams(location.search), p = q.get('next');
    if (p === null) return;
    q.delete('next'); history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : ''));
    if (!okNext(p)) return;
    try { localStorage.setItem(NEXT, JSON.stringify({ p: p, t: Date.now() })); } catch (e) { /* storage blocked: no return trip */ }
  }
  function peekNext() {
    try { var v = JSON.parse(localStorage.getItem(NEXT) || 'null'); return v && okNext(v.p) && Date.now() - v.t < NEXT_MS ? v.p : null; } catch (e) { return null; }
  }
  function takeNext() { var p = peekNext(); try { localStorage.removeItem(NEXT); } catch (e) { /* blocked */ } return p; }
  keepNext();

  function say(id, text, kind) { var el = $(id); el.textContent = text || ''; el.className = 'acct-msg' + (kind ? ' ' + kind : ''); }
  function errText(res) { return (res.body && res.body.error && res.body.error.message) || 'Something went wrong. Try again.'; }

  function showSignIn() {
    $('acct-state').hidden = true; $('acct').hidden = true; $('acct-signin').hidden = false;
    var nx = peekNext(), sn = $('signin-next');
    if (nx && sn) { sn.hidden = false; sn.textContent = 'After you sign in, the link in the email takes you back to ' + (/^\/account\/upgrade/.test(nx) ? 'the upgrade page.' : 'the application asking for access.'); }
    var fc = $('first-call'); if (fc) fc.textContent = fc.textContent.split('{{BASE}}').join(location.origin);
    fetch('/plans.json').then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      var free = d && (d.data || []).filter(function (p) { return p.name === 'free'; })[0], ul = $('free-gets');
      if (!free || !ul) return;
      ul.replaceChildren.apply(ul, (free.features || []).map(function (f) { var li = document.createElement('li'); li.textContent = f; return li; }));
    }).catch(function () {});
  }

  function render(a) {
    var nx = takeNext();
    if (nx) { $('acct-state').textContent = 'Signed in. Taking you back…'; location.replace(nx); return true; }
    $('acct-state').hidden = true; $('acct-signin').hidden = true; $('acct').hidden = false;
    $('acct-title').textContent = 'Your account';
    $('acct-lead').textContent = 'Create and revoke keys, watch this month’s usage and choose how chat and the Explorer look.';
    $('acct-email').textContent = a.email;
    $('acct-since').textContent = 'Account since ' + day(a.created_at);
    $('acct-plan').textContent = PLAN[a.plan] || a.plan;
    $('acct-used').textContent = fmt(a.requests_this_month) + ' of ' + fmt(a.monthly_request_quota);
    var pct = a.monthly_request_quota ? Math.min(100, 100 * a.requests_this_month / a.monthly_request_quota) : 0;
    $('acct-meter').style.width = pct.toFixed(1) + '%';
    $('acct-meter').classList.toggle('hot', pct >= 80);
    var active = a.keys.filter(function (k) { return k.is_active; }).length;
    $('acct-count').textContent = active + ' of ' + a.max_active_keys;
    var tb = $('keys-table').querySelector('tbody');
    tb.replaceChildren();
    if (!a.keys.length) {
      var tr0 = document.createElement('tr'), td0 = document.createElement('td');
      td0.colSpan = 7; td0.className = 'muted'; td0.textContent = 'No keys yet. Create one above.';
      tr0.appendChild(td0); tb.appendChild(tr0);
    }
    a.keys.forEach(function (k) {
      var tr = document.createElement('tr'), agents = k.label === AGENTS;
      if (agents) tr.className = 'is-agents';
      var cells = [keyId(k), agents ? 'Connected agents' : k.label || '—', PLAN[k.plan] || k.plan, day(k.created_at), k.last_used_at ? day(k.last_used_at) : 'never', k.is_active ? fmt(k.requests_this_month) : 'revoked ' + day(k.revoked_at)];
      cells.forEach(function (text, i) {
        var td = document.createElement('td'); td.textContent = text;
        if (i === 0) td.className = 'mono';
        if (!k.is_active && i < 3) td.classList.add('revoked');
        tr.appendChild(td);
      });
      var act = document.createElement('td');
      if (k.is_active) {
        var b = document.createElement('button');
        b.type = 'button'; b.className = 'btn small danger'; b.textContent = 'Revoke';
        b.setAttribute('aria-label', agents ? 'Revoke every connected agent' : 'Revoke key ' + keyName(k));
        b.addEventListener('click', function () { revoke(k, b); });
        act.appendChild(b);
      }
      tr.appendChild(act);
      tb.appendChild(tr);
    });
    $('key-btn').disabled = active >= a.max_active_keys;
    // the account's theme reaches chat and the Explorer in this browser too
    if (a.ui_theme && Shell.stored() !== a.ui_theme) { try { localStorage.setItem('prv-theme', a.ui_theme); } catch (e) { /* storage blocked */ } }
    if (!$('acct-theme').firstChild) {
      Shell.picker($('acct-theme'), saveTheme, { keepPage: true, value: a.ui_theme });
    }
  }

  /* ---- plan and billing (payments stage 1, docs/contracts/billing.md): the section shows only when
     GET /v1/account/billing answers; 503 billing_not_enabled (billing off, the launch state) hides it ---- */
  var STATUS = { active: 'Active', trialing: 'Trial', past_due: 'Payment due', unpaid: 'Unpaid', canceled: 'Cancelled', incomplete: 'Payment not finished', paused: 'Paused', none: 'No subscription' };
  var SELL = [['analyst', 'Analyst'], ['builder', 'Builder'], ['team', 'Team']];
  function kv(k, v) {
    var d = document.createElement('div'), a = document.createElement('span'), b = document.createElement('span');
    d.className = 'kv'; a.className = 'k'; b.className = 'v'; a.textContent = k; b.textContent = v; d.append(a, b); return d;
  }
  function billing(b) {
    var box = $('billing');
    if (!b) { box.hidden = true; return; }
    box.hidden = false;
    var paying = b.status !== 'none' && b.status !== 'canceled';
    var rows = [kv('Plan', (PLAN[b.plan] || b.plan) + (paying && b.interval ? ', billed ' + b.interval : '')), kv('Status', STATUS[b.status] || b.status)];
    if (b.renews_at) rows.push(kv('Renews on', day(b.renews_at)));
    else if (b.cancel_at_period_end && b.current_period_end) rows.push(kv('Ends on', day(b.current_period_end)));
    if (b.launch_offer && b.launch_offer_ends_at) rows.push(kv('Launch price', 'until ' + day(b.launch_offer_ends_at)));
    $('billing-kv').replaceChildren.apply($('billing-kv'), rows);
    var g = $('billing-grace');
    g.hidden = !b.grace_until;
    if (b.grace_until) g.textContent = 'Your last payment did not go through. You keep ' + (PLAN[b.plan] || b.plan) + ' until ' + day(b.grace_until) + '; update your card in Manage billing.';
    var acts = [];
    if (b.can_manage) {
      var m = document.createElement('button'); m.type = 'button'; m.className = 'btn' + (paying ? ' primary' : ''); m.textContent = 'Manage billing';
      m.addEventListener('click', function () { portal(m); }); acts.push(m);
    }
    // no subscription to change: the plans, each to its upgrade page (it states the price before any payment);
    // a subscription is changed in Manage billing
    if (!paying) SELL.forEach(function (p) {
      var a = document.createElement('a'); a.className = 'btn' + (p[0] === 'builder' ? ' primary' : ''); a.href = '/account/upgrade?plan=' + p[0] + '&interval=monthly';
      a.textContent = 'Upgrade to ' + p[1];
      if (b.launch_offer_available && (b.launch_offer_plans || []).indexOf(p[0]) >= 0) { var t = document.createElement('span'); t.className = 'tag'; t.textContent = 'Launch price'; a.appendChild(t); }
      acts.push(a);
    });
    $('billing-actions').replaceChildren.apply($('billing-actions'), acts);
  }
  function portal(btn) {
    btn.disabled = true; say('billing-msg', 'Opening the billing page…');
    api('POST', '/v1/account/billing/portal', { return_path: '/account/' }).then(function (res) {
      // the server only answers the provider's own pages; https at least is checked here too
      if (res.ok && res.body && /^https:\/\//.test(res.body.url || '')) { location.href = res.body.url; return; }
      say('billing-msg', res.ok ? 'The billing page could not open. Try again.' : errText(res), 'err'); btn.disabled = false;
    }).catch(function () { say('billing-msg', 'Could not reach the server. Try again.', 'err'); btn.disabled = false; });
  }
  // only while /v1/stats says billing is on: off (the launch state), the page asks nothing more than before
  function whenBilling(fn) {
    var go = function (d) { if (d && d.features && d.features.billing === true) fn(); };
    if (window.Shell && Shell.last) go(Shell.last);
    else document.addEventListener('shell:stats', function once(e) { document.removeEventListener('shell:stats', once); go(e.detail); });
  }
  function loadBilling() {
    return api('GET', '/v1/account/billing').then(function (res) { billing(res.ok ? res.body : null); return res.ok ? res.body : null; })
      .catch(function () { billing(null); return null; });
  }
  // back from the provider's checkout: ?checkout=success|cancelled, said once and taken off the address
  function checkoutReturn() {
    var q = new URLSearchParams(location.search), c = q.get('checkout');
    if (c !== 'success' && c !== 'cancelled') return;
    q.delete('checkout'); history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : ''));
    if (c === 'cancelled') { say('billing-msg', 'Checkout cancelled. Nothing was charged.'); return; }
    say('billing-msg', 'Payment received; your plan updates in a few seconds.', 'ok');
    var tries = 0;
    (function poll() {
      setTimeout(function () {
        loadBilling().then(function (b) {
          if (b && b.plan !== 'free' && (b.status === 'active' || b.status === 'trialing')) { say('billing-msg', 'Your plan is now ' + (PLAN[b.plan] || b.plan) + '.', 'ok'); load(true); return; }
          if (++tries < 6) poll(); else say('billing-msg', 'Payment received. Your plan has not updated yet; reload this page in a minute.');
        });
      }, 2000);
    })();
  }

  function load(again) {
    return api('GET', '/v1/account').then(function (res) {
      if (res.ok) { if (!render(res.body) && !again) whenBilling(function () { loadBilling().then(checkoutReturn); }); } else showSignIn();
    }).catch(function () { $('acct-state').textContent = 'Your account could not be loaded. Check your connection and reload.'; });
  }

  $('signin-form').addEventListener('submit', function (e) {
    e.preventDefault();
    var email = $('signin-email').value.trim();
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) { say('signin-msg', 'Enter an email address, like you@company.com.', 'err'); $('signin-email').focus(); return; }
    $('signin-btn').disabled = true; say('signin-msg', 'Sending…');
    api('POST', '/v1/account/sign-in', { email: email }).then(function (res) {
      if (res.ok) { say('signin-msg', res.body.message, 'ok'); return; }
      if (res.status === 503) {
        say('signin-msg', 'Sign-in by email opens soon. Until then, request a key and we will send it to you.', 'err');
        var a = document.createElement('a'); a.href = '/contact/'; a.textContent = ' Request a key';
        $('signin-msg').appendChild(a);
        return;
      }
      say('signin-msg', errText(res), 'err');
    }).catch(function () { say('signin-msg', 'Could not reach the server. Try again.', 'err'); })
      .then(function () { $('signin-btn').disabled = false; });
  });

  $('key-form').addEventListener('submit', function (e) {
    e.preventDefault();
    $('key-btn').disabled = true; say('key-msg', '');
    api('POST', '/v1/account/keys', { label: $('key-label').value.trim() || null }).then(function (res) {
      if (!res.ok) { say('key-msg', errText(res), 'err'); return; }
      $('key-secret').textContent = res.body.api_key;
      $('key-curl').textContent = 'curl -s "' + location.origin + '/v1/companies/320193/facts?metric=revenue&limit=3" \\\n  -H "X-API-Key: ' + res.body.api_key + '"';
      say('key-try-msg', '');
      $('key-new').hidden = false; $('key-label').value = '';
      $('key-copy').focus();
      return load();
    }).then(function () { $('key-btn').disabled = false; });
  });
  $('key-copy').addEventListener('click', function () {
    var t = $('key-secret').textContent;
    (navigator.clipboard ? navigator.clipboard.writeText(t) : Promise.reject()).then(function () {
      $('key-copy').textContent = 'Copied';
    }).catch(function () { $('key-copy').textContent = 'Select the key and copy it'; });
  });

  $('key-try').addEventListener('click', function () {
    say('key-try-msg', 'Calling the API with your new key…');
    fetch('/v1/companies/320193/facts?metric=revenue&limit=1', { headers: { 'X-API-Key': $('key-secret').textContent, Accept: 'application/json' } })
      .then(function (r) { return r.json().then(function (b) { return { ok: r.ok, body: b }; }); })
      .then(function (res) {
        if (!res.ok) { say('key-try-msg', errText(res), 'err'); return; }
        var f = res.body.data[0];
        say('key-try-msg', 'It works. Apple revenue, ' + (f.period_label || f.period_end) + ': $' + (f.value / 1e9).toFixed(1) + 'B, from ' + (f.form_type || 'filing') + ' ' + f.accession_number + '.', 'ok');
        load();
      }).catch(function () { say('key-try-msg', 'Could not reach the API. Try the curl command instead.', 'err'); });
  });

  // a key is named by its label and its id, never by any of its characters, not even its prefix (security, PM 18 Dec)
  function keyId(k) { return String(k.id).slice(0, 8); }
  function keyName(k) { return k.label ? k.label + ' (' + keyId(k) + ')' : keyId(k); }
  function revoke(k, btn) {
    var agents = k.label === AGENTS;
    if (!confirm(agents ? 'End access for every connected agent? Each one has to sign in again.' : 'Revoke key ' + keyName(k) + '? Anything using it stops working at once.')) return;
    btn.disabled = true;
    api('DELETE', '/v1/account/keys/' + k.id).then(function (res) {
      if (!res.ok) { say('key-msg', errText(res), 'err'); btn.disabled = false; return; }
      say('key-msg', agents ? 'Every connected agent was signed out.' : 'Key ' + keyName(k) + ' revoked.', 'ok');
      return load();
    });
  }

  function saveTheme(t) {
    api('PATCH', '/v1/account', { ui_theme: t }).then(function (res) {
      say('theme-msg', res.ok ? 'Saved. Chat and the Explorer use it on every device you sign in on.' : errText(res), res.ok ? 'ok' : 'err');
    });
  }

  $('signout').addEventListener('click', function () {
    api('POST', '/v1/account/sign-out').then(function () { location.reload(); });
  });
  $('signout-all').addEventListener('click', function () {
    if (!confirm('Sign out of every browser and device?')) return;
    api('POST', '/v1/account/sign-out-everywhere').then(function () { location.reload(); });
  });

  load();
})();
