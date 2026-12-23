import { lstatSync, realpathSync, readFileSync } from "node:fs"
import { dirname, resolve } from "node:path"

const ordinary = /^[A-Za-z0-9_-]+(?:[.][A-Za-z0-9_-]+)*(?:\/[A-Za-z0-9_-]+(?:[.][A-Za-z0-9_-]+)*)*$/
const placeholder = "UIF exact new source placeholder (replace with requested content)\n"
const reserved = new Set(["agents.md", "claude.md", "gemini.md", "workflow.md", "opencode.json",
  "opencode.jsonc", "credentials", "credentials.json", "id_rsa", "id_ed25519"])

// Root metadata is the trusted host's nonsecret, immutable allowed source
// directory list. The model cannot choose roots or access its native authority.
export function scopedToolPath(input, roots, work = "/work", fs = { lstatSync, realpathSync }, exact = []) {
  if (typeof input !== "string" || !Array.isArray(roots) || !Array.isArray(exact) ||
      (!roots.length && !exact.length) ||
      [...roots, ...exact].some(root => typeof root !== "string" || !ordinary.test(root)))
    throw new Error("Ordinary source scope unavailable")
  const relative = input.startsWith(work + "/") ? input.slice(work.length + 1) : input
  const leaf = relative.split("/").at(-1).toLowerCase()
  const suffix = leaf.slice(leaf.lastIndexOf("."))
  if (!ordinary.test(relative) || reserved.has(leaf) ||
      [".pem", ".key", ".p12", ".pfx", ".env"].includes(suffix) ||
      !exact.includes(relative) && !roots.some(root => relative.startsWith(root + "/")))
    throw new Error("Path outside ordinary source scope")
  const path = resolve(work, relative)
  const parent = dirname(path)
  const parentInfo = fs.lstatSync(parent, { throwIfNoEntry: false })
  if (!parentInfo || !parentInfo.isDirectory() || fs.realpathSync(parent) !== parent)
    throw new Error("New source must use an existing canonical directory")
  const existing = fs.lstatSync(path, { throwIfNoEntry: false })
  if (existing && (!existing.isFile() || existing.nlink !== 1 || fs.realpathSync(path) !== path))
    throw new Error("Source target is not a regular independent file")
  return path
}

// The exact host reservation is not a general overwrite permission. Its
// inode remains mounted on the one writable file, and only untouched reserved
// content permits the normal write tool once.
export function isExactReservedTarget(path, pending, work = "/work", fs = { lstatSync, realpathSync, readFileSync }) {
  const checked = scopedToolPath(path, [], work, fs, pending)
  const info = fs.lstatSync(checked, { throwIfNoEntry: false })
  return Boolean(info && fs.readFileSync(checked, "utf8") === placeholder)
}

export default {
  id: "uif.create-only",
  async setup(ctx) {
    await ctx.tool.transform(editor => {
      editor.update("write", tool => {
        tool.description = "Create a new file. For existing files use edit with a short unique match."
      })
    })
    const creating = new Map()
    await ctx.tool.hook("execute.before", async event => {
      const roots = process.env.UIF_CREATE_SCOPE_ROOTS
      const pending = JSON.parse(process.env.UIF_CREATE_SCOPE_EXACT_PENDING || "[]")
      if (event.tool !== "write" && !(roots && event.tool === "edit")) return
      const path = roots ? scopedToolPath(event.input.path, JSON.parse(roots)) : resolve("/work", event.input.path)
      if (event.tool !== "write") return
      const exists = lstatSync(path, { throwIfNoEntry: false })
      const reserved = pending.includes(path.slice("/work/".length)) &&
        isExactReservedTarget(event.input.path, pending)
      if (creating.has(path) || (exists && !reserved) || (pending.length && !roots && !reserved))
        throw new Error("Target already exists. Use edit with a short unique match.")
      creating.set(path, event.id)
    })
    await ctx.tool.hook("execute.after", async event => {
      if (event.tool !== "write") return
      const path = resolve("/work", event.input.path)
      if (creating.get(path) === event.id) creating.delete(path)
    })
  },
}
