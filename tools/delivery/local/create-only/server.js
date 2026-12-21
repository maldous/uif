import { lstatSync } from "node:fs"
import { resolve } from "node:path"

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
      if (event.tool !== "write") return
      const path = resolve("/work", event.input.path)
      if (creating.has(path) || lstatSync(path, { throwIfNoEntry: false }))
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
