# PR-19.2 — Social Icon Registry

The registry is a bundled fallback library, not a collection of original assets from a reference website. It currently includes 41 SVG variants for 23 platforms/contact mechanisms, including Skype, which is already recognized by the classifier.

## Provenance and licensing

- Source: Font Awesome Free, release 6.7.2, upstream sprites `brands.svg`, `solid.svg`, `regular.svg`.
- Each standalone SVG is derived from an upstream symbol by retaining its path data and viewBox, wrapping it in a standalone SVG, and preserving attribution. The wrapper is a modification; no visual parity with an external reference is asserted.
- Icon license: CC BY 4.0. The upstream LICENSE.txt is included unmodified. Brand trademarks remain the property of their respective holders; use only to represent the relevant service, not to imply endorsement. Keep attribution and license when exporting selected assets.
- Registry records retain version, upstream sprite URL, symbol name, upstream Git blob SHA, SHA-256 of the bundled file, dimensions in SVG viewBox units, and modification note. These dimensions are not observed CSS dimensions.

## API

`from site_transfer.social_registry import get_registry`

`get_registry().lookup("instagram", "square")` returns a validated immutable record with SVG bytes or None. Lookup uses exact platform/variant keys; default variant is monochrome. All returned assets are registry_approximation pending separate comparison with reference evidence. No silent cross-variant substitution, HTTP requests, runtime installs or generated brand styles. The license bytes and attribution are available to later kit export.

The packaged variants are monochrome, square, glyph and (email only) outline. Original brand color, rounded, filled and legacy variants are not generated without licensed source evidence. No claim of coverage for those variants is made.

The loader is cached per process and verifies license and SVG checksums, exact relative paths, duplicate IDs, viewBoxes and path-only SVG grammar. This grammar is specifically for trusted packaged icons, not the reference-site SVG sanitizer planned for 19.4.

## Scope and checks

No changes to capture, API, DB, UI, or Reference Kit schema. Package data patterns cover registry.json, LICENSE.txt and nested SVG files. New offline pytest tests cover integrity, supported platforms, lookup, missing variants, cache, malformed/active SVGs, path traversal, license tampering, zip resources and package declarations. Actual wheel install and full pytest regression are deferred until final PR-19 acceptance; no completed runtime verification is claimed in this report.

Next: 19.3 discovery within existing capture contexts, without a second full capture.

## PR-19.3 — Social Media Discovery Engine
Integrated read-only bounded DOM sampling into existing baseline, device and successful explicit interaction contexts; assets.enabled controls discovery. Separate atomic social-discovery.json checkpoint with SHA-256 and count; no raw destination, handler source or icon bytes retained. Records semantic component/group, DOM order, structural locator, platform/purpose, visible flag and icon mechanism candidates, plus contextual screenshot hash. Added synthetic unit/browser/pipeline tests; not executed (checkout unavailable, user defers regression). Bounds: 6000 nodes, 150 candidates, 40 child nodes, soft 350ms; no additional navigation or resource requests. Main light DOM only; no timeline-only samples, shadow DOM, iframe, computed visual ordering or verified icon identity. No kit export yet. Next 19.4 safe original extraction and licensed fallback. No merge/deploy.

## PR-19.4 — Original Icon Extraction
Implemented run-local content-addressed social asset store, original-first resolution, per-SHA-256 explicit redistribution approvals in both mirrored config schemas, conservative SVG geometric allowlist and local/external simple sprite expansion, data-URI and previously completed image response reads, single-frame raster validation/re-encoding, registry fallback and structured extraction gaps. Wired into existing baseline/device/interaction contexts via one shared store; no additional HTTP fetch, navigation or session. Only identity-encoded responses with explicit bounded Content-Length are read, and only if approvals are configured. Default without grants saves licensed registry approximations; no original redistribution inferred. Unapproved inline/data candidates record digest; unobserved external bytes may lack digest until an authorized follow-up workflow exists. Sprite approvals hash UTF-8 wrapper + NUL + source. No visual parity asserted even for sanitized original. Font binaries, complex SVG dependencies, external styles, compressed/missing-length responses and ambiguous platform conflicts remain unresolved/partial; no font redistribution. Bounds: 256 KiB/file, 512 files/16 MiB per run, 32 response reads per context, 24 original candidate occurrences per sample, 512 KiB transient DOM payload budget. Added synthetic tests; not executed, full regression deferred by user. Capture files under assets/social/; kit export/attribution assembly remains 19.6. Next 19.5 visual and interaction evidence. No merge/deploy.

### Approval example

Set assets.social_original_approvals to an array of {sha256, license, attribution} records only after confirming permission for the exact source bytes. Supported license declarations: CC0-1.0, CC-BY-4.0, user-authorized. This is a user declaration, not independent license adjudication. Capture records original_sha256 separately from sanitized file SHA-256. For a sprite, approval covers the wrapper plus NUL plus source bytes. No raw URLs or executable code are persisted in social-discovery.json. The strict sanitizer may reject common legitimate icons whose visual semantics depend on styles or references; this is intentional until supported safely.

## PR-19.5 — Social Visual & Interaction Intelligence
Added computed CSS allowlist, CSS-pixel control and icon rectangles (viewport/document coordinates), pseudo-element computed styles without invented boxes, observed viewport/DPR/input capabilities, hover/focus/focus-visible/focus-within/active/disabled flags, group computed layout and conservative physical gap/visual-order inference for non-overlapping single-axis boxes. Added same-context before/after samples for existing successful interaction scenarios and offline structural candidate correspondence/deltas for baseline and device samples. No synthetic press or extra social navigation; active only when naturally observed. No inferred exact breakpoint, screenshot pixel parity, general identity guarantee or transition completion claim. Unmatched items remain unknown rather than hidden; CSS changes remain sampled observations. Existing 350ms soft DOM budget, no extra browser sessions/network; one extra read-only before sample per explicit interaction. Before sample has no screenshot; after carries existing verified screenshot path/hash. Added unit/browser/integration tests; not executed, regression deferred per user. No schema, DB, UI or kit export changes; visual fields additive in social-discovery.json. Next 19.6 export and mini handoff report. No merge/deploy.

## PR-19.6 — Social Media Handoff
Added conservative public HTTPS profile destination retention (unchanged observed URL only; private/contact/share/invite/query-bearing/dynamic links withheld), social evidence kinds, selected-run manifest and screenshot provenance checks, content-addressed asset path/hash and registry license checks, original grant revalidation during kit export, asset safety checks, six derived JSON reports, license/attribution file and docs/handoff/SOCIAL_MEDIA.md. ZIP index records hashes and sizes for social evidence and generated reports; TASK.md and target CONTEXT.md point to the mini-report. Legacy runs without social manifest remain unchanged; no directory scanning, browser or network calls. Original approvals are user declarations, not independent license verification. Existing historical runs cannot recover omitted hrefs. Added synthetic integration and rejection tests; not executed here (local checkout unavailable; full regression deferred by user). Next 19.7 integrate social evidence into implementation planning and gap intelligence. No merge/deploy.
