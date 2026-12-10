"""Keep the selected stock Assess metadata guard on the actual package edition."""
import ast
from hashlib import sha256
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

SOURCE=Path(__file__).resolve().parents[2]/'tools/delivery/render_stock_models_v2_native.py'
spec=importlib.util.spec_from_file_location('stock_assess_pin_transform',SOURCE)
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
OLD='f4028dd43c7a9e9e3ea26f3ad436a9a0742b2911c9f5a61b19aaaec691a9960a'
RAW=("from uif import stokowski_foo_stock_catalogue as _stock_catalogue\n"
 "if _hash.sha256(Path(_stock_catalogue.__file__).read_bytes()).hexdigest() != "+repr(OLD)+":\n"
 "    raise ValueError('Codex rolling catalogue pin changed')\n"
 "release = _stock_catalogue.mount_current_stock_assess_catalogue(release)\n").encode()
class AssessCataloguePinTests(unittest.TestCase):
 def test_retargets_only_the_source_pin_and_is_idempotent(self):
  after=r.stock_assess_catalogue_pin(RAW,catalogue_sha256='a'*64)
  self.assertEqual(after,RAW.replace(OLD.encode(),b'a'*64))
  self.assertEqual(r.stock_assess_catalogue_pin(after,catalogue_sha256='a'*64),after)
 def test_stale_pin_refuses_before_mount_and_repaired_pin_keeps_same_release(self):
  with TemporaryDirectory() as root:
   path=Path(root)/'catalogue.py';path.write_text('current checked catalogue bytes\n')
   release=object();mount=Mock(return_value=release)
   module=SimpleNamespace(__file__=str(path),mount_current_stock_assess_catalogue=mount)
   # Run the actual guard/mount body with only the external module import supplied.
   def execute(raw):
    body=ast.parse(raw);body.body=body.body[1:]
    scope={'_stock_catalogue':module,'_hash':__import__('hashlib'),'Path':Path,'release':release}
    exec(compile(body,'<actual-assess-pin-guard>','exec'),scope);return scope['release']
   with self.assertRaisesRegex(ValueError,'pin changed'):execute(RAW)
   mount.assert_not_called()
   self.assertIs(execute(r.stock_assess_catalogue_pin(RAW,catalogue_sha256=sha256(path.read_bytes()).hexdigest())),release)
   mount.assert_called_once_with(release)
 def test_missing_ambiguous_foreign_or_malformed_guard_refuses(self):
  for raw in (RAW+RAW,RAW.replace(b' != ',b' == '),RAW.replace(b'_stock_catalogue.__file__',b'other.__file__'),RAW.replace(b'as _stock_catalogue',b'as other'),RAW.replace(OLD.encode(),b'not-a-pin')):
   with self.subTest(raw=raw),self.assertRaises(ValueError):r.stock_assess_catalogue_pin(raw,catalogue_sha256='a'*64)
  for pin in ('x'*64,'a'*63,None):
   with self.assertRaises(ValueError):r.stock_assess_catalogue_pin(RAW,catalogue_sha256=pin)
