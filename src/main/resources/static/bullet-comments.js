'use strict';

// Room transport supplies an epoch for each uninterrupted playback timeline.
// The renderer runs on wall time so a comment can travel across a paused frame.
class RoomComments {
  constructor(video, transmit) {
    this.video = video;
    this.transmit = transmit;
    this.layer = document.getElementById('bullet-layer');
    this.input = document.getElementById('bullet-text');
    this.button = document.getElementById('bullet-send');
    this.toggle = document.getElementById('bullet-visible');
    this.status = document.getElementById('bullet-status');
    this.timeline = null;
    this.queue = [];
    this.seen = new Set();
    this.frame = null;
    this.renderer = null;
    this.slots = [];
    this.feed=document.getElementById('discussion-feed');
    this.feedRows=new Map();
    this.chatInput=document.getElementById('chat-text');
    this.chatButton=document.getElementById('chat-send');
    this.chatStatus=document.getElementById('chat-status');
    this.chatInput.oninput=()=>this.controls();
    document.getElementById('chat-form').onsubmit=e=>{e.preventDefault();this.sendChat();};
    this.setupAppearance();
    this.draft = null;
    this.awaiting = false;
    try { this.toggle.checked = localStorage.getItem('watch:comments-visible') !== 'off'; } catch {}
    this.toggle.onchange = () => {
      try { localStorage.setItem('watch:comments-visible', this.toggle.checked ? 'on' : 'off'); } catch {}
      this.queue = [];
      this.clearLayer();
    };
    document.getElementById('bullet-form').onsubmit = event => {
      event.preventDefault();
      this.submit();
    };
    this.input.addEventListener('input', () => this.controls());
    video.addEventListener('seeking', () => { this.frame = null; this.clearLayer(); this.controls(); });
    for (const event of ['loadeddata', 'seeked', 'error', 'emptied'])
      video.addEventListener(event, () => this.controls());
    if (video.requestVideoFrameCallback) {
      const observe = (_, metadata) => {
        this.frame = metadata.mediaTime;
        if (this.queue.length) this.drain();
        video.requestVideoFrameCallback(observe);
      };
      video.requestVideoFrameCallback(observe);
    }
    new ResizeObserver(() => this.clearLayer()).observe(this.layer);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) { this.queue = []; this.clearLayer(); }
    });
    setInterval(() => this.drain(), 150);
  }

  setupAppearance() {
    const settings = [
      ['speed', 1, '×'], ['size', 20, ' px'], ['opacity', 100, '%']
    ];
    const apply = (key, value, unit) => {
      const input = document.getElementById('bullet-'+key);
      input.value = value;
      const next = Number(input.value);
      if (key !== 'opacity' && this[key] !== next) this.clearLayer();
      this[key] = next;
      document.getElementById(key+'-value').textContent = next + unit;
      if (key === 'opacity') this.layer.style.opacity = next/100;
    };
    for (const [key, initial, unit] of settings) {
      const storage = 'watch:comments-'+key;
      let saved;
      try { saved = localStorage.getItem(storage); } catch {}
      apply(key, saved ?? initial, unit);
      document.getElementById('bullet-'+key).oninput = event => {
        apply(key,event.target.value,unit);
        try { localStorage.setItem(storage,event.target.value); } catch {}
      };
      window.addEventListener('storage', event => {
        if (event.key === storage) apply(key,event.newValue ?? initial,unit);
      });
    }
  }

  addToFeed(event) {
    if(!event?.id || this.feedRows.has(event.id))return;
    const stick=this.feed.scrollHeight-this.feed.scrollTop-this.feed.clientHeight<32;
    const row=document.createElement('div'), author=document.createElement('strong');
    const time=document.createElement('time'), text=document.createElement('p');
    row.className='message-row';row.dataset.created=event.created;
    author.textContent=event.author || '观众';
    time.textContent=(event.kind==='chat'?'':'弹幕 · ')+new Date(event.created).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'});
    text.textContent=event.text;
    row.append(author,time,text);
    document.getElementById('feed-empty').hidden=true;
    const later=Array.from(this.feed.children).find(el=>Number(el.dataset.created)>event.created);
    this.feed.insertBefore(row,later || null);
    this.feedRows.set(event.id,row);row.dataset.id=event.id;
    if(this.feedRows.size>100) {
      const oldest=this.feed.querySelector('.message-row');
      this.feedRows.delete(oldest.dataset.id);oldest.remove();
    }
    if(stick)this.feed.scrollTop=this.feed.scrollHeight;
  }
  async loadHistory() {
    try {
      const r=await fetch('/api/rooms/'+room+'/comments',{cache:'no-store'});
      if(r.ok)for(const event of await r.json())this.addToFeed(event);
    } catch { /* Live events continue during a history request failure. */ }
  }
  sendChat() {
    const text=this.chatInput.value.trim();
    if(!text || this.timeline===null || this.chatPending)return;
    if(!this.chatDraft || this.chatDraft.text!==text)
      this.chatDraft={op:'chat',id:roomUUID(),text,position:0,timeline:this.timeline};
    this.chatPending=true;this.controls();this.chatStatus.textContent='发送中…';
    this.transmit(this.chatDraft);
    this.chatTimer=setTimeout(()=>{this.chatPending=false;this.chatStatus.textContent='发送结果待确认，可重试。';this.controls();},4500);
  }
  synchronize(timeline) {
    if (timeline !== this.timeline) {
      this.queue = this.queue.filter(item => item.timeline >= timeline);
      this.clearLayer();
    }
    this.timeline = timeline;
    this.controls();
  }

  disconnect() {
    clearTimeout(this.chatTimer);
    if(this.chatPending)this.chatStatus.textContent='连接中断，重连后可重试。';
    this.chatPending=false;
    if (this.awaiting) this.status.textContent = '发送结果待确认，重连后可重试。';
    clearTimeout(this.ackTimer);
    this.awaiting = false;
    this.timeline = null;
    this.queue = [];
    this.clearLayer();
    this.controls();
  }

  mediaPosition() {
    if (this.empty) return null;
    if (this.live) return 0;
    if (this.externalPosition) return this.externalPosition();
    if (this.video.error || this.video.seeking || this.video.readyState < 2) return null;
    if (this.video.requestVideoFrameCallback) return this.frame;
    return this.video.currentTime;
  }

  controls() {
    this.chatButton.disabled=this.timeline===null || this.chatPending || !this.chatInput.value.trim();
    this.button.disabled = this.timeline === null || this.awaiting || this.empty ||
      (this.externalPosition && this.externalPosition()===null) ||
      (!this.live && !this.externalPosition && (this.video.seeking || this.video.readyState < 2 || !!this.video.error)) || !this.input.value.trim();
  }

  submit() {
    const text = this.input.value.trim();
    if (!text || this.awaiting || this.timeline === null) return;
    if ([...text].length > 80) { this.status.textContent = '弹幕最多 80 个字。'; return; }
    const position = this.mediaPosition();
    if (position === null) { this.status.textContent = '等画面加载后再发。'; return; }
    const now = performance.now();
    if (!this.draft || this.draft.message.text !== text || this.draft.message.timeline !== this.timeline ||
        now - this.draft.at > 80000) {
      const id = roomUUID();
      this.draft = {message: {op:'comment', id, text, position, program:this.programTime?.(), timeline:this.timeline}, at:now};
    }
    this.awaiting = true;
    this.controls();
    this.status.textContent = '发送中…';
    this.transmit(this.draft.message);
    this.ackTimer = setTimeout(() => {
      this.awaiting = false;
      this.status.textContent = '发送结果待确认，可重试。';
      this.controls();
    }, 4500);
  }

  acknowledge({id, result}) {
    if(this.chatDraft?.id===id) {
      clearTimeout(this.chatTimer);this.chatPending=false;
      const ok=result==='accepted' || result==='duplicate';
      if(ok && this.chatInput.value.trim()===this.chatDraft.text)this.chatInput.value='';
      this.chatStatus.textContent=ok?'已发送':result==='limited'?'发送较频繁，稍后再试。':'发送失败，请重试。';
      this.chatDraft=null;this.controls();return;
    }
    if (this.draft?.message.id !== id) return;
    clearTimeout(this.ackTimer);
    this.awaiting = false;
    if (result === 'accepted' || result === 'duplicate') {
      if (this.input.value.trim() === this.draft.message.text) this.input.value = '';
      this.status.textContent = '已发送';
    } else {
      this.status.textContent = ({
        invalid:'请输入 1 至 80 个可显示的字。', moved:'播放进度已变化，请在当前画面重发。',
        limited:'弹幕较密，请稍后再发。', missing:'房间已过期。'
      })[result] || '发送失败，请重试。';
    }
    this.draft = null;
    this.controls();
  }

  receive(event) {
    this.addToFeed(event);
    if(event.kind==='chat')return;
    if (!this.toggle.checked || document.hidden || this.seen.has(event.id)) return;
    this.seen.add(event.id);
    if (this.seen.size > 1024) this.seen.delete(this.seen.values().next().value);
    if (this.queue.length >= 96) this.queue.shift();
    this.queue.push({...event, received:performance.now()});
    this.drain();
  }

  clearLayer() {
    this.renderer?.destroy();
    this.renderer = null;
    this.slots = [];
  }

  drain() {
    const now = performance.now();
    this.slots = this.slots.filter(until => until > now);
    if (!this.slots.length && this.renderer) this.clearLayer();
    const frame = this.mediaPosition();
    this.queue = this.queue.filter(item => {
      if (now - item.received > 60000 || (this.timeline !== null && item.timeline < this.timeline)) return false;
      if (this.timeline !== item.timeline || frame === null || item.position > frame + 0.015) return true;
      const program = this.programTime?.();
      if (Number.isFinite(program) && Number.isFinite(item.program)) {
        if (item.program > program+20) return true;
        if (program-item.program > 3000) return false;
      }
      if (frame - item.position > 3) return false;
      const lineHeight = this.size + 8;
      const duration = 5 / this.speed;
      const lanes = Math.floor((this.layer.clientHeight - 1) / lineHeight);
      if (lanes <= this.slots.length || this.layer.clientWidth < 1) return false;
      // Recycle the live renderer after its last visible item exits, including under sustained traffic.
      if (this.renderer && this.renderer.comments.length >= 240) return false;
      this.renderer ??= new Danmaku({container:this.layer, speed:this.layer.clientWidth / duration});
      this.renderer.emit({text:item.text, mode:'rtl', style:{fontSize:this.size+'px', fontWeight:'650',
        lineHeight:lineHeight+'px', color:'#fff', textShadow:'0 1px 3px #000, 1px 0 2px #000, -1px 0 2px #000'}});
      this.slots.push(now + duration*1000 + 100);
      return false;
    });
  }
}
