# PR-19 production acceptance

Status: USER ACCEPTED FOR MERGE — selected-run export observed; full regression remains unverified.

## Local commands (existing checkout)

```sh
git fetch origin
git switch feat/pr19-social-media-intelligence
git pull --ff-only
source .venv/bin/activate
python -m pip install -e '.[dev,server,capture]'
python -m pytest -q
(cd frontend && npm ci && npm test && npm run build)
python -m pip wheel --no-deps . -w /tmp/site-transfer-wheels
docker compose build
```

Use the existing opt-in PostgreSQL test fixture with a disposable test DSN; never use a production DSN. Verify all social tests and report skipped tests separately. Inspect wheel contents for registry.json, LICENSE.txt and 41 SVG files. Use an existing authorized capture with social evidence for ZIP verification; legacy runs cannot recover omitted data. If none exists, a new explicitly authorized capture is required, not a repeat research crawl. Check index hashes, file paths, local icon references, license notices, social links and gaps; review UI on the selected run. Record baseline vs new capture durations under equivalent conditions before claiming performance acceptance. Check original grant revocation and concurrent stage creation. Confirm target agent can use local assets offline; do not claim exact parity for fallback. Update CONTEXT.md and technical report with actual outputs. Do not deploy; subsequent checks remain outstanding.

### PR-19.9 — Reference Kit size limit hotfix
User-reported on-demand kit export returned HTTP 422 `Reference kit exceeds 512 MiB` for an existing capture. Raised the shared cumulative uncompressed selected-evidence/derived-report cap from 512 MiB to 2 GiB; all existing per-file, social report and social asset limits, manifest integrity checks and path restrictions remain unchanged. Both verification and packaging now use the same size-check helper with counted and allowed bytes in the error. No capture deletion or recapture required to retry export. Actual selected-run size and export success are not yet known. Added boundary and synthetic selected-evidence tests; not executed in this environment. Production acceptance remains open; no merge/deploy.

### PR-19 — User acceptance and merge decision (2026-11-29)
User verified the existing production capture via the social API (157 samples, 3596 occurrences, 3316 registry approximations, 280 unresolved, 12 unique assets, zero authorized originals). Direct reference-kit download succeeded (curl reported 263M transferred); user-provided ZIP listing confirms all 12 hash-named SVGs, LICENSES.txt, social discovery and six social reports, integration graph and SOCIAL_MEDIA.md. This is observed export acceptance, not proof of full regression, every asset hash, original parity or performance. Social JSON files total approximately 198.7 MB uncompressed; user explicitly accepts merge now and defers readable filenames, compact platform catalog, CSS/component deduplication and report normalization to a separate optimization PR. Full Python/frontend/DB regression and package checks remain unverified in this conversation. No deployment authorized. Existing rights, path and integrity checks remain mandatory.
