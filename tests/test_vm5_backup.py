"""Backup publication/retention boundaries; no live production database access."""
from datetime import datetime,timedelta,timezone
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

import pytest

from deploy import vm5_backup as vm


@pytest.fixture
def config(tmp_path):
    value=json.loads((Path(__file__).parents[1]/'deploy/cluster/backup.json.example').read_text())
    value['backup_dir']=str(tmp_path/'archives')
    value['min_free_mb']=64
    return value


class FakeClient:
    def __init__(self,fail=None):self.fail=fail
    def dump(self,output):
        output.write(b'PGDMP' + b'test archive')
        if self.fail=='dump':raise vm.BackupError('pg_dump failed')
    def toc(self,source,output):
        assert source.read(5)==b'PGDMP'
        if self.fail=='toc':raise vm.BackupError('pg_restore failed')
        output.write(b'1; 0 1 TABLE DATA public job_postings owner\n')
        if self.fail!='table':output.write(b'2; 0 2 TABLE DATA public audit_logs owner\n')


def test_success_is_atomic_private_and_does_not_claim_full_restore(config):
    info=vm.backup(config,FakeClient())
    folder=Path(config['backup_dir']);archive=folder/info['file']
    assert vm.MANAGED.fullmatch(archive.name)
    assert info['sha256']==vm.digest(archive) and info['bytes']==archive.stat().st_size
    assert info['validation']=='archive_toc_checked' and not info['full_restore_tested']
    assert json.loads((folder/'last-run.json').read_text())['status']=='complete'
    assert not list(folder.glob('*.partial'))
    assert all(Path(str(archive)+suffix).is_file() for suffix in ('.toc','.json','.sha256'))
    if os.name=='posix':assert archive.stat().st_mode & 0o077==0


@pytest.mark.parametrize('failure',['dump','toc','table'])
def test_failed_backup_keeps_old_backups_and_never_prunes(config,failure):
    vm.backup(config,FakeClient())
    folder=Path(config['backup_dir']);before={p.name for p in folder.glob('careerhub-*')}
    with patch.object(vm,'prune') as prune,pytest.raises(vm.BackupError):vm.backup(config,FakeClient(failure))
    prune.assert_not_called()
    assert before=={p.name for p in folder.glob('careerhub-*')}
    assert not list(folder.glob('*.partial'))
    assert json.loads((folder/'last-run.json').read_text())['status']=='failed'


def test_low_disk_never_runs_dump_or_removes_old_files(config):
    client=FakeClient();folder=vm.prepare_directory(config['backup_dir']);(folder/'important.txt').write_text('keep')
    with patch.object(vm.shutil,'disk_usage',return_value=type('Disk',(),{'free':0})()),patch.object(client,'dump') as dump,pytest.raises(vm.BackupError):
        vm.backup(config,client)
    dump.assert_not_called();assert (folder/'important.txt').read_text()=='keep'


def test_name_collision_cannot_overwrite_or_delete_an_existing_backup(config):
    now=datetime.now(timezone.utc)
    with patch.object(vm.uuid,'uuid4',return_value=type('Id',(),{'hex':'a'*32})()):
        info=vm.backup(config,FakeClient(),now)
        folder=Path(config['backup_dir'])
        before={p.name:p.read_bytes() for p in folder.glob('careerhub-*')}
        with pytest.raises(vm.BackupError,match='collision'):
            vm.backup(config,FakeClient(),now)
        assert before=={p.name:p.read_bytes() for p in folder.glob('careerhub-*')}


def test_retention_keeps_minimum_and_ignores_unmanaged_partial_corrupt_bundles(config):
    now=datetime.now(timezone.utc)
    config['retention_days']=1;config['keep_min_backups']=3
    originals=[vm.backup(config,FakeClient(),now-timedelta(days=20-i))['file'] for i in range(5)]
    # Old runs may have pruned already; recreate a separate source and incomplete files.
    folder=Path(config['backup_dir'])
    (folder/'family.dump').write_text('not ours')
    (folder/'careerhub-unfinished.dump.partial').write_text('partial')
    invalid=folder/'careerhub-20000101T010101000000Z-12345678.dump';invalid.write_text('invalid')
    newest=vm.backup(config,FakeClient(),now)
    remaining={p.name for p in folder.glob('*.dump')}
    assert newest['file'] in remaining
    assert all(name in remaining for name in originals[-2:])
    assert originals[0] not in remaining
    assert invalid.exists() and (folder/'family.dump').exists()
    assert (folder/'careerhub-unfinished.dump.partial').exists()


def test_exclusive_lock_is_released_and_does_not_allow_overlapping_runs(tmp_path):
    with vm.exclusive_lock(tmp_path):
        with pytest.raises(vm.BackupError,match='already running'):
            with vm.exclusive_lock(tmp_path):pass
    with vm.exclusive_lock(tmp_path):pass


@pytest.mark.parametrize('change',[{'data_host':'8.8.8.8'},{'backup_dir':'/'},{'backup_dir':'/var/backups/../etc'},
    {'pgpass_file':'/home/user/.pgpass'},{'client_image':'postgres:latest'},{'keep_min_backups':0},{'retention_days':True}])
def test_config_rejects_unsafe_or_ambiguous_values(tmp_path,change):
    value=json.loads((Path(__file__).parents[1]/'deploy/cluster/backup.json.example').read_text());value.update(change)
    p=tmp_path/'config.json';p.write_text(json.dumps(value));p.chmod(0o600)
    with pytest.raises(vm.BackupError):vm.load_config(p)


def test_sample_configuration_is_valid_after_private_copy(tmp_path):
    p=tmp_path/'backup.json';p.write_bytes((Path(__file__).parents[1]/'deploy/cluster/backup.json.example').read_bytes());p.chmod(0o600)
    assert vm.load_config(p)['data_host']=='100.113.160.26'


def test_timeout_cleans_only_its_own_container_and_never_exposes_password(config,tmp_path):
    p=tmp_path/'pgpass';p.write_text('secret-not-on-argv');p.chmod(0o600);config['pgpass_file']=str(p)
    with patch.object(vm.subprocess,'run',side_effect=[subprocess.TimeoutExpired(['docker'],1),subprocess.CompletedProcess(['docker'],0)]) as run:
        with pytest.raises(vm.BackupError,match='timed out'):vm.Client(config).dump(None)
    cmd=run.call_args_list[0].args[0];cleanup=run.call_args_list[1].args[0]
    assert 'secret-not-on-argv' not in ' '.join(cmd)
    assert '--no-password' in cmd and '--network' in cmd
    assert cleanup[:3]==['docker','rm','-f'] and cleanup[3]==cmd[cmd.index('--name')+1]


def test_pg_dump_warnings_are_not_silently_accepted(config):
    with patch.object(vm,'private_file'),patch.object(vm.subprocess,'run',side_effect=[
        subprocess.CompletedProcess([],0,stderr=b'warning'),subprocess.CompletedProcess([],0)]):
        with pytest.raises(vm.BackupError,match='warnings'):vm.Client(config).dump(None)


def test_backup_failure_is_collected_under_the_correct_machine_service():
    from deploy.machine_logs import collect
    def read(args):
        if args[0].endswith('journalctl'):
            return json.dumps({'_SYSTEMD_UNIT':'careerhub-backup.service','__REALTIME_TIMESTAMP':'1797091200000000',
                               '__CURSOR':'fixture-backup-failed','PRIORITY':'3','MESSAGE':'ERROR: pg_dump failed'})
        return ''
    result=collect(read)
    assert result['events'][0]['source']=='careerhub-backup.service'
    assert result['events'][0]['level']=='ERROR'
