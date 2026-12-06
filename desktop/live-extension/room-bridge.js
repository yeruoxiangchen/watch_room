'use strict';
(() => {
  if (top!==window || !location.search.match(/^\?room=[a-f0-9-]{36}$/) ||
      !(location.origin==='https://10.102.33.100:19843' || ['127.0.0.1','localhost'].includes(location.hostname))) return;
  document.documentElement.dataset.liveBridge='extension';
  window.addEventListener('message',async e=>{
    if(e.source!==window || e.origin!==location.origin || e.data?.channel!=='watch-native-request')return;
    const {id,command,source,options}=e.data;
    try {
      const result=await chrome.runtime.sendMessage({command,source,options});
      window.postMessage({channel:'watch-native-reply',id,result},location.origin);
    } catch { window.postMessage({channel:'watch-native-reply',id,result:{error:'扩展未连接，请刷新房间'}},location.origin); }
  });
  chrome.runtime.onMessage.addListener(m=>{
    if(m.capture || m.captureError) window.postMessage({channel:'watch-native-capture',...m},location.origin);
  });
})();
