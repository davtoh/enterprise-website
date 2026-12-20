/* Frontier debug HUD, part 4 of 4: Right-side observation drawer + install. */
var drawerState = { open: false, filter: 'active', sort: 'id_desc', page: 'all', query: '', selectedId: null, items: [], pendingPickObsId: null, drafts: (H.loadDrawerDrafts ? H.loadDrawerDrafts() : {}), confirmDeleteId: null, lastUndo: null };
H.drawerState = drawerState;

function findItem(id) {
  var i;
  for (i = 0; i < drawerState.items.length; i++) if (drawerState.items[i].id === id) return drawerState.items[i];
  return null;
}
function setStatus(drawer, text, html) {
  var st = drawer && drawer.querySelector('[data-a=dstatus]');
  if (!st) return;
  if (html !== undefined) st.innerHTML = html;
  else st.textContent = text;
}
function ok(res) { return !!(res && res.http >= 200 && res.http < 300); }
function failText(res, what) { return what + ' failed (' + ((res && res.http) || '?') + '): ' + ((res && res.message) || 'error'); }
function resetView(d) {
  var sEl = d.querySelector('[data-da=search]');
  drawerState.query = ''; drawerState.page = 'all';
  if (sEl) sEl.value = '';
}
function showRelPreview(d, inp) {
  var box = inp && inp.closest && inp.closest('[data-obs-id]'), out = box && box.querySelector('[data-da=rel-preview]');
  if (!out) return Promise.resolve(null);
  var ids = H.parseIds(inp.value).ids, val = ids[0] || '', tok = (inp.fhTok = (inp.fhTok || 0) + 1);
  if (ids.length !== 1) { out.textContent = ids.length ? 'Enter links ' + ids.join(', ') : ''; return Promise.resolve(null); }
  var local = findItem(val);
  if (local) { out.textContent = val + ' [' + local.status + ']: ' + String(local.message || '').replace(/\s+/g, ' ').slice(0, 80); return Promise.resolve(local); }
  return H.exactPreview(val).then(function (pv) {
    if (inp.fhTok !== tok) return pv; /* a newer keystroke owns the preview: drop this stale lookup */
    out.textContent = pv ? pv.id + ' [' + pv.status + ']: ' + pv.message : val + ' not found';
    return pv;
  });
}
function syncDraft(drawer, card) {
  var id = card && card.getAttribute ? card.getAttribute('data-obs-id') : null, orig = id && findItem(id);
  if (!id || !orig) return;
  var kEl = card.querySelector('[data-da=kind]'), mEl = card.querySelector('[data-da=msg]'), sBtn = card.querySelector('[data-da=save]');
  var k = kEl ? kEl.value : orig.kind, m = mEl ? mEl.value : orig.message;
  var dirty = k !== orig.kind || m !== orig.message;
  H.drawerUi.updateCount(card, m);
  if (dirty) drawerState.drafts[id] = { kind: k, message: m };
  else delete drawerState.drafts[id];
  if (H.saveDrawerDrafts) H.saveDrawerDrafts(drawerState.drafts);
  if (sBtn) { sBtn.textContent = dirty ? 'Save *' : 'Save'; sBtn.className = dirty ? 'fh-btn active' : 'fh-btn'; }
}
H.refreshCounts = function () {
  if (!H.panelEl || !H.panelEl.querySelector('[data-a=qcount]')) {
    return Promise.resolve(null);
  }
  return H.listObservations('active', 200).then(function (res) {
    if (res && res.http >= 200 && res.http < 300) {
      var n = typeof res.count === 'number' ? res.count : (Array.isArray(res.observations) ? res.observations.length : 0);
      H.drawerUi.updateCounts(n);
      return n;
    }
    return null;
  }, function () { return null; });
};
H.refreshDrawer = function (keepStatus) {
  var drawer = H.drawerEl;
  if (!drawer) return Promise.resolve([]);
  return H.listObservations(drawerState.filter, 50).then(function (res) {
    drawerState.items = (res && Array.isArray(res.observations)) ? res.observations : [];
    if (drawerState.filter === 'active') H.drawerUi.updateCounts(drawerState.items.length);
    else H.refreshCounts();
    if (!keepStatus) setStatus(drawer, drawerState.items.length + ' ' + drawerState.filter);
    H.drawerUi.renderList(drawer, drawerState);
    return drawerState.items;
  }, function () {
    setStatus(drawer, 'Failed to load observations');
    return [];
  });
};
H.toggleDrawer = function (forceOpen, keepStatus) {
  if (!H.drawerEl) return;
  drawerState.open = typeof forceOpen === 'boolean' ? forceOpen : !drawerState.open;
  H.drawerEl.hidden = !drawerState.open;
  if (drawerState.open) H.refreshDrawer(keepStatus);
};
H.onSaved = function (res) {
  if (res && res.id) { if (H.clearDrawerDraft) H.clearDrawerDraft(res.id); else delete drawerState.drafts[res.id]; }
  if (drawerState.open) H.refreshDrawer();
  else H.refreshCounts();
};
// Resolves {good, text}: add picks to a stored observation; the text names them and says when the store refused.
H.attachPicks = function (id, picks) {
  var had = H.drawerUi.elementsFor(findItem(id)), said = picks.map(function (p) { return H.pickText(p, had); }).join('; ');
  return H.patchObservation(id, { elements: H.drawerUi.mergeElements(had, picks) }).then(null, function (e) {
    return { http: 0, message: (e && e.message) || 'network' };
  }).then(function (res) {
    return ok(res) ? { good: true, text: 'Updated ' + id + '. ' + said } : { good: false, text: failText(res, 'Attach to ' + id) };
  });
};
H.onPicked = function (pick) {
  if (!drawerState.pendingPickObsId || !pick) return false;
  var obsId = drawerState.pendingPickObsId;
  drawerState.pendingPickObsId = null;
  H.attachPicks(obsId, [pick]).then(function (r) {
    H.updateUi(r.text, !r.good);
    setStatus(H.drawerEl, r.text);
    H.toggleDrawer(true, true);
  });
  return true;
};
H.buildDrawer = function () {
  if (!H.panelEl) return null;
  var d = doc.createElement('div');
  d.className = 'fh-drawer';
  d.hidden = true;
  d.innerHTML = '<div class="fh-row"><strong style="color:#fbbf24;font-size:13px">Registered Observations</strong>' +
    '<div class="fh-bar"><select class="fh-select" data-da="filter" style="width:auto;padding:3px 6px"><option value="active">Active</option><option value="open">Open</option><option value="triaged">Triaged</option><option value="in_progress">In Progress</option><option value="resolved">Resolved</option><option value="confirmed">Confirmed</option><option value="dismissed">Dismissed</option><option value="all">All</option></select>' +
    '<button type="button" class="fh-btn" data-da="export" title="Download all observations as a JSON file">Export</button><button type="button" class="fh-btn" data-da="import" title="Add observations from an exported JSON file">Import</button>' +
    '<input type="file" data-da="import-file" accept="application/json,.json" hidden>' +
    '<button type="button" class="fh-btn" data-da="refresh" title="Load the list again">Refresh</button><button type="button" class="fh-btn" data-da="close" title="Close this panel">Close</button></div></div>' +
    '<div class="fh-row"><input type="search" class="fh-input" data-da="search" placeholder="Search ID, message, selector..." style="min-height:0;min-width:0;width:auto;flex:1;padding:4px 6px"><select class="fh-select fh-page-select" data-da="page" title="Filter by page"><option value="all">All pages</option></select><button type="button" class="fh-btn" data-da="sort" title="Toggle sort order">Sort: ID ↓</button></div>' +
    '<div class="fh-status" data-da="dstatus" data-a="dstatus"></div><div class="fh-list" data-a="list"></div>';
  d.addEventListener('change', function (e) {
    var da = e.target && e.target.getAttribute ? e.target.getAttribute('data-da') : null;
    if (da === 'filter') { drawerState.filter = e.target.value; H.refreshDrawer(); }
    else if (da === 'page') { drawerState.page = e.target.value || 'all'; H.drawerUi.renderList(d, drawerState); }
    else if (da === 'kind') syncDraft(d, e.target.closest ? e.target.closest('[data-obs-id]') : null);
    else if (da === 'import-file') handleImportFile(d, e.target);
  });
  d.addEventListener('input', function (e) {
    var da = e.target && e.target.getAttribute ? e.target.getAttribute('data-da') : null;
    if (da === 'msg') syncDraft(d, e.target.closest ? e.target.closest('[data-obs-id]') : null);
    else if (da === 'rel-input') showRelPreview(d, e.target);
    else if (da === 'search') { drawerState.query = String(e.target.value || ''); H.drawerUi.renderList(d, drawerState); }
  });
  d.addEventListener('click', function (e) {
    var btn = e.target && e.target.closest ? e.target.closest('[data-da]') : e.target;
    var act = btn && btn.getAttribute ? btn.getAttribute('data-da') : null;
    var id = btn && btn.getAttribute ? btn.getAttribute('data-id') : null;
    if (act) handleDrawerAction(d, act, id, btn);
  });
  H.panelEl.appendChild(d);
  H.drawerEl = d;
  return d;
};

H.buildPanel();
H.buildDrawer();
if (H.initDrafts) H.initDrafts();
H.refreshCounts();
win.__FRONTIER_HUD__ = H;
