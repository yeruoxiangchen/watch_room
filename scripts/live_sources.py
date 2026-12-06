"""Read a public room's advertised renditions. User accounts stay in their original players."""
import asyncio
import json
import sys
from urllib.parse import urlsplit, urlunsplit

from streamget import DouyinLiveStream, DouyuLiveStream, HuyaLiveStream


def variants(entries):
    seen = set()
    result = []
    for label, kind, value in entries:
        if not value:
            continue
        url = urlsplit(value)
        if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password:
            continue
        # Return only provider media to the browser. No arbitrary fetch/proxy endpoint.
        url = urlunsplit(('https', url.netloc, url.path, url.query, ''))
        if url not in seen:
            result.append(dict(label=str(label)[:50], kind=kind, url=url))
            seen.add(url)
    return result[:12]


async def resolve(site, url):
    client = {'huya': HuyaLiveStream, 'douyu': DouyuLiveStream, 'douyin': DouyinLiveStream}[site]()
    data = await client.fetch_web_stream_data(url)
    entries = []
    alternatives = {}
    if site == 'douyin':
        streams = data.get('stream_url') or data.get('streamUrl') or {}
        for kind, group in [('hls',streams.get('hls_pull_url_map') or streams.get('hlsPullUrlMap')),
                            ('flv',streams.get('flv_pull_url') or streams.get('flvPullUrl'))]:
            if isinstance(group,dict):
                entries.extend((label,kind,value) for label,value in group.items())
                if any(v for v in group.values()):
                    if kind=='hls':
                        flv=streams.get('flv_pull_url') or streams.get('flvPullUrl') or {}
                        alternatives.update({str(k):v for k,v in flv.items() if v})
                    break
    elif site == 'huya':
        if not (data.get('data') and data['data'][0].get('gameStreamInfoList')):
            data = await client.fetch_app_stream_data(url)
        row = await client.fetch_stream_url(data.copy(),'OD')
        if row.is_live:
            # Native Huya advertises exact rendition names and bitrates. Keep every
            # other CDN query field intact and change only its public ratio selector.
            profiles = data.get('vMultiStreamInfo') or []
            def rendition(url,rate):
                if not url:return None
                parts=urlsplit(url)
                fields=parts.query.split('&')
                if not any(k.split('=',1)[0]=='ratio' for k in fields):
                    return url if rate==0 else None
                query='&'.join(('ratio='+str(rate) if k.split('=',1)[0]=='ratio' else k) for k in fields)
                return urlunsplit(parts._replace(query=query))
            for profile in profiles or [{'iBitRate':0,'sDisplayName':'默认线路'}]:
                rate=profile.get('iBitRate')
                if not isinstance(rate,int) or rate<0:continue
                label=profile.get('sDisplayName') or (str(rate)+' kb/s' if rate else '默认线路')
                hls,flv=rendition(row.m3u8_url,rate),rendition(row.flv_url,rate)
                entries.append((label,'hls' if hls else 'flv',hls or flv))
                if hls and flv:alternatives[label]=flv
    elif data.get('is_live'):
        # Use the rate the server actually returned; several requests may fall back to one rate.
        rid = str(data['room_id'])
        async def line(rate):
            response = await client._fetch_web_stream_url(rid, str(rate))
            return response.get('data') or {}
        base = await line(0)
        rates = {str(r['rate']):str(r['name']) for r in base.get('multirates',[]) if 'name' in r and 'rate' in r}
        def add(row):
            if row.get('rtmp_live') and row.get('rtmp_url'):
                actual=str(row.get('rate',row.get('rate_id','')))
                label=rates.get(actual,'默认线路')
                if not any(previous==label for previous,_,_ in entries):
                    entries.append((label,'flv',row['rtmp_url'].rstrip('/')+'/'+row['rtmp_live'].lstrip('/')))
        add(base)
        other=[r for r in rates if r!=str(base.get('rate','0'))][:5]
        for row in await asyncio.gather(*(line(r) for r in other), return_exceptions=True):
            if isinstance(row,dict):add(row)
    rows = variants(entries)
    for row in rows:
        alt = variants([(row['label'],'flv',alternatives.get(row['label']))])
        if alt: row['fallback']=alt[0]['url']
    return rows


if __name__ == '__main__':
    try:
        result = asyncio.run(asyncio.wait_for(resolve(*sys.argv[1:]),15))
        print(json.dumps({'variants':result},ensure_ascii=False))
    except Exception:
        print('{"variants":[],"unavailable":true}')
