// Executed in the browser's isolated world, or in a dedicated WebView2 player.
// Only playback measurements and transport commands cross the room boundary.
function nativeMedia(action,options={}) {
  const video=[...document.querySelectorAll('video')].filter(v=>v.isConnected && v.clientWidth && v.clientHeight)
    .sort((a,b)=>b.clientWidth*b.clientHeight-a.clientWidth*a.clientHeight)[0];
  if(!video)return {waiting:true};
  let anchor=video.getStartDate?.()?.getTime();
  const ranges=video.seekable, end=ranges.length?ranges.end(ranges.length-1):null;
  if(action==='control') {
    if(options.pause && !video.paused) video.pause();
    if(options.play && video.paused) video.play().catch(()=>{});
    if(options.edge && Number.isFinite(end)) video.currentTime=Math.max(ranges.start(ranges.length-1),end-.4);
    if(Number.isFinite(options.delay) && Number.isFinite(end) && end-video.currentTime>options.delay+1.5) {
      const point=end-Math.max(.5,options.delay);
      if(point>=ranges.start(ranges.length-1))video.currentTime=point;
    }
    if(Number.isFinite(options.program) && Number.isFinite(anchor)) {
      const target=(options.program-anchor)/1000;
      for(let i=0;i<ranges.length;i++)
        if(target>video.currentTime+.8 && target>=ranges.start(i) && target<ranges.end(i)-.1)video.currentTime=target;
    }
    if(Number.isFinite(options.volume))video.volume=Math.max(0,Math.min(1,options.volume));
    if(typeof options.muted==='boolean')video.muted=options.muted;
  }
  const now=performance.now(), bytes=video.webkitVideoDecodedByteCount, last=video.__watchBytes;
  if(Number.isFinite(bytes) && (!last || now-last.time>=1500)) {
    video.__watchBytes={time:now,bytes,rate:last && bytes>last.bytes?(bytes-last.bytes)*8/(now-last.time):null};
  }
  const rect=video.getBoundingClientRect(), clamp=n=>Math.max(0,Math.min(100,n));
  const crop=[rect.top/innerHeight,1-rect.right/innerWidth,1-rect.bottom/innerHeight,rect.left/innerWidth].map(n=>clamp(100*n));
  return {crop,position:video.currentTime,paused:video.paused,ready:video.readyState>=2,width:video.videoWidth,height:video.videoHeight,
    lag:Number.isFinite(end) && end-video.currentTime>=0 && end-video.currentTime<90?end-video.currentTime:null,kbps:video.__watchBytes?.rate??null,program:Number.isFinite(anchor)?anchor+video.currentTime*1000:null,
    at:Date.now()};
}
