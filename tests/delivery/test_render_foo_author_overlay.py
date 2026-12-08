import hashlib
import importlib.util
import json
from pathlib import Path
import unittest


HERE = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("render_author_overlay", HERE / "tools/delivery/render_foo_author_overlay.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class AuthorOverlayTests(unittest.TestCase):
    site = b'''def install_assessment(*, derive, lineage, discovery, orchestrator, publication,
                       managed_codex=None, stock_assessment_inputs=None, composition=None):
    bind_mixed_routing(release)(orchestrator,publication)
'''
    source = b'''def launch():
    configure(runner, orchestrator, publication, **_launch_options, assess_only=True,
              ordinary_owner_admission=_ordinary_admit)
    _maint = Path("/opt/uif-stokowski/uif1359-local-maintenance-7d054c2")
    def _module_bytes(name, digest):
        member = _maint / name
        raw = _CRaw(member, 131072)
        if _CHash.sha256(raw).hexdigest() != digest:
            raise ValueError("Ordinary assessment helper pin changed")
        ns = {"__name__": "_uif_production_assessment_site", "__file__": str(member)}
        exec(compile(raw, str(member), "exec"), ns)
        return ns
    try:
        _mixed_site = _module_bytes('ordinary_assessment_site.openai-capped-v3.py', 'SITE-PIN')
        _assessment_options = {"composition": _RemoteComposition}
    except OSError:
        raise
    async def start(owner):
        try:
            return await _native_owner_start(owner)
        finally:
            pass
'''

    def inputs(self):
        source = self.source.replace(b"SITE-PIN", hashlib.sha256(self.site).hexdigest().encode())
        selection = {"schema": "uif.stokowski-commissioned-normal/1", "mode": "normal",
                     "unit": "stokowski-foo.service", "launcher_sha256": hashlib.sha256(source).hexdigest()}
        return source, self.site, json.dumps(selection).encode()

    def test_unarmed_and_explicitly_armed_emit_exact_consistent_pins(self):
        for pins in ({}, {"author_site_sha256": "a" * 64, "author_bridge_sha256": "b" * 64}):
            with self.subTest(pins=pins):
                out = MODULE.render(*self.inputs(), **pins)
                selected = json.loads(out["selection.json"])
                site = out[MODULE._SITE]
                launch = out["launch.py"]
                self.assertEqual(selected["launcher_sha256"], hashlib.sha256(launch).hexdigest())
                self.assertIn(hashlib.sha256(site).hexdigest().encode(), launch)
                self.assertIn(b"assess_only=True, **_author_options", launch)
                self.assertIn(b"if author_runtime is None:", site)
                self.assertIn(b"preserve_assess=True", site)
                self.assertIn(b"_author_runtime.owner_running(owner)", launch)
                if pins:
                    self.assertIn(b"_author_site_pin = '" + b"a" * 64 + b"'", launch)
                    self.assertIn(b"build_author_ports", launch)
                else:
                    self.assertIn(b"_author_site_pin = None", launch)
                self.assertNotIn(b"systemctl", launch)
                self.assertNotIn(b"subprocess", site)

    def test_wrong_selected_original_and_half_pinned_owner_refused(self):
        with self.assertRaises(ValueError):
            MODULE.render(*self.inputs(), author_site_sha256="a" * 64)
        launch, site, selection = self.inputs()
        with self.assertRaises(ValueError):
            MODULE.render(launch + b"\n", site, selection)

    def test_arm_existing_pins_only_exact_unarmed_overlay(self):
        parked = MODULE.render(*self.inputs())
        inputs = (parked["launch.py"], parked[MODULE._SITE], parked["selection.json"])
        pins = dict(author_site_sha256="a"*64, author_bridge_sha256="b"*64)
        active = MODULE.arm_existing(*inputs, **pins)
        self.assertEqual(active[MODULE._SITE], parked[MODULE._SITE])
        self.assertEqual(active["launch.py"], MODULE.render(*self.inputs(), **pins)["launch.py"])
        self.assertEqual(json.loads(active["selection.json"])["launcher_sha256"],
                         hashlib.sha256(active["launch.py"]).hexdigest())
        with self.assertRaises(ValueError):
            MODULE.arm_existing(inputs[0], inputs[1]+b"\n", inputs[2], **pins)
        with self.assertRaises(ValueError):
            MODULE.arm_existing(active["launch.py"], active[MODULE._SITE],
                                active["selection.json"], **pins)
