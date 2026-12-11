import hashlib
import json
from datetime import datetime,timedelta,timezone
from unittest.mock import patch

import pytest

from app import app
from backend import windows_hosts as hosts
from deploy import register_windows_host as registration


class Cache:
    def __init__(self):self.data={}
    def get(self,key):return self.data.get(key)
    def set(self,key,value):self.data[key]=value
    def incr(self,key):return 1
    def expire(self,*args):return True


def sample():
    return {'platform':'Windows','scope':'physical_host','source':'LibreHardwareMonitor/Library',
            'sampled_at':datetime.now(timezone.utc).isoformat(),'status':'ok',
            'sensors':[{'id':'/intelcpu/0/temperature/0','name':'CPU Package','celsius':68.4}]}


@pytest.fixture
def registered(tmp_path,monkeypatch):
    secret='host-only-test-key-'+40*'a';vm_secret='vm-only-test-key-'+40*'b'
    nodes=tmp_path/'nodes.json'
    nodes.write_text(json.dumps({'nodes':{'vm1':{'name':'VM Web','enabled':True,'token_sha256':hashlib.sha256(vm_secret.encode()).hexdigest()},'vm2':{'name':'VM Crawler','enabled':True}}}))
    monkeypatch.setenv('MONITOR_NODES_FILE',str(nodes));monkeypatch.delenv('MONITOR_HOSTS_FILE',raising=False)
    hosts.registry_path().write_text(json.dumps({'hosts':{
        'pc1':{'name':'PC Member 1','owner':'Member 1','vm_ids':['vm1','vm2'],'enabled':True,'token_sha256':hashlib.sha256(secret.encode()).hexdigest()},
        'pc2':{'name':'PC Member 2','vm_ids':[],'enabled':True,'token_sha256':hashlib.sha256(b'other-key').hexdigest()}}}))
    return Cache(),secret,vm_secret


def test_keys_are_isolated_and_only_admin_can_read(registered):
    cache,secret,vm_secret=registered
    with patch('app.cache',cache),app.test_client() as client:
        path='/api/system/windows-hosts/pc1/temperature'
        assert client.post(path,json=sample()).status_code==401
        assert client.post(path,json=sample(),headers={'X-Host-Key':vm_secret}).status_code==401
        assert client.post('/api/system/windows-hosts/pc2/temperature',json=sample(),headers={'X-Host-Key':secret}).status_code==401
        assert client.post('/api/system/nodes/vm1/metrics',json=sample(),headers={'X-Monitor-Key':secret}).status_code==401
        assert client.post(path,json=sample(),headers={'X-Host-Key':secret}).status_code==202
        assert client.get('/api/system/windows-hosts').status_code==401
        with client.session_transaction() as state:state['is_admin']=True
        response=client.get('/api/system/windows-hosts')
        assert response.status_code==200 and 'no-store' in response.headers['Cache-Control']
        pc=response.json['hosts'][0]
        assert pc['metrics']['sensors'][0]['celsius']==68.4
        assert len(pc['vms'])==2  # Two VMs, one physical host reading.
        assert 'token' not in response.text and secret not in response.text
        assert not any(key.startswith('monitor:node:') for key in cache.data)


@pytest.mark.parametrize('change',[
    {'platform':'Linux'},{'scope':'guest_os'},{'source':'ACPI'},
    {'sampled_at':'2000-01-01T00:00:00+00:00'},
    {'sampled_at':datetime.now(timezone.utc).replace(tzinfo=None).isoformat()},
    {'sensors':[{'id':'/nvidiagpu/0/temperature/0','name':'GPU','celsius':50}]},
    {'sensors':[{'id':'/nvme/0/temperature/0','name':'SSD','celsius':50}]},
    {'sensors':[{'id':'/intelcpu/0/temperature/0','name':'CPU','celsius':float('nan')}]},
    {'sensors':[{'id':'/amdcpu/0/temperature/0','name':'CPU','celsius':True}]},
    {'sensors':[]},{'status':'provider_unavailable'},
])
def test_untrusted_samples_cannot_substitute_hardware_or_invent_temperatures(change):
    with pytest.raises(ValueError):hosts.validate({**sample(),**change})


def test_no_sensor_and_offline_are_distinct_and_do_not_reuse_previous_reading(registered):
    cache,_,_=registered
    hosts.store(cache,'pc1',sample())
    payload={**sample(),'status':'provider_unavailable','sensors':[]}
    hosts.store(cache,'pc1',payload)
    assert hosts.list_hosts(cache)[0]['metrics']['sensors']==[]
    assert hosts.list_hosts(cache)[0]['status']=='online'
    payload['received_at']=payload['sampled_at']=(datetime.now(timezone.utc)-timedelta(minutes=5)).isoformat()
    cache.set('monitor:windows-host:pc1',json.dumps(payload))
    assert hosts.list_hosts(cache)[0]['status']=='offline'
    assert hosts.list_hosts(None)[0]['status']=='monitor_unavailable'


def test_limits_and_unavailable_cache(registered):
    cache,secret,_=registered;headers={'X-Host-Key':secret}
    with patch('app.cache',cache),app.test_client() as client:
        path='/api/system/windows-hosts/pc1/temperature'
        assert client.post(path,json={'pad':'x'*17000},headers=headers).status_code==413
        assert client.post(path,json=[],headers=headers).status_code==422
    with patch('app.cache',None),app.test_client() as client:
        assert client.post(path,json=sample(),headers=headers).status_code==503


def test_provisioning_preserves_other_hosts_links_and_rotates_only_explicitly(registered,tmp_path,monkeypatch):
    _,secret,_=registered
    monkeypatch.setattr(registration,'ROOT',tmp_path)
    with pytest.raises(ValueError):registration.provision('pc1','PC1','A',['vm1'],'http://100.104.195.97:8888')
    with pytest.raises(ValueError):registration.provision('pc3','PC3','C',['vm2'],'http://100.104.195.97:8888')
    with pytest.raises(ValueError):registration.provision('pc3','PC3','C',['unknown'],'http://100.104.195.97:8888')
    before=hosts.registry()['pc2'].copy()
    config=registration.provision('pc1','PC1','A',['vm1','vm2'],'http://100.104.195.97:8888',rotate=True)
    token=json.loads(config.read_text())['token']
    assert token!=secret and hosts.authenticate('pc1',token) and not hosts.authenticate('pc1',secret)
    assert hosts.registry()['pc2']==before
    assert token not in hosts.registry_path().read_text()
    registration.provision('pc1','','',[],'http://100.104.195.97:8888',disable=True)
    assert not hosts.authenticate('pc1',token)
    assert hosts.list_hosts(Cache())[0]['status']=='disabled'
    config3=registration.provision('pc3','PC3','C',['vm2'],'https://example.com')
    assert config3.exists()


@pytest.mark.parametrize('url',['http://example.com','http://169.254.169.254','ftp://100.104.195.97',
    'https://user:password@example.com','https://example.com/api/','https://example.com/?key=value'])
def test_registration_rejects_unsafe_or_ambiguous_hub_urls(registered,tmp_path,monkeypatch,url):
    monkeypatch.setattr(registration,'ROOT',tmp_path)
    with pytest.raises(ValueError):registration.provision('pc3','PC3','C',[],url)
