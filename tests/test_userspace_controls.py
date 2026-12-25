# SPDX-License-Identifier: MIT
from pathlib import Path
import runpy,unittest,tempfile,json,types
from unittest.mock import Mock,patch
P=Path(__file__).resolve().parents[1]
class Charge(unittest.TestCase):
 def test_standard_attribute_and_missing_hardware(self):
  apply=runpy.run_path(str(P/'packaging/shared-charge/usr/libexec/tablet-charge-behaviour'))['apply']
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);b=root/'battery';b.mkdir();(b/'type').write_text('Battery\n')
   with self.assertRaises(RuntimeError):apply('inhibit-charge',root)
   (b/'charge_behaviour').write_text('[auto] inhibit-charge\n');apply('inhibit-charge',root);self.assertEqual((b/'charge_behaviour').read_text(),'inhibit-charge\n')
   (b/'charge_behaviour').write_text('auto [inhibit-charge]\n');apply('auto',root);self.assertEqual((b/'charge_behaviour').read_text(),'auto\n')
   with self.assertRaises(ValueError):apply('../../other',root)
 def test_preference_survives_a_new_invocation(self):
  module=runpy.run_path(str(P/'packaging/shared-charge/usr/libexec/tablet-charge-behaviour'))
  main=module['main'];namespace=main.__globals__
  with tempfile.TemporaryDirectory() as d, patch.dict(namespace, STATE=Path(d)/'behaviour'), patch.dict(namespace, apply=Mock()) as ns:
   with patch('sys.argv',['helper','inhibit-charge']):main()
   self.assertEqual(namespace['STATE'].read_text(),'inhibit-charge\n')
   with patch('sys.argv',['helper','restore']):main()
   self.assertEqual(namespace['apply'].call_args.args,('inhibit-charge',))
class Speaker(unittest.TestCase):
 def setUp(self):
  self.module=runpy.run_path(str(P/'packaging/erhai-audio/tree/usr/libexec/erhai-speaker-rotation'));self.service=self.module['SpeakerRotation'].__new__(self.module['SpeakerRotation']);self.service.config=json.loads((P/'packaging/erhai-audio/tree/usr/share/erhai-audio/speaker-rotation/config.json').read_text());self.service.last_node=None;self.service.last_transform=None
 def test_mutter_uses_builtin_not_primary_external(self):
  self.service.proxy=Mock();self.service.proxy.call_sync.return_value.unpack.return_value=(1,[(('DSI-1','v','p','s'),[],{'is-builtin':True})],[(0,0,1,0,True,[('HDMI-1','v','p','s')],{}),(0,0,1,3,False,[('DSI-1','v','p','s')],{})],{})
  self.assertEqual(self.service.internal_transform(),3)
 def test_four_orientations_and_recreated_node(self):
  for transform,expected in enumerate([(0,1),(0,1),(1,0),(0,1)]):
   with patch('subprocess.run') as run:
    run.return_value.stdout=json.dumps([{'id':14,'type':'PipeWire:Interface:Node','info':{'props':{'object.serial':54,'node.name':self.service.config['control_node']}}}]);self.service.set_matrix(transform)
    params=json.loads(run.call_args.args[0][-1])['params'];gains=params[1::2];self.assertEqual([gains[i*2:(i+1)*2].index(1) for i in range(2)],list(expected))
    self.service.set_matrix(transform);self.assertEqual(run.call_count,3) # second call only dumps
    run.return_value.stdout=run.return_value.stdout.replace('54','55');self.service.set_matrix(transform);self.assertEqual(run.call_count,5)
 def test_invalid_route_rejected(self):
  cls=self.module['SpeakerRotation']
  validate=self.module['validate_config']
  validate(self.service.config)
  bad=json.loads(json.dumps(self.service.config));bad['routes']['180']=[0,2]
  with patch.dict(cls.__init__.__globals__,{'Gio':Mock(side_effect=AssertionError('Gio touched'))}):
   with self.assertRaises(ValueError):cls(bad)
  bad['routes']['180']=[0]
  with self.assertRaises(ValueError):cls(bad)
  bad['routes']['180']=[True,0]
  with self.assertRaises(ValueError):cls(bad)
  bad['routes']['180']=[0.0,1]
  with self.assertRaises(ValueError):cls(bad)
  del bad['routes']['270']
  with self.assertRaises(ValueError):cls(bad)
if __name__=='__main__':unittest.main()
