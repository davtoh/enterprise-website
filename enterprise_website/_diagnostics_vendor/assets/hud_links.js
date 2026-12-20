/* Frontier debug HUD: link observations to each other (OBS-012). The drawer card and the dialog (new cards) share one parser and one field:
   several IDs at once, Enter or choosing a suggestion links right away, and the Link button stays. Loads after hud_attach.js, before
   hud_parking.js; uses setStatus, failText and ok from hud_drawer.js (shared bundle scope). ES5. */
H.MAX_RELATED = 30; /* same limit as observation_fields.MAX_RELATED: the store drops what is over it without saying so */

// "obs-1, OBS-2;foo" -> {ids: ['OBS-1', 'OBS-2'], bad: ['foo']}. IDs are upper case and unique.
H.parseIds = function (text) {
  var out = { ids: [], bad: [] };
  String(text || '').split(/[\s,;]+/).forEach(function (raw) {
    var id = raw.toUpperCase(), good = /^OBS-\d+$/.test(id), list = good ? out.ids : out.bad;
    if (raw && list.indexOf(good ? id : raw) < 0) list.push(good ? id : raw);
  });
  return out;
};
// What linking `text` to a card that already has `have` would do: {links, added, bad, notes}. notes name every ID that was left out.
H.planLinks = function (text, have, selfId) {
  var p = H.parseIds(text), links = have.slice(), added = [], dup = [], over = [], notes = [];
  p.ids.forEach(function (id) {
    if (id === String(selfId || '').toUpperCase()) notes.push('Cannot link observation to itself');
    else if (links.indexOf(id) >= 0) dup.push(id);
    else if (links.length >= H.MAX_RELATED) over.push(id);
    else { links.push(id); added.push(id); }
  });
  if (dup.length) notes.push(dup.join(', ') + (dup.length > 1 ? ' are' : ' is') + ' already linked' + (selfId ? ' to ' + selfId : ''));
  if (over.length) notes.push('Over the limit of ' + H.MAX_RELATED + ' links: ' + over.join(', '));
  if (p.bad.length) notes.push('Not a valid ID: ' + p.bad.join(', ') + ' (use OBS-001)');
  if (!p.ids.length && !p.bad.length) notes.push('Enter a valid ID like OBS-001');
  return { links: links, added: added, bad: p.bad, notes: notes };
};
function linkSays(done, notes) { return (done ? [done] : []).concat(notes).join('. '); }

// Suggestions, newest first, without the IDs in `skip`.
H.linkOptions = function (items, skip) {
  var seen = {}, opts = [], cands = Array.isArray(items) ? items.slice() : [], i, id, sum;
  skip.forEach(function (s) { seen[String(s || '').toUpperCase()] = 1; });
  cands.sort(function (a, b) { return H.drawerUi.obsNum(b.id) - H.drawerUi.obsNum(a.id); });
  for (i = 0; i < cands.length && opts.length < 25; i++) {
    id = String((cands[i] && cands[i].id) || '').toUpperCase();
    if (!id || seen[id]) continue;
    seen[id] = 1;
    sum = String(cands[i].message || '').replace(/\s+/g, ' ').slice(0, 60);
    opts.push('<option value="' + H.htmlEsc(id) + '">' + H.htmlEsc(id + (sum ? ': ' + sum : '')) + '</option>');
  }
  return opts.join('');
};
// attr is 'da' (drawer card) or 'a' (dialog).
H.linkFieldHtml = function (attr, id, listId, options) {
  var d = ' data-' + attr + '="', tip = 'Link to other observations: type one or more IDs (OBS-001, OBS-002) and press Enter, or choose a suggestion';
  return '<div class="fh-row"' + d + 'rel-row"><input type="text" class="fh-input"' + d + 'rel-input" list="' + H.htmlEsc(listId) + '" aria-label="Link observations" title="' + tip + '" placeholder="Link OBS-001, OBS-002..." style="min-height:0;min-width:0;width:auto;flex:1;padding:4px 6px">' +
    '<datalist id="' + H.htmlEsc(listId) + '"' + d + 'rel-datalist">' + options + '</datalist>' +
    '<button type="button" class="fh-btn"' + d + 'link-rel"' + (id ? ' data-id="' + H.htmlEsc(id) + '"' : '') + ' title="Link the IDs typed here (same as Enter)">Link</button></div>';
};

// Drawer: link what is typed in the card's field. Valid IDs are stored, the rest stays in the field and is named.
var linking = {};
H.linkFromCard = function (d, card, item) {
  var inp = card.querySelector('[data-da=rel-input]'), text = (inp && inp.value) || '', plan, focused;
  if (linking[item.id]) { setStatus(d, 'Still linking: try again in a moment'); return Promise.resolve(null); }
  plan = H.planLinks(text, Array.isArray(item.related_ids) ? item.related_ids : [], item.id);
  if (!plan.added.length) { setStatus(d, linkSays('', plan.notes)); return Promise.resolve(null); }
  focused = doc.activeElement === inp;
  linking[item.id] = true;
  return H.patchObservation(item.id, { related_ids: plan.links }).then(null, function (e) {
    return { http: 0, message: (e && e.message) || 'network' };
  }).then(function (res) {
    delete linking[item.id];
    if (!ok(res)) { setStatus(d, failText(res, 'Link')); return null; }
    setStatus(d, linkSays('Linked ' + plan.added.join(', ') + ' to ' + item.id, plan.notes));
    return H.refreshDrawer(true).then(function () { /* the list was redrawn: put the field back as the user would expect it */
      var now = d.querySelector('[data-obs-id="' + item.id + '"] [data-da=rel-input]');
      if (!now) return;
      now.value = plan.bad.join(', ');
      if (focused && now.focus) now.focus();
    });
  });
};

// Dialog: the links are kept with the card and sent when it is logged. Returns the plan, or null when the field is empty.
function dialogField(name) { return H.panelEl && H.panelEl.querySelector && H.panelEl.querySelector('[data-a=' + name + ']'); }
H.linkFromDialog = function () {
  var inp = dialogField('rel-input'), plan = H.planLinks(inp && inp.value, H.pendingRelated, '');
  H.pendingRelated = plan.links;
  if (inp) inp.value = plan.bad.join(', ');
  H.updateUi(linkSays(plan.added.length ? 'Linked to ' + plan.added.join(', ') : '', plan.notes), !plan.added.length || !!plan.bad.length);
  return plan;
};
// IDs typed but not linked yet go with the card; one that is not valid stops the save instead of being lost.
var linkBaseLog = H.logObservation;
H.logObservation = function (kind, message) {
  var inp = dialogField('rel-input'), plan;
  if (H.editingId || !inp || !String(inp.value || '').replace(/[\s,;]+/g, '')) return linkBaseLog(kind, message);
  plan = H.linkFromDialog();
  if (!plan.bad.length) return linkBaseLog(kind, message);
  H.updateUi('Not saved. ' + linkSays('', plan.notes), true);
  return Promise.resolve({ http: 0, error: 'bad_link', message: 'Not a valid ID: ' + plan.bad.join(', ') });
};
function fillDialogSuggestions() {
  return H.listObservations('active', 50).then(function (res) {
    var list = dialogField('rel-datalist');
    if (list && ok(res)) list.innerHTML = H.linkOptions(res.observations, H.pendingRelated);
  }, function () { /* no suggestions: typing an ID still works */ });
}

// Choosing a suggestion replaces the whole value in one go: no inputType, or insertReplacementText. Typing the same ID does not count.
function choseSuggestion(e) {
  var list = e.target.parentNode && e.target.parentNode.querySelector && e.target.parentNode.querySelector('datalist'), i;
  if (!list || !list.options || (e.inputType && e.inputType !== 'insertReplacementText')) return false;
  for (i = 0; i < list.options.length; i++) if (list.options[i].value === e.target.value) return true;
  return false;
}
// The drawer sits inside the panel, so these listeners serve both fields.
function wireLinks(p) {
  var chips = p.querySelector && p.querySelector('[data-a=chips]'), baseUi = H.updateUi;
  if (chips && chips.insertAdjacentHTML) chips.insertAdjacentHTML('afterend', H.linkFieldHtml('a', '', 'fh-rel-list-dialog', ''));
  H.updateUi = function (text, isErr) {
    var row = dialogField('rel-row');
    baseUi(text, isErr);
    if (row) row.hidden = !!H.editingId; /* a stored card is linked from its drawer card */
  };
  function submit(inp) {
    var card, item;
    if (inp.getAttribute('data-a') === 'rel-input') { H.linkFromDialog(); return; }
    card = inp.closest('[data-obs-id]'); item = card && findItem(card.getAttribute('data-obs-id'));
    if (item) H.linkFromCard(H.drawerEl, card, item);
  }
  function isField(t) { return !!(t && t.getAttribute && (t.getAttribute('data-a') === 'rel-input' || t.getAttribute('data-da') === 'rel-input')); }
  p.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' || e.isComposing || !isField(e.target)) return;
    e.preventDefault();
    submit(e.target);
  });
  p.addEventListener('input', function (e) { if (isField(e.target) && choseSuggestion(e)) submit(e.target); });
  p.addEventListener('focusin', function (e) { if (isField(e.target) && e.target.getAttribute('data-a')) fillDialogSuggestions(); });
  p.addEventListener('click', function (e) {
    if (e.target && e.target.getAttribute && e.target.getAttribute('data-a') === 'link-rel') H.linkFromDialog();
  });
}
var linkBaseBuild = H.buildPanel;
H.buildPanel = function () { var p = linkBaseBuild(); wireLinks(p); return p; };
