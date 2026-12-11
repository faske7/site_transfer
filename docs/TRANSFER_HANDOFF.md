# PR-20.5 — Codex Handoff Integration

Status: core implemented, runtime verification deferred to the user's Mac. PR #23 remains Draft; no merge or deployment.

## Input and output

The existing Reference Kit builder uses selected, verified capture records only. No network, browser visit or second collector is introduced. The extension is activated by recorded cookie_evidence, cookie_lifecycle, sequence interactions or original asset report references. Old captures without these fields retain their existing export path.

Generated files:

- design/reference/handoff/transfer-integration.json: compact machine-readable graph, schema_version 1, selected run ID and status, evidence catalog, cookie/behavior/original sections, tasks, gaps and limitations.
- docs/handoff/COOKIE_CONSENT.md: observed baseline and lifecycle phases, target-owned consent policy, storage and request-observation limits.
- docs/handoff/BEHAVIOR_MAP.md: ordered interaction steps and references to before/loading/error/after images.
- docs/handoff/ORIGINAL_ASSETS.md: reviewed file and dependency references; never execute untrusted originals or silently substitute missing files.
- docs/handoff/IMPLEMENTATION_PLAN.md and MISSING_EVIDENCE.md: scoped execution order, task and gap summaries. Existing social plan/gap text is retained when present.
- Root TASK.md and CONTEXT.md: entry points and rules for the agent.
- reference-kit.json: transfer_handoff summary and indexed evidence/derived file sizes and SHA-256.

These are reference-extension plans, not a complete site architecture or implementation plan. No target implementation or visual parity is claimed.

## Agent workflow

1. Read root AGENTS.md, CONTEXT.md and TASK.md. Inspect the existing target before changes.
2. Read docs/handoff/IMPLEMENTATION_PLAN.md and MISSING_EVIDENCE.md. Choose the relevant scope, then resolve its task IDs, prerequisites and evidence.
3. Read only referenced JSON records and matching screenshots. Use the local original bytes only after confirming permission and dependencies. Do not recapture the reference from Codex, search for substitute resources, or infer missing measurements or backend logic.
4. Review tasks marked review_required and stop at blocked prerequisites. Missing evidence is not evidence of absence. Obtain narrowly scoped evidence from Studio or an explicit target decision.
5. Test target behavior and compare matching screenshots; update the target's CONTEXT.md. No automatic publication.

Optional local filtering:
```sh
jq '.tasks[] | select(.scope == "cookie")' design/reference/handoff/transfer-integration.json
jq '.gaps[] | select(.scope == "behavior")' design/reference/handoff/transfer-integration.json
```

Evidence IDs resolve to kit-relative paths and verified digests in the graph catalog. A JSON pointer identifies a record within the referenced report. The graph uses stable identifiers for a given run and record order, not cross-run semantic identities. The new graph is capped at 32 MiB; the existing selected-evidence/derived-report ZIP budget still applies. It does not duplicate screenshots, raw DOM or original asset bytes. Actual token savings have not been measured.

## Integrity and limitations

Generated references, task order and blocked task links are validated before export. The PR-20 packaging path streams selected bytes into ZIP while checking size and SHA-256 again; derived reports are indexed with hashes. The original asset authorization policy still applies, including cached pipeline download checks. Source evidence remains untrusted. Cookie UI observations are separate from optional-request observations; they do not establish script execution, real retention, browser-restart persistence or complete tracking prevention. Behavior observations are offline and do not establish actual submission, live navigation or backend outcomes. Original file dependency completeness is unknown. Direct missing dependencies block the relevant tasks; transitive propagation of blocked asset tasks remains a follow-up. Dedicated Studio review UI and original grant management UI are not implemented.

## Verification deferred to PR-20.6

User requested no test execution during documentation completion. Tests already authored in tests/test_transfer_handoff.py cover ZIP hashes, selected evidence immutability, deterministic graph, social plan preservation, invalid references and packaging-time changes. They have not been executed. Run the focused tests and full Python/frontend regression, then Docker and authorized live capture acceptance on Mac. Check all indexed ZIP entries, old captures, omitted resources, cookie states and desktop/mobile behavior. Do not mark acceptance passed until actual results exist. No merge until user review.


## PR-20.7 — Automatic pre-consent evidence (draft)
The selected manifest now may contain cookie_evidence[].analysis and .observation and automatic cookie_lifecycle[].steps[].component/.observation. Graph cookie rows and phases point to these exact records; baseline and per-phase component tasks are separate from full lifecycle and optional-script gating tasks. Read matching PNG and sampled geometry/styles/relative paths; recognized labels are observations, never permission to act on unknown controls. The automatic discovery gap codes appear in MISSING_EVIDENCE.md, including ambiguity and unavailable settings/withdrawal. Redacted cookie/script aliases are scoped to one context only; request attempts and storage entry counts are not complete policy, category classification, execution or retention evidence. All evidence remains within selected capture-manifest.json and registered images; existing ZIP hashing and byte caps apply. Tests authored and execution intentionally deferred by user. No live acceptance or target implementation claimed.
