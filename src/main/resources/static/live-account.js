'use strict';
class LiveAccountPanel {
  constructor(player) {
    this.player=player;
    this.generation=0;
    $('account-refresh').onclick=()=>this.inspect(true);
    $('account-bind').onclick=()=>this.bind();
    $('account-unbind').onclick=()=>this.unlink();
    $('account-quality').onchange=()=>this.choose();
    this.clear();
    window.addEventListener('storage',event=>{
      if (!this.source || (event.key!==null && event.key!==this.key)) return;
      this.bound=localStorage.getItem(this.key)||'';
      this.inspect(false);
    });
  }
  clear() {
    this.generation++;
    this.source='';
    this.observed='';
    this.bound='';
    $('live-account').hidden=true;
    this.render('请在原站完成登录，然后刷新账号。');
  }
  open(source) {
    this.clear();
    if (!this.player.bridge) return;
    this.source=source;
    this.key='watch:live-account:'+new URL(source).hostname;
    try { this.bound=localStorage.getItem(this.key)||''; } catch {}
    $('live-account').hidden=false;
    this.inspect(false);
  }
  render(note, qualities=[], current='') {
    $('account-status').textContent=note;
    $('account-bind').hidden=!this.observed || this.observed===this.bound;
    $('account-unbind').hidden=!this.bound;
    const select=$('account-quality');
    select.replaceChildren(new Option('选择画质',''));
    for (const label of qualities) select.add(new Option(label,label));
    select.value=qualities.includes(current)?current:'';
    $('account-quality-label').hidden=!qualities.length;
  }
  async inspect(openMenu) {
    if (!this.source) return;
    const generation=++this.generation;
    const info=await this.player.call('identity');
    if (generation!==this.generation) return;
    this.observed=info.account||'';
    if (!this.observed) {
      const note=info.status==='guest'?'原站当前为游客，请先登录。':'请在原站打开个人账号菜单后刷新。若一直无法识别，请检查扩展或客户端是否已更新。';
      this.render((this.bound?'已保存的绑定尚未验证。':'')+note);return;
    }
    if (this.bound!==this.observed) {
      this.render('原站当前账号：'+this.observed+'。请确认后绑定到本设备。');return;
    }
    const options={account:this.bound,openMenu};
    let result=await this.player.call('qualities',options);
    for(let retry=0;openMenu && !result.error && !result.qualities?.length && retry<3;retry++) {
      if(generation!==this.generation) return;
      await new Promise(resolve=>setTimeout(resolve,220));
      if(generation!==this.generation) return;
      result=await this.player.call('qualities',options);
    }
    if(generation!==this.generation) return;
    if(result.account!==this.bound || result.error) {
      this.observed='';this.render(result.error||'原站状态发生变化，请刷新。');return;
    }
    this.render('当前账号：'+this.bound+(result.qualities?.length?'':'。请打开原站画质菜单后刷新。'),result.qualities,result.current);
  }
  async bind() {
    const account=this.observed,generation=++this.generation;
    if (!account) return;
    const info=await this.player.call('identity');
    if (generation!==this.generation) return;
    if (account!==info.account) {await this.inspect(false);return;}
    try {localStorage.setItem(this.key,account);} catch {this.render('浏览器未允许保存绑定。');return;}
    this.bound=account;await this.inspect(true);
  }
  unlink() {
    try {localStorage.removeItem(this.key);} catch {this.render('浏览器未允许移除绑定。');return;}
    this.generation++;
    this.bound='';this.render('已解除本设备绑定。');
  }
  async choose() {
    const label=$('account-quality').value, account=this.bound;
    if (!label || !account) return;
    const generation=++this.generation;
    const result=await this.player.call('chooseQuality',{account,label});
    if(generation!==this.generation) return;
    if(!result.submitted) {this.render(result.error||'未送达原站播放器，请刷新。');return;}
    $('account-status').textContent='已请求 '+label+'，正在核对原站选择。';
    for(let attempt=0;attempt<6;attempt++) {
      await new Promise(resolve=>setTimeout(resolve,450));
      if(generation!==this.generation) return;
      const state=await this.player.call('qualities',{account});
      if(generation!==this.generation) return;
      if(state.account!==account) {await this.inspect(false);return;}
      if(state.current===label) {
        this.render('原站已选 '+label+'。实际分辨率见下方播放数据。',state.qualities,state.current);return;
      }
    }
    this.render('已发送请求，原站尚未确认该档位；请刷新或查看原播放器。',result.qualities);
  }
}
