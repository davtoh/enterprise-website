/* Frontier debug HUD, part 3 of 4: Record / Stop, request tagging, timeline. */
var rec = { on: false, origFetch: null, origOpen: null, origSend: null, origErr: null, origPush: null, origReplace: null };

function clickLog(e) {
  var el = (e.composedPath && e.composedPath()[0]) || e.target;
  if (el && el.nodeType === 1 && !H.isHud(el) && !H.isPicking() && !H.isSecret(el)) H.log('click', H.selectorFor(el));
}
function navLog() { H.log('nav', H.pagePath ? H.pagePath() : win.location.pathname); }
function errLog(e) { H.log('error', (e && e.message) || 'error'); }
function wrapFetch() {
  rec.origFetch = win.fetch;
  H.rawFetch = rec.origFetch;
  win.fetch = function (input, init) {
    var url = (input && input.url) || input, started = Date.now(), headers, opts = init || {};
    if (String(url).indexOf(H.endpoint) !== 0 && String(url).indexOf(H.baseEndpoint + '/observations') !== 0 && H.recordingId && H.sameOrigin(url)) {
      headers = new win.Headers(opts.headers || (input && input.headers) || undefined);
      headers.set('X-Debug-Recording-Id', H.recordingId);
      opts = Object.assign({}, opts, { headers: headers });
    }
    return rec.origFetch.call(win, input, opts).then(function (r) {
      H.log('fetch', H.urlTarget(url), { status: r.status, ms: Date.now() - started }); return r;
    }, function (err) { H.log('fetch', H.urlTarget(url), { status: 0, ms: Date.now() - started }); throw err; });
  };
}
function wrapXhr() {
  var proto = win.XMLHttpRequest && win.XMLHttpRequest.prototype;
  if (!proto) return;
  rec.origOpen = proto.open; rec.origSend = proto.send;
  proto.open = function () { this.__fhud_url = arguments[1]; return rec.origOpen.apply(this, arguments); };
  proto.send = function () {
    var x = this, started = Date.now();
    if (x.__fhud_url && H.sameOrigin(x.__fhud_url)) { try { x.setRequestHeader('X-Debug-Recording-Id', H.recordingId); } catch (e) { /* ignore */ } }
    if (x.__fhud_url) x.addEventListener('loadend', function () { H.log('fetch', H.urlTarget(x.__fhud_url), { status: x.status, ms: Date.now() - started }); });
    return rec.origSend.apply(this, arguments);
  };
}
function wrapConsole() {
  rec.origErr = win.console.error;
  win.console.error = function () { H.log('console', Array.prototype.slice.call(arguments).join(' ').slice(0, 200)); return rec.origErr.apply(win.console, arguments); };
}
function wrapHistory() {
  var h = win.history;
  rec.origPush = h.pushState; rec.origReplace = h.replaceState;
  h.pushState = function () { var r = rec.origPush.apply(h, arguments); navLog(); return r; };
  h.replaceState = function () { var r = rec.origReplace.apply(h, arguments); navLog(); return r; };
}
H.onRecordRoot = function (r) { if (rec.on) r.addEventListener('click', clickLog, true); };

H.record = function () {
  if (rec.on) return H.recordingId;
  rec.on = true;
  H.recordingId = 'rec-' + H.hex(3);
  H.timeline = []; H.t0 = Date.now();
  H.window = { started_at: new Date().toISOString() };
  H.attachFrames();
  H.roots.forEach(function (r) { r.addEventListener('click', clickLog, true); });
  win.addEventListener('error', errLog); win.addEventListener('popstate', navLog); win.addEventListener('hashchange', navLog);
  wrapFetch(); wrapXhr(); wrapConsole(); wrapHistory();
  if (H.updateUi) H.updateUi('Recording ' + H.recordingId + '...');
  return H.recordingId;
};
H.stop = function () {
  if (!rec.on) return null;
  rec.on = false;
  H.window.stopped_at = new Date().toISOString();
  var done = { id: H.recordingId, window: H.window, timeline: H.timeline };
  if (!Array.isArray(H.pendingTraces)) H.pendingTraces = [];
  H.pendingTraces.push(done);
  H.finished = done;
  H.roots.forEach(function (r) { r.removeEventListener('click', clickLog, true); });
  win.removeEventListener('error', errLog); win.removeEventListener('popstate', navLog); win.removeEventListener('hashchange', navLog);
  win.fetch = rec.origFetch; win.console.error = rec.origErr;
  win.history.pushState = rec.origPush; win.history.replaceState = rec.origReplace;
  if (win.XMLHttpRequest) { win.XMLHttpRequest.prototype.open = rec.origOpen; win.XMLHttpRequest.prototype.send = rec.origSend; }
  var id = H.recordingId;
  H.recordingId = null;
  if (H.updateUi) H.updateUi('Stopped ' + id + ' (' + done.timeline.length + ' events)');
  return id;
};
H.isRecording = function () { return rec.on; };
H.allPendingTraces = function () {
  var out = Array.isArray(H.pendingTraces) ? H.pendingTraces.slice() : [], seen = {}, i;
  for (i = 0; i < out.length; i++) if (out[i] && out[i].id) seen[out[i].id] = 1;
  if (H.finished && !H.finished.restored && H.finished.id && !seen[H.finished.id]) out.push(H.finished);
  return out;
};
H.removePendingTrace = function (rid) {
  if (Array.isArray(H.pendingTraces)) H.pendingTraces = H.pendingTraces.filter(function (t) { return t && t.id !== rid; });
  if (H.finished && (!rid || H.finished.id === rid)) {
    H.finished = (H.pendingTraces && H.pendingTraces.length) ? H.pendingTraces[H.pendingTraces.length - 1] : null;
  }
};
H.clearPendingTraces = function () { H.pendingTraces = []; H.finished = null; };
H.clearTraceAction = function (rid) {
  if (rid) H.removePendingTrace(rid); else H.clearPendingTraces();
  if (H.editingId && !H.allPendingTraces().length && !H.editTraces.length) H.traceCleared = true;
  if (H.updateUi) H.updateUi('Cleared recorded trace');
};
H.pendingTraceChips = function () {
  var pts = H.allPendingTraces(), i, h = '', pt, cnt;
  for (i = 0; i < pts.length; i++) {
    pt = pts[i];
    cnt = typeof pt.count === 'number' ? pt.count : (pt.timeline ? pt.timeline.length : 0);
    h += '<span class="fh-chip" data-a="pending-trace-chip"><span class="fh-chip-label">Trace: ' + H.htmlEsc(pt.id) + ' (' + cnt + ')</span><button type="button" class="fh-btn" style="padding:0 4px;flex-shrink:0" data-a="clear-trace" data-rid="' + H.htmlEsc(pt.id) + '">x</button></span>';
  }
  return h;
};
H.applyTracesToRecord = function (rec) {
  var pts = H.allPendingTraces();
  if (H.recordingId) pts = pts.concat([{ id: H.recordingId, window: H.window, timeline: H.timeline }]);
  if (!pts.length) return;
  rec.traces = pts.map(function (t) { return { recording_id: t.id, window: t.window || {}, timeline: (t.timeline || []).slice(-50) }; });
  var last = rec.traces[rec.traces.length - 1];
  rec.recording_id = last.recording_id; rec.window = last.window; rec.timeline = last.timeline;
};
H.addTraces = function (id, list) {
  var chain = Promise.resolve(null);
  (list || []).forEach(function (t) {
    chain = chain.then(function (bad) {
      if (bad) return bad;
      var payload = { recording_id: t.id, window: t.window || {}, timeline: (t.timeline || []).slice(-50) };
      return H.patchObservation(id, { add_trace: payload }).then(function (res) {
        var ok = res && res.http >= 200 && res.http < 300 && Array.isArray(res.traces) && res.traces.some(function (x) { return x && x.recording_id === t.id; });
        if (ok) { H.removePendingTrace(t.id); return null; }
        return res || { http: 0, message: 'error' };
      });
    });
  });
  return chain;
};
H.saveEditWithTraces = function (editId, patch) {
  var pts = H.allPendingTraces();
  if (pts.length) patch.add_trace = { recording_id: pts[0].id, window: pts[0].window || {}, timeline: (pts[0].timeline || []).slice(-50) };
  else if (!H.finished && H.traceCleared && !H.removedTraces.length) { patch.recording_id = null; patch.window = null; patch.timeline = []; }
  return H.removeTraces(editId, H.removedTraces.slice()).then(function (bad) {
    return bad || H.patchObservation(editId, patch);
  }).then(function (res) {
    if (!(res && res.http >= 200 && res.http < 300)) return res;
    if (pts.length) H.removePendingTrace(pts[0].id);
    if (pts.length <= 1) return res;
    return H.addTraces(editId, pts.slice(1)).then(function (bad) { return bad || res; });
  });
};
