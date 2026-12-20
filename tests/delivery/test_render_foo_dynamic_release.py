import hashlib
import ast
import sys
from types import ModuleType
from unittest.mock import patch
from dataclasses import dataclass, replace
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('dynamic_release', ROOT / 'tools/delivery/render_foo_dynamic_release.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class DynamicReleaseTests(unittest.TestCase):
    def inputs(self):
        site = b'def install_assessment():\n    pass\n'
        before = b'x = 1\n'
        pin = M.digest(before)
        launch = ("def launch():\n"
                  '    _assessment_options = {"composition": _RemoteComposition}\n'
                  "    configure(runner, orchestrator, publication, **_launch_options, assess_only=True, **_author_options,)\n"
                  f"    _mixed_site = _module_bytes('ordinary_assessment_site.assess-author-v8.py', '{M.digest(site)}')\n"
                  "    _dedicated_binding, _assess_inputs = _dedicated[\"build_assessor\"](\n"
                  "        _RemoteComposition.managed_codex, _lineage[\"existing_lineage\"](), max_turn_seconds=60)\n"
                  f"    for _Name, _Pin in ((\"launcher\", '{pin}'),):\n        pass\n"
                  f"    if (arbitrary != \"{pin}\"):\n        pass\n").encode()
        select = json.dumps({'schema': 'uif.stokowski-commissioned-normal/1', 'unit': 'stokowski-foo.service',
                            'mode': 'normal', 'stage': '/opt/uif-stokowski/current',
                            'launcher_sha256': M.digest(launch), 'protected': 'unchanged'}).encode()
        return launch, select, site, before

    def render(self, *, scope=None):
        launch, select, site, before = self.inputs()
        return M.render(launch, select, site, site + b'# successor\n',
                        site_name='ordinary_assessment_site.optional-v9.py', stock_scope=scope,
                        modules={'stokowski_cloudflare/launcher.py': (before, b'x = 2\n')})

    def test_paired_pins_and_rollback_preserve_protected_values(self):
        out = self.render()
        selected = json.loads(out['forward/selection.json'])
        self.assertEqual(selected['launcher_sha256'], M.digest(out['forward/launch.py']))
        self.assertEqual(selected['protected'], 'unchanged')
        self.assertEqual(out['rollback/launch.py'], self.inputs()[0])
        self.assertEqual(out['rollback/selection.json'], self.inputs()[1])
        self.assertNotIn(b'_lineage["existing_lineage"]()', out['forward/launch.py'])
        self.assertIn(b'stock_project_scope_unavailable', out['forward/launch.py'])
        manifest = json.loads(out['manifest.json'])
        self.assertFalse(manifest['installed'])
        self.assertFalse(manifest['state_effects'])
        self.assertEqual(len(manifest['effects']), 4)

    def test_independent_scope_retains_installed_stock_helper_validation(self):
        out = self.render(scope={'workspace_id': 'workspace', 'project_id': 'project', 'repository': 'maldous/uif'})
        self.assertIn(b'SimpleNamespace', out['forward/launch.py'])
        self.assertIn(b'"project_scope":', out['forward/launch.py'])
        self.assertIn(b'_dedicated["build_assessor"]', out['forward/launch.py'])
        self.assertNotIn(b'_lineage["existing_lineage"]()', out['forward/launch.py'])
        # Execute the actual selected stock call with a capturing enrolled helper.
        # No OpenRouter lineage symbol exists in this namespace.
        tree = ast.parse(out['forward/launch.py'])
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Subscript) and isinstance(n.func.value, ast.Name)
                 and n.func.value.id == '_dedicated']
        captured = []
        from types import SimpleNamespace
        namespace = {'_RemoteComposition': SimpleNamespace(managed_codex=object()),
                     '_dedicated': {'build_assessor': lambda binding, scope, **kw: captured.append(scope)}}
        eval(compile(ast.Expression(calls[0]), '<detached selected stock call>', 'eval'), namespace)
        self.assertEqual(vars(captured[0]), {'workspace_id':'workspace', 'project_id':'project', 'repository':'maldous/uif'})

    def test_one_slot_uif_cap_preserves_other_workflow_and_requires_matching_pin(self):
        workflow=b'{\n  "agent": {"max_concurrent_agents": 64},\n  "projects": [\n    {\n      "name": "UIF",\n      "paused": false\n    },\n    {"name":"Other","paused":true}\n  ]\n}\n'
        changed=M.render_uif_cap(workflow)
        document=json.loads(changed)
        self.assertEqual(document['projects'][0]['max_concurrent'],1)
        self.assertEqual(document['agent']['max_concurrent_agents'],64)
        self.assertTrue(document['projects'][1]['paused'])
        launcher=("if _CHash.sha256(_CRaw(Path('/opt/uif-stokowski/current/workflow/workflow.yaml'), 4*1024*1024)).hexdigest() != '"
                  +M.digest(workflow)+"':\n    raise SystemExit(78)\n").encode()
        updated=M.bind_workflow_pin(launcher,workflow,changed,'/opt/uif-stokowski/current/workflow/workflow.yaml')
        self.assertIn(M.digest(changed).encode(),updated)
        with self.assertRaises(ValueError):M.bind_workflow_pin(launcher,workflow+b' ',changed,'/opt/uif-stokowski/current/workflow/workflow.yaml')
        with self.assertRaises(ValueError):M.render_uif_cap(changed.replace(b'"max_concurrent": 1',b'"max_concurrent": 2'))

    def optional_inputs(self):
        old_module=b'# installed mixed module\n'
        optional=("# Rendered optional-provider successor; predecessor sha256: "+'1'*64+"\n"
                  "def install_assessment(*, author_runtime=None, native_stage_policies=None, project_scope=None):\n"
                  "    from uif import stokowski_mixed_routing as _mixed\n"
                  f"    if _hash.sha256(Path(_mixed.__file__).read_bytes()).hexdigest() != '{M.digest(old_module)}':\n"
                  "        raise ValueError('package pin')\n").encode()
        launch,selection,old_site,_=self.inputs()
        launch=launch.replace(M.digest(old_site).encode(),M.digest(optional).encode())
        selected=json.loads(selection);selected['launcher_sha256']=M.digest(launch)
        first=M.render(launch,json.dumps(selected).encode(),optional,optional,
                       site_name='ordinary_assessment_site.optional-v9.py',
                       stock_scope={'workspace_id':'workspace','project_id':'project','repository':'maldous/uif'})
        return first,old_module

    def test_optional_selected_preimage_to_normal_preserves_pairing_and_exact_rollback(self):
        installed,old_module=self.optional_inputs()
        prior_site=installed['forward/assess/ordinary_assessment_site.optional-v9.py']
        prior_launch=installed['forward/launch.py'];prior_selection=installed['forward/selection.json']
        successor=M.preserve_selected_site(prior_site,M.digest(prior_site),{})
        self.assertEqual(successor,prior_site)
        normal=M.render(prior_launch,prior_selection,prior_site,successor,
                        site_name='ordinary_assessment_site.normal-v10.py',preconfigured=True,normal_with_assess=True)
        self.assertEqual(normal['rollback/launch.py'],prior_launch)
        self.assertEqual(normal['rollback/selection.json'],prior_selection)
        self.assertEqual(normal['rollback/selected-assess-predecessor.py'],prior_site)
        self.assertEqual(normal['forward/assess/ordinary_assessment_site.normal-v10.py'],prior_site)
        self.assertEqual(M.selected_scopes(normal['forward/launch.py']),M.selected_scopes(prior_launch))
        self.assertIn(b'assess_only=False, allow_assess_admission=True',normal['forward/launch.py'])
        self.assertEqual(json.loads(normal['forward/selection.json'])['launcher_sha256'],M.digest(normal['forward/launch.py']))
        manifest=json.loads(normal['manifest.json'])
        self.assertFalse(manifest['full_delivery_ready'])
        self.assertTrue(manifest['preconfigured_selected_site'])
        self.assertIn('independent-delivery-owner-package',manifest['missing_legitimate_owners'])
        with self.assertRaises(ValueError):
            M.render(prior_launch+b'\n',prior_selection,prior_site,successor,
                     site_name='ordinary_assessment_site.normal-v10.py',preconfigured=True,normal_with_assess=True)

    def test_optional_pin_rebind_requires_exact_installed_module_and_preserves_owners(self):
        installed,old_module=self.optional_inputs()
        site=installed['forward/assess/ordinary_assessment_site.optional-v9.py']
        after=b'# approved successor mixed module\n'
        out=M.preserve_selected_site(site,M.digest(site),{'stokowski_mixed_routing.py':(old_module,after)})
        self.assertEqual(out,site.replace(M.digest(old_module).encode(),M.digest(after).encode()))
        for wrong in (b'# other installed source\n',None):
            with self.assertRaises(ValueError):
                M.preserve_selected_site(site,M.digest(site),{'stokowski_mixed_routing.py':(wrong,after)})
        with self.assertRaises(ValueError):M.preserve_selected_site(site+b'\n',M.digest(site),{})

    def test_project_identity_survives_missing_stock_callback_scope(self):
        launch,select,site,_=self.inputs()
        projection={'workspace_id':'workspace','project_id':'project','repository':'maldous/uif'}
        out=M.render(launch,select,site,site,site_name='ordinary_assessment_site.optional-v9.py',project_scope=projection)
        self.assertIn(b'"project_scope":',out['forward/launch.py'])
        self.assertIn(b'stock_project_scope_unavailable',out['forward/launch.py'])
        with self.assertRaises(ValueError):
            M.render(launch,select,site,site,site_name='ordinary_assessment_site.optional-v9.py',
                     project_scope=projection,stock_scope=dict(projection,workspace_id='different'))

    def test_selected_delivery_factory_is_pinned_typed_and_joined_before_bind(self):
        _,_,_,_=self.inputs()
        site=b"""def install_assessment(*, composition, orchestrator, publication, author_runtime=None):
    release = Release()
    if author_runtime is None:
        capture(release)
"""
        launch=self.inputs()[0].replace(M.digest(self.inputs()[2]).encode(),M.digest(site).encode())
        selection=json.loads(self.inputs()[1]);selection['launcher_sha256']=M.digest(launch)
        owner=b"""from uif.stokowski_foo_delivery_site import FooDeliveryPorts
def build_foo_delivery_ports(**kwargs):
    return FooDeliveryPorts()
"""
        out=M.render(launch,json.dumps(selection).encode(),site,site,
                     site_name='ordinary_assessment_site.optional-v9.py',delivery_owner_source=owner,
                     delivery_owner_sha256=M.digest(owner))
        actual=out['forward/assess/ordinary_assessment_site.optional-v9.py']
        self.assertEqual(M.selected_site(out['forward/launch.py'])[1],M.digest(actual))
        @dataclass
        class Release:
            delivery_ports:object=None
        class FooDeliveryPorts:pass
        module=ModuleType('uif.stokowski_foo_delivery_site');module.FooDeliveryPorts=FooDeliveryPorts
        captured=[];namespace={'Release':Release,'replace':replace,'capture':captured.append}
        with patch.dict(sys.modules,{'uif.stokowski_foo_delivery_site':module}):
            exec(compile(actual,'<rendered selected owner site>','exec'),namespace)
            namespace['install_assessment'](composition=object(),orchestrator=object(),publication=object())
        self.assertIs(type(captured[0].delivery_ports),FooDeliveryPorts)
        with self.assertRaises(ValueError):
            M.render(launch,json.dumps(selection).encode(),site,site,
                     site_name='ordinary_assessment_site.optional-v9.py',delivery_owner_source=owner,
                     delivery_owner_sha256='0'*64)

    def test_owner_stage_declarations_are_validated(self):
        declaration={'schema':'uif.native-stage-policies/1','states':{'design':{
            'role':'author','required_capabilities':['tools'],'legacy':False}}}
        self.assertEqual(M.stage_declarations(declaration)['design']['role'],'author')
        declaration['states']['design']['legacy']=True
        with self.assertRaises(ValueError): M.stage_declarations(declaration)
        declaration['states']['design']['legacy']=False
        declaration['states']['design']['required_capabilities']=['tools','tools']
        with self.assertRaises(ValueError): M.stage_declarations(declaration)

    def test_selected_normal_option_preserves_genuine_assess_admission(self):
        launch,select,site,_=self.inputs()
        out=M.render(launch,select,site,site,site_name='ordinary_assessment_site.optional-v9.py',normal_with_assess=True)
        self.assertIn(b'assess_only=False, allow_assess_admission=True',out['forward/launch.py'])
        self.assertTrue(json.loads(out['manifest.json'])['normal_with_assess'])

    def test_mismatched_preimage_and_unknown_protection_pin_refused(self):
        launch, select, site, before = self.inputs()
        with self.assertRaises(ValueError):
            M.render(launch + b'\n', select, site, site, site_name='ordinary_assessment_site.optional-v9.py')
        with self.assertRaises(ValueError):
            M.render(launch, select, site + b'\n', site, site_name='ordinary_assessment_site.optional-v9.py')
        with self.assertRaisesRegex(ValueError, 'Unresolved launcher protection'):
            M.render(launch, select, site, site, site_name='ordinary_assessment_site.optional-v9.py',
                     modules={'different.py': (before, b'x = 2\n')})

    def test_no_path_escape_or_invented_repository_scope(self):
        launch, select, site, before = self.inputs()
        for name in ('../bad.py', 'ordinary_assessment_site.assess-author-v8.py'):
            with self.assertRaises(ValueError):
                M.render(launch, select, site, site, site_name=name)
        with self.assertRaises(ValueError):
            self.render(scope={'workspace_id': 'w', 'project_id': 'p', 'repository': 'other/repo'})
