const { Track, WindowStats, distance, accuracy, draw, valid, GAP_MS } = require('./track');

function emptyStats() {
  return {
    count: 0, changed: 0, accepted: 0, segments: 0, meters: '0.0', elapsed: '00:00',
    interval: '—', precision: '—', note: '', warning: '', error: '',
    raw: new WindowStats().read(0), speed: '—', firstDiff: '—', currentDiff: '—',
    skipped: { invalid: 0, imprecise: 0, small: 0, jump: 0 }
  };
}

function precisionText(point) {
  const value = accuracy(point);
  return value ? Math.round(value) + ' 米' : '未知';
}

function elapsed(ms) {
  const seconds = Math.floor(Math.max(0, ms) / 1000);
  return [Math.floor(seconds / 60), seconds % 60].map(n => n < 10 ? '0' + n : n).join(':');
}

Page({
  data: Object.assign(emptyStats(), {
    platform: '', permission: '', single: '未测试', state: '未开始', highAccuracy: false,
    starting: false, active: false, getting: false, canvasError: false
  }),
  onLoad() {
    const info = wx.getDeviceInfo ? wx.getDeviceInfo() : wx.getSystemInfoSync();
    this.ios = info.platform === 'ios';
    this.setData({ platform: info.system || info.platform });
  },
  onShow() { this.permissions(); },
  permissions() {
    const system = wx.getSystemSetting ? wx.getSystemSetting() : {};
    const auth = wx.getAppAuthorizeSetting ? wx.getAppAuthorizeSetting() : {};
    const statuses = { authorized: '已允许', denied: '未允许', 'not determined': '待授权' };
    const labels = ['系统定位' + (system.locationEnabled === undefined ? '未知' :
      system.locationEnabled ? '已开' : '已关'), '微信定位' + (statuses[auth.locationAuthorized] || '未知')];
    if (this.ios && auth.locationAuthorized === 'authorized' &&
        typeof auth.locationReducedAccuracy === 'boolean') {
      labels.push(auth.locationReducedAccuracy ? '模糊位置' : '精确位置');
    }
    this.setData({ permission: labels.join(' · ') });
  },
  onReady() {
    this.createSelectorQuery().select('#trace').fields({ node: true, size: true }).exec(res => {
      if (this.unloaded) return;
      const view = res && res[0];
      if (!view || !view.node || !view.width || !view.height) {
        this.setData({ canvasError: true });
        return;
      }
      const info = wx.getWindowInfo ? wx.getWindowInfo() : wx.getSystemInfoSync();
      const ratio = info.pixelRatio || 1;
      view.node.width = view.width * ratio;
      view.node.height = view.height * ratio;
      this.ctx = view.node.getContext('2d');
      this.ctx.scale(ratio, ratio);
      this.width = view.width;
      this.height = view.height;
      this.redraw();
    });
  },
  redraw() {
    if (this.ctx) draw(this.ctx, this.width, this.height, this.track ? this.track.points : []);
  },
  changeAccuracy(event) {
    if (!this.session && !this.pending) this.setData({ highAccuracy: !!event.detail.value });
  },
  singleFix() {
    if (this.data.getting || this.data.active || this.data.starting) return;
    const token = this.pending = {};
    const t = Date.now();
    this.reference = null;
    this.setData({ getting: true, single: '请求中' });
    const finish = single => {
      if (token !== this.pending) return;
      clearTimeout(token.timer);
      this.pending = null;
      this.permissions();
      this.setData({ single, getting: false });
    };
    token.timer = setTimeout(() => finish('单次取点超过 20 秒，请核对位置授权'), 20000);
    const mode = this.data.highAccuracy ? '高精度请求' : '普通请求';
    wx.getLocation({
      type: 'gcj02',
      isHighAccuracy: this.data.highAccuracy,
      highAccuracyExpireTime: 5000,
      success: r => {
        if (token !== this.pending) return;
        if (!valid(r)) return finish('单次定位没有返回有效坐标');
        this.reference = { latitude: r.latitude, longitude: r.longitude, time: Date.now() };
        finish(mode + ' · ' + (Date.now() - t) + ' ms · 精度 ' + precisionText(r));
      },
      fail: err => finish(err.errMsg || '未取得位置')
    });
  },
  clear() {
    if (this.session || this.pending) return;
    this.track = this.reference = null;
    this.redraw();
    this.setData(Object.assign(emptyStats(), { state: '未开始', single: '未测试' }));
  },
  start() {
    if (this.session || this.pending) return;
    const session = this.session = { requested: Date.now(), window: new WindowStats() };
    if (this.reference && session.requested - this.reference.time <= 60000) {
      session.reference = this.reference;
    }
    this.reference = null;
    session.firstDiff = '—';
    this.track = new Track();
    this.redraw();
    this.setData(Object.assign(emptyStats(), { starting: true, state: '正在启动' }));
    this.listener = point => {
      if (session !== this.session) return;
      const now = Date.now();
      const last = this.previous;
      const moved = valid(point) && valid(last) &&
        (last.latitude !== point.latitude || last.longitude !== point.longitude);
      this.previous = valid(point) ? { latitude: point.latitude, longitude: point.longitude } : null;
      const track = this.track;
      const before = track.accepted;
      const note = track.add(point, now);
      const currentDiff = valid(point) && session.reference ?
        distance(session.reference, point).toFixed(1) + ' 米' : '—';
      if (session.firstDiff === '—') session.firstDiff = currentDiff;
      this.setData({
        count: this.data.count + 1, changed: this.data.changed + (moved ? 1 : 0),
        interval: session.last == null ? '—' : (now - session.last) + ' ms',
        precision: valid(point) ? precisionText(point) : '—',
        raw: session.window.sample(point, now),
        speed: point && Number.isFinite(point.speed) && point.speed >= 0 ? point.speed.toFixed(2) + ' m/s' : '未知',
        firstDiff: session.firstDiff, currentDiff,
        state: '已收到位置', note, warning: '', accepted: track.accepted,
        skipped: Object.assign({}, track.skipped), meters: track.meters.toFixed(1), segments: track.segments
      });
      session.last = now;
      if (before !== track.accepted) this.redraw();
    };
    wx.onLocationChange(this.listener);
    if (wx.onLocationChangeError && wx.offLocationChangeError) {
      this.errorListener = err => {
        if (session !== this.session) return;
        this.permissions();
        this.setData({ error: '最近一次持续定位错误码 ' + err.errCode });
      };
      wx.onLocationChangeError(this.errorListener);
    }
    this.timer = setInterval(() => {
      if (session !== this.session) return;
      const now = Date.now();
      const since = session.last == null ? session.requested : session.last;
      let warning = '';
      if (now - since >= GAP_MS) {
        warning = this.data.starting ? '启动尚未完成，请检查授权提示' :
          '已有 ' + Math.floor((now - since) / 1000) + ' 秒没有位置回调，静止时也可能出现';
      }
      this.setData({ elapsed: elapsed(now - session.requested), warning, raw: session.window.read(now) });
    }, 1000);
    wx.startLocationUpdate({
      type: 'gcj02',
      success: () => {
        if (session !== this.session) {
          if (!this.session) wx.stopLocationUpdate({});
          return;
        }
        this.permissions();
        this.setData({ state: this.data.count ? '已收到位置' : '等待首个位置', active: true, starting: false });
      },
      fail: err => {
        if (session !== this.session) return;
        this.permissions();
        this.stop(err.errMsg || '启动失败');
      }
    });
  },
  stop(reason) {
    const running = this.session;
    if (!running && !this.pending) return;
    if (this.pending) clearTimeout(this.pending.timer);
    this.pending = this.session = this.previous = null;
    clearInterval(this.timer);
    if (this.listener) wx.offLocationChange(this.listener);
    if (this.errorListener) wx.offLocationChangeError(this.errorListener);
    this.listener = this.errorListener = null;
    if (running) wx.stopLocationUpdate({});
    this.setData({
      state: typeof reason === 'string' ? reason : '已停止',
      elapsed: running ? elapsed(Date.now() - running.requested) : this.data.elapsed,
      single: this.data.getting ? '已取消' : this.data.single,
      active: false, starting: false, getting: false
    });
  },
  onHide() { this.stop('已离开前台，监听结束'); },
  onUnload() {
    this.unloaded = true;
    this.stop();
    this.track = this.ctx = this.reference = null;
  }
});
