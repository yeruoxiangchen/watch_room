'use strict';
function isLivePlaylist(source) {
  const url = new URL(source, location.origin);
  return url.pathname.toLowerCase().endsWith('.m3u8') ||
    !!nativeProvider(source) || (['www.youtube.com','youtube.com','youtu.be','m.youtube.com'].includes(url.hostname)) || (url.hostname === 'live.bilibili.com' && /^\/[1-9]\d*\/?$/.test(url.pathname));
}
function validateSource(input) {
  if (input === "/api/live-clock/index.m3u8") return input;
  if (/^\/media\/(demo\.webm|sintel\.mp4|uploads\/[a-f0-9-]{36}\.(mp4|webm))$/.test(input)) return input;
  let url;
  try { url = new URL(input); } catch {}
  if (!url || !['http:', 'https:'].includes(url.protocol) || url.username || url.password)
    throw Error('请粘贴完整播放页或视频文件地址。');
  if (['b23.tv','url.cn'].includes(url.hostname))
    throw Error('请先打开分享短链，再复制浏览器中的完整播放页地址。');
  return input;
}

function uploadVideo(file, output) {
  const format = file?.name.split('.').pop().toLowerCase();
  if (!['webm','mp4'].includes(format)) throw Error('请选择 MP4 或 WebM 视频。');
  if (!file.size || file.size > 256*1024*1024) throw Error('请选择 256 MiB 以内的非空视频。');
  return new Promise((resolve,reject) => {
    const req = new XMLHttpRequest();
    req.open('POST','/api/uploads');
    req.setRequestHeader('Content-Type','video/'+format);
    req.responseType = 'json';
    output.textContent = '正在上传…';
    req.upload.onprogress = event => {
      if (event.lengthComputable) output.textContent = '正在上传 '+Math.floor(event.loaded/event.total*100)+'%';
    };
    req.onload = () => req.status === 200 && req.response?.source ? resolve(req.response.source) :
      reject(Error(({413:'文件超过上传上限。',415:'视频格式与扩展名不符。',507:'服务器上传空间已满。'})[req.status] || '上传失败，请重试。'));
    req.onerror = () => reject(Error('上传中断，请检查连接后重试。'));
    req.send(file);
  });
}

const roomIdPattern = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i;
// Keep only the last desktop room's credentials in this OS user's WebView profile.
function lastDesktopRoom() {
  if (!navigator.userAgent.includes('WatchRoomDesktop/')) return null;
  try {
    const saved=JSON.parse(localStorage.getItem('watch:desktop-room'));
    if (saved && roomIdPattern.test(saved.id) && saved.until>Date.now()) return saved;
    localStorage.removeItem('watch:desktop-room');
  } catch {}
  return null;
}
function rememberDesktopRoom(id,owner,member) {
  if (!navigator.userAgent.includes('WatchRoomDesktop/')) return;
  try {
    localStorage.setItem('watch:desktop-room', JSON.stringify({id,owner,member,until:Date.now()+86400000}));
  } catch {}
}
function recentRooms() {
  try {
    const entries = JSON.parse(localStorage.getItem('watch:recent') || '[]');
    return entries.filter(entry => roomIdPattern.test(entry.id)).slice(0,8);
  } catch { return []; }
}
function rememberRoom(id,name) {
  try {
    const items = [{id,name}, ...recentRooms().filter(entry => entry.id !== id)];
    localStorage.setItem('watch:recent',JSON.stringify(items.slice(0,8)));
  } catch {}
}
function prepareLobby() {
  const form = $('create');
  $('clock-source').onclick = () => {
    $('source').value='/api/live-clock/index.m3u8';
    $('source-live').checked=true;
  };
  const selectMode = () => {
    const mode = form.elements.start.value;
    $('empty-note').hidden = mode !== 'empty';
    $('create-link').hidden = mode !== 'link';
    $('create-upload').hidden = mode !== 'upload';
    $('create-status').textContent = '';
  };
  form.elements.start.forEach(el => el.onchange = selectMode);
  const start = async sample => {
    const button = form.querySelector('button[type=submit]');
    if (button.disabled) return;
    button.disabled = $('sample').disabled = true;
    const status = $('create-status');
    try {
      const mode = form.elements.start.value;
      let source = '', title = '';
      if (sample) {
        source = '/media/sintel.mp4';
        const available = await fetch(source,{method:'HEAD'});
        if (!available.ok) source = 'https://download.blender.org/durian/trailer/sintel_trailer-1080p.mp4';
        title = 'Sintel · 预告片';
      }
      else if (mode === 'link') source = validateSource($('source').value.trim());
      else if (mode === 'upload') {
        const file = $('create-file').files[0];
        source = await uploadVideo(file,status);
        title = [...file.name].slice(0,80).join('');
      }
      status.textContent = '正在创建房间…';
      const liveHls = !sample && mode === 'link' && $('source-live').checked;
      if (liveHls && !isLivePlaylist(source))
        throw Error('HLS 直播需要以 .m3u8 结尾的播放列表地址。');
      const res = await fetch('/api/rooms', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({fixedRoom:!sample && $('gather').checked, partySize:!sample && $('gather').checked ? 1 : 0, source, liveHls, title, empty:!source, name:$('room-name').value.trim(), mode:$('mode').value, hostOnly:$('hostOnly').checked})});
      if (!res.ok) throw Error('建房失败，请检查视频播放页地址后重试。');
      const info = await res.json();
      if (info.controlToken) sessionStorage.setItem(tokenKey(info.room),info.controlToken);
      location.assign('/?room='+info.room);
    } catch (error) {
      status.textContent = error.message;
      button.disabled = $('sample').disabled = false;
    }
  };
  form.onsubmit = event => { event.preventDefault(); start(false); };
  $('sample').onclick = () => start(true);
  $('join-room').onsubmit = event => {
    event.preventDefault();
    const value = $('invitation').value.trim();
    let id = value;
    if (!roomIdPattern.test(id)) {
      try { const params=new URL(value,location.origin).searchParams; id=params.get('invite') || params.get('room'); } catch {}
    }
    if (roomIdPattern.test(id)) location.assign('/?invite='+id.toLowerCase());
    else $('join-status').textContent = '请输入邀请链接或完整房间 ID。';
  };
  const drawRecent = () => {
    const list = $('recent-list');
    list.replaceChildren();
    for (const item of recentRooms()) {
      const link = document.createElement('a');
      link.href = '/?room='+item.id; link.textContent = item.name;
      list.append(link);
    }
    if (!list.childElementCount) list.textContent = '访问过的房间会出现在这里。';
  };
  drawRecent();
  window.addEventListener('pageshow', drawRecent);
}
