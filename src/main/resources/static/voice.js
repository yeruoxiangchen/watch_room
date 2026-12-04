'use strict';
class RoomVoiceChat {
  constructor(send) {
    this.send=send;
    this.peers=new Map();
    this.generation=0;
    this.button=document.getElementById('voice-join');
    this.mute=document.getElementById('voice-mute');
    this.status=document.getElementById('voice-status');
    this.name=document.getElementById('voice-name');
    this.button.onclick=()=>this.ctx ? this.leave(true) : this.join();
    this.mute.onclick=()=>{
      const track=this.stream?.getAudioTracks()[0];
      if (!track) return;
      track.enabled=!track.enabled;
      this.mute.textContent=track.enabled?'关闭麦克风':'打开麦克风';
    };
    if (!window.isSecureContext) {
      document.getElementById('voice-secure').hidden=false;
      this.status.textContent='开麦需要在 HTTPS 或本机 localhost 打开房间。';
    }
  }
  async join() {
    const attempt=++this.generation;
    this.button.disabled=true;
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw Error('请使用安全入口打开房间并允许麦克风。');
      this.ctx=new AudioContext({sampleRate:16000,latencyHint:'interactive'});
      await this.ctx.resume();
      const stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true},video:false});
      if (attempt!==this.generation) {stream.getTracks().forEach(t=>t.stop()); return;}
      this.stream=stream;
      const ctx=this.ctx;
      await ctx.audioWorklet.addModule('/voice-capture.js');
      if (attempt!==this.generation) return;
      this.capture=new AudioWorkletNode(ctx,'watch-voice-capture');
      this.input=ctx.createMediaStreamSource(stream);
      this.input.connect(this.capture).connect(ctx.destination);
      this.capture.port.onmessage=({data})=>{
        if (!this.id || !stream.getAudioTracks()[0].enabled) return;
        const samples=btoa(String.fromCharCode(...new Uint8Array(data.buffer)));
        this.send({op:'voice_audio',samples});
      };
      stream.getAudioTracks()[0].onended=()=>this.leave(true,'麦克风已断开，可重新加入。');
      if (!this.send({op:'voice_join',name:this.name.value.trim()})) throw Error('房间连接中断，请重新加入。');
      this.status.textContent='正在加入语音…';
      this.timeout=setTimeout(()=>this.leave(true,'加入超时，请重试。'),8000);
    } catch(e) {
      if (attempt===this.generation) this.leave(true,e.name==='NotAllowedError'?'麦克风权限未开启，可在浏览器地址栏授权后重试。':e.message);
    }
  }
  leave(notify,reason='已退出语音') {
    ++this.generation;
    if(notify) this.send({op:'voice_leave'});
    clearTimeout(this.timeout);
    clearInterval(this.heartbeat);
    this.id=null;
    for (const track of this.stream?.getTracks()||[]) {track.onended=null; track.stop();}
    this.stream=null;
    if(this.capture) {this.capture.port.onmessage=null; this.capture.disconnect(); this.capture=null;}
    this.input?.disconnect(); this.input=null;
    this.ctx?.close().catch(()=>{}); this.ctx=null;
    this.peers.clear(); document.getElementById('voice-peers').replaceChildren();
    this.button.disabled=!window.isSecureContext; this.button.textContent='加入语音';
    this.name.disabled=false; this.mute.hidden=true; this.mute.textContent='关闭麦克风';
    this.status.textContent=reason;
  }
  receive(m) {
    if(!this.ctx) return;
    if(m.type==='voice_error') {this.leave(false,m.reason==='full'?'语音席位已满（8 人）。':'房间已过期。');return;}
    if(m.type==='voice_self') {
      clearTimeout(this.timeout);
      this.id=m.id; this.button.disabled=false; this.button.textContent='退出语音';
      this.mute.hidden=false; this.name.disabled=true;
      this.heartbeat=setInterval(()=>this.send({op:'voice_renew'}),8000);
    } else if(m.type==='voice_roster' && this.id) {
      const members=Object.values(m.members);
      for(const [id,p] of this.peers) if(!members.some(m=>m.id===id)) {
        p.gain.disconnect(); p.row.remove(); this.peers.delete(id);
      }
      for(const person of members) if(person.id!==this.id && !this.peers.has(person.id)) this.addPeer(person);
      this.status.textContent='语音已连接 · '+members.length+' 人';
    } else if(m.type==='voice_audio' && this.peers.has(m.from)) {
      const p=this.peers.get(m.from), ctx=this.ctx;
      const bytes=Uint8Array.from(atob(m.samples),c=>c.charCodeAt(0));
      const pcm=new Int16Array(bytes.buffer), buffer=ctx.createBuffer(1,pcm.length,16000);
      const output=buffer.getChannelData(0);
      for(let i=0;i<pcm.length;i++) output[i]=pcm[i]/32768;
      if(p.next>ctx.currentTime+.25) return;
      const clip=ctx.createBufferSource(); clip.buffer=buffer; clip.connect(p.gain);
      const start=p.next<ctx.currentTime ? ctx.currentTime+.06 : p.next;
      clip.start(start); p.next=start+buffer.duration;
    }
  }
  addPeer(person) {
    const key='watch:voice-volume:'+person.viewer;
    const row=document.createElement('label'), slider=document.createElement('input'), value=document.createElement('output');
    row.textContent=person.name+' '; slider.type='range'; slider.min=0; slider.max=100;
    slider.setAttribute('aria-label',person.name+'的语音音量');
    slider.value=localStorage.getItem(key)??100;
    const gain=this.ctx.createGain(); gain.connect(this.ctx.destination);
    const apply=()=>{gain.gain.value=Number(slider.value)/100; value.textContent=slider.value+'%';};
    apply(); slider.oninput=()=>{apply();localStorage.setItem(key,slider.value);};
    row.append(slider,value); document.getElementById('voice-peers').append(row);
    this.peers.set(person.id,{gain,row,next:0});
  }
}
