// Fake only the vendor SDK. Both real room pages, WebSockets and Redis remain in use.
window.YT={Player:class {
  constructor(mount,config) {
    this.mount=mount; this.events=config.events;this.code=-1;this.t=0;this.at=performance.now();
    queueMicrotask(()=>this.events.onReady({target:this}));
  }
  getDuration(){return 120;}
  getCurrentTime(){return this.t+(this.code===1?(performance.now()-this.at)/1000:0);}
  getPlayerState(){return this.code;}
  seekTo(t){this.t=t;this.at=performance.now();}
  change(code){this.t=this.getCurrentTime();this.at=performance.now();this.code=code;this.events.onStateChange({data:code});}
  playVideo(){this.change(1);}
  pauseVideo(){this.change(2);}
  mute(){this.muted=true;}
  unMute(){this.muted=false;}
  setVolume(v){this.volume=v;}
  destroy(){this.mount.remove();}
}};
window.onYouTubeIframeAPIReady();
