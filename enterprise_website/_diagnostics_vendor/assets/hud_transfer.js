/* Frontier debug HUD: observation export/import helpers (hoisted into the shared bundle scope; use setStatus from hud_drawer.js). ES5. */
function triggerDownload(filename, text) {
  if (!win.Blob || !win.URL || !win.URL.createObjectURL) return false;
  var blob = new win.Blob([text], { type: 'application/json' }), url = win.URL.createObjectURL(blob), a = doc.createElement('a');
  a.href = url; a.download = filename; a.style.display = 'none';
  if (doc.body && doc.body.appendChild) doc.body.appendChild(a);
  if (a.click) a.click();
  if (doc.body && doc.body.removeChild && a.parentNode === doc.body) doc.body.removeChild(a);
  if (win.URL.revokeObjectURL) win.URL.revokeObjectURL(url);
  return true;
}
function exportObservations(d) {
  return H.req(H.baseEndpoint + '/observations/export?status=all', 'GET').then(function (res) {
    if (!res || res.http < 200 || res.http >= 300) { setStatus(d, 'Export failed: ' + ((res && res.message) || 'error')); return res; }
    var copy = {}, k;
    for (k in res) { if (Object.prototype.hasOwnProperty.call(res, k) && k !== 'http') copy[k] = res[k]; }
    triggerDownload('observations-export.json', JSON.stringify(copy, null, 2));
    setStatus(d, 'Exported ' + (copy.count || (Array.isArray(copy.observations) ? copy.observations.length : 0)) + ' observations');
    return copy;
  }, function () { setStatus(d, 'Export failed: network error'); return null; });
}
function importPayload(d, payload) {
  return H.req(H.baseEndpoint + '/observations/import', 'POST', payload).then(function (res) {
    if (!res || res.http < 200 || res.http >= 300) { setStatus(d, 'Import failed: ' + ((res && res.message) || 'error')); return res; }
    var lost = (res.dropped_links || []).length;
    setStatus(d, 'Imported ' + (res.imported || 0) + ', updated ' + (res.updated || 0) + ', skipped ' + (res.skipped || 0) +
      (lost ? ', links dropped ' + lost + ' (target not in the file)' : ''));
    return H.refreshDrawer(true).then(function () { return res; });
  }, function () { setStatus(d, 'Import failed: network error'); return null; });
}
function handleImportFile(d, inp) {
  var file = inp && inp.files && inp.files[0];
  if (!file) return Promise.resolve(null);
  function parseAndSend(text) {
    var parsed;
    try { parsed = JSON.parse(String(text || '')); } catch (err) { setStatus(d, 'Import failed: invalid JSON'); return Promise.resolve(null); }
    return importPayload(d, parsed);
  }
  if (typeof file.text === 'function') return file.text().then(parseAndSend);
  if (win.FileReader) {
    return new Promise(function (resolve) {
      var fr = new win.FileReader();
      fr.onload = function () { parseAndSend(fr.result).then(resolve); };
      fr.onerror = function () { setStatus(d, 'Import failed: read error'); resolve(null); };
      fr.readAsText(file);
    });
  }
  setStatus(d, 'Import failed: unsupported file reader');
  return Promise.resolve(null);
}
H.exportObservations = function () { return exportObservations(H.drawerEl); };
H.importObservations = function (payload) { return importPayload(H.drawerEl, payload); };
