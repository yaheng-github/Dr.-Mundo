// Only the page's foreground callbacks enter this recorder. Times are arrival times.
const RAD = Math.PI / 180;
const RADIUS = 6371000;
const GAP_MS = 15000;
const MAX_DRAWN = 400;

function valid(p) {
  return p && Number.isFinite(p.latitude) && Math.abs(p.latitude) <= 90 &&
    Number.isFinite(p.longitude) && Math.abs(p.longitude) <= 180;
}

function accuracy(p) {
  // Android may return 0 for verticalAccuracy. It is unrelated to horizontal motion.
  return [p.horizontalAccuracy, p.accuracy].find(n => Number.isFinite(n) && n > 0);
}

function distance(a, b) {
  const lat = (b.latitude - a.latitude) * RAD;
  const lng = (b.longitude - a.longitude) * RAD;
  const h = Math.sin(lat / 2) ** 2 +
    Math.cos(a.latitude * RAD) * Math.cos(b.latitude * RAD) * Math.sin(lng / 2) ** 2;
  return 2 * RADIUS * Math.asin(Math.sqrt(Math.min(h, 1)));
}

class Track {
  constructor() {
    this.points = [];
    this.meters = this.accepted = this.segments = 0;
    this.skipped = { invalid: 0, imprecise: 0, small: 0, jump: 0 };
  }

  add(point, now) {
    if (!valid(point)) return this.skip('invalid', '坐标无效');
    const precision = accuracy(point);
    if (precision > 50) return this.skip('imprecise', '水平误差超过 50 米');
    const last = this.points[this.points.length - 1];
    let note = '已取起点，等待移动';
    if (!last || now - this.lastGood > GAP_MS || now < this.lastGood) {
      if (last) note = '已另起一段，未跨中断计程';
      this.segments++;
      this.points = [];
    } else {
      const meters = distance(last, point);
      const threshold = Math.max(3, Math.min(10, (precision || 0) / 2));
      if (meters < threshold) {
        // Keep the distance anchor. A slow walk can accumulate several small steps.
        this.lastGood = now;
        return this.skip('small', '与上个轨迹点相距不足 ' + threshold.toFixed(1) + ' 米');
      }
      const seconds = Math.min(GAP_MS, now - last.time) / 1000;
      if (meters > 10 * seconds + 5) return this.skip('jump', '位移突增，已略过');
      this.meters += meters;
      note = '本次增加 ' + meters.toFixed(1) + ' 米';
    }
    this.lastGood = now;
    this.points.push({ latitude: point.latitude, longitude: point.longitude, time: now });
    if (this.points.length > MAX_DRAWN) this.points.shift();
    this.accepted++;
    return note;
  }

  skip(reason, message) {
    this.skipped[reason]++;
    return message;
  }
}

// Plot a local north-up sketch without sending the trace to a map service.
function draw(ctx, width, height, points) {
  ctx.clearRect(0, 0, width, height);
  if (!points.length) return;
  const origin = points[0];
  const xScale = RADIUS * RAD * Math.cos(origin.latitude * RAD);
  const xs = points.map(p => ((p.longitude - origin.longitude + 540) % 360 - 180) * xScale);
  const ys = points.map(p => (origin.latitude - p.latitude) * RAD * RADIUS);
  const left = Math.min(...xs), right = Math.max(...xs);
  const top = Math.min(...ys), bottom = Math.max(...ys);
  const scale = Math.min((width - 32) / Math.max(20, right - left),
    (height - 32) / Math.max(20, bottom - top));
  let x, y;
  ctx.beginPath();
  points.forEach((p, i) => {
    x = width / 2 + (xs[i] - (left + right) / 2) * scale;
    y = height / 2 + (ys[i] - (top + bottom) / 2) * scale;
    if (i) ctx.lineTo(x, y);
    else ctx.moveTo(x, y);
  });
  ctx.strokeStyle = '#087560';
  ctx.lineWidth = 3;
  ctx.lineJoin = 'round';
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(x, y, 5, 0, 2 * Math.PI);
  ctx.fillStyle = '#1461be';
  ctx.fill();
}

// Raw samples are separate from the filtered path. Never bridge an invalid fix.
class WindowStats {
  constructor() {
    this.recent = [];
  }

  sample(p, now) {
    const previous = this.recent[this.recent.length - 1];
    if (!valid(p)) this.recent.length = 0;
    else {
      const prev = previous && previous.time <= now ? previous : null;
      if (!prev) this.recent.length = 0;
      this.recent.push({ latitude: p.latitude, longitude: p.longitude, time: now,
        total: prev ? prev.total + distance(prev, p) : 0, precision: accuracy(p) });
    }
    return this.read(now);
  }

  read(now) {
    const points = this.recent;
    while (points.length && (now - points[0].time > 10000 || points[0].time > now)) points.shift();
    if (points.length < 2) return { step: '—', motion: '样本不足', travel: '—', precisionRange: '—' };
    const end = points[points.length - 1];
    const precisions = points.map(p => p.precision).filter(Number.isFinite);
    return {
      step: distance(points[points.length - 2], end).toFixed(1),
      motion: distance(points[0], end).toFixed(1) + ' 米',
      travel: (end.total - points[0].total).toFixed(1),
      precisionRange: precisions.length ? Math.round(Math.min(...precisions)) + '–' +
        Math.round(Math.max(...precisions)) + ' 米' : '—'
    };
  }
}

module.exports = { Track, WindowStats, distance, accuracy, draw, valid, GAP_MS };
