'use strict';

class RoomBilibili {
  constructor() {
    this.generation = 0;
    this.external = false;
    this.pollEpoch = 0;
    $('bili-source').onchange = () => this.reload();
    $('bili-share').onchange = async () => {
      const box=$('bili-share');box.disabled=true;
      try {
        const r=await fetch('/api/bilibili/account/share/'+room,{method:'POST',
          headers:{'X-Watch-Account':'1','X-Watch-Host':party.secret,'Content-Type':'application/json'},
          body:JSON.stringify({instance:this.instance,enabled:box.checked})});
        if(!r.ok)throw Error();
        await this.refreshShare();
      } catch {box.checked=!box.checked;$('bili-account-status').textContent='片源分享状态更新失败';}
      finally {box.disabled=false;}
    };
    $('bili-quality').onchange = () => this.select($('bili-quality').value);
    $('bili-login').onclick = () => this.bind();
    $('bili-unbind').onclick = async () => {
      try {
        await this.account('logout');
        await this.reload();
      } catch { $('bili-account-status').textContent = '解除绑定失败，请重试。'; }
    };
    $('bili-login-close').onclick = () => $('bili-dialog').close();
    $('bili-dialog').addEventListener('close', () => { this.pollEpoch++; $('bili-code').removeAttribute('src'); });
  }
  async account(action) {
    const r=await fetch('/api/bilibili/account'+(action?'/'+action:''), action ?
      {method:'POST',headers:{'X-Watch-Account':'1'},cache:'no-store'} : {cache:'no-store'});
    if (!r.ok) throw Error('账号服务暂不可用');
    return action==='logout' ? null : r.json();
  }
  async bind() {
    if(location.protocol!=='https:') {
      $('bili-account-status').textContent='绑定账号需要从房间的 HTTPS 入口进入。';
      return;
    }
    const epoch=++this.pollEpoch;
    const dialog=$('bili-dialog'), status=$('bili-login-state');
    status.textContent='正在获取二维码…';dialog.showModal();
    try {
      const {url}=await this.account('qr');
      if(epoch!==this.pollEpoch)return;
      const code=qrcode(0,'M');code.addData(url);code.make();
      $('bili-code').src=code.createDataURL(5,12);
      status.textContent='用哔哩哔哩 App 扫码并确认';
      while(epoch===this.pollEpoch) {
        await new Promise(resolve=>setTimeout(resolve,2200));
        if(epoch!==this.pollEpoch)return;
        const {state}=await this.account('poll');
        if(epoch!==this.pollEpoch)return;
        if(state==='bound'){dialog.close();await this.reload();return;}
        if(state==='expired'){status.textContent='二维码已过期，关闭后可重新获取。';return;}
        if(state==='scanned')status.textContent='已扫码，请在手机上确认。';
      }
    } catch {if(epoch===this.pollEpoch)status.textContent='暂时无法连接登录服务，请关闭后重试。';}
  }
  close() {
    this.generation++;
    this.closeExternal();
    clearInterval(this.shareTimer);
    $('bili-source').value='self';
    $('bili-source-label').hidden=true;
    $('bili-share-label').hidden=true;
    this.dash?.reset();this.dash=null;this.base=null;this.options=[];
    $('bili-tools').hidden=true;
    if($('bili-dialog').open)$('bili-dialog').close();
  }
  open(source,instance) {
    const url=new URL(source,location.origin);
    this.isLive=url.hostname==='live.bilibili.com';
    this.instance=instance;
    this.base=this.isLive ? '/api/bilibili/live/'+url.pathname.split('/')[1] :
      '/api/bilibili/'+url.pathname.split('/')[2]+'/'+(url.searchParams.get('p')||'1');
    $('bili-tools').hidden=false;
    this.shareTimer=setInterval(()=>this.refreshShare().catch(()=>{}),8000);
    return this.reload();
  }
  async refreshShare() {
    const instance=this.instance, generation=this.generation;
    const response=await fetch('/api/bilibili/account/share/'+room,{cache:'no-store'});
    if(!response.ok)return;
    const data=await response.json();
    if(!this.base || generation!==this.generation || instance!==data.instance)return;
    $('bili-source-label').hidden=!data.enabled;
    $('bili-share-label').hidden=!isHost() || (!this.bound && !data.enabled);
    $('bili-share').checked=data.enabled;
    if(!data.enabled && $('bili-source').value==='host'){
      $('bili-source').value='self';
      await this.reload();
    }
  }
  endpoint(path,params={}) {
    const query=new URLSearchParams(params);
    if($('bili-source').value==='host'){query.set('sharedRoom',room);query.set('instance',this.instance);}
    return this.base+path+(query.size?'?'+query:'');
  }
  closeExternal() {
    if(!this.external)return;
    const frame=$('platform');frame.onload=null;frame.removeAttribute('src');frame.hidden=true;
    this.external=false;this.externalPlaying=null;
    film.hidden=false;
  }
  alignExternal() {
    const frame=$('platform'), playing=!state.gathering && !state.livePaused;
    if(!frame.hasAttribute('src') && !state.gathering) {
      frame.onload=()=>{this.externalPlaying=null;this.alignExternal();};
      frame.src=this.base+'/player';
    }
    frame.hidden=!!state.gathering;
    if(frame.contentWindow && this.externalPlaying!==playing){
      frame.contentWindow.postMessage('setPlayer-'+JSON.stringify({type:'play',value:playing}),'https://www.bilibili.com');
      this.externalPlaying=playing;
    }
    $('time').textContent=state.gathering?'等待开场':state.livePaused?'全房已暂停':'平台直播 · 无节目时间';
  }
  async reload() {
    const base=this.base, generation=++this.generation;
    if(!base)return;
    const select=$('bili-quality');select.disabled=true;select.replaceChildren();
    this.dash?.reset();this.dash=null;
    this.closeExternal();
    if(this.isLive) live.close();
    film.pause();film.removeAttribute('src');film.load();
    $('bili-account-status').textContent='正在查询可播画质…';
    $('bili-help').hidden=true;
    try {
      // Validate the account before requesting a privileged manifest.
      const account=await this.account();
      if(generation!==this.generation)return;
      this.bound=account.bound;
      await this.refreshShare();
      if(generation!==this.generation)return;
      $('bili-login').hidden=account.bound;
      $('bili-unbind').hidden=!account.bound;
      $('bili-account-status').textContent=account.bound?'当前账号 · '+account.name:
        account.expired?'登录已过期，正在使用游客画质':'游客播放';
      const response=await fetch(this.endpoint('/choices'),{cache:'no-store'});
      if(generation!==this.generation)return;
      if(this.isLive && response.status===422) {
        this.external=true;film.hidden=true;
        $('bili-account-status').textContent='当前线路使用 B 站嵌入播放器，画质可在播放器内调整';
        this.alignExternal();party.attend();controls();return;
      }
      if(!response.ok)throw Error(response.status===409?'直播间尚未开播':'未取得兼容线路，请重试或打开原站');
      const rows=await response.json();
      if(generation!==this.generation)return;
      const supported=r=>window.MediaSource?.isTypeSupported(r.mime+'; codecs="'+r.codecs+'"');
      this.audio=rows.filter(r=>r.mime==='audio/mp4' && supported(r)).sort((a,b)=>b.bandwidth-a.bandwidth)[0];
      const mp4Labels={16:'360P',32:'480P',64:'720P',80:'1080P',112:'1080P+'};
      this.options=this.isLive?rows.filter(r=>r.codec==='avc' || film.canPlayType('video/mp4; codecs="hvc1.1.6.L93.B0"'))
        .map(r=>({...r,key:r.quality+'-'+r.codec,label:r.label+' · '+r.codec.toUpperCase()})):
        rows.filter(r=>r.key==='mp4' || (this.audio && r.mime==='video/mp4' && supported(r)))
            .sort((a,b)=>b.quality-a.quality || Number(b.key==='mp4')-Number(a.key==='mp4') || b.bandwidth-a.bandwidth)
            .map(r=>({...r,label:r.key==='mp4'?(mp4Labels[r.quality]||r.quality)+' · MP4':r.label+' · '+r.codecs.split('.')[0]}));
      if(!this.options.length)throw Error('当前设备没有可解码的音视频组合');
      for(const o of this.options)select.add(new Option(o.label,o.key));
      select.disabled=this.options.length<2;
      this.select(this.options[0].key);
    } catch(e) {
      if(generation!==this.generation)return;
      $('bili-account-status').textContent=e.message;
      if(this.isLive){live.error=e.message;controls();}
      else {
        // Metadata and MP4 delivery are independent; keep the existing player usable.
        film.src=this.endpoint('/media');
      }
    }
  }
  async select(key) {
    if(!this.base)return;
    const opt=this.options.find(o=>o.key===key);if(!opt)return;
    const generation=++this.generation;
    this.dash?.reset();this.dash=null;
    $('bili-help').hidden=true;
    if(this.isLive){
      live.open(this.endpoint('/index.m3u8',{quality:opt.quality,codec:opt.codec}),this.instance);
    } else if(key==='mp4'){
      film.src=this.endpoint('/media');film.load();
    } else {
      let dashjs;
      try { dashjs=await loadDashPlayer(); }
      catch (error) {
        if (generation===this.generation) {
          $('bili-account-status').textContent=error.message;
          $('bili-help').hidden=false;
        }
        return;
      }
      if (generation!==this.generation) return;
      const player=this.dash=dashjs.MediaPlayer().create();
      player.on(dashjs.MediaPlayer.events.ERROR,()=>{
        if(this.dash!==player)return;
        $('bili-help').hidden=false;
      });
      player.initialize(film,this.endpoint('/manifest.mpd',{video:key,audio:this.audio.key}),false);
    }
  }
}
