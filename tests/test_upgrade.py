"""Exercise the real upgrade script/wrapper using a fake Docker executable."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parent.parent
FAKE='''#!/usr/bin/env python3
import json,os,sys
args=sys.argv[1:]
with open(os.environ['UPGRADE_TEST_LOG'],'a') as log: log.write(json.dumps(args)+'\\n')
# Real wrapper must keep its env file and NPM host-IP override on every call.
prefix=['compose','--env-file','deploy/hosting.env','-f','compose.yaml','-f','compose.npm-ip.yaml']
if args[0]=='inspect':
 fmt=args[2]
 if 'Mounts' in fmt: print(os.getenv('UPGRADE_VOLUME','test_postgres_data'))
 elif 'Labels' in fmt: print('test')
 else: print(os.getenv('UPGRADE_IMAGE','old'))
 sys.exit()
if args[:2]==['image','inspect']:
 print('PG_VERSION='+os.getenv('UPGRADE_TARGET','17.12-1') if 'Config.Env' in args[3] else 'new')
 sys.exit()
assert args[:len(prefix)]==prefix
command=args[len(prefix):]
failure=os.environ.get('UPGRADE_TEST_FAIL')
if failure==command[0] or (failure=='migrate' and command[-1]=='migrate') or (failure=='api-health' and command[0]=='up' and command[-1]=='api'): sys.exit(7)
if command[-1]==failure: sys.exit(7)
if command[0]=='exec':
 updated=os.path.exists('updated')
 print(os.getenv('UPGRADE_AFTER','170012|123') if updated else '170011|123')
elif command[0]=='up' and command[-1]=='database':
 open('updated','w').close()
elif command==['ps','-q','database']:
 if not os.environ.get('UPGRADE_TEST_NO_DB'): print('db-fixture')
elif command[:3]==['ps','--all','-q']:
 count={'api':2,'worker':3,'frontend':1,'gateway':1}[command[3]]
 for i in range(count): print(f'fixture-{i}')
'''
class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.root=Path(self.folder.name)
        (self.root/'scripts').mkdir()
        for name in ['upgrade.sh','compose-npm-ip.sh']:
            p=self.root/'scripts'/name;p.write_bytes((ROOT/'scripts'/name).read_bytes());p.chmod(0o755)
        (self.root/'VERSION').write_text('0.2.0\n')
        docker=self.root/'docker';docker.write_text(FAKE);docker.chmod(0o755)
        self.log=self.root/'calls.jsonl'
        self.env=dict(os.environ,PATH=str(self.root)+os.pathsep+os.environ['PATH'],UPGRADE_TEST_LOG=str(self.log))
    def tearDown(self):self.folder.cleanup()
    def run_upgrade(self,**env):
        return subprocess.run([str(self.root/'scripts/upgrade.sh')],cwd='/tmp',env=dict(self.env,**env),capture_output=True,text=True)
    def commands(self):
        return [args[7:] for args in map(json.loads,self.log.read_text().splitlines()) if args[0]=='compose']
    def test_order_replica_preservation_and_preserve_database_volume(self):
        result=self.run_upgrade();self.assertEqual(result.returncode,0,result.stderr)
        commands=self.commands();self.assertIn(['build','--pull','api','frontend','database'],commands)
        up=[c for c in commands if c[0]=='up']
        self.assertEqual([c[-1] for c in up],['database','api','worker','frontend','gateway'])
        self.assertIn('--no-build',up[0]);self.assertNotIn('--force-recreate',up[0])
        self.assertIn(['pull','gateway'],commands)
        backups=[c[-1] for c in commands[:commands.index(up[0])] if 'powerall.manage' in c]
        self.assertEqual(backups,['backup','verify-backup','backup-erasures','verify-backup'])
        for c,scale in zip(up[1:],['api=2','worker=3','frontend=1','gateway=1']):
            self.assertIn('--wait',c);self.assertIn('--no-deps',c);self.assertIn(scale,c)
        self.assertLess(commands.index(['run','--rm','--no-deps','migrate']),commands.index(up[1]))
        self.assertFalse(any(c[0] in ['down','rm'] for c in commands))
        self.assertFalse((self.root/'.upgrade.lock').exists())
    def test_build_failure_stops_before_migrations_and_service_updates(self):
        result=self.run_upgrade(UPGRADE_TEST_FAIL='build');self.assertEqual(result.returncode,7)
        self.assertFalse(any(c[0] in ['run','up'] for c in self.commands()))
        self.assertFalse((self.root/'.upgrade.lock').exists())
    def test_gateway_validation_failure_stops_before_service_updates(self):
        result=self.run_upgrade(UPGRADE_TEST_FAIL='run');self.assertEqual(result.returncode,7)
        self.assertFalse(any(c[0]=='up' for c in self.commands()))
        self.assertFalse((self.root/'.upgrade.lock').exists())
    def test_migration_failure_stops_before_application_recreation(self):
        result=self.run_upgrade(UPGRADE_TEST_FAIL='migrate');self.assertEqual(result.returncode,7)
        self.assertEqual([c[-1] for c in self.commands() if c[0]=='up'],['database'])
        self.assertFalse((self.root/'.upgrade.lock').exists())
    def test_unhealthy_api_stops_before_worker_frontend_and_gateway(self):
        result=self.run_upgrade(UPGRADE_TEST_FAIL='api-health');self.assertEqual(result.returncode,7)
        self.assertEqual([c[-1] for c in self.commands() if c[0]=='up'],['database','api'])
        self.assertNotIn('upgrade complete',result.stdout)
    def test_uninstalled_deployment_is_not_created(self):
        self.assertNotEqual(self.run_upgrade(UPGRADE_TEST_NO_DB='1').returncode,0)
        self.assertFalse(any(c[0] in ['build','run','up'] for c in self.commands()))
    def test_existing_lock_is_not_removed(self):
        (self.root/'.upgrade.lock').mkdir()
        self.assertNotEqual(self.run_upgrade().returncode,0)
        self.assertTrue((self.root/'.upgrade.lock').exists())
    def test_same_image_skips_database_restart(self):
        result=self.run_upgrade(UPGRADE_IMAGE='new')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse(any(c[0]=='up' and c[-1]=='database' for c in self.commands()))

    def test_refuse_unsafe_database_changes(self):
        for env in [dict(UPGRADE_TARGET='18.1-1'),dict(UPGRADE_TARGET='17.10-1'),
                    dict(UPGRADE_VOLUME='other'),dict(UPGRADE_TEST_FAIL='backup'),
                    dict(UPGRADE_TEST_FAIL='verify-backup'),dict(UPGRADE_TEST_FAIL='backup-erasures')]:
            with self.subTest(env=env):
                self.assertNotEqual(self.run_upgrade(**env).returncode,0)
                self.assertFalse(any(c[0]=='up' for c in self.commands()))

    def test_changed_cluster_stops_before_migration(self):
        self.assertNotEqual(self.run_upgrade(UPGRADE_AFTER='170012|456').returncode,0)
        self.assertFalse(any(c[-1]=='migrate' for c in self.commands()))

    def test_release_versions_match(self):
        version=(ROOT/'VERSION').read_text().strip()
        self.assertRegex(version,r'^\d+\.\d+\.\d+$')
        for name in ['package.json','package-lock.json']:
            self.assertEqual(json.loads((ROOT/'dashboard'/name).read_text())['version'],version)
        from powerall import __version__
        self.assertEqual(__version__,version)
