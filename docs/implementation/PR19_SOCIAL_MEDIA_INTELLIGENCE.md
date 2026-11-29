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
