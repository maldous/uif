// Run against the isolated Vite preview with Playwright on NODE_PATH.
// Usage: node tests/history-gaps.cjs http://127.0.0.1:4173
const assert = require("node:assert/strict")
const { chromium } = require("playwright")

const origin = new URL(process.argv[2])
assert.equal(origin.hostname, "127.0.0.1")

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.UIF_TEST_CHROMIUM })
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
    const gaps = Array.from({ length: 213 }, (_, index) => {
      const seq = 213 - index
      return {
        seq,
        first: seq * 2,
        last: seq * 2 + 1,
        kind: "fixture_marker",
        classification: ["intentionally_excluded", "missing", "unknown"][index % 3],
      }
    })
    const cursors = []
    let response = "paged"
    let failNext = true
    await page.route("**/api/v1/**", route => {
      const endpoint = new URL(route.request().url()).pathname.split("/").pop()
      if (endpoint === "session") return route.fulfill({ json: { actor: "Fixture operator", role: "operator", csrf: "fixture" } })
      if (endpoint !== "get_history") return route.fulfill({ json: { items: [] } })

      const { before_gap } = route.request().postDataJSON()
      if (response === "legacy") return route.fulfill({ json: { gaps: gaps.slice(0, 100) } })
      if (response === "incomplete" && before_gap === 114) {
        return route.fulfill({ json: { gaps: [], gap_total: 100, next_before_gap: null } })
      }
      cursors.push(before_gap)
      if (before_gap === 114 && failNext) {
        failNext = false
        return route.fulfill({ status: 503, json: { detail: "Fixture page unavailable" } })
      }
      const eligible = gaps.filter(gap => before_gap === undefined || gap.seq < before_gap)
      const batch = eligible.slice(0, 100)
      const next = eligible.length > batch.length ? batch.at(-1).seq : null
      return route.fulfill({ json: { gaps: batch, gap_total: 213, next_before_gap: next } })
    })

    async function openGaps() {
      await page.goto(new URL("/#history", origin).href)
      await page.getByText("Recorded gaps", { exact: true }).click()
    }

    const section = page.locator("details").filter({ has: page.getByText("Recorded gaps", { exact: true }) })
    const load = section.getByRole("button", { name: "Load older gap markers" })
    const records = section.locator("tbody tr")

    await openGaps()
    await section.getByText("Showing 100 of 213 recorded gap markers. Older markers are available.").waitFor()
    assert.equal(await records.count(), 100)
    for (const text of ["Intentionally excluded", "Missing", "Unknown"]) {
      await section.getByRole("cell", { name: text, exact: true }).first().waitFor()
    }
    await load.press("Enter")
    await section.getByRole("alert").filter({ hasText: "Fixture page unavailable" }).waitFor()
    assert.equal(await records.count(), 100)
    await load.click()
    await section.getByText("Showing 200 of 213 recorded gap markers. Older markers are available.").waitFor()
    await load.click()
    await section.getByText("Showing all 213 recorded gap markers.").waitFor()
    assert.equal(await records.count(), 213)
    assert.deepEqual(await records.locator("td:first-child").allTextContents(), gaps.map(gap => String(gap.seq)))
    assert.equal(await load.count(), 0)
    assert.deepEqual(cursors, [undefined, 114, 114, 14])
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))

    response = "legacy"
    await page.reload()
    await page.getByText("Recorded gaps", { exact: true }).click()
    await section.getByText("Showing 100 gap markers. The total is unavailable.").waitFor()
    assert.equal(await load.count(), 0)

    response = "incomplete"
    await page.reload()
    await page.getByText("Recorded gaps", { exact: true }).click()
    await load.click()
    await section.getByText("Showing 100 of 213 recorded gap markers. The remaining markers are unavailable.").waitFor()
    assert.equal(await load.count(), 0)
  } finally {
    await browser.close()
  }
}

main().catch(error => {
  console.error(error)
  process.exitCode = 1
})
