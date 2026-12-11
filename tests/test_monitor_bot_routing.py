import copy
from datetime import datetime,timedelta,timezone
from unittest.mock import patch

import pytest

from backend.monitor_bot import MonitorBot,save_json
from backend.telegram_resources import clip
from deploy.host_monitor import fetch_system, fetch_nodes


def callback(user,data):
    return {'callback_query':{'id':'test','from':{'id':user},'data':data,
            'message':{'message_id':101,'chat':{'id':user,'type':'private'}}}}


def nodes():
    stamp=datetime.now(timezone.utc).isoformat()
    return [{'id':f'vm{i}','name':f'VM{i} {role}','owner':f'Member {i}','role':role,
             'enabled':True,'status':'online','age_seconds':2,'metrics':{
                 'cpu_percent':i*11,'logical_cpus':i,'sampled_at':stamp,'received_at':stamp,
                 'ram':{'total':i*4*2**30,'available':i*2*2**30,'used_percent':50},
                 'disks':[{'drive':'/','total':i*10*2**30,'free':i*2**30,'used_percent':90}],
                 'temperature':{'status':'ok','sensors':[{'sensor':'coretemp/CPU','celsius':50+i}]},
                 'docker':{'available':True,'status':'ok','total_containers':1,'containers':[
                     {'name':f'vm{i}-{role}','state':'running','health':'none','cpu_percent':i*.5,
                      'memory_used':i*2**20,'memory_limit':i*2**30}]}}}
            for i,role in enumerate(('web','crawler','database','ai'),1)]


@pytest.fixture
def bot(tmp_path):
    paths=[tmp_path/name for name in ('settings','state','channel','snapshot')]
    save_json(paths[0],{'chat_id':'11','bot_token':'fixture-only'})
    # Deliberately stale/wrong hub snapshot must never supply selected VM counters.
    save_json(paths[3],{'nodes':[],'cpu_percent':99,'environment':'cluster-hub'})
    calls=[]
    def telegram(method,payload):
        calls.append((method,payload))
        if method=='getChatMember':return {'ok':True,'result':{'status':'member' if payload['user_id']==22 else 'left'}}
        return {'ok':True,'result':True}
    system={'nodes':nodes()}; loads=[]
    def loader():loads.append(True);return copy.deepcopy(system)
    crawl={'state':'running','active_jobs':42,'active_sources':17,'processed':1,'source_count':17,
           'source':'Source A','updated_at':datetime.now(timezone.utc).isoformat()}
    menu=MonitorBot(*paths,lambda:copy.deepcopy(crawl),lambda:'',call=telegram,system_loader=loader)
    return menu,calls,system,loads,crawl


@pytest.mark.parametrize('section,expected',[
    ('cpu','CPU đang dùng: 22%'),('ram','RAM còn sẵn dùng: 4.00 GiB'),
    ('disks','còn 2.00 GiB / 20.00 GiB'),('services','vm2-crawler'),('temperature','52.0 °C')])
def test_every_resource_menu_picks_machine_and_refreshes_same_selection(bot,section,expected):
    menu,calls,system,loads,_=bot
    menu.handle(callback(11,'view:'+section))
    assert calls[-1][0]=='editMessageText'
    assert 'Chọn máy Ubuntu' in calls[-1][1]['text']
    buttons=[button for row in calls[-1][1]['reply_markup']['inline_keyboard'] for button in row]
    assert [button['callback_data'] for button in buttons if button['callback_data'].startswith('node:')]==[
        f'node:{section}:vm{i}' for i in range(1,5)]
    menu.handle(callback(11,f'node:{section}:vm2'))
    payload=calls[-1][1]
    assert 'VM2 crawler (vm2)' in payload['text'] and expected in payload['text']
    assert '99%' not in payload['text'] and payload['message_id']==101
    assert any(button.get('callback_data')==f'node:{section}:vm2' for row in payload['reply_markup']['inline_keyboard'] for button in row)
    menu.handle(callback(11,f'node:{section}:vm3'))
    assert 'VM3 database (vm3)' in calls[-1][1]['text']
    assert 'VM2 crawler (vm2)' not in calls[-1][1]['text']
    assert len(loads)==3


def test_cpu_refresh_fetches_changed_data_without_waiting_for_snapshot(bot):
    menu,calls,system,loads,_=bot
    menu.handle(callback(11,'node:cpu:vm1'));assert '11%' in calls[-1][1]['text']
    system['nodes'][0]['metrics']['cpu_percent']=76.5
    menu.handle(callback(11,'node:cpu:vm1'))
    assert '76.5%' in calls[-1][1]['text'] and len(loads)==2
    assert not any(method=='sendMessage' for method,_ in calls)


def test_progress_is_live_on_every_click_and_not_replaced_by_greeting(bot):
    menu,calls,_,_,crawl=bot
    menu.handle(callback(11,'view:crawl'))
    assert 'Source A' in calls[-1][1]['text'] and '1/17' in calls[-1][1]['text']
    crawl.update(source='Source B',processed=2)
    menu.handle(callback(11,'view:crawl'))
    assert 'Source B' in calls[-1][1]['text'] and '2/17' in calls[-1][1]['text']
    assert 'Source A' not in calls[-1][1]['text']
    assert 'Cập nhật của crawler' in calls[-1][1]['text']
    assert not any(method=='sendMessage' for method,_ in calls)


def test_offline_and_api_failure_never_present_hub_or_old_sample_as_live(bot):
    menu,calls,system,_,_=bot
    system['nodes'][0]['status']='offline'
    menu.handle(callback(11,'node:cpu:vm1'))
    assert 'MẪU CUỐI ĐÃ CŨ' in calls[-1][1]['text']
    menu.system_loader=lambda:None
    menu.handle(callback(11,'node:cpu:vm1'))
    assert 'Không đọc được số liệu mới' in calls[-1][1]['text']
    assert '11%' not in calls[-1][1]['text'] and '99%' not in calls[-1][1]['text']
    menu.crawl_loader=lambda:None
    menu.handle(callback(11,'view:crawl'))
    assert 'Không đọc được API tiến độ' in calls[-1][1]['text']


def test_member_authorization_precedes_fetch_and_users_do_not_share_selected_machine(bot):
    menu,calls,system,loads,_=bot
    save_json(menu.channel_path,{'chat_id':-100123,'title':'Private'})
    menu.handle(callback(33,'node:cpu:vm1'))
    assert not loads and calls[-1][0]=='answerCallbackQuery' and calls[-1][1]['show_alert']
    menu.handle(callback(22,'node:cpu:vm2'))
    assert 'VM2 crawler' in calls[-1][1]['text']
    menu.handle(callback(11,'node:ram:vm1'))
    assert 'VM1 web' in calls[-1][1]['text'] and calls[-1][1]['chat_id']==11
    menu.handle(callback(22,'node:cpu:vm2'))
    assert 'VM2 crawler' in calls[-1][1]['text'] and calls[-1][1]['chat_id']==22


def test_legacy_buttons_are_read_only_and_unknown_buttons_are_not_silent_greetings(bot):
    menu,calls,_,_,_=bot
    for value in ('view:resources','cpu_ram','view:disks','services'):
        menu.handle(callback(11,value))
        assert 'Chọn máy Ubuntu' in calls[-1][1]['text']
    menu.handle(callback(11,'old-unsupported-button'))
    assert 'menu cũ' in calls[-1][1]['text']
    menu.handle(callback(11,'node:cpu:not-registered'))
    assert 'chưa được đăng ký' in calls[-1][1]['text']


def test_picker_pages_and_utf16_limits(bot):
    menu,calls,system,_,_=bot
    system['nodes']=[{**nodes()[0],'id':f'vm{i}','name':f'Machine {i}'} for i in range(23)]
    menu.handle(callback(11,'pick:cpu:1'))
    keys=[b['callback_data'] for row in calls[-1][1]['reply_markup']['inline_keyboard'] for b in row]
    assert 'node:cpu:vm10' in keys and 'node:cpu:vm0' not in keys and 'pick:cpu:2' in keys
    assert all(len(key.encode())<=64 for key in keys)
    assert len(clip('😀'*5000).encode('utf-16-le'))//2<=3800


@pytest.mark.parametrize('loader,path,read_timeout',[
    (fetch_system,'/api/system/status',15),
    (fetch_nodes,'/api/system/nodes',5),
])
def test_internal_api_loader_keeps_key_local_and_rejects_redirects(loader,path,read_timeout):
    with patch('deploy.host_monitor.requests.get') as get:
        get.return_value.status_code=200;get.return_value.json.return_value={'nodes':[]}
        assert loader({'ADMIN_API_KEY':'fixture-key'})=={'nodes':[]}
        assert get.call_args.args[0]=='http://127.0.0.1:8888'+path
        assert get.call_args.kwargs['headers']=={'X-Admin-Key':'fixture-key'}
        assert get.call_args.kwargs['allow_redirects'] is False
        assert get.call_args.kwargs['timeout']==(2,read_timeout)
        get.return_value.status_code=302
        assert loader({'ADMIN_API_KEY':'fixture-key'}) is None


@pytest.mark.parametrize('payload',[{}, {'nodes':None}, {'nodes':{}}, []])
def test_node_loader_rejects_incomplete_or_invalid_samples(payload):
    with patch('deploy.host_monitor.requests.get') as get:
        get.return_value.status_code=200;get.return_value.json.return_value=payload
        assert fetch_nodes({'ADMIN_API_KEY':'fixture-key'}) is None


def test_actual_generated_root_buttons_route_to_their_own_panels(bot):
    menu,calls,_,_,_=bot
    expected={'view:cpu':'CPU · Chọn máy','view:ram':'RAM · Chọn máy',
              'view:disks':'Ổ đĩa · Chọn máy','view:temperature':'Nhiệt độ CPU · Chọn máy',
              'view:services':'Dịch vụ Docker · Chọn máy','view:crawl':'Đang crawl',
              'view:nodes':'Tổng quan · Chọn máy','view:machine_logs':'Log từng máy Ubuntu',
              'view:alerts':'Cảnh báo tài nguyên Ubuntu','view:channel':'Kênh thông báo riêng'}
    buttons=[button for row in menu.keyboard(11)['inline_keyboard'] for button in row if button.get('callback_data')]
    assert {button['callback_data'] for button in buttons}==set(expected)
    for button in buttons:
        menu.handle(callback(11,button['callback_data']))
        assert expected[button['callback_data']] in calls[-1][1]['text']
        assert not calls[-1][1]['text'].startswith('A6 CareerHub\n')


def test_old_worker_timestamp_is_not_mistaken_for_live_progress(bot):
    menu,calls,_,_,crawl=bot
    crawl['updated_at']=(datetime.now(timezone.utc)-timedelta(minutes=10)).isoformat()
    menu.handle(callback(11,'view:crawl'))
    assert 'Worker chưa ghi tiến độ mới' in calls[-1][1]['text']
    assert 'Kiểm tra API lúc' in calls[-1][1]['text']


def test_channel_help_uses_current_bot_identity(bot):
    menu,calls,_,_,_=bot
    menu.identity={'username':'actual_group_bot'}
    menu.handle(callback(11,'view:channel'))
    assert '@actual_group_bot' in calls[-1][1]['text']
    assert '@truongtulongbot' not in calls[-1][1]['text']
