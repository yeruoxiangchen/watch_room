'use strict';
const $ = id => document.getElementById(id);
const film = $('film');
const room = new URLSearchParams(location.search).get('room');
let socket, timer, retry = 400, terminal = false, state = null, pending = null;
const timing = new RoomClock();
const driftControl = new DriftControl();
const tokenKey = id => 'watch-control:' + id;
const token = room ? sessionStorage.getItem(tokenKey(room)) : null;
let waitReported = -1, deadlineCheck = 0, startTimer, reposition = true, autoSeeks = 0;
let dragging = false, localPlayBlocked = false, ready = false;
const sent = new Map();
const playlist = room ? new RoomPlaylist((op, args) => request(op, undefined, args)) : null;
let durationSent = null, endedReportAt = -Infinity;
function reportDuration() {
  if (!ready || !state || film.readyState < 1 || !Number.isFinite(film.duration) || film.duration <= 0 ||
      (state.hostOnly && !token) || durationSent === state.instance) return;
  durationSent = state.instance;
  request('duration', undefined, {instance:state.instance, duration:film.duration});
}
const bullets = room ? new RoomComments(film, message => socket.send(JSON.stringify(message))) : null;
const clock = () => performance.timeOrigin + performance.now();
const say = text => { $('notice').textContent = text; };
const current = () => state.position + (state.playing ? Math.max(0, clock() + timing.offset - state.at) / 1000 : 0);
const stamp = s => [Math.floor(s / 60), Math.floor(s % 60)].map(n => String(n).padStart(2, '0')).join(':');

$('create').onsubmit = async event => {
  event.preventDefault();
  const button = event.target.querySelector('button');
  button.disabled = true;
  try {
    const res = await fetch('/api/rooms', {method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({source: $('source').value.trim(), mode:$('mode').value, hostOnly:$('hostOnly').checked})});
    if (!res.ok) throw Error();
    const result = await res.json();
    if (result.controlToken) sessionStorage.setItem(tokenKey(result.room), result.controlToken);
    location.assign('/?room=' + result.room);
  } catch { say('建房失败，请检查视频直链和服务连接后重试。'); button.disabled = false; }
};

function controls() {
  const available = ready && !!state && !!film.duration && !film.error && !pending;
  const canControl = !state?.hostOnly || !!token;
  $('toggle').disabled = !available || (!canControl && !localPlayBlocked);
  $('timeline').disabled = !available || !canControl;
  $('toggle').textContent = localPlayBlocked ? '开始观看' :
    state?.waitUntil ? '取消等待' : state?.playing && current() < film.duration ? '暂停' : '播放';
}

function align() {
  if (!ready || !state) return;
  const now = clock() + timing.offset;
  if (state.waitUntil && now >= state.waitUntil && now > deadlineCheck) {
    deadlineCheck = now + 500;
    request('sync');
  }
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
  if ($('diagnostics').open) {
    const buffered = film.readyState < 3 ? '缓冲中' : '已就绪';
    $('stats').textContent = '节点 ' + ($('room').dataset.node || '…') + ' · 版本 ' + state.version +
      ' · RTT ' + Math.round(timing.rtt || 0) + ' ms · 进度差 ' + Math.round(drift*1000) +
      ' ms · 自动跳转 ' + autoSeeks + ' 次 · ' + buffered;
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
  socket.send(JSON.stringify({op, position, ...extra, viewer:op === 'sync' ? playlist.viewer : undefined, comments: op === 'sync' || undefined, token:token || undefined, version: state?.version ?? 0, request: id}));
  return id;
}
request.sequence = 0;

function connect() {
  clearTimeout(timer);
  if (terminal || !navigator.onLine) return;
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
    if (msg.type === 'comment') { bullets.receive(msg); return; }
    if (msg.type === 'comment_ack') { bullets.acknowledge(msg); return; }
    if (msg.type === 'missing') { terminal = true; $('status').textContent = '房间已过期或不存在'; return; }
    const playlistReply = playlist.pending && playlist.pending.request === msg.request;
    playlist.receipt(msg);
    if (msg.node) $('room').dataset.node = msg.node;
    const at = sent.get(msg.request);
    if (at !== undefined) {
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
        film.pause();
        bullets.frame = null;
        durationSent = null; endedReportAt = -Infinity;
        waitReported = -1; dragging = false;
        film.src = msg.state.source;
        film.load();
        $('timeline').value = 0;
        say('');
      }
      if (!state || msg.state.version > state.version) {
        reposition = true; driftControl.reset(); deadlineCheck = 0;
        clearTimeout(startTimer);
        const untilStart = msg.state.at - clock() - timing.offset;
        if (msg.state.playing && untilStart > 0) startTimer = setTimeout(align, untilStart + 2);
      }
      state = msg.state;
      $('room').dataset.version = state.version;
    }
    ready = true; retry = 400;
    $('status').textContent = state.waitUntil ? '等待成员缓冲（最多 6 秒）' : '已同步';
    $('policy').textContent = (state.mode === 'friends' ? '好友共看' : '多人放映') + ' · ' +
      (state.hostOnly ? (token ? '你是主持人' : '由主持人控制') : '成员共同控制');
    align(); controls();
    bullets.synchronize(state.timeline ?? 0);
    playlist.draw(state, !state.hostOnly || !!token, true);
    reportDuration();
  };
  ws.onclose = () => {
    if (ws !== socket) return;
    bullets.disconnect(); playlist.disconnect(); durationSent = null;
    ready = false; pending = null; sent.clear(); controls();
    if (terminal) return;
    $('status').textContent = '连接中断，正在重连…';
    timer = setTimeout(connect, retry);
    retry = Math.min(5000, retry * 2);
  };
}
$('toggle').onclick = () => {
  if (localPlayBlocked) {
    localPlayBlocked = false; align(); return;
  }
  if (state.waitUntil) { request('pause'); return; }
  request((film.ended || current() >= film.duration - 0.005) ? 'replay' : state.playing ? 'pause' : 'play');
};
$('sound').onclick = () => {
  film.muted = !film.muted;
  $('sound').textContent = film.muted ? '开启声音' : '静音';
};
$('timeline').oninput = () => { dragging = true; };
$('timeline').onchange = () => { dragging = false; request('seek', Number($('timeline').value)); };
$('invite').onclick = async () => {
  try { await navigator.clipboard.writeText(location.href); say('邀请链接已复制'); }
  catch { window.prompt('复制房间链接', location.href); }
};
film.oncanplay = align;
film.onseeked = align;
film.onended = align;
film.onloadedmetadata = () => { reportDuration(); $('timeline').max = film.duration; align(); controls(); };
film.onerror = () => { say('视频加载失败，请检查直链是否能在浏览器播放。'); controls(); };
film.ontimeupdate = () => {
  if (!dragging) $('timeline').value = film.currentTime;
  $('time').textContent = stamp(film.currentTime) + ' / ' + stamp(film.duration || 0);
};
if (room) {
  $('lobby').hidden = true; $('room').hidden = false;
  window.addEventListener('offline', () => { socket?.close(); });
  window.addEventListener('online', () => { if (!socket || socket.readyState >= WebSocket.CLOSING) connect(); });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) { timing.samples = []; driftControl.reset(); request('sync'); }
  });
  setInterval(align, 200);
  setInterval(() => {
    // A half-open socket can miss the close event; a missing heartbeat must force a new snapshot.
    if (sent.size && clock() - Math.min(...sent.values()) > 12000) socket?.close();
    else request('sync');
  }, 5000);
  if (/^[0-9a-f-]{36}$/.test(room)) connect();
  else $('status').textContent = '房间链接无效';
}
