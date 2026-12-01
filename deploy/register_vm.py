"""Run on monitoring hub to provision one independent VM credential, never print it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets

ROOT = Path(__file__).resolve().parents[1]


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    if os.name != 'nt':
        os.chmod(temp, 0o600)
    temp.replace(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--id', required=True)
    parser.add_argument('--name', required=True)
    parser.add_argument('--owner', default='')
    parser.add_argument('--role', default='')
    parser.add_argument('--hub', required=True, help='Stable HTTPS URL or private gateway IP')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,31}', args.id):
        raise SystemExit('Use a unique lower-case node ID, max 32 chars.')
    if len(args.name) > 100 or len(args.owner) > 100 or len(args.role) > 60:
        raise SystemExit('Node name/owner/role too long.')
    registry = ROOT / 'runtime/monitor-private/nodes.json'
    data = json.loads(registry.read_text(encoding='utf-8-sig')) if registry.exists() else {'nodes': {}}
    if args.id in data['nodes']:
        raise SystemExit('Node ID already exists. Choose another ID; existing credentials unchanged.')
    token = secrets.token_urlsafe(36)
    data['nodes'][args.id] = {'name': args.name, 'owner': args.owner, 'role': args.role,
                             'enabled': True, 'token_sha256': hashlib.sha256(token.encode()).hexdigest()}
    config = ROOT / ('runtime/node-configs/' + args.id + '.json')
    save(config, {'node_id': args.id, 'token': token, 'hub_url': args.hub.rstrip('/'), 'interval': 15})
    save(registry, data)
    if os.name != 'nt':
        # Registry contains only hashes; allow the non-root gateway to read it.
        os.chmod(registry, 0o644)
    if os.name == 'nt':
        import subprocess
        # The Windows hub already owns these files; restrict the credential copy.
        identity = subprocess.run(['whoami', '/user', '/fo', 'csv', '/nh'], capture_output=True, text=True, check=True).stdout
        import csv
        sid = next(csv.reader([identity.strip()]))[1]
        subprocess.run(['icacls', str(config), '/inheritance:r', '/grant:r', '*' + sid + ':(F)', '*S-1-5-18:(F)', '*S-1-5-32-544:(F)'], capture_output=True, check=True)
    print('Registered:', args.id)
    print('Copy this PRIVATE config only to the assigned VM:', config)


if __name__ == '__main__':
    main()
