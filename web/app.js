'use strict';

/* FakeRun Hub 前端：三个页签共用一张地图，路线 = 可拖拽的控制点。 */

const PRESET = { main: 'bupt-main', shahe: 'bupt-shahe', custom: null };
const STATE_TEXT = {
  idle: '空闲', preparing: '连接中…', running: '运行中',
  stopping: '停止中…', finished: '已结束', error: '出错',
};

const S = {
  tab: 'main',
  routes: {},
  work: {
    main: { id: 'bupt-main', name: '', control: [], closed: true, path: [], length: 0, dirty: false, loaded: false },
    shahe: { id: 'bupt-shahe', name: '', control: [], closed: true, path: [], length: 0, dirty: false, loaded: false },
    custom: { id: null, name: '', control: [], closed: true, path: [], length: 0, dirty: false, loaded: true },
  },
  platform: 'ios',
  speed: 3.0,
  run: { state: 'idle', error: null, stats: {}, device: null },
  useGcj: false,
  trail: [],
};

let map, baseLayer, pathLine, trailLine, posMarker;
let ctrlMarkers = [];

/* ---------------------------------------------------------------- 工具 */

async function api(path, opts = {}) {
  const init = { method: opts.method || 'GET', headers: {} };
  if (opts.body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(opts.body);
  }
  if (opts.form) init.body = opts.form;
  const res = await fetch(path, init);
  let data = null;
  try { data = await res.json(); } catch (_) { data = null; }
  if (!res.ok) {
    const detail = data && (data.detail || data.message);
    throw new Error(Array.isArray(detail) ? detail.map((x) => x.msg).join('，') : detail || `请求失败（${res.status}）`);
  }
  return data;
}

function log(text, isError) {
  const box = document.getElementById('log');
  const div = document.createElement('div');
  if (isError) div.className = 'err';
  div.textContent = text;
  box.appendChild(div);
  while (box.childNodes.length > 300) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}

function paceText(v) {
  if (!v || v <= 0) return '--';
  const sec = Math.round(1000 / v);
  return `${Math.floor(sec / 60)}'${String(sec % 60).padStart(2, '0')}" /km`;
}

function fmtDist(m) {
  if (m >= 1000) return (m / 1000).toFixed(2) + ' km';
  return Math.round(m) + ' m';
}

function fmtTime(s) {
  s = Math.floor(s || 0);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return (h ? h + ':' + String(m).padStart(2, '0') : String(m)) + ':' + String(sec).padStart(2, '0');
}

/* --- WGS-84 <-> GCJ-02（只有用高德底图时才需要） --- */
const PI = Math.PI, X_PI = PI * 3000 / 180, A = 6378245.0, EE = 0.00669342162296594323;
function outOfChina(lat, lng) {
  return !(lng > 72.004 && lng < 137.8347 && lat > 0.8293 && lat < 55.8271);
}
function tLat(x, y) {
  let r = -100 + 2 * x + 3 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * Math.sqrt(Math.abs(x));
  r += (20 * Math.sin(6 * x * PI) + 20 * Math.sin(2 * x * PI)) * 2 / 3;
  r += (20 * Math.sin(y * PI) + 40 * Math.sin(y / 3 * PI)) * 2 / 3;
  r += (160 * Math.sin(y / 12 * PI) + 320 * Math.sin(y * PI / 30)) * 2 / 3;
  return r;
}
function tLng(x, y) {
  let r = 300 + x + 2 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * Math.sqrt(Math.abs(x));
  r += (20 * Math.sin(6 * x * PI) + 20 * Math.sin(2 * x * PI)) * 2 / 3;
  r += (20 * Math.sin(x * PI) + 40 * Math.sin(x / 3 * PI)) * 2 / 3;
  r += (150 * Math.sin(x / 12 * PI) + 300 * Math.sin(x / 30 * PI)) * 2 / 3;
  return r;
}
function wgs2gcj(lat, lng) {
  if (outOfChina(lat, lng)) return [lat, lng];
  let dLat = tLat(lng - 105, lat - 35), dLng = tLng(lng - 105, lat - 35);
  const rad = lat / 180 * PI;
  let magic = 1 - EE * Math.sin(rad) * Math.sin(rad);
  const sq = Math.sqrt(magic);
  dLng = (dLng * 180) / (A / sq * Math.cos(rad) * PI);
  dLat = (dLat * 180) / (A * (1 - EE) / (magic * sq) * PI);
  return [lat + dLat, lng + dLng];
}
function gcj2wgs(lat, lng) {
  if (outOfChina(lat, lng)) return [lat, lng];
  let wLat = lat, wLng = lng;
  for (let i = 0; i < 6; i++) {
    const g = wgs2gcj(wLat, wLng);
    const dLat = g[0] - lat, dLng = g[1] - lng;
    wLat -= dLat; wLng -= dLng;
    if (Math.abs(dLat) < 1e-10 && Math.abs(dLng) < 1e-10) break;
  }
  return [wLat, wLng];
}
const D = (p) => (S.useGcj ? wgs2gcj(p[0], p[1]) : [p[0], p[1]]);   // 存储坐标 -> 显示坐标
const U = (p) => (S.useGcj ? gcj2wgs(p[0], p[1]) : [p[0], p[1]]);   // 显示坐标 -> 存储坐标

/* ---------------------------------------------------------------- 地图 */

const BASES = {
  esri: () => L.tileLayer(
    'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    { maxZoom: 19, attribution: 'Esri World Imagery' }),
  osm: () => L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    { maxZoom: 19, attribution: '© OpenStreetMap' }),
  amap: () => L.tileLayer(
    'https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}',
    { subdomains: '1234', maxZoom: 18, attribution: '高德（GCJ-02，已自动纠偏）' }),
};

function initMap() {
  map = L.map('map', { zoomControl: true }).setView([39.9592, 116.3540], 17);
  baseLayer = BASES.esri().addTo(map);

  pathLine = L.polyline([], { color: '#f5b301', weight: 4, opacity: 0.95 }).addTo(map);
  trailLine = L.polyline([], { color: '#2563eb', weight: 5, opacity: 0.55 }).addTo(map);
  posMarker = L.marker([0, 0], {
    icon: L.divIcon({ className: '', html: '<div class="pos-dot"></div>', iconSize: [0, 0] }),
    interactive: false, opacity: 0,
  }).addTo(map);

  map.on('click', (e) => {
    const w = S.work[S.tab];
    w.control.push(U([e.latlng.lat, e.latlng.lng]));
    w.dirty = true;
    renderRoute();
    schedulePreview();
  });
}

function setBasemap(key) {
  const c = map.getCenter();
  const stored = U([c.lat, c.lng]);
  if (baseLayer) map.removeLayer(baseLayer);
  baseLayer = BASES[key]().addTo(map);
  S.useGcj = key === 'amap';
  map.setView(D(stored), map.getZoom());
  renderRoute();
  renderTrail();
  const stats = S.run.stats;
  if (S.run.state === 'running' && stats?.lat != null) setPosition(stats.lat, stats.lng, true);
}

/* ---------------------------------------------------------------- 路线渲染 */

function renderRoute() {
  const w = S.work[S.tab];
  ctrlMarkers.forEach((m) => map.removeLayer(m));
  ctrlMarkers = [];
  pathLine.setLatLngs(w.path.map(D));

  w.control.forEach((pt, i) => {
    const m = L.marker(D(pt), {
      draggable: true,
      icon: L.divIcon({ className: '', html: '<div class="ctrl-dot"></div>', iconSize: [0, 0] }),
    }).addTo(map);
    m.on('dragend', () => {
      const ll = m.getLatLng();
      w.control[i] = U([ll.lat, ll.lng]);
      w.dirty = true;
      schedulePreview();
    });
    m.on('contextmenu', (ev) => {
      L.DomEvent.stop(ev);
      if (w.control.length <= 2) { log('至少保留两个路径点', true); return; }
      w.control.splice(i, 1);
      w.dirty = true;
      renderRoute();
      schedulePreview();
    });
    ctrlMarkers.push(m);
  });
  renderSide();
}

function renderTrail() {
  trailLine.setLatLngs(S.trail.map(D));
}

function setPosition(lat, lng, running) {
  posMarker.setLatLng(D([lat, lng]));
  posMarker.setOpacity(1);
  const el = posMarker.getElement();
  if (el) el.firstChild.classList.toggle('running', !!running);
}

function schedulePreview() {
  const w = S.work[S.tab];
  clearTimeout(w.previewTimer);
  const token = w.previewToken = Symbol();
  w.previewTimer = setTimeout(() => doPreview(w, token), 120);
  renderSide();
}

async function doPreview(w, token) {
  if (w.control.length < 2) {
    w.path = []; w.length = 0;
    if (w === S.work[S.tab]) { pathLine.setLatLngs([]); renderSide(); }
    return;
  }
  try {
    const r = await api('/api/preview', {
      method: 'POST', body: { control: w.control, closed: w.closed },
    });
    if (token !== w.previewToken) return;
    w.path = r.path; w.length = r.length;
    if (w !== S.work[S.tab]) return;
    pathLine.setLatLngs(w.path.map(D));
    renderSide();
  } catch (e) { log(e.message, true); }
}

function fitRoute() {
  const w = S.work[S.tab];
  if (w.path.length) map.fitBounds(L.latLngBounds(w.path.map(D)), { padding: [40, 40], maxZoom: 18 });
}

/* ---------------------------------------------------------------- 侧栏 */

function renderSide() {
  const w = S.work[S.tab];
  const isCustom = S.tab === 'custom';
  document.getElementById('route-title').textContent =
    w.name || (isCustom ? '自定义路径（未保存）' : '路线');
  document.getElementById('route-dirty').hidden = !w.dirty;
  document.getElementById('route-points').textContent = w.control.length;
  document.getElementById('route-length').textContent = w.length ? fmtDist(w.length) : '--';
  document.getElementById('route-closed').checked = w.closed;
  document.getElementById('btn-reset').hidden = isCustom;
  document.getElementById('btn-clear').hidden = !isCustom;
  document.getElementById('custom-panel').hidden = !isCustom;
  document.getElementById('btn-save').textContent =
    isCustom ? (w.id ? '保存修改' : '保存到路线库') : '保存修改';
}

function renderSavedList() {
  const ul = document.getElementById('saved-list');
  ul.innerHTML = '';
  const items = Object.values(S.routes).filter((r) => r.kind === 'custom');
  if (!items.length) {
    ul.innerHTML = '<li class="empty">还没有保存的路线</li>';
    return;
  }
  items.forEach((r) => {
    const li = document.createElement('li');
    li.innerHTML = `<span class="name"></span><span class="meta">${fmtDist(r.length)}</span>`;
    li.querySelector('.name').textContent = r.name;
    const del = document.createElement('button');
    del.className = 'del'; del.textContent = '×'; del.title = '删除';
    del.onclick = async (ev) => {
      ev.stopPropagation();
      try {
        await api('/api/routes/' + r.id, { method: 'DELETE' });
        if (S.work.custom.id === r.id) {
          S.work.custom.id = null; S.work.custom.name = ''; S.work.custom.dirty = true;
          document.getElementById('custom-name').value = '';
          renderSide();
        }
        await refreshRoutes();
        log(`已删除路线「${r.name}」`);
      } catch (e) { log(e.message, true); }
    };
    li.appendChild(del);
    li.onclick = () => loadIntoWork('custom', r.id, true);
    ul.appendChild(li);
  });
}

/* ---------------------------------------------------------------- 数据 */

async function refreshRoutes() {
  const list = await api('/api/routes');
  S.routes = {};
  list.forEach((r) => { S.routes[r.id] = r; });
  renderSavedList();
}

async function loadIntoWork(tab, id, fit) {
  const w = S.work[tab];
  const request = w.loadRequest = Symbol();
  const data = await api('/api/routes/' + encodeURIComponent(id));
  if (request !== w.loadRequest) return;
  clearTimeout(w.previewTimer);
  w.previewToken = null;
  w.id = data.id; w.name = data.name; w.closed = data.closed;
  if (tab === 'custom') document.getElementById('custom-name').value = w.name;
  w.control = data.control.map((p) => [p[0], p[1]]);
  w.path = data.path; w.length = data.length;
  w.dirty = false; w.loaded = true;
  if (tab === S.tab) {
    renderRoute();
    if (fit) fitRoute();
  }
}

async function switchTab(tab) {
  S.tab = tab;
  document.querySelectorAll('.tabs button[data-tab]').forEach((b) =>
    b.classList.toggle('active', b.dataset.tab === tab));
  const w = S.work[tab];
  if (!w.loaded && w.id) await loadIntoWork(tab, w.id, true);
  else { renderRoute(); if (w.path.length) fitRoute(); }
}

async function saveWork() {
  const w = S.work[S.tab];
  if (w.control.length < 2) throw new Error('至少需要两个路径点');
  let data;
  if (!w.id) {
    const name = (document.getElementById('custom-name').value || '').trim() || w.name || '自定义路线';
    data = await api('/api/routes', { method: 'POST', body: { name, closed: w.closed, control: w.control } });
  } else {
    data = await api('/api/routes/' + w.id, {
      method: 'PUT', body: { name: w.name, closed: w.closed, control: w.control },
    });
  }
  w.id = data.id; w.name = data.name; w.dirty = false;
  await refreshRoutes();
  renderSide();
  return data;
}

/* ---------------------------------------------------------------- 运行状态 */

function renderFusion(s) {
  const card = document.getElementById('fusion-card');
  card.hidden = s.confirmed_points == null;
  if (card.hidden) {
    document.getElementById('wx-native').selectedIndex = 0;
    document.getElementById('wx-mini').selectedIndex = 0;
    return;
  }
  const f = s.fusion;
  const active = S.run.state === 'running';
  document.getElementById('fusion-phase').textContent = active ? '本次采样' : '末次采样';
  const states = {
    passive: '只查看缓存，未监听系统回调',
    unsupported: '此系统不支持融合定位核验',
    denied: '系统未允许读取融合定位',
    unavailable: '融合定位监听暂不可用',
  };
  document.getElementById('fusion-count').textContent = !f
    ? '未收到融合统计，请核对手机端版本'
    : states[f.state] || (f.fixes ? '收到 ' + f.fixes + ' 个新点 · 匹配 ' + f.matches + ' 个'
      : active ? '等待系统回调' : '采样时未收到新点');
  const motion = document.getElementById('fusion-motion');
  motion.textContent = '';
  if (f?.state === 'listening') {
    motion.textContent = f.marked_matches == null ? '手机端未报告模拟标记，请核对版本' :
      '匹配点中带模拟标记 ' + f.marked_matches + ' 个\n近 10 秒首尾位移 ' +
      (f.displacement_m == null ? '样本不足' : f.displacement_m.toFixed(1) + ' 米');
  }
  const seconds = ms => ms < 1000 ? ms + ' 毫秒' : (ms / 1000).toFixed(1) + ' 秒';
  const age = !f || f.state === 'unsupported' ? '' : f.cache_ms === -2 ? '缓存不可读'
    : f.cache_ms < 0 ? '暂无缓存' : '缓存年龄 ' + seconds(f.cache_ms);
  document.getElementById('fusion-age').textContent =
    age + (f && f.fix_age_ms >= 0 ? ' · 最新点距采样 ' + seconds(f.fix_age_ms) : '');
}

function saveComparison() {
  const s = S.run.stats;
  if (s?.confirmed_points == null) return;
  const lines = [
    'FakeRun Hub · Android 定位对照', new Date().toLocaleString(),
    'Android ' + (s.android_version || '未知') + ' · FakeGPS ' + (s.apk_version || '未知'),
    '运行时长 ' + fmtTime(s.moving_time || 0) + ' · ' + document.getElementById('ack-label').textContent + ' ' + s.confirmed_points + ' 点',
    'FakeGPS 融合回调 · ' + document.getElementById('fusion-phase').textContent,
    ...['fusion-count', 'fusion-motion', 'fusion-age'].map(id => document.getElementById(id).textContent),
    '微信发送位置（人工观察） ' + document.getElementById('wx-native').value,
    '微信小程序（人工观察） ' + document.getElementById('wx-mini').value,
    '程序未读取微信数据。系统匹配不代表其他应用已接收。'
  ];
  const url = URL.createObjectURL(new Blob(['\ufeff', lines.filter(Boolean).join('\r\n')], {type:'text/plain;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'Android-location-' + Date.now() + '.txt';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function renderTop() {
  const st = S.run.state;
  document.getElementById('st-state').textContent = STATE_TEXT[st] || st;
  const busy = st === 'preparing' || st === 'running' || st === 'stopping';
  document.getElementById('btn-start').disabled = busy;
  document.getElementById('btn-stop').disabled = !(st === 'running' || st === 'preparing');
  const s = S.run.stats || {};
  document.getElementById('st-dist').textContent = fmtDist(s.distance || 0);
  document.getElementById('st-time').textContent = fmtTime(s.moving_time || 0);
  document.getElementById('st-pace').textContent = s.pace || '--';
  document.getElementById('st-laps').textContent = s.laps || 0;
  document.getElementById('ack-stat').hidden = s.confirmed_points == null;
  document.getElementById('ack-label').textContent = s.fusion?.gps_only ? '仅 GPS 回读' :
    s.fusion?.gps_only === false ? 'GPS / 网络回读' : '手机回读';
  document.getElementById('st-acks').textContent = (s.confirmed_points || 0) + ' 点';
  renderFusion(s);
}

function applyStats(stats) {
  S.run.stats = stats || {};
  renderTop();
  if (stats && stats.lat != null) {
    S.trail.push([stats.lat, stats.lng]);
    if (S.trail.length > 600) S.trail.shift();
    renderTrail();
    setPosition(stats.lat, stats.lng, S.run.state === 'running');
  }
}

function applySnapshot(snap, initial = false) {
  S.run.state = snap.state;
  S.run.error = snap.error;
  S.run.device = snap.device;
  S.run.stats = snap.stats || {};
  document.getElementById('preview-label').hidden = !snap.dry_run;
  if (snap.speed) { S.speed = snap.speed; document.getElementById('speed').value = snap.speed; }
  document.getElementById('pace').textContent = paceText(S.speed);
  // 日志只在首次加载时整体铺一遍；之后一律走 SSE 追加，避免把刚到的日志清掉
  if (initial && snap.logs) { document.getElementById('log').innerHTML = ''; snap.logs.forEach((l) => log(l)); }
  if (snap.error) log(snap.error, true);
  renderTop();
  if (snap.stats?.lat != null && snap.state === 'running') setPosition(snap.stats.lat, snap.stats.lng, true);
  else posMarker.setOpacity(0);
}

async function refreshState(initial = false) {
  try {
    const snap = await api('/api/state');
    applySnapshot(snap, initial);
    return snap;
  }
  catch (e) { log(e.message, true); }
}

function onEvent(ev) {
  if (ev.type === 'log') log(ev.data);
  else if (ev.type === 'stats') applyStats(ev.data);
  else if (ev.type === 'state') {
    if (ev.data && ev.data.stats !== undefined) applySnapshot(ev.data, false);
    else {
      S.run.state = ev.data.state;
      if (ev.data.state === 'preparing') S.run.stats = {};
      if (ev.data.error) log(ev.data.error, true);
      renderTop();
      if (S.run.state === 'idle' || S.run.state === 'finished' || S.run.state === 'error') {
        posMarker.setOpacity(0);
      }
    }
  }
}

function connectEvents() {
  const es = new EventSource('/api/events');
  es.onmessage = (e) => {
    try { onEvent(JSON.parse(e.data)); } catch (_) { /* 忽略坏帧 */ }
  };
  es.onerror = () => { /* EventSource 会自己重连 */ };
}

/* ---------------------------------------------------------------- 交互 */

async function detectDevice() {
  const chip = document.getElementById('device-status');
  chip.className = 'chip';
  chip.textContent = '检测中…';
  try {
    const d = await api('/api/devices?platform=' + S.platform);
    if (!d.connected) {
      chip.className = 'chip bad';
      chip.textContent = '未连接';
      log(d.error || '没有检测到设备', true);
      return;
    }
    const problems = d.problems || [];
    chip.className = 'chip ' + (problems.length ? 'bad' : 'ok');
    chip.textContent = `${d.name}${d.version ? ' · ' + d.version : ''}`;
    if (d.apk_version) log('手机端 FakeGPS ' + d.apk_version);
    if (d.apk_version_code >= 2 && d.apk_version_code < 4) {
      log('手机端未提供完整对照统计，升级请运行 v1.0.5 配套安装包', true);
    }
    problems.forEach((p) => log(p, true));
    if (!problems.length) log(`设备就绪：${d.name}`);
  } catch (e) {
    chip.className = 'chip bad';
    chip.textContent = '检测失败';
    log(e.message, true);
  }
}

async function startRun() {
  const w = S.work[S.tab];
  try {
    if (w.dirty || !w.id) { await saveWork(); log('路线已保存'); }
    const speed = Number(document.getElementById('speed').value);
    await api('/api/run/start', {
      method: 'POST', body: { route_id: w.id, platform: S.platform, speed },
    });
    S.trail = [];
    renderTrail();
    setTimeout(() => refreshState(false), 600);
  } catch (e) { log(e.message, true); }
}

async function stopRun() {
  try {
    await api('/api/run/stop', { method: 'POST' });
    setTimeout(() => refreshState(false), 600);
  } catch (e) { log(e.message, true); }
}

function bumpSpeed(delta) {
  const input = document.getElementById('speed');
  const v = Math.round((Number(input.value || 3) + delta) * 10) / 10;
  input.value = Math.min(15, Math.max(0.3, v)).toFixed(1);
  applySpeed();
}

async function applySpeed() {
  const input = document.getElementById('speed');
  const v = Number(input.value);
  if (!v || v < 0.3 || v > 15) { log('速度请填 0.3 ~ 15 m/s', true); return; }
  S.speed = v;
  document.getElementById('pace').textContent = paceText(v);
  if (S.run.state === 'running') {
    try { await api('/api/run/speed', { method: 'POST', body: { speed: v } }); }
    catch (e) { log(e.message, true); }
  }
}

async function searchPlace() {
  const q = document.getElementById('search').value.trim();
  if (!q) return;
  const ul = document.getElementById('search-results');
  ul.innerHTML = '<li class="empty">搜索中…</li>';
  try {
    const res = await api('/api/geocode?q=' + encodeURIComponent(q));
    ul.innerHTML = '';
    if (!res.length) { ul.innerHTML = '<li class="empty">没有找到，换个词试试</li>'; return; }
    res.forEach((item) => {
      const li = document.createElement('li');
      li.innerHTML = '<span class="name"></span>';
      li.querySelector('.name').textContent = item.name;
      li.onclick = () => map.flyTo(D([item.lat, item.lng]), 18);
      ul.appendChild(li);
    });
  } catch (e) {
    ul.innerHTML = '<li class="empty">搜索失败</li>';
    log(e.message, true);
  }
}

function locateMe() {
  if (!navigator.geolocation) { log('浏览器不支持定位', true); return; }
  navigator.geolocation.getCurrentPosition(
    (pos) => map.flyTo(D([pos.coords.latitude, pos.coords.longitude]), 18),
    (err) => log('定位失败：' + err.message, true),
    { enableHighAccuracy: true, timeout: 15000 });
}

async function importFile(file) {
  const form = new FormData();
  form.append('file', file);
  form.append('crs', document.getElementById('import-crs').value || 'wgs84');
  try {
    const data = await api('/api/routes/import', { method: 'POST', form });
    await refreshRoutes();
    await loadIntoWork('custom', data.id, true);
    document.getElementById('custom-name').value = data.name;
    log(`已导入「${data.name}」，共 ${data.points} 个控制点`);
  } catch (e) { log(e.message, true); }
}

async function runSelfcheck() {
  const ul = document.getElementById('selfcheck');
  ul.innerHTML = '<li class="empty">检查中…</li>';
  try {
    const r = await api('/api/selfcheck');
    ul.innerHTML = '';
    r.checks.forEach((c) => {
      const li = document.createElement('li');
      li.className = c.ok ? 'ok' : 'bad';
      li.textContent = c.label + (c.detail ? '（' + c.detail + '）' : '');
      ul.appendChild(li);
    });
    if (!r.ok) log('环境自检有未通过项，展开「使用帮助」查看', true);
  } catch (e) {
    ul.innerHTML = '<li class="bad">自检失败</li>';
    log(e.message, true);
  }
}

function bindUi() {
  for (const id of ['wx-native', 'wx-mini']) {
    const select = document.getElementById(id);
    for (const label of ['未核对', '显示实际位置', '跟随测试轨迹', '位置来回切换', '未取得位置', '其他']) {
      select.add(new Option(label, label));
    }
  }
  document.getElementById('btn-compare').addEventListener('click', saveComparison);
  document.getElementById('btn-help').addEventListener('click', () => {
    document.getElementById('help').hidden = false;
  });
  document.getElementById('btn-help-close').addEventListener('click', () => {
    document.getElementById('help').hidden = true;
  });
  document.getElementById('help').addEventListener('click', (e) => {
    if (e.target.id === 'help') document.getElementById('help').hidden = true;
  });
  document.getElementById('btn-selfcheck').addEventListener('click', runSelfcheck);

  document.querySelectorAll('.tabs button[data-tab]').forEach((b) =>
    b.addEventListener('click', () => switchTab(b.dataset.tab)));

  document.querySelectorAll('#platform-seg button').forEach((b) =>
    b.addEventListener('click', () => {
      S.platform = b.dataset.platform;
      document.querySelectorAll('#platform-seg button').forEach((x) => x.classList.toggle('active', x === b));
      const chip = document.getElementById('device-status');
      chip.className = 'chip';
      chip.textContent = '未检测';
    }));
  document.querySelectorAll('#basemap-seg button').forEach((b) =>
    b.addEventListener('click', () => {
      document.querySelectorAll('#basemap-seg button').forEach((x) => x.classList.toggle('active', x === b));
      setBasemap(b.dataset.base);
    }));
  document.getElementById('speed-dec').addEventListener('click', () => bumpSpeed(-0.1));
  document.getElementById('speed-inc').addEventListener('click', () => bumpSpeed(0.1));
  document.getElementById('btn-log-clear').addEventListener('click', () => {
    document.getElementById('log').innerHTML = '';
  });
  document.getElementById('btn-detect').addEventListener('click', detectDevice);
  document.getElementById('btn-start').addEventListener('click', startRun);
  document.getElementById('btn-stop').addEventListener('click', stopRun);
  document.getElementById('speed').addEventListener('change', applySpeed);

  document.getElementById('btn-save').addEventListener('click', async () => {
    try { const d = await saveWork(); log(`已保存「${d.name}」（${d.points} 个点，${fmtDist(d.length)}）`); }
    catch (e) { log(e.message, true); }
  });
  document.getElementById('btn-save-as').addEventListener('click', async () => {
    const w = S.work.custom;
    const name = (document.getElementById('custom-name').value || '').trim();
    if (!name) { log('先给路线起个名字', true); return; }
    if (w.control.length < 2) { log('至少需要两个路径点', true); return; }
    try {
      const d = await api('/api/routes', {
        method: 'POST', body: { name, closed: w.closed, control: w.control },
      });
      w.id = d.id; w.name = d.name; w.dirty = false;
      await refreshRoutes(); renderSide();
      log(`已存到路线库：「${d.name}」`);
    } catch (e) { log(e.message, true); }
  });
  document.getElementById('btn-reset').addEventListener('click', async () => {
    const tab = S.tab;
    const w = S.work[tab];
    try {
      await api('/api/routes/' + w.id + '/reset', { method: 'POST' });
      await loadIntoWork(tab, w.id, true);
      log('已恢复默认路线');
    } catch (e) { log(e.message, true); }
  });
  document.getElementById('btn-clear').addEventListener('click', () => {
    const w = S.work.custom;
    clearTimeout(w.previewTimer);
    w.previewToken = w.loadRequest = null;
    w.control = []; w.path = []; w.length = 0; w.id = null; w.name = ''; w.dirty = true;
    document.getElementById('custom-name').value = '';
    renderRoute();
  });
  document.getElementById('route-closed').addEventListener('change', (e) => {
    const w = S.work[S.tab];
    w.closed = e.target.checked; w.dirty = true;
    schedulePreview();
  });

  document.getElementById('btn-search').addEventListener('click', searchPlace);
  document.getElementById('search').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') searchPlace();
  });
  document.getElementById('btn-locate').addEventListener('click', locateMe);
  document.getElementById('btn-import').addEventListener('click', () =>
    document.getElementById('file-input').click());
  document.getElementById('file-input').addEventListener('change', (e) => {
    if (e.target.files.length) importFile(e.target.files[0]);
    e.target.value = '';
  });
}

async function boot() {
  initMap();
  bindUi();
  let snap;
  try {
    await refreshRoutes();
    snap = await refreshState(true);
  } catch (e) { log(e.message, true); }
  let tab = 'main';
  if (snap && ['preparing', 'running', 'stopping'].includes(snap.state)) {
    S.platform = snap.platform;
    document.querySelectorAll('#platform-seg button').forEach(b =>
      b.classList.toggle('active', b.dataset.platform === snap.platform));
    if (snap.route_id && S.routes[snap.route_id]) {
      tab = Object.keys(PRESET).find(t => PRESET[t] === snap.route_id) || 'custom';
      if (tab === 'custom') await loadIntoWork(tab, snap.route_id, false);
    }
  }
  await switchTab(tab);
  connectEvents();
}

boot();
