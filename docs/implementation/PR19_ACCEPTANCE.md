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
