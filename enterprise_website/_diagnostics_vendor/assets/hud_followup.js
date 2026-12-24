/* Frontier debug HUD: composer counter, linked follow-ups (OBS-101/111/132), exact-ID lookup (OBS-102) and panel drag. ES5. */
H.updateMsgCount = function (p) {
  var msg = p && p.querySelector('[data-a=msg]'), out = p && p.querySelector('[data-a=msg-count]');
  if (!msg || !out) return;
  var n = String(msg.value || '').replace(/^\s+|\s+$/g, '').length, max = H.MAX_MESSAGE;
  out.textContent = n + '/' + max + (n > max ? ' (too long: cannot save)' : '');
  out.style.color = n > max ? '#fca5a5' : (n > max * 0.9 ? '#fcd34d' : '#9ca3af');
  out.setAttribute('data-over', n > max ? 'true' : 'false');
};
H.relatedChips = function () {
  var i, h = '', r;
  for (i = 0; i < H.pendingRelated.length; i++) {
    r = H.htmlEsc(H.pendingRelated[i]);
    h += '<span class="fh-chip fh-chip-link" data-a="linked-chip"><span class="fh-chip-label">Follow-up to ' + r + '</span><button type="button" class="fh-btn" style="padding:0 4px;flex-shrink:0" data-a="unrelate" data-rel="' + r + '">x</button></span>';
  }
  return h;
};
/* Composer chips for the traces already attached to the observation being edited (one removable chip each). */
H.traceChips = function (trs) {
  var i, h = '', r;
  for (i = 0; i < trs.length; i++) {
    r = H.htmlEsc(trs[i].recording_id);
    h += '<span class="fh-chip" data-a="trace-chip" title="' + r + '"><span class="fh-chip-label">Trace: ' + r + ' (' + (trs[i].count || 0) + ')</span><button type="button" class="fh-btn" style="padding:0 4px;flex-shrink:0" data-a="remove-trace" data-rid="' + r + '">x</button></span>';
  }
  return h;
};
/* Sequential `remove_trace` PATCHes; resolves null when all succeed, else the first failed response. */
H.removeTraces = function (id, rids) {
  var chain = Promise.resolve(null);
  rids.forEach(function (rid) {
    chain = chain.then(function (bad) {
      if (bad) return bad;
      return H.patchObservation(id, { remove_trace: rid }).then(function (res) {
        if (res && res.http >= 200 && res.http < 300) { H.removedTraces = H.removedTraces.filter(function (r) { return r !== rid; }); return null; }
        return res || { http: 0, message: 'error' };
      });
    });
  });
  return chain;
};
H.openFollowUp = function (srcId) {
  var p = H.panelEl, card = p && p.querySelector('[data-a=card]'), msg = p && p.querySelector('[data-a=msg]'), id = String(srcId || '').toUpperCase();
  if (!p || !/^OBS-\d+$/.test(id)) return false;
  if (H.editingId) {
    if (H.updateUi) H.updateUi('Finish or cancel editing ' + H.editingId + ' before starting a linked follow-up', true);
    return false;
  }
  if (!H.panelOpen) {
    /* A previously closed draft must not leak its links or auto-prefill into a fresh Link New. */
    H.pendingRelated = [];
    if (msg && H.followPrefill && msg.value === H.followPrefill) msg.value = '';
    H.followPrefill = '';
  }
  if (H.pendingRelated.indexOf(id) < 0) H.pendingRelated.push(id);
  H.panelOpen = true;
  if (card) card.hidden = false;
  if (msg && !String(msg.value || '').replace(/\s+/g, '')) { H.followPrefill = 'Follow-up to ' + id + ': '; msg.value = H.followPrefill; }
  if (msg && msg.focus) msg.focus();
  if (H.toggleDrawer) H.toggleDrawer(false);
  if (H.updateUi) H.updateUi('Linked follow-up to ' + id);
  return true;
};
/* OBS-102: exact OBS-NNN typed into rel-input resolves even when closed (suggestions stay active-only). */
H.exactPreview = function (id) {
  var key = String(id || '').replace(/^\s+|\s+$/g, '').toUpperCase();
  if (!/^OBS-\d+$/.test(key)) return Promise.resolve(null);
  return H.getObservation(key).then(function (res) {
    if (!res || res.http < 200 || res.http >= 300 || !res.id) return null;
    return { id: res.id, status: res.status, message: String(res.message || '').replace(/\s+/g, ' ').slice(0, 80) };
  }, function () { return null; });
};
function legacyCopy(text) {
  var ta = doc.createElement('textarea'), ok = false;
  ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
  (doc.body || doc.documentElement).appendChild(ta);
  if (ta.select) ta.select();
  try { ok = !!(doc.execCommand && doc.execCommand('copy')); } catch (e) { ok = false; }
  if (ta.parentNode) ta.parentNode.removeChild(ta);
  return ok;
}
H.copyText = function (text) {
  var nav = win.navigator;
  if (nav && nav.clipboard && nav.clipboard.writeText) {
    /* Permission-denied / unfocused-document rejections fall back to execCommand('copy'). */
    return nav.clipboard.writeText(text).then(function () { return true; }, function () { return legacyCopy(text); });
  }
  return Promise.resolve(legacyCopy(text));
};
function viewport() {
  var de = doc.documentElement;
  return { w: win.innerWidth || (de && de.clientWidth) || 1280, h: win.innerHeight || (de && de.clientHeight) || 720 };
}
/* One axis of a placed dialog: the gap to its nearest edge, and where that gap puts it in a viewport of another size. */
function edgeGap(pos, size, view) {
  var far = Math.max(0, view - pos - size); /* 0 when it hangs over: one at the top that is too tall still belongs to the top */
  return far < pos ? { far: true, gap: far } : { far: false, gap: pos };
}
function edgePos(e, size, view) { return Math.round(Math.max(0, Math.min(view - size, e.far ? view - size - e.gap : e.gap))); }
/* OBS-013: on window resize a dragged dialog keeps its gap to the nearest edges and stays on screen. The gaps are kept between
   resizes, so a window that gets too small and grows back returns the dialog to where the user put it; a new drag forgets them.
   Undragged: CSS handles it. */
H.keepOnScreen = function (p) {
  var last = viewport();
  win.addEventListener('resize', function () {
    var was = last, now = last = viewport(), left = p.style.left, top = p.style.top, placed = H.placed, r;
    if (!left) return;
    p.style.left = p.style.top = '0px'; /* measure at the corner: near the right edge the browser squeezes the panel */
    r = p.getBoundingClientRect();
    if (!placed || placed.left !== left || placed.top !== top || placed.w !== r.width || placed.h !== r.height) {
      placed = H.placed = { w: r.width, h: r.height, x: edgeGap(parseFloat(left) || 0, r.width, was.w), y: edgeGap(parseFloat(top) || 0, r.height, was.h) };
    }
    p.style.left = placed.left = edgePos(placed.x, r.width, now.w) + 'px';
    p.style.top = placed.top = edgePos(placed.y, r.height, now.h) + 'px';
  });
};
H.attachDrag = function (p) {
  var drag = null;
  function onMove(e) {
    if (!drag || (drag.id !== undefined && e.pointerId !== undefined && e.pointerId !== drag.id)) return;
    var v = viewport();
    H.placed = null;
    var nx = Math.min(Math.max(0, v.w - Math.min(drag.w, v.w)), Math.max(0, drag.ox + ((e.clientX || 0) - drag.sx)));
    var ny = Math.min(Math.max(0, v.h - Math.min(drag.h, v.h)), Math.max(0, drag.oy + ((e.clientY || 0) - drag.sy)));
    p.style.left = Math.round(nx) + 'px'; p.style.top = Math.round(ny) + 'px'; p.style.right = 'auto'; p.style.bottom = 'auto';
  }
  function onUp(e) {
    if (!drag || (drag.id !== undefined && e && e.pointerId !== undefined && e.pointerId !== drag.id)) return;
    if (drag.cap && drag.cap.releasePointerCapture && drag.id !== undefined) { try { drag.cap.releasePointerCapture(drag.id); } catch (err) { /* ignore */ } }
    drag = null;
  }
  p.addEventListener('pointerdown', function (e) {
    var t = e.target, h = t && t.closest ? t.closest('[data-a="title"],[data-a="card-head"]') : null;
    if (!h || (t && t.tagName && /^(SELECT|OPTION|BUTTON|INPUT|TEXTAREA)$/i.test(t.tagName)) || (e.button !== undefined && e.button !== 0)) return;
    var r = p.getBoundingClientRect ? p.getBoundingClientRect() : { left: 0, top: 0, width: 320, height: 180 };
    drag = { id: e.pointerId, sx: e.clientX || 0, sy: e.clientY || 0, ox: typeof r.left === 'number' ? r.left : (r.x || 0), oy: typeof r.top === 'number' ? r.top : (r.y || 0), w: r.width || 320, h: r.height || 180, cap: h };
    if (h.setPointerCapture && e.pointerId !== undefined) { try { h.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ } }
    if (e.preventDefault) e.preventDefault();
  });
  p.addEventListener('pointermove', onMove); p.addEventListener('pointerup', onUp); p.addEventListener('pointercancel', onUp);
  if (win.addEventListener) { win.addEventListener('pointermove', onMove); win.addEventListener('pointerup', onUp); win.addEventListener('pointercancel', onUp); H.keepOnScreen(p); }
};
/* OBS-160: localStorage-backed persistence for drawer card drafts & active composer dirty state. */
function draftStorage() { try { return win.localStorage || null; } catch (e) { return null; } }
function draftKey(suffix) {
  var orig = (win.location && win.location.origin) ? String(win.location.origin) : 'default';
  return 'frontier_hud_' + suffix + '_v1:' + orig;
}
function readDraftJson(key) {
  var st = draftStorage(), raw;
  if (!st || !st.getItem) return null;
  try { raw = st.getItem(key); return raw ? JSON.parse(raw) : null; } catch (e) { return null; }
}
function writeDraftJson(key, val) {
  var st = draftStorage();
  if (!st) return;
  try {
    if (val === null || val === undefined) { if (st.removeItem) st.removeItem(key); }
    else if (st.setItem) st.setItem(key, JSON.stringify(H.scrub(JSON.parse(JSON.stringify(val)))));
  } catch (e) { /* quota or storage blocked */ }
}
H.loadDrawerDrafts = function () {
  var raw = readDraftJson(draftKey('drawer_drafts')), out = {}, k;
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return out;
  for (k in raw) {
    if (Object.prototype.hasOwnProperty.call(raw, k) && raw[k] && typeof raw[k] === 'object') {
      out[k] = { kind: String(raw[k].kind || 'note'), message: String(raw[k].message || '') };
    }
  }
  return out;
};
H.saveDrawerDrafts = function (drafts) {
  var clean = {}, count = 0, k;
  if (drafts && typeof drafts === 'object') {
    for (k in drafts) {
      if (Object.prototype.hasOwnProperty.call(drafts, k) && drafts[k] && typeof drafts[k] === 'object') {
        clean[k] = { kind: String(drafts[k].kind || 'note'), message: String(drafts[k].message || '') };
        count++;
      }
    }
  }
  writeDraftJson(draftKey('drawer_drafts'), count ? clean : null);
};
H.clearDrawerDraft = function (id) {
  if (!id || !H.drawerState || !H.drawerState.drafts) return;
  if (Object.prototype.hasOwnProperty.call(H.drawerState.drafts, id)) {
    delete H.drawerState.drafts[id];
    H.saveDrawerDrafts(H.drawerState.drafts);
  }
};
H.clearComposerDraft = function () { writeDraftJson(draftKey('composer_draft'), null); };
H.clearComposerAfterSave = function () {
  var p = H.panelEl, msg = p && p.querySelector('[data-a=msg]'), kindEl = p && p.querySelector('[data-a=kind]');
  if (msg) msg.value = '';
  if (kindEl) kindEl.value = 'note';
  H.followPrefill = '';
  H.clearComposerDraft();
};
/* Everything unsaved in the composer as plain data, or null when there is nothing unsaved (also used by hud_parking.js). */
H.composerSnapshot = function () {
  var p = H.panelEl, msgEl = p && p.querySelector('[data-a=msg]'), kindEl = p && p.querySelector('[data-a=kind]');
  var msgVal = msgEl ? String(msgEl.value || '') : '', kindVal = kindEl ? String(kindEl.value || 'note') : 'note';
  var picks = H.activePicks ? H.activePicks() : [], rels = Array.isArray(H.pendingRelated) ? H.pendingRelated.slice() : [];
  var pts = H.allPendingTraces ? H.allPendingTraces() : [], rmTrs = Array.isArray(H.removedTraces) ? H.removedTraces.slice() : [];
  var hasMsg = !!msgVal.replace(/^\s+|\s+$/g, '');
  var dirty = !!(hasMsg || (kindVal && kindVal !== 'note') || picks.length || H.editingId || rels.length || pts.length || rmTrs.length || H.traceCleared);
  if (!dirty) return null;
  return {
    message: msgVal, kind: kindVal, picks: picks, editingId: H.editingId || null,
    pendingRelated: rels, pendingTraces: pts, editTraces: Array.isArray(H.editTraces) ? H.editTraces.slice() : [],
    removedTraces: rmTrs, traceCleared: !!H.traceCleared, followPrefill: H.followPrefill ? String(H.followPrefill) : '',
    panelOpen: !!H.panelOpen
  };
};
H.saveComposerDraft = function () {
  if (H.recordingId || H._restoringDraft) return;
  writeDraftJson(draftKey('composer_draft'), H.composerSnapshot());
};
H.restoreComposerDraft = function () { return H.applyComposerDraft(readDraftJson(draftKey('composer_draft'))); };
H.applyComposerDraft = function (d, statusText) {
  var p = H.panelEl;
  if (!d || typeof d !== 'object' || Array.isArray(d) || !p) return false;
  var card = p.querySelector('[data-a=card]'), kindEl = p.querySelector('[data-a=kind]'), msgEl = p.querySelector('[data-a=msg]');
  H._restoringDraft = true;
  try {
    H.editingId = (typeof d.editingId === 'string' && d.editingId) ? d.editingId : null;
    H.pendingRelated = Array.isArray(d.pendingRelated) ? d.pendingRelated.filter(function (x) { return typeof x === 'string' && x; }) : [];
    H.picks = Array.isArray(d.picks) ? d.picks.map(H.normalizePick).filter(Boolean).slice(0, H.MAX_ELEMENTS) : [];
    H.lastPick = H.picks.length ? H.picks[H.picks.length - 1] : null;
    H.pendingTraces = Array.isArray(d.pendingTraces) ? d.pendingTraces.filter(function (t) { return t && typeof t === 'object' && t.id; }) : [];
    H.finished = H.pendingTraces.length ? H.pendingTraces[H.pendingTraces.length - 1] : null;
    H.editTraces = Array.isArray(d.editTraces) ? d.editTraces.filter(function (t) { return t && typeof t === 'object' && t.recording_id; }) : [];
    H.removedTraces = Array.isArray(d.removedTraces) ? d.removedTraces.filter(function (x) { return typeof x === 'string' && x; }) : [];
    H.traceCleared = !!d.traceCleared;
    H.followPrefill = typeof d.followPrefill === 'string' ? d.followPrefill : '';
    if (kindEl && /^(note|element|idea|error|network)$/.test(String(d.kind || ''))) kindEl.value = String(d.kind);
    if (msgEl && typeof d.message === 'string') msgEl.value = d.message;
    H.panelOpen = true;
    if (card) card.hidden = false;
    if (H.updateUi) H.updateUi(statusText || (H.editingId ? ('Restored draft for ' + H.editingId) : 'Restored unsaved draft'));
  } finally {
    H._restoringDraft = false;
  }
  return true;
};
H.initDrafts = function () {
  if (H.panelEl && H.panelEl.addEventListener) {
    H.panelEl.addEventListener('change', function (e) {
      if (e.target && e.target.getAttribute && e.target.getAttribute('data-a') === 'kind') H.saveComposerDraft();
    });
  }
  H.restoreComposerDraft();
};
