from pathlib import Path
import ast,importlib.util,unittest
p=Path(__file__).resolve().parents[2]/'tools/delivery/render_stock_models_v2_native.py'
s=importlib.util.spec_from_file_location('stock_native_retarget',p);r=importlib.util.module_from_spec(s);s.loader.exec_module(r)
class NativeRetargetTests(unittest.TestCase):
    def test_actual_sender_loader_retarget_preserves_code_shape_and_retained_observer(self):
        raw=("from pathlib import Path\ndef load():\n    path=BASE/'stock_sender.scope-v1.py'\n"
             "    require(pin=='"+r.V1_SENDER_PIN+"')\n"
             "    return factory(observe_workspace=lambda admission:observe_for(admission,True))\n").encode()
        result=r.native_inner(raw,sender_sha256='1'*64)
        self.assertIn(b'stock_sender.models-v2.py',result)
        self.assertEqual(ast.dump(ast.parse(raw).body[-1].body[-1]),ast.dump(ast.parse(result).body[-1].body[-1]))
        with self.assertRaises(ValueError):r.native_inner(raw.replace(b',True)',b',False)'),sender_sha256='1'*64)
        with self.assertRaises(ValueError):r.native_inner(raw+raw,sender_sha256='1'*64)
    def test_protected_loader_requires_exact_old_path_and_pin_once(self):
        raw=b"from pathlib import Path\npath=Path('/exact/old.py')\nassert pin=='"+b'1'*64+b"'\n"
        result=r.source_loader(raw,old_path='/exact/old.py',old_sha256='1'*64,new_path='/exact/new.py',new_sha256='2'*64)
        self.assertIn(b'/exact/new.py',result)
        with self.assertRaises(ValueError):r.source_loader(raw,old_path='/wrong.py',old_sha256='1'*64,new_path='/exact/new.py',new_sha256='2'*64)
    def test_acceptance_adds_only_four_fixed_leaf_paths_and_no_prefix(self):
        raw=b"from pathlib import Path\nPUBLIC_CANARY_FILES=frozenset((Path('/old'),))\ndef verify():\n    return current_original()\n"
        result=r.acceptance(raw)
        before=ast.parse(raw);after=ast.parse(result)
        self.assertEqual(ast.dump(before.body[-1]),ast.dump(after.body[-1]))
        scope={};exec(compile(result,'<test>','exec'),scope)
        self.assertEqual(scope['PUBLIC_CANARY_FILES'],frozenset((Path('/old'),*r.NEW_PUBLIC_FILES)))
        with self.assertRaises(ValueError):r.acceptance(result)
