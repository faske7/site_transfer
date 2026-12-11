# PR-20 — Consent, Behavior & Authorized Files Intelligence

Status: **draft / stages 20.1–20.5**. Base main cca54c55652fcbdbc7b082da625ce89c66189300.
The existing Capture → Reference Kit pipeline remains authoritative. No second collector.

## Stages and gates

| Stage | Scope | Status |
|---|---|---|
| 20.1 | Opt-in pre-click consent screenshot and existing baseline linkage; schema, ZIP, tests | Implemented, execution pending |
| 20.2 | Consent lifecycle: independent accept/reject/category branches; reopen, withdraw, reload/revisit; safe storage metadata and bounded script observations | Implemented within documented scope; execution pending |
| 20.3 | Declared multi-step desktop/mobile behavior including keyboard, menus, tabs, filters, modals, gallery, form fixtures, loading/error evidence | Implemented within documented offline scope; execution pending |
| 20.4 | Authorized original files from existing observed responses; provenance, permissions, dependency and byte/hash manifest, deduplication | Implemented within reviewed byte policy; execution pending |
| 20.5 | Handoff integration, compact scenario graph, missing evidence, ZIP integrity | Core implemented; local verification deferred; GUI review pending |
| 20.6 | Full regression and authorized live acceptance | TODO |

Dependencies: 20.2 builds on 20.1; 20.3 and 20.4 extend existing interaction and asset systems respectively; 20.5 requires 20.2–20.4; 20.6 requires 20.5. Keep this PR draft until the full acceptance gate passes.

## 20.1 evidence contract

Set browser.cookie_consent.enabled=true and capture_evidence=true in a new project config; choose a reviewed preflight strategy, preferably reject_optional. Existing projects remain unchanged. Capture on the first seed route only, at most four configured viewports. The existing preflight invokes a bounded screenshot callback after checking the selected control and before clicking. It rechecks the same root and control after the callback; no retries of the click. Screenshot budget at most 1500ms within the original deadline. No additional visits or scrolls for the new snapshot.

The capture-manifest.json cookie_evidence array records route, viewport, strategy, outcome, code, before screenshot status/path/SHA-256/quality, after_baseline_index (or null), after_kind and explicit not_verified gaps. The prepared baseline follows existing readiness/scrolling, not an immediate post-click image. A missing before screenshot is a recorded error; absence of recognized banner does not establish absence of CMP. Export only registered PNG paths under design/reference/screenshots/cookie-consent/, using existing selected-run verification and byte limits; recheck new image bytes at packaging. Do not treat a dismissed banner as proof of stored consent or tracking prevention.

No cookie values, storage state, raw headers, authorization, network payloads or browser profiles added. No asset download or additional interaction permission introduced. Screenshots still need human review for sensitive content.

## 20.2 implementation

See COOKIE_CONSENT.md for configuration and limitations. Reuses the existing browser, context guard, consent handler and screenshot writer; no independent crawler. First seed only, at most two selected viewports, three ephemeral contexts each, 60-second cooperative branch budget. Cookie lifecycle rows are embedded in capture-manifest.json; all screenshots use registered fixed paths and existing ZIP hash checks. Branches with failed assertions or inconclusive negative script observations contribute capture errors. UI observations and network results are separate; neither proves script execution. Mixed-category script mapping, inline scripts, real-time retention, automatic action reloads, complex CMPs and tracking completeness remain gaps. Tests authored, not executed; live acceptance pending.

## 20.3 implementation

Existing interaction session supports opt-in ordered sequences, read-only link destination checks, fixed synthetic form input, native filter controls outside forms, keyboard allowlist and explicit UI assertions. Before/after and observed loading/error PNGs use shared viewport writer and registry-backed ZIP verification. No new crawler or network permissions. Live navigation transitions, server-driven outcomes, full accessibility, complex control support and per-step Studio preview remain gaps. See INTERACTIONS.md. Tests authored; not executed.

## 20.4 implementation

Opt-in exact URL/MIME/SHA-256 grants scoped to explicit seed routes. A shared run-local store observes already completed requests in baseline, device, interaction, scroll timeline and consent lifecycle contexts. No refetch. Original bytes are preserved without transformation and deduplicated by SHA-256. Registry-backed original-assets.json lists approved source, license/attribution, status, size/hash/path, observed and verified scopes, declared dependency links and bounded literal CSS hints. Export checks exact path, byte size, hash, format and current grants; cached pipeline ZIP checks grants again. See ORIGINAL_ASSETS.md for limits and workflow. No automatic permission inference, inline resource extraction, full dependency graph, or claim of exhaustive coverage. Tests authored; execution pending.

## 20.5 implementation

The existing ZIP builder exports a compact transfer-integration.json graph from verified selected-run evidence, with stable evidence/task/gap IDs, exact JSON pointers, ordered task prerequisites, and separate cookie UI/network review tasks. It generates COOKIE_CONSENT.md, BEHAVIOR_MAP.md, ORIGINAL_ASSETS.md and extends IMPLEMENTATION_PLAN.md and MISSING_EVIDENCE.md without discarding existing social content. Derived files are indexed with SHA-256; selected evidence is streamed and checked again during PR-20 packaging. Older captures without PR-20 evidence retain the existing handoff path. No browser work or publication in this stage. Direct missing asset dependencies block tasks; transitive propagation and dedicated Studio review UI remain pending. Token savings are not measured. See TRANSFER_HANDOFF.md. Tests are authored, not executed; user will run local acceptance on Mac.

## Remaining implementation requirements

- 20.2 acceptance and remaining gaps: explicit authorized CMP controls and route/viewport scope. Fresh ephemeral contexts per branch; revisit within the same branch without exporting storage. Observe only safe redacted metadata, category states and expiry duration when evidenced. Distinguish no observed request from proof no optional script executed; unknown classification or observation gaps cannot pass. Do not loosen public proxy or post-load interaction guard. Accept-all requires explicit approval. Record unsupported CMPs and test denial, persistence, reopen, withdrawal and late-loading behavior.
- 20.3 acceptance and remaining gaps: use existing interaction capture and scroll engine; explicit bounded scenario sequences, before/action/after evidence, semantic assertions and keyboard navigation. Use synthetic form fixtures and block actual submission, payment, account and data mutations. Preserve legacy behavior. Unknown loading/error or state transitions are gaps.
- 20.4 acceptance and remaining gaps: extend existing asset inventory and social provenance approach. Explicit authorization before redistribution; do not infer rights from accessibility. Collect only permitted public originals actually needed by declared pages/states, without authenticated fetches. No secrets, private files, signed URL query values or arbitrary executable archives. Manifest per item: safe source identifier, local path, MIME, size, SHA-256, dependencies, permission/status and omission reason. Content-addressed deduplication, bounded reads and aggregate limits; revalidate rights and hashes at export, including cached ZIP policy. CSS/JS/fonts/media/docs need their own safe content and dependency policy; never silently substitute an original.
- 20.5 follow-up: verify graph and ZIP contracts, transitive asset dependency blocking and Studio review UI. Keep evidence immutable and require explicit target decisions. No recapture from Codex.
- 20.6: test declared desktop/mobile scenarios on a specifically authorized reference, check fresh visit, reject, reload/revisit and withdrawal, and verify declared ZIP entries and SHA-256, old kit exports and prior capture immutability. Include skipped/unsupported cases in the report. No merge before user verification.

## Verification

Local checkout failed DNS resolving github.com; repository edits via authenticated GitHub API. No pytest, real browser, Docker, full ZIP regression or live authorized capture was run in this environment. New tests are authored, not verified. First local step:
```sh
python -m pip install -e '.[dev,server,capture]'
python -m pytest tests/test_cookie_evidence.py tests/test_cookie_consent.py tests/test_cookie_lifecycle.py tests/test_behavior_sequence.py tests/test_interaction_capture.py tests/test_original_assets.py tests/test_transfer_handoff.py -v
python -m pytest -v
```
A specifically authorized live reference and actual reviewed selectors must be supplied before live acceptance.


## PR-20.7 follow-up — automatic discovery (draft)
20.7A–E implementation authored: existing pre-click scope sample and PNG, automatic main-document control discovery (explicit opt-in mode), existing isolated lifecycle branches, redacted context-local storage/network observations, phase evidence and gap links in transfer Handoff. Supported controls are deliberately conservative; unknown labels, optional categories, reopen/withdraw, script classifications and unsupported CMP mechanisms remain gaps. No new crawler or expanded network policy. See COOKIE_CONSENT.md and TRANSFER_HANDOFF.md. User deferred all testing until implementation complete. 20.7F targeted/full and live acceptance not run; keep draft.
