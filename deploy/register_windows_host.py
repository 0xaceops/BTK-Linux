"""Provision or rotate one Windows host token on VM1, without printing credentials."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.vm_monitoring import NODE_ID, registry as vm_registry
from backend.windows_hosts import registry_path
from deploy.register_vm import save


def provision(host_id,name,owner,vm_ids,hub,rotate=False,disable=False):
    from urllib.parse import urlparse
    import ipaddress
    if not NODE_ID.fullmatch(host_id) or len(name)>100 or len(owner)>100:
        raise ValueError('Invalid host ID/name/owner')
    parsed=urlparse(hub)
    private=False
    try:
        ip=ipaddress.ip_address(parsed.hostname or '')
        private=ip.version==4 and any(ip in ipaddress.ip_network(net) for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','100.64.0.0/10','127.0.0.0/8'))
    except ValueError:
        pass
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/') or not (parsed.scheme=='https' or parsed.scheme=='http' and private):
        raise ValueError('Use HTTPS or a private numeric gateway IP without credentials/path')
    path=registry_path();path.parent.mkdir(parents=True,exist_ok=True)
    lock=path.with_suffix('.lock')
    try:
        fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        raise ValueError('Another registration is running; retry after it finishes') from None
    try:
        os.close(fd)
        data=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {'hosts':{}}
        hosts=data['hosts']; existing=hosts.get(host_id)
        if disable:
            if not existing:
                raise ValueError('Host ID not registered')
            existing['enabled']=False;save(path,data)
            if os.name!='nt':os.chmod(path,0o644)
            return None
        if bool(existing) != rotate:
            raise ValueError('Existing host needs --rotate-key; new host must not use --rotate-key')
        vms=vm_registry()
        if not vm_ids or len(vm_ids)>32 or any(vm not in vms for vm in vm_ids):
            raise ValueError('Every linked VM must already be registered in nodes.json')
        if any(set(vm_ids)&set(host.get('vm_ids',[])) for key,host in hosts.items() if key!=host_id and host.get('enabled')):
            raise ValueError('A VM is already linked to another active physical host')
        token=secrets.token_urlsafe(36)
        config=ROOT/'runtime/windows-host-configs'/f'{host_id}.json'
        save(config,{'host_id':host_id,'token':token,'hub_url':hub.rstrip('/'),'interval':15})
        hosts[host_id]={'name':name,'owner':owner,'vm_ids':list(dict.fromkeys(vm_ids)),
                        'enabled':True,'token_sha256':hashlib.sha256(token.encode()).hexdigest()}
        save(path,data)
        if os.name!='nt':os.chmod(path,0o644)
        return config
    finally:
        lock.unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--id',required=True);parser.add_argument('--name',default='Windows host')
    parser.add_argument('--owner',default='');parser.add_argument('--vms',nargs='+',default=[])
    parser.add_argument('--hub',default='http://100.104.195.97:8888')
    parser.add_argument('--rotate-key',action='store_true');parser.add_argument('--disable',action='store_true')
    args=parser.parse_args()
    try:
        path=provision(args.id,args.name,args.owner,args.vms,args.hub,args.rotate_key,args.disable)
    except (ValueError,OSError,KeyError):
        raise SystemExit('Registration failed. Check ID, existing VM links and file permissions; no credentials printed.') from None
    print('Disabled host: '+args.id if args.disable else 'Registered host: '+args.id+'\nSend only this PRIVATE file to its owner: '+str(path))


if __name__=='__main__':main()
