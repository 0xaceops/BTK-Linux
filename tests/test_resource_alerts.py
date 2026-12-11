import copy
import json
from unittest.mock import patch

import pytest

from backend.monitor_alerts import AlertTracker
from backend.resource_alerts import cpu_rule,ram_rule,disk_rule,alert_batches,GIB,MIB
from backend.vm_monitoring import vm_alert_rules
from deploy import host_monitor


def ram(used=50,available=4*GIB):return {'used_percent':used,'available':available,'total':8*GIB}
def disk(used=50,free=20*GIB,total=40*GIB):return {'drive':'/','used_percent':used,'free':free,'total':total}


def node():
    return {'id':'vm1','name':'VM1 Web','owner':'A','role':'web','enabled':True,'status':'online',
            'metrics':{'cpu_percent':10,'ram':ram(),'disks':[disk()]}}


def tick(tracker,value,now):
    tracker.sustain_seconds={'resource':value['seconds'] if value else 0}
    tracker.severity={'resource':value['level']} if value else {}
    return tracker.evaluate({'resource':value['message'] if value else None},now)


@pytest.mark.parametrize('value,expected',[(84.9,None),(85,'warning'),(94.9,'warning'),(95,'critical')])
def test_cpu_thresholds(value,expected):
    result=cpu_rule('VM1',{'cpu_percent':value})
    assert (result['level'] if result else None)==expected
    if result:assert result['seconds']==300


def test_ram_and_disk_thresholds_include_headroom_without_false_boot_partition_alerts():
    assert ram_rule('VM1',ram(85))['level']=='warning'
    assert ram_rule('VM1',ram(95))['level']=='critical'
    assert ram_rule('VM1',ram(10,1023*MIB))['level']=='warning'
    assert ram_rule('VM1',ram(10,499*MIB))['level']=='critical'
    assert ram_rule('VM1',ram(84.9,GIB)) is None
    assert disk_rule('VM1',disk(90))['level']=='warning'
    assert disk_rule('VM1',disk(98))['level']=='critical'
    assert disk_rule('VM1',disk(10,4.9*GIB))['level']=='warning'
    assert disk_rule('VM1',disk(10,1.9*GIB))['level']=='critical'
    assert disk_rule('VM1',disk(50,.5*GIB,GIB)) is None
    assert disk_rule('VM1',disk(98,.01*GIB,GIB))['level']=='critical'


def test_warning_escalates_once_and_downgrade_never_spams():
    tracker=AlertTracker(consecutive=1,cooldown=None,max_gap=90)
    warning=cpu_rule('VM1',{'cpu_percent':87});critical=cpu_rule('VM1',{'cpu_percent':99})
    for now in range(0,300,15):assert not tick(tracker,warning,now)
    events=tick(tracker,warning,300);assert events[0]['severity']=='warning';tracker.acknowledge(events,300)
    for now in range(315,615,15):assert not tick(tracker,critical,now)
    events=tick(tracker,critical,615);assert events[0]['severity']=='critical';tracker.acknowledge(events,615)
    for now in range(630,1500,15):assert not tick(tracker,warning if now<1000 else critical,now)
    recovered=tick(tracker,None,1500);assert recovered[0]['recovery'];tracker.acknowledge(recovered,1500)
    for now in range(1515,1815,15):assert not tick(tracker,warning,now)
    assert tick(tracker,warning,1815)


def test_short_spikes_gaps_and_restart_preserve_delivery_but_not_unknown_continuity():
    warning=ram_rule('VM1',ram(87))
    tracker=AlertTracker(consecutive=1,cooldown=None,max_gap=90)
    assert not tick(tracker,warning,0)
    assert not tick(tracker,warning,60)
    assert not tick(tracker,None,75)
    assert not tick(tracker,warning,90)
    assert not tick(tracker,warning,1000)  # Unknown gap resets sustained interval.
    for now in range(1015,1180,15):assert not tick(tracker,warning,now)
    events=tick(tracker,warning,1180);assert events;tracker.acknowledge(events,1180)
    saved=json.loads(json.dumps(tracker.records))
    restarted=AlertTracker(saved,consecutive=1,cooldown=None,max_gap=90)
    for now in range(1195,1600,15):assert not tick(restarted,warning,now)


def test_stale_or_offline_metrics_cannot_trigger_current_resource_overload():
    vm=node();vm['metrics']['cpu_percent']=100;vm['metrics']['ram']=ram(99,1)
    for status in ('stale','offline','awaiting','disabled','monitor_unavailable'):
        vm['status']=status
        rules=vm_alert_rules([vm])
        assert not any(key.endswith((' · CPU',' · RAM')) and value for key,value in rules.items())
    vm['status']='online';assert vm_alert_rules([vm])['VM vm1 (VM1 Web) · CPU']['level']=='critical'


def test_batches_are_bounded_prioritize_critical_and_never_drop_event_acknowledgments():
    events=[{'key':str(i),'message':'😀'*1700,'severity':'warning' if i%2 else 'critical','recovery':False} for i in range(12)]
    batches=list(alert_batches(events))
    assert sorted(event['key'] for _,batch in batches for event in batch)==sorted(event['key'] for event in events)
    assert all(len(text.encode('utf-16-le'))//2<=3500 for text,_ in batches)
    assert all(event['severity']=='critical' for event in batches[0][1])


def test_hub_sends_to_group_only_after_duration_retries_failures_and_persists_dedup(tmp_path,monkeypatch):
    for name in ('SETTINGS','STATE','CHANNEL','BOT_STATE','LOG_STATE'):
        monkeypatch.setattr(host_monitor,name,tmp_path/name)
    monkeypatch.setattr(host_monitor,'METRICS',tmp_path/'metrics')
    host_monitor.atomic_json(host_monitor.SETTINGS,{'chat_id':'11','bot_token':'fixture-only'})
    host_monitor.atomic_json(host_monitor.CHANNEL,{'chat_id':-1001,'title':'Fixture private'})
    sample={'environment':'cluster-hub','cpu_percent':0,'ram':ram(),'disks':[],
            'docker':{'available':False,'not_collected':True,'containers':[]}}
    vm=node();vm['metrics']['disks']=[disk(99,.2*GIB)]
    sends=[];succeed=False
    def send(settings,text,target):sends.append((text,target));return succeed
    with patch.object(host_monitor,'private_env',return_value={'MONITOR_MODE':'cluster'}), \
         patch.object(host_monitor,'collect',side_effect=lambda **kw:copy.deepcopy(sample)), \
         patch.object(host_monitor,'fetch_system',side_effect=lambda env:{'crawl':{},'nodes':[copy.deepcopy(vm)]}), \
         patch.object(host_monitor,'send_telegram',side_effect=send):
        for now in (0,15,30,45):
            with patch.object(host_monitor.time,'time',return_value=now):host_monitor.main(once=True)
        assert not sends
        with patch.object(host_monitor.time,'time',return_value=60):host_monitor.main(once=True)
        assert len(sends)==1 and sends[-1][1]==-1001
        assert '[CRITICAL]' in sends[-1][0] and 'VM1 Web' in sends[-1][0] and 'ổ /' in sends[-1][0]
        succeed=True
        with patch.object(host_monitor.time,'time',return_value=75):host_monitor.main(once=True)
        assert len(sends)==2
        with patch.object(host_monitor.time,'time',return_value=90):host_monitor.main(once=True)
        assert len(sends)==2
        vm['metrics']['disks']=[disk()]
        with patch.object(host_monitor.time,'time',return_value=105):host_monitor.main(once=True)
        assert len(sends)==2  # No automatic recovery notification.
    snapshot=host_monitor.read_json(host_monitor.METRICS/'host.json')
    assert 'WARN' in snapshot['telegram']['resource_policy']


def test_hub_warning_then_critical_escalation_go_to_same_group_without_repeat(tmp_path,monkeypatch):
    for name in ('SETTINGS','STATE','CHANNEL','BOT_STATE','LOG_STATE'):
        monkeypatch.setattr(host_monitor,name,tmp_path/name)
    monkeypatch.setattr(host_monitor,'METRICS',tmp_path/'metrics')
    host_monitor.atomic_json(host_monitor.SETTINGS,{'chat_id':'11','bot_token':'fixture-only'})
    host_monitor.atomic_json(host_monitor.CHANNEL,{'chat_id':-1002,'title':'Private'})
    sample={'environment':'cluster-hub','cpu_percent':0,'ram':ram(),'disks':[],
            'docker':{'available':False,'not_collected':True,'containers':[]}}
    vm=node();vm['metrics']['ram']=ram(87)
    sends=[]
    def send(settings,text,target):sends.append((text,target));return True
    with patch.object(host_monitor,'private_env',return_value={'MONITOR_MODE':'cluster'}), \
         patch.object(host_monitor,'collect',side_effect=lambda **kw:copy.deepcopy(sample)), \
         patch.object(host_monitor,'fetch_system',side_effect=lambda env:{'crawl':{},'nodes':[copy.deepcopy(vm)]}), \
         patch.object(host_monitor,'send_telegram',side_effect=send):
        for now in range(0,180,15):
            with patch.object(host_monitor.time,'time',return_value=now):host_monitor.main(once=True)
        assert not sends
        with patch.object(host_monitor.time,'time',return_value=180):host_monitor.main(once=True)
        assert len(sends)==1 and '[WARN]' in sends[-1][0] and sends[-1][1]==-1002
        vm['metrics']['ram']=ram(99,200*MIB)
        for now in range(195,315,15):
            with patch.object(host_monitor.time,'time',return_value=now):host_monitor.main(once=True)
        assert len(sends)==1
        with patch.object(host_monitor.time,'time',return_value=315):host_monitor.main(once=True)
        assert len(sends)==2 and '[CRITICAL]' in sends[-1][0] and sends[-1][1]==-1002
        for now in range(330,600,15):
            with patch.object(host_monitor.time,'time',return_value=now):host_monitor.main(once=True)
        assert len(sends)==2
