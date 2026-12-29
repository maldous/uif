# Operations interface design

The private Operations workbench and public showcase use independent Vite entry points and build directories. The private client uses the session and API contract in [Operations capability contract](contract.md). The public entry imports only the guest snapshot module and presentation assets; it must not import the private client or operational views. A missing or rejected guest snapshot falls back to labelled illustrative replay.

From `web/`, run `npm ci --ignore-scripts` then `npm run build`. The private artifact is `dist/`; the public artifact is `public-dist/`. Builds are source preparation, not deployment or evidence of live service readiness. `?demo=1` in the private workbench selects synthetic local data and makes no API requests; never treat that view as current operations.

## Using the workbench

Choose **Display options** on desktop, or open **Display & session** first on mobile. The System theme follows the device. The workbench offers Melbourne, UTC and browser time. Journal day boundaries stay in UTC. The guest build has independent theme and language controls. Australian English is the release language. Expanded English and RTL are layout test options. The typed catalogues live under web/src/messages. Keep operational values and protocol identifiers separate from translated copy. The public entry must never import the workbench or specialised view catalogues.

Choose **Open**, **Completed** or **All** to filter returned delivery records. Expand a row for the original identities, then use the evidence links. If a result is truncated, filter history for older records. Open a health finding to inspect its reference. Select a seven-day or 30-day window and inspect a day with touch, a pointer or the keyboard. An unobserved day has no measured count. Use the day and level table for the underlying observations.

The workbench demonstration contains representative records. Unsupported lookups explicitly report unavailable replay data. Live observations, permissions and verified destinations require an authorised session. Use **Menu** to switch sections on small screens. Escape closes the menu, and choosing a destination moves focus to its heading.

## Impeccable review

Use the official [Impeccable](https://github.com/pbakaus/impeccable) Codex skill 4.13.22 reviewed at upstream commit `627cccb231eb9d83bd38ef8bcdbbae0fca7d3048`. The review used engine 0.1.57 and the project-local launcher. Read [Product](../../PRODUCT.md) and [Design](../../DESIGN.md). The workbench uses the Operate brief in .impeccable/surfaces. The showcase uses a separate editorial treatment. The project configuration selects the code-first workflow and leaves detector rules enabled. Use the actual React components and UIF briefs for fixture layout, critique and polish on both surfaces. Check the configured launcher with doctor before inspecting rendered UI.

From an isolated checkout with the pinned skill present, run the following with a disposable fixture. Supply the locally served replay URL in UIF_PREVIEW. Keep the helper's private boot response out of logs, screenshots and release artefacts.

```sh
im=.agents/skills/impeccable/scripts/impeccable
if [ ! -x "$im" ]; then im="$HOME/.agents/skills/impeccable/scripts/impeccable"; fi
"$im" doctor --target web/src/main.tsx --json
"$im" context --target web/src/main.tsx --command polish --focus web
"$im" detect --json --changed
"$im" measure align "$UIF_PREVIEW" --viewport 1440x980 --json
"$im" shot "$UIF_PREVIEW" --viewport 1440x980,390x844 --out "$UIF_PRIVATE_EVIDENCE"
```

For interactive inspection, run the skill's Live workflow in a separate disposable worktree. Target web/src/main.tsx, serve only loopback and open the demonstration. Check that Live resolves the context, select a delivery row, inspect its boundaries, turn off Pick and exercise the actual controls. Check the design panel and detector. Exit Live and stop both the helper and the temporary development server. Discard that worktree. Never package injected HTML, local review state or tool credentials. Build from the clean publication commit.

Independent critique found an ambiguous empty replay result and low contrast on the system-dark sign-in button. After correction the fixture showed 6.5 to 1 contrast, a visible sign-in action at 390 × 844 and a distinct message for uncovered replay calls. The 30-day chart now preserves individual target widths. Tests cover operator and administrator sessions, failure and logout, keyboard navigation, enlarged text, RTL, forced colours, reduced motion and the fullscreen wallboard. Automated checks support the review. Physical-device, assistive-technology and production acceptance remain separate.

Run the browser tests with Playwright and axe-core installed in an isolated test environment. Set UIF_TEST_CHROMIUM to its Chromium executable. Run the private qualification with the optional Operations dependencies and the unsigned guest test against an isolated loopback server rooted only at web/public-dist. Supply a fresh private output directory and a guest origin such as http://127.0.0.1:5173 without a trailing slash. Shut down the test server afterwards.

```sh
PYTHONPATH=src python3 tools/operations/qualify.py web/dist "$(git rev-parse HEAD)" --browser "$UIF_PRIVATE_EVIDENCE/private"
node tools/operations/guest-browser.cjs "$UIF_GUEST_TEST_ORIGIN" "$UIF_PRIVATE_EVIDENCE/guest"
```
