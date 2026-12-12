"""Validate one VM's private .env without printing its credentials."""
import argparse
import ipaddress
import re
import socket
from pathlib import Path

ROLES = ('web','crawler','database','ai','monitoring')
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','100.64.0.0/10'))
SECRET_KEYS = {
    'web':('POSTGRES_PASSWORD','REDIS_PASSWORD','ADMIN_API_KEY','SECRET_KEY'),
    'crawler':('POSTGRES_PASSWORD','REDIS_PASSWORD'),
    'database':('POSTGRES_PASSWORD','REDIS_PASSWORD'),
    'ai':(), 'monitoring':('ADMIN_API_KEY',),
}
ROLE_IP = {'web':'WEB_IP','crawler':'CRAWLER_IP','database':'DATA_IP','ai':'AI_IP','monitoring':'MONITOR_IP'}


def read_env(path):
    result={}
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines():
        line=line.strip()
        if not line or line.startswith('#'): continue
        if '=' not in line: raise ValueError('Invalid .env line: expected KEY=VALUE')
        key,value=line.split('=',1)
        key=key.strip();value=value.strip()
        if not re.fullmatch(r'[A-Z][A-Z0-9_]*',key): raise ValueError('Invalid .env key')
        if key in result: raise ValueError('Duplicate .env key: '+key)
        if len(value)>1 and value[0]==value[-1] and value[0] in "\"'":value=value[1:-1]
        result[key]=value
    return result


def validate(values,role):
    if role not in ROLES: raise ValueError('Unknown VM role')
    for key in ('WEB_IP','CRAWLER_IP','DATA_IP','AI_IP','MONITOR_IP'):
        if key == 'AI_IP' and not values.get(key) and role not in ('web','ai'):
            continue  # Database/crawler/monitoring do not connect to AI.
        try:address=ipaddress.ip_address(values.get(key,''))
        except ValueError:raise ValueError(key+' must be a private IPv4 or VPN IPv4 address') from None
        if address.version!=4 or not any(address in network for network in PRIVATE_NETWORKS):
            raise ValueError(key+' must use LAN or VPN, not a public/loopback address')
    node_ips = [values[k] for k in ('WEB_IP','CRAWLER_IP','DATA_IP','AI_IP') if values.get(k)]
    if len(set(node_ips)) != len(node_ips):
        raise ValueError('Configured Web, crawler, database and AI must use distinct VM IPs')
    for key in SECRET_KEYS[role]:
        value=values.get(key,'')
        if len(value)<24 or value.upper().startswith(('CHANGE_ME','REPLACE_')):
            raise ValueError(key+' must be replaced with a private value of at least 24 characters')
        if key in ('POSTGRES_PASSWORD','REDIS_PASSWORD') and not re.fullmatch(r'[A-Za-z0-9_-]+',value):
            raise ValueError(key+' must use URL-safe characters; generate it with openssl rand -hex 24')
    try:
        if not 1<=int(values.get('WEB_PORT','8080'))<=65535:raise ValueError
        if not 1<=int(values.get('CRAWLER_CONCURRENCY','2'))<=16:raise ValueError
    except ValueError:raise ValueError('WEB_PORT or CRAWLER_CONCURRENCY is invalid') from None
    if role in ('web','monitoring'):
        expected='http://'+values['WEB_IP']+':8888'
        if values.get('CAREERHUB_API')!=expected:raise ValueError('CAREERHUB_API must point to the private Web API: '+expected)
        if values.get('MONITOR_MODE')!='cluster':raise ValueError('Set MONITOR_MODE=cluster on the monitoring hub')
    if role=='web' and values.get('CHATBOT_AI_ENABLED','0') not in ('0','1'):
        raise ValueError('CHATBOT_AI_ENABLED must be 0 or 1')
    if role=='web' and values.get('CHATBOT_AI_ENABLED')=='1':
        key=values.get('CHATBOT_API_KEY','')
        if len(key)<24 or key.upper().startswith(('CHANGE_ME','REPLACE_')):
            raise ValueError('Set the same private CHATBOT_API_KEY as VM4 before enabling local chat')


def network_targets(values, role):
    targets=[]
    if role in ('web','crawler'):targets.extend([(values['DATA_IP'],5432),(values['DATA_IP'],6379)])
    if role=='web':targets.append((values['AI_IP'],8890))
    if role=='monitoring':targets.append((values['WEB_IP'],8888))
    return targets


def optional_network_targets(values, role):
    # Web remains usable without the AI VM; CV matching has a local lexical fallback.
    return [(values['AI_IP'], 8890)] if role == 'web' else []


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--role',choices=ROLES,required=True)
    parser.add_argument('--env-file',default='.env')
    parser.add_argument('--check-bind',action='store_true')
    parser.add_argument('--network',action='store_true')
    args=parser.parse_args()
    try:
        values=read_env(args.env_file);validate(values,args.role)
        if args.check_bind:
            with socket.socket() as probe:probe.bind((values[ROLE_IP[args.role]],0))
        if args.network:
            optional = set(optional_network_targets(values,args.role))
            for host,port in network_targets(values,args.role):
                try:
                    with socket.create_connection((host,port),timeout=4):pass
                except OSError:
                    if (host,port) not in optional:
                        raise
                    print('Warning: AI service is offline; Web can start and CV matching will use local keyword fallback.')
        print('Configuration valid for role:',args.role)
    except (ValueError,OSError) as exc:
        raise SystemExit('Cluster preflight failed: '+str(exc)) from None


if __name__=='__main__': main()
