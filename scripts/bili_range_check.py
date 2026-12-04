"""Compare the room's Range bodies with the public CDN and check eight identical requests."""
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError

hosts=["http://127.0.0.1:"+os.environ[k] for k in ("WATCH_PORT_A","WATCH_PORT_B")]
bv="BV1ZR1XzLE8t"
def get(url, byte_range=None):
    headers={"User-Agent":"Mozilla/5.0","Referer":"https://www.bilibili.com/"}
    if byte_range:headers["Range"]=byte_range
    try:r=build_opener(ProxyHandler({})).open(Request(url,headers=headers),timeout=20)
    except HTTPError as e:r=e
    with r:return r.status,r.headers.get("Content-Range"),r.read()
def stats():
    return [json.loads(get(h+"/internal/media-metrics")[2]) for h in hosts]
api="https://api.bilibili.com/x/"
cid=json.loads(get(api+"web-interface/view?bvid="+bv)[2])["data"]["cid"]
query=urlencode(dict(bvid=bv,cid=cid,qn=80,fnval=1,platform="html5"))
media=json.loads(get(api+"player/playurl?"+query)[2])["data"]["durl"][0]
cdn=media["url"]
path="/api/bilibili/"+bv+"/1/media"
for bounds in ("127-700225","1888011-2588011","-100",f"{max(0, media['size']-100001)}-"):
    r="bytes="+bounds
    expected=get(cdn,r);actual=get(hosts[0]+path,r)
    assert actual[:2]==expected[:2],(bounds,actual[:2],expected[:2])
    if expected[0]==206:assert expected[2]==actual[2]
r="bytes=2989000-4037575"
expected=get(cdn,r)
assert expected[0]==206 and len(expected[2])==1048576
before=stats()
barrier=Barrier(8)
def reader(i):
    barrier.wait();return get(hosts[i%2]+path,r)
with ThreadPoolExecutor(max_workers=8) as pool:
    for response in pool.map(reader,range(8)):assert response==expected
after=stats()
delta=lambda k:sum(row[k] for row in after)-sum(row[k] for row in before)
assert delta("upstreamMediaBytes")<=2*len(expected[2]),after
print(json.dumps(dict(range_bytes=len(expected[2]),clients=8,delivered_bytes=8*len(expected[2]),
    upstream_bytes=delta("upstreamMediaBytes"),joins=delta("joinedMediaResponses"),hits=delta("completeResponseHits"),
    sha256=hashlib.sha256(expected[2]).hexdigest()),indent=2))
