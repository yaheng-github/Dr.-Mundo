// Standalone test project. No network calls, coordinate logs or persistent storage.
Page({
  data: {
    platform: '', single: '未测试', state: '未监听', count: 0, changed: 0,
    interval: '—', precision: '—', starting: false, active: false, getting: false
  },
  onLoad() {
    const info = wx.getDeviceInfo ? wx.getDeviceInfo() : wx.getSystemInfoSync();
    this.setData({ platform: info.system || info.platform });
  },
  singleFix() {
    if (this.data.getting || this.data.active || this.data.starting) return;
    const token = this.pending = {};
    const t = Date.now();
    this.setData({ getting: true, single: '请求中' });
    const finish = single => {
      if (token === this.pending) this.setData({ single, getting: false });
    };
    wx.getLocation({
      type: 'gcj02',
      success: r => finish('成功 · ' + (Date.now() - t) + ' ms · 精度 ' + this.accuracy(r)),
      fail: err => finish(err.errMsg || '未取得位置')
    });
  },
  accuracy(r) {
    return Number.isFinite(r.accuracy) ? Math.round(r.accuracy) + ' 米' : '未知';
  },
  start() {
    if (this.data.starting || this.data.active || this.data.getting) return;
    const session = this.session = {};
    this.setData({ starting: true, state: '启动中', count: 0, changed: 0, interval: '—', precision: '—' });
    this.listener = point => {
      if (session !== this.session) return;
      const now = Date.now();
      const last = this.previous;
      const moved = last && (last.lat !== point.latitude || last.lng !== point.longitude);
      this.previous = { lat: point.latitude, lng: point.longitude, time: now };
      this.setData({
        count: this.data.count + 1, changed: this.data.changed + (moved ? 1 : 0),
        interval: last ? (now - last.time) + ' ms' : '—', precision: this.accuracy(point)
      });
    };
    wx.onLocationChange(this.listener);
    wx.startLocationUpdate({
      type: 'gcj02',
      success: () => {
        if (session !== this.session) {
          if (!this.session) wx.stopLocationUpdate({});
          return;
        }
        this.setData({ state: '前台监听中', active: true, starting: false });
      },
      fail: err => {
        if (session === this.session) this.stop(err.errMsg || '启动失败');
      }
    });
  },
  stop(reason) {
    this.pending = null;
    const running = this.session;
    this.session = this.previous = null;
    if (this.listener) wx.offLocationChange(this.listener);
    this.listener = null;
    if (running) wx.stopLocationUpdate({});
    this.setData({
      state: typeof reason === 'string' ? reason : '已停止',
      single: this.data.getting ? '已取消' : this.data.single,
      active: false, starting: false, getting: false
    });
  },
  onHide() { this.stop(); },
  onUnload() { this.stop(); }
});
