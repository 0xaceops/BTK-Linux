import json
import unittest
from datetime import datetime, timezone
from deploy.machine_logs import collect


class MachineLogProjectsTests(unittest.TestCase):
    def test_ai_project_suffix_is_read_and_other_projects_are_excluded(self):
        commands = []
        def read(args):
            commands.append(args)
            if 'journalctl' in args[0]:
                return ''
            if 'ps' in args:
                return '\n'.join(json.dumps(row) for row in [
                    {'ID': 'a'*12, 'Names': 'btk-linux-main-ai-1', 'Labels': 'com.docker.compose.project=btk-linux-main,com.docker.compose.service=ai'},
                    {'ID': 'b'*12, 'Names': 'portfolio', 'Labels': 'com.docker.compose.project=portfolio,com.docker.compose.service=web'},
                    {'ID': 'c'*12, 'Names': 'careerhub-crawler-1', 'Labels': 'com.docker.compose.project=careerhub,com.docker.compose.service=crawler'},
                ])
            return datetime.now(timezone.utc).isoformat()+' [INFO] Service ready'
        data = collect(read)
        self.assertEqual(data['status'], 'ok')
        self.assertEqual({e['source'] for e in data['events']}, {'docker/btk-linux-main-ai-1', 'docker/careerhub-crawler-1'})
        self.assertFalse(any('b'*12 in args for args in commands))
        self.assertTrue(all('inspect' not in args and 'exec' not in args for args in commands))


if __name__ == '__main__':
    unittest.main()
