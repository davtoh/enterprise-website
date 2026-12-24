/* Frontier debug HUD: never lose an unsaved card (OBS-010, OBS-011). Loads after hud_attach.js and wraps Open, Save/Log and Cancel.
   Open parks whatever is unsaved in the dialog (a new card, or changes to another observation); Save or Cancel brings the newest one back.
   Parked cards survive a reload, except their queued screenshots: image data does not fit localStorage, so the restore says how many are gone. */
var parked = [], cardBase = null, saving = false;

function cardKey() {
  var s = H.composerSnapshot();
  if (s) s.panelOpen = false;
  return JSON.stringify(s);
}
function cardUnsaved(s) {
  if (!s) return false;
  if (s.editingId) return cardKey() !== cardBase; /* cardBase is null after a reload or a restore: assume unsaved changes */
  return !!(s.message.replace(/\s+/g, '') || s.picks.length || s.pendingRelated.length || s.pendingTraces.length || H.pendingShots.length);
}
function parkName(c) { return c.editingId ? 'your unsaved changes to ' + c.editingId : 'your unsaved card'; }
function storeParked() {
  writeDraftJson(draftKey('parked_cards'), parked.length ? parked.map(function (c) {
    return { card: c.card, lostShots: c.lostShots + c.shots.length };
  }) : null);
}
function loadParked() {
  var raw = readDraftJson(draftKey('parked_cards'));
  parked = (Array.isArray(raw) ? raw : []).filter(function (c) { return c && c.card && typeof c.card === 'object'; }).map(function (c) {
    return { card: c.card, shots: [], lostShots: Number(c.lostShots) || 0 };
  });
}
function parkCard() {
  var s = H.composerSnapshot();
  if (!s && H.pendingShots.length) s = { message: '', kind: 'note', picks: [], pendingRelated: [], pendingTraces: [] };
  if (!cardUnsaved(s)) return null;
  parked.push({ card: s, shots: H.pendingShots, lostShots: 0 });
  H.pendingShots = []; H.renderPendingShots();
  storeParked();
  return s;
}
// Put parked card `idx` back in the dialog. The composer draft is written before the parked copy goes, so a crash in between loses nothing.
function unpark(idx, prefix) {
  var c = parked[idx], n = c.lostShots;
  H.applyComposerDraft(c.card, prefix + 'Restored ' + parkName(c.card) + (n ? ' (' + n + ' screenshot' + (n === 1 ? '' : 's') + ' lost in the reload: capture again)' : ''));
  H.pendingShots = c.shots; H.renderPendingShots();
  cardBase = null;
  H.saveComposerDraft();
  parked.splice(idx, 1); storeParked();
  H.refreshSavedShots();
}
// Open or Cancel during a save would be wiped when the save lands and blanks the dialog.
function blockedBySave() {
  if (!saving) return false;
  H.updateUi('Still saving: try again in a moment', true); setStatus(H.drawerEl, 'Still saving: try again in a moment');
  return true;
}

var parkBaseOpen = H.openInComposer;
H.openInComposer = function (entry) {
  var i, was;
  if (!entry || !entry.id || blockedBySave()) return;
  if (entry.id === H.editingId && cardUnsaved(H.composerSnapshot())) {
    H.toggleDrawer(false); H.applyComposerDraft(H.composerSnapshot(), 'Already editing ' + entry.id + ': kept your unsaved changes');
    return;
  }
  was = parkCard();
  for (i = 0; i < parked.length; i++) {
    if (parked[i].card.editingId === entry.id) { H.attGen++; H.toggleDrawer(false); unpark(i, ''); return; }
  }
  parkBaseOpen(entry);
  cardBase = cardKey();
  if (was) H.updateUi('Editing ' + entry.id + ' (parked ' + parkName(was) + ': Save or Cancel brings it back)');
};
var parkBaseCancel = H.cancelEdit;
H.cancelEdit = function () {
  if (blockedBySave()) return;
  parkBaseCancel();
  if (parked.length) unpark(parked.length - 1, 'Edit cancelled. ');
};
H.parkedCount = function () { return parked.length; };
var parkBaseLog = H.logObservation;
H.logObservation = function (kind, message) {
  var editId = H.editingId;
  saving = true;
  return parkBaseLog(kind, message).then(function (res) {
    saving = false;
    if (parked.length && res && res.http >= 200 && res.http < 300) unpark(parked.length - 1, 'Saved ' + (editId || res.id || 'observation') + '. ');
    return res;
  }, function (err) { saving = false; throw err; });
};
var parkBaseInit = H.initDrafts;
H.initDrafts = function () {
  loadParked();
  parkBaseInit();
  if (H.editingId) H.refreshSavedShots();
  if (!parked.length) return;
  if (!H.composerSnapshot()) unpark(parked.length - 1, '');
  else H.updateUi('Restored ' + (H.editingId ? 'draft for ' + H.editingId : 'unsaved draft') + ' (still parked: ' + parkName(parked[parked.length - 1].card) + ')');
};
