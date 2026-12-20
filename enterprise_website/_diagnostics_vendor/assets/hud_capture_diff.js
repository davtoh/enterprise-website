/* Frontier debug HUD: write only the styles that change the picture (OBS-027; shared bundle scope, used by hud_capture_steps.js). ES5.
   Writing every computed style made the SVG about 15 times larger, and decoding it froze the tab.
   A style is left out only when its value equals both the browser default for the element and the parent's value: that is right
   whether or not the property is inherited. Defaults come from a hidden iframe; without it every style is written. */
var CAP_KEY_ATTRS = ['type', 'hidden', 'dir', 'width', 'height', 'align', 'valign', 'bgcolor', 'border', 'nowrap', 'color', 'face', 'size',
  'multiple', 'open', 'popover', 'href', 'controls'];
// Browser rules for these depend on where the element sits (nested lists, table cells) or on its font size (em margins).
var CAP_CTX_TAGS = /^(table|caption|colgroup|col|thead|tbody|tfoot|tr|td|th|ul|ol|menu|dir|dl|dd|li|option|optgroup|legend|summary|h[1-6]|p|blockquote|pre|figure|fieldset|hr)$/;
var CAP_CTX_PROPS = /^(vertical-align|border|padding|margin|list-style)/;
var CAP_ALWAYS = { 'font-size': 1, 'font-weight': 1 }; // default can be relative to the parent (bolder, smaller)
// Text color of the defaults page. Elements that read another one (links, buttons) get their colors from the browser's own rules.
var CAP_PROBE_COLOR = 'rgb(1, 2, 3)';
function capSnap(cs) {
  var o = {}, i;
  for (i = 0; i < cs.length; i++) o[cs[i]] = cs.getPropertyValue(cs[i]);
  return o;
}
// Returns {of(el) -> default styles or null, close()}.
function capDefaults() {
  var cache = {}, frame = doc.createElement('iframe'), fdoc = null;
  function close() { if (frame && frame.parentNode) frame.parentNode.removeChild(frame); fdoc = null; }
  try {
    frame.setAttribute('aria-hidden', 'true'); frame.tabIndex = -1;
    frame.style.cssText = 'position:fixed;left:0;top:0;width:400px;height:300px;visibility:hidden;border:0;pointer-events:none';
    doc.documentElement.appendChild(frame);
    fdoc = frame.contentDocument;
    fdoc.open(); fdoc.write('<!doctype html><body style="color:' + CAP_PROBE_COLOR + '"></body>'); fdoc.close();
    if (fdoc.compatMode !== 'CSS1Compat') close(); // the SVG image uses standards mode, so quirks defaults would be wrong
  } catch (e) { close(); }
  return { close: close, of: function (el) {
    if (!fdoc || !fdoc.defaultView) return null;
    var off = el.matches(':disabled'), key = el.namespaceURI + ' ' + el.localName + (off ? ' off' : ''), attrs = [], probe;
    CAP_KEY_ATTRS.forEach(function (a) {
      if (el.hasAttribute(a)) { attrs.push([a, a === 'href' ? '#' : el.getAttribute(a)]); key += '|' + a + '=' + attrs[attrs.length - 1][1]; }
    });
    if (cache[key]) return cache[key];
    probe = fdoc.createElementNS(el.namespaceURI, el.localName);
    attrs.forEach(function (a) { probe.setAttribute(a[0], a[1]); });
    if (off) probe.setAttribute('disabled', '');
    fdoc.body.appendChild(probe);
    cache[key] = capSnap(fdoc.defaultView.getComputedStyle(probe));
    fdoc.body.removeChild(probe);
    return cache[key];
  } };
}
// True when color property p simply follows the element's text color. Some of these are inherited, so the clone must say
// `currentcolor`: a fixed color on a parent would reach children that have another text color.
function capFollows(p, styles) { return styles[p] === styles.color && p !== 'color' && /color$/.test(p); }
// v: the element's styles, d: its defaults, par: the parent's styles.
function capNeeded(p, v, d, par, src, ctx) {
  if (CAP_ALWAYS[p] || src.hasAttribute(p)) return true; // an attribute of that name (SVG fill, width) would win over an omitted style
  if (ctx && CAP_CTX_PROPS.test(p)) return true;
  if (/^min-/.test(p) && /flex|grid/.test(par.display)) return true; // "auto" there, which reads as 0px elsewhere
  if (capFollows(p, v)) return d.color !== CAP_PROBE_COLOR || !capFollows(p, d) || !capFollows(p, par);
  return v[p] !== d[p] || v[p] !== par[p] || capFollows(p, par);
}
// Inline the styles of one pair. The clone's root, replaced media and anything without known defaults get every style.
function capInline(pair, defaults) {
  var src = pair.src, cs = win.getComputedStyle(src), v = capSnap(cs), par = pair.up && pair.up.styles, t = '', p, d, ctx;
  pair.styles = cs.length ? v : null;
  if (!cs.length) return; // the page removed the element meanwhile: keep its own style attribute
  d = par && !CAP_MEDIA.test(src.tagName) ? defaults.of(src) : null;
  ctx = CAP_CTX_TAGS.test(src.localName);
  for (p in v) if (!d || capNeeded(p, v, d, par, src, ctx)) t += p + ':' + (capFollows(p, v) ? 'currentcolor' : v[p]) + ';';
  pair.dst.setAttribute('style', t + capBarSize(src, cs)); // later declarations win
}
/* A <style> in the clone would apply again wherever a style was left out, without the linked sheets that override it on the page.
   Keep only what inline styles cannot say: pseudo-elements, custom properties (pseudo-elements may use them) and at-rules. */
var CAP_PSEUDO = /::|:(before|after|first-line|first-letter)\b/i;
function capSplitSelectors(text) {
  var out = [], depth = 0, from = 0, i, c;
  for (i = 0; i < text.length; i++) {
    c = text.charAt(i);
    if (c === '\\') i++;
    else if (c === '(' || c === '[') depth++;
    else if (c === ')' || c === ']') depth--;
    else if (c === ',' && !depth) { out.push(text.slice(from, i)); from = i + 1; }
  }
  return out.concat(text.slice(from));
}
function capSheetRule(rule) {
  var kids = rule.cssRules && rule.type !== 7 ? capSheetRules(rule.cssRules) : '', vars = '', pseudo, i, p;
  if (rule.type === 3 || rule.type === 5) return ''; // @import never loads inside an SVG image; @font-face comes from hud_capture_look.js
  if (!rule.selectorText) return rule.cssRules && rule.type !== 7 ? (kids && rule.cssText.slice(0, rule.cssText.indexOf('{') + 1) + kids + '}') : rule.cssText;
  for (i = 0; i < rule.style.length; i++) {
    p = rule.style[i];
    if (p.indexOf('--') === 0) vars += p + ':' + rule.style.getPropertyValue(p) + (rule.style.getPropertyPriority(p) ? '!important;' : ';');
  }
  pseudo = capSplitSelectors(rule.selectorText).filter(function (s) { return CAP_PSEUDO.test(s); }).join(',');
  return (vars || kids ? rule.selectorText + '{' + vars + kids + '}' : '') + (pseudo ? pseudo + '{' + rule.style.cssText + '}' : '');
}
function capSheetRules(rules) { return Array.prototype.map.call(rules, capSheetRule).join('\n'); }
function capFilterSheet(src, dst) {
  var css = '';
  if (/^link$/i.test(src.tagName)) { dst.removeAttribute('href'); return; } // a data: sheet does load inside an SVG image
  if (!/^style$/i.test(src.tagName)) return;
  try { if (src.sheet && !src.sheet.disabled) css = capSheetRules(src.sheet.cssRules); } catch (e) { css = ''; }
  dst.textContent = css;
}
