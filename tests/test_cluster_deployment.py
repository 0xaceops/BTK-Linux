"""Guard the per-VM configuration boundary before a real cluster is available."""
from pathlib import Path

import pytest

from deploy.check_cluster import ROLES, SECRET_KEYS, read_env, validate


ROOT = Path(__file__).resolve().parents[1]


def configured(role):
    values = read_env(ROOT / 'deploy' / 'cluster' / (role + '.env.example'))
    for index, key in enumerate(SECRET_KEYS[role]):
        values[key] = ('%02x' % (index + 10)) * 24
    return values


@pytest.mark.parametrize('role', ROLES)
def test_each_template_can_validate_with_its_own_secrets(role):
    values = configured(role)
    validate(values, role)
    # AI and monitoring never need a database password.
    if role in ('ai', 'monitoring'):
        assert 'POSTGRES_PASSWORD' not in values
        assert 'REDIS_PASSWORD' not in values


@pytest.mark.parametrize('role', ['web', 'crawler', 'database', 'monitoring'])
def test_placeholder_secrets_are_rejected(role):
    with pytest.raises(ValueError, match='must be replaced'):
        validate(read_env(ROOT / 'deploy' / 'cluster' / (role + '.env.example')), role)


@pytest.mark.parametrize('address', ['127.0.0.1', '0.0.0.0', '8.8.8.8', '::1'])
def test_cluster_services_cannot_bind_public_or_loopback_addresses(address):
    values = configured('web')
    values['DATA_IP'] = address
    with pytest.raises(ValueError, match='LAN or VPN'):
        validate(values, 'web')


def test_four_vm_layout_and_mismatched_monitor_api():
    values = configured('web')
    values['MONITOR_IP'] = values['WEB_IP']
    validate(values, 'web')
    values['CAREERHUB_API'] = 'http://127.0.0.1:8888'
    with pytest.raises(ValueError, match='private Web API'):
        validate(values, 'web')


def test_wrong_password_is_not_echoed_in_validation_error():
    values = configured('crawler')
    secret = 'private:password@host/with-reserved-characters'
    values['POSTGRES_PASSWORD'] = secret
    with pytest.raises(ValueError) as error:
        validate(values, 'crawler')
    assert secret not in str(error.value)
    assert 'URL-safe' in str(error.value)


def test_env_reader_rejects_ambiguous_duplicate_keys(tmp_path):
    path = tmp_path / 'example.env'
    path.write_text('WEB_IP=10.0.0.1\nWEB_IP=10.0.0.2\n', encoding='utf-8')
    with pytest.raises(ValueError, match='Duplicate'):
        read_env(path)
