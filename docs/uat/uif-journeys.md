# UIF UAT acceptance journeys

This document is a **plan only** for future authorized UIF UAT. It names only the five synthetic actor IDs and `projectRole` values from [`actors.json`](actors.json); resolve any other actor fields from `actors.json` at execution time and do not duplicate actor records here.

Do not use this plan to create live accounts, run tests, generate load, contact real inboxes, deploy, migrate production data, or change production state. An authorized UAT run must bind its own environment, fixture data, source revision, operator, and evidence location before any step is attempted.

## Actor and scenario map

| Actor ID | Role | Acceptance journey |
| --- | --- | --- |
| `UAT-001` | `novice` | Initial pickup |
| `UAT-002` | `migration` | Migration preview and cutover decision |
| `UAT-003` | `right-to-left keyboard and assistive technology` | RTL, keyboard, and assistive-technology navigation |
| `UAT-004` | `concurrent session` | Simultaneous claims |
| `UAT-005` | `reviewer` | Recovery or handoff review |

## Shared planning rules

- Use isolated synthetic fixtures only. No live accounts, production records, deliverable email, customer data, or production writes are in scope.
- Treat the steps below as journey specifications, not execution instructions. A separate authorized UAT run must confirm the target environment, source commit, actor fixture bindings, and evidence custody.
- Record actor ID, role, scenario, fixture ID, source revision, environment label, timestamps, and operator in evidence. Avoid names, inboxes, credentials, secrets, and private payloads.
- Abort a journey immediately if the UI requests real contact details, attempts production access, cannot identify the synthetic environment, or makes the operation's ownership or side effect uncertain. Preserve the visible state and do not retry until the owner reconciles it.

## `UAT-001` / `novice` — initial pickup

**Purpose:** Confirm that a first-time synthetic actor can find an eligible UIF item, understand whether it is safe to pick up, and reach the first owned checkpoint without prior project knowledge.

**Planned path:**

1. Start from an isolated UAT entry point with a single claimable synthetic item and no prior ownership for `UAT-001`.
2. Navigate to the item list, open the item details, review the scope, safety notes, and any dependency or hold indicators.
3. Claim the item once, then stop at the first visible owned state. Do not execute downstream work from this plan.

**Expected user-visible results:**

- The actor can distinguish eligible, blocked, and already-owned items before claiming.
- The claim action explains the consequence and requires no hidden credentials or live account setup.
- After claiming, the item visibly changes to an owned-by-current-actor state and provides the next safe checkpoint or stop condition.
- Other actor-specific data is not displayed unless it is required synthetic fixture context.

**Evidence to retain:**

- Before/after screenshots or structured UI observations showing eligibility, claim confirmation, and owned state.
- The synthetic item ID, actor ID, role, source revision, environment label, and timestamped claim receipt or event ID.
- Notes for any confusing wording, missing dependency signal, or unclear stop condition.

**Abort conditions:**

- The item appears to be production, belongs to a real person, or requires live account creation.
- Claiming would bypass an explicit hold, unresolved dependency, or existing owner.
- The post-claim state cannot be read back, shows multiple owners, or triggers downstream execution.

## `UAT-002` / `migration` — migration preview and cutover decision

**Purpose:** Validate that a synthetic migration actor can review a migration preview, identify mapped and unmapped data, and make a safe proceed/hold decision without performing a live migration.

**Planned path:**

1. Open a pre-seeded synthetic legacy fixture bound to `UAT-002` in a non-production environment.
2. Review the migration preview, including source version, destination shape, record counts, validation warnings, and rollback or hold guidance.
3. Resolve or acknowledge one synthetic validation warning if the fixture includes one, then stop at the preview summary or cutover decision screen.

**Expected user-visible results:**

- The UI clearly separates source fixture data, migrated preview data, validation warnings, and irreversible actions.
- Record counts and mapping statuses are visible enough for a migration actor to decide whether to proceed, hold, or request remediation.
- The cutover control is disabled or clearly marked out of scope unless the separate UAT authorization explicitly permits it.
- No deliverable notifications, production import, or destructive migration action occurs.

**Evidence to retain:**

- Preview summary with fixture ID, source version, mapping version, counts, warning IDs, and decision state.
- Screenshots or structured observations of mapped fields, unmapped fields, and cutover/hold affordances.
- Any dry-run receipt that is explicitly non-production and bound to the synthetic fixture.

**Abort conditions:**

- The preview references production data, real users, deliverable addresses, or an unapproved destination.
- Required mapping evidence is missing, counts are inconsistent, or the UI cannot explain a validation warning.
- The journey would commit a live migration, send external notifications, or proceed without rollback or hold visibility.

## `UAT-003` / `right-to-left keyboard and assistive technology` — RTL and keyboard

**Purpose:** Confirm that the UIF flow remains usable for an RTL synthetic actor using keyboard-only navigation and assistive-technology cues.

**Planned path:**

1. Start the same synthetic item type used for acceptance in the actor's configured direction and language context from `actors.json`.
2. Navigate from entry point to item details using keyboard only, including menus, filters, dialogs, form fields, validation messages, and the primary safe action.
3. Enter, review, and correct synthetic RTL text in at least one editable field, then return to the item summary without using a pointer device.

**Expected user-visible results:**

- Page direction, reading order, alignment, icons, and mirrored controls are coherent for RTL use.
- Focus order follows the visual and semantic journey, visible focus is never lost, and no keyboard trap appears.
- Form labels, errors, shortcuts, dialogs, and status messages are announced or exposed through accessible names and roles.
- RTL text entry, selection, correction, and saved preview do not reorder or corrupt the synthetic content.

**Evidence to retain:**

- Keyboard path notes listing focus sequence, shortcuts used, and any unreachable controls.
- Screenshots or accessibility observations for representative focus states, validation messages, and RTL text rendering.
- Browser, assistive-technology, source revision, environment label, actor ID, role, and fixture ID.

**Abort conditions:**

- A required action is mouse-only, focus becomes trapped or invisible, or assistive-technology labels are absent for critical controls.
- Synthetic RTL content is corrupted, reversed incorrectly, or lost after navigation.
- The flow exposes private data, requires real credentials, or depends on production services.

## `UAT-004` / `concurrent session` — simultaneous claims

**Purpose:** Verify that simultaneous claim attempts against one synthetic item resolve to one clear owner and one safe loser state without duplicate side effects.

**Planned path:**

1. Prepare a single isolated claimable fixture item and two authorized synthetic sessions. `UAT-004` is the primary actor; any companion claimant must be another existing `UAT-###` actor recorded in the run evidence.
2. Open the same item in both sessions before either claim is submitted.
3. Submit both claim attempts as closely together as the UAT harness allows, then refresh both sessions and read back the final item owner and queue state.

**Expected user-visible results:**

- Exactly one claim succeeds, and the successful session sees a stable owned state.
- The other session receives a clear stale, unavailable, or already-claimed message with guidance to refresh or choose another item.
- The item list, detail view, and any activity feed agree on the final owner and do not expose split ownership.
- No duplicate downstream work, notification, migration, or production effect is triggered by the losing claim.

**Evidence to retain:**

- Timestamped claim receipts or event IDs for both attempts, including actor IDs, fixture item ID, and observed order if available.
- Before/after screenshots or structured observations for both sessions and the final owner readback.
- Notes on latency, retry prompts, disabled controls, and any conflicting ownership display.

**Abort conditions:**

- Both claims appear to succeed, neither session can read a final owner, or the item becomes orphaned.
- The UI encourages blind retry after an uncertain claim result.
- The fixture cannot be isolated, the run resembles load testing, or any production side effect is possible.

## `UAT-005` / `reviewer` — recovery or handoff

**Purpose:** Confirm that a reviewer can receive an interrupted or transferred synthetic item, inspect provenance, and either accept the handoff or hold recovery without replaying uncertain effects.

**Planned path:**

1. Open a synthetic item with a prepared handoff or recovery packet that references prior owner, checkpoint, source revision, fixture ID, and any unresolved operation receipt.
2. Review visible provenance, outstanding work, blocked or uncertain effects, and the proposed next safe action.
3. Accept the handoff only if the UI shows a reconciled current owner and safe checkpoint; otherwise place or leave the item on hold with a visible reason.

**Expected user-visible results:**

- The reviewer can see who last owned the item, what checkpoint was reached, which evidence exists, and what remains uncertain.
- Accepting handoff requires an explicit acknowledgement and changes the item to a single current owner or reviewer state.
- If recovery evidence is incomplete, the UI preserves the hold and explains the unresolved question instead of offering a destructive retry.
- Private receipts remain referenced by safe identifiers rather than exposed raw payloads.

**Evidence to retain:**

- Handoff packet identifier, checkpoint or receipt references, actor ID, role, fixture item ID, source revision, and current-owner readback.
- Screenshots or structured observations of provenance, hold reason, acknowledgement, and final reviewer/owner state.
- Notes on any missing evidence, unresolved effect, former-owner conflict, or recovery decision.

**Abort conditions:**

- The previous owner may still be able to modify the item, or the current owner cannot be established.
- A prior operation has an unknown outcome and the UI offers retry before reconciliation.
- The handoff packet is missing required receipt references, exposes secrets or private payloads, or points at a production destination.

## Acceptance of a future authorized run

A future authorized UAT run satisfies this plan only when every applicable actor journey records its expected user-visible result, evidence, and any deviations without hitting an abort condition. An aborted journey is useful evidence, but it is not acceptance; preserve the state, record the unresolved question, and wait for explicit reconciliation before continuing.