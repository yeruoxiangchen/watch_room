'use strict';

class RoomBilibili {
  constructor() {
    this.generation = 0;
    this.external = false;
    this.pollEpoch = 0;
    // Native HLS exposes decoded dimensions but no per-fragment statistics.
    const onFrameSize=()=>{
      if(live.instance===this.instance && film.readyState>=2 && (!live.player || this.playingFragment))
        this.showLiveQuality(this.playingFragment);
    };
    film.addEventListener('loadeddata',onFrameSize);
    film.addEventListener('resize',onFrameSize);
    $('quality-check').onclick=async()=>{
      const button=$('quality-check'), result=$('quality-result');
      const generation=this.generation;
      button.disabled=true;
      result.textContent='正在比较各档同一节目时间的分片…';
      try {
        const summary=await compareLiveQualities(this.options,o=>
          this.endpoint('/index.m3u8',{quality:o.quality,codec:o.codec}));
        if(generation===this.generation)result.textContent=summary;
      } catch(error) {
        if(generation===this.generation)result.textContent='这次未能比对：'+error.message;
      } finally {if(generation===this.generation)button.disabled=false;}
    };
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
  showLiveQuality(frag) {
    const opt=this.selectedLive;
    if(!opt || !this.base || this.external || !film.videoWidth || !film.videoHeight)return;
    const field=$('live-quality-info');
    const parts=[opt.label,'当前画面 '+film.videoWidth+' × '+film.videoHeight];
    if(frag?.stats.loaded>0 && frag.duration>0)
      parts.push('当前分片 '+(frag.stats.loaded*8/frag.duration/1e6).toFixed(2)+' Mbps');
    if(this.options.length===1)parts.push('此播放身份仅有一档');
    field.textContent=parts.join(' · ');
    field.hidden=false;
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
        if(state==='bound'){dialog.close();await this.reload();return true;}
        if(state==='expired'){status.textContent='二维码已过期，关闭后可重新获取。';return;}
        if(state==='scanned')status.textContent='已扫码，请在手机上确认。';
      }
    } catch {if(epoch===this.pollEpoch)status.textContent='暂时无法连接登录服务，请关闭后重试。';}
  }
  close() {
    document.getElementById('theater').classList.remove('bili-live');
    this.generation++;
    this.closeExternal();
    clearInterval(this.shareTimer);
    $('bili-source').value='self';
    $('bili-source-label').hidden=true;
    $('bili-share-label').hidden=true;
    this.playingFragment=null;
    this.selectedLive=null;this.dash?.reset();this.dash=null;this.base=null;this.options=[];
    $('quality-check').hidden=true;$('quality-result').textContent='';$('bili-share-note').textContent='';
    $('bili-quality-label').hidden=true;
    $('bili-tools').hidden=true; $('live-quality-info').hidden=true;
    if($('bili-dialog').open)$('bili-dialog').close();
  }
  open(source,instance) {
    const url=new URL(source,location.origin);
    this.isLive=url.hostname==='live.bilibili.com';
    document.getElementById('theater').classList.toggle('bili-live',this.isLive);
    this.instance=instance;
    this.base=this.isLive ? '/api/bilibili/live/'+url.pathname.split('/')[1] :
      '/api/bilibili/'+url.pathname.split('/')[2]+'/'+(url.searchParams.get('p')||'1');
    $('bili-tools').hidden=false;
    this.shareTimer=setInterval(()=>this.refreshShare().catch(()=>{}),8000);
    return this.reload();
  }
  async refreshShare() {
    const instance=this.instance, generation=this.generation;
    const response=await fetch('/api/bilibili/account/share/'+room,{cache:'no-store',headers:{'X-Watch-Host':party.secret}});
    if(!response.ok)return;
    const data=await response.json();
    if(!this.base || generation!==this.generation || instance!==data.instance)return;
    $('bili-source-label').hidden=false;
    const host=$('bili-source').options[1];
    host.disabled=!data.enabled;
    host.textContent=data.enabled?'房主片源':'房主未分享';
    $('bili-share-label').hidden=!data.canManage || (!this.bound && !data.enabled);
    $('bili-share-note').textContent=data.canManage?
      (this.bound || data.enabled?'':'绑定 B 站账号后可共享片源'):
      '';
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
    liveStatus(state.gathering?'待开场':state.livePaused?'已暂停':'直播中','平台播放器');
  }
  async reload(preferredKey) {
    this.playingFragment=null;
    this.selectedLive=null;
    const base=this.base, generation=++this.generation;
    if(!base)return;
    $('quality-check').hidden=true;$('quality-result').textContent='';
    const select=$('bili-quality');select.disabled=true;select.replaceChildren(new Option('画质…',''));select.parentElement.hidden=false;
    this.dash?.reset();this.dash=null;
    this.closeExternal();
    $('live-quality-info').hidden=true;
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
        select.parentElement.hidden=true;
        this.external=true;film.hidden=true;
        $('bili-account-status').textContent='当前线路使用 B 站嵌入播放器，画质可在播放器内调整';
        this.alignExternal();party.attend();controls();return;
      }
      if(!response.ok)throw Error(response.status===409?'直播间尚未开播':'未取得兼容线路，请重试或打开原站');
      const playback=response.headers.get('X-Watch-Playback-Identity');
      if(playback==='host' || (!this.isLive && $('bili-source').value==='host'))
        $('bili-account-status').textContent='播放身份 · 房主授权的 B 站账号';
      else if(playback==='guest')
        $('bili-account-status').textContent=account.expired?'B 站绑定已过期 · 游客播放':'播放身份 · B 站游客';
      else if(playback==='self')
        $('bili-account-status').textContent='播放身份 · 我的 B 站账号 '+account.name;
      const rows=await response.json();
      if(generation!==this.generation)return;
      const supported=r=>window.MediaSource?.isTypeSupported(r.mime+'; codecs="'+r.codecs+'"');
      this.audio=rows.filter(r=>r.mime==='audio/mp4' && supported(r)).sort((a,b)=>b.bandwidth-a.bandwidth)[0];
      const mp4Labels={16:'360P',32:'480P',64:'720P',80:'1080P',112:'1080P+'};
      const qualities=new Map();
      if(this.isLive) for(const route of rows) {
        if(route.codec==='avc' || (!qualities.has(route.quality) && film.canPlayType('video/mp4; codecs="hvc1.1.6.L93.B0"')))
          qualities.set(route.quality,{...route,key:String(route.quality)});
      }
      this.options=this.isLive?[...qualities.values()].sort((a,b)=>b.quality-a.quality):
        rows.filter(r=>r.key==='mp4' || (this.audio && r.mime==='video/mp4' && supported(r)))
            .sort((a,b)=>b.quality-a.quality || Number(b.key==='mp4')-Number(a.key==='mp4') || b.bandwidth-a.bandwidth)
            .map(r=>({...r,label:r.key==='mp4'?(mp4Labels[r.quality]||r.quality)+' · MP4':r.label+' · '+r.codecs.split('.')[0]}));
      if(!this.options.length)throw Error('当前设备没有可解码的音视频组合');
      select.replaceChildren();
      for(const o of this.options)select.add(new Option(o.label,o.key));
      select.disabled=this.options.length<2;
      select.parentElement.hidden=false;
      select.title=select.disabled?'当前片源仅提供这一档画质':'切换画质';
      select.value=this.options.some(option=>option.key===preferredKey)?preferredKey:this.options[0].key;
      this.select(select.value);
    } catch(e) {
      if(generation!==this.generation)return;
      select.parentElement.hidden=true;
      $('bili-account-status').textContent=e.message;
      if(this.isLive){live.error=e.message;controls();}
      else {
        // Metadata and MP4 delivery are independent; keep the existing player usable.
        film.src=this.endpoint('/media');
      }
    }
  }
  retry() {return this.reload(this.selectedLive?.key);}
  async select(key) {
    if(!this.base)return;
    const opt=this.options.find(o=>o.key===key);if(!opt)return;
    const generation=++this.generation;
    this.dash?.reset();this.dash=null;
    $('bili-help').hidden=true;
    if(this.isLive){
      $('live-quality-info').hidden=false;
      $('live-quality-info').textContent='正在加载'+opt.label+'…';
      $('quality-check').hidden=this.options.length<2;
      $('quality-check').disabled=false;$('quality-result').textContent='';
      this.selectedLive=opt;
      this.playingFragment=null;
      live.open(this.endpoint('/index.m3u8',{quality:opt.quality,codec:opt.codec}),this.instance,frag=>{
        if(this.generation!==generation)return;
        this.playingFragment=frag;
        this.showLiveQuality(frag);
      });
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
