# PR-06 Assets & Reference Kit

New captures inventory observed images, icons, SVG presence, media, stylesheets, font-face metadata and sampled CSS backgrounds from the existing browser visit. No additional asset fetches or source asset bytes. URLs omit query/fragment/credentials; inline payloads are not copied. License remains unknown, redistribution not authorized, asset byte hash null. Inventory is bounded, deduplicated by kind/source/detail, and not exhaustive (up to 500 observations per viewport pass). Older runs remain available.

From a terminal completed/partial capture with screenshots, Download Reference Kit creates a ZIP on demand. It includes fresh mandatory root CONTEXT.md, AGENTS.md, TASK.md and README.md, selected run evidence under design/reference/, and reference-kit.json with byte sizes and SHA256 of included evidence. Screenshot hashes are checked against the registry. Missing/tampered evidence rejects export. Files are allowlisted, no symlinks/traversal, 2 GiB (2048 MiB) cumulative uncompressed selected-evidence and derived-report cap (individual social asset/report limits unchanged). Temporary ZIP removed after response; interrupted process can leave a temporary file. No automatic GitHub push or target application generation. Review screenshots and reports for confidential material and rights before sharing; URL path strings and screenshots may contain sensitive content.

Verification:
- python -m pytest -v
- docker compose up -d --build --wait
- Run new authorized capture; open Assets inventory, inspect unknown licenses and no downloaded bytes.
- Download ZIP; unzip into empty folder; run site-transfer validate-project on that folder.
- Inspect TASK.md and reference-kit.json; verify old run export and selected-run isolation.
- Confirm original capture history is unchanged.

Homepage desktop timeline sequences may include horizontal-panorama.png and horizontal-storyboard.png, each with source frame provenance and SHA256. The storyboard is a discrete overview, not a continuous page; use original frames for animation. See [Horizontal Homepage Capture](HORIZONTAL_HOMEPAGE_CAPTURE.md).

PR-20.1 draft: cookie_evidence in capture-manifest.json may register a pre-click viewport PNG under screenshots/cookie-consent/ and link a prepared baseline. Export uses existing selected-run hash and path verification; new PNG bytes rechecked at packaging. No cookie storage values or new original asset downloads. Full consent lifecycle and asset/behavior expansion pending; see [PR-20](CONSENT_BEHAVIOR_ASSETS.md).

PR-20.2 draft: cookie_lifecycle in capture-manifest.json registers fixed-phase viewport PNGs under screenshots/cookie-consent/lifecycle/ with exact SHA-256; existing selected evidence and ZIP byte limits apply. The generated TASK.md points to UI checks and inconclusive network evidence. No cookie values exported. Full regression pending.

PR-20.3 draft: sequence_observations in the existing interaction-manifest.json registers ordered before/loading/error/after PNGs under screenshots/behavior/. Partial sequences retain registered observed evidence; unattempted steps remain explicit. Existing selected-evidence checks verify exact paths and hashes; phase images rechecked at ZIP packaging. Final legacy-compatible interaction image retained on success only. Codex TASK points to ordered evidence; server behavior is not inferred. Full regression pending.

PR-20.4 draft: opt-in original-assets.json is registry-hashed and references exact approved files under assets/original/<sha256>.<ext>. Export verifies path/size/hash/format and current grant; ZIP packaging rechecks bytes and cached pipeline download rechecks grants. Source bytes are untrusted reference material, never silently substituted or automatically executed. Existing asset-manifest.json remains inventory-only. See ORIGINAL_ASSETS.md for omitted resource classes and dependency limitations. Tests pending.

PR-20.5 draft: generated docs/handoff/COOKIE_CONSENT.md, BEHAVIOR_MAP.md, ORIGINAL_ASSETS.md, combined IMPLEMENTATION_PLAN.md and MISSING_EVIDENCE.md, and design/reference/handoff/transfer-integration.json. Activated only for selected PR-20 evidence. Existing social plan/gaps retained. Reference-kit.json indexes derived files and transfer_handoff summary; selected bytes are checked during streaming ZIP packaging. Graph review_required and blocked are evidence-review states, not target acceptance. See [TRANSFER_HANDOFF.md](TRANSFER_HANDOFF.md). Tests deferred to local Mac by user; dedicated review UI and transitive dependency follow-up pending.
