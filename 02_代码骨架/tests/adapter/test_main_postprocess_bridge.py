"""P01 synthetic boundary tests. No original engine/integration PASS implied."""
import base64
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

from ecommerce_visual.adapters.legacy.main.runtime_binding import RuntimeBinding, BindingError, FILES, REQUIRED_ENV, sha
from ecommerce_visual.adapters.legacy.main.postprocess_bridge import process, BridgeError
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity


def png():
    def chunk(k,d):
        return len(d).to_bytes(4,'big')+k+d+zlib.crc32(k+d).to_bytes(4,'big')
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',1,1,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b'\x00\xff\x00\x00'))+chunk(b'IEND',b'')


class P01BoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='p01-boundary-')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/'modules').mkdir()
        for name in FILES:
            (self.root/name).write_text('# synthetic fixture only',encoding='utf-8')
        (self.root/'api.py').write_text("from dataclasses import dataclass\nfrom types import SimpleNamespace\n@dataclass(frozen=True)\nclass TemplateIdentity:\n logical_root:str\n relative_path:str\n template_version:str\n template_sha256:str\n object_id:str\nFontSourceRef=FontBindingSource=FontBinding=RenderProfile=SimpleNamespace\n",encoding='utf-8')
        fake="""import hashlib,base64,json
from pathlib import Path
from types import SimpleNamespace
def create_png_pipeline(**config):
 def execute(identity,**kwargs):
  if config['root_bindings'].get('sentinel')!='unchanged': raise RuntimeError('PARAMETER_LOST')
  if kwargs['text_by_identity'][identity]!='approved': raise RuntimeError('TEXT_LOST')
  if config['font_bindings'][identity].font_source_ref.relative_path!='font.ttf': raise RuntimeError('FONT_LOST')
  if identity not in config['registered_identities']: raise RuntimeError('REGISTRATION_LOST')
  if kwargs['image_bytes']!=b'original image': raise RuntimeError('IMAGE_LOST')
  if config['profile'].mode=='raise': raise RuntimeError('ORIGINAL_SENTINEL')
  if config['profile'].mode=='exit': __import__('os')._exit(7)
  path=config['output_root']/kwargs['filename']
  data=base64.b64decode(config['profile'].png)
  with path.open('xb') as stream: stream.write(data)
  digest=hashlib.sha256(data).hexdigest()
  return SimpleNamespace(target_path=str(path),width=1,height=1,byte_count=len(data),disk_sha256=digest,memory_sha256=digest,render_result=SimpleNamespace(png_sha256=digest))
 return execute
"""
        (self.root/'functions.py').write_text(fake,encoding='utf-8')
        (self.root/'browser.bin').write_bytes(b'synthetic browser identity')
        self.profile={'browser_executable':str(self.root/'browser.bin'),'browser_sha256':sha(self.root/'browser.bin'),'width':1,'height':1,'mode':'ok','png':base64.b64encode(png()).decode()}
        self.binding=RuntimeBinding(str(self.root),sys.executable,tuple((n,sha(self.root/n)) for n in FILES),sha(sys.executable),str(self.root/'browser.bin'),sha(self.root/'browser.bin'),json.dumps(self.profile),'TEST_ONLY synthetic fixture')
        self.identity=TaskIdentity('product-a','task-a','run-a','MAIN','MAIN-01')
        self.photo=dict(logical_root='MAIN_PROJECT_ROOT',relative_path='templates/main/MAIN-01.svg',template_version='fixture',template_sha256='a'*64,object_id='photo')
        self.kwargs=dict(identity=self.identity,expected_product_id='product-a',pipeline_config={'root_bindings':{'sentinel':'unchanged'},'registered_identities':[self.photo],'font_bindings':[{'identity':self.photo,'binding':{'font_source_ref':{'logical_root':'FONT','relative_path':'font.ttf'},'trusted_source':{'asset_basis_ref':'test-only','object_binding_basis_ref':'fixture'},'font_sha256':'b'*64,'family':'fixture'}}],'approved_text_by_identity':[{'identity':self.photo,'text':'approved'}],'output_root':str(self.root)},photo_identity=self.photo,image_bytes=b'original image',image_sha256=hashlib.sha256(b'original image').hexdigest(),texts=[{'identity':self.photo,'text':'approved'}],filename='output.png')

    def run_fixture(self):
        with patch.object(RuntimeBinding,'verify',return_value={'profile':self.profile,'environment':'MOCK_TEST_ONLY'}):
            return process(self.binding,**self.kwargs)

    def error(self,code,call):
        with self.assertRaises((BridgeError,BindingError)) as caught: call()
        self.assertEqual(caught.exception.code,code)
        return caught.exception

    def test_import_isolation_and_complete_parameter_transfer(self):
        marker=object()
        with patch.dict(sys.modules,{'api':marker,'functions':marker}):
            result=self.run_fixture()
            self.assertIs(sys.modules['api'],marker)
        self.assertEqual(result['identity'],self.identity.to_dict())
        self.assertEqual(result['production_status'],'NOT_ASSESSED')

    def test_correct_runtime_binding_with_mocked_environment_only(self):
        with patch('ecommerce_visual.adapters.legacy.main.runtime_binding.subprocess.run',return_value=subprocess.CompletedProcess([],0,json.dumps(REQUIRED_ENV),'')):
            observed=self.binding.verify()
        self.assertEqual(observed['source_pins'],dict(self.binding.source_pins))

    def test_wrong_runtime_directory(self):
        self.error('RUNTIME_ROOT_INVALID',lambda:replace(self.binding,root=str(self.root/'missing')).verify())

    def test_environment_mismatch(self):
        with patch('ecommerce_visual.adapters.legacy.main.runtime_binding.subprocess.run',return_value=subprocess.CompletedProcess([],0,'{}','')):
            self.error('ENVIRONMENT_MISMATCH',self.binding.verify)

    def test_product_mismatch(self):
        self.kwargs['expected_product_id']='other'
        self.error('PRODUCT_MISMATCH',self.run_fixture)

    def test_wrong_task_slot(self):
        self.kwargs['identity']=replace(self.identity,module='CAROUSEL',slot='CAR-01')
        self.error('TASK_SLOT_INVALID',self.run_fixture)

    def test_wrong_template_slot(self):
        self.kwargs['photo_identity']=dict(self.photo,relative_path='templates/carousel/CAR-01.svg')
        self.error('TEMPLATE_SLOT_MISMATCH',self.run_fixture)

    def test_image_sha_mismatch(self):
        self.kwargs['image_sha256']='0'*64
        self.error('IMAGE_SHA_MISMATCH',self.run_fixture)

    def test_original_exception_type_message_and_traceback(self):
        self.profile['mode']='raise'
        exc=self.error('ENGINE_FAILURE',self.run_fixture)
        self.assertEqual(exc.evidence['error_type'],'builtins.RuntimeError')
        self.assertIn('ORIGINAL_SENTINEL',exc.evidence['traceback'])
        self.assertFalse((self.root/'output.png').exists())

    def test_real_png_dimensions_and_disk_hash(self):
        result=self.run_fixture()
        self.assertEqual((result['width'],result['height']),(1,1))
        self.assertEqual(result['disk_sha256'],sha(self.root/'output.png'))
        self.assertEqual((self.root/'output.png').read_bytes(),png())

    def test_output_not_overwritten(self):
        (self.root/'output.png').write_bytes(b'protected')
        self.error('OUTPUT_EXISTS',self.run_fixture)
        self.assertEqual((self.root/'output.png').read_bytes(),b'protected')

    def test_subprocess_failure_leaves_no_bridge_temp_resources(self):
        self.profile['mode']='exit'; before=set(self.root.iterdir())
        self.error('WORKER_EXIT',self.run_fixture)
        self.assertEqual(set(self.root.iterdir()),before)

    def test_source_tamper_and_derivative_rejected(self):
        (self.root/'api.py').write_text('changed',encoding='utf-8')
        self.error('SOURCE_SHA_MISMATCH',self.binding.verify)
        (self.root/'api.py').write_text('DEVICE_PATH_REMOVED',encoding='utf-8')
        self.error('DERIVATIVE_SOURCE_REJECTED',self.binding.verify)

    def test_dimension_mismatch_and_duplicate_bindings(self):
        self.profile['width']=2
        self.error('PNG_DIMENSION_OR_INTEGRITY_MISMATCH',self.run_fixture)
        (self.root/'output.png').unlink()
        self.kwargs['texts']*=2
        self.error('DUPLICATE_BINDING',self.run_fixture)

    def test_worker_rechecks_pins_before_import(self):
        (self.root/'api.py').write_text('changed',encoding='utf-8')
        exc=self.error('ENGINE_FAILURE',self.run_fixture)
        self.assertIn('SOURCE_CHANGED_BEFORE_IMPORT',exc.evidence['message'])

    def test_timeout_returns_failure_and_no_adapter_temporaries(self):
        before=set(self.root.iterdir())
        with patch('ecommerce_visual.adapters.legacy.main.postprocess_bridge.subprocess.run',side_effect=subprocess.TimeoutExpired('synthetic',1)):
            self.error('WORKER_TIMEOUT',self.run_fixture)
        self.assertEqual(set(self.root.iterdir()),before)

if __name__=='__main__': unittest.main()
