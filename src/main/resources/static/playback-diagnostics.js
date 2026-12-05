'use strict';

const playbackFindings = {
  connecting: ['正在连接房间', '等待服务端首次返回房间状态。'],
  missing: ['房间已过期或不存在', '请检查邀请链接。'],
  disconnected: ['房间控制连接中断', '正在重连。已经缓冲的画面可能仍能播放。'],
  controlSlow: ['房间控制响应较慢', '播放或暂停指令可能延迟，请查看往返和服务端耗时。'],
  empty: ['等待选片', ''],
  idle: ['等待播放', ''],
  blocked: ['浏览器等待播放授权', '请点击播放器的“开始观看”。'],
  external: ['平台播放器', '可以检查房间连接，画面和缓冲由平台播放器管理。'],
  source: ['片源加载失败', '请重试片源或切换线路。'],
  decodeError: ['播放器报告解码错误', '可尝试其他编码格式或播放线路。'],
  buffering: ['正在等待媒体数据', '播放位置附近的缓冲不足。可等待加载，或在片源支持时降低画质。'],
  dropping: ['本机画面丢帧', '播放位置已有缓冲，但画面仍在丢帧。可降低画质或关闭占用较高的程序。'],
  seeking: ['正在定位画面', ''],
  observing: ['正在采样', ''],
  playing: ['播放正常', '']
};

function bufferAhead(video) {
  for (let i=0; i<video.buffered.length; i++) {
    if (video.buffered.start(i)<=video.currentTime+.04 && video.buffered.end(i)>=video.currentTime)
      return video.buffered.end(i)-video.currentTime;
  }
  return 0;
}

class PlaybackDiagnostics {
  constructor(video, panel) {
    this.video=video;
    this.panel=panel;
    this.events=[];
    this.instance=null;
    this.disconnectedAt=null;
    this.recovery=null;
    this.receipt=null;
    this.sample=null;
    this.lastCode=null;
    this.lastAckAt=null;
    panel.querySelector('button').onclick=()=>this.download();
  }
  acknowledge(rtt, serverMs, node) {
    this.receipt={rttMs:Math.max(0,Math.round(rtt)),serverMs,node};
    this.lastAckAt=performance.now();
  }
  remember(kind, details) {
    this.events.push({at:new Date().toISOString(),kind,instance:this.instance,...details});
    if(this.events.length>32)this.events.shift();
  }
  disconnected() {
    if(this.disconnectedAt===null) {
      this.disconnectedAt=performance.now();
      this.remember('disconnect',{node:this.receipt?.node});
    }
    this.lastAckAt=null;
  }
  connected(node) {
    if(this.disconnectedAt===null)return;
    this.recovery={at:new Date().toISOString(),ms:Math.round(performance.now()-this.disconnectedAt),node};
    this.remember('reconnected',this.recovery);
    this.disconnectedAt=null;
  }
  observe({state,ready,terminal,external,blocked,sourceError,node,outstandingMs}) {
    const now=performance.now();
    const v=this.video;
    if(this.instance!==state?.instance) {
      this.instance=state?.instance;
      this.frames=null;
      this.starvedSince=null;
      this.lastCode=null;
    }
    const native=!!state?.source && !external;
    const active=state && !state.gathering && !state.waitUntil &&
      (state.liveHls ? !state.livePaused : state.playing);
    const running=ready && native && active && !blocked && !v.seeking && !v.ended && !document.hidden;
    const ahead=native?bufferAhead(v):null;
    if(running && v.readyState<3 && ahead<.5) this.starvedSince??=now;
    else this.starvedSince=null;
    const q=running?v.getVideoPlaybackQuality?.():null;
    if(!q)this.frames=null;
    if(q && (!this.frames || q.totalVideoFrames<this.frames.total || this.frames.at<now-8000))
      this.frames={at:now,total:q.totalVideoFrames,dropped:q.droppedVideoFrames,window:null};
    if(q && now-this.frames.at>=2000) {
      const total=q.totalVideoFrames-this.frames.total, dropped=q.droppedVideoFrames-this.frames.dropped;
      this.frames={at:now,total:q.totalVideoFrames,dropped:q.droppedVideoFrames,window:{total,dropped}};
    }
    const frames=this.frames?.window;
    const freshAck=this.lastAckAt!==null && now-this.lastAckAt<12000;
    let code;
    if (terminal) code='missing';
    else if (!ready) code=this.disconnectedAt!==null?'disconnected':'connecting';
    else if (outstandingMs>=3000 || (freshAck && this.receipt.rttMs>=1000)) code='controlSlow';
    else if (!state?.source) code='empty';
    else if (blocked) code='blocked';
    else if (external) code='external';
    else if (v.error?.code===3) code='decodeError';
    else if (sourceError || v.error) code='source';
    else if (!active || v.ended) code='idle';
    else if (v.seeking) code='seeking';
    else if (this.starvedSince!==null && now-this.starvedSince>=1500) code='buffering';
    else if (ahead>=.5 && frames?.total>=12 && frames.dropped/frames.total>=.1) code='dropping';
    else if (!running || v.paused || v.readyState<3) code='observing';
    else code='playing';

    this.sample={at:new Date().toISOString(),instance:this.instance,node,code,
      bufferSeconds:ahead===null?null:Number(ahead.toFixed(2)),frames:frames??null,
      control:freshAck?this.receipt:null,awaitingAckMs:Math.round(outstandingMs)};
    if(code!==this.lastCode) {
      this.remember('status',this.sample);
      this.lastCode=code;
    }
    const [label,action]=playbackFindings[code];
    this.panel.dataset.finding=code;
    if(this.panel.open) {
      const rows=[label,action];
      if(ahead!==null)rows.push('缓冲 '+ahead.toFixed(1)+' 秒');
      if(frames)rows.push('近窗丢帧 '+frames.dropped+' / '+frames.total);
      if(freshAck)rows.push('控制往返 '+this.receipt.rttMs+' ms（服务端读取房间状态 '+this.receipt.serverMs+' ms）');
      if(this.recovery)rows.push('最近重连 '+this.recovery.at.slice(11,19)+' UTC，耗时 '+this.recovery.ms+' ms');
      this.panel.querySelector('.finding').textContent=rows.filter(Boolean).join(' · ');
    }
  }
  download() {
    if(!this.sample)return;
    const report={schema:1,room,latest:this.sample,recovery:this.recovery,events:this.events};
    // The service logs the room, playback instance, member and node for this receipt.
    // Keep URLs, invitation credentials, chats and account details out of the report.
    report.member=party.member;
    if(ready)request('sync',undefined,{diagnosticReport:true});
    const blob=new Blob([JSON.stringify(report,null,2)],{type:'application/json'});
    const url=URL.createObjectURL(blob);
    const link=document.createElement('a');
    link.href=url;link.download='watch-room-diagnostic-'+Date.now()+'.json';link.click();
    setTimeout(()=>URL.revokeObjectURL(url),3000);
  }
}
