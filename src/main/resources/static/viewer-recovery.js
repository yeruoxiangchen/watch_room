'use strict';

// A command is received alongside the authoritative snapshot for this exact socket.
// Each result is returned on this socket's ordinary sync traffic until the node consumes it.
class ViewerRecovery {
  constructor() {
    this.job=null;
    this.ack=null;
    this.prompt=document.getElementById('recovery-prompt');
    this.button=this.prompt.querySelector('button');
  }
  reset() {
    clearInterval(this.timer);
    if(this.frameId!=null)film.cancelVideoFrameCallback(this.frameId);
    this.frameId=null;this.job=null;this.ack=null;this.prompt.hidden=true;
  }
  report(status,terminal=false,evidence) {
    if(!this.job)return;
    this.ack={id:this.job.id,status,evidence};
    if(terminal){
      clearInterval(this.timer);
      if(this.frameId!=null)film.cancelVideoFrameCallback(this.frameId);
      this.frameId=null;this.prompt.hidden=true;this.job=null;
    }
    request('sync');
  }
  receive(command,serverNow,consumed) {
    if(consumed && consumed===this.ack?.id && !this.job)this.ack=null;
    if(this.job && this.job.instance!==state.instance)this.report('stale',true);
    if(!command || command.member!==party.member || command.instance!==state.instance ||
        command.until<=serverNow || command.id===this.ack?.id)return;
    this.reset();this.job=command;this.startTime=performance.now();
    this.end=this.startTime+Math.min(100000,command.until-serverNow);
    this.clicked=false;this.frameSeen=false;this.baseline=null;
    this.report('received');
    this.timer=setInterval(()=>this.observe(),250);
    if(!state.source || state.gathering || cast.publishing){this.report('unsupported',true);return;}
    if(command.action==='signin'){
      if(biliPlayer.base && $('bili-source').value!=='host' && location.protocol==='https:'){
        this.ask('播放平台需要重新登录','绑定我的 B 站账号',async()=>{
          const id=command.id;
          if(await biliPlayer.bind() && this.job?.id===id)this.beginVerification();
        });
      }else if(personal.enabled && !cast.watching){
        this.ask('请在自己的平台窗口登录并恢复播放','打开原站播放器',()=>{personal.open();this.beginVerification();});
      }else this.report('unsupported',true);
      return;
    }
    if(state.embed || biliPlayer.external || personal.enabled || (cast.watching && command.action!=='resume')){
      this.report('unsupported',true);return;
    }
    if(command.action==='resume'){
      this.askPlay();return;
    }
    this.beginVerification();
    if(command.action==='reload'){
      if(cast.watching){this.report('unsupported',true);return;}
      if(biliPlayer.base)biliPlayer.reload($('bili-quality').value || undefined);
      else if(personal.guest)personal.guests($('guest-quality').selectedOptions[0]?.textContent);
      else if(yt.active)yt.open(youtubeId(state.source),!!state.liveHls);
      else if(state.liveHls)live.open(state.liveUrl || state.source,state.instance);
      else {film.src=state.source;film.load();}
    }
    reposition=true;driftControl.reset();
    if(command.action==='resync' && yt.ready && !state.liveHls)yt.player.seekTo(Math.min(current(),yt.duration()),true);
    align();
  }
  ask(label,button,callback) {
    this.prompt.querySelector('span').textContent=label;
    this.button.textContent=button;
    this.button.onclick=()=>{if(this.job && this.job.instance===state.instance && performance.now()<this.end)callback();};
    this.prompt.hidden=false;this.report('waiting_user');
  }
  askPlay() {
    this.ask('管理员协助恢复当前设备的播放','继续观看',()=>{
      this.beginVerification();
      if(state.liveHls ? state.livePaused : !state.playing)return;
      if(cast.watching){cast.play();return;}
      if(yt.active){yt.blocked=false;yt.player?.playVideo();return;}
      localPlayBlocked=false;film.play().catch(()=>{localPlayBlocked=true;});
    });
  }
  beginVerification() {
    this.clicked=true;this.prompt.hidden=true;this.baseline=null;
    if(!yt.active && !personal.enabled && !cast.watching && film.requestVideoFrameCallback && this.frameId==null){
      this.frameId=film.requestVideoFrameCallback(()=>{this.frameId=null;this.frameSeen=true;});
    }
  }
  observe() {
    const job=this.job;
    if(!job)return;
    if(state?.instance!==job.instance){this.report('stale',true);return;}
    const t=performance.now();
    if(t>=this.end){this.report('timeout',true);return;}
    if(!this.clicked)return;
    if(t-this.startTime>5000 && (yt.failed || (!yt.active && !personal.enabled && !cast.watching && (film.error || live.error)))){
      this.report('failed',true);return;
    }
    const running=state.liveHls ? !state.livePaused : state.playing && clock()+timing.offset>=state.at;
    if(running && (localPlayBlocked || yt.blocked) && this.prompt.hidden){
      this.clicked=false;this.askPlay();return;
    }
    let pos,paused,hasFrame;
    if(personal.enabled){
      const stats=personal.stats;
      if(!stats?.ready || !personal.started || Date.now()-stats.at>3000)return;
      pos=stats.position;paused=stats.paused;hasFrame=stats.width>0 && Number.isFinite(pos);
    }else if(yt.active){
      if(!yt.ready)return;
      pos=yt.position();const code=yt.player.getPlayerState();paused=code!==1;hasFrame=code===1 || code===2;
    }else{
      const video=cast.watching?cast.video:film;
      pos=video.currentTime;paused=video.paused;
      hasFrame=video.videoWidth>0 && video.readyState>=2 && !video.seeking && !video.error;
      if(job.action==='reload' && video.requestVideoFrameCallback && !this.frameSeen)hasFrame=false;
    }
    let driftMs=state.liveHls?null:Math.round(1000*(pos-Math.min(current(),mediaDuration())));
    let aligned=state.liveHls || Math.abs(driftMs)<=350;
    if(state.liveHls && job.action==='resync'){
      const now=clock()+timing.offset, target=live.target;
      const sample=yt.active?yt.liveSample():live.sample(timing.offset)||personal.guestEdge(timing.offset);
      const comparable=target?.instance===state.instance && target.untilMs>now && sample && (target.kind||'pdt')===(sample.kind||'pdt');
      driftMs=comparable?Math.round(sample.program-target.program-sample.frameAt+target.at):null;
      aligned=comparable && Math.abs(driftMs)<=1500;
    }
    if(!hasFrame || !aligned || !Number.isFinite(pos) || paused===running){
      this.baseline=null;return;
    }
    if(!this.baseline){this.baseline={t,pos};return;}
    const windowMs=Math.round(t-this.baseline.t), advanceMs=Math.round(1000*(pos-this.baseline.pos));
    if(windowMs>=750 && (!running || advanceMs>=350)) {
      this.report('verified',true,{version:state.version,positionMs:Math.round(pos*1000),driftMs,windowMs,advanceMs,running});
    }
  }
}
