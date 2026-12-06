'use strict';

const playbackFindings = {
  connecting: ['正在连接房间', ''],
  missing: ['房间已过期或不存在', '请检查邀请链接。'],
  disconnected: ['房间控制连接中断', '正在重连。'],
  controlSlow: ['房间控制响应较慢', '请稍候再试。'],
  empty: ['等待选片', ''],
  idle: ['等待播放', ''],
  blocked: ['浏览器等待播放授权', '请点击播放器的“开始观看”。'],
  external: ['平台播放器', '可在原站查看播放状态。'],
  source: ['片源加载失败', '请重试片源或切换线路。'],
  decodeError: ['播放器报告解码错误', '可尝试其他编码格式或播放线路。'],
  buffering: ['正在等待媒体数据', '可稍等片刻或降低画质。'],
  dropping: ['本机画面丢帧', '可降低画质或关闭其他程序。'],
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
      const button=this.panel.querySelector('button');
      button.textContent=ready?'反馈并保存诊断记录':'保存诊断记录';
      button.title=ready?'发送本标签页的播放状况，供管理员协助恢复，并下载本地记录。':'离线时仅下载本地记录。';
      this.panel.querySelector('.finding').textContent=action?label+'。'+action:label;
    }
  }
  download() {
    if(!this.sample)return;
    const report={schema:1,room,latest:this.sample,recovery:this.recovery,events:this.events,
      resolution:this.video.videoWidth?[this.video.videoWidth,this.video.videoHeight]:null};
    // The service logs the room, playback instance, member and node for this receipt.
    // Keep URLs, invitation credentials, chats and account details out of the report.
    report.member=party.member;
    if(ready)request('sync',undefined,{diagnosticReport:true, supportsRecovery:true, reportInstance:this.instance, finding:this.lastCode});
    const blob=new Blob([JSON.stringify(report,null,2)],{type:'application/json'});
    const url=URL.createObjectURL(blob);
    const link=document.createElement('a');
    link.href=url;link.download='watch-room-diagnostic-'+Date.now()+'.json';link.click();
    setTimeout(()=>URL.revokeObjectURL(url),3000);
  }
}
