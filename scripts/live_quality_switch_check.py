"""Exercise actual HLS decoding and live-quality comparison with three marked test streams."""
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect

DATA = Path(os.environ['TMPDIR']).parent
ORIGIN = 'http://127.0.0.1:19841'
QUALITIES = [(10000,'原画','red'),(400,'蓝光','lime'),(250,'超清','blue')]
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH','/data/zjr/enterprise_kb_agent/cache/browsers')

async def main():
    ffmpeg=shutil.which('ffmpeg') or '/data/zjr/video_clip_studio/tools/ffmpeg/ffmpeg'
    with tempfile.TemporaryDirectory(dir=DATA/'tmp') as temp:
        root=Path(temp)
        for q,_,color in QUALITIES:
            folder=root/str(q)
            folder.mkdir()
            subprocess.run([ffmpeg,'-loglevel','error','-f','lavfi','-i',f'color={color}:s=320x180:r=12',
                '-t','8','-c:v','libx264','-threads','1','-g','12','-sc_threshold','0','-an','-f','hls',
                '-hls_list_size','0','-hls_time','1','index.m3u8'],cwd=folder,check=True)
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(args=['--no-sandbox','--autoplay-policy=no-user-gesture-required'])
            page=await browser.new_page()
            async def media(route):
                parts=urlsplit(route.request.url)
                if parts.path.endswith('/choices'):
                    await route.fulfill(json=[dict(quality=q,label=name,codec='avc') for q,name,_ in QUALITIES])
                elif parts.path.endswith('/index.m3u8'):
                    q=parse_qs(parts.query)['quality'][0]
                    manifest=(root/q/'index.m3u8').read_text().replace('#EXT-X-ENDLIST','')
                    manifest=manifest.replace('#EXTINF:', '#EXT-X-PROGRAM-DATE-TIME:2026-12-04T00:00:00Z\n#EXTINF:',1)
                    manifest=manifest.replace('\nindex','\n/quality-fixture/'+q+'/index')
                    await route.fulfill(content_type='application/vnd.apple.mpegurl',body=manifest)
                else:await route.continue_()
            async def segment(route):
                _,q,file=urlsplit(route.request.url).path.rsplit('/',2)
                await route.fulfill(path=root/q/file,content_type='video/mp2t')
            await page.route('**/api/bilibili/live/6/**',media)
            await page.route('**/quality-fixture/**',segment)
            res=await page.request.post(ORIGIN+'/api/rooms',data={'source':'https://live.bilibili.com/6'})
            await page.goto(ORIGIN+'/?room='+(await res.json())['room'])
            await expect(page.locator('.controls #bili-quality')).to_be_enabled()
            await expect(page.locator('#bili-source option[value=host]')).to_have_js_property('disabled', True)
            await page.locator('#playback-settings > summary').click()
            selected=[]
            for i in (0,1,2,0):
                q,label,_=QUALITIES[i]
                await page.locator('#bili-quality').select_option(str(q))
                await expect(page.locator('#live-quality-info')).to_contain_text(label+' · 当前画面 320 × 180 · 当前分片',timeout=18000)
                await page.wait_for_function("""i=>{
                  const ctx=document.createElement('canvas').getContext('2d');ctx.drawImage(film,0,0,1,1);
                  const rgb=ctx.getImageData(0,0,1,1).data;return rgb[i]>200 && rgb[(i+1)%3]<30;
                }""",arg=i)
                selected.append(label)
                if i==2:
                    await page.evaluate('biliPlayer.retry()')
                    await expect(page.locator('#bili-quality')).to_have_value(str(q))
                    await expect(page.locator('#live-quality-info')).to_contain_text(label+' · 当前画面',timeout=18000)
            await page.locator('#quality-check').click()
            await expect(page.locator('#quality-result')).to_contain_text('各档样本字节不同')
            # Simulate an upstream alias returning one segment at two advertised qualities.
            await page.route('**/quality-fixture/400/*.ts',lambda r:r.fulfill(path=root/'250'/urlsplit(r.request.url).path.split('/')[-1],content_type='video/mp2t'))
            await page.locator('#quality-check').click()
            await expect(page.locator('#quality-result')).to_contain_text('蓝光与超清的样本字节完全相同')
            print(json.dumps({'decoded_frame_switches':selected,'same_segment_detected':True,'retry_preserved':True},ensure_ascii=False))
            await browser.close()
asyncio.run(main())
