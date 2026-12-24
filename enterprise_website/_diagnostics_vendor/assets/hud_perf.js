/* Frontier debug HUD: opt-in Performance Monitor (ES5, zero overhead while disabled). */
var PERF_CSS =
  '.fh-perf-bar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:4px 0;padding:4px 6px;' +
  'border:1px solid #334155;border-radius:6px;background:#0f172a;font-size:11px;color:#cbd5e1}' +
  '.fh-perf-chip{display:inline-flex;align-items:center;gap:4px;padding:1px 6px;border-radius:999px;' +
  'background:#1e293b;border:1px solid #334155;color:#93c5fd;font-size:11px}';
var PERF_MAX_SAMPLES = 200;
var PERF_FPS_FRAMES = 60;
var PERF_WS_WINDOW_MS = 5000;
var perfState = {
  on: false, rafId: null, timerId: null, obs: null, lastFrame: 0,
  frameDeltas: [], fpsSamples: [], startedAt: 0,
  longTasks: 0, ltTotalMs: 0, ltMaxMs: 0,
  fetchLat: [], fetchCount: 0, xhrLat: [], xhrCount: 0,
  wsCount: 0, wsHits: [], server: null,
  origFetch: null, origXhrOpen: null, origXhrSend: null, origWs: null,
  panelEl: null
};
function perfNow() {
  return (win.performance && typeof win.performance.now === 'function') ? win.performance.now() : Date.now();
}
function perfIsDiag(url) {
  var u = String(url || '');
  return u.indexOf('/api/diagnostics/') !== -1 || (H.baseEndpoint && u.indexOf(H.baseEndpoint) === 0);
}
function perfPush(arr, val, cap) {
  arr.push(val);
  if (arr.length > cap) arr.splice(0, arr.length - cap);
}
function perfP95(arr) {
  if (!arr.length) return null;
  var copy = arr.slice().sort(function (a, b) { return a - b; });
  var idx = Math.min(copy.length - 1, Math.ceil(copy.length * 0.95) - 1);
  return Math.round(copy[Math.max(0, idx)]);
}
function perfReset() {
  perfState.lastFrame = 0; perfState.frameDeltas = []; perfState.fpsSamples = [];
  perfState.startedAt = perfNow();
  perfState.longTasks = 0; perfState.ltTotalMs = 0; perfState.ltMaxMs = 0;
  perfState.fetchLat = []; perfState.fetchCount = 0;
  perfState.xhrLat = []; perfState.xhrCount = 0;
  perfState.wsCount = 0; perfState.wsHits = [];
  perfState.server = null;
}
function perfWsRate() {
  var cutoff = perfNow() - PERF_WS_WINDOW_MS;
  while (perfState.wsHits.length && perfState.wsHits[0] < cutoff) perfState.wsHits.shift();
  return Math.round((perfState.wsHits.length / (PERF_WS_WINDOW_MS / 1000)) * 10) / 10;
}
function perfTickRaf(ts) {
  if (!perfState.on) return;
  if (perfState.lastFrame > 0) {
    var dt = ts - perfState.lastFrame;
    if (dt > 0 && dt < 2000) {
      perfPush(perfState.frameDeltas, dt, PERF_FPS_FRAMES);
      perfPush(perfState.fpsSamples, Math.min(240, Math.round(1000 / dt)), PERF_FPS_FRAMES);
    }
  }
  perfState.lastFrame = ts;
  if (typeof win.requestAnimationFrame === 'function') perfState.rafId = win.requestAnimationFrame(perfTickRaf);
}
function perfStartObserver() {
  if (typeof win.PerformanceObserver !== 'function') return;
  try {
    var po = new win.PerformanceObserver(function (list) {
      var entries = list && list.getEntries ? list.getEntries() : [], i, dur;
      for (i = 0; i < entries.length; i++) {
        dur = Math.round(entries[i].duration || 0);
        perfState.longTasks += 1;
        perfState.ltTotalMs += dur;
        if (dur > perfState.ltMaxMs) perfState.ltMaxMs = dur;
      }
    });
    try { po.observe({ type: 'longtask', buffered: false }); }
    catch (_e) { po.observe({ entryTypes: ['longtask'] }); }
    perfState.obs = po;
  } catch (_err) { perfState.obs = null; }
}
function perfWrapNet() {
  if (typeof win.fetch === 'function' && !perfState.origFetch) {
    perfState.origFetch = win.fetch;
    win.fetch = function (input, init) {
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      var skip = perfIsDiag(url), t0 = skip ? 0 : perfNow();
      var res = perfState.origFetch.apply(this, arguments);
      if (!skip && res && typeof res.then === 'function') {
        var done = function () {
          perfState.fetchCount += 1;
          perfPush(perfState.fetchLat, Math.max(0, perfNow() - t0), PERF_MAX_SAMPLES);
        };
        res.then(done, done);
      }
      return res;
    };
  }
  var Xhr = win.XMLHttpRequest;
  if (Xhr && Xhr.prototype && !perfState.origXhrOpen && !perfState.origXhrSend) {
    perfState.origXhrOpen = Xhr.prototype.open;
    perfState.origXhrSend = Xhr.prototype.send;
    Xhr.prototype.open = function (_m, url) {
      this.__fhPerfUrl = String(url || '');
      return perfState.origXhrOpen.apply(this, arguments);
    };
    Xhr.prototype.send = function () {
      var self = this;
      if (!perfIsDiag(self.__fhPerfUrl) && typeof self.addEventListener === 'function') {
        var t0 = perfNow();
        var onEnd = function () {
          perfState.xhrCount += 1;
          perfPush(perfState.xhrLat, Math.max(0, perfNow() - t0), PERF_MAX_SAMPLES);
        };
        self.addEventListener('loadend', onEnd, { once: true });
      }
      return perfState.origXhrSend.apply(this, arguments);
    };
  }
  if (typeof win.WebSocket === 'function' && !perfState.origWs) {
    perfState.origWs = win.WebSocket;
    var OrigWs = perfState.origWs;
    var WrappedWs = function (url, protocols) {
      var ws = arguments.length > 1 ? new OrigWs(url, protocols) : new OrigWs(url);
      if (ws && typeof ws.addEventListener === 'function') {
        ws.addEventListener('message', function () {
          perfState.wsCount += 1;
          perfPush(perfState.wsHits, perfNow(), PERF_MAX_SAMPLES);
        });
      }
      return ws;
    };
    WrappedWs.prototype = OrigWs.prototype;
    ['CONNECTING', 'OPEN', 'CLOSING', 'CLOSED'].forEach(function (k) {
      if (k in OrigWs) WrappedWs[k] = OrigWs[k];
    });
    win.WebSocket = WrappedWs;
  }
}
function perfUnwrapNet() {
  if (perfState.origFetch) { win.fetch = perfState.origFetch; perfState.origFetch = null; }
  var Xhr = win.XMLHttpRequest;
  if (Xhr && Xhr.prototype) {
    if (perfState.origXhrOpen) { Xhr.prototype.open = perfState.origXhrOpen; perfState.origXhrOpen = null; }
    if (perfState.origXhrSend) { Xhr.prototype.send = perfState.origXhrSend; perfState.origXhrSend = null; }
  }
  if (perfState.origWs) { win.WebSocket = perfState.origWs; perfState.origWs = null; }
}
H.perfEnabled = function () { return !!perfState.on; };
H.perfSnapshot = function () {
  var fps = null, fpsAvg = null, fpsMin = null, sum = 0, i;
  if (perfState.fpsSamples.length) {
    fps = perfState.fpsSamples[perfState.fpsSamples.length - 1];
    fpsMin = perfState.fpsSamples[0];
    for (i = 0; i < perfState.fpsSamples.length; i++) {
      sum += perfState.fpsSamples[i];
      if (perfState.fpsSamples[i] < fpsMin) fpsMin = perfState.fpsSamples[i];
    }
    fpsAvg = Math.round(sum / perfState.fpsSamples.length);
  }
  var snap = {
    ts: new Date().toISOString(), source: 'hud',
    window_ms: Math.max(0, Math.round(perfNow() - perfState.startedAt)),
    fps: fps, fps_avg: fpsAvg, fps_min: fpsMin,
    long_tasks: perfState.longTasks, long_task_max_ms: perfState.ltMaxMs, long_task_total_ms: perfState.ltTotalMs,
    fetch_p95_ms: perfP95(perfState.fetchLat), fetch_count: perfState.fetchCount,
    xhr_p95_ms: perfP95(perfState.xhrLat), xhr_count: perfState.xhrCount,
    ws_msg_rate: perfWsRate(), ws_msg_count: perfState.wsCount
  };
  if (perfState.server) snap.server = perfState.server;
  return snap;
};
function perfSummaryText(snap) {
  if (!snap || typeof snap !== 'object') return '';
  var parts = [];
  var fps = snap.fps !== null && snap.fps !== undefined ? snap.fps : snap.fps_avg;
  if (fps !== null && fps !== undefined) parts.push('FPS ' + fps);
  if (snap.long_tasks !== null && snap.long_tasks !== undefined) {
    parts.push('LT ' + snap.long_tasks + (snap.long_task_total_ms ? ' (' + snap.long_task_total_ms + 'ms)' : ''));
  }
  if (snap.fetch_p95_ms !== null && snap.fetch_p95_ms !== undefined) parts.push('fetch p95 ' + snap.fetch_p95_ms + 'ms');
  if (snap.xhr_p95_ms !== null && snap.xhr_p95_ms !== undefined) parts.push('xhr p95 ' + snap.xhr_p95_ms + 'ms');
  if (snap.ws_msg_rate) parts.push('ws ' + snap.ws_msg_rate + '/s');
  if (snap.db && snap.db.full_scan_count !== undefined) parts.push('db scans ' + snap.db.full_scan_count);
  return parts.length ? parts.join(' | ') : 'perf attached';
}
H.perfChipHtml = function (it) {
  var snap = it && it.perf_snapshot;
  if (!snap || typeof snap !== 'object') return '';
  var txt = perfSummaryText(snap);
  return '<div class="fh-chips" data-da="perf-chips"><span class="fh-perf-chip" data-da="perf-chip">' +
    H.htmlEsc(txt) + '</span></div>';
};
H.perfAttachBtnHtml = function (idEsc) {
  if (!perfState.on) return '';
  return '<button type="button" class="fh-btn" data-da="attach-perf" data-id="' + idEsc +
    '" title="Attach current Perf Monitor snapshot">Attach Perf</button>';
};
H.applyPerfToRecord = function (rec) {
  if (perfState.on && rec && typeof rec === 'object') rec.perf_snapshot = H.perfSnapshot();
};
H.sampleServerPerf = function () {
  if (!H.req) return Promise.resolve(null);
  return H.req((H.baseEndpoint || '/api/diagnostics') + '/perf', 'GET').then(function (res) {
    if (res && res.http === 200) {
      var copy = {}, k;
      for (k in res) if (Object.prototype.hasOwnProperty.call(res, k) && k !== 'http') copy[k] = res[k];
      perfState.server = copy;
      perfRenderBar();
      return copy;
    }
    perfState.server = null;
    perfRenderBar();
    return null;
  }, function () { perfState.server = null; return null; });
};
H.attachPerfTo = function (d, id) {
  if (!id || !H.patchObservation) return Promise.resolve(null);
  var st = d && d.querySelector ? d.querySelector('[data-da=status]') : null;
  return H.patchObservation(id, { perf_snapshot: H.perfSnapshot() }).then(function (res) {
    var ok = res && res.http >= 200 && res.http < 300;
    if (st) st.textContent = ok ? ('Attached perf snapshot to ' + id) : ('Attach perf failed (' + ((res && res.http) || '?') + ')');
    if (ok && H.refreshDrawer) H.refreshDrawer(true);
    return res;
  }, function () {
    if (st) st.textContent = 'Attach perf failed (?)';
    return null;
  });
};
function perfRenderBar() {
  var p = perfState.panelEl;
  if (!p || !p.querySelector) return;
  var btn = p.querySelector('[data-a=perf-toggle]');
  var bar = p.querySelector('[data-a=perf-bar]');
  var readout = p.querySelector('[data-a=perf-readout]');
  if (btn) { btn.className = perfState.on ? 'fh-btn active' : 'fh-btn'; btn.textContent = perfState.on ? 'Perf: ON' : 'Perf'; }
  if (bar) bar.hidden = !perfState.on;
  if (readout && perfState.on) readout.textContent = perfSummaryText(H.perfSnapshot());
}
H.togglePerf = function (forceOn) {
  var next = forceOn === undefined ? !perfState.on : !!forceOn;
  if (next === perfState.on) { perfRenderBar(); return perfState.on; }
  perfState.on = next;
  if (next) {
    perfReset();
    perfStartObserver();
    perfWrapNet();
    if (typeof win.requestAnimationFrame === 'function') perfState.rafId = win.requestAnimationFrame(perfTickRaf);
    if (typeof win.setInterval === 'function') perfState.timerId = win.setInterval(perfRenderBar, 1000);
  } else {
    if (perfState.rafId !== null && typeof win.cancelAnimationFrame === 'function') {
      win.cancelAnimationFrame(perfState.rafId); perfState.rafId = null;
    }
    if (perfState.timerId !== null && typeof win.clearInterval === 'function') {
      win.clearInterval(perfState.timerId); perfState.timerId = null;
    }
    if (perfState.obs && typeof perfState.obs.disconnect === 'function') {
      perfState.obs.disconnect(); perfState.obs = null;
    }
    perfUnwrapNet();
  }
  perfRenderBar();
  return perfState.on;
};
function perfWire(p) {
  perfState.panelEl = p;
  if (!p || !p.appendChild) return;
  var style = doc.createElement('style');
  style.textContent = H.scopeCss ? H.scopeCss(PERF_CSS) : PERF_CSS;
  p.appendChild(style);
  var actRow = p.querySelector ? p.querySelector('[data-a=chips]') : null;
  if (actRow && actRow.insertAdjacentHTML) {
    actRow.insertAdjacentHTML(
      'beforebegin',
      '<div class="fh-perf-bar" data-a="perf-bar" hidden>' +
      '<span data-a="perf-readout">FPS -- | LT 0</span>' +
      '<button type="button" class="fh-btn" style="padding:1px 6px" data-a="perf-server" title="Fetch optional GET /api/diagnostics/perf">Server</button>' +
      '</div>'
    );
  }
  var drawerBtn = p.querySelector ? p.querySelector('[data-a=drawer-quick]') : null;
  if (drawerBtn && drawerBtn.insertAdjacentHTML) {
    drawerBtn.insertAdjacentHTML(
      'afterend',
      ' <button type="button" class="fh-btn" data-a="perf-toggle" title="Toggle opt-in Perf Monitor (zero overhead when off)">Perf</button>'
    );
  }
  p.addEventListener('click', function (e) {
    var target = e.target, btn = target && target.closest ? target.closest('[data-a]') : target;
    var a = btn && btn.getAttribute ? btn.getAttribute('data-a') : null;
    if (a === 'perf-toggle') H.togglePerf();
    else if (a === 'perf-server') H.sampleServerPerf();
  });
}
var perfBaseBuild = H.buildPanel;
H.buildPanel = function () { var p = perfBaseBuild(); perfWire(p); return p; };
