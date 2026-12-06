'use strict';
async function previewInvitation() {
  const id=new URLSearchParams(location.search).get('invite');
  $('lobby').hidden=true; $('preview').hidden=false;
  try {
    if (!roomIdPattern.test(id)) throw Error('邀请链接无效');
    const res=await fetch('/api/rooms/'+id+'/preview');
    if(!res.ok) throw Error(res.status===404?'房间已过期或不存在':'暂时无法加载邀请');
    const preview=await res.json();
    if (!navigator.userAgent.includes('WatchRoomDesktop/')) {
      $('desktop-invite').querySelector('a').href='watchroom://join/'+id;
      $('desktop-invite').hidden=false;
    }
    $('preview-name').textContent=preview.name || '朋友的观影房';
    $('preview-film').textContent=(preview.title || (preview.source?mediaTitle(preview.source):'等待选片'))+
      (preview.gathering?' · 等待房主开场':' · 加入观影');
    if (!$('join-name').value) $('join-name').value=sessionStorage.getItem('watch:nickname') || '';
    const form=$('accept-invite');
    form.querySelector('button').disabled=false;
    form.onsubmit=event=>{
      event.preventDefault();
      const name=$('join-name').value.trim();
      if(!name) return;
      sessionStorage.setItem('watch:nickname',name);
      location.assign('/?room='+id);
    };
  } catch(e) {$('preview-film').textContent=e.message;}
}

class Gathering {
  constructor(id,owner) {
    if(!id)return;
    const key='watch:attendee-secret:'+id;
    this.secret=owner || sessionStorage.getItem(key) || restoredRoom?.member || roomUUID();
    sessionStorage.setItem(key,this.secret);
    this.reset();
    this.name=sessionStorage.getItem('watch:nickname') || (owner?'房主':'好友 '+roomUUID().slice(0,4));
    $('party-name').value=this.name;
    $('party-name').onchange=()=>{
      this.name=$('party-name').value.trim() || this.name;
      $('party-name').value=this.name;
      sessionStorage.setItem('watch:nickname',this.name); this.attend();
    };
    $('party-ready').onclick=()=>{this.confirmed=!this.confirmed;this.attend();};
    $('claim-host').onclick=()=>{this.action=request('claimHost');};
    $('cancel-absent-deputy').onclick=()=>{this.action=request('cancelDeputy');};
    $('start-show').onclick=()=>{this.action=request('startShow',undefined,{instance:state.instance});};
    $('end-show').onclick=()=>{this.action=request('endShow',undefined,{instance:state.instance});};
    $('close-invite').onclick=()=>$('share').close();
    $('copy-invite').onclick=async()=>{
      try {await navigator.clipboard.writeText($('invite-url').value);$('share-status').textContent='已复制';}
      catch {$('invite-url').select();$('share-status').textContent='已选中链接，可手动复制';}
    };
  }
  reset() {this.confirmed=false;this.last='';this.rendered='';}
  share() {
    const url=new URL('/',location.origin);url.searchParams.set('invite',room);
    $('invite-url').value=url.href;
    const code=qrcode(0,'M');code.addData(url.href);code.make();
    $('invite-qr').src=code.createDataURL(5,12);
    $('share-status').textContent='';$('share').showModal();
  }
  device() {
    if(!state.source)return 'empty';
    if(personal.enabled)return personal.stats?.ready?'ready':'external';
    if(state.embed || biliPlayer.external)return 'external';
    if(yt.active)return yt.failed?'failed':yt.ready && yt.duration()>0?'ready':'loading';
    return film.error?'failed':film.readyState>=2?'ready':'loading';
  }
  attend(force=false) {
    if(!state || !ready || !this.member || socket?.readyState!==WebSocket.OPEN)return;
    const device=this.device();
    if(device==='failed' || device==='empty')this.confirmed=false;
    const data={instance:state.instance,name:this.name,confirmed:this.confirmed,device};
    const key=JSON.stringify(data);
    if(force || key!==this.last) {this.last=key;request('attend',undefined,data);}
  }
  draw() {
    $('party').hidden=false;
    if(state.gathering && !this.wasGathering) {
      this.confirmed=false;
      $('members-panel').open=true;
    } else if(!state.gathering && this.wasGathering) {
      $('members-panel').open=false;
    }
    this.wasGathering=!!state.gathering;
    const roster=Object.entries(state.attendees || {});
    const readyCount=roster.filter(([,p])=>p.confirmed).length;
    $('members-label').textContent='房间成员 · '+roster.length;
    const host=isHost() && (state.partySize || state.hostOnly);
    // Persist only a credential already acknowledged by the room authority (also after handoff).
    if(state.fixedRoom && host && this.savedSecret!==this.secret) {
      try {localStorage.setItem(tokenKey(room),this.secret);this.savedSecret=this.secret;} catch {}
    }
    $('party-title').textContent=state.gathering?'放映准备':'房间成员';
    $('party-count').textContent='已到 '+roster.length+' 人'+(state.gathering?' · 已准备 '+readyCount+' 人':(state.partySize?' · 已开场':''));
    $('party-ready').hidden=!state.gathering;
    $('party-ready').disabled=!['ready','external'].includes(this.device());
    $('party-ready').textContent=this.confirmed?'取消准备':'我准备好了';
    $('start-show').hidden=!host || !state.gathering;
    $('start-show').disabled=!ready;
    $('start-show').textContent=!state.liveHls && state.position>=1 ? '继续放映 · '+stamp(state.position) : '开场';
    $('end-show').hidden=!host || !state.fixedRoom || state.gathering;
    $('cancel-absent-deputy').hidden=!(host && state.deputyMember && !state.attendees?.[state.deputyMember]);
    const claim=$('claim-host');
    claim.hidden=!(state.deputyMember===this.member && state.claimAfter);
    claim.disabled=clock()+timing.offset<(state.claimAfter || 0);
    claim.textContent=claim.disabled?'等待主持人重连…':'接任主持';
    const signature=JSON.stringify([roster,state.hostMember,state.deputyMember,this.member,state.gathering]);
    if(signature===this.rendered)return;
    this.rendered=signature;
    const devices={ready:'可播放',empty:'等待选片',loading:'加载中',failed:'播放失败',external:'独立平台播放'};
    $('roster').replaceChildren(...roster.map(([id,p])=>{
      const li=document.createElement('li');
      li.textContent=p.name+(id===this.member?'（我）':'')+(id===state.hostMember?' · 主持人':id===state.deputyMember?' · 副主持':'')+' · '+devices[p.device]+(state.gathering?(p.confirmed?' · 已准备':' · 未准备'):'');
      if(host && id!==this.member){
        const btn=document.createElement('button');btn.className='secondary';btn.textContent='转交主持';
        btn.onclick=()=>{this.action=request('handoff',undefined,{target:id});};li.append(' ',btn);
        const deputy=document.createElement('button');deputy.className='secondary';
        const appointed=id===state.deputyMember;
        deputy.textContent=appointed?'取消副主持':'设为副主持';
        deputy.onclick=()=>{this.action=request(appointed?'cancelDeputy':'nominateDeputy',undefined,{target:id});};
        li.append(' ',deputy);
      }
      return li;
    }));
  }
}
