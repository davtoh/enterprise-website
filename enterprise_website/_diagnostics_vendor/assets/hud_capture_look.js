/* Frontier debug HUD: what a capture needs from outside the cloned markup (shared bundle scope, used by hud_capture.js). ES5.
   1. The backgrounds behind a picked element (OBS-028): they belong to its ancestors, so white text came out on a transparent PNG.
   2. The web fonts the page loaded (OBS-029): an SVG image loads nothing by URL, so text was drawn in a wider fallback font and wrapped. */
var CAP_FONT_MS = 5000;
// Each background is its own box at its real place, so gradients line up and half-transparent colors add up.
function capBackBox(el, cs, rect, whole) {
  var r = whole ? rect : el.getBoundingClientRect(), x = r.left, y = r.top, right = r.right, bottom = r.bottom, image = cs.backgroundImage;
  if (!whole && cs.overflow !== 'visible') { // a scroller: its background is also behind the part scrolled out of view
    x = Math.min(x, rect.left); y = Math.min(y, rect.top); right = Math.max(right, rect.right); bottom = Math.max(bottom, rect.bottom);
  }
  return { covers: x <= rect.left + 1 && y <= rect.top + 1 && right >= rect.right - 1 && bottom >= rect.bottom - 1,
    url: /url\(/.test(image), css: 'position:absolute;left:' + (x - rect.left) + 'px;top:' + (y - rect.top) + 'px;width:' + (right - x) + 'px;height:' + (bottom - y) +
      'px;background-color:' + cs.backgroundColor + (image === 'none' || /url\(/.test(image) ? '' : ';background-image:' + image + ';background-size:' + cs.backgroundSize +
      ';background-position:' + cs.backgroundPosition + ';background-repeat:' + cs.backgroundRepeat) };
}
// The browser paints this when neither <html> nor <body> has a background.
function capCanvasColor() {
  var scheme = win.getComputedStyle(doc.documentElement).colorScheme || '';
  return /dark/.test(scheme) && (!/light/.test(scheme) || win.matchMedia('(prefers-color-scheme: dark)').matches) ? '#121212' : '#fff';
}
// SVG markup to paint behind the clone of `el`: every ancestor background up to the first solid one that covers it.
function capBackdrop(el, rect, w, h, acc) {
  var layers = [], solid = false, n = el, box, cs, host, missed = false;
  while (!solid) {
    host = n.getRootNode && n.getRootNode().host;
    n = n.assignedSlot || n.parentElement || host;
    if (!n) break;
    cs = win.getComputedStyle(n);
    if (cs.backgroundColor === 'rgba(0, 0, 0, 0)' && cs.backgroundImage === 'none') continue;
    box = capBackBox(n, cs, rect, n === doc.body || n === doc.documentElement);
    layers.unshift(box.css);
    missed = missed || box.url;
    solid = box.covers && !/^rgba|\/|transparent/.test(cs.backgroundColor);
  }
  if (missed) acc.failures.push('background image behind the element not captured');
  // Full size, below the rest: the picture is rounded up to whole pixels, so a box of 22.4 px would leave its last row transparent.
  layers.unshift('position:absolute;left:0;top:0;width:100%;height:100%;background-color:' + (solid ? cs.backgroundColor : capCanvasColor()));
  return '<foreignObject width="' + w + '" height="' + h + '"><div xmlns="http://www.w3.org/1999/xhtml" style="position:relative;width:100%;height:100%;overflow:hidden">' +
    layers.map(function (css) { return '<div style="' + capXmlEscape(css) + '"></div>'; }).join('') + '</div></foreignObject>';
}
function capXmlEscape(s) { return capXmlText(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;'); }

var capFontData = {}; // absolute URL -> Promise of a data URL, kept for the life of the page; failures are tried again
function capFetch(url, read) {
  return new Promise(function (ok, bad) {
    win.setTimeout(function () { bad(new Error('timeout')); }, CAP_FONT_MS);
    (H.rawFetch || win.fetch).call(win, url).then(function (r) {
      if (!r.ok) throw new Error('http ' + r.status);
      return r[read]();
    }).then(ok, bad);
  });
}
function capFontUrl(url) {
  if (/^data:/i.test(url)) return Promise.resolve(url);
  if (!capFontData[url]) {
    capFontData[url] = capFetch(url, 'blob').then(function (blob) {
      return new Promise(function (ok, bad) {
        var fr = new win.FileReader();
        fr.onload = function () { ok(fr.result); }; fr.onerror = function () { bad(new Error('unreadable')); };
        fr.readAsDataURL(blob);
      });
    });
    capFontData[url].then(null, function () { delete capFontData[url]; });
  }
  return capFontData[url];
}
// One key for a FontFace and for the @font-face rule it came from.
function capFontKey(family, style, weight, stretch, range) {
  var w = { normal: '400', bold: '700' };
  return [family.replace(/^["']|["']$/g, '').toLowerCase(), style || 'normal', (weight || 'normal').replace(/normal|bold/g, function (m) { return w[m]; }),
    (stretch || 'normal').replace('100%', 'normal'), (range || 'U+0-10FFFF').replace(/\s/g, '').toUpperCase()].join('|');
}
// Collect @font-face rules into out[key] = {rule, base}. Sheets of other sites that script may not read go to `closed`.
function capFontRules(sheet, base, out, closed) {
  var rules, i, r, s;
  try { rules = sheet.cssRules; } catch (e) { if (sheet.href) closed.push(sheet.href); return; }
  for (i = 0; rules && i < rules.length; i++) {
    r = rules[i]; s = r.style;
    if (r.type === 5) {
      out[capFontKey(s.getPropertyValue('font-family'), s.getPropertyValue('font-style'), s.getPropertyValue('font-weight'),
        s.getPropertyValue('font-stretch'), s.getPropertyValue('unicode-range'))] = { rule: r, base: base };
    } else if (r.styleSheet) capFontRules(r.styleSheet, r.styleSheet.href || base, out, closed);
    else if (r.cssRules) capFontRules(r, base, out, closed);
  }
}
// The files of a rule, the one the browser downloaded first.
function capFontFiles(found) {
  var re = /url\((?:"([^"]*)"|'([^']*)'|([^)]*))\)(?:\s*format\(([^)]*)\))?/g, src = found.rule.style.getPropertyValue('src'), urls = [], m, url;
  while ((m = re.exec(src))) {
    if (/embedded-opentype|svg/.test(m[4] || '')) continue;
    url = m[1] || m[2] || m[3];
    try { url = /^data:/i.test(url) ? url : new win.URL(url, found.base).href; } catch (e) { continue; }
    if (win.performance.getEntriesByName(url.split('#')[0]).length) urls.unshift(url); else urls.push(url);
  }
  return urls;
}
function capFontCss(found) {
  var style = found.rule.style, urls = capFontFiles(found), locals = style.getPropertyValue('src').match(/local\([^)]*\)/g) || [], css = '', i;
  for (i = 0; i < style.length; i++) if (!/^(src|font-display)$/.test(style[i])) css += style[i] + ':' + style.getPropertyValue(style[i]) + ';';
  function next(n, err) {
    if (n >= urls.length) return locals.length ? Promise.resolve('') : Promise.reject(err || new Error('no usable file'));
    return capFontUrl(urls[n]).then(function (data) { return 'url("' + data + '")'; }, function (e) { return next(n + 1, e); });
  }
  return next(0).then(function (file) { return '@font-face{' + css + 'src:' + locals.concat(file || []).join(',') + '}'; });
}
// Sheets script may not read can often still be fetched (font services allow it).
function capClosedSheets(urls, out) {
  return Promise.all(urls.map(function (url) {
    return capFetch(url, 'text').then(function (text) {
      var sheet = new win.CSSStyleSheet();
      sheet.replaceSync(text); capFontRules(sheet, url, out, []);
    }).then(null, function () { /* its fonts get a failure note below */ });
  }));
}
// Resolves the CSS embedding every font the page loaded; '' without web fonts, and then nothing is fetched. Never rejects.
function capFonts(acc) {
  var faces = {}, rules = {}, closed = [], failed = {};
  function note(face, why) {
    var name = face.family.replace(/["']/g, '');
    if (!failed[name]) { failed[name] = true; acc.failures.push('font "' + name + '" not captured: ' + why); } // one note per family: the list is short
  }
  function missing() { return Object.keys(faces).some(function (k) { return !rules[k]; }); }
  try {
    doc.fonts.forEach(function (f) { if (f.status === 'loaded') faces[capFontKey(f.family, f.style, f.weight, f.stretch, f.unicodeRange)] = f; });
    if (!Object.keys(faces).length) return Promise.resolve('');
    Array.prototype.concat.call([], Array.prototype.slice.call(doc.styleSheets), doc.adoptedStyleSheets ? Array.prototype.slice.call(doc.adoptedStyleSheets) : [])
      .forEach(function (s) { capFontRules(s, s.href || doc.baseURI, rules, closed); });
  } catch (e) { acc.failures.push('fonts not captured: ' + capErrText(e)); return Promise.resolve(''); }
  return (missing() ? capClosedSheets(closed, rules) : Promise.resolve()).then(function () {
    return Promise.all(Object.keys(faces).map(function (k) {
      if (!rules[k]) { note(faces[k], 'no readable @font-face rule'); return ''; }
      return capFontCss(rules[k]).then(null, function (e) { note(faces[k], capErrText(e)); return ''; });
    }));
  }).then(function (css) { return css.join('\n'); });
}
