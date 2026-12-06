'use strict';
function nativeProvider(input) {
  try {
    const u=new URL(input);
    if(u.protocol!=='https:' && u.protocol!=='http:')return '';
    const sites={'www.huya.com':'虎牙','huya.com':'虎牙','m.huya.com':'虎牙',
      'www.douyu.com':'斗鱼','douyu.com':'斗鱼','m.douyu.com':'斗鱼','live.douyin.com':'抖音'};
    if(sites[u.hostname])return sites[u.hostname];
    if(['youtube.com','www.youtube.com','m.youtube.com'].includes(u.hostname) && /^\/live\/[\w-]{11}\/?$/.test(u.pathname))return 'YouTube';
  }catch{}
  return '';
}
const loadFlvPlayer=playerLibrary('/vendor/mpegts-1.8.0/mpegts.js','mpegts');
class PersonalLive {
  constructor() {
    this.accountPanel=new LiveAccountPanel(this);
    this.webAccountRequest=0;
    $('web-live-unlink').onclick=()=>this.unlinkWebAccount();
    window.addEventListener('focus',()=>{if(this.webPlatform)this.refreshWebAccount();});
    this.reset();
    this.seq=0; this.requests=new Map();
    window.addEventListener('message', e=>{
      if(e.source!==window || e.origin!==location.origin)return;
      if(e.data?.channel==='watch-native-reply')this.receive(e.data);
      if(e.data?.channel==='watch-native-capture' && this.source && e.data.source===this.source) {
        if(e.data.captureError)this.note(e.data.captureError);
        else if(typeof e.data.capture==='string')this.mirror(e.data.capture);
      }
    });
    window.chrome?.webview?.addEventListener('message',e=>{if(e.data?.channel==='watch-native-reply')this.receive(e.data);});
    $('guest-quality').onchange=()=>this.playGuest(Number($('guest-quality').value));
    $('guest-retry').onclick=()=>this.guests();
    $('personal-open').onclick=()=>this.open();
    $('personal-frame').onclick=()=>this.openFrame();
    $('personal-mirror').onclick=()=>this.mirror();
    $('personal-stop').onclick=()=>this.stopMirror();
    $('personal-embed').onclick=()=>this.useEmbed();
    addEventListener('pagehide',()=>this.close());
  }
  get bridge(){return document.documentElement.dataset.liveBridge;}
  receive(m){const fn=this.requests.get(m.id);if(fn)fn(m.result);}
  call(command,options={}) {
    if(!this.bridge)return Promise.resolve({});
    const id=++this.seq;
    const msg={channel:'watch-native-request',id,command,source:this.source,options};
    return new Promise(resolve=>{
      const done=result=>{clearTimeout(timer);this.requests.delete(id);resolve(result||{});};
      const timer=setTimeout(()=>done({waiting:true}),2400);
      this.requests.set(id,done);
      if(this.bridge==='desktop')window.chrome.webview.postMessage(msg);
      else window.postMessage(msg,location.origin);
    });
  }
  reset(){this.serial=(this.serial||0)+1;this.variants=[];this.guest=false;this.captureAudio=false;this.soundDirty=true;this.source='';this.enabled=false;this.started=false;this.stats=null;this.edge=false;this.busy=false;this.next=0;this.mirrorGeneration=(this.mirrorGeneration||0)+1;}
  closeFrame(){
    const frame=$('account-player');
    if(frame.hasAttribute('src'))frame.removeAttribute('src');
    frame.hidden=true;
  }
  openFrame(){
    if(!this.frameSource)return;
    this.stopGuest();this.stopMirror();this.accountPanel.clear();
    if(this.started && this.bridge)this.call('close');
    this.started=false;this.enabled=true;this.stats=null;
    film.hidden=true;$('personal-poster').hidden=true;
    const frame=$('account-player');
    frame.src=this.frameSource;frame.hidden=false;
    $('guest-retry').hidden=false;
    this.note('可在原站页面登录、选画质。若浏览器限制嵌入页登录，可在新标签页打开原站。');
    controls();
  }
  close(){
    $('original-play-tools').hidden=true;
    this.frameSource='';this.closeFrame();
    if(this.source && this.started)this.call('close');
    this.webPlatform='';++this.webAccountRequest;$('web-live-account').hidden=true;
    this.accountPanel.clear();this.stopGuest();this.stopMirror();this.reset();
    $('guest-quality-label').hidden=true;$('guest-retry').hidden=true;$('personal-metrics').textContent='';$('personal-tools').hidden=true;$('personal-poster').hidden=true;
  }
  async refreshWebAccount() {
    const platform=this.webPlatform;
    if(!platform)return;
    const request=++this.webAccountRequest;
    try {
      const reply=await fetch('/api/live-account/'+platform+'/status',{cache:'no-store'});
      if(!reply.ok)throw Error();
      const {bound,configured}=await reply.json();
      if(request!==this.webAccountRequest)return;
      $('web-live-account').hidden=!bound && !configured;
      $('web-live-authorize').hidden=bound || !configured;
      $('web-live-authorize').action='/api/live-account/'+platform+'/authorize';
      $('web-live-unlink').hidden=!bound;
      $('web-live-status').textContent=bound?'平台身份已绑定 · 账号画质请在原站播放器选择':'';
    } catch {
      if(request===this.webAccountRequest)$('web-live-account').hidden=true;
    }
  }
  async unlinkWebAccount() {
    const platform=this.webPlatform;
    if(!platform)return;
    try {
      const reply=await fetch('/api/live-account/'+platform+'/unlink',{method:'POST'});
      if(!reply.ok)throw Error();
      if(platform===this.webPlatform)await this.refreshWebAccount();
    } catch {
      if(platform===this.webPlatform)$('web-live-status').textContent='解除绑定失败，请重试。';
    }
  }
  setup(source,enabled) {
    this.source=source;this.enabled=enabled;
    $('original-play-tools').hidden=false;
    $('personal-tools').hidden=false;$('personal-name').textContent=nativeProvider(source)||'YouTube';
    const url=new URL(source);
    this.frameSource=(['www.huya.com','www.douyu.com'].includes(url.hostname) && url.protocol==='https:'
      && /^\/[a-zA-Z0-9_-]{1,64}\/?$/.test(url.pathname))?url.origin+url.pathname:'';
    $('personal-frame').hidden=!this.frameSource;
    this.webPlatform=({'虎牙':'huya','抖音':'douyin'})[nativeProvider(source)]||'';
    ++this.webAccountRequest;$('web-live-account').hidden=true;
    if(this.webPlatform)this.refreshWebAccount();
    $('personal-open').textContent='在'+$('personal-name').textContent+'登录并选画质';
    $('personal-embed').hidden=true;
    $('personal-poster').hidden=!enabled;
    $('personal-guide').hidden=!!this.bridge;
    if(enabled) this.guests();
    this.note(enabled?'打开原站播放器，可用本人账号登录和选画质。':'可在播放器设置中选择画质，也可用本人账号在原站观看。');
  }
  stopGuest(){
    ++this.serial;
    if(this.flv){this.flv.destroy();this.flv=null;}
    if(this.guest){film.pause();live.close();film.removeAttribute('src');film.load();}
    this.guest=false;this.variants=[];$('guest-quality-label').hidden=true;
  }
  async guests(preferredLabel){
    const source=this.source;const serial=++this.serial;
    $('guest-retry').hidden=true;
    try{
      const r=await fetch('/api/public-live?'+new URLSearchParams({source}),{signal:AbortSignal.timeout(23500)});
      if(!r.ok)throw Error();
      const data=await r.json();
      if(this.serial!==serial || this.source!==source)return;
      if(!data.variants?.length)throw Error();
      if(this.started){this.accountPanel.clear();this.call('close');this.started=false;this.stopMirror();}
      this.closeFrame();this.variants=data.variants;const select=$('guest-quality');select.replaceChildren();
      data.variants.forEach((v,i)=>select.add(new Option(v.label,i)));
      $('guest-quality-label').hidden=false;this.playGuest(Math.max(0,data.variants.findIndex(v=>v.label===preferredLabel)));
    }catch{
      if(this.serial===serial){$('guest-retry').hidden=false;this.note('当前未取得游客线路，可打开原站，用本人的平台账号观看。');}
    }
  }
  async playGuest(index,backup=false){
    const choice=this.variants[index];if(!choice)return;
    $('guest-quality').value=String(index);
    $('guest-quality').disabled=this.variants.length===1;
    const item=backup?{kind:'flv',url:choice.fallback}:choice;
    const serial=++this.serial;
    this.enabled=false;this.guest=true;
    film.hidden=false;$('personal-poster').hidden=true;
    $('personal-metrics').textContent='';
    if(this.flv){this.flv.destroy();this.flv=null;}
    live.close();film.pause();film.removeAttribute('src');film.load();
    const failure=()=>{if(serial!==this.serial)return;
      if(!backup && item.kind==='hls' && choice.fallback){this.playGuest(index,true);return;}
      $('guest-retry').hidden=false;this.note('这条游客线路在本机未能播放，可切换档位或打开原站。');};
    if(item.kind==='hls'){
      await live.open(item.url,state.instance,frag=>{
        if(serial!==this.serial || !(frag.duration>0))return;
        const kbps=frag.stats?.loaded*8/frag.duration/1000;
        this.measure(film.videoWidth,film.videoHeight,kbps);
      });
      if(serial!==this.serial)return;
      if(live.player)live.player.on(window.Hls.Events.ERROR,(_,e)=>{if(e.fatal)failure();});
      if(live.error)failure();
    }else{
      try{
        const lib=await loadFlvPlayer();
        if(serial!==this.serial)return;
        if(!lib.isSupported())throw Error();
        this.flv=lib.createPlayer({type:'flv',isLive:true,url:item.url},{enableWorker:false,liveBufferLatencyChasing:true});
        this.flv.on(lib.Events.ERROR,()=>{if(serial===this.serial){live.error='游客 FLV 线路不可用';failure();}});
        this.flv.on(lib.Events.STATISTICS_INFO,stats=>{if(serial===this.serial)this.measure(film.videoWidth,film.videoHeight,stats.speed*8);});
        this.flv.attachMediaElement(film);this.flv.load();
      }catch{failure();return;}
    }
    if(!live.error)this.note('游客线路 · 可在原站登录并使用本人账号的画质。');
  }
  measure(w,h,kbps){
    if(w && h)$('personal-metrics').textContent='实际视频 '+w+' × '+h+(Number.isFinite(kbps) && kbps>0?' · 约 '+(kbps/1000).toFixed(1)+' Mb/s':'');
  }
  note(text){$('personal-note').textContent=text;}
  async open() {
    const source=this.source;
    if(!source)return;
    ++this.serial;
    if(!this.bridge) {
      window.open(source,'_blank','noopener,noreferrer');
    } else {
      const result=await this.call('open');
      if(source!==this.source)return;
      if(!result.opened){this.note(result.error||'打开播放器失败，请重试。');return;}
    }
    this.closeFrame();this.stopGuest();live.error='';film.hidden=true;
    if(!youtubeId(source))$('guest-retry').hidden=false;
    if(yt.active)yt.close();
    this.enabled=true;this.started=true;this.accountPanel.open(source);
    $('personal-embed').hidden=!youtubeId(source);
    $('personal-poster').hidden=!!this.stream;this.edge=false;
    this.note(this.bridge==='extension'?'登录或选好画质后，点浏览器工具栏的同映扩展，把画面和声音带回房间。':'在原站登录或选画质，再点「显示直播画面」选择播放器。');
    controls();
  }
  useEmbed(){
    const id=youtubeId(this.source);if(!id)return;
    this.close();this.setup(state.source,false);yt.open(id,true);
  }
  stopMirror(){
    ++this.mirrorGeneration;
    if(this.stream && typeof cast!=='undefined' && cast.originalTrack && this.stream.getTracks().includes(cast.originalTrack))
      cast.stop('本机预览已关闭，共享已停止。');
    if(this.stream){for(const t of this.stream.getTracks())t.stop();this.stream=null;}
    const screen=$('personal-screen');
    screen.srcObject=null;screen.hidden=true;screen.style.objectViewBox='';this.captureAudio=false;this.soundDirty=true;
    $('personal-stop').hidden=true;
    if(this.enabled)$('personal-poster').hidden=false;
  }
  async mirror(capture) {
    const source=this.source;
    if(!this.started){this.note('请先打开此房间的原站播放器。');return;}
    this.stopMirror();
    const generation=this.mirrorGeneration;
    try{
      const devices=navigator.mediaDevices;
      if(!devices)throw Error();
      const constraint={mandatory:{chromeMediaSource:'tab',chromeMediaSourceId:capture}};
      const stream=capture?await devices.getUserMedia({audio:constraint,video:constraint}):
        await devices.getDisplayMedia({video:true,audio:{suppressLocalAudioPlayback:false},selfBrowserSurface:'exclude',surfaceSwitching:'exclude',preferCurrentTab:false});
      if(this.source!==source || generation!==this.mirrorGeneration){stream.getTracks().forEach(t=>t.stop());return;}
      this.stream=stream;const screen=$('personal-screen');
      screen.srcObject=stream;screen.hidden=false;
      // getDisplayMedia may leave source audio playing. tabCapture takes ownership of audio playback.
      this.captureAudio=!!capture;
      this.sound();await screen.play();
      $('personal-poster').hidden=true;$('personal-stop').hidden=false;
      stream.getVideoTracks()[0].onended=()=>{if(this.stream===stream)this.stopMirror();};
      this.note(this.bridge?'正在显示原站画面，可刷新账号与画质。':'正在显示所选原站画面；切换画质请回到该直播标签页。');
    }catch{if(generation===this.mirrorGeneration){this.stopMirror();this.note('未取得直播画面，请重新选择原站标签页或窗口。');}}
  }
  sound(){const screen=$('personal-screen');screen.muted=!this.captureAudio || muted;screen.volume=Number(volume.value)/100;}
  guestEdge(offset) {
    const ranges=film.buffered;
    if(!this.guest || document.hidden || film.paused || film.seeking || film.readyState<2 || !ranges.length || live.error)return null;
    const last=ranges.length-1;
    if(film.currentTime<ranges.start(last))return null;
    const lag=ranges.end(last)-film.currentTime;
    if(lag<0 || lag>90)return null;
    const frameAt=Math.round(clock()+offset);
    return {instance:state.instance,kind:'edge',frameAt,program:frameAt-Math.round(lag*1000)};
  }
  alignGuest(now, sample) {
    const target=live.target;
    if(!target || target.kind!=='edge' || target.instance!==state.instance || target.member===party.member || target.untilMs<=now) {
      film.playbackRate=1;
      return;
    }
    const desiredLag=Math.max(.5,(target.at-target.program)/1000);
    const gap=(sample.frameAt-sample.program)/1000-desiredLag;
    if(gap>.9 && performance.now()-live.lastSeek>1500){
      film.currentTime=film.buffered.end(film.buffered.length-1)-desiredLag;
      live.lastSeek=performance.now();live.seeks++;film.playbackRate=1;
    }else film.playbackRate=gap>.2?1.04:1;
  }
  sample(offset){
    const s=this.stats;
    if(!this.enabled || !s?.ready || s.paused || Date.now()-s.at>1300)return null;
    const at=Math.round(s.at+offset);
    if(Number.isFinite(s.program))return {instance:state.instance,frameAt:at,program:Math.round(s.program),kind:'pdt'};
    if(Number.isFinite(s.lag))return {instance:state.instance,frameAt:at,program:at-Math.round(1000*s.lag),kind:'edge'};
    return null;
  }
  async align(now) {
    if(!this.enabled || !this.started || !this.bridge || this.busy || performance.now()<this.next)return;
    this.next=performance.now()+450;this.busy=true;
    const source=this.source;
    const pause=!!(state.livePaused || state.gathering), target=live.target;
    const options={pause,play:!pause,edge:this.edge,program:!pause && target?.member!==party.member && target?.untilMs>now?target.program+now-target.at:null};
    if(this.soundDirty || this.captureAudio && this.stream){options.muted=this.captureAudio && this.stream?false:muted;options.volume=this.captureAudio && this.stream?1:Number(volume.value)/100;this.soundDirty=false;}
    if(target?.kind==='edge' && !pause && target.member!==party.member && target.untilMs>now) {
      options.program=null;options.delay=Math.max(.5,(target.at-target.program)/1000);
    }
    this.edge=false;
    try {
      const stats=await this.call('control',options);if(source!==this.source)return;
      this.stats=stats;
      const box=stats.crop;
      if(box && (this.captureAudio || this.stream?.getVideoTracks()[0]?.getSettings().displaySurface==='browser') && this.stream && box.every(x=>Number.isFinite(x)&&x>=0&&x<=100))
        $('personal-screen').style.objectViewBox='inset('+box.map(x=>x+'%').join(' ')+')';
      liveStatus(pause?'已暂停':stats.ready?'直播中':'加载中');
      $('personal-metrics').textContent=stats.ready?('实际视频 '+stats.width+' × '+stats.height+(stats.kbps?' · 约 '+(stats.kbps/1000).toFixed(1)+' Mb/s':'')):'';
    }finally{if(source===this.source)this.busy=false;}
  }
}
