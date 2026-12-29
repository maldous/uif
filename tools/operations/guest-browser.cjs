// Only for the standalone unsigned guest replay in a disposable local build.
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");

(async () => {
  const [origin, output] = process.argv.slice(2);
  assert.match(origin, /^http:\/\/127[.]0[.]0[.]1:[1-9][0-9]{0,4}$/);
  require("node:fs").mkdirSync(output, { recursive: true, mode: 0o700 });
  const browser = await chromium.launch({ executablePath: process.env.UIF_TEST_CHROMIUM });
  try {
    for (const [width, height, colorScheme, locale] of [
      [1440, 980, "light", "en-AU"], [1440, 980, "dark", "en-AU"],
      [390, 844, "light", "en-AU"], [390, 844, "dark", "en-AU"],
      [390, 844, "dark", "ar-XB"], [320, 760, "light", "ar-XB"],
      [320, 760, "light", "en-XA"], [800, 1024, "light", "en-XA"],
    ]) {
      const context = await browser.newContext({ viewport: { width, height }, colorScheme,
        hasTouch: width < 500, reducedMotion: "reduce", serviceWorkers: "block" });
      const requests = [];
      const errors = [];
      await context.route("**/*", route => {
        const url = new URL(route.request().url());
        return url.origin === origin && /^\/(?:assets\/[a-zA-Z0-9_.-]+)?$/.test(url.pathname)
          ? route.continue() : route.abort();
      });
      const page = await context.newPage();
      page.on("request", request => requests.push(request.url()));
      page.on("pageerror", error => errors.push(error.message));
      await page.goto(origin + (locale === "en-AU" ? "/" : "/?locale=" + locale));
      await page.locator(".pulse-tag").waitFor();
      assert.equal(await page.locator(".pulse-tag").innerText(), "REPLAY");
      assert.equal(await page.locator("html").getAttribute("lang"), locale);
      assert.equal(await page.locator("html").getAttribute("dir"), locale === "ar-XB" ? "rtl" : "ltr");
      const scroll = () => page.evaluate(() => document.documentElement.scrollWidth);
      assert.equal(await scroll(), width);
      assert.equal(await page.locator("html").getAttribute("data-public-theme"), "system");
      const bg = () => page.locator("html").evaluate(el => getComputedStyle(el).backgroundColor);
      const initial = await bg();
      const steps = page.locator(".guest-lifecycle details");
      assert.equal(await steps.first().getAttribute("open"), "");
      const verified = steps.last().locator("summary");
      if (width < 500) await verified.tap();
      else {
        await verified.focus();
        await page.keyboard.press("Enter");
      }
      assert.equal(await steps.first().getAttribute("open"), null);
      assert.equal(await steps.last().getAttribute("open"), "");
      const settings = page.locator(".guest-preferences select");
      const explicitTheme = colorScheme === "light" ? "dark" : "light";
      await settings.first().selectOption(explicitTheme);
      assert.equal(await page.locator("html").getAttribute("data-public-theme"), explicitTheme);
      assert.notEqual(await bg(), initial);
      assert.equal(await steps.last().getAttribute("open"), "");
      await settings.first().selectOption("system");
      assert.equal(await bg(), initial);
      await page.reload();
      await page.locator(".pulse-tag").waitFor();
      assert.equal(await settings.first().inputValue(), "system");
      const screenshot = path.join(output, width + "-" + colorScheme + "-" + locale + ".png");
      await page.evaluate(() => document.fonts.ready);
      await page.screenshot({ path: screenshot, animations: "disabled", fullPage: true });
      const assistant = page.locator(".guest-assist");
      const ask = assistant.locator("summary");
      const explanation = assistant.locator("p");
      const beforeAsk = requests.length;
      assert.match(await ask.innerText(), /UIF/);
      assert.equal(await explanation.isVisible(), false);
      if (width < 500) await ask.tap();
      else {
        await ask.focus();
        await page.keyboard.press("Enter");
        assert.equal(await ask.evaluate(element => element === document.activeElement), true);
      }
      assert.equal(await explanation.isVisible(), true);
      assert.match(await explanation.innerText(), /UIF/);
      if (locale === "en-AU") {
        assert.equal(await ask.innerText(), "Ask UIF");
        assert.equal(await explanation.innerText(),
          "The UIF assistant is available only when you’re signed in to an account.");
      }
      assert.equal(await assistant.locator("a, form, input, textarea, select, [contenteditable], iframe").count(), 0);
      assert.equal(await scroll(), width);
      const assistantScreenshot = path.join(output, "ask-" + width + "-" + colorScheme + "-" + locale + ".png");
      await page.screenshot({ path: assistantScreenshot, animations: "disabled", fullPage: true });
      assert.equal(requests.length, beforeAsk);
      await page.locator(".guest-values summary").focus();
      await page.keyboard.press("Space");
      assert.equal(await page.locator(".guest-values tbody tr").count(), 14);
      await page.addScriptTag({ path: require.resolve("axe-core/axe.min.js") });
      const axe = await page.evaluate(() => window.axe.run());
      const violations = axe.violations.map(({id, nodes}) => ({id, nodes: nodes.map(({target}) => target)}));
      console.log(JSON.stringify({ width, colorScheme, locale, axe: violations, screenshot, assistantScreenshot }));
      assert.deepEqual(violations, []);
      if (locale !== "ar-XB") {
        await settings.last().selectOption("ar-XB");
        assert.equal(await page.locator("html").getAttribute("dir"), "rtl");
        assert.match(page.url(), /locale=ar-XB/);
        assert.equal(await scroll(), width);
        await settings.last().selectOption("en-AU");
        assert.equal(await page.locator("html").getAttribute("dir"), "ltr");
      }
      await ask.focus();
      await page.keyboard.press("Space");
      assert.equal(await explanation.isVisible(), false);
      assert.deepEqual(errors, []);
      assert(requests.every(value => {
        const url = new URL(value);
        return url.origin === origin && /^\/(?:assets\/[a-zA-Z0-9_.-]+)?$/.test(url.pathname);
      }));
      await context.close();
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
