// Compare playback policies on an identical trace with independently known true time.
// This isolates the algorithm from browser decode time and machine contention.
const assert = require('node:assert/strict');
const {RoomClock, DriftControl} = require('../src/main/resources/static/playback-sync.js');
const delays = [[12,14],[15,10],[160,18],[10,10],[9,155],[13,16],[12,10],[11,13]];
function replay(filtered) {
  const timing = new RoomClock(), control = new DriftControl();
  let offset = 0, media = 0, rate = 1, seeks = 0, adjustedMs = 0;
  const drifts = [], clockErrors = [];
  for (let t=0;t<120000;t+=200) {
    if (t%1000===0) {
      const [up,down] = delays[(t/1000)%delays.length];
      const sent = t-up-down, server = sent+up+500;
      timing.observe(sent,t,server);
      offset = filtered ? timing.offset : server-(sent+t)/2;
      clockErrors.push(Math.abs(offset-500));
    }
    const observed = (t+offset-500)/1000-media;
    const stalled = t%30000>=20000 && t%30000<20800;
    let action;
    if (filtered) action=control.action(observed,t,false,stalled);
    else if (Math.abs(observed)>.35) action='seek';
    else action=Math.abs(observed)>.08 ? 1+.04*Math.sign(observed) : 1;
    if (action==='seek') {media+=observed; rate=1; seeks++;}
    else rate=action;
    drifts.push(Math.abs(t-media*1000));
    if (rate!==1) adjustedMs+=200;
    // A real player stall lasting 800ms every 30s, otherwise a 0.3% slow clock.
    if (!stalled) media+=.2*rate*.997;
  }
  const p95 = values=>Number(values.sort((a,b)=>a-b)[Math.ceil(.95*values.length)-1].toFixed(2));
  return {clock_error_p95_ms:p95(clockErrors),media_drift_p95_ms:p95(drifts),auto_seeks:seeks,changed_rate_s:adjustedMs/1000};
}
const old=replay(false), current=replay(true);
assert.ok(current.clock_error_p95_ms < old.clock_error_p95_ms);
const controller=new DriftControl();
assert.equal(controller.action(.5,0,false),1);
assert.equal(controller.action(.02,200,false),1);
assert.equal(controller.action(.6,400,true),'seek');
console.log(JSON.stringify({scope:'120s deterministic asymmetric RTT and stalls; simulated player',old,current}));
