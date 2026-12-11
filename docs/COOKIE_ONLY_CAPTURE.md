# PR-20.8 — Cookie-only capture

## Operator workflow

Open any existing authorized project in Studio. Confirm the reference capture
authorization and the separate permission for Accept all, Reject optional and
Custom choices in disposable test contexts, then click **Capture cookies only**.
No new project or JSON import is required. The original project config and all
earlier captures remain unchanged. The same per-project active capture lock,
durable dispatch, ownership fencing, cancellation and new-run retry apply.
A retry requires both confirmations and retains its persisted capture mode.

## Scope

- Exactly the normalized first source seed, desktop and mobile (configured
  matching profile names if present, otherwise the standard profiles).
- Six independent fresh Chromium contexts: reject, accept and custom per viewport.
- Automatic lifecycle with the existing bounded read-only navigation guard,
  exact control safety checks and branch budget. No shared persistent storage.
- Preserve the existing explicitly configured banner selector when present
  (otherwise automatic banner discovery), reviewed cookie/script classifications,
  and configured observation duration. Manual preference selectors are not used
  in this automatic mode.
- Fresh viewport screenshot and scoped component analysis before consent choice;
  capture observed preference states, choice, reload, revisit, and withdrawal
  when supported. Missing, ambiguous or unsupported banner scope can retain a
  diagnostic fresh image without a click. A diagnostic image is not proof that a
  banner exists or is absent. All images remain subject to quality and time limits.
- Branch-local redacted storage metadata and request counts using the existing
  lifecycle observation model. No cookie values, storage contents or raw request
  URLs are added. Request observations do not prove execution or legal compliance.
- Progress checkpoints after each branch, not live progress inside a branch.
  UI shows individual branch codes, discovery gaps, phase statuses and network
  results. A partial run may still contain useful diagnostic evidence.
- No page discovery, normal page screenshots, whole-site measurements, asset
  inventory, social analysis, device emulation, behavior sequence, scroll timeline,
  full Reference Kit generation or visual comparison. The cookie-only manifest
  has an intentionally empty baseline artifacts list.

## API and persistence

POST /api/v1/projects/{project_id}/captures with
```json
{"authorized":true,"capture_mode":"cookie_only","allow_accept_all":true}
```

Existing full-capture and full-pipeline payloads are unchanged. Combining
cookie-only with pipeline is rejected. Cookie-only retry uses
`{"authorized":true,"allow_accept_all":true}`; full retry retains the old payload.

Schema v5 adds a non-null capture_mode column, default full for historical jobs,
with a check preventing cookie-only pipeline jobs. Stop previous API and worker
after active jobs finish before upgrading, rebuild both services, and use the
normal readiness check. No volume deletion is needed. Cookie-only jobs must
finish before rollback to an older worker which does not understand capture_mode.

GET /api/v1/projects/{project_id}/captures/{job_id}/cookie-screenshots/{index}
serves registry-selected, hashed screenshots in append order. GET
/api/v1/projects/{project_id}/captures/{job_id}/cookie-evidence downloads a
terminal completed/partial run as its own ZIP: capture-manifest.json, selected
lifecycle PNGs, and README.md. The exporter compares the disk manifest with the
registry, checks hashes, rejects unsafe paths and enforces the existing
uncompressed evidence limit. A report-only partial run can be exported without
inventing screenshots. This archive is not a complete Codex Reference Kit or
publishable target project. Review screenshots before sharing.

## Acceptance (pending execution)

1. Run cookie capture, consent, lifecycle, server, worker and handoff tests.
2. Run full Python regression; inspect any time-sensitive failures independently.
3. Run real PostgreSQL tests using an isolated test schema/DSN, including v5
   migration, default full mode, retry preservation and full-kit rejection.
4. Run frontend Vitest and production build.
5. After any existing capture is terminal, rebuild Docker and verify readiness.
6. In an existing authorized project, run cookie-only; verify six branch attempts,
   no unrelated evidence stages and inspect fresh/choice/preferences images.
7. Check partial/unrecognized cases, export ZIP and hashes; verify a normal full
   capture remains available and previous history unchanged.
8. Record actual results in CONTEXT.md before review and merge.

Current implementation is a draft: no local tests, production build, database
migration, Docker rebuild or RE/MAX capture executed from this environment.
Existing automatic discovery limitations remain (unknown labels, custom switches,
iframes, ambiguous controls, late states, consent actions that navigate).
Network evidence can remain inconclusive even if UI actions succeed.
