/* Download CSV (P1-14, PM 6 Dec), shared by the data pages: the same API query as the rows on screen with
   format=csv (AV-3). The key goes in the X-API-Key header, never in a URL; the file is saved from a Blob as
   provenance-<view>-<yyyy-mm-dd>.csv. On the demo key the note says how many rows, from the API's own demo note. */
(function () {
  'use strict';
  var key = function () { try { return localStorage.getItem('prv_api_key') || 'demo'; } catch (e) { return 'demo'; } };
  // prvCsv(view, url, notes, keyless): a button and its note; notes are the response's, for the demo row count
  window.prvCsv = function (view, url, notes, keyless) {
    var b = document.createElement('button'), note = document.createElement('span'), w = document.createElement('span');
    b.type = 'button'; b.className = 'btn small'; b.textContent = 'Download CSV';
    note.className = 'muted small';
    var cap = (/at most ([\d,]+) [a-z]+/.exec((notes || []).join(' ')) || [])[1];
    // the note only when the response says the demo key capped it ("at most N …")
    if (!keyless && key() === 'demo' && cap) note.textContent = ' First ' + cap + ' rows on the demo key.';
    b.addEventListener('click', function () {
      b.disabled = true; b.textContent = 'Preparing…';
      var h = { Accept: 'text/csv' }; if (!keyless) h['X-API-Key'] = key();
      fetch(url + (url.indexOf('?') < 0 ? '?' : '&') + 'format=csv', { headers: h })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
        .then(function (t) {
          var name = 'provenance-' + view + '-' + new Date().toISOString().slice(0, 10) + '.csv', a = document.createElement('a');
          window.prvCsvLast = { name: name, head: t.split(/\r?\n/)[0] }; // what was saved, for the page checks
          a.href = URL.createObjectURL(new Blob([t], { type: 'text/csv' })); a.download = name;
          document.body.appendChild(a); a.click(); a.remove();
          setTimeout(function () { URL.revokeObjectURL(a.href); }, 2000);
          b.textContent = 'Download CSV';
        })
        .catch(function () { b.textContent = 'Download failed, try again'; })
        .then(function () { b.disabled = false; });
    });
    w.className = 'csv-dl'; w.append(b, note);
    return w;
  };
})();
