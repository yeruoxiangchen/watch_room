"""Take an online Redis snapshot. Stage a Redis 7 multipart AOF only into an empty offline directory."""
import argparse
from datetime import datetime,timezone
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from store import DATA
def tool(name):
    found=os.getenv(name.upper().replace('-','_')) or shutil.which(name)
    return found or str(Path('/data/zjr/video_clip_studio/tools/redis/src')/name)

def check(path):
    subprocess.run([tool('redis-check-rdb'),str(path)],check=True,stdout=subprocess.DEVNULL)

def main():
    p=argparse.ArgumentParser()
    subs=p.add_subparsers(dest='cmd',required=True)
    subs.add_parser('backup')
    restore=subs.add_parser('stage-restore')
    restore.add_argument('snapshot',type=Path);restore.add_argument('destination',type=Path)
    args=p.parse_args();os.umask(0o077)
    if args.cmd=='backup':
        backups=DATA/'operations/backups';backups.mkdir(parents=True,mode=0o700,exist_ok=True)
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        dest=backups/(stamp+'.rdb')
        with tempfile.TemporaryDirectory(dir=backups) as tmp:
            part=Path(tmp)/'state.rdb'
            subprocess.run([tool('redis-cli'),'-h','127.0.0.1','-p',os.getenv('WATCH_REDIS_PORT','19849'),'--rdb',str(part)],check=True)
            check(part);part.replace(dest)
        print(dest,flush=True)
    else:
        target=args.destination.resolve()
        if target==(DATA/'redis').resolve() or target.exists():p.error('use a new directory outside the active Redis data directory')
        check(args.snapshot)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            stage=Path(tmp)/'restore';aof=stage/'appendonlydir';aof.mkdir(parents=True)
            name='appendonly.aof.1.base.rdb'
            shutil.copyfile(args.snapshot,aof/name)
            (aof/'appendonly.aof.manifest').write_text(f'file {name} seq 1 type b\n')
            stage.rename(target)
        print(target)
if __name__=='__main__':main()
