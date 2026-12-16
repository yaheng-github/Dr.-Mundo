// Run without a WeChat account: node tests/wechat_probe.test.js
const assert = require('node:assert/strict');
const { Track, WindowStats } = require('../tools/wechat-probe/pages/probe/track');
const fs = require('node:fs');
const base = __dirname + '/../tools/wechat-probe/pages/probe/';
const coord = (east, north = 0, accuracy = 5) => ({
  latitude: north / 111195, longitude: east / 111195, accuracy, verticalAccuracy: 0
});

const track = new Track();
const raw = new WindowStats();
raw.sample(coord(0), 0);
raw.sample(coord(7, 0, 12), 5000);
assert.deepEqual(raw.sample(coord(0), 10000),
  {step: '7.0', motion: '0.0 米', travel: '14.0', precisionRange: '5–12 米'});
assert.equal(raw.read(10001).motion, '7.0 米');
assert.equal(raw.read(16000).motion, '样本不足');
raw.sample(null, 17000);
assert.equal(raw.sample(coord(5), 18000).motion, '样本不足');
for (let i = 0; i <= 500; i++) track.add(coord(4 * i), 1000 * i);
assert.equal(track.accepted, 501);
assert.equal(track.points.length, 400);
assert.equal(track.meters.toFixed(1), '2000.0');

// A bad first fix must not block all subsequent recording or add a long straight line.
const cold = new Track();
cold.add(coord(10000), 0);
cold.add(coord(0), 1000);
cold.add(coord(1), 16000);
cold.add(coord(2), 17000);
cold.add(coord(5), 18000);
assert.equal(cold.segments, 2);
assert.equal(cold.meters.toFixed(1), '4.0');
assert.equal(cold.skipped.jump, 1);
assert.equal(cold.skipped.small, 1);

let page, listener, errorListener, pending, single, stopped = 0;
let now = 0, platform = 'android', reduced = false;
const timers = new Set();
Date.now = () => now;
global.setInterval = fn => { timers.add(fn); return fn; };
global.clearInterval = fn => timers.delete(fn);
function tick(ms) {
  now += ms;
  timers.forEach(fn => fn());
}

global.Page = definition => { page = definition; };
global.wx = {
  getDeviceInfo: () => ({platform}),
  getWindowInfo: () => ({pixelRatio: 2}),
  getSystemSetting: () => ({locationEnabled: true}),
  getAppAuthorizeSetting: () => ({locationAuthorized: 'authorized', locationReducedAccuracy: reduced}),
  getLocation: opts => { single = opts; },
  onLocationChange: callback => { listener = callback; },
  offLocationChange: callback => { assert.equal(callback, listener); listener = null; },
  onLocationChangeError: callback => { errorListener = callback; },
  offLocationChangeError: callback => { assert.equal(callback, errorListener); errorListener = null; },
  startLocationUpdate: opts => { pending = opts; },
  stopLocationUpdate: () => { stopped++; }
};
require(base + 'index.js');
const markup = fs.readFileSync(base + 'index.wxml', 'utf8');
for (const [, method] of markup.matchAll(/bindtap="([^"]+)"/g)) assert.equal(typeof page[method], 'function');
assert.match(markup, /id="trace"/);
assert.match(markup, /{{meters}}/);
const vertices = [];
const ctx = {
  scale() {}, clearRect() { vertices.length = 0; }, beginPath() {}, stroke() {}, fill() {}, arc() {},
  moveTo(x, y) { vertices.push([x, y]); }, lineTo(x, y) { vertices.push([x, y]); }
};
page.createSelectorQuery = () => ({
  select() { return this; }, fields() { return this; },
  exec(cb) { cb([{node: { getContext: () => ctx }, width: 320, height: 140}]); }
});
page.setData = function (values) {
  assert.doesNotMatch(JSON.stringify(values), /"latitude"|"longitude"/);
  Object.assign(this.data, values);
};
page.onLoad();
page.onShow();
page.onReady();
assert.doesNotMatch(page.data.permission, /精确位置|模糊位置/);
page.singleFix();
page.start();
assert.equal(pending, undefined);
assert.equal(single.type, 'gcj02');
assert.equal(single.isHighAccuracy, false);
single.success(coord(-250, 0, 7.8));
assert.match(page.data.single, /8 米/);
assert.equal(page.data.count, 0);

page.start();
assert.equal(pending.type, single.type);
pending.success();
tick(15000);
assert.match(page.data.warning, /15 秒/);
errorListener({errCode: 1234});
assert.match(page.data.error, /1234/);
const stale = listener;
const staleError = errorListener;
function send(point, delay = 1000) {
  tick(delay);
  listener(point);
}
send({ ...coord(0), speed: 2.75 });
assert.equal(page.data.firstDiff, '250.0 米');
assert.equal(page.data.speed, '2.75 m/s');
assert.equal(page.data.warning, '');
assert.equal(page.data.meters, '0.0');
send(coord(0));
send({latitude: 91, longitude: 0});
send({ ...coord(8), horizontalAccuracy: 70 });
send(coord(23000));
assert.deepEqual(page.data.skipped, { small: 1, invalid: 1, imprecise: 1, jump: 1 });
assert.equal(page.data.meters, '0.0');
send(coord(10));
send(coord(10, 10));
send(coord(0, 10));
send(coord(0));
assert.equal(page.data.count, 9);
assert.equal(page.data.changed, 5);
assert.equal(page.data.accepted, 5);
assert.equal(page.data.meters, '40.0');
assert.equal(page.data.currentDiff, '250.0 米');
assert.equal(page.data.speed, '未知');
assert.equal(page.data.interval, '1000 ms');
assert.equal(page.data.elapsed, '00:24');
assert.equal(vertices.length, 5);
assert.deepEqual(vertices[0], vertices[4]);
assert.ok(vertices[1][0] > vertices[0][0] && vertices[2][1] < vertices[1][1]);
console.log('Mock wx foreground trace:', page.data.accepted, 'vertices,', page.data.meters, 'm');
send(coord(23000), 16000);
assert.equal(page.data.segments, 2);
assert.equal(vertices.length, 1);
assert.equal(page.data.meters, '40.0');
send(coord(23005));
assert.equal(page.data.meters, '45.0');
page.onHide();
stale(coord(4000));
assert.equal(page.data.count, 11);
assert.equal(page.previous, null);
assert.equal(listener, null);
assert.equal(errorListener, null);
assert.equal(stopped, 1);
assert.equal(timers.size, 0);

platform = 'ios';
reduced = true;
page.onLoad();
page.onShow();
assert.match(page.data.permission, /模糊位置/);
page.start();
assert.equal(page.data.meters, '0.0');
assert.equal(page.data.firstDiff, '—');
assert.equal(page.data.raw.motion, '样本不足');
assert.equal(vertices.length, 0);
const lateStart = pending;
page.onHide();
page.start();
pending.success();
lateStart.success();
stale(coord(99));
staleError({errCode: 88});
assert.equal(page.data.active, true);
assert.equal(page.data.error, '');
assert.equal(page.data.count, 0);
assert.equal(stopped, 2);
page.stop();
page.clear();
assert.equal(page.track, null);
page.start();
page.onHide();
pending.success();
assert.equal(page.data.active, false);
assert.equal(listener, null);
page.start();
pending.fail({errMsg:'未授权'});
assert.equal(page.data.state,'未授权');
assert.equal(page.data.active, false);
assert.equal(timers.size, 0);
page.changeAccuracy({ detail: { value: true } });
page.singleFix();
assert.equal(single.isHighAccuracy, true);
assert.ok(single.highAccuracyExpireTime > 3000);
page.onUnload();
single.success({accuracy: 1});
assert.equal(page.data.single, '已取消');
assert.equal(page.track, null);
console.log('WeChat probe distance, gaps, drawing, precision and lifecycle tests passed (mock wx API).');
