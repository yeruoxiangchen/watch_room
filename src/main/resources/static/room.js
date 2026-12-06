'use strict';
const $ = id => document.getElementById(id);
const film = $('film');
const diagnostics = new PlaybackDiagnostics(film,$('diagnostics'));
const room = new URLSearchParams(location.search).get('room');
let socket, timer, retry = 400, terminal = false, state = null, pending = null;
const timing = new RoomClock();
const driftControl = new DriftControl();
const tokenKey = id => 'watch-control:' + id;
const lastRoom = lastDesktopRoom();
const restoredRoom = lastRoom && lastRoom.id === room ? lastRoom : null;
const token = room ? localStorage.getItem(tokenKey(room)) || sessionStorage.getItem(tokenKey(room)) || restoredRoom?.owner : null;
const party = new Gathering(room,token);
function isHost() {return (state?.partySize || state?.hostOnly) ? party.member && state.hostMember===party.member : !!token;}
let waitReported = -1, deadlineCheck = 0, startTimer, reposition = true, autoSeeks = 0;
let dragging = false, localPlayBlocked = false, ready = false;
const sent = new Map();
const playlist = room ? new RoomPlaylist((op, args) => request(op, undefined, args)) : null;
const yt = new RoomYouTube();
const live = new RoomLiveHls(film);
const personal = new PersonalLive();
const biliPlayer = new RoomBilibili();
const cast = new HostCast();
const viewerRecovery = new ViewerRecovery();
const voice = room ? new RoomVoiceChat(message=>{
  if(socket?.readyState!==WebSocket.OPEN || (message.op==='voice_audio' && socket.bufferedAmount>16000)) return false;
  socket.send(JSON.stringify(message)); return true;
}) : null;
const mediaDuration=()=>yt.active?yt.duration():film.duration;
let frameCallback=null, firstFrameMs=null;
let durationSent = null, endedReportAt = -Infinity;
function reportDuration() {
  const duration=mediaDuration();
  if (!ready || !state?.source || state.embed || state.liveHls || !Number.isFinite(duration) || duration <= 0 ||
      (state.hostOnly && !isHost()) || durationSent === state.instance) return;
  durationSent = state.instance;
  request('duration', undefined, {instance:state.instance, duration});
}
const bullets = room ? new RoomComments(film, message => socket.send(JSON.stringify(message))) : null;
const clock = () => performance.timeOrigin + performance.now();
$('empty-screen').querySelector('a').onclick=()=>{$('playlist').open=true;};
const say = text => { $('notice').textContent = text; };
const current = () => state.position + (state.playing ? Math.max(0, clock() + timing.offset - state.at) / 1000 : 0);
const stamp = s => [Math.floor(s / 60), Math.floor(s % 60)].map(n => String(n).padStart(2, '0')).join(':');

if (!room) { if (new URLSearchParams(location.search).has('invite')) previewInvitation(); else prepareLobby(); }

function playerButton(id,icon,label) {
  const button=$(id);
  if(button.title===label && button.dataset.icon===icon)return;
  button.title=label;
  button.setAttribute('aria-label',label);
  button.dataset.icon=icon;
  button.querySelector('use').setAttribute('href','/player-icons.svg#'+icon);
  button.querySelector('span').textContent=label;
}
function liveStatus(label,detail=label) {
  const field=$('time');
  if(field.textContent!==label)field.textContent=label;
  field.dataset.onair=String(label==='直播中');
  field.title=detail;
}

function controls() {
  if (state?.liveHls) {
    $('timeline').hidden = true;
    const localRecovery = !state.livePaused && (live.error || localPlayBlocked || yt.blocked);
    $('toggle').disabled = (personal.enabled && !(personal.bridge && personal.started)) || !ready || !!state.gathering || !!pending || (!localRecovery && state.hostOnly && !isHost());
    const label = state.livePaused ? '回到直播' : live.error ? '重试直播' : (localPlayBlocked || yt.blocked) ? '开始观看' : '暂停直播';
    playerButton('toggle',label==='暂停直播'?'pause':label==='重试直播'?'retry':'play',label);
    return;
  }
  $('timeline').hidden = false;
  const available = ready && !!state && !!mediaDuration() && (yt.active || !film.error) && !pending;
  const canControl = !state?.hostOnly || isHost();
  $('toggle').disabled = !available || !!state?.gathering || (!canControl && !localPlayBlocked && !yt.blocked);
  $('timeline').disabled = !available || !!state?.gathering || !canControl;
  const label = localPlayBlocked || yt.blocked ? '开始观看' :
    state?.waitUntil ? '取消等待' : state?.playing && current() < mediaDuration() ? '暂停' : '播放';
  playerButton('toggle',label==='暂停' || label==='取消等待'?'pause':'play',label);
}

function align() {
  if (!ready || !state?.source || state.embed) return;
  const now = clock() + timing.offset;
  if (state.liveHls) {
    if(cast.watching){
      liveStatus(state.livePaused?'已暂停':'直播中','房主共享画面');
      if(state.livePaused || state.gathering){if(!cast.video.paused)cast.video.pause();}
      else if(cast.video.paused && cast.video.srcObject && $('cast-play').hidden)cast.play();
      controls();return;
    }
    if(personal.enabled){personal.align(now);controls();return;}
    if(yt.active){yt.alignLive(now);controls();return;}
    if (biliPlayer.external) {biliPlayer.alignExternal(); controls(); return;}
    if (state.livePaused || state.gathering) {
      if (!film.paused) film.pause();
      film.playbackRate = 1;
      live.target = null;
      liveStatus(state.gathering?'待开场':'已暂停');
      controls();
      return;
    }
    if (!state.gathering && !live.error && film.paused && !localPlayBlocked && film.readyState >= 2)
      film.play().catch(e=>{if (e.name==='NotAllowedError') localPlayBlocked=true;});
    const tracking = live.sample(timing.offset);
    const edge = tracking ? null : personal.guestEdge(timing.offset);
    if(edge) personal.alignGuest(now,edge);
    else live.align(now,party.member);
    if(live.error)liveStatus('线路异常', live.error);
    else if(edge)liveStatus('直播中','根据缓冲位置跟随房间进度');
    else if(!live.frame && !(personal.flv && film.readyState>=2))liveStatus('加载中');
    else liveStatus('直播中',Number.isFinite(live.frame?.program)?'跟随同房最快端':'房间同步播停');
    controls();
    return;
  }
  if (state.waitUntil && now >= state.waitUntil && now > deadlineCheck) {
    deadlineCheck = now + 500;
    request('sync');
  }
  if (yt.active) {yt.align(now);return;}
  if (!Number.isFinite(film.duration) || film.seeking) return;
  if (state.playing && current() >= film.duration && (film.ended || film.currentTime >= film.duration - 0.05)
      && performance.now() - endedReportAt > 1500) {
    endedReportAt = performance.now();
    request('ended', undefined, {instance:state.instance, duration:film.duration});
  }
  const target = Math.min(current(), film.duration);
  const drift = target - film.currentTime;
  const playing = state.playing && now >= state.at && target < film.duration;
  if (!playing) {
    driftControl.reset();
    film.playbackRate = 1;
    if (!film.paused) film.pause();
    if (Math.abs(drift) > 0.04) { film.currentTime = target; return; }
    if (state.waitUntil && waitReported !== state.version && film.readyState >= 3) {
      waitReported = state.version;
      request('ready');
    }
  } else {
    const action = driftControl.action(drift, performance.now(), reposition, film.readyState < 3);
    if (action === 'seek') {
      if (!reposition) autoSeeks++;
      film.currentTime = target;
    } else film.playbackRate = action;
    reposition = false;
  }
  if (playing && film.paused && !localPlayBlocked) {
    film.play().catch(error => {
      if (error.name === 'NotAllowedError') { localPlayBlocked = true; controls(); }
    });
  } else if (!playing && !film.paused) film.pause();
  controls();
}

function request(op, position, extra = {}) {
  if (!socket || socket.readyState !== WebSocket.OPEN) return;
  const id = String(++request.sequence);
  sent.set(id, clock());
  if (['play','pause','seek','replay'].includes(op)) { pending = id; controls(); }
  const mediaStats=op==='sync' && state?.source && !film.hidden ?
    {instance:state.instance,firstFrameMs,playing:!film.paused && !film.ended && film.readyState>=2}:undefined;
  socket.send(JSON.stringify({op, position, ...extra, recoveryAck:op==='sync'?viewerRecovery.ack:undefined, mediaStats, castProgress:op==='sync' && cast.watching ?
    (cast.video.videoWidth && cast.video.currentTime>0 ? 2 : [...cast.peers.values()].some(pc=>pc.connectionState==='connected') ? 1 : 0) : undefined, viewer:op === 'sync' ? playlist.viewer : undefined, comments: op === 'sync' || undefined, token:((state?.partySize || state?.hostOnly) ? party.secret : token) || undefined, version: state?.version ?? 0, request: id}));
  return id;
}
request.sequence = 0;

function suspendPersonalPlayback() {
  personal.close();biliPlayer.close();yt.close();live.close();
  film.pause();film.removeAttribute('src');film.load();film.hidden=true;
  $('platform').removeAttribute('src');$('platform').hidden=true;
  $('personal-poster').hidden=true;$('yt-help').hidden=true;$('bili-help').hidden=true;
}
function mountRoomMedia(next) {
  if(frameCallback!==null)film.cancelVideoFrameCallback(frameCallback);
  frameCallback=null;firstFrameMs=null;
  film.pause();
  personal.close();
  biliPlayer.close();
  live.close();
  bullets.frame = null;
  durationSent = null; endedReportAt = -Infinity;
  waitReported = -1; dragging = false;
  if(next!==state)party.reset();
  $('bili-help').hidden=true;
  document.querySelector('.transport').classList.toggle('is-live',!!next.liveHls);
  $('time').removeAttribute('title');
  const {source,embed,name} = next;
  const title = name || '观影房 · '+room.slice(0,8);
  $('room-title').textContent = title;
  document.title = title+' · 同映';
  const caption=$('film-caption');
  caption.textContent=next.title || '';
  caption.hidden=!caption.textContent;
  if (!state) {
    rememberRoom(room,title);
    rememberDesktopRoom(room,token,party.secret);
  }
  const platform = $('platform');
  const id=youtubeId(source);
  const native=!!nativeProvider(source) && !id;
  if(id) yt.open(id,!!next.liveHls); else yt.close();
  if(native || (id && next.liveHls))personal.setup(source,native);
  localPlayBlocked=false;
  bullets.externalPosition=id ? ()=>yt.position() : null;
  platform.hidden = !embed || !!next.gathering;
  if (embed && !next.gathering) platform.src = embed;
  else platform.removeAttribute('src');
  $('platform-note').hidden = !embed;
  if (embed) $('platform-open').href = source;
  $('live-original').hidden = !next.liveUrl;
  if (next.liveUrl) $('live-original').href = source;
  $('empty-screen').hidden = !!source;
  bullets.live = !!embed || !!next.liveHls;
  bullets.programTime = next.liveHls ? ()=>live.frame?.program : null;
  bullets.empty = !source;
  film.hidden = !source || !!embed || !!id || native;
  document.querySelector('.controls').hidden = !source || !!embed;
  if (film.hidden || next.liveHls) film.removeAttribute('src');
  else {
    const bili=/^https:\/\/www\.bilibili\.com\/video\/(BV[0-9A-Za-z]{10}|av[0-9]+)\/(?:\?p=(\d+))?$/.exec(source);
    if (bili) film.removeAttribute('src'); else film.src=source;
    if(bili) {
      $('bili-original').href=source;
    }
  }
  if (!film.hidden && film.requestVideoFrameCallback) {
    const start=performance.now();
    frameCallback=film.requestVideoFrameCallback(()=>{
      firstFrameMs=Math.round(performance.now()-start);
      frameCallback=null;
      request('sync');
    });
  }
  film.load();
  if (source.startsWith('https://www.bilibili.com/video/') || source.startsWith('https://live.bilibili.com/') && next.liveHls)
    biliPlayer.open(source,next.instance);
  else if (next.liveHls && !id && !native) live.open(next.liveUrl || source, next.instance);
  $('timeline').value = 0;
  say('');
}

function refreshRoomConnection() {
  if (!room || terminal) return false;
  if (socket?.readyState === WebSocket.OPEN) request('sync');
  else if (!socket || socket.readyState === WebSocket.CLOSED) connect();
  return true;
}

function connect() {
  clearTimeout(timer);
  if (terminal || !navigator.onLine || (socket && socket.readyState !== WebSocket.CLOSED)) return;
  const ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws/rooms/' + room);
  socket = ws;
  ws.onopen = () => {
    if (ws !== socket) return;
    timing.reset(); waitReported = -1; reposition = true;
    request('sync');
  };
  ws.onmessage = event => {
    if (ws !== socket) return;
    const msg = JSON.parse(event.data);
    if (msg.type.startsWith('cast_')) {cast.receive(msg);return;}
    if (msg.type.startsWith('voice_')) {voice.receive(msg);return;}
    if (msg.type === 'comment') { bullets.receive(msg); return; }
    if (msg.type === 'comment_ack') { bullets.acknowledge(msg); return; }
    if (msg.type === 'missing') { cast.reset();terminal = true; if (voice.ctx) voice.leave(false,'房间已过期，麦克风已释放。'); $('status').textContent = '房间已过期或不存在'; return; }
    if(msg.member && !ws.historyLoaded){ws.historyLoaded=true;bullets.loadHistory();}
    if(msg.member) party.member=msg.member;
    if(msg.request===party.action) $('party-message').textContent=({hostPresent:'主持人仍在线或处于重连等待期。',waiting:'等待房主开场。', forbidden:'此操作需要主持人权限。', conflict:'房间状态已变化，请重试。'})[msg.type] || '';
    const playlistReply = playlist.pending && playlist.pending.request === msg.request;
    playlist.receipt(msg);
    if (msg.node) $('room').dataset.node = msg.node;
    const at = sent.get(msg.request);
    if (at !== undefined) {
      if(Number.isFinite(msg.snapshotReadMs)) diagnostics.acknowledge(clock()-at,msg.snapshotReadMs,msg.node);
      sent.delete(msg.request);
      timing.observe(at, clock(), msg.now);
    } else if (!timing.samples.length) timing.offset = msg.now - clock();
    const controlReply = pending !== null && msg.request === pending;
    if (!playlistReply && msg.type === 'forbidden' && controlReply) say('只有主持人可以操作此房间。');
    if (msg.request === pending) pending = null;
    if (!playlistReply && msg.type === 'conflict' && controlReply) say('另一位成员刚刚操作了播放器，已同步最新进度。');
    // Every event carries the full authoritative snapshot, including after missed revisions.
    if (!state || (msg.state.revision ?? msg.state.version) >= (state.revision ?? state.version)) {
      if (!state || (state.instance ?? room) !== (msg.state.instance ?? room)) {
        cast.reset();
        mountRoomMedia(msg.state);
      }
      if (!state || msg.state.version > state.version) {
        reposition = true; driftControl.reset(); deadlineCheck = 0;
        clearTimeout(startTimer);
        const untilStart = msg.state.at - clock() - timing.offset;
        if (msg.state.playing && untilStart > 0) startTimer = setTimeout(align, untilStart + 2);
      }
      if (!state?.gathering && msg.state.gathering && msg.state.embed) {
        $('platform').hidden=true; $('platform').removeAttribute('src');
      }
      if (state?.gathering && !msg.state.gathering && msg.state.embed) {
        $('platform').hidden=false; $('platform').src=msg.state.embed;
      }
      if (state?.livePaused && !msg.state.livePaused && state.instance === msg.state.instance)
        {if(personal.enabled)personal.edge=true;else if(yt.active)yt.backToLive();else live.returnToLive();}
      state = msg.state;
      if (state.liveHls && !state.livePaused && msg.request && msg.liveTarget?.instance === state.instance)
        live.target = msg.liveTarget;
      $('room').dataset.version = state.version;
    }
    diagnostics.connected(msg.node || $('room').dataset.node);
    ready = true; retry = 400;
    voice.roomConnected();
    if(!voice.ctx) $('voice-join').disabled=!window.isSecureContext;
    $('voice-secure').href='/voice-secure?room='+room;
    $('status').textContent = state.gathering ? '等待房主开场' : !state.source ? '等待选片' : state.liveHls ? '直播房间' : state.embed ? '平台播放 · 片单已同步' : state.waitUntil ? '等待成员缓冲（最多 6 秒）' : '已同步';
    $('policy').textContent = (state.mode === 'friends' ? '好友共看' : '多人放映') + ' · ' +
      (state.hostOnly ? (isHost() ? '你是主持人' : '由主持人控制') : '成员共同控制');
    if(Object.hasOwn(msg,'snapshotReadMs'))cast.status(msg.hostCast);else cast.draw();
    viewerRecovery.receive(msg.recovery,msg.now,msg.recoveryConsumed);
    party.draw(); party.attend();
    align(); controls();
    bullets.synchronize(state.timeline ?? 0);
    playlist.draw(state, !state.hostOnly || isHost(), true);
    reportDuration();
  };
  ws.onclose = () => {
    if (ws !== socket) return;
    viewerRecovery.reset();
    if(!terminal)diagnostics.disconnected();
    party.reset(); party.member=null;
    if(cast.watching)cast.leave('连接中断，已切回自己的片源。');
    cast.reset();voice.disconnected();
    $('voice-join').disabled=!voice.ctx;
    bullets.disconnect(); playlist.disconnect(); durationSent = null;
    live.target = null;
    ready = false; pending = null; sent.clear(); controls();
    if (terminal) return;
    $('status').textContent = '连接中断，正在重连…';
    timer = setTimeout(connect, retry);
    retry = Math.min(5000, retry * 2);
  };
}
$('toggle').onclick = () => {
  if (state?.liveHls) {
    if(yt.active && yt.blocked && !state.livePaused){yt.blocked=false;yt.player?.playVideo();return;}
    if (!state.livePaused && (live.error || localPlayBlocked)) {
      if(live.error && personal.guest){personal.guests();return;}
      if (live.error && biliPlayer.base) {biliPlayer.retry();return;}
      if (live.error) live.open(state.liveUrl || state.source,state.instance);
      localPlayBlocked = false;
      film.play().catch(()=>{localPlayBlocked=true;controls();});
    } else request(state.livePaused ? 'play' : 'pause');
    return;
  }
  if (yt.active && yt.blocked) {yt.blocked=false; yt.player.playVideo();return;}
  if (localPlayBlocked) {
    localPlayBlocked = false; align(); return;
  }
  if (state.waitUntil) { request('pause'); return; }
  request(((!yt.active && film.ended) || current() >= mediaDuration() - 0.005) ? 'replay' : state.playing ? 'pause' : 'play');
};
const volume=$('volume');
volume.value=localStorage.getItem('watch:film-volume')??80;
let muted=localStorage.getItem('watch:film-muted')!=='false';
function setFilmSound() {
  const level=Number(volume.value);
  cast.sound();personal.sound();personal.soundDirty=true;
  film.volume=level/100;film.muted=muted;
  if(yt.ready) {yt.player.setVolume(level);if(muted)yt.player.mute();else yt.player.unMute();}
  $('volume-value').textContent=level+'%';
  playerButton('sound',muted?'muted':'sound',muted?'开启声音':'静音');
}
volume.oninput=()=>{muted=Number(volume.value)===0;localStorage.setItem('watch:film-volume',volume.value);
  localStorage.setItem('watch:film-muted',muted);setFilmSound();};
$('sound').onclick=()=>{muted=!muted;localStorage.setItem('watch:film-muted',muted);setFilmSound();};
setFilmSound();
$('yt-retry').onclick=()=>{const id=youtubeId(state?.source);if(id)yt.open(id,!!state?.liveHls);};
const theater=$('theater');
function setMini(active) {
  theater.classList.toggle('web-mini',active);
  $('mini-restore').hidden=!active;
  $('mini-toggle').setAttribute('aria-pressed',String(active));
  $('mini-toggle').textContent=$('mini-toggle').title=active?'退出网页小窗':'网页小窗';
}
$('mini-toggle').onclick=()=>setMini(!theater.classList.contains('web-mini'));
$('mini-restore').onclick=()=>{setMini(false);theater.scrollIntoView({block:'start'});};
function displayVideo(){return cast.watching?cast.video:personal.stream?$('personal-screen'):film;}
function hasPip() {
  const v=displayVideo();return document.pictureInPictureElement===v || v.webkitPresentationMode==='picture-in-picture';
}
function updatePip() {
  const film=displayVideo();
  const active=hasPip();
  const available=(document.pictureInPictureEnabled && typeof film.requestPictureInPicture==='function') ||
    film.webkitSupportsPresentationMode?.('picture-in-picture');
  const pip=$('pip-toggle');
  pip.disabled=!active && (!available || film.hidden || film.readyState<2);
  pip.textContent=active?'退出画中画':'画中画';
  pip.title=film.hidden?'当前片源使用外部播放器，可使用网页小窗。':
    !available?'当前浏览器未开放系统画中画。':film.readyState<2?'等待视频画面就绪。':'在其他窗口上方显示视频';
  if(active) setMini(false);
  $('mini-toggle').disabled=active || theater.classList.contains('expanded');
}
$('pip-toggle').onclick=async()=>{
  const film=displayVideo();
  $('view-message').textContent='';
  try {
    if(document.pictureInPictureElement===film) await document.exitPictureInPicture();
    else if(document.pictureInPictureEnabled && film.requestPictureInPicture) await film.requestPictureInPicture();
    else film.webkitSetPresentationMode(hasPip()?'inline':'picture-in-picture');
  } catch { $('view-message').textContent='系统未能打开此显示模式，请检查浏览器画中画权限。'; }
  updatePip();
};
for(const event of ['loadeddata','emptied','enterpictureinpicture','leavepictureinpicture','webkitpresentationmodechanged'])
  for(const player of [film,$('personal-screen')])player.addEventListener(event,updatePip);
new MutationObserver(updatePip).observe(film,{attributes:true,attributeFilter:['hidden']});
const drawer=$('viewer-settings');
let idleTimer;
function showBulletSettings(open) {
  $('bullet-adjustments').hidden=!open;
  $('bullet-adjust').setAttribute('aria-expanded',String(open));
}
$('bullet-adjust').onclick=()=>showBulletSettings($('bullet-adjustments').hidden);
$('composer').addEventListener('keydown',event=>{
  if(event.key==='Escape' && !$('bullet-adjustments').hidden){
    event.stopPropagation();
    showBulletSettings(false);
    $('bullet-adjust').focus();
  }
});
function setDrawer(open) {
  theater.classList.toggle('tools-open',open);
  for(const id of ['fs-options','settings-edge']) $(id).setAttribute('aria-expanded',String(open));
}
function wakeControls() {
  clearTimeout(idleTimer);
  theater.classList.remove('controls-idle');
  if(!theater.classList.contains('expanded'))return;
  idleTimer=setTimeout(()=>{
    const focused=document.activeElement;
    if(drawer.contains(focused) && focused.matches('input[type=range]') || drawer.matches(':hover') || drawer.contains(document.activeElement) && document.activeElement.matches('textarea,input[type=text],input:not([type])') || drawer.querySelector('dialog[open]') ||
        (drawer.contains(focused) && focused.matches('input:not([type=checkbox]):not([type=range]),select,:focus-visible')) ||
        theater.querySelector('.transport :focus-visible,.view-modes :focus-visible'))return;
    setDrawer(false);
    theater.classList.add('controls-idle');
  },3000);
}
for(const type of ['pointermove','pointerdown','keydown','focusin','focusout','input'])
  theater.addEventListener(type,wakeControls);
drawer.addEventListener('pointerleave',wakeControls);
theater.querySelector('.screen').addEventListener('pointerdown',event=>{
  if(theater.classList.contains('expanded') && !event.target.closest('button'))setDrawer(false);
});
function toggleDrawer() {
  setDrawer(!theater.classList.contains('tools-open'));
  wakeControls();
}
$('fs-options').onclick=toggleDrawer;
$('settings-edge').onclick=toggleDrawer;
$('settings-close').onclick=()=>{setDrawer(false);$('fs-options').focus();wakeControls();};
function updateFullscreen() {
  const active=document.fullscreenElement===theater || theater.classList.contains('immersive');
  theater.classList.toggle('expanded',active);
  const composerTarget=$(active?'fullscreen-composer':'composer-home');
  if($('composer').parentElement!==composerTarget)composerTarget.append($('composer'));
  const settingsTarget=active?drawer:theater.querySelector('.watch-column');
  const mediaOptions=theater.querySelector('.media-options');
  if(mediaOptions.parentElement!==settingsTarget)settingsTarget.append(mediaOptions);
  if(!active)setDrawer(false);
  wakeControls();
  if(active) setMini(false);
  $('fullscreen').textContent=$('fullscreen').title=active?'退出全屏':'全屏';
  updatePip();
}
$('fullscreen').onclick=async()=>{
  if(document.fullscreenElement) await document.exitFullscreen();
  else if (theater.classList.contains('immersive')) theater.classList.remove('immersive');
  else {
    try {await theater.requestFullscreen();}
    catch {theater.classList.add('immersive');}
  }
  updateFullscreen();
};
document.addEventListener('fullscreenchange',updateFullscreen);
document.addEventListener('keydown',e=>{
  if(e.key==='Escape' && theater.classList.contains('immersive')) {theater.classList.remove('immersive');updateFullscreen();}
});
window.addEventListener('pagehide',()=>{if(voice?.ctx)voice.leave(true);});
$('timeline').oninput = () => { dragging = true; };
$('timeline').onchange = () => { dragging = false; request('seek', Number($('timeline').value)); };
$('invite').onclick=()=>party.share();
$('bili-retry').onclick=()=>biliPlayer.retry();
film.oncanplay = ()=>{align();party.attend();};
film.onseeked = align;
film.onended = align;
film.onloadedmetadata = () => { reportDuration(); if(Number.isFinite(film.duration)) $('timeline').max = film.duration; align(); controls(); };
film.onerror = () => { if (film.hidden) return; if(film.getAttribute('src')?.startsWith('/api/bilibili/')) $('bili-help').hidden=false; else say('视频加载失败，请检查直链是否能在浏览器播放。'); party.attend(); controls(); };
film.ontimeupdate = () => {
  if(yt.active || state?.liveHls)return;
  if (!dragging) $('timeline').value = film.currentTime;
  $('time').textContent = stamp(film.currentTime) + ' / ' + stamp(film.duration || 0);
};
if (room) {
  $('lobby').hidden = true; $('room').hidden = false;
  window.addEventListener('offline', () => { socket?.close(); });
  window.addEventListener('online', refreshRoomConnection);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) { timing.samples = []; driftControl.reset(); request('sync'); }
  });
  function sampleDiagnostics() {
    const oldest=sent.values().next().value;
    diagnostics.observe({state,ready,terminal,external:!!(state?.embed || yt.active || biliPlayer.external || personal.enabled),
      blocked:localPlayBlocked || yt.blocked,sourceError:state?.liveHls && live.error,
      node:$('room').dataset.node,outstandingMs:oldest===undefined?0:Math.max(0,clock()-oldest)});
  }
  $('playback-settings').addEventListener('toggle',()=>{
    if (!$('playback-settings').open) $('diagnostics').open=false;
  });
  $('diagnostics').addEventListener('toggle',sampleDiagnostics);
  setInterval(sampleDiagnostics,500);
  setInterval(align, 200);
  setInterval(()=>{
    if (ready && state?.liveHls)
      request('sync',undefined,{liveSample:!cast.watching && timing.samples.length ? (personal.enabled?personal.sample(timing.offset):yt.active?yt.liveSample():live.sample(timing.offset)||personal.guestEdge(timing.offset)) : null});
  },800);
  setInterval(() => {
    // A half-open socket can miss the close event; a missing heartbeat must force a new snapshot.
    if (sent.size && clock() - Math.min(...sent.values()) > 12000) socket?.close();
    else {if(!state?.liveHls) request('sync');party.attend(true);}
  }, 5000);
  if (/^[0-9a-f-]{36}$/.test(room)) connect();
  else $('status').textContent = '房间链接无效';
}
