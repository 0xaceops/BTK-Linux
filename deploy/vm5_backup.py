#!/usr/bin/env python3
"""VM5: pull a PostgreSQL archive, validate it, then retain completed backups.

Standard library only. PostgreSQL 16 tools run in short-lived Docker containers.
This program never restores or writes to the source database.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import getpass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import uuid

DEFAULT_CONFIG = '/etc/careerhub-backup/backup.json'
MANAGED = re.compile(r'^careerhub-\d{8}T\d{12}Z-[0-9a-f]{8}\.dump$')
NETWORKS = tuple(ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','100.64.0.0/10'))
FIELDS = {'data_host','data_port','database','user','pgpass_file','backup_dir','client_image',
          'retention_days','keep_min_backups','min_free_mb','timeout_seconds'}


class BackupError(Exception):
    pass


def private_file(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise BackupError('Private file missing or symlink; check configuration/pgpass path.')
    if os.name == 'posix':
        info = path.stat()
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise BackupError('Private file must belong to the service user and have mode 600.')


def load_config(path):
    private_file(path)
    try:
        config = json.loads(Path(path).read_text(encoding='utf-8'))
    except (ValueError, OSError):
        raise BackupError('Invalid configuration JSON.') from None
    if not isinstance(config, dict) or set(config) != FIELDS:
        raise BackupError('Configuration fields must match backup.json.example.')
    if not isinstance(config['data_host'],str):
        raise BackupError('data_host must be a LAN/Tailscale IPv4 address.')
    try:
        address = ipaddress.ip_address(config['data_host'])
    except (ValueError, TypeError):
        raise BackupError('data_host must be a LAN/Tailscale IPv4 address.') from None
    if not any(address.version == n.version and address in n for n in NETWORKS):
        raise BackupError('data_host must be a LAN/Tailscale IPv4 address.')
    for key in ('database','user'):
        if not isinstance(config[key], str) or not re.fullmatch(r'[a-zA-Z_][a-zA-Z0-9_]{0,62}',config[key]):
            raise BackupError('Invalid database/user identifier.')
    limits={'data_port':(1,65535),'retention_days':(1,3650),'keep_min_backups':(1,1000),
            'min_free_mb':(64,1_000_000),'timeout_seconds':(30,900)}
    for key,(low,high) in limits.items():
        if type(config[key]) is not int or not low <= config[key] <= high:
            raise BackupError('Invalid numeric setting: '+key)
    if config['pgpass_file'] != '/etc/careerhub-backup/pgpass':
        raise BackupError('Keep pgpass_file at /etc/careerhub-backup/pgpass.')
    directory = config['backup_dir']
    if not isinstance(directory,str) or not re.fullmatch(r'/(?:var/backups|srv)/[a-zA-Z0-9_/-]+',directory) or '..' in Path(directory).parts:
        raise BackupError('backup_dir must be a simple absolute directory below /var/backups or /srv.')
    if config['client_image'] != 'postgres:16-alpine':
        raise BackupError('Use postgres:16-alpine to match the current PostgreSQL 16 server.')
    return config


def prepare_directory(path):
    path = Path(path)
    if path.is_symlink() or path.resolve() != path.absolute():
        raise BackupError('Backup directory must not traverse symlinks.')
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == 'posix' and path.stat().st_uid != os.geteuid():
        raise BackupError('Backup directory must belong to the service user.')
    path.chmod(0o700)
    return path


@contextmanager
def exclusive_lock(directory):
    path = directory/'.backup.lock'
    if path.is_symlink():
        raise BackupError('Invalid lock file.')
    with open(path,'a+b') as handle:
        path.chmod(0o600)
        try:
            if os.name == 'nt':
                import msvcrt
                handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise BackupError('Another backup is already running.') from None
        try:
            yield
        finally:
            if os.name == 'nt':
                handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else:
                fcntl.flock(handle,fcntl.LOCK_UN)


def sync_directory(path):
    if os.name=='posix':
        fd=os.open(path,os.O_RDONLY | os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)


def write_json(path,value):
    partial = path.with_name(path.name+'.'+uuid.uuid4().hex[:8]+'.writing')
    try:
        with open(partial,'x',encoding='utf-8') as f:
            partial.chmod(0o600)
            json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
        os.replace(partial,path)
        sync_directory(path.parent)
    finally:
        partial.unlink(missing_ok=True)


def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


class Client:
    def __init__(self,config):
        self.config=config
        self.names=set()

    def call(self,tool,args,*,source=None,output=None,network=False):
        name='careerhub-backup-'+uuid.uuid4().hex[:16]
        self.names.add(name)
        uid=getattr(os,'geteuid',lambda:0)();gid=getattr(os,'getegid',lambda:0)()
        cmd=['docker','run','--rm','--name',name,'--user',f'{uid}:{gid}','--read-only','--cap-drop=ALL',
             '--security-opt=no-new-privileges','--network','host' if network else 'none']
        if source is not None:cmd+=['-i']
        if network:
            private_file(self.config['pgpass_file'])
            cmd+=['--mount','type=bind,src='+self.config['pgpass_file']+',dst=/run/pgpass,readonly',
                  '-e','PGPASSFILE=/run/pgpass','-e','PGCONNECT_TIMEOUT=10']
        cmd+=['--entrypoint',tool,self.config['client_image'],*args]
        try:
            result=subprocess.run(cmd,stdin=source,stdout=output or subprocess.DEVNULL,
                                  stderr=subprocess.PIPE,timeout=self.config['timeout_seconds'],check=False)
            if result.returncode:
                raise BackupError(tool+' failed; check VM3/VPN, read permissions, Docker and disk space.')
            if tool=='pg_dump' and result.stderr.strip():
                raise BackupError('pg_dump reported warnings; inspect the source before accepting a backup.')
        except subprocess.TimeoutExpired:
            raise BackupError(tool+' timed out; no new backup accepted.') from None
        except OSError:
            raise BackupError('Cannot execute Docker client.') from None
        finally:
            # CLI timeout/signals must not leave a helper container behind.
            try:subprocess.run(['docker','rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
            except (OSError,subprocess.TimeoutExpired):pass
            self.names.discard(name)

    def connection_args(self):
        c=self.config
        return ['--host',c['data_host'],'--port',str(c['data_port']),'--username',c['user'],
                '--dbname',c['database'],'--no-password']

    def check(self):
        self.call('psql',self.connection_args()+['-X','--set','ON_ERROR_STOP=1','-c','SELECT 1;'],network=True)

    def dump(self,output):
        self.call('pg_dump',self.connection_args()+['--format=custom','--no-owner','--no-acl','--lock-wait-timeout=30s'],output=output,network=True)

    def toc(self,source,output):
        self.call('pg_restore',['--list'],source=source,output=output)


def validate_toc(path):
    value=path.read_text(encoding='utf-8',errors='replace')
    for table in ('job_postings','audit_logs'):
        if not re.search(r'\bTABLE DATA public '+table+r'\s',value):
            raise BackupError('Archive does not contain required job/audit tables.')


def prune(config,directory,now):
    """Only completed bundles of this source; never .partial/unmanaged files."""
    completed=[]
    for archive in directory.glob('careerhub-*.dump'):
        if not MANAGED.fullmatch(archive.name):continue
        bundle=[archive,Path(str(archive)+'.toc'),Path(str(archive)+'.sha256'),Path(str(archive)+'.json')]
        if not all(p.is_file() and not p.is_symlink() for p in bundle):continue
        try:
            info=json.loads(bundle[3].read_text(encoding='utf-8'))
            created=datetime.fromisoformat(info['created_at'])
            checksum=bundle[2].read_text(encoding='ascii').split()[0]
            if (info.get('status')!='complete' or info.get('source_host')!=config['data_host']
                or info.get('database')!=config['database'] or created.tzinfo is None
                or info.get('bytes')!=archive.stat().st_size or info.get('sha256')!=checksum):continue
        except (OSError,ValueError,KeyError,IndexError,TypeError):continue
        completed.append((created,bundle))
    completed.sort(key=lambda pair:pair[0],reverse=True)
    deleted=0
    for created,bundle in completed[config['keep_min_backups']:]:
        if created >= now-timedelta(days=config['retention_days']):continue
        # Remove the completion marker first; an interrupted prune is not a complete set.
        for item in reversed(bundle):item.unlink()
        deleted+=1
    return deleted


def backup(config,client=None,now=None):
    now=now or datetime.now(timezone.utc)
    directory=prepare_directory(config['backup_dir'])
    with exclusive_lock(directory):
        created=[];complete=False
        try:
            if shutil.disk_usage(directory).free < config['min_free_mb']*1024*1024:
                raise BackupError('Free disk below min_free_mb; no backup or pruning performed.')
            client=client or Client(config)
            name='careerhub-'+now.strftime('%Y%m%dT%H%M%S%fZ')+'-'+uuid.uuid4().hex[:8]+'.dump'
            final=[directory/(name+suffix) for suffix in ('','.toc','.sha256','.json')]
            partial=[Path(str(p)+'.partial') for p in final]
            if any(p.exists() or p.is_symlink() for p in partial+final):
                raise BackupError('Backup name collision; existing files retained.')
            created=partial+final
            with open(partial[0],'xb') as f:
                partial[0].chmod(0o600);client.dump(f);f.flush();os.fsync(f.fileno())
            with open(partial[0],'rb') as header:signature=header.read(5)
            if signature!=b'PGDMP':
                raise BackupError('Invalid or empty pg_dump archive.')
            with open(partial[0],'rb') as source,open(partial[1],'xb') as toc:
                partial[1].chmod(0o600);client.toc(source,toc);toc.flush();os.fsync(toc.fileno())
            validate_toc(partial[1])
            checksum=digest(partial[0])
            with open(partial[2],'x',encoding='ascii') as f:
                partial[2].chmod(0o600);f.write(checksum+'  '+name+'\n');f.flush();os.fsync(f.fileno())
            info={'status':'complete','created_at':now.isoformat(),'database':config['database'],
                  'source_host':config['data_host'],'file':name,'bytes':partial[0].stat().st_size,
                  'sha256':checksum,'validation':'archive_toc_checked','full_restore_tested':False}
            write_json(partial[3],info)
            for source,target in zip(partial,final):os.replace(source,target)
            sync_directory(directory)
            complete=True
            try:info['retention_deleted']=prune(config,directory,now)
            except OSError:info['retention_warning']='Backup complete, but old bundle cleanup failed.'
            write_json(directory/'last-run.json',info)
            return info
        except BaseException as exc:
            if not complete:
                for file in created:file.unlink(missing_ok=True)
            try:write_json(directory/'last-run.json',{'status':'failed','at':now.isoformat(),
                           'error':str(exc) if isinstance(exc,BackupError) else 'Operating system/Docker error; inspect disk and service.'})
            except OSError:pass
            raise


def configure_password(config):
    password=getpass.getpass('Password of the dedicated PostgreSQL backup user (hidden): ')
    confirm=getpass.getpass('Repeat password (hidden): ')
    if password!=confirm or len(password)<24 or '\n' in password or '\r' in password:
        raise BackupError('Passwords must match, contain at least 24 characters and no line breaks.')
    path=Path(config['pgpass_file']);prepare_directory(path.parent)
    if path.is_symlink():raise BackupError('Invalid pgpass path.')
    escaped=password.replace('\\','\\\\').replace(':','\\:')
    with open(path,'w',encoding='utf-8') as f:
        path.chmod(0o600)
        f.write(f"{config['data_host']}:{config['data_port']}:{config['database']}:{config['user']}:{escaped}\n")
    print('Saved private pgpass; password was not printed.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',default=DEFAULT_CONFIG)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--validate-config',action='store_true')
    modes.add_argument('--configure-password',action='store_true')
    modes.add_argument('--check',action='store_true')
    modes.add_argument('--status',action='store_true')
    modes.add_argument('--verify',metavar='DUMP')
    args=parser.parse_args()
    def abort(signum,frame):raise BackupError('Backup interrupted; no incomplete archive accepted.')
    signal.signal(signal.SIGTERM,abort)
    try:
        config=load_config(args.config)
        if args.validate_config:print('VM5 backup configuration valid.');return 0
        if args.configure_password:configure_password(config);return 0
        if args.status:
            path=Path(config['backup_dir'])/'last-run.json'
            print(path.read_text(encoding='utf-8') if path.exists() else '{"status":"never_run"}')
            return 0
        if args.check:Client(config).check();print('VM3 database connection OK.');return 0
        if args.verify:
            path=Path(args.verify)
            if path.is_symlink() or path.parent.resolve()!=Path(config['backup_dir']).resolve() or not path.is_file():
                raise BackupError('Verify only a regular dump inside backup_dir.')
            expected=Path(str(path)+'.sha256').read_text(encoding='ascii').split()[0]
            if expected!=digest(path):raise BackupError('SHA-256 mismatch; do not restore this archive.')
            with open(path,'rb') as f:Client(config).toc(f,None)
            print('Checksum and archive list OK; full restore still needs a separate test.');return 0
        info=backup(config)
        print('Backup OK: '+info['file']+'; '+str(info['bytes'])+' bytes; archive list checked.')
        if 'retention_warning' in info:print(info['retention_warning'])
        return 0
    except (BackupError,OSError,ValueError,KeyError,IndexError,KeyboardInterrupt) as exc:
        message=str(exc) if isinstance(exc,BackupError) else 'Backup failed; check config, Docker, permissions and disk space.'
        prefix='<3>' if os.environ.get('JOURNAL_STREAM') else ''
        print(prefix+'ERROR: '+message,file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
