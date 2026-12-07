from hashlib import sha256
import unittest
from unittest.mock import patch

from tools.delivery.compose_retained_rollback import render_rollback_launcher


class RetainedRollbackTest(unittest.IsolatedAsyncioTestCase):
    binder = b"""def bind_retained_startup(path, pin):
    if path != '/opt/uif-stokowski/review/startup.json' or pin != '1' * 64:
        raise ValueError('wrong pin')
    def apply(owner):
        owner.log.extend(['pause', 'restore'])
    return apply
"""

    def render(self, **kw):
        return render_rollback_launcher(**(dict(
            original_path="/opt/uif-stokowski/live/launcher.py", original_sha256="a" * 64,
            startup_path="/opt/uif-stokowski/review/startup.json", startup_sha256="1" * 64,
            binder=self.binder, binder_sha256=sha256(self.binder).hexdigest()) | kw))

    async def test_restores_holds_before_incumbent_start(self):
        ns = {"__name__": "detached"}
        exec(self.render(), ns)
        called = []
        class Owner:
            log = called
            async def start(self):
                self.log.append("old-start")
        install = ns["wrap_pause_polling"](lambda _owner: called.append("old-pause-hook"))
        with patch.dict("sys.modules"):
            install(Owner)
            await Owner().start()
        self.assertEqual(called, ["old-pause-hook", "pause", "restore", "old-start"])

    async def test_failed_restore_does_not_call_incumbent_start(self):
        ns = {"__name__": "detached"}
        exec(self.render(startup_sha256="2" * 64), ns)
        class Owner:
            async def start(self):
                raise AssertionError("old launcher called")
        with patch.dict("sys.modules"):
            with self.assertRaisesRegex(ValueError, "wrong pin"):
                ns["wrap_pause_polling"](lambda _: None)(Owner)
        self.assertNotEqual(Owner.start.__name__, "wrapper")

    def test_unpinned_source_or_traversal_not_renderable(self):
        with self.assertRaises(ValueError):
            self.render(binder_sha256="0" * 64)
        with self.assertRaises(ValueError):
            self.render(original_path="/opt/uif-stokowski/../other/launcher.py")
