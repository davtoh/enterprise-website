/* Frontier debug HUD: make a detached clone safe for XMLSerializer (shared bundle scope, used by hud_capture.js). ES5.
   HTML allows markup that XML does not (`@click`, unbound `foo:bar`, control characters, `--` in comments, lone
   surrogates). One such node makes the whole SVG fail to decode (OBS-005). Only the clone is changed, never the page. */
var CAP_XML_NAME = /^[A-Za-z_][\w.\-]*$/;
var CAP_XML_CHARS = /[\uD800-\uDBFF][\uDC00-\uDFFF]|[\u0000-\u0008\u000B\u000C\u000E-\u001F\uD800-\uDFFF\uFFFE\uFFFF]/g;
// Valid surrogate pairs (length 2) are matched first so they survive; anything else matched is dropped.
function capXmlText(s) {
  return s.replace(CAP_XML_CHARS, function (m) { return m.length === 2 ? m : ''; });
}
// Attributes with a namespace (xlink:href) are kept: the serializer declares their prefix.
function capCleanAttrs(el) {
  var i, a, v;
  for (i = el.attributes.length - 1; i >= 0; i--) {
    a = el.attributes[i];
    if (!a.namespaceURI && !CAP_XML_NAME.test(a.name)) { el.removeAttributeNode(a); continue; }
    v = capXmlText(a.value);
    if (v !== a.value) a.value = v;
  }
}
// `<o:p>` and similar: swap for a span; the inlined styles already carry the look.
function capRenameNode(el) {
  var span = doc.createElement('span');
  span.setAttribute('style', el.getAttribute('style') || '');
  while (el.firstChild) span.appendChild(el.firstChild);
  el.parentNode.replaceChild(span, el);
}
function capCleanClone(root) {
  var walker = doc.createTreeWalker(root, 0xFFFFFFFF), n = root, drop = [], rename = [], v;
  while (n) {
    if (n.nodeType === 8 || n.nodeType === 7 || n.nodeName === 'TEMPLATE') drop.push(n); // template content is serialized but never painted
    else if (n.nodeType === 3) { v = capXmlText(n.data); if (v !== n.data) n.data = v; }
    else if (n.nodeType === 1) { capCleanAttrs(n); if (n !== root && !CAP_XML_NAME.test(n.localName)) rename.push(n); }
    n = walker.nextNode();
  }
  drop.forEach(function (d) { if (d.parentNode) d.parentNode.removeChild(d); });
  rename.forEach(capRenameNode);
}
