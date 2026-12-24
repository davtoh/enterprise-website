/* Frontier debug HUD: agent-requested captures (OBS-017). Uses `H`, `win`, `doc`; loads after hud_capture.js and hud_attach.js.
   The agent queues a request on the store (`diagnose.py observations request-capture`); this tab polls while visible, checks the
   page (D3: it never navigates), asks the user (D2: Allow once / Allow for this session / Deny), claims, captures with
   H.captureShots, uploads with H.uploadShots and completes the request. Polls go through H.req (unwrapped fetch), so they never
   reach a recorded trace. Session approval is a page variable: a reload asks again. */
H.REQ_POLL_MS = 2000; H.REQ_MAX_BACKOFF_MS = 60000;
H.reqState = { session: false, busy: false, shownKey: '', timer: null, delay: 0, stopped: false };
var REQ_CSS = '.fh-req{position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#111827;border-bottom:2px solid #f59e0b;padding:8px 14px;display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:12px;color:#f3f4f6;box-shadow:0 6px 18px rgba(0,0,0,.45);}' +
  '.fh-req-text{flex:1 1 320px;min-width:0;overflow-wrap:anywhere;}.fh-req-note{color:#fde68a;}';

function reqUrl(tail) { return H.baseEndpoint + '/capture-requests' + (tail || ''); }
function reqSay(text, isErr) { if (H.updateUi) H.updateUi(text, isErr); }
// D3: the page and at least one target must be here; returns '' when they are, else what the user should open.
H.reqMismatch = function (req) {
  var want = String(req.page_path || ''), found;
  if (want && want !== H.pagePath()) return 'Open ' + want + ' in this tab to answer it';
  if (req.full) return '';
  found = (req.targets || []).some(function (sel) {
    var n = null;
    try { n = doc.querySelector(sel); } catch (e) { n = null; }
    return !!n && !H.isHud(n);
  });
  return found ? '' : 'Open ' + (want || 'the page') + ' where ' + (req.targets || []).join(', ') + ' is shown to answer it';
};
function reqWhat(req) { return req.full ? 'the full page' : (req.targets || []).join(', '); }
function reqBanner() { return H.panelEl && H.panelEl.querySelector('[data-a=req-banner]'); }
H.hideRequestBanner = function () { var b = reqBanner(); if (b) { b.hidden = true; b.innerHTML = ''; } H.reqState.shownKey = ''; };
function reqButton(action, label, title) {
  return '<button type="button" class="fh-btn" data-a="' + action + '" title="' + H.htmlEsc(title) + '">' + H.htmlEsc(label) + '</button>';
}
H.showRequestBanner = function (req, miss) {
  var b = reqBanner(), key = req.request_id + '|' + miss;
  if (!b || H.reqState.shownKey === key) return;
  H.reqState.shownKey = key;
  b.setAttribute('data-rid', req.request_id);
  b.innerHTML = '<span class="fh-req-text"><strong>Agent asks for a screenshot</strong> of ' + H.htmlEsc(reqWhat(req)) + ' for ' + H.htmlEsc(req.obs_id) +
    (req.note ? ': <span class="fh-req-note">' + H.htmlEsc(req.note) + '</span>' : '') +
    (miss ? '. <span data-a="req-miss">' + H.htmlEsc(miss) + '</span>' : '') + '</span>' +
    (miss ? '' : reqButton('req-once', 'Allow once', 'Capture this one now') + reqButton('req-session', 'Allow for this session', 'Capture this and later requests without asking until this page reloads')) +
    reqButton('req-deny', 'Deny', 'Refuse: nothing is captured');
  b.hidden = false;
};
function reqComplete(req, outcome, extra) {
  var body = { outcome: outcome }, k;
  for (k in (extra || {})) body[k] = extra[k];
  return H.req(reqUrl('/' + encodeURIComponent(req.request_id) + '/complete'), 'POST', body);
}
function reqRefresh() { if (H.drawerState && H.drawerState.open) H.refreshDrawer(true); else if (H.refreshCounts) H.refreshCounts(); }
// A manual shot can land between claim and upload: re-read the count so an agent capture never deletes a stored shot.
function reqRoom(req) {
  return H.getObservation(req.obs_id).then(function (o) {
    if (!o || o.http !== 200) return -1;
    return H.SHOT_CAP - (Array.isArray(o.screenshots) ? o.screenshots.length : 0) - H.uploadingShots(req.obs_id);
  });
}
// One shot at a time with no_evict, so the store refuses (409 shot_cap) rather than drop a shot another tab or the CLI added
// meanwhile; stops at the first refusal. Resolves {stored: [{n, tier}], why}.
function reqUploadEach(req, kept) {
  var stored = [], why = '';
  return kept.reduce(function (p, res) {
    return p.then(function () {
      if (why) return null;
      res.no_evict = true;
      return H.uploadShots(req.obs_id, [res]).then(function (r) {
        if (r && r.http === 201 && typeof r.n === 'number') { stored.push({ n: r.n, tier: r.tier }); return; }
        why = (r && r.error === 'shot_cap' ? req.obs_id + ' reached ' + H.SHOT_CAP + ' shots while uploading' : 'upload failed (' + ((r && r.http) || '?') + ')') + ': ' + String((r && r.message) || 'error').slice(0, 160);
      });
    });
  }, Promise.resolve()).then(function () { return { stored: stored, why: why }; });
}
function reqUpload(req, results) {
  return reqRoom(req).then(function (room) {
    if (room < 0) return reqComplete(req, 'failed', { message: 'could not read ' + req.obs_id + ' before uploading' });
    if (room < 1) return reqComplete(req, 'failed', { message: req.obs_id + ' reached ' + H.SHOT_CAP + ' shots while capturing; nothing uploaded' });
    var kept = results.slice(0, room), skipped = results.length - kept.length;
    return reqUploadEach(req, kept).then(function (u) {
      var n = u.stored.length, last = u.stored[n - 1];
      if (!n) return reqComplete(req, 'failed', { message: u.why });
      return reqComplete(req, 'captured', { shot: last, message: (n + ' shot' + (n === 1 ? '' : 's') + (skipped ? ', ' + skipped + ' skipped to stay under ' + H.SHOT_CAP : '') +
        (u.why ? '; then ' + u.why : '')).slice(0, 480) });
    });
  });
}
function reqCapture(req) {
  var item = { id: req.obs_id, page_path: req.page_path, elements: (req.targets || []).map(function (s) { return { selector: s }; }) };
  return H.captureShots(item, !!req.full).then(function (c) {
    if (!c.results.length) return reqComplete(req, 'failed', { message: String(c.message || 'nothing captured').slice(0, 200) });
    return reqUpload(req, c.results);
  });
}
// Allowed (by a click or the session approval): claim, capture, upload, complete. Resolves the final request record.
H.runRequest = function (req) {
  var st = H.reqState;
  if (st.busy) return Promise.resolve(null);
  st.busy = true; H.hideRequestBanner();
  return H.req(reqUrl('/' + encodeURIComponent(req.request_id) + '/claim'), 'POST').then(function (c) {
    if (c.http !== 200) return c; /* another tab took it, it expired, or the shot cap refused it */
    reqSay('Capturing for the agent (' + req.request_id + ')...');
    return reqCapture(req);
  }).then(function (done) {
    var good = done && done.status === 'captured', res = (done && done.result) || {};
    st.busy = false;
    reqSay(done && done.request_id ? 'Agent request ' + done.request_id + ': ' + done.status + (res.message ? ' (' + res.message + ')' : '') : 'Agent request ' + req.request_id + ': ' + ((done && done.message) || 'closed'), !good);
    if (good) reqRefresh();
    return done;
  }, function (e) {
    st.busy = false;
    return reqComplete(req, 'failed', { message: 'capture error: ' + String((e && e.message) || e).slice(0, 200) });
  });
};
H.denyRequest = function (rid) {
  H.hideRequestBanner();
  return reqComplete({ request_id: rid }, 'denied').then(function (r) { reqSay('Denied agent request ' + rid); return r; });
};
// One poll. Resolves 'hidden', 'busy', 'idle', 'waiting' (banner shown) or 'auto' (session approval ran it).
H.pollRequests = function () {
  var st = H.reqState;
  if (doc.visibilityState === 'hidden') return Promise.resolve('hidden');
  if (st.busy) return Promise.resolve('busy');
  return H.req(reqUrl('/next'), 'GET').then(function (res) {
    var req = res && res.http === 200 ? res.request : null, miss;
    st.delay = res && res.http === 200 ? 0 : Math.min(H.REQ_MAX_BACKOFF_MS, (st.delay || H.REQ_POLL_MS) * 2);
    if (!req || !req.request_id) { H.hideRequestBanner(); return 'idle'; }
    miss = H.reqMismatch(req);
    if (!miss && st.session) return H.runRequest(req).then(function () { return 'auto'; });
    H.showRequestBanner(req, miss);
    return 'waiting';
  }, function () { st.delay = Math.min(H.REQ_MAX_BACKOFF_MS, (st.delay || H.REQ_POLL_MS) * 2); return 'error'; });
};
function reqSchedule() {
  var st = H.reqState;
  if (st.stopped || typeof win.setTimeout !== 'function') return; /* no timers (a test VM): never poll */
  st.timer = win.setTimeout(function () { H.pollRequests().then(reqSchedule, reqSchedule); }, st.delay || H.REQ_POLL_MS);
}
H.stopRequestPolling = function () { H.reqState.stopped = true; if (H.reqState.timer) win.clearTimeout(H.reqState.timer); };
function reqClick(e) {
  var btn = e.target && e.target.closest ? e.target.closest('[data-a]') : null, a = btn && btn.getAttribute('data-a'), b = reqBanner(), rid = b && b.getAttribute('data-rid');
  if (!a || a.indexOf('req-') !== 0 || !rid) return;
  if (a === 'req-deny') { H.denyRequest(rid); return; }
  if (a !== 'req-once' && a !== 'req-session') return;
  H.req(reqUrl('/' + encodeURIComponent(rid)), 'GET').then(function (req) {
    if (!req || req.http !== 200 || req.status !== 'pending') { H.hideRequestBanner(); reqSay('Agent request ' + rid + ' is ' + ((req && req.status) || 'gone'), true); return; }
    if (a === 'req-session') H.reqState.session = true;
    H.runRequest(req);
  });
}
function reqWire(p) {
  var style = doc.createElement('style'), box = doc.createElement('div');
  style.textContent = H.scopeCss(REQ_CSS);
  box.className = 'fh-req'; box.hidden = true; box.setAttribute('data-a', 'req-banner'); box.setAttribute('role', 'alert');
  p.appendChild(style); p.appendChild(box);
  box.addEventListener('click', reqClick);
  doc.addEventListener('visibilitychange', function () { if (doc.visibilityState === 'visible' && !H.reqState.busy) H.pollRequests(); });
  reqSchedule();
}
var reqBaseBuild = H.buildPanel;
H.buildPanel = function () { var p = reqBaseBuild(); reqWire(p); return p; };
