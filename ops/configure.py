"""Generate private per-install configuration and the provisioned Grafana dashboard."""
import json
import os
import secrets
from pathlib import Path
import yaml
from store import OPS
from probe import A,B
from urllib.parse import urlsplit

PORT=int(os.getenv('WATCH_OPS_PORT','19850'))
CONF=OPS/'config'
def addr(i):return f'127.0.0.1:{PORT+i}'
def secret(name):
    path=OPS/'secrets'/name
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as f:
            f.write(secrets.token_urlsafe(32)+'\n')
    return path.read_text().strip()

def write(path,data):
    path.write_text(yaml.safe_dump(data,allow_unicode=True,sort_keys=False))

def configure():
    os.umask(0o077)
    OPS.mkdir(parents=True,exist_ok=True,mode=0o700)
    OPS.chmod(0o700)
    for folder in ('config','secrets','prometheus','alertmanager','grafana','plugins','dashboards','provisioning/dashboards','provisioning/datasources'):
        (OPS/folder).mkdir(parents=True,exist_ok=True,mode=0o700)
    for name in ('grafana-password','grafana-key','inbox','console-password','console-key'):secret(name)
    interval=os.getenv('WATCH_SCRAPE_INTERVAL','10s')
    rules=[]
    def rule(name,expr,summary,hold='1m',severity='warning'):
        rules.append({'alert':name,'expr':expr,'for':hold,'labels':{'severity':severity},'annotations':{'summary':summary}})
    rule('RoomNodeDown','up{job="room_nodes"} == 0','房间节点指标不可达')
    rule('MonitoringProbeDown','up{job="checks"} == 0','业务探测服务不可达')
    for lane in ('entrance','a_to_b','b_to_a'):
        sel='watch_probe_ok{path="'+lane+'"}'
        fresh='watch_probe_checked_timestamp{path="'+lane+'"}'
        rule('WatchRoomPathUnavailable',sel+' == 0 or absent('+sel+') or time() - '+fresh+' > 100','房间控制或跨端更新失败 · '+lane,os.getenv('WATCH_PROBE_HOLD','1m'),'critical')
    rule('RedisUnavailable','watch_redis_ok == 0','房间状态存储不可达','30s','critical')
    rule('RoomControlSlow','watch_probe_control_ms > 1000','房主控制回执持续超过一秒','2m')
    count='sum by(platform) (increase(watch_source_total[10m]))'
    errors='sum by(platform) (increase(watch_source_total{outcome=~"error|busy|timeout"}[10m]))'
    rule('SourceResolutionErrors',f'({errors} / {count} > 0.25) and ({count} >= 5)','平台片源解析错误升高')
    rule('ReleaseGateFailed','time() - watch_release_timestamp{event="gate_failed"} < 180','候选版本未通过业务检查，查看发布记录','0s')
    rule('ReleaseRolledBack','time() - watch_release_timestamp{event="rollback"} < 180','故障版本已回退，查看发布记录','0s')
    write(CONF/'rules.yml',{'groups':[{'name':'watch-room','rules':rules}]})
    write(CONF/'prom.yml',{'global':{'scrape_interval':interval,'evaluation_interval':interval},
          'rule_files':[str(CONF/'rules.yml')],'alerting':{'alertmanagers':[{'static_configs':[{'targets':[addr(2)]}]}]},
          'scrape_configs':[{'job_name':'room_nodes','metrics_path':'/internal/metrics','static_configs':[
              {'targets':[urlsplit(url).netloc],'labels':{'node':node}} for node,url in [('a',A),('b',B)]]},
              {'job_name':'checks','static_configs':[{'targets':[addr(0)]}]}]})
    hooks=[{'url':'http://'+addr(0)+'/inbox/'+secret('inbox'),'send_resolved':True}]
    external=OPS/'secrets/external-webhook'
    if external.exists():
        url=external.read_text().strip()
        if external.stat().st_mode & 0o077 or urlsplit(url).scheme!='https':raise ValueError('external webhook requires private mode and HTTPS')
        hooks.append({'url':url,'send_resolved':True})
    write(CONF/'am.yml',{'route':{'receiver':'operators','group_by':['alertname','path','instance'],
        'group_wait':os.getenv('WATCH_ALERT_WAIT','5s'),'group_interval':'10s','repeat_interval':'4h'},
        'receivers':[{'name':'operators','webhook_configs':hooks}]})
    write(OPS/'provisioning/datasources/watch.yml',{'apiVersion':1,'datasources':[{'name':'WatchRoom','uid':'watchprom',
        'type':'prometheus','access':'proxy','url':'http://'+addr(1),'isDefault':True,'editable':False}]})
    write(OPS/'provisioning/dashboards/watch.yml',{'apiVersion':1,'providers':[{'name':'Watch Room','type':'file',
        'options':{'path':str(OPS/'dashboards')}}]})
    panels=[]
    charts=[('跨节点与校园入口 · 最近探测（1 通过）','watch_probe_ok','{{path}}'),
        ('播放控制回执（毫秒）','watch_probe_control_ms','{{path}}'),('Java 节点在线','up{job="room_nodes"}','{{node}}'),
        ('Redis 在线','watch_redis_ok','Redis'),('平台解析 · 10 分钟内请求','sum by(platform,outcome)(increase(watch_source_total[10m]))','{{platform}} / {{outcome}}'),
        ('共享观看 · 10 分钟内阶段计数','sum by(stage)(increase(watch_cast_total[10m]))','{{stage}}'),
        ('已上报播放首帧 · 10 分钟内次数','sum by(platform)(increase(watch_first_frame_total[10m]))','{{platform}}'),
        ('当前节点版本','watch_build_info','{{node}} / {{release}}'),('正在触发的告警','ALERTS{alertstate="firing"}','{{alertname}} {{path}}'),
        ('媒体首帧 P95（毫秒，节点最近 256 次）','watch_media_firstFrameP95Ms','{{node}}')]
    for i,(title,expr,legend) in enumerate(charts):
        panels.append({'id':i+1,'type':'timeseries','title':title,'gridPos':{'x':12*(i%2),'y':7*(i//2),'w':12,'h':7},
            'datasource':{'type':'prometheus','uid':'watchprom'},'targets':[{'refId':'A','expr':expr,'legendFormat':legend}]})
    (OPS/'dashboards/watch.json').write_text(json.dumps({'uid':'watchroom','title':'观影房 · 管理员','schemaVersion':39,
          'time':{'from':'now-1h','to':'now'},'refresh':'10s','panels':panels},ensure_ascii=False))
