/* The error page (P2-13): the server writes this request's id into <meta name="request-id">; shown with a "Copy for
   support" that copies the id, the address and the time. Nothing is shown when the id is absent. */
(function () {
  'use strict';
  var m = document.querySelector('meta[name="request-id"]'), id = m && m.content.trim(), p = document.getElementById('req-id');
  if (!p || !/^req_[A-Za-z0-9_-]+$/.test(id || '')) return;
  document.getElementById('req-id-v').textContent = id;
  p.hidden = false;
  document.getElementById('req-copy').addEventListener('click', function () {
    var b = this, t = 'Provenance error · ' + id + ' · ' + location.href + ' · ' + new Date().toISOString();
    try { navigator.clipboard.writeText(t).then(function () { b.textContent = 'Copied'; }, function () { b.textContent = 'Select and copy'; }); } catch (e) { b.textContent = 'Select and copy'; }
  });
})();
