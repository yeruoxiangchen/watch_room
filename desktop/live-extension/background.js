'use strict';
importScripts('media.js','account.js');
const allowed=/^https:\/\/(?:www\.huya\.com\/[\w-]{1,64}|www\.douyu\.com\/[\w-]{1,64}|live\.douyin\.com\/\d{1,24}|www\.youtube\.com\/(?:live\/[\w-]{11}|watch\?v=[\w-]{11}))$/;
function sameRoom(tab,source) {
  if(!tab.url)return false;
  const a=new URL(tab.url),b=new URL(source);
  if(a.origin!==b.origin)return false;
  if(b.hostname==='www.youtube.com') {
    const video=u=>u.pathname==='/watch'?u.searchParams.get('v'):u.pathname.split('/')[2];
    return video(a)===video(b);
  }
  return a.pathname.replace(/\/$/,'')===b.pathname;
}
async function handle(m,sender) {
  const parent=sender.tab?.id;
  if(!Number.isInteger(parent) || sender.frameId!==0 || !allowed.test(m.source))return {error:'直播地址无效'};
  const key=String(parent), pair=(await chrome.storage.session.get(key))[key];
  if(m.command==='close') {
    if(pair?.source===m.source){await chrome.storage.session.remove(key);await closePlayer(pair);}
    return {};
  }
  let tab=pair?.source===m.source?await chrome.tabs.get(pair.tab).catch(()=>null):null;
  if(m.command==='open') {
    if(!tab || !sameRoom(tab,m.source))tab=await chrome.tabs.create({url:m.source,openerTabId:parent});
    else await chrome.tabs.update(tab.id,{active:true});
    await chrome.storage.session.set({[key]:{tab:tab.id,source:m.source}});
    return {opened:true};
  }
  if(!tab || !sameRoom(tab,m.source))return {waiting:true};
  const accountCommand=['identity','qualities','chooseQuality'].includes(m.command);
  if(!accountCommand && !['control','sample'].includes(m.command))return {error:'未知操作'};
  const rows=await chrome.scripting.executeScript({target:{tabId:tab.id},func:accountCommand ? nativeAccount : nativeMedia,args:[m.command,m.options||{}]});
  return rows[0]?.result || {waiting:true};
}
chrome.runtime.onMessage.addListener((m,s,respond)=>{handle(m,s).then(respond,()=>respond({waiting:true}));return true;});
chrome.action.onClicked.addListener(async tab=>{
  const entries=Object.entries(await chrome.storage.session.get(null));
  const pair=entries.find(([,v])=>v.tab===tab.id && sameRoom(tab,v.source));
  if(!pair)return;
  const parent=Number(pair[0]);
  try {
    const capture=await chrome.tabCapture.getMediaStreamId({targetTabId:tab.id,consumerTabId:parent});
    await chrome.tabs.sendMessage(parent,{capture,source:pair[1].source});
    await chrome.tabs.update(parent,{active:true});
  } catch { await chrome.tabs.sendMessage(parent,{captureError:'请回房间选择「显示直播画面」，并选中原站标签页。',source:pair[1].source}).catch(()=>{}); }
});
async function closePlayer(pair){
  const tab=await chrome.tabs.get(pair.tab).catch(()=>null);
  if(tab && sameRoom(tab,pair.source))await chrome.tabs.remove(tab.id).catch(()=>{});
}
chrome.tabs.onRemoved.addListener(async id=>{
  const pairs=Object.entries(await chrome.storage.session.get(null));
  const owned=pairs.find(([k])=>Number(k)===id);if(owned)await closePlayer(owned[1]);
  await chrome.storage.session.remove(pairs.filter(([k,v])=>Number(k)===id || v.tab===id).map(([k])=>k));
});
