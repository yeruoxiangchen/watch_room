'use strict';
let youtubeLoading;
function loadYouTube() {
  if(window.YT?.Player) return Promise.resolve(window.YT);
  if(!youtubeLoading) youtubeLoading=new Promise((resolve,reject)=>{
    const tag=document.createElement('script');
    const fail=()=>{clearTimeout(timer);tag.remove();youtubeLoading=null;reject(Error('YouTube 播放器连接失败，请检查网络或重试。'));};
    const timer=setTimeout(fail,28000);
    window.onYouTubeIframeAPIReady=()=>{clearTimeout(timer);resolve(window.YT);};
    tag.onerror=fail; tag.src='https://www.youtube.com/iframe_api'; document.head.append(tag);
  });
  return youtubeLoading;
}
function youtubeId(source) {
  return /^https:\/\/www\.youtube\.com\/(?:watch\?v=|live\/)([\w-]{11})$/.exec(source)?.[1];
}
class RoomYouTube {
  constructor() {this.epoch=0;}
  close() {
    ++this.epoch;clearTimeout(this.watchdog);
    this.player?.destroy(); this.player=null; this.ready=false; this.active=false;
    this.failed=false; this.blocked=false; this.waitUntil=0; this.lastSeek=-Infinity; this.commandAt=0;
    $('yt-box').replaceChildren(); $('yt-box').hidden=true;
    $('yt-help').hidden=true;
  }
  error(text) {
    this.failed=true; this.ready=false; clearTimeout(this.watchdog);
    $('yt-error').textContent=text; $('yt-help').hidden=false; controls();
  }
  async open(id,isLive=false) {
    this.close(); this.active=true;this.isLive=isLive;
    const epoch=this.epoch;
    $('yt-original').href='https://www.youtube.com/watch?v='+id;
    $('yt-box').hidden=false;
    try {
      const YT=await loadYouTube();
      if(epoch!==this.epoch) return;
      const mount=document.createElement('div'); $('yt-box').append(mount);
      this.watchdog=setTimeout(()=>this.error('YouTube 未就绪，请检查此设备能否打开原站。'),28000);
      this.player=new YT.Player(mount,{width:'100%',height:'100%',videoId:id,
        playerVars:{playsinline:1,controls:isLive?1:0,disablekb:1,fs:0,origin:location.origin},
        events:{
          onReady:()=>{if(epoch!==this.epoch)return;clearTimeout(this.watchdog);this.failed=false;
            $('yt-help').hidden=true;this.ready=true;setFilmSound();align();controls();},
          onStateChange:event=>{
            if(epoch!==this.epoch || !this.ready || !ready || !state || pending || this.blocked) return;
            if(isLive || viewerRecovery.job)return;
            if(performance.now()<this.waitUntil || (state.hostOnly && !isHost())) return;
            if(event.data===2 && state.playing && !state.waitUntil) request('pause');
            if(event.data===1 && !state.playing && !state.waitUntil) request('play');
          },
          onAutoplayBlocked:()=>{if(epoch===this.epoch){this.blocked=true;controls();}},
          onError:e=>{if(epoch===this.epoch)this.error(({100:'该视频已移除或设为私享。',101:'片主禁止站外播放。',150:'片主禁止站外播放。',153:'YouTube 未接受当前站点的来源标识。'})[e.data] || 'YouTube 播放失败（'+e.data+'）。');}
        }});
    } catch(e) {if(epoch===this.epoch)this.error(e.message);}
  }
  liveSample() {
    const pos=this.position();
    if(!this.isLive || !this.ready || this.player.getPlayerState()!==1 || document.hidden || !(pos>0))return null;
    // Relative YouTube media time is shared only by viewers of this exact broadcast.
    return {instance:state.instance,frameAt:Math.round(clock()+timing.offset),kind:'youtube',program:Math.round(pos*1000)};
  }
  backToLive(){if(this.ready && this.duration()>0)this.player.seekTo(Math.max(0,this.duration()-1),true);}
  alignLive(now) {
    if(!this.ready)return;
    const paused=state.livePaused || state.gathering;
    const code=this.player.getPlayerState(), ts=performance.now();
    if(ts>this.commandAt && !this.blocked && (paused?code===1:code!==1 && code!==3)){
      this.commandAt=ts+1200;
      if(paused)this.player.pauseVideo();else this.player.playVideo();
    }
    const target=live.target;
    if(!paused && code===1 && target?.instance===state.instance && target.member!==party.member &&
        target.untilMs>now && target.program<1e12 && ts-this.lastSeek>3500){
      const goal=Math.min(this.duration(),(target.program+now-target.at)/1000);
      if(goal>this.position()+1.5){this.lastSeek=ts;this.player.seekTo(goal,true);}
    }
    liveStatus(paused?'已暂停':'直播中','YouTube 直播');
  }
  duration() {return this.ready ? this.player.getDuration() : 0;}
  position() {return this.ready ? this.player.getCurrentTime() : null;}
  align(now) {
    const d=this.duration(); if(!d)return;
    const target=Math.min(d,current()), pos=this.position(), playing=state.playing && now>=state.at && target<d;
    const code=this.player.getPlayerState();
    if((state.playing && code===0 && target>=d-.35) && performance.now()-endedReportAt>1500) {
      endedReportAt=performance.now();request('ended',undefined,{instance:state.instance,duration:d});
    }
    reportDuration();
    if(state.waitUntil && waitReported!==state.version) {waitReported=state.version;request('ready');}
    const ts=performance.now();
    if(Math.abs(pos-target)>(playing ? 0.85 : 0.35) && ts-this.lastSeek>900 && code!==3) {
      this.lastSeek=ts; this.waitUntil=ts+900; this.player.seekTo(target,true);
    }
    if(!this.blocked && ts>=(this.commandAt||0) && ((playing && code!==1 && code!==3) || (!playing && code===1))) {
      this.commandAt=ts+800;this.waitUntil=ts+900;
      if(playing)this.player.playVideo();else this.player.pauseVideo();
    }
    $('timeline').max=d; if(!dragging)$('timeline').value=pos;
    $('time').textContent=stamp(pos)+' / '+stamp(d);
    controls();
  }
}
