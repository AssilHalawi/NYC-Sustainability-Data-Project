"""Deployment controls on existing isolated replay workflow, never actual servers."""
import json,os,sys,unittest
from unittest.mock import patch
from pathlib import Path
import test_workflow as base
w=base.w;u=w.u;p=w.p
base.OUT=p.ROOT/'refresh/outputs/phase66';base.OUT.mkdir(exist_ok=True)
class Controls(base.Flow):
    def test_desktop_hold_blocks_backend_and_direct_updater(self):
        self.cycle()
        atomic=p.atomic
        def checked_atomic(path,value):
            if Path(path).name=='desktop_hold.json':self.assertTrue((self.state_dir/'.update.lock').exists())
            return atomic(path,value)
        with patch.object(p,'atomic',side_effect=checked_atomic):record=w.desktop('begin-refresh',root=self.root,state_dir=self.state_dir)
        self.assertEqual(record['candidate_sha256'],self.state()['candidate_sha256'])
        with self.assertRaises(Exception):w.reporting.refresh_publication_guard(self.state_dir/'state.json')
        with patch.object(p,'run',side_effect=AssertionError('must not acquire')):
            with self.assertRaises(p.ValidationError):self.cycle()
        ticket=u.read_json(self.state_dir/'workflow.json')
        with self.assertRaises(p.ValidationError):u.apply(self.root/ticket['candidate'],ticket['candidate_sha256'],self.baseline,self.baseline_sha,root=self.root,state_dir=self.state_dir)
        with self.assertRaises(p.ValidationError):w.desktop('end-refresh',root=self.root,state_dir=self.state_dir)
        with self.assertRaises(p.ValidationError):w.desktop('begin-refresh',root=self.root,state_dir=self.state_dir)
        w.desktop('end-refresh',root=self.root,state_dir=self.state_dir,confirmed=True)
        self.assertFalse((self.state_dir/'desktop_hold.json').exists());self.assertTrue(self.retry()['powerbi_refresh_authorized'])
    def test_failed_desktop_and_repeated_end(self):
        self.cycle();w.desktop('begin-refresh',root=self.root,state_dir=self.state_dir)
        w.desktop('end-refresh',root=self.root,state_dir=self.state_dir,confirmed=True,outcome='failed')
        self.assertEqual(self.state()['powerbi_refresh_status'],'failed')
        with self.assertRaises(FileNotFoundError):w.desktop('end-refresh',root=self.root,state_dir=self.state_dir,confirmed=True)
    def test_cycle_mutex_blocks_desktop(self):
        self.cycle();lock=self.state_dir/'.cycle.lock';lock.write_text('{}')
        try:
            with self.assertRaises(FileExistsError):w.desktop('begin-refresh',root=self.root,state_dir=self.state_dir)
        finally:lock.unlink()
    def test_corrupt_held_output_retains_hold(self):
        self.cycle();w.desktop('begin-refresh',root=self.root,state_dir=self.state_dir)
        (self.folder()/'district_monthly.csv').write_text('bad')
        with self.assertRaises(p.ValidationError):w.desktop('end-refresh',root=self.root,state_dir=self.state_dir,confirmed=True)
        self.assertTrue((self.state_dir/'desktop_hold.json').exists())
    def test_actual_configuration_requires_explicit_enablement(self):
        with patch.object(u,'guarded_connect',side_effect=AssertionError('no connection')):
            with self.assertRaises(p.ValidationError):w.configure('not-used.json',False)
    def test_actual_config_secrets_and_endpoint_guard(self):
        cfg=dict(postgres_host='127.0.0.1',postgres_port=5432,postgres_database='example',postgres_user='example',postgres_data_directory='C:/example/pg',mongo_host='127.0.0.1',mongo_port=27017,mongo_database='example',mongo_data_directory='C:/example/mongo')
        target=self.root/'target.json';p.atomic(target,cfg)
        with patch.object(u,'PG',u.PG),patch.object(u,'MONGO_URI',u.MONGO_URI),patch.object(u,'MONGO_DATABASE',u.MONGO_DATABASE),patch.object(u,'ACTUAL_CONFIG',None),patch.dict(os.environ,{'MONGODB_URI':'mongodb://user:PRIVATE@127.0.0.1:27017/'}):
            w.configure(target,True);self.assertNotIn('PRIVATE',p.canonical(u.ACTUAL_CONFIG))
            cfg['password']='PRIVATE';p.atomic(target,cfg)
            with self.assertRaises(p.ValidationError):w.configure(target,True)
if __name__=='__main__':
    with (base.OUT/'controls.log').open('w',encoding='utf-8') as stream:r=unittest.TextTestRunner(stream=stream,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Controls))
    p.atomic(base.OUT/'controls.json',{'tests':r.testsRun,'success':r.wasSuccessful(),'failures':len(r.failures),'errors':len(r.errors)})
    print((base.OUT/'controls.log').read_text());sys.exit(not r.wasSuccessful())
