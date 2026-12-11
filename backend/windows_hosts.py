"""Separate credentials and latest CPU sensor samples for physical Windows hosts."""
import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .vm_monitoring import NODE_ID, number, registry as vm_registry


def registry_path():
    return Path(os.getenv('MONITOR_HOSTS_FILE') or
                Path(os.getenv('MONITOR_NODES_FILE','runtime/monitor-private/nodes.json')).with_name('windows-hosts.json'))


def registry():
    try:
        hosts=json.loads(registry_path().read_text(encoding='utf-8-sig')).get('hosts',{})
        return hosts if isinstance(hosts,dict) else {}
    except (OSError,ValueError,AttributeError):
        return {}


def authenticate(host_id, token):
    host=registry().get(host_id,{})
    if not isinstance(host,dict):return False
    expected=host.get('token_sha256','')
    return bool(host.get('enabled') and isinstance(token,str) and 32<=len(token)<=256 and
                isinstance(expected,str) and len(expected)==64 and hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(),expected))


def validate(data):
    if not isinstance(data,dict) or data.get('platform')!='Windows' or data.get('scope')!='physical_host' or data.get('source')!='LibreHardwareMonitor/Library':
        raise ValueError('Chỉ nhận nhiệt độ máy thật Windows từ LibreHardwareMonitor')
    try:
        stamp=datetime.fromisoformat(data['sampled_at'])
        if stamp.tzinfo is None or abs((datetime.now(timezone.utc)-stamp).total_seconds())>120:
            raise ValueError('Đồng hồ máy Windows lệch quá 120 giây')
        status=data['status']
        if status not in ('ok','no_cpu_sensor','provider_unavailable'):
            raise ValueError('Trạng thái cảm biến Windows không hợp lệ')
        sensors=data['sensors']
        if not isinstance(sensors,list) or len(sensors)>32 or (status=='ok') != bool(sensors):
            raise ValueError('Danh sách cảm biến Windows không hợp lệ')
        clean=[]; seen=set()
        import re
        for sensor in sensors:
            if not isinstance(sensor,dict):
                raise ValueError('Cảm biến Windows không hợp lệ')
            identifier=sensor.get('id','')
            if not isinstance(identifier,str) or not re.fullmatch(r'/(?:intelcpu|amdcpu)/[0-9]+/temperature/[0-9]+',identifier) or identifier in seen:
                raise ValueError('Chỉ nhận cảm biến CPU Intel/AMD; không thay bằng SSD/GPU')
            name=sensor.get('name','')
            if not isinstance(name,str) or not 1<=len(name)<=80:
                raise ValueError('Tên cảm biến CPU không hợp lệ')
            seen.add(identifier)
            clean.append({'id':identifier,'name':name,'celsius':number(sensor.get('celsius'),-20,150)})
        return {'platform':'Windows','scope':'physical_host','source':'LibreHardwareMonitor/Library',
                'sampled_at':stamp.isoformat(),'status':status,'sensors':clean,
                'received_at':datetime.now(timezone.utc).isoformat()}
    except (KeyError,TypeError,OverflowError):
        raise ValueError('Thiếu hoặc sai định dạng nhiệt độ máy Windows') from None


def store(cache, host_id, data):
    clean=validate(data)
    cache.set('monitor:windows-host:'+host_id,json.dumps(clean,ensure_ascii=False))
    return clean


def list_hosts(cache):
    hosts=[]; vms=vm_registry()
    for host_id,config in sorted(registry().items()):
        if not NODE_ID.fullmatch(host_id) or not isinstance(config,dict):
            continue
        linked=config.get('vm_ids',[])
        linked=linked if isinstance(linked,list) else []
        row={'id':host_id,'name':str(config.get('name',host_id))[:100],
             'owner':str(config.get('owner',''))[:100],'enabled':bool(config.get('enabled')),
             'vms':[{'id':vm,'name':vms[vm].get('name',vm)} for vm in linked if isinstance(vm,str) and vm in vms],
             'metrics':None,'status':'awaiting','age_seconds':None}
        if not row['enabled']:
            row['status']='disabled'
        elif cache is None:
            row['status']='monitor_unavailable'
        else:
            try:
                raw=cache.get('monitor:windows-host:'+host_id)
                if raw:
                    metrics=json.loads(raw)
                    received=datetime.fromisoformat(metrics['received_at'])
                    sampled=datetime.fromisoformat(metrics['sampled_at'])
                    if received.tzinfo is None or sampled.tzinfo is None:
                        raise ValueError
                    age=max(0,(datetime.now(timezone.utc)-min(received,sampled)).total_seconds())
                    row.update(metrics=metrics,age_seconds=round(age),
                               status='offline' if age>=180 else 'stale' if age>=90 else 'online')
            except Exception:
                row['status']='monitor_unavailable'
        hosts.append(row)
    return hosts
