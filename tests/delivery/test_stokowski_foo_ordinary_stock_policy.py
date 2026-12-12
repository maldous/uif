from dataclasses import replace
import os
from pathlib import Path
import unittest
from unittest.mock import Mock

import test_stokowski_stock_author_grant as fixtures
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_ordinary_stock_policy import OrdinaryStockHost, bind_foo_ordinary_stock_policy
from uif.stokowski_native_author_receipt import AuthorFileState, PreparedAuthorWorkspace
from uif.stokowski_stock_thread_tools import StockThreadToolPolicy


class OrdinaryStockPolicy(unittest.IsolatedAsyncioTestCase):
    async def test_ordinary_issue_uses_exact_grant_and_refuses_rotated_writer(self):
        fx=fixtures.TestStockAuthorGrant()
        fx.addCleanup=self.addCleanup
        fx.setUp()
        fx.workspace.chmod(0o700)
        cfg=OrdinaryStockHost('uif1359-example',os.getuid() or 1000,os.getgid() or 1000,
            'a'*64,'b'*64,fx.workspace.parent,Path('/policy/config.toml'),Path('/profile'),
            Path('/usr/bin/codex'),Path('/run/stock/app.sock'))
        if os.getuid()==0:
            self.skipTest('ordinary writer fixture requires a non-root UID')
        a=ControlProcessIdentity(os.getpid(),'1'*32)
        host=Mock(return_value=a)
        check=bind_foo_ordinary_stock_policy(config=cfg,route=fx.route,read_author_grant=fx.reader,
                                            thread_tool_policy=StockThreadToolPolicy(frozenset()),observe_host=host)
        w=PreparedAuthorWorkspace(fx.workspace,fx.authority.workspace_directory,fx.stage,fx.turn,
            fx.route,fx.authority.source_base_commit,(AuthorFileState('docs/owned.md',None,None,None),),
            1024,True,True)
        self.assertTrue(await check(w,a.pid))
        self.assertEqual(fx.reader.await_count,2)
        fx.reader.return_value=replace(fx.grant,authority=replace(fx.authority,approved_paths=('docs/other.md',)))
        self.assertFalse(await check(w,a.pid))
        fx.reader.return_value=fx.grant
        host.side_effect=[a,replace(a,invocation='2'*32)]
        self.assertFalse(await check(w,a.pid))
