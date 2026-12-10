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
    def test_candidate_aware_sender_requires_exact_previous_file_and_pin(self):
        target = r.OWNER / "stock_sender.candidate-v1.py"
        selected = {"target": str(target), "sha256": "1"*64}
        raw = ("def load():\n    path=BASE/" + repr(target.name) + "\n    check(" + repr("1"*64) +
               ")\n    return build(prepare_candidate=owner.prepare_candidate,"
               "observe_workspace=lambda admission:observe_for(admission,True))\n").encode()
        actual = r.native_inner(raw,sender_sha256="2"*64,coding_class=True,current_sender=selected)
        self.assertIn(b"prepare_candidate=owner.prepare_candidate",actual)
        self.assertIn(r.CLASS_SENDER_TARGET.name.encode(),actual)
        with self.assertRaises(ValueError):
            r.native_inner(raw,sender_sha256="2"*64,coding_class=True,current_sender={**selected,"sha256":"3"*64})
        with self.assertRaises(ValueError):
            r.native_inner(raw,sender_sha256="2"*64,coding_class=True,current_sender={**selected,"target":"/tmp/owner.py"})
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

    def test_coding_class_only_selects_scoped_class_sender_and_three_public_leaves(self):
        raw=("name='stock_sender.scope-v1.py'\npin='"+r.V1_SENDER_PIN
             +"'\nobserve_workspace=lambda admission:observe_for(admission,True)\n").encode()
        result=r.native_inner(raw,sender_sha256='b'*64,coding_class=True)
        self.assertIn(repr(r.CLASS_SENDER_TARGET.name).encode(),result)
        self.assertNotIn(repr(r.SENDER_TARGET.name).encode(),result)
        raw=b"from pathlib import Path\nPUBLIC_CANARY_FILES=frozenset((Path('/old'),))\n"
        scope={}
        exec(compile(r.acceptance(raw,coding_class=True),'<test>','exec'),scope)
        self.assertEqual(scope['PUBLIC_CANARY_FILES'],frozenset((Path('/old'),*r.CLASS_PUBLIC_FILES)))
        self.assertTrue(scope['PUBLIC_CANARY_FILES'].isdisjoint(r.NEW_PUBLIC_FILES))

    def test_organic_predecessor_preserves_role_and_replaces_accepted_sources(self):
        names = ('stokowski_native_provider_runner.py','stokowski_ordinary_route_owner.py')
        canonical = {'/native/'+name:'b'*64 for name in names}
        sources = [dict(member='package/'+Path(target).name,target=target,
                        before_sha256='a'*64,after_sha256=pin) for target,pin in canonical.items()]
        launch = dict(member='launch.py',target='/native/launch.py',before_sha256='b'*64,after_sha256='c'*64)
        role = dict(normal_role_selection={'site':'/native/role'},effects=[
            dict(launch,after_sha256='b'*64),dict(member='package/keep.py',target='/native/keep.py',after_sha256='e'*64)])
        deployment = dict(schema='uif.foo-dynamic-release/1',state_effects=False,effects=[*sources,launch])
        merged = r.organic_predecessor(role,deployment,canonical)
        self.assertEqual(merged['normal_role_selection'],role['normal_role_selection'])
        self.assertEqual(merged['effects'][0],launch)
        self.assertEqual(merged['effects'][1],role['effects'][1])
        for bad in ([sources[0],launch], [*sources,dict(launch,before_sha256='d'*64)],
                    [*sources,dict(sources[0])], [dict(sources[0],after_sha256='f'*64),sources[1]]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                r.organic_predecessor(role,dict(deployment,effects=bad),canonical)

    def test_terminal_wrapper_retargets_only_its_pinned_predecessor(self):
        raw=("from pathlib import Path\nBASE=Path("+repr(str(r.OUTER_TARGET.parent))+")\nPREVIOUS='"+'1'*64
             +"'\ndef previous():\n    path=BASE/'native-site.successor-placement-v1.py'\n    return path,PREVIOUS\n"
             +"def get_inputs(**data):\n    return previous(),data\n").encode()
        path,pin=r.terminal_role_predecessor(raw)
        result=r.source_loader(raw,old_path=path.name,old_sha256=pin,new_path='native-site.coding-class-placement-v3.py',new_sha256='2'*64)
        self.assertEqual(ast.dump(ast.parse(raw).body[-1]),ast.dump(ast.parse(result).body[-1]))
        self.assertIn(b'native-site.coding-class-placement-v3.py',result)
        family = raw.replace(path.name.encode(),b'native-site.predecessor-family-v1.py')
        family_path, family_pin = r.terminal_role_predecessor(family)
        self.assertEqual((family_path.name,family_pin),('native-site.predecessor-family-v1.py',pin))
        self.assertIsNone(r.terminal_role_predecessor(b'def _owner():\n    return None\n'))
        with self.assertRaises(ValueError):
            r.terminal_role_predecessor(raw.replace(path.name.encode(),b'other.py'))
