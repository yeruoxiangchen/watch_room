'use strict';
// Keep a short window so a route change can displace old low-latency measurements.
class RoomClock {
  constructor() { this.reset(); }
  reset() { this.samples = []; this.offset = 0; this.rtt = null; }
  observe(start, end, server) {
    const rtt = end - start;
    if (rtt < 0 || rtt > 2000) return;
    this.rtt = rtt;
    this.samples.push({rtt, offset: server - (start + end) / 2});
    if (this.samples.length > 8) this.samples.shift();
    const best = this.samples.slice().sort((a,b) => a.rtt-b.rtt).slice(0,3);
    const offsets = best.map(s => s.offset).sort((a,b) => a-b);
    this.offset = offsets[Math.floor((offsets.length-1)/2)];
  }
}

class DriftControl {
  constructor() { this.reset(); }
  reset() { this.direction = 0; this.since = 0; this.correcting = false; this.buffering = false; }
  action(drift, now, reposition, buffering = false) {
    if (buffering && !reposition) {
      this.reset(); this.buffering = true;
      return 1;
    }
    const resumed = this.buffering;
    this.buffering = false;
    const error = Math.abs(drift), sign = Math.sign(drift);
    if ((reposition && error > 0.08) || (resumed && error > 0.35)) { this.reset(); return 'seek'; }
    if (error < 0.04) { this.reset(); return 1; }
    if (sign !== this.direction || (!this.correcting && error < 0.08)) {
      this.direction = sign; this.since = now; this.correcting = false;
    }
    if (!this.correcting && now - this.since < 300) return 1;
    if (error > 0.35) { this.reset(); return 'seek'; }
    this.correcting = true;
    return 1 + sign * 0.04;
  }
}
if (typeof module !== 'undefined') module.exports = {RoomClock, DriftControl};
