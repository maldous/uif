import assert from "node:assert/strict"
import { mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import test from "node:test"
import plugin from "../../tools/delivery/local/create-only/server.js"

test("write cannot replace a document after a read, but edit and new files remain available", async t => {
  const dir = mkdtempSync(join(tmpdir(), "editor-"))
  t.after(() => rmSync(dir, { recursive: true }))
  const path = join(dir, "existing.md")
  writeFileSync(path, "keep this heading\nchange this line\n")
  const hooks = {}
  await plugin.setup({ tool: {
    transform: update => update({ update: (_, change) => change({}) }),
    hook: (event, handler) => { hooks[event] = handler },
  } })
  const before = hooks["execute.before"]
  await before({ tool: "read", input: { path } })
  await assert.rejects(before({ tool: "write", input: { path } }), /Use edit/)
  await before({ tool: "edit", input: { path } })
  const create = { id: "first", tool: "write", input: { path: join(dir, "new.md") } }
  await before(create)
  await assert.rejects(before({ ...create, id: "second" }), /Use edit/)
  await hooks["execute.after"](create)
  await before({ ...create, id: "retry" })
})
