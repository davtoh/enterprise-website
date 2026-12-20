/* Frontier debug HUD: the compact "Attach" menu (OBS-008). Uses `H`, `win`, `doc` from hud_core.js; loads after hud_capture.js.
   The expanded drawer card gets one <details> menu; the Debug Observation dialog has flat Shot picked / Full page buttons (D6, hud_styles.js).
   Dialog, editing (Open): captures upload straight to H.editingId. Dialog, new: shots queue in H.pendingShots and upload after Log creates the id. */
H.pendingShots = []; H.attGen = 0;
H.upShots = {}; H.loggedId = null; /* upShots[id] = [{shot, state: 'uploading'|'error', why}]: shots on their way to the store, or refused by it */
H.BIG_PICK = 1000; /* capture costs about 0.7 ms per node (Chrome, 2026-12-16), so this is close to a second */
var ATT_CSS = '.fh-menu{position:relative;display:inline-block;}.fh-menu>summary{list-style:none;}.fh-menu>summary::-webkit-details-marker{display:none;}' +
  '.fh-menu-list{position:absolute;z-index:2;left:0;top:100%;margin-top:2px;background:#111827;border:1px solid #f59e0b;border-radius:6px;padding:4px;display:flex;flex-direction:column;gap:4px;min-width:140px;}' +
  '.fh-card .fh-menu-list{top:auto;bottom:100%;margin:0 0 2px 0;}.fh-menu-list .fh-btn{text-align:left;}.fh-chip.fh-chip-err{border-color:#ef4444;color:#fca5a5;}';

// attr is 'da' (drawer card) or 'a' (dialog); items are [action, label, title].
H.attachMenuHtml = function (attr, id, items) {
  var h = '<details class="fh-menu" data-attach-menu="' + attr + '"><summary class="fh-btn" title="Attach: pick an element or capture a screenshot">Attach &#9662;</summary><div class="fh-menu-list">', i;
  for (i = 0; i < items.length; i++) {
    h += '<button type="button" class="fh-btn" data-' + attr + '="' + items[i][0] + '"' + (id ? ' data-id="' + H.htmlEsc(id) + '"' : '') + ' title="' + H.htmlEsc(items[i][2]) + '">' + H.htmlEsc(items[i][1]) + '</button>';
  }
  return h + '</div></details>';
};
H.cardAttachMenu = function (id) {
  return H.attachMenuHtml('da', id, [
    ['attach-pick', H.activePicks().length ? 'Attach Pick' : 'Pick element', 'Attach the element you picked, or pick one now'],
    ['capture', 'Capture picked', 'Screenshot the elements attached to ' + id],
    ['capture-full', 'Full page', 'Screenshot the whole visible page'],
    ['attach-trace', 'Trace', 'Attach what you recorded with Record in the dialog']]);
};

function attSay(text, isErr) { if (H.updateUi) H.updateUi(text, isErr); }
// Show an upload's result in an open drawer, else only refresh the counters.
function attRefresh() { if (H.drawerState.open) H.refreshDrawer(true); else H.refreshCounts(); }
function attTiers(results) { return results.map(function (r) { return r.tier; }).join(','); }
// Dialog capture: upload to the observation being edited, or queue until Log creates one. Resolves the status text.
H.dialogCapture = function (full) {
  var editId = H.editingId, gen = H.attGen, item = { id: editId, elements: H.activePicks() }, text;
  var warn = H.captureWarning('dialog ' + (editId || 'new'), full, H.dialogShotCount(), full ? 1 : item.elements.length);
  // Once a Log, Open or Cancel moved the dialog on, its status line belongs to something else.
  function onStep(step, pct, pass) { if (gen === H.attGen && editId === H.editingId) attSay(H.stepText(step, pct, pass, full)); }
  if (warn) { attSay(warn); return Promise.resolve(warn); }
  attSay('Capturing...');
  return H.captureShots(item, full, onStep).then(function (c) {
    if (!c.results.length) { attSay(c.message, true); return c.message; }
    // A Log, Open or Cancel while capturing moved the dialog on: never let these shots land on another observation.
    if (gen !== H.attGen || editId !== H.editingId) { text = 'Discarded capture: the dialog changed while capturing, capture again'; attSay(text, true); return text; }
    if (!editId) {
      H.pendingShots = H.pendingShots.concat(c.results).slice(-10); H.renderPendingShots();
      text = 'Captured ' + c.results.length + ' (tier ' + attTiers(c.results) + '): uploads when you Log';
      attSay(text); return text;
    }
    onStep('upload');
    return H.uploadShots(editId, c.results).then(function (r) {
      var good = r && r.http === 201;
      text = good ? 'Captured ' + r.count + ' for ' + editId + ' (tier ' + r.tier + ')' : 'Capture failed (' + ((r && r.http) || '?') + '): ' + ((r && r.message) || 'error');
      attSay(text, !good);
      if (good) attRefresh();
      H.refreshSavedShots();
      return text;
    });
  });
};
// One chip for a shot that is not stored yet: `attrs` marks the chip, `drop` the x button ('' for no button).
function shotChip(s, attrs, label, title, isErr, drop) {
  return '<span class="fh-chip' + (isErr ? ' fh-chip-err' : '') + '" ' + attrs + ' title="' + H.htmlEsc(title) + '"><span class="fh-chip" style="padding:0 4px;flex-shrink:0">T' + H.htmlEsc(String(s.tier)) + '</span>' +
    (s.png ? '<img alt="" src="' + H.htmlEsc(s.png) + '" style="max-height:32px;max-width:64px;border:1px solid #475569;border-radius:3px">' : '') +
    '<span class="fh-chip-label">' + H.htmlEsc(label) + '</span>' +
    (drop ? '<button type="button" class="fh-btn" style="padding:0 4px;flex-shrink:0" title="Remove this shot" ' + drop + '>x</button>' : '') + '</span>';
}
H.pendingShotChips = function () {
  return H.pendingShots.map(function (s, i) {
    var failed = !s.png && !s.fetch_url; /* with a fetch_url the store still gets to download the image */
    return shotChip(s, 'data-a="pending-shot"', failed ? 'No image: ' + (s.capture_failed || 'unknown') : 'Shot (pending)',
      failed ? 'Capture failed: ' + (s.failures || []).join('; ') + '. Only this note uploads when you Log' : 'Uploads when you Log', failed, 'data-a="att-drop" data-idx="' + i + '"');
  }).join('');
};
H.upShotChips = function (id) {
  return (H.upShots[id] || []).map(function (u, i) {
    var bad = u.state === 'error', text = bad ? 'Upload to ' + id + ' failed ' + u.why : 'Uploading to ' + id + '...';
    return shotChip(u.shot, 'data-da="up-shot" data-state="' + u.state + '"', text, text, bad, bad ? 'data-da="up-drop" data-id="' + H.htmlEsc(id) + '" data-idx="' + i + '"' : '');
  }).join('');
};
H.upShotsBox = function (id) {
  var h = H.upShotChips(id);
  return '<div class="fh-chips" data-da="up-shots"' + (h ? '' : ' hidden') + '>' + h + '</div>';
};
// Redraw only the chips: a full list render would drop the focus of someone typing in the card.
H.renderUpShots = function (id) {
  var box = H.panelEl && H.panelEl.querySelector('[data-obs-id="' + id + '"] [data-da=up-shots]');
  if (box) { box.innerHTML = H.upShotChips(id); box.hidden = !box.innerHTML; }
  H.renderPendingShots();
};
H.onShotState = function (id, shot, state, why) {
  var list = (H.upShots[id] || []).filter(function (u) { return u.shot !== shot; });
  if (state !== 'done') list.push({ shot: shot, state: state, why: why });
  H.upShots[id] = list;
  H.renderUpShots(id);
};

// What was picked and what to know about it, e.g. "Picked: img.banner (inside div.card, already attached)".
H.pickName = function (p) {
  var a = p.attrs || {}, cls = String(a['class'] || '').split(/\s+/).filter(Boolean)[0];
  return a.tag ? a.tag + (a.id ? '#' + a.id : (cls ? '.' + cls : '')) : p.selector;
};
// True when `el` is below `box`, also across shadow roots and same-origin frames.
function pickInside(el, box) {
  while (el) {
    el = el.parentNode || el.host || (el.defaultView && el.defaultView.frameElement);
    if (el && el === box) return true;
  }
  return false;
}
H.pickText = function (pick, attached) {
  var el = pick.element || H.resolve(pick.selector), notes = [], nodes = el && el.querySelectorAll ? el.querySelectorAll('*').length : 0;
  if (attached.some(function (p) { return p.selector === pick.selector; })) notes.push('already attached');
  else {
    if (attached.length >= H.MAX_ELEMENTS) notes.push('not attached: the limit is ' + H.MAX_ELEMENTS + ' elements');
    attached.forEach(function (p) {
      var other = H.resolve(p.selector);
      if (!el || !other) return;
      if (pickInside(el, other)) notes.push('inside ' + H.pickName(p) + ', already attached');
      else if (pickInside(other, el)) notes.push('contains ' + H.pickName(p) + ', already attached');
    });
  }
  if (nodes >= H.BIG_PICK) notes.push('large: ' + nodes + ' nodes, capture may be slow');
  return 'Picked: ' + H.pickName(pick) + (notes.length ? ' (' + notes.join('; ') + ')' : '');
};

// After Log creates an observation, upload the queued shots to its new id.
var attBaseLog = H.logObservation;
H.logObservation = function (kind, message) {
  var creating = !H.editingId, n = H.pendingShots.length, bare = !String(message || '').replace(/\s+/g, '');
  if (creating && n && bare && !H.activePicks().length && !(H.allPendingTraces && H.allPendingTraces().length)) message = '[shots] ' + n + ' screenshot' + (n === 1 ? '' : 's');
  return attBaseLog(kind, message).then(function (res) {
    var shots = H.pendingShots, id = res && res.id, ok = res && res.http >= 200 && res.http < 300;
    if (ok) { H.attGen++; if (creating && id) H.loggedId = id; H.renderSavedShots(); H.renderPendingShots(); }
    if (!creating || !shots.length || !id || !ok) return res;
    H.pendingShots = []; H.renderPendingShots();
    return H.uploadShots(id, shots).then(function (r) {
      var good = r && r.http === 201;
      attSay(good ? 'Saved ' + id + ' with ' + r.count + ' shot' + (r.count === 1 ? '' : 's') : 'Saved ' + id + ', shot upload failed (' + ((r && r.http) || '?') + '): ' + ((r && r.message) || 'error'), !good);
      attRefresh();
      return res;
    });
  });
};
// Shots queued for a new card are parked with it by hud_parking.js, which wraps this.
var attBaseOpen = H.openInComposer;
H.openInComposer = function (entry) {
  attBaseOpen(entry);
  if (!entry || !entry.id) return;
  H.attGen++;
  H.savedShots = { id: entry.id, screenshots: Array.isArray(entry.screenshots) ? entry.screenshots : [] }; H.renderSavedShots(); H.renderPendingShots();
};

// OBS-010: screenshots already stored on the observation being edited, drawn with the drawer's chips (tier badge, thumbnail, x).
H.savedShots = null;
H.renderSavedShots = function () {
  var box = H.panelEl && H.panelEl.querySelector && H.panelEl.querySelector('[data-a=saved-shots]'), s = H.savedShots;
  if (box) box.innerHTML = (s && s.id === H.editingId) ? H.drawerUi.renderShots(s, true) : '';
  H.renderShotAdvice();
};
// Re-read the list from the store (after a capture, a delete or a reload); a failed read keeps what is shown.
H.refreshSavedShots = function () {
  var id = H.editingId;
  H.renderSavedShots();
  if (!id) return Promise.resolve(null);
  return H.getObservation(id).then(function (res) {
    if (!res || res.http !== 200 || res.id !== id || H.editingId !== id) return null;
    H.savedShots = { id: id, screenshots: Array.isArray(res.screenshots) ? res.screenshots : [] }; H.renderSavedShots();
    return H.savedShots;
  }, function () { return null; });
};

// Shots not stored yet get their own chip row, redrawn only when they change (updateUi runs on every recorded event).
// It also shows uploads of the observation being edited, or of the one just logged.
H.renderPendingShots = function () {
  var box = H.panelEl && H.panelEl.querySelector && H.panelEl.querySelector('[data-a=pending-shots]');
  if (box) box.innerHTML = H.pendingShotChips() + H.upShotChips(H.editingId || H.loggedId);
  H.renderShotAdvice();
};
// D5: shots on the dialog's observation (stored, uploading, or queued for a new one).
H.dialogShotCount = function () {
  var id = H.editingId, s = H.savedShots;
  if (!id) return H.pendingShots.length;
  return (s && s.id === id ? s.screenshots.length : 0) + H.uploadingShots(id);
};
H.renderShotAdvice = function () {
  var box = H.panelEl && H.panelEl.querySelector && H.panelEl.querySelector('[data-a=shot-advice]'), text = H.shotAdvice(H.dialogShotCount());
  if (!box) return;
  box.hidden = !text;
  box.innerHTML = text ? H.htmlEsc(text) + ' <button type="button" class="fh-btn" style="padding:0 4px" data-a="shot-link" title="' + (H.editingId ? 'Save ' + H.htmlEsc(H.editingId) : 'Log this observation') +
    ', then open a new one linked to it">' + (H.editingId ? 'Save' : 'Log') + ' and start linked</button>' : '';
};
// One click: Log (or Save) the dialog, then open a follow-up linked to it with the existing Link New flow.
H.logAndLink = function () {
  var p = H.panelEl, kindEl = p.querySelector('[data-a=kind]'), msg = p.querySelector('[data-a=msg]'), editId = H.editingId, parked = H.parkedCount ? H.parkedCount() : 0;
  return H.logObservation(kindEl ? kindEl.value : 'note', msg ? msg.value : '').then(function (res) {
    var id = editId || (res && res.id);
    if (!res || res.http < 200 || res.http >= 300 || !id) return res;
    /* Save brought a parked card back (hud_parking.js): linking now would attach the link to that card, so leave it to Link New. */
    if (parked) attSay('Saved ' + id + ' and restored your parked card: use Link New on ' + id + ' in Observations for the follow-up');
    else H.openFollowUp(id);
    return res;
  }, function () { return null; });
};
var attBaseCancel = H.cancelEdit;
H.cancelEdit = function () { H.attGen++; attBaseCancel(); H.renderSavedShots(); H.renderPendingShots(); };
// Close every open Attach menu except one holding `keep`; returns the first one closed.
function closeMenus(p, keep) {
  var open = p.querySelectorAll('details.fh-menu[open]'), first = null, i;
  for (i = 0; i < open.length; i++) if (!keep || !open[i].contains(keep)) { open[i].open = false; first = first || open[i]; }
  return first;
}
function attWire(p) {
  var style = doc.createElement('style'), chips = p.querySelector && p.querySelector('[data-a=chips]');
  style.textContent = H.scopeCss(ATT_CSS);
  if (p.appendChild) p.appendChild(style);
  if (chips && chips.insertAdjacentHTML) chips.insertAdjacentHTML('afterend', '<div data-a="saved-shots"></div><div class="fh-chips" data-a="pending-shots"></div><div class="fh-muted" data-a="shot-advice" hidden></div>');
  doc.addEventListener('click', function (e) { closeMenus(p, e.target); }, true);
  p.addEventListener('keydown', function (e) {
    var menu = e.key === 'Escape' ? closeMenus(p, null) : null;
    if (menu) { e.stopPropagation(); menu.querySelector('summary').focus(); }
  });
  p.addEventListener('click', function (e) {
    var t = e.target, btn = t && t.closest ? t.closest('[data-a],[data-da]') : null, menu;
    if (!btn || !btn.getAttribute) return;
    menu = btn.closest ? btn.closest('details.fh-menu') : null;
    if (menu && btn.tagName !== 'SUMMARY') menu.open = false;
    var a = btn.getAttribute('data-a');
    if (a === 'att-cap' || a === 'att-full') H.dialogCapture(a === 'att-full');
    else if (a === 'shot-link') H.logAndLink();
    else if (a === 'att-drop') { H.pendingShots.splice(parseInt(btn.getAttribute('data-idx'), 10), 1); H.renderPendingShots(); attSay('Removed pending shot'); }
    else if (btn.getAttribute('data-da') === 'up-drop') {
      var upId = btn.getAttribute('data-id');
      H.upShots[upId].splice(parseInt(btn.getAttribute('data-idx'), 10), 1); H.renderUpShots(upId);
    }
    // The drawer sits inside the panel and handles its own x, so only take clicks from the dialog's row.
    else if (btn.getAttribute('data-da') === 'remove-shot' && btn.closest('[data-a="saved-shots"]')) {
      H.removeShotAction(btn.getAttribute('data-id'), btn.getAttribute('data-n'), function (text, good) { attSay(text, !good); if (good) H.refreshSavedShots(); });
    }
  });
}
var attBaseBuild = H.buildPanel;
H.buildPanel = function () { var p = attBaseBuild(); attWire(p); return p; };
