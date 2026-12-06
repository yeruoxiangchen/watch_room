'use strict';

// The room socket exchanges addressed SDP. Each viewer receives their own WebRTC connection.
class HostCast {
  constructor() {
    this.peers=new Map();
    this.video=$('host-video');
    this.available='';this.publishing='';this.watching='';this.generation=0;
    $('cast-start').onclick=()=>this.start();
    $('cast-stop').onclick=()=>this.stop();
    $('cast-source').onchange=e=>e.target.value==='host'?this.join():this.leave();
    $('cast-play').onclick=()=>this.play();
    this.video.onloadedmetadata=()=>{this.play();updatePip();};
    this.video.onplaying=()=>{if(this.watching)this.note('正在观看房主画面');};
    this.heartbeat=setInterval(()=>{
      if(this.publishing || this.watching)this.send('cast_renew',this.publishing || this.watching);
    },5000);
    window.addEventListener('pagehide',()=>this.reset());
  }
  note(text){$('cast-note').textContent=text;}
  send(op,cast,more={}){
    if(socket?.readyState!==WebSocket.OPEN || !state)return false;
    socket.send(JSON.stringify({op,cast,instance:state.instance,...more}));return true;
  }
  draw(){
    const host=!!isHost();
    $('host-cast').hidden=!state?.liveHls;
    $('cast-start').hidden=!host || !!this.publishing;
    $('cast-input-label').hidden=!host || !!this.publishing;
    $('cast-start').disabled=!!this.picking || !ready;
    $('cast-stop').hidden=!this.publishing;
    const choice=$('cast-choice');
    const quick=$('shared-screen-picker');
    // Bilibili can grant its stream without the host publishing a WebRTC screen.
    const bili=!!state?.source?.match(/^https:\/\/(live|www)\.bilibili\.com\//);
    const parent=this.watching || (!bili && !host && this.available)?quick:$('host-cast');
    if(choice.parentElement!==parent)parent.prepend(choice);
    choice.hidden=host || !state?.liveHls || (!this.available && !this.watching);
    $('cast-source').options[1].disabled=!this.available;
    $('cast-source').options[1].textContent=this.available?'看房主共享':'房主尚未共享';
    $('cast-source').value=this.watching?'host':'self';
  }
  status(id){
    this.available=id||'';
    if(this.publishing && !isHost())this.stop('主持人已更换，共享已结束。');
    if(this.watching && this.watching!==this.available)this.leave('房主已结束共享，已切回自己的片源。');
    this.draw();
  }
  async start(){
    if(!state?.liveHls || !isHost() || this.publishing || this.picking)return;
    const generation=this.generation;
    this.picking=true;this.draw();
    try{
      // If the user already granted original-player preview, publish only those tracks.
      // Otherwise the browser presents its own picker. No microphone track is requested.
      const useCurrent=$('cast-input').value==='current';
      const preview=useCurrent && personal.stream?.getVideoTracks().some(t=>t.readyState==='live');
      let stream=preview?personal.stream.clone():null;
      if(useCurrent && !stream && !film.hidden && film.readyState>=2 && film.captureStream){
        try{stream=film.captureStream();}catch{/* Cross-origin protected sources require explicit user selection. */}
        if(stream && !stream.getVideoTracks().length){stream.getTracks().forEach(t=>t.stop());stream=null;}
      }
      if(!stream)stream=await navigator.mediaDevices.getDisplayMedia({
        video:true,audio:true,selfBrowserSurface:'exclude',systemAudio:'exclude',surfaceSwitching:'exclude'});
      if(generation!==this.generation || !isHost()){stream.getTracks().forEach(t=>t.stop());return;}
      const video=stream.getVideoTracks()[0];
      if(!video){stream.getTracks().forEach(t=>t.stop());throw Error();}
      this.stream=stream;this.publishing=roomUUID();
      video.onended=()=>this.stop('已停止共享。');
      if(preview) {
        this.originalTrack=personal.stream.getVideoTracks()[0];
        this.endedOriginal=()=>this.stop('原站采集已结束。');
        this.originalTrack.addEventListener('ended',this.endedOriginal,{once:true});
      }
      if(!this.send('cast_start',this.publishing,{token:party.secret})){this.stop('房间连接已断开。');return;}
      this.note('正在开启房主共享…');
    }catch(e){if(this.generation===generation)this.note(e.name==='NotAllowedError'?'已取消共享或浏览器未授予采集权限。':'无法采集，请在校园 HTTPS 页面选择正在播放的标签页。');}
    finally{this.picking=false;this.draw();}
  }
  stop(text='已停止共享。'){
    const cast=this.publishing;
    if(cast)this.send('cast_stop',cast);
    this.publishing='';this.dropPeers();
    if(this.originalTrack)this.originalTrack.removeEventListener('ended',this.endedOriginal);
    this.originalTrack=null;
    this.stream?.getTracks().forEach(t=>{t.onended=null;t.stop();});this.stream=null;
    if(cast)this.note(text);
    this.draw();
  }
  drop(key){
    const pc=this.peers.get(key);
    if(pc){pc.onconnectionstatechange=null;pc.ontrack=null;pc.close();this.peers.delete(key);}
  }
  dropPeers(){for(const key of this.peers.keys())this.drop(key);}
  connection(key){
    this.drop(key);
    const pc=new RTCPeerConnection();this.peers.set(key,pc);
    pc.onconnectionstatechange=()=>{
      if(this.peers.get(key)!==pc)return;
      if(pc.connectionState==='failed'){
        if(this.watching)this.leave('两端未能建立媒体连接，已回到自己的片源。');
        else this.drop(key);
      }
    };
    return pc;
  }
  async description(pc,description){
    await pc.setLocalDescription(description);
    if(pc.iceGatheringState!=='complete')await new Promise(resolve=>{
      const finish=()=>{clearTimeout(timer);pc.removeEventListener('icegatheringstatechange',changed);resolve();};
      const changed=()=>{if(pc.iceGatheringState==='complete')finish();};
      const timer=setTimeout(finish,4000);
      pc.addEventListener('icegatheringstatechange',changed);changed();
    });
    return pc.localDescription?.sdp;
  }
  join(){
    if(this.watching || !this.available || isHost())return;
    this.watching=this.available;
    suspendPersonalPlayback();
    this.video.hidden=false;
    this.video.srcObject=null;
    this.sound();this.draw();this.note('正在连接房主画面…');
    this.send('cast_join',this.watching);
    this.timeout=setTimeout(()=>{if(this.watching && !this.video.videoWidth)this.leave('未收到房主画面，已切回自己的片源。');},16000);
  }
  sound(){this.video.volume=Number(volume.value)/100;this.video.muted=muted;}
  async play(){
    if(!this.watching || !this.video.srcObject)return;
    try{await this.video.play();$('cast-play').hidden=true;}
    catch{if(this.watching)$('cast-play').hidden=false;}
  }
  leave(text='',restore=true){
    if(!this.watching)return;
    this.send('cast_leave',this.watching);
    this.watching='';clearTimeout(this.timeout);this.dropPeers();
    this.video.pause();this.video.srcObject=null;this.video.hidden=true;$('cast-play').hidden=true;
    if(restore && state?.source)mountRoomMedia(state);
    this.note(text);this.draw();
  }
  reset(){
    ++this.generation;this.available='';
    if(this.watching)this.leave('',false);
    else this.stop();
    this.note('');this.draw();
  }
  async receive(msg){
    if(msg.type==='cast_receipt'){
      if(msg.cast===this.publishing && this.publishing){
        if(msg.result!=='ok')this.stop('共享已结束，请检查当前房主身份。');
        else if(msg.op==='cast_start')this.note(this.stream?.getAudioTracks().length?'正在共享画面和声音':'正在共享画面 · 未采集标签页声音');
      }else if(msg.cast===this.watching && msg.result!=='ok')this.leave(msg.result==='full'?'房主共享已达 8 人，已回到自己的片源。':'共享已结束，已切回自己的片源。');
      return;
    }
    if(msg.instance!==state?.instance)return;
    const key=msg.peer;
    try{
      if(msg.cast===this.publishing && this.stream){
        if(msg.type==='cast_leave'){this.drop(key);return;}
        if(msg.type==='cast_join'){
          const pc=this.connection(key);
          this.stream.getTracks().forEach(t=>pc.addTrack(t,this.stream));
          const sdp=await this.description(pc,await pc.createOffer());
          if(this.peers.get(key)===pc && sdp)this.send('cast_offer',msg.cast,{peer:key,sdp});
        }else if(msg.type==='cast_answer'){
          const pc=this.peers.get(key);
          if(pc?.signalingState==='have-local-offer')await pc.setRemoteDescription({type:'answer',sdp:msg.sdp});
        }
      }else if(msg.cast===this.watching && msg.type==='cast_offer'){
        const pc=this.connection(key);
        pc.ontrack=e=>{if(this.peers.get(key)===pc && e.streams[0]){this.video.srcObject=e.streams[0];this.play();}};
        await pc.setRemoteDescription({type:'offer',sdp:msg.sdp});
        const sdp=await this.description(pc,await pc.createAnswer());
        if(this.peers.get(key)===pc && sdp)this.send('cast_answer',msg.cast,{sdp});
      }
    }catch{if(msg.cast===this.watching)this.leave('媒体协商失败，已切回自己的片源。');}
  }
}
