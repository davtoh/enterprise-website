/* Frontier debug HUD drawer renderer helper. ES5, no dependencies. */
H.drawerUi = {
  elementsFor: function (it) {
    if (it && Array.isArray(it.elements) && it.elements.length) return it.elements;
    if (it && it.selector) return [{ selector: it.selector, rect: it.rect || null, attrs: it.attrs || {} }];
    return [];
  },
  mergeElements: function (existing, incoming) {
    var out = [], seen = {}, i, item;
    function add(raw) {
      var clean = H.normalizePick ? H.normalizePick(raw) : (raw && raw.selector ? { selector: raw.selector, rect: raw.rect || null, attrs: raw.attrs || {} } : null);
      if (!clean || seen[clean.selector] || out.length >= (H.MAX_ELEMENTS || 20)) return;
      seen[clean.selector] = 1;
      out.push(clean);
    }
    for (i = 0; i < (existing || []).length; i++) add(existing[i]);
    for (i = 0; i < (incoming || []).length; i++) add(incoming[i]);
    return out;
  },
  updateCounts: function (n) {
    if (!H.panelEl) return;
    var txt = typeof n === 'number' ? '(' + n + ')' : '';
    var c = H.panelEl.querySelector('[data-a=qcount]');
    if (c) c.textContent = txt;
  },
  obsNum: function (id) {
    var m = String(id || '').match(/(\d+)$/);
    return m ? parseInt(m[1], 10) : 0;
  },
  sortLabel: function (mode) {
    if (mode === 'id_asc') return 'Sort: ID ↑';
    if (mode === 'recent') return 'Sort: Recent';
    return 'Sort: ID ↓';
  },
  /* Hash-router apps (path '/' or empty) group by hash; any other path keeps path+hash so /a#x and /b#x never collide. */
  pageKey: function (it) {
    var pp = String((it && it.page_path) || '/'), i = pp.indexOf('#'), path = i >= 0 ? pp.slice(0, i) : pp;
    return (i >= 0 && (path === '' || path === '/')) ? pp.slice(i) : pp;
  },
  countText: function (msg) {
    var n = String(msg || '').replace(/^\s+|\s+$/g, '').length, max = H.MAX_MESSAGE;
    return n + '/' + max + (n > max ? ' (too long: cannot save)' : '');
  },
  updateCount: function (card, msg) {
    var out = card && card.querySelector && card.querySelector('[data-da=msg-count]'), over = H.drawerUi.countText(msg).indexOf('too long') >= 0;
    if (!out) return;
    out.textContent = H.drawerUi.countText(msg);
    out.style.color = over ? '#fca5a5' : '#9ca3af';
    out.setAttribute('data-over', over ? 'true' : 'false');
  },
  pageOptionLabel: function (key) {
    var s = String(key || '');
    return s.length > 28 ? s.slice(0, 27) + '\u2026' : s;
  },
  pageOptions: function (state) {
    var seen = {}, keys = [], h = '<option value="all">All pages</option>', i, k;
    (state.items || []).forEach(function (it) { k = H.drawerUi.pageKey(it); if (!seen[k]) { seen[k] = 1; keys.push(k); } });
    keys.sort();
    if (state.page && state.page !== 'all' && !seen[state.page]) keys.push(state.page);
    for (i = 0; i < keys.length; i++) h += '<option value="' + H.htmlEsc(keys[i]) + '" title="' + H.htmlEsc(keys[i]) + '"' + (state.page === keys[i] ? ' selected' : '') + '>' + H.htmlEsc(H.drawerUi.pageOptionLabel(keys[i])) + '</option>';
    return h;
  },
  focusCard: function (drawer, id) {
    var cards = drawer.querySelectorAll('[data-obs-id]'), i, card = null;
    for (i = 0; i < cards.length; i++) if (cards[i].getAttribute('data-obs-id') === id) card = cards[i];
    if (!card) return false;
    card.setAttribute('data-highlight', 'true');
    card.style.outline = '2px solid #f59e0b';
    if (card.scrollIntoView) card.scrollIntoView({ block: 'center' });
    if (card.setAttribute) card.setAttribute('tabindex', '-1');
    if (card.focus) card.focus();
    return true;
  },
  visibleItems: function (state) {
    var items = Array.isArray(state.items) ? state.items.slice() : [];
    if (state.page && state.page !== 'all') items = items.filter(function (it) { return H.drawerUi.pageKey(it) === state.page; });
    var q = String(state.query || '').replace(/^\s+|\s+$/g, '').toLowerCase();
    if (q) {
      items = items.filter(function (it) {
        var els = H.drawerUi.elementsFor(it), i;
        if (String(it.id || '').toLowerCase().indexOf(q) >= 0) return true;
        if (String(it.message || '').toLowerCase().indexOf(q) >= 0) return true;
        if (String(it.selector || '').toLowerCase().indexOf(q) >= 0) return true;
        if (String(it.page_path || '').toLowerCase().indexOf(q) >= 0) return true;
        for (i = 0; i < els.length; i++) {
          if (String(els[i].selector || '').toLowerCase().indexOf(q) >= 0) return true;
        }
        return false;
      });
    }
    var mode = state.sort || 'id_desc';
    items.sort(function (a, b) {
      if (mode === 'id_asc') return H.drawerUi.obsNum(a.id) - H.drawerUi.obsNum(b.id);
      if (mode === 'recent') {
        var cmp = String(b.last_seen || '').localeCompare(String(a.last_seen || ''));
        return cmp !== 0 ? cmp : (H.drawerUi.obsNum(b.id) - H.drawerUi.obsNum(a.id));
      }
      return H.drawerUi.obsNum(b.id) - H.drawerUi.obsNum(a.id);
    });
    return items;
  },
  renderElements: function (it, open) {
    var els = H.drawerUi.elementsFor(it), i, h = '';
    if (!els.length) return '<div class="fh-muted">Target: No element</div>';
    h += '<div class="fh-chips">';
    for (i = 0; i < els.length; i++) {
      h += '<span class="fh-chip" title="' + H.htmlEsc(els[i].selector) + '"><span class="fh-chip-label">' + H.htmlEsc(els[i].selector) + '</span>';
      if (open) h += '<button type="button" class="fh-btn" style="padding:0 4px;flex-shrink:0" data-da="remove-el" data-id="' + H.htmlEsc(it.id) + '" data-idx="' + i + '" title="Remove this element from ' + H.htmlEsc(it.id) + '">x</button>';
      h += '</span>';
    }
    return h + '</div>';
  },
  /* A stored capture reason in plain words; the code stays in parentheses for whoever debugs the capture. */
  plainFailure: function (raw) {
    var code = String(raw || 'unknown').replace(/^attempt1: /, '').replace(/^(tier[1-5]|error): /, ''), i, known = [
      [/svg_decode_failed/, 'the browser could not draw the copied page content'],
      [/empty_png/, 'the picture was too large for the browser to save'],
      [/serialize_empty/, 'the page has too many elements to copy'],
      [/forbidden_target/, 'the image is on a private or local address, which the store does not download from'],
      [/fetch_failed/, 'the store could not download the image'],
      [/cors|taint|SecurityError/i, 'an image from another site does not allow copying'],
      [/raster_failed/, 'an image, video or canvas could not be drawn'],
      [/no_src/, 'the image has no address to load']];
    for (i = 0; i < known.length; i++) if (known[i][0].test(code)) return known[i][1] + ' (' + code + ')';
    return code === 'unknown' ? 'the reason was not recorded' : code;
  },
  /* OBS-018: how a shot was made, and what went wrong. Entries without a tier prefix are parts missing from a stored picture. */
  shotHelp: function (s) {
    var tiers = { 1: 'drawn directly from the page', 2: 'drawn after loading images from other sites again, with their permission',
      3: 'the image was downloaded by the observation store', 4: 'photographed by the browser itself' };
    var fails = Array.isArray(s.failures) ? s.failures : [], lost;
    if (!s.path) return 'Shot ' + s.n + ', tier ' + s.tier + ': no image was saved, only this note. Reason: ' + H.drawerUi.plainFailure(s.capture_failed || fails[fails.length - 1]);
    lost = fails.filter(function (f) { return /^(tainted|raster_failed) /.test(f); }).map(H.drawerUi.plainFailure);
    return 'Shot ' + s.n + ', tier ' + s.tier + ': ' + (tiers[s.tier] || 'unknown method') + (lost.length ? '. Missing in the picture: ' + lost.join('; ') : '') + '. File: ' + s.path;
  },
  /* OBS-007: one chip per shot (tier badge, thumbnail when captured in this tab, x to delete when the card is open). */
  renderShots: function (it, open) {
    var shots = Array.isArray(it && it.screenshots) ? it.screenshots : [], thumbs = (H.capThumbs && H.capThumbs[it.id]) || {}, i, s, n, help, h = '';
    if (!shots.length) return '';
    h += '<div class="fh-chips" data-da="shots">';
    for (i = 0; i < shots.length; i++) {
      s = shots[i]; n = H.htmlEsc(String(s.n)); help = H.htmlEsc(H.drawerUi.shotHelp(s));
      h += '<span class="fh-chip" data-da="shot-chip" data-n="' + n + '" title="' + help + '">' +
        '<span class="fh-chip" data-da="shot-tier" tabindex="0" role="note" aria-label="' + help + '" style="padding:0 4px;flex-shrink:0">T' + H.htmlEsc(String(s.tier)) + '</span>' +
        (thumbs[s.n] ? '<img data-da="shot-thumb" alt="Shot ' + n + '" src="' + H.htmlEsc(thumbs[s.n]) + '" style="max-height:32px;max-width:64px;border:1px solid #475569;border-radius:3px">' : '') +
        '<span class="fh-chip-label">Shot ' + n + (s.path ? '' : ' (no image)') + '</span>' +
        (open ? '<button type="button" class="fh-btn" style="padding:0 4px;flex-shrink:0" data-da="remove-shot" data-id="' + H.htmlEsc(it.id) + '" data-n="' + n + '" title="Delete shot ' + n + '">x</button>' : '') + '</span><span class="fh-shot-help" data-da="shot-help" aria-hidden="true">' + help + '</span>';
    }
    return h + '</div>';
  },
  renderTrace: function (it, open) {
    var rid = it && it.recording_id, w = it && it.window, trs = (it && Array.isArray(it.traces)) ? it.traces : [], j, th = '', t;
    if (trs.length > 1 || (trs.length === 1 && open)) {
      for (j = 0; j < trs.length; j++) {
        t = trs[j];
        th += '<span class="fh-chip" data-da="trace-chip" title="' + H.htmlEsc(t.recording_id + ' (' + t.count + ' events)') + '"><span class="fh-chip-label">Trace: ' + H.htmlEsc(t.recording_id) + ' (' + t.count + ')</span>' +
          (open ? '<button type="button" class="fh-btn" style="padding:0 4px;flex-shrink:0" data-da="remove-trace" data-id="' + H.htmlEsc(it.id) + '" data-rid="' + H.htmlEsc(t.recording_id) + '" title="Remove this trace from ' + H.htmlEsc(it.id) + '">x</button>' : '') + '</span>';
      }
      return '<div class="fh-chips">' + th + '</div>';
    }
    var tl = (it && Array.isArray(it.timeline)) ? it.timeline : [];
    var cnt = (it && typeof it.trace_count === 'number') ? it.trace_count : tl.length;
    if (!rid && !w && !cnt) return '';
    var label = rid || 'trace';
    var rm = (open && rid) ? '<button type="button" class="fh-btn" style="padding:0 4px;flex-shrink:0" data-da="remove-trace" data-id="' + H.htmlEsc(it.id) + '" data-rid="' + H.htmlEsc(rid) + '" title="Remove this trace from ' + H.htmlEsc(it.id) + '">x</button>' : '';
    return '<div class="fh-chips"><span class="fh-chip" data-da="trace-chip" title="' +
      H.htmlEsc(label + ' (' + cnt + ' events)') + '"><span class="fh-chip-label">Trace: ' + H.htmlEsc(label) + ' (' + cnt + ')</span>' + rm + '</span></div>';
  },
  renderRelated: function (it, open, allItems) {
    var rels = (it && Array.isArray(it.related_ids)) ? it.related_ids : [], i, h = '';
    if (rels.length) {
      h += '<div class="fh-chips">';
      for (i = 0; i < rels.length; i++) {
        h += '<span class="fh-chip fh-chip-link" data-da="jump-rel" data-id="' + H.htmlEsc(rels[i]) + '" title="Go to ' + H.htmlEsc(rels[i]) + '">' + H.htmlEsc(rels[i]);
        if (open) h += ' <button type="button" class="fh-btn" style="padding:0 4px;flex-shrink:0" data-da="unlink-rel" data-id="' + H.htmlEsc(it.id) + '" data-rel="' + H.htmlEsc(rels[i]) + '" title="Remove the link to ' + H.htmlEsc(rels[i]) + '">x</button>';
        h += '</span>';
      }
      h += '</div>';
    }
    if (open) {
      var listId = 'fh-rel-list-' + String(it.id || '').replace(/[^a-zA-Z0-9_-]/g, '');
      h += H.linkFieldHtml('da', it.id, listId, H.linkOptions(allItems, [it.id].concat(rels))) +
        '<div class="fh-muted" data-da="rel-preview"></div>';
    }
    return h;
  },
  hasPriorResolution: function (it) {
    return !!(it && (it.resolution || it.linked_commit || it.resolved_plan || it.linked_plan || it.resolved_milestone || it.base_commit || it.confirmed_at));
  },
  renderProvenance: function (it) {
    var badges = [], plan = it && (it.resolved_plan || it.linked_plan);
    if (plan) badges.push('<span class="fh-chip" data-da="prov-plan">plan: ' + H.htmlEsc(plan) + '</span>');
    if (it && it.resolved_milestone) badges.push('<span class="fh-chip" data-da="prov-milestone">milestone: ' + H.htmlEsc(it.resolved_milestone) + '</span>');
    if (it && it.linked_commit) badges.push('<span class="fh-chip" data-da="prov-commit">commit: ' + H.htmlEsc(it.linked_commit) + '</span>');
    else if (it && it.base_commit) badges.push('<span class="fh-chip" data-da="prov-base-commit">base: ' + H.htmlEsc(it.base_commit) + '</span>');
    return badges.length ? '<div class="fh-chips" data-da="provenance">' + badges.join('') + '</div>' : '';
  },
  renderFollowUps: function (it, open) {
    var h = '', fups = (it && Array.isArray(it.followups)) ? it.followups : [], i, f, idEsc = H.htmlEsc(it.id);
    var hasPrior = H.drawerUi.hasPriorResolution(it), isResolved = it.status === 'resolved' || it.status === 'confirmed';
    if (it.original_message && (it.original_message !== it.message || fups.length || hasPrior)) h += '<div class="fh-muted" data-da="original-message"><strong>Original:</strong> ' + H.htmlEsc(it.original_message) + '</div>';
    if (fups.length) {
      h += '<div data-da="followups">' + fups.map(function (fu) {
        f = fu || {};
        return '<div class="fh-muted" data-da="followup-item">Follow-up' + (f.author ? ' (' + H.htmlEsc(f.author) + ')' : '') + ': ' + H.htmlEsc(f.note || '') + '</div>';
      }).join('') + '</div>';
    }
    if (open && (hasPrior || isResolved)) {
      h += '<textarea class="fh-input" data-da="followup-note" placeholder="Follow-up note (preserves original description)" style="min-height:42px;margin-top:4px"></textarea>' +
        '<div class="fh-row" data-da="followup-actions">' + (isResolved
          ? '<button type="button" class="fh-btn" data-da="reopen-followup" data-id="' + idEsc + '" title="Reopen while keeping the original description and attaching this follow-up">Reopen with Follow-Up</button>'
          : '<button type="button" class="fh-btn" data-da="add-followup" data-id="' + idEsc + '" title="Append a structured follow-up note without overwriting the original description">Add Follow-Up</button>') + '</div>';
    }
    return h;
  },
  renderResolution: function (it) {
    if (!it) return '';
    var hasPrior = H.drawerUi.hasPriorResolution(it), prov = H.drawerUi.renderProvenance(it);
    if (it.status !== 'resolved' && it.status !== 'confirmed') {
      if (!hasPrior) return '';
      return '<div class="fh-muted" data-da="prior-resolution">Previous resolution: ' + H.htmlEsc(it.resolution || '(none)') + (it.linked_commit ? ' [commit ' + H.htmlEsc(it.linked_commit) + ']' : '') + '</div>' + prov;
    }
    var idEsc = H.htmlEsc(it.id), h = '';
    if (it.resolution) h += '<div class="fh-muted" data-da="resolution-note">Resolution: ' + H.htmlEsc(it.resolution) + '</div>';
    if (it.confirmed_note) h += '<div class="fh-muted" data-da="confirmed-note">Confirmed: ' + H.htmlEsc(it.confirmed_note) + '</div>';
    h += prov;
    if (it.status === 'resolved') {
      h += '<div class="fh-row" data-da="resolve-actions">' +
        '<button type="button" class="fh-btn active" data-da="confirm" data-id="' + idEsc + '" title="Confirm that the fix works">Confirm</button>' +
        '<button type="button" class="fh-btn" data-da="reopen" data-id="' + idEsc + '" title="Put it back in the open list">Reopen</button></div>';
    }
    return h;
  },
  renderCard: function (it, state) {
    var open = state.selectedId === it.id, idEsc = H.htmlEsc(it.id);
    var draft = state.drafts[it.id], curKind = draft ? draft.kind : it.kind, curMsg = draft ? draft.message : it.message;
    var dirty = !!(draft && (draft.kind !== it.kind || draft.message !== it.message));
    var closed = it.status === 'dismissed' || it.status === 'resolved' || it.status === 'confirmed';
    var h = '<div class="fh-item" data-obs-id="' + idEsc + '"' + (dirty ? ' data-dirty="true"' : '') + '>';
    h += '<div class="fh-item-head" data-da="select" data-id="' + idEsc + '">';
    h += '<span><strong>' + idEsc + '</strong> [' + H.htmlEsc(it.kind) + ']' + (closed ? ' (' + H.htmlEsc(it.status) + ')' : '') + (dirty ? ' <span class="fh-dirty" data-da="dirty-badge" title="Unsaved draft changes">* Unsaved</span>' : '') + ' <span class="fh-muted">' + H.htmlEsc(it.page_path || '/') + '</span> <button type="button" class="fh-btn" style="padding:0 4px" data-da="copy-id" data-id="' + idEsc + '" title="Copy ' + idEsc + '">Copy</button> <button type="button" class="fh-btn" style="padding:0 4px" data-da="link-new" data-id="' + idEsc + '" title="Open Debug Observation pre-linked to ' + idEsc + '">Link New</button></span>';
    h += '<span class="fh-muted">' + (open ? '▲' : '▼') + '</span></div>';
    h += '<div>' + H.htmlEsc(it.message) + '</div>';
    h += H.drawerUi.renderResolution(it);
    h += H.drawerUi.renderFollowUps(it, open);
    h += H.drawerUi.renderElements(it, open);
    h += H.drawerUi.renderShots(it, open);
    var advice = open && !closed && H.shotAdvice ? H.shotAdvice((it.screenshots || []).length) : '';
    if (advice) h += '<div class="fh-muted" data-da="shot-advice">' + H.htmlEsc(advice) + ' <button type="button" class="fh-btn" style="padding:0 4px" data-da="link-new" data-id="' + idEsc + '" title="Open Debug Observation pre-linked to ' + idEsc + '">New linked observation</button></div>';
    h += H.upShotsBox(it.id);
    h += H.drawerUi.renderTrace(it, open);
    if (H.perfChipHtml) h += H.perfChipHtml(it);
    h += H.drawerUi.renderRelated(it, open, state.items);
    if (open) {
      h += '<select class="fh-select" data-da="kind">';
      ['note', 'element', 'idea', 'error', 'network'].forEach(function (k) {
        h += '<option value="' + k + '"' + (curKind === k ? ' selected' : '') + '>' + k + '</option>';
      });
      h += '</select>';
      h += '<textarea class="fh-input" data-da="msg" style="min-height:54px">' + H.htmlEsc(curMsg) + '</textarea>';
      h += '<div class="fh-muted" data-da="msg-count" style="text-align:right">' + H.htmlEsc(H.drawerUi.countText(curMsg)) + '</div>';
      h += '<div class="fh-row">';
      h += '<button type="button" class="fh-btn' + (dirty ? ' active' : '') + '" data-da="save" data-id="' + idEsc + '" title="Save the kind and message edited here">' + (dirty ? 'Save *' : 'Save') + '</button>';
      h += '<button type="button" class="fh-btn" data-da="open" data-id="' + idEsc + '" title="Edit ' + idEsc + ' in the Debug Observation dialog">Open</button>';
      h += H.cardAttachMenu(it.id);
      h += '<button type="button" class="fh-btn" data-da="attach-trace" data-id="' + idEsc + '" title="Attach what you recorded with Record in the dialog">Attach Trace</button>';
      if (H.perfAttachBtnHtml) h += H.perfAttachBtnHtml(idEsc);
      h += closed
        ? '<button type="button" class="fh-btn" data-da="reopen" data-id="' + idEsc + '" title="Put it back in the open list">Reopen</button>'
        : '<button type="button" class="fh-btn" data-da="dismiss" data-id="' + idEsc + '" title="Close without a fix: it stays stored and can be reopened">Dismiss</button>';
      if (state.confirmDeleteId === it.id) {
        h += '<button type="button" class="fh-btn danger" data-da="delete-confirm" data-id="' + idEsc + '" title="Delete ' + idEsc + ' and its screenshots: this cannot be undone">Confirm Delete</button>';
        h += '<button type="button" class="fh-btn" data-da="delete-cancel" data-id="' + idEsc + '" title="Keep ' + idEsc + '">Cancel</button>';
      } else {
        h += '<button type="button" class="fh-btn danger" data-da="delete" data-id="' + idEsc + '" title="Delete for good: asks you to confirm first">Delete</button>';
      }
      h += '</div>';
    }
    return h + '</div>';
  },
  renderList: function (drawer, state) {
    var list = drawer.querySelector('[data-a=list]'), st = drawer.querySelector('[data-a=dstatus]');
    var sortBtn = drawer.querySelector('[data-da=sort]');
    if (sortBtn) sortBtn.textContent = H.drawerUi.sortLabel(state.sort);
    var pageSel = drawer.querySelector('[data-da=page]');
    if (pageSel) { pageSel.innerHTML = H.drawerUi.pageOptions(state); pageSel.title = (state.page && state.page !== 'all') ? state.page : 'Filter by page'; }
    if (!list) return;
    var shown = H.drawerUi.visibleItems(state), narrowed = !!(state.query || (state.page && state.page !== 'all'));
    if (!shown.length) {
      list.innerHTML = '<div class="fh-muted">' + (narrowed ? 'No matching observations.' : 'No observations in this view.') + '</div>';
      if (st && narrowed) st.textContent = '0/' + state.items.length + ' matching';
      return;
    }
    list.innerHTML = shown.map(function (it) { return H.drawerUi.renderCard(it, state); }).join('');
    if (st && narrowed) st.textContent = shown.length + '/' + state.items.length + ' matching';
    else if (st && !st.textContent) st.textContent = shown.length + ' loaded';
  }
};
