const assert = require("node:assert/strict");
const { test } = require("node:test");
const { chromium } = require("playwright");

test("deployment and release evidence stay distinct across refreshes", async () => {
  const { preview } = await import("vite");
  const server = await preview({ preview: { host: "127.0.0.1", port: 0, open: false } });
  let browser;
  try {
    const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
    browser = await chromium.launch({ executablePath: process.env.UIF_TEST_CHROMIUM });
    const page = await browser.newPage({ serviceWorkers: "block" });
    page.setDefaultTimeout(5000);
    const errors = [];
    const requests = [];
    page.on("pageerror", error => errors.push(String(error)));
    const revision = "a".repeat(40);
    const empty = { state: "observed", repository: "fixture/project", revision, truncated: false, items: [] };
    const deployment = { id: 1, revision, environment: "fixture-zone", status: "success" };
    const releases = { state: "observed", truncated: false, items: [{ id: 2, revision, prerelease: true }] };
    let response = empty;
    await page.route("**/*", route => {
      const req = route.request();
      const url = new URL(req.url());
      if (url.origin !== origin) {
        errors.push(url.origin);
        return route.abort();
      }
      if (!url.pathname.startsWith("/api/v1/")) return route.continue();
      const tool = url.pathname.split("/").pop();
      if (tool === "session") return route.fulfill({ json: { actor: "Fixture", role: "operator", csrf: "fixture" } });
      if (tool !== "get_deployment_evidence") return route.fulfill({ json: { items: [] } });
      requests.push([req.method(), req.headers()["x-csrf-token"], req.postData()]);
      return response === null
        ? route.fulfill({ status: 503, json: { detail: "Fixture request error" } })
        : route.fulfill({ json: response });
    });

    await page.goto(`${origin}/#github`);
    const panel = page.locator("section.ops-panel").filter({
      has: page.getByRole("heading", { name: "Deployment evidence", exact: true }),
    });
    const refresh = panel.getByRole("button", { name: "Refresh" });
    const unknown = "Deployment evidence is unavailable";
    const releaseUnknown = "Release records are unavailable";
    const populated = { ...empty, items: [deployment], releases };
    const cases = [
      [empty, "GitHub returned no deployment records"],
      [{ ...empty, state: "unavailable" }, unknown],
      [{ ...empty, state: "invalidated", items: [deployment] }, "The revision changed", /fixture-zone/],
      [{ ...empty, truncated: true }, "Deployment records may be incomplete"],
      [{ ...empty, items: [null] }, unknown],
      [empty, "GitHub returned no deployment records"],
      [{ state: "observed", truncated: false, items: [] }, unknown, /GitHub returned no deployment records/],
      [null, "Fixture request error", /fixture-zone/],
      [populated, "fixture-zone", /Fixture request error/, /Prerelease/],
      [{ ...populated, items: [{ ...deployment, revision: "b".repeat(40) }] }, unknown, /fixture-zone|Prerelease/],
      [populated, "fixture-zone"],
      [{ ...populated, items: [{ ...deployment, status_id: Number.MAX_SAFE_INTEGER + 1 }] }, unknown, /fixture-zone/],
      [{ ...populated, releases: { state: "denied", items: [] } }, releaseUnknown, /Prerelease/, /fixture-zone/],
      [populated, "Prerelease"],
      [{ ...populated, releases: { ...releases, items: [{ id: 2, revision: "b".repeat(40) }] } }, releaseUnknown, /Prerelease/, /fixture-zone/],
      [populated, "Prerelease"],
      [{ ...populated, releases: { ...releases, items: [{ id: Number.MAX_SAFE_INTEGER + 1, revision }] } }, releaseUnknown, /Prerelease/, /fixture-zone/],
      [{ ...empty, releases: { ...releases, truncated: true, items: [] } }, "GitHub returned a partial set of release records"],
    ];
    for (const [index, [data, expected, absent, present]] of cases.entries()) {
      response = data;
      if (index !== 0) {
        const updated = page.waitForResponse(response => response.url().endsWith("/get_deployment_evidence"));
        await refresh.click();
        await updated;
      }
      await panel.getByText(expected, { exact: false }).waitFor();
      const panelText = await panel.innerText();
      assert.doesNotMatch(panelText, /No matching records/);
      if (absent) assert.doesNotMatch(panelText, absent);
      if (present) assert.match(panelText, present);
    }
    assert.deepEqual(errors, []);
    assert.equal(requests.length, cases.length);
    for (const request of requests) assert.deepEqual(request, ["POST", "fixture", "{}"]);
  } finally {
    await browser?.close();
    await server.close();
  }
});
