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

    def test_normal_release_selects_exact_distinct_author_artifact(self):
        first, _ = self.optional_inputs()
        assess = first['forward/assess/ordinary_assessment_site.optional-v9.py']
        before = b"def build_author_ports():\n    return 'original'\n"
        after = b"def build_author_ports():\n    return 'normal'\n"
        previous = 'ordinary_author_runtime_site.original.py'
        following = 'ordinary_author_runtime_site.normal.py'
        launcher = first['forward/launch.py'] + (
            f"def author():\n    _author_site_pin = {M.digest(before)!r}\n"
            f"    _author_site = _module_bytes({previous!r}, _author_site_pin)\n").encode()
        selected = json.loads(first['forward/selection.json'])
        selected['launcher_sha256'] = M.digest(launcher)
        artifacts = dict(predecessor=previous, predecessor_bytes=before,
                         successor=following, successor_bytes=after)
        args = dict(site_name='ordinary_assessment_site.normal-v10.py', preconfigured=True,
                    normal_with_assess=True, author_site=artifacts)
        result = M.render(launcher, json.dumps(selected).encode(), assess, assess, **args)
        self.assertIn(f"_author_site_pin = {M.digest(after)!r}".encode(), result['forward/launch.py'])
        self.assertNotIn(previous.encode(), result['forward/launch.py'])
        self.assertEqual(result['forward/author/'+following], after)
        self.assertEqual(result['rollback/selected-author-predecessor.py'], before)
        self.assertEqual(result['rollback/launch.py'], launcher)
        self.assertFalse(json.loads(result['manifest.json'])['full_delivery_ready'])
        artifacts['predecessor_bytes'] = b'# changed original'
        with self.assertRaisesRegex(ValueError, 'recorded predecessor'):
            M.render(launcher, json.dumps(selected).encode(), assess, assess, **args)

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

    def test_already_normal_selected_launcher_retains_scope_and_exact_rollback(self):
        first, _ = self.optional_inputs()
        old_site = first['forward/assess/ordinary_assessment_site.optional-v9.py']
        old_launch = first['forward/launch.py']
        selected = json.loads(first['forward/selection.json'])
        normal = dict(site_name='ordinary_assessment_site.normal-v10.py',
                      preconfigured=True, normal_with_assess=True)
        new = M.render(old_launch, first['forward/selection.json'], old_site, old_site, **normal)
        launcher = new['forward/launch.py'] + b"\n    _CanaryScope(owner, tracker)\n"
        selected['launcher_sha256'] = M.digest(launcher)
        old_selection = json.dumps(selected).encode()
        rendered = M.render(launcher, old_selection, old_site, old_site,
                            **{**normal, 'site_name': 'ordinary_assessment_site.next.py'})
        self.assertIn(b'_CanaryScope(owner, tracker)', rendered['forward/launch.py'])
        self.assertFalse(json.loads(rendered['manifest.json'])['full_delivery_ready'])
        self.assertEqual(launcher, rendered['rollback/launch.py'])
        self.assertEqual(old_selection, rendered['rollback/selection.json'])
        conflicting = launcher + b"\n# **_launch_options, assess_only=True, **_author_options,\n"
        selected['launcher_sha256'] = M.digest(conflicting)
        with self.assertRaisesRegex(ValueError, 'unknown or ambiguous'):
            M.render(conflicting, json.dumps(selected).encode(), old_site, old_site,
                     **{**normal, 'site_name': 'ordinary_assessment_site.next.py'})

    def test_normal_intake_replaces_only_known_outer_canary_scope(self):
        issue = '00000000-0000-4000-8000-000000000042'
        path = '/opt/uif-stokowski/selected/venv/uif/stokowski_native_intake_scope.py'
        launcher = f"""def launch():
    configure(runner, orchestrator, publication, ordinary_owner_admission=admit)
    with selected_native_role():
        restore_retained_startup()
        import stokowski.linear as _CanaryLinear
        _scope_path = Path({path!r})
        if _CHash.sha256(_CRaw(_scope_path, 131072)).hexdigest() != {'a'*64!r}:
            raise ValueError("Canary Native stage-scope module differs")
        from uif.stokowski_native_intake_scope import install_native_intake_scope as _CanaryScope
        _CanaryScope(orchestrator, _CanaryLinear, project="UIF", issues=({issue!r},))
        run_core()
"""
        options = dict(project='UIF', ready_aliases=('Ready',), selection_module_sha256='b'*64)
        output = M.replace_selected_canary_filter(launcher, **options)
        self.assertNotIn(issue, output)
        self.assertNotIn('_CanaryScope', output)
        self.assertIn('restore_retained_startup()', output)
        self.assertIn('run_core()', output)
        self.assertIn('preserve_foo_startup_custody(', output)
        self.assertIn("fresh_issue_selection=FooFreshIssueSelection('UIF', ('Ready',))", output)
        with self.assertRaisesRegex(ValueError, 'known selected canary'):
            M.replace_selected_canary_filter(
                launcher.replace("raise ValueError(", "log_unexpected_effect("), **options)

    def test_normal_publication_replaces_the_selected_legacy_mount_guard(self):
        source = (
            'def launch():\n'
            '    def _require_normal_canary_mounts():\n'
            '        from example import ProtectedNativeTerminalPort\n'
            '        return getattr(runtime, "_roster_mounted"), "normal_delivery_ready", "_uif_canary_delivery_mount"\n'
            '    _require_normal_canary_mounts()\n'
            '    print("UIF normal canary required Author and delivery hooks registered; provider admission still uses live observations", flush=True)\n'
            '    run_core()\n'
        )
        output = M.replace_selected_delivery_mount_guard(source)
        compile(output, '<normal guard>', 'exec')
        self.assertNotIn('_uif_canary_delivery_mount', output)
        self.assertNotIn('ProtectedNativeTerminalPort', output)
        self.assertIn('_normal_launcher.verify_startup_hooks(_RemoteComposition)', output)
        self.assertIn('    run_core()', output)
        with self.assertRaisesRegex(ValueError, 'Unknown selected delivery mount guard'):
            M.replace_selected_delivery_mount_guard(source.replace('ProtectedNativeTerminalPort', 'OtherPort'))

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

    def test_shared_openrouter_reference_reuses_lineage_and_keeps_worker_pin(self):
        installed, _ = self.optional_inputs()
        before_site = installed['forward/assess/ordinary_assessment_site.optional-v9.py']
        before_site += (
            b'    authority=OrdinaryAssessmentAuthority.from_protected_inputs(\n'
            b'        review_config=json.loads(Path("/etc/uif-stokowski/ordinary-openrouter-review.json").read_bytes()),\n'
            + b'        review_config_sha256="' + b'2' * 64 + b'",\n'
            + b'        worker_runtime_sha256="' + b'3' * 64 + b'",\n'
            + b'    )\n'
        )
        initial_site = installed['forward/assess/ordinary_assessment_site.optional-v9.py']
        launch = installed['forward/launch.py'].replace(M.digest(initial_site).encode(), M.digest(before_site).encode())
        launch = launch.replace(b'def launch():\n', b'def launch():\n    if True:\n'
                                b'        _enrolled = _site["install_assessment"](\n'
                                b'            **_assessment_options)\n')
        selection = json.loads(installed['forward/selection.json'])
        selection['launcher_sha256'] = M.digest(launch)
        selection = json.dumps(selection).encode()
        output = M.render(launch, selection, before_site, before_site,
                          site_name='ordinary_assessment_site.shared-owner.py',
                          preconfigured=True, shared_openrouter_review_owner=True)
        after = output['forward/assess/ordinary_assessment_site.shared-owner.py']
        self.assertIn(b'_read_shared_review_owner(review_owner[0])', after)
        self.assertIn(b'review_config_sha256=review_owner[1]', after)
        self.assertIn(b'worker_runtime_sha256="' + b'3' * 64 + b'"', after)
        self.assertNotIn(b'2' * 64, after)
        self.assertIn(b'_lineage["REVIEW_CONFIG"], _lineage["REVIEW_CONFIG_DIGEST"]',
                      output['forward/launch.py'])
        self.assertIn(M.digest(after).encode(), output['forward/launch.py'])
        self.assertEqual(json.loads(output['forward/selection.json'])['launcher_sha256'],
                         M.digest(output['forward/launch.py']))
        self.assertEqual(output['rollback/selected-assess-predecessor.py'], before_site)
        self.assertEqual(output['rollback/launch.py'], launch)
        manifest = json.loads(output['manifest.json'])
        self.assertTrue(manifest['shared_openrouter_review_owner'])
        self.assertFalse(manifest['installed'])
        self.assertFalse(manifest['state_effects'])
        with self.assertRaisesRegex(ValueError, 'descriptor reference'):
            M.render(launch, selection, before_site, before_site.replace(b'/etc/uif-stokowski', b'/other'),
                     site_name='ordinary_assessment_site.shared-owner.py',
                     preconfigured=True, shared_openrouter_review_owner=True)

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

    def test_replace_selected_owner_without_executing_incumbent(self):
        first, _ = self.optional_inputs()
        old_site = first['forward/assess/ordinary_assessment_site.optional-v9.py']
        old_site += (M._delivery_owner_loader(b'raise AssertionError("incumbent ran")') +
                     "    if author_runtime is None:\n        capture(release)\n").encode()
        old_launch = first['forward/launch.py'].replace(
            M.selected_site(first['forward/launch.py'])[1].encode(), M.digest(old_site).encode())
        record = json.loads(first['forward/selection.json'])
        record['launcher_sha256'] = M.digest(old_launch)
        owner = b'def build_foo_delivery_ports(**kwargs): return None\n'
        out = M.render(old_launch, json.dumps(record).encode(), old_site, old_site,
                       site_name='ordinary_assessment_site.normal-v10.py', preconfigured=True,
                       normal_with_assess=True, delivery_owner_source=owner,
                       delivery_owner_sha256=M.digest(owner))
        site = out['forward/assess/ordinary_assessment_site.normal-v10.py']
        self.assertEqual(site.count(b'_delivery_source = '), 1)
        self.assertNotIn(b'incumbent ran', site)
        self.assertEqual(M.digest(site), M.selected_site(out['forward/launch.py'])[1])
        self.assertEqual(old_site, out['rollback/selected-assess-predecessor.py'])
        with self.assertRaises(ValueError):
            M.bind_delivery_owner(old_site.replace(b'Enrolled delivery owner source pin changed',
                                                   b'unrecognized loader'), owner)

    def test_normal_render_preserves_native_role_manifest_and_retains_exact_site(self):
        first, _ = self.optional_inputs()
        site = first['forward/assess/ordinary_assessment_site.optional-v9.py']
        old_site = b'def get_inputs(): return {"historical": True}\n'
        new_site = b'def get_inputs(): return {"normal": True}\n'
        prev, succ = '/protected/prior.py', '/protected/successor.py'
        settings = {'manifest':'/protected/manifest.json', 'manifest_sha256':'e'*64,
                    'site':prev, 'site_sha256':M.digest(old_site), 'recovery_interval':30}
        launcher = first['forward/launch.py'] + (
            "    retained_startup()\n"
            f"    with serve_selected_native_role(composition=composition, **{settings!r}):\n"
            "        pass\n").encode()
        selection = json.loads(first['forward/selection.json'])
        selection['launcher_sha256'] = M.digest(launcher)
        next_native = dict(predecessor=prev, predecessor_bytes=old_site,
                           successor=succ, successor_bytes=new_site)
        args = dict(site_name='ordinary_assessment_site.normal-v10.py',
                    preconfigured=True, normal_with_assess=True, native_site=next_native)
        out = M.render(launcher, json.dumps(selection).encode(), site, site, **args)
        final = out['forward/launch.py']
        self.assertIn(repr(settings | {'site':succ,'site_sha256':M.digest(new_site)}).encode(), final)
        self.assertIn(b'retained_startup()', final)
        self.assertEqual(out['rollback/launch.py'], launcher)
        self.assertEqual(out['rollback/selected-native-predecessor.py'], old_site)
        self.assertEqual(out['forward/native/selected-site.py'], new_site)
        self.assertFalse(json.loads(out['manifest.json'])['full_delivery_ready'])
        with self.assertRaisesRegex(ValueError, 'recorded predecessor'):
            M.render(launcher, json.dumps(selection).encode(), site, site,
                     **(args | {'native_site': next_native | {'predecessor_bytes': b'different'}}))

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
