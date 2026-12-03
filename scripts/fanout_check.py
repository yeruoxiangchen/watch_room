"""Measure two real JVMs under sparse and shared room placement. Keep queries outside timed sections."""
import asyncio
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from playwright.async_api import async_playwright

data = Path(sys.argv[1])
legacy = "--global" in sys.argv[2:]
base = ["http://127.0.0.1:"+os.getenv(k,v) for k,v in (("WATCH_PORT_A","19841"),("WATCH_PORT_B","19842"))]
redis = os.getenv("REDIS_CLI") or shutil.which("redis-cli") or "/data/zjr/video_clip_studio/tools/redis/src/redis-cli"
def cli(*args):
    return subprocess.check_output([redis,"-p",os.getenv("WATCH_REDIS_PORT","19849"),"--raw",*args],text=True)
def sample():
    ticks = 0
    for node in ("node-a","node-b"):
        pid = json.loads((data/"run"/(node+".json")).read_text())["pid"]
        stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()
        ticks += int(stat[11])+int(stat[12])
    traffic = dict(l.split(":",1) for l in cli("INFO","stats").splitlines() if ":" in l)
    return ticks,int(traffic["total_net_output_bytes"])

async def run(browser, shared):
    pages = [await browser.new_page() for _ in base]
    try:
        for pg,url in zip(pages,base):
            await pg.goto(url)
            await pg.evaluate("""() => {
              window.rooms=new Map();
              window.attach=id=>new Promise(resolve=>{
                const s={w:new WebSocket('ws://'+location.host+'/ws/rooms/'+id),v:0};
                rooms.set(id,s);
                s.w.onmessage=e=>{const m=JSON.parse(e.data);s.v=Math.max(s.v,m.state.version);
                  if(m.request && s.done)s.done(m);resolve();};
              });
              window.exercise=async ids=>{
                const times=[];
                for(let i=0;i<30;i++) for(const id of ids){
                  const s=rooms.get(id), start=performance.now();
                  const ack=await new Promise(done=>{s.done=done;
                    s.w.send(JSON.stringify({op:'seek',position:i,version:s.v,request:'m'+i}));});
                  if(ack.type!=='state')throw Error('control rejected');
                  times.push(performance.now()-start);
                }
                return times;
              };
            }""")
        groups=[[],[]]
        for i in range(12):
            pg=pages[i%2]
            rid=(await (await pg.request.post(base[i%2]+"/api/rooms",data={})).json())["room"]
            groups[i%2].append(rid)
            await pg.evaluate("id=>attach(id)",rid)
            if shared: await pages[1-i%2].evaluate("id=>attach(id)",rid)
        channels = ["watch:v1:changes" if legacy else "watch:v2:changes:"+rid for group in groups for rid in group]
        n=list(map(int,cli("PUBSUB","NUMSUB",*channels).splitlines()[1::2]))
        assert all(x==(2 if shared or legacy else 1) for x in n), n
        ticks, output = sample()
        times=await asyncio.gather(*(pg.evaluate("ids=>exercise(ids)",ids) for pg,ids in zip(pages,groups)))
        # All subscribers must see the last command, including remote readers.
        for pg in pages:
            await pg.wait_for_function("[...rooms.values()].every(s=>s.v===31)")
        end_ticks,end_output=sample()
        delays=sorted(times[0]+times[1])
        return {"rooms":12,"commands":len(delays),"redis_node_deliveries_from_numsub":sum(n)*30,
                "redis_output_bytes_during_run":end_output-output,
                "both_jvms_cpu_ms":round(1000*(end_ticks-ticks)/os.sysconf("SC_CLK_TCK")),
                "command_ack_p95_ms":round(delays[math.ceil(.95*len(delays))-1],2),"all_observed_final_version":True}
    finally:
        for pg in pages: await pg.close()
async def main():
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(args=["--no-sandbox"])
        try: result={s:await run(browser,s=="shared") for s in ("sparse","shared")}
        finally: await browser.close()
    out=data/"checks/fanout.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result,indent=2)+"\n")
    print(out.read_text())
asyncio.run(asyncio.wait_for(main(),120))
