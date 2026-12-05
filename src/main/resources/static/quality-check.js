'use strict';

// Read one complete, time-matched media segment per rendition, only on demand.
async function compareLiveQualities(options, playlistUrl) {
  const controller=new AbortController();
  const timeout=setTimeout(()=>controller.abort(),18000);
  async function get(url,limit) {
    const response=await fetch(url,{signal:controller.signal,cache:'no-store'});
    if(!response.ok)throw Error('片源返回 HTTP '+response.status);
    const reader=response.body.getReader();
    const chunks=[];
    let size=0;
    for(;;){
      const {done,value}=await reader.read();
      if(done)break;
      size+=value.length;
      if(size>limit){await reader.cancel();throw Error('样本超过读取上限');}
      chunks.push(value);
    }
    const bytes=new Uint8Array(size);
    let offset=0;
    for(const chunk of chunks){bytes.set(chunk,offset);offset+=chunk.length;}
    return {url:response.url,bytes};
  }
  try {
    const lists=await Promise.all(options.map(async option=>{
      const manifest=await get(playlistUrl(option),128*1024);
      let start=NaN,duration=NaN;
      const entries=[];
      for(const line of new TextDecoder().decode(manifest.bytes).split(/\r?\n/).map(s=>s.trim())){
        if(line.startsWith('#EXT-X-PROGRAM-DATE-TIME:'))start=Date.parse(line.slice(25));
        else if(line.startsWith('#EXTINF:'))duration=parseFloat(line.slice(8));
        else if(line==='#EXT-X-DISCONTINUITY')start=NaN;
        else if(/^#EXT-X-(?:BYTERANGE|STREAM-INF|KEY):/.test(line))
          throw Error('该播放列表不支持直接比较完整分片');
        else if(line && !line.startsWith('#') && duration>0){
          if(Number.isFinite(start))entries.push({start,duration,url:new URL(line,manifest.url).href});
          start+=duration*1000;duration=NaN;
        }
      }
      return entries;
    }));
    const matches=(a,b)=>Math.abs(a.start-b.start)<=2 && Math.abs(a.duration-b.duration)<0.003;
    const common=lists[0].slice().reverse().find(a=>lists.every(list=>list.some(b=>matches(a,b))));
    if(!common)throw Error('各档没有时间和时长都对齐的分片');
    const samples=await Promise.all(lists.map(async list=>{
      const segment=list.find(b=>matches(common,b));
      const {bytes}=await get(segment.url,12*1024*1024);
      if(!bytes.length)throw Error('收到空分片');
      return bytes;
    }));
    const descriptions=samples.map((b,i)=>options[i].label+' '+(8*b.length/common.duration/1e6).toFixed(2)+' Mbps');
    const same=[];
    samples.forEach((a,i)=>samples.slice(i+1).forEach((b,j)=>{
      if(a.length===b.length && a.every((v,k)=>v===b[k]))same.push(options[i].label+'与'+options[i+j+1].label);
    }));
    return '同一节目时间，'+descriptions.join('、')+'。'+
      (same.length?same.join('，')+'的样本字节完全相同。':'各档样本字节不同。');
  } finally {clearTimeout(timeout);controller.abort();}
}
