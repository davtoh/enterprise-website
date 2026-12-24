/* Frontier debug HUD: write live form state into a clone (OBS-015 F; shared bundle scope, used by hud_capture_steps.js). ES5.
   Values set by script or typed live in properties, and XMLSerializer only writes markup, so fields came out blank or stale.
   Only the clone is changed, never the page. */
function capSetFlag(dst, name, on) { if (on) dst.setAttribute(name, ''); else dst.removeAttribute(name); }
function capSelectState(src, dst) {
  var i, blank;
  for (i = 0; i < src.options.length; i++) if (dst.options[i]) capSetFlag(dst.options[i], 'selected', src.options[i].selected);
  if (src.selectedIndex !== -1 || src.multiple || src.size > 1) return;
  blank = doc.createElement('option'); // nothing chosen: without this the first option would show
  blank.setAttribute('selected', '');
  dst.insertBefore(blank, dst.firstChild);
}
// CSS such as MUI's hides the placeholder while the label rests over the field; inline styles cannot carry ::placeholder rules.
function capDropHiddenPlaceholder(src, dst) {
  if (!src.placeholder || src.value) return;
  var cs = win.getComputedStyle(src, '::placeholder');
  if (cs && (cs.opacity === '0' || cs.visibility === 'hidden' || cs.display === 'none')) dst.removeAttribute('placeholder');
}
function capInputState(src, dst) {
  if (src.type === 'checkbox' || src.type === 'radio') { capSetFlag(dst, 'checked', src.checked); return; }
  if (src.type === 'file' || src.type === 'hidden') return;
  dst.setAttribute('value', src.type === 'password' ? src.value.replace(/[\s\S]/g, '\u2022') : src.value); // dots look the same and keep the secret out
}
// Call before the first yield, while `pairs` still match the page; after the tree walk, since a blank option shifts child indexes.
function capLiveState(pairs) {
  pairs.forEach(function (p) {
    var tag = p.src.tagName;
    if (tag === 'SELECT') capSelectState(p.src, p.dst);
    else if (tag === 'INPUT') capInputState(p.src, p.dst);
    else if (tag === 'TEXTAREA') p.dst.textContent = p.src.value;
    if (tag === 'INPUT' || tag === 'TEXTAREA') capDropHiddenPlaceholder(p.src, p.dst);
  });
}
