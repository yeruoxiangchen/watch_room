'use strict';

// These vendor distributions expect classic-script globals. Share concurrent loads and allow retries.
function playerLibrary(path, exported) {
  let pending;
  return () => {
    if (window[exported]) return Promise.resolve(window[exported]);
    if (!pending) pending=new Promise((resolve,reject)=>{
      const script=document.createElement('script');
      script.src=path;
      const finish=()=>{
        script.remove();
        pending=null;
        if (window[exported]) resolve(window[exported]);
        else reject(new Error('播放器组件加载失败，请重试。'));
      };
      script.onload=script.onerror=finish;
      document.head.append(script);
    });
    return pending;
  };
}
const loadHlsPlayer=playerLibrary('/vendor/hls.js-1.7.4/hls.light.min.js','Hls');
const loadDashPlayer=playerLibrary('/vendor/dashjs-5.1.0/dash.all.min.js','dashjs');

// A frame's PDT and its presentation timestamp describe what a viewer has
// actually seen. A playlist edge or the end of a buffer is not a frame sample.
class RoomLiveHls {
  constructor(video) { this.video = video; this.generation=0; }
  close() {
    ++this.generation;
    if (this.callback != null) this.video.cancelVideoFrameCallback(this.callback);
    this.callback = null;
    this.player?.destroy();
    this.player = this.frame = this.target = this.instance = null;
    this.fragmentHistory = [];
    this.seeks = 0;
    this.lastSeek = -Infinity;
    this.error = '';
    this.video.playbackRate = 1;
  }
  async open(source, instance, onPlayingFragment) {
    this.close();
    this.instance = instance;
    const generation=this.generation;
    let Hls;
    try { Hls=await loadHlsPlayer(); }
    catch (error) {
      if (generation!==this.generation) return;
      if (!this.video.canPlayType('application/vnd.apple.mpegurl')) { this.error=error.message; return; }
    }
    if (generation!==this.generation) return;
    if (Hls?.isSupported()) {
      const hls = this.player = new Hls({maxLiveSyncPlaybackRate:1, backBufferLength:30});
      // A short live manifest can evict a fragment before a slow viewer displays
      // it. FRAG_BUFFERED carries the media timeline adjusted by the demuxer.
      hls.on(Hls.Events.FRAG_BUFFERED, (_, {frag}) => {
        if (frag.type !== 'main' || !Number.isFinite(frag.programDateTime)) return;
        this.fragmentHistory = this.fragmentHistory.filter(f =>
          !(f.cc === frag.cc && f.sn === frag.sn));
        const {cc,sn,start,duration,programDateTime}=frag;
        this.fragmentHistory.push({cc,sn,start,duration,programDateTime});
        if (this.fragmentHistory.length > 128) this.fragmentHistory.shift();
      });
      if(onPlayingFragment)hls.on(Hls.Events.FRAG_CHANGED,(_, {frag})=>{
        if(this.player===hls && frag.type==='main')onPlayingFragment(frag);
      });
      hls.on(Hls.Events.ERROR, (_, error) => {
        if (error.fatal) this.error = '直播加载失败，请检查播放列表、分片和跨域设置。';
      });
      hls.on(Hls.Events.LEVEL_LOADED, (_, data) => {
        if (!data.details.live) this.error = '这是点播列表，请按普通视频导入。';
      });
      hls.loadSource(source);
      hls.attachMedia(this.video);
    } else if (this.video.canPlayType('application/vnd.apple.mpegurl')) {
      this.video.src = source;
    } else {
      this.error = '此浏览器不支持 HLS 播放。';
    }
    if (!this.video.requestVideoFrameCallback) return;
    const observe = (_, metadata) => {
      const media = metadata.mediaTime;
      const coversFrame = f => media >= f.start && media < f.start + f.duration;
      const fragment = this.fragmentHistory.findLast(coversFrame) ||
        this.player?.latestLevelDetails?.fragments.find(coversFrame);
      let program = null;
      if (fragment && Number.isFinite(fragment.programDateTime))
        program = fragment.programDateTime + (media - fragment.start) * 1000;
      if (!this.player) {
        const origin = this.video.getStartDate?.()?.getTime();
        if (Number.isFinite(origin)) program = origin + media * 1000;
      }
      this.frame = {program, media, at:performance.timeOrigin + metadata.expectedDisplayTime};
      this.callback = this.video.requestVideoFrameCallback(observe);
    };
    this.callback = this.video.requestVideoFrameCallback(observe);
  }
  returnToLive() {
    const v = this.video, ranges = v.seekable;
    this.frame = this.target = null;
    const position = this.player?.liveSyncPosition;
    if (Number.isFinite(position)) v.currentTime = position;
    else if (ranges.length) {
      const last = ranges.length - 1;
      v.currentTime = Math.max(ranges.start(last), ranges.end(last) - 2);
    }
  }
  sample(offset) {
    const f = this.frame, v = this.video;
    if (!f || !Number.isFinite(f.program) || clock()-f.at > 500 || document.hidden ||
        v.paused || v.seeking || v.readyState < 2 || v.ended || this.error) return null;
    return {instance:this.instance, program:Math.round(f.program), frameAt:Math.round(f.at+offset)};
  }
  align(now, member) {
    const v = this.video, f = this.frame, target = this.target;
    if (!target || target.instance !== this.instance || target.untilMs <= now || target.member === member ||
        !this.sample(timing.offset)) {
      v.playbackRate = 1;
      return;
    }
    const goal = target.program + now-target.at;
    const ahead = (goal - f.program - (clock()-f.at)*v.playbackRate) / 1000;
    v.playbackRate = ahead > .15 ? 1.06 : 1;
    if (ahead < .8 || performance.now()-this.lastSeek < 1000) return;
    // Map the goal through its own fragment, including after a discontinuity.
    const fragments = this.player?.latestLevelDetails?.fragments;
    const coversGoal = x => Number.isFinite(x.programDateTime) &&
      goal >= x.programDateTime && goal < x.programDateTime + x.duration*1000;
    const frag = this.fragmentHistory.findLast(coversGoal) || fragments?.find(coversGoal);
    if (this.player && !frag) return;
    const media = frag ? frag.start + (goal-frag.programDateTime)/1000 : f.media+(goal-f.program)/1000;
    for (let i=0;i<v.buffered.length;i++) {
      if (media < v.buffered.start(i) || media+.08 > v.buffered.end(i)) continue;
      if (media <= v.currentTime) return;
      this.lastSeek = performance.now();
      this.seeks++;
      v.playbackRate = 1;
      v.currentTime = media;
      return;
    }
  }
}
