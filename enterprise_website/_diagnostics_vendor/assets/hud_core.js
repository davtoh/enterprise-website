/* Frontier debug HUD, part 1 of 4: core helpers & dark-slate/amber composer. ES5, no dependencies. */
var doc = win.document;
H.endpoint = win.__FRONTIER_OBS_ENDPOINT__ || '/api/diagnostics/observation';
H.baseEndpoint = H.endpoint.replace(/\/observation$/, '');
H.roots = [doc]; H.recordingId = null; H.finished = null; H.pendingTraces = []; H.traceCleared = false; H.timeline = []; H.t0 = 0;
H.lastPick = null; H.picks = []; H.editingId = null; H.panelOpen = false; H.MAX_ELEMENTS = 20;
H.MAX_MESSAGE = 4000; H.pendingRelated = []; H.editTraces = []; H.removedTraces = [];
var FORBIDDEN = { value: 1, password: 1, authorization: 1, cookie: 1 };

H.isHud = function (el) {
  while (el) { if (el.id === '__frontier_hud__') return true; el = el.parentNode || el.host; }
  return false;
};
H.hex = function (n) {
  var s = '', i, a = null;
  try { a = win.crypto.getRandomValues(new Uint8Array(n)); } catch (e) { a = null; }
  for (i = 0; i < n; i++) s += ('0' + ((a ? a[i] : Math.floor(Math.random() * 256)) & 255).toString(16)).slice(-2);
  return s;
};
H.esc = function (s) { return (win.CSS && win.CSS.escape) ? win.CSS.escape(s) : String(s).replace(/[^a-zA-Z0-9_-]/g, '\\$&'); };
H.htmlEsc = function (s) { return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); };
H.isUnique = function (root, sel) { try { return root.querySelectorAll(sel).length === 1; } catch (e) { return false; } };
H.partFor = function (el) {
  var tag = el.tagName.toLowerCase(), cls = (el.getAttribute('class') || '').split(/\s+/).filter(Boolean).slice(0, 2);
  var part = tag + cls.map(function (c) { return '.' + H.esc(c); }).join('');
  var p = el.parentNode, same = 0, idx = 0, k;
  if (p && p.children) {
    for (k = 0; k < p.children.length; k++) {
      if (p.children[k].tagName === el.tagName) { same++; if (p.children[k] === el) idx = same; }
    }
    if (same > 1) part += ':nth-of-type(' + idx + ')';
  }
  return part;
};
H.scopedSelector = function (el, root) {
  var id = el.getAttribute('id'), tid = el.getAttribute('data-testid'), sel, path = [], cur = el, cand;
  if (id && H.isUnique(root, '#' + H.esc(id))) return '#' + H.esc(id);
  if (tid) { sel = '[data-testid="' + String(tid).replace(/"/g, '\\"') + '"]'; if (H.isUnique(root, sel)) return sel; }
  while (cur && cur.nodeType === 1 && cur !== root.documentElement) {
    path.unshift(H.partFor(cur));
    cand = path.join(' > ');
    if (H.isUnique(root, cand)) return cand;
    cur = cur.parentNode;
    if (cur && cur.nodeType !== 1) break;
  }
  return path.join(' > ');
};
H.selectorFor = function (el) {
  var parts = [], cur = el, root, host;
  while (cur) {
    root = cur.getRootNode ? cur.getRootNode() : doc;
    parts.unshift(H.scopedSelector(cur, root));
    if (root.host) { cur = root.host; continue; }
    host = root.defaultView && root.defaultView.frameElement;
    if (host) { cur = host; continue; }
    break;
  }
  return parts.join(' >>> ');
};
H.resolve = function (sel) {
  var parts = String(sel).split(' >>> '), ctx = doc, el = null, i;
  for (i = 0; i < parts.length; i++) {
    try { el = ctx.querySelector(parts[i]); } catch (e) { return null; }
    if (!el) return null;
    ctx = el.shadowRoot || (el.contentDocument || el);
  }
  return el;
};
H.attrsFor = function (el) {
  var tag = el.tagName.toLowerCase(), a = { tag: tag }, names = ['id', 'class', 'data-testid', 'role', 'aria-label', 'type', 'name'], i, v;
  for (i = 0; i < names.length; i++) { v = el.getAttribute(names[i]); if (v) a[names[i]] = String(v).slice(0, 200); }
  if (tag === 'input' || tag === 'textarea') { try { a.value_length = String(el.value).length; } catch (e) { /* ignore */ } }
  return a;
};
H.isSecret = function (el) { return el.tagName === 'INPUT' && String(el.getAttribute('type') || '').toLowerCase() === 'password'; };
H.urlTarget = function (url) {
  var u, keys = [], k;
  try { u = new win.URL(String(url), win.location.href); } catch (e) { return ''; }
  for (k of u.searchParams.keys()) keys.push(k);
  return u.pathname + (keys.length ? '?' + keys.join('&') : '');
};
H.log = function (type, target, extra) {
  var ev = { t: Date.now() - (H.t0 || Date.now()), type: type, target: String(target || '').slice(0, 200) }, k;
  for (k in (extra || {})) ev[k] = extra[k];
  if (H.recordingId) {
    H.timeline.push(ev);
    if (H.timeline.length > 50) H.timeline.shift();
    if (H.updateUi) H.updateUi();
  }
};
H.scrub = function (obj) {
  var k;
  if (Array.isArray(obj)) { obj.forEach(H.scrub); return obj; }
  if (obj && typeof obj === 'object') { for (k in obj) { if (FORBIDDEN[k.toLowerCase()]) delete obj[k]; else H.scrub(obj[k]); } }
  return obj;
};
H.pagePath = function () { return ((win.location && win.location.pathname) || '/') + ((win.location && win.location.hash) || ''); };
H.normalizePick = function (p) { return (p && p.selector) ? { selector: String(p.selector), rect: p.rect || null, attrs: p.attrs || {} } : null; };
H.activePicks = function () {
  if (H.picks && H.picks.length) return H.picks.slice(0, H.MAX_ELEMENTS);
  var single = H.normalizePick(H.lastPick);
  return single ? [single] : [];
};
H.addPick = function (pick) {
  var clean = H.normalizePick(pick), i;
  if (!clean) return false;
  H.lastPick = pick;
  for (i = 0; i < H.picks.length; i++) if (H.picks[i].selector === clean.selector) { H.picks[i] = clean; return true; }
  if (H.picks.length < H.MAX_ELEMENTS) H.picks.push(clean);
  return true;
};
H.removePick = function (idx) { if (idx >= 0 && idx < H.picks.length) H.picks.splice(idx, 1); H.lastPick = H.picks.length ? H.picks[H.picks.length - 1] : null; };
H.clearPicks = function () { H.picks = []; H.lastPick = null; };
H.buildRecord = function (kind, message) {
  var picks = H.activePicks(), rec = {
    schema: 1, ts: new Date().toISOString(), kind: kind, page_path: H.pagePath(),
    message: String(message || '').slice(0, H.MAX_MESSAGE)
  };
  if (H.pendingRelated.length) rec.related_ids = H.pendingRelated.slice();
  if (picks.length) {
    rec.elements = picks;
    rec.selector = picks[0].selector; rec.rect = picks[0].rect; rec.attrs = picks[0].attrs;
  }
  if (H.applyTracesToRecord) H.applyTracesToRecord(rec);
  if (H.applyPerfToRecord) H.applyPerfToRecord(rec);
  return H.scrub(rec);
};
H.req = function (url, method, body) {
  var send = H.rawFetch || win.fetch, opts = { method: method || 'GET', headers: { 'X-Diagnostics-Client': 'hud' } };
  if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(H.scrub(body)); }
  if (win.__FRONTIER_OBS_TOKEN__) opts.headers['X-Frontier-Obs-Token'] = String(win.__FRONTIER_OBS_TOKEN__);
  return send.call(win, url, opts).then(function (r) {
    return r.json().catch(function () { return {}; }).then(function (j) {
      if (!j || typeof j !== 'object') j = {};
      j.http = r.status;
      if (r.status === 401) j.message = 'store needs its access token: set window.__FRONTIER_OBS_TOKEN__ in your HUD snippet to the value in .diagnostics/observation_token';
      return j;
    });
  });
};
H.post = function (rec) { return H.req(H.endpoint, 'POST', rec); };
H.listObservations = function (status, limit) { return H.req(H.baseEndpoint + '/observations?status=' + encodeURIComponent(status || 'active') + '&limit=' + (limit || 50), 'GET'); };
H.getObservation = function (id) { return H.req(H.baseEndpoint + '/observations/' + encodeURIComponent(id), 'GET'); };
H.patchObservation = function (id, data) { return H.req(H.baseEndpoint + '/observations/' + encodeURIComponent(id), 'PATCH', data); };
H.deleteObservation = function (id) { return H.req(H.baseEndpoint + '/observations/' + encodeURIComponent(id), 'DELETE'); };
H.openInComposer = function (entry) {
  if (!entry || !entry.id) return;
  var p = H.panelEl, card = p && p.querySelector('[data-a=card]'), kindEl = p && p.querySelector('[data-a=kind]'), msg = p && p.querySelector('[data-a=msg]');
  var els = Array.isArray(entry.elements) && entry.elements.length ? entry.elements : (entry.selector ? [{ selector: entry.selector, rect: entry.rect || null, attrs: entry.attrs || {} }] : []);
  H.editingId = entry.id; H.pendingRelated = []; H.pendingTraces = [];
  H.editTraces = Array.isArray(entry.traces) ? entry.traces.slice() : []; H.removedTraces = [];
  H.picks = els.map(H.normalizePick).filter(Boolean).slice(0, H.MAX_ELEMENTS);
  H.lastPick = H.picks.length ? H.picks[0] : null;
  var tl = Array.isArray(entry.timeline) ? entry.timeline.slice() : [], tc = typeof entry.trace_count === 'number' ? entry.trace_count : tl.length;
  H.finished = (entry.recording_id || entry.window || tl.length || tc > 0) ? { id: entry.recording_id || 'trace', window: entry.window || {}, timeline: tl, count: tc, restored: true } : null; H.traceCleared = false;
  function showCard() { H.panelOpen = true; if (card) card.hidden = false; }
  if (H.anchorPill && p) H.anchorPill(p, showCard); else showCard();
  if (kindEl) kindEl.value = entry.kind || 'note';
  if (msg) { msg.value = entry.message || ''; if (msg.focus) msg.focus(); }
  if (H.toggleDrawer) H.toggleDrawer(false);
  if (H.updateUi) H.updateUi('Editing ' + entry.id);
};
H.cancelEdit = function () {
  var p = H.panelEl, msg = p && p.querySelector('[data-a=msg]'), kindEl = p && p.querySelector('[data-a=kind]');
  H.editingId = null; H.clearPicks(); if (H.clearPendingTraces) H.clearPendingTraces(); else H.finished = null; H.traceCleared = false; H.pendingRelated = []; H.editTraces = []; H.removedTraces = [];
  if (msg) msg.value = ''; if (kindEl) kindEl.value = 'note';
  if (H.updateUi) H.updateUi('Edit cancelled');
};
H.logObservation = function (kind, message) {
  if (H.isRecording && H.isRecording() && H.stop) H.stop();
  var picks = H.activePicks(), text = String(message || '').replace(/^\s+|\s+$/g, '');
  var resolvedKind = kind || (picks.length ? 'element' : 'note');
  if (text.length > H.MAX_MESSAGE) {
    var over = 'Message is ' + text.length + '/' + H.MAX_MESSAGE + ' chars: shorten it before saving (nothing was truncated)';
    if (H.updateUi) H.updateUi(over, true);
    return Promise.resolve({ http: 0, error: 'too_long', message: over });
  }
  if (H.editingId) {
    if (!text) {
      var blank = 'Message cannot be empty while editing ' + H.editingId;
      if (H.updateUi) H.updateUi(blank, true);
      return Promise.resolve({ http: 0, error: 'empty', message: blank });
    }
    var editId = H.editingId, patch = { kind: resolvedKind, message: text, elements: picks };
    return H.saveEditWithTraces(editId, patch).then(function (res) {
      if (res && res.http >= 200 && res.http < 300) {
        H.editingId = null; H.clearPendingTraces(); H.traceCleared = false; H.clearPicks(); H.editTraces = []; H.removedTraces = []; if (H.clearComposerAfterSave) H.clearComposerAfterSave();
        if (H.onSaved) H.onSaved(res);
        if (H.updateUi) H.updateUi('Saved ' + editId);
      } else if (H.updateUi) H.updateUi('Save failed (' + ((res && res.http) || '?') + '): ' + ((res && res.message) || 'error'), true);
      return res;
    });
  }
  var newPts = H.allPendingTraces();
  if (!text) {
    if (!picks.length && !newPts.length) {
      if (H.updateUi) H.updateUi('Enter a message, Pick an element, or Record a trace first', true);
      return Promise.resolve({ http: 0, error: 'empty', message: 'Nothing to log yet' });
    }
    if (picks.length && newPts.length) text = '[element+trace] ' + picks[0].selector;
    else if (picks.length) text = '[element] ' + picks[0].selector;
    else if (newPts.length > 1) text = '[traces] ' + newPts.length + ' traces (' + newPts[newPts.length - 1].id + ')';
    else text = '[trace] ' + newPts[0].id + ' (' + newPts[0].timeline.length + ' events)';
  }
  return H.post(H.buildRecord(resolvedKind, text)).then(function (res) {
    if (res && res.http >= 200 && res.http < 300) {
      H.clearPendingTraces(); H.clearPicks(); H.pendingRelated = []; if (H.clearComposerAfterSave) H.clearComposerAfterSave();
      if (H.onSaved) H.onSaved(res);
      if (H.updateUi) H.updateUi((res.deduplicated ? 'Updated ' : 'Saved ') + (res.id || 'observation'));
    } else if (H.updateUi) H.updateUi('Save failed (' + ((res && res.http) || '?') + '): ' + ((res && res.message) || 'error'), true);
    return res;
  }, function (err) {
    if (H.updateUi) H.updateUi('Save error: ' + String((err && err.message) || err || 'network'), true);
    throw err;
  });
};
H.sameOrigin = function (url) { try { return new win.URL(String(url), win.location.href).origin === win.location.origin; } catch (e) { return false; } };
H.addRoot = function (root) { if (H.roots.indexOf(root) < 0) H.roots.push(root); };
H.attachFrames = function () {
  var frames = doc.querySelectorAll('iframe'), i, d;
  for (i = 0; i < frames.length; i++) {
    try { d = frames[i].contentDocument; } catch (e) { d = null; }
    if (d) { H.addRoot(d); if (H.onRoot) H.onRoot(d); }
  }
};
// OBS-026: the pill says what a click does now (opens or closes the dialog).
H.syncToggle = function (p) {
  var t = p && p.querySelector('[data-a=toggle]');
  if (!t) return;
  t.textContent = H.panelOpen ? 'Close Observation' : 'Log Observation';
  t.title = H.panelOpen ? H.TOGGLE_CLOSE_TITLE : H.TOGGLE_OPEN_TITLE;
};
H.buildPanel = function () {
  var p = doc.createElement('div');
  p.id = '__frontier_hud__';
  p.innerHTML = H.panelMarkup();
  H.panelEl = p;
  H.updateUi = function (statusText, isErr) {
    var st = p.querySelector('[data-a=status]'), chips = p.querySelector('[data-a=chips]'), recBtn = p.querySelector('[data-a=rec]'), pickBtn = p.querySelector('[data-a=pick]');
    var titleEl = p.querySelector('[data-a=title]'), logBtn = p.querySelector('[data-a=log]'), cancelBtn = p.querySelector('[data-a=cancel-edit]');
    if (st && statusText !== undefined) { st.textContent = statusText; st.className = isErr ? 'fh-status err' : 'fh-status'; }
    if (pickBtn) pickBtn.className = (H.isPicking && H.isPicking()) ? 'fh-btn active' : 'fh-btn';
    if (recBtn) { recBtn.className = (H.isRecording && H.isRecording()) ? 'fh-btn active' : 'fh-btn'; recBtn.textContent = (H.isRecording && H.isRecording()) ? ('Stop (' + H.timeline.length + ')') : 'Record'; }
    if (titleEl) titleEl.textContent = H.editingId ? ('Editing ' + H.editingId) : 'Debug Observation';
    if (logBtn) { logBtn.textContent = H.editingId ? 'Save' : 'Log'; logBtn.title = H.editingId ? 'Save your changes to ' + H.editingId : H.LOG_TITLE; }
    H.syncToggle(p);
    if (cancelBtn) cancelBtn.hidden = !H.editingId;
    if (H.updateMsgCount) H.updateMsgCount(p);
    if (chips) {
      var chtml = (H.relatedChips ? H.relatedChips() : ''), picks = H.activePicks(), i;
      for (i = 0; i < picks.length; i++) {
        chtml += '<span class="fh-chip" title="' + H.htmlEsc(picks[i].selector) + '"><span class="fh-chip-label">Target: ' + H.htmlEsc(picks[i].selector) + '</span><button type="button" class="fh-btn" style="padding:0 4px;flex-shrink:0" data-a="remove-pick" data-idx="' + i + '">x</button></span>';
      }
      var trs = H.editingId ? H.editTraces : [];
      chtml += H.traceChips(trs);
      var ptHtml = H.pendingTraceChips ? H.pendingTraceChips() : '';
      chtml += ptHtml;
      if (H.recordingId) chtml += '<span class="fh-chip"><span class="fh-dot"></span> <span class="fh-chip-label">' + H.htmlEsc(H.recordingId) + ' (' + H.timeline.length + ')</span></span>';
      else if (!ptHtml && H.finished && !(trs.length && H.finished.restored)) chtml += '<span class="fh-chip"><span class="fh-chip-label">Trace: ' + H.htmlEsc(H.finished.id) + ' (' + (typeof H.finished.count === 'number' ? H.finished.count : H.finished.timeline.length) + ')</span><button type="button" class="fh-btn" style="padding:0 4px;flex-shrink:0" data-a="clear-trace">x</button></span>';
      chips.innerHTML = chtml;
    }
    if (H.saveComposerDraft) H.saveComposerDraft();
  };
  p.addEventListener('click', function (e) {
    var target = e.target, btn = target && target.closest ? target.closest('[data-a]') : target, a = btn && btn.getAttribute ? btn.getAttribute('data-a') : null;
    if (!a) return;
    var msg = p.querySelector('[data-a=msg]'), card = p.querySelector('[data-a=card]'), kindEl = p.querySelector('[data-a=kind]');
    if (a === 'toggle') { H.anchorPill(p, function () { H.panelOpen = !H.panelOpen; if (card) card.hidden = !H.panelOpen; H.syncToggle(p); }); if (H.panelOpen && msg && msg.focus) msg.focus(); }
    else if (a === 'pick') { if (H.isPicking && H.isPicking()) { H.exitPick(); H.updateUi('Pick cancelled'); } else H.pick(); }
    else if (a === 'rec') { if (H.isRecording && H.isRecording()) H.stop(); else H.record(); }
    else if (a === 'cancel-edit') H.cancelEdit();
    else if (a === 'remove-pick') { H.removePick(parseInt(btn.getAttribute('data-idx'), 10)); H.updateUi('Removed picked element'); }
    else if (a === 'clear-pick') { H.clearPicks(); H.updateUi('Cleared picked elements'); }
    else if (a === 'unrelate') { H.pendingRelated = H.pendingRelated.filter(function (r) { return r !== btn.getAttribute('data-rel'); }); H.updateUi('Removed link'); }
    else if (a === 'remove-trace') {
      var rid = btn.getAttribute('data-rid');
      H.removedTraces.push(rid); H.editTraces = H.editTraces.filter(function (t) { return t.recording_id !== rid; });
      if (!H.editTraces.length && H.finished && H.finished.restored) { H.finished = null; H.traceCleared = true; }
      H.updateUi('Removed trace ' + rid + ' (applied on Save)');
    }
    else if (a === 'clear-trace') H.clearTraceAction(btn.getAttribute('data-rid'));
    else if (a === 'drawer-quick') { if (H.toggleDrawer) H.toggleDrawer(); }
    else if (a === 'log') {
      /* A successful save blanks the composer itself; blanking again here would wipe a card restored by hud_parking.js. */
      H.logObservation(kindEl ? kindEl.value : 'note', msg ? msg.value : '').then(null, function () { /* keep text for retry */ });
    }
  });
  p.addEventListener('input', function (e) { if (e.target && e.target.getAttribute && e.target.getAttribute('data-a') === 'msg') { if (H.updateMsgCount) H.updateMsgCount(p); if (H.saveComposerDraft) H.saveComposerDraft(); } });
  H.attachDrag(p);
  (doc.body || doc.documentElement).appendChild(p);
  return p;
};
