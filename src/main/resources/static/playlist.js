'use strict';

function roomUUID() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-');
}

function roomViewerId() {
  try {
    const saved = localStorage.getItem('watch:viewer');
    if (saved) return saved;
    const id = roomUUID();
    localStorage.setItem('watch:viewer', id);
    return id;
  } catch { return roomUUID(); }
}

function mediaTitle(source) {
  if (source === '/media/demo.webm') return '同映演示短片';
  const url = new URL(source, location.href);
  const filename = url.pathname.split('/').pop() || url.hostname;
  try { return decodeURIComponent(filename); } catch { return filename; }
}

class RoomPlaylist {
  constructor(send) {
    this.send = send;
    this.viewer = roomViewerId();
    this.form = document.getElementById('queue-form');
    this.source = document.getElementById('queue-source');
    this.title = document.getElementById('queue-title');
    this.list = document.getElementById('queue-items');
    this.next = document.getElementById('queue-next');
    this.vote = document.getElementById('queue-vote');
    this.status = document.getElementById('queue-status');
    this.form.onsubmit = event => {
      event.preventDefault();
      const source = this.source.value.trim();
      let title;
      try {
        if (source !== '/media/demo.webm' && !/^https?:\/\//i.test(source)) throw Error();
        title = this.title.value.trim() || [...mediaTitle(source)].slice(0,80).join('');
      } catch { this.status.textContent = '请输入可播放的 HTTP(S) 视频直链。'; return; }
      if (this.draft?.source !== source || this.draft?.title !== title)
        this.draft = {source,title,item:roomUUID()};
      this.command('enqueue', this.draft);
    };
    this.next.onclick = () => this.command('next');
    this.vote.onclick = () => this.command('voteSkip');
  }

  command(op, args = {}) {
    if (this.pending || !this.state || !this.online) return;
    const request = this.send(op, {instance:this.state.instance, queueVersion:this.state.queueVersion, ...args});
    if (request) {
      this.pending = {request,op};
      this.status.textContent = '提交中…';
      this.draw(this.state, this.canEdit, true);
    }
  }

  receipt(msg) {
    if (!this.pending || this.pending.request !== msg.request) return;
    const op = this.pending.op;
    this.pending = null;
    if (msg.type === 'state') {
      this.status.textContent = op === 'voteSkip' ? '投票已处理。' : '片单已更新。';
      if (op === 'enqueue') {
        this.source.value = ''; this.title.value = ''; this.draft = null;
      }
    } else {
      this.status.textContent = ({forbidden:'仅主持人可管理片单。', full:'待播影片已满（24 部）。',
        conflict:'片单或正在播放的影片已变化，请重新选择。', empty:'暂无待播影片。',
        ineligible:'本轮投票已经开始，请等待下一轮。', tooFew:'至少两位观众在线才能投票。',
        invalid:'请检查直链与片名（最多 80 个字）。'})[msg.type] || '操作失败，请重试。';
    }
  }

  disconnect() {
    if (this.pending) this.status.textContent = '连接中断，请在重连后核对片单。';
    this.pending = null;
    if (this.state) this.draw(this.state, this.canEdit, false);
  }

  draw(state, canEdit, online) {
    const disabled = !online || !!this.pending;
    const items = state.queue || [];
    this.state = state;
    this.canEdit = canEdit;
    this.online = online;
    const key = [state.instance,state.queueVersion,canEdit,disabled].join('/');
    if (key !== this.drawKey) {
      this.drawKey = key;
      document.getElementById('now-playing').textContent = '正在播放 · ' + (state.title || mediaTitle(state.source));
      this.form.querySelector('button').disabled = disabled;
      this.source.disabled = this.title.disabled = !!this.pending;
      this.list.replaceChildren();
      items.forEach((item,index) => {
        const row = document.createElement('li');
        const label = document.createElement('span');
        label.textContent = item.title;
        row.append(label);
        if (canEdit) {
          for (const [op,text,boundary] of [['moveUp','上移',index===0],['moveDown','下移',index===items.length-1],
            ['playItem','立即播放',false],['removeItem','移除',false]]) {
            const button = document.createElement('button');
            button.type = 'button'; button.className = 'secondary'; button.textContent = text;
            button.disabled = disabled || boundary;
            button.onclick = () => this.command(op, {item:item.id});
            row.append(button);
          }
        }
        this.list.append(row);
      });
      document.getElementById('queue-empty').hidden = !!items.length;
      this.next.hidden = !canEdit;
      this.next.disabled = this.vote.disabled = disabled || !items.length;
    }
    const ballot = state.ballot;
    document.getElementById('queue-ballot').textContent = ballot ? '已投 ' + ballot.count + ' / 需要 ' + ballot.required + ' 票' : '';
  }
}
