/* Frontier debug HUD: composer panel CSS and markup (the CSS also styles the drawer). Uses `H` only; called by H.buildPanel in hud_core.js. ES5. */
// Prefix every selector with the panel id, so host rules such as `input[type=text]:focus` (OBS-001) never outrank the HUD's.
H.scopeCss = function (css) {
  return css.replace(/([^{}]+)\{/g, function (_, sels) {
    return sels.split(',').map(function (s) { return '#__frontier_hud__ ' + s.trim(); }).join(',') + '{';
  });
};
// Undo host form CSS the HUD rules do not set themselves; `appearance` needs !important to beat a host !important (OBS-002).
var HOST_RESET = '*{box-sizing:border-box;}[hidden]{display:none !important;}' +
  '.fh-btn,.fh-pill,.fh-input,.fh-select{margin:0;height:auto;line-height:normal;font-family:Arial,sans-serif;letter-spacing:normal;text-transform:none;text-shadow:none;box-shadow:none;background-image:none;transition:none;}' +
  '.fh-select{-webkit-appearance:auto !important;appearance:auto !important;}.fh-input::placeholder{color:#9ca3af;opacity:1;}' +
  '.fh-btn:focus-visible,.fh-pill:focus-visible,.fh-input:focus,.fh-select:focus{outline:2px solid #fbbf24;outline-offset:1px;}';
// Text and background for rest, hover and focus; !important also holds against a host !important.
function controlColors(sel, bg, fg) {
  return sel + ',' + sel + ':hover,' + sel + ':focus{background-color:' + bg + ' !important;color:' + fg + ' !important;}';
}
// OBS-026: help text for the bar pill and Log, kept current by H.updateUi and H.syncToggle in hud_core.js.
H.TOGGLE_OPEN_TITLE = 'Open the Debug Observation dialog to log a bug, an idea or a note';
H.TOGGLE_CLOSE_TITLE = 'Close the Debug Observation dialog: your draft stays until you come back';
H.LOG_TITLE = 'Save this observation to the store';
H.panelMarkup = function () {
  var css = HOST_RESET, root;
  root = '#__frontier_hud__{position:fixed;right:16px;bottom:16px;z-index:2147483647;font-family:Inter,system-ui,sans-serif;display:flex;flex-direction:column;align-items:flex-end;gap:8px;color:#f3f4f6;}';
  css += '.fh-pill{border:1px solid #f59e0b;border-radius:999px;padding:7px 13px;font-size:12px;font-weight:600;cursor:pointer;box-shadow:0 4px 14px rgba(0,0,0,.35);display:inline-flex;align-items:center;gap:6px;}';
  css += '.fh-btn{border:1px solid #374151;border-radius:6px;padding:5px 9px;font-size:11px;font-weight:600;cursor:pointer;}.fh-btn:hover{border-color:#f59e0b;}.fh-btn.active{border-color:#f59e0b;}.fh-btn.danger{border-color:#ef4444;}';
  css += '.fh-card{width:320px;background:#111827;border:1px solid #f59e0b;border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:8px;box-shadow:0 8px 24px rgba(0,0,0,.5);}.fh-card[hidden],.fh-drawer[hidden]{display:none;}';
  css += '.fh-row{display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;}.fh-drag{cursor:grab;user-select:none;}.fh-drag:active{cursor:grabbing;}.fh-input,.fh-select{width:100%;border:1px solid #374151;border-radius:6px;padding:7px;font-size:12px;}.fh-input{min-height:68px;resize:vertical;}.fh-page-select{width:auto;max-width:130px;min-width:0;flex:0 1 130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:3px 6px;}';
  css += '.fh-chips{display:flex;flex-wrap:wrap;gap:4px;}.fh-chip{background:#1f2937;border:1px solid #f59e0b;color:#fde68a;border-radius:999px;padding:2px 8px;font-size:10px;display:inline-flex;align-items:center;gap:4px;max-width:100%;min-width:0;overflow:hidden;}.fh-chip-label{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1 1 auto;}.fh-chip .fh-btn{flex-shrink:0;}.fh-chip:focus-visible{outline:2px solid #fbbf24;outline-offset:-2px;}.fh-shot-help{display:none;flex-basis:100%;font-size:10px;color:#d1d5db;overflow-wrap:anywhere;}.fh-chip:focus-within + .fh-shot-help{display:block;}';
  css += '.fh-chip-link{border-color:#60a5fa;color:#bfdbfe;cursor:pointer;}.fh-status{font-size:11px;color:#fcd34d;min-height:14px;}.fh-status.err{color:#fca5a5;}.fh-bar{display:flex;align-items:center;gap:6px;}';
  css += '.fh-drawer{position:fixed;top:0;right:0;bottom:0;width:360px;max-width:95vw;background:#111827;border-left:1px solid #f59e0b;padding:12px;display:flex;flex-direction:column;gap:8px;box-shadow:-8px 0 28px rgba(0,0,0,.55);z-index:2147483647;}';
  css += '.fh-list{flex:1;overflow-y:auto;display:flex;flex-direction:column;gap:8px;}.fh-item{background:#1f2937;border:1px solid #374151;border-radius:8px;padding:8px;display:flex;flex-direction:column;gap:6px;font-size:11px;}';
  css += '.fh-item-head{display:flex;justify-content:space-between;align-items:center;gap:6px;cursor:pointer;}.fh-muted{color:#9ca3af;font-size:10px;word-break:break-word;}.fh-dot{width:8px;height:8px;border-radius:999px;background:#ef4444;display:inline-block;}.fh-dirty{background:#78350f;border:1px solid #f59e0b;color:#fde68a;border-radius:999px;padding:1px 6px;font-size:10px;font-weight:600;}';
  css += controlColors('.fh-btn', '#1f2937', '#f3f4f6') + controlColors('.fh-btn.active', '#b45309', '#fff') + controlColors('.fh-btn.danger', '#1f2937', '#fca5a5');
  css += controlColors('.fh-pill', '#b45309', '#fff') + controlColors('.fh-input', '#1f2937', '#f9fafb') + controlColors('.fh-select', '#1f2937', '#f9fafb');
  var html = '<style>' + root + H.scopeCss(css) + '</style><div class="fh-card" data-a="card" hidden>';
  html += '<div class="fh-row fh-drag" data-a="card-head"><strong class="fh-drag" style="font-size:12px;color:#fbbf24" data-a="title">Debug Observation</strong><select class="fh-select" data-a="kind" title="Observation kind: pick what you are logging" style="width:auto;padding:3px 6px"><option value="note" title="note: a general remark about this page">note</option><option value="element" title="element: a problem with a specific element (use Pick)">element</option><option value="idea" title="idea: a UX or feature suggestion">idea</option><option value="error" title="error: something broken, crashing or throwing">error</option><option value="network" title="network: a failed or slow request or API response">network</option></select></div>';
  html += '<div class="fh-row"><button type="button" class="fh-btn" data-a="pick" title="Pick: click any page element to attach it (click again or Esc to cancel)">Pick</button><button type="button" class="fh-btn" data-a="rec" title="Record: capture clicks and page activity as a trace (click again to stop)">Record</button>' +
    '<button type="button" class="fh-btn" data-a="att-cap" title="Shot picked: screenshot the elements picked in this dialog">Shot picked</button><button type="button" class="fh-btn" data-a="att-full" title="Full page: screenshot the whole visible page">Full page</button></div>';
  html += '<div class="fh-chips" data-a="chips"></div><textarea class="fh-input" data-a="msg" placeholder="Describe bug or idea (or attach Pick/Trace)..."></textarea>';
  html += '<div class="fh-muted" data-a="msg-count" style="text-align:right"></div><div class="fh-row"><span class="fh-status" data-a="status">Ready</span><div class="fh-bar"><button type="button" class="fh-btn" data-a="cancel-edit" hidden>Cancel</button><button type="button" class="fh-pill" data-a="log" title="' + H.LOG_TITLE + '">Log</button></div></div></div>';
  html += '<div class="fh-bar"><button type="button" class="fh-btn" data-a="drawer-quick" title="Observations: review, edit and export logged observations">Observations <span data-a="qcount"></span></button>' +
    '<button type="button" class="fh-pill" data-a="toggle" title="' + H.TOGGLE_OPEN_TITLE + '">Log Observation</button></div>';
  return html;
};
