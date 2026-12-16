// Run without a WeChat account: node tests/wechat_probe.test.js
const assert = require('node:assert/strict');
let page, listener, pending, single, stopped = 0;
global.Page = definition => { page = definition; };
global.wx = {
  getDeviceInfo: () => ({system: 'test'}),
  getLocation: opts => { single = opts; },
  onLocationChange: callback => { listener = callback; },
  offLocationChange: callback => { assert.equal(callback, listener); listener = null; },
  startLocationUpdate: opts => { pending = opts; },
  stopLocationUpdate: () => { stopped++; }
};
require('../tools/wechat-probe/pages/probe/index.js');
page.setData = function (values) { Object.assign(this.data, values); };
page.onLoad();
page.singleFix();
assert.equal(single.type, 'gcj02');
single.success({accuracy: 7.8});
assert.match(page.data.single, /8 米/);
page.start();
assert.equal(pending.type, single.type);
pending.success();
const stale = listener;
listener({latitude: 1, longitude: 2});
listener({latitude: 1, longitude: 2});
listener({latitude: 1, longitude: 2.5});
assert.equal(page.data.count, 3);
assert.equal(page.data.changed, 1);
page.onHide();
stale({latitude: 7, longitude: 8});
assert.equal(page.data.count, 3);
assert.equal(page.previous, null);
assert.equal(listener, null);
assert.equal(stopped, 1);
page.start();
page.onHide();
pending.success();
assert.equal(page.data.active, false);
assert.equal(listener, null);
page.start();
pending.fail({errMsg:'未授权'});
assert.equal(page.data.state,'未授权');
assert.equal(page.data.active, false);
page.singleFix();
page.onUnload();
single.success({accuracy: 1});
assert.equal(page.data.single, '已取消');
console.log('WeChat probe lifecycle tests passed (mock wx API).');
