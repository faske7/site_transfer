# PR-19 production acceptance

Status: OPEN — no merge until tests and selected-run evidence are verified.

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

Use the existing opt-in PostgreSQL test fixture with a disposable test DSN; never use a production DSN. Verify all social tests and report skipped tests separately. Inspect wheel contents for registry.json, LICENSE.txt and 41 SVG files. Use an existing authorized capture with social evidence for ZIP verification; legacy runs cannot recover omitted data. If none exists, a new explicitly authorized capture is required, not a repeat research crawl. Check index hashes, file paths, local icon references, license notices, social links and gaps; review UI on the selected run. Record baseline vs new capture durations under equivalent conditions before claiming performance acceptance. Check original grant revocation and concurrent stage creation. Confirm target agent can use local assets offline; do not claim exact parity for fallback. Update CONTEXT.md and technical report with actual outputs. Do not merge or deploy.

### PR-19.9 — Reference Kit size limit hotfix
User-reported on-demand kit export returned HTTP 422 `Reference kit exceeds 512 MiB` for an existing capture. Raised the shared cumulative uncompressed selected-evidence/derived-report cap from 512 MiB to 2 GiB; all existing per-file, social report and social asset limits, manifest integrity checks and path restrictions remain unchanged. Both verification and packaging now use the same size-check helper with counted and allowed bytes in the error. No capture deletion or recapture required to retry export. Actual selected-run size and export success are not yet known. Added boundary and synthetic selected-evidence tests; not executed in this environment. Production acceptance remains open; no merge/deploy.
