# Cookie consent preflight (PR-15)

Opt-in per immutable project configuration. Existing projects remain disabled.
Create a new project using the same routes, viewports and scenarios, adding:

~~~json
"browser": {
  "engine": "chromium",
  "headless": true,
  "timeout_ms": 30000,
  "cookie_consent": {
    "enabled": true,
    "strategy": "reject_optional",
    "timeout_ms": 5000,
    "detect_automatically": true
  }
}
~~~

Strategies: reject_optional (default when enabled), necessary_only, accept_all
(explicit opt-in only), manual_selector, disabled. No automatic fallback to
accept_all. Control selectors are exact simple CSS ID/class/data-testid strings. The reviewed banner_selector additionally permits 2–6 compound classes on an optional div/section/aside/dialog tag, not combinators or arbitrary CSS.
For manual_selector provide banner_selector and one to five selectors, and
review the root and control in the actual reference. Example:

~~~json
"cookie_consent": {
  "enabled": true,
  "strategy": "manual_selector",
  "detect_automatically": false,
  "banner_selector": "#cookie-banner",
  "selectors": ["#reject-cookies"],
  "timeout_ms": 5000
}
~~~

Automatic detection uses bounded known container selectors and exact normalized
button labels in English, Czech, German, French and Russian, plus selected
OneTrust/Cookiebot IDs. Other supported container candidates include CookieYes,
Usercentrics and consentmanager; vendor versions are not certified. Ambiguous
roots/buttons are not clicked. A structural fallback recognizes ordinary DOM fixed/sticky containers or dialogs with visible cookie-related text and both exact accept and reject/necessary controls. It includes the Czech label Souhlasím se všemi. It does not match arbitrary overlays or generic confirmation buttons; the pinned root must also disappear after the click. Open Shadow DOM via Playwright CSS locators and
same-origin frames (up to five total) are best effort; closed shadow roots and
cross-origin frame controls are unsupported. Only consent-marked visible roots,
safe button controls outside forms/links, at most one real click per context.
No storage injection, overlay removal, user identity, consent cookie values or
raw site error messages in reports. No change to GET/HEAD-only public proxy,
SSRF guard, WebSocket block or post-load interaction offline gate.

Runs before shared screenshot readiness, scrolling, measurement, asset
inventory and responsive probes; device contexts and interaction contexts
also run preflight separately. Interaction preflight is before offline gate.
The discovery/action budget is 1–20s, default 5s, per context; a completed click receives at least 1.5s for verification (up to 1.5s beyond the original deadline). Existing job hard limit unchanged.
Cooperative deadline cannot preempt all synchronous browser operations.

Evidence statuses: disabled, not_detected (no recognized root; not proof of
absence), dismissed (recognized root no longer visible on two polls; not
proof of stored consent), unresolved, failed. Unresolved/failed are manifest
errors and screenshot warnings where evidence exists, so partial runs are
honest. Navigation/popup during handling fails the affected capture, except one observed successful non-redirected GET document reload of the exact original URL after the consent click. The reload must commit and return a successful document response before banner disappearance can be verified. Chromium CDP distinguishes document commits from same-document events. Exact-URL historyApi events are permitted during hydration or consent; other same-document event types and URL changes (including hash/query), pre-click document navigation, redirects, repeated reloads and popups remain rejected. If CDP observation is unavailable the preflight does not click. No second click; original timeout remains. Sanitized navigation counts/reason/phase are recorded. Banner absence must persist for at least 600ms; later changes are still possible. Metadata
in capture_quality/artifacts, device and interaction entries, GUI and ZIP.
Legacy manifests remain readable. No migration.

Production RE/MAX actual selector and dismissal not yet verified; automatic
detection may miss custom CMPs. Review actual images even for dismissed.
No guarantee of vendor-specific preference persistence, tracking prevention,
late banners, nested dialogs or full visual completeness. Do not use the
feature for terms, login, payments or other non-cookie consent.

Fixture verification: synthetic multilingual HTML must declare UTF-8 both in the document and routed HTTP content type. On 8b32449, user regression returned 15 passed and 4 failures involving Czech controls. The fixture lacked both declarations; corrected fixture now asserts decoded Czech labels before testing the handler. Rerun pending, not a production validation.

After UTF-8 correction, targeted user run on 5fd5dc7: three Czech control tests passed, pipeline interaction still failed. The original test document had no visible content at scroll 600; split into positive colored content and negative blank viewport cases, requiring white PNG rejection and exclusion from partial ZIP. This tests rather than weakens the screenshot quality gate. Rerun pending.

Production follow-up: user stopped RE/MAX consent-enabled capture after widespread navigation_changed failures. Old metadata does not distinguish same-URL reload from other navigation; actual cause not yet proven. Added exact-URL reload support and six browser cases plus one full pipeline case. Retest pending.

Production diagnosis after d53a85c: user confirmed 27 cookie tests and 182 full backend passes (11 skips, 1 warning). RE/MAX run 701cc6eb-f9d0-4b34-b34e-29ee2cc4473a failed before click with one main frame event and zero document requests. Read-only Chromium CDP observation confirmed exact-URL historyApi event. Actual controls: Odmítnout vše and Souhlasím se všemi inside unnamed fixed Tailwind container. Structural fallback and CDP guard added; cookie-related root text assumed by fallback but not supplied in diagnostic. Twelve added test cases including custom SPA pipeline. Retest pending; no live dismissal yet verified.

RE/MAX Mac acceptance (user report): direct exact Czech accept button within div.fixed.bottom-0.left-0.right-0, with opposing reject button and verified root disappearance, succeeded on both viewports; local timeline also reached bottom. Previous automated runtime timed out before click on desktop; isolated mobile succeeded at 5568ms. Use reviewed banner_selector div.fixed.bottom-0.left-0.right-0, detect_automatically false, strategy accept_all, timeout_ms 20000 for this reference. Explicit reviewed overlays lacking cookie prose require opposing recognized choices and fixed/sticky/dialog positioning; automatic fallback still requires cookie text. Snapshot-based DOM reads, transient retries and stage diagnostics added; a click is never retried. New implementation tests not yet run; no screenshot artifacts independently inspected.

## PR-20.1 — Pre-click evidence (draft)
Opt-in browser.cookie_consent.capture_evidence=true with enabled preflight. First seed route only, configured viewports. A bounded screenshot before the verified click is registered in cookie_evidence in capture-manifest.json; the prepared baseline is linked separately. No persistence, category, withdrawal or script execution verification yet. See [PR-20 roadmap](CONSENT_BEHAVIOR_ASSETS.md).

## PR-20.2 — Lifecycle intelligence (draft)

Explicit opt-in on an authorized reference. Example fragment for a synthetic CMP; replace every selector and script classification with reviewed values before capture:

~~~json
{
  "browser": {
    "cookie_consent": {
      "enabled": true,
      "capture_evidence": true,
      "strategy": "reject_optional",
      "banner_selector": "#cookie-banner",
      "timeout_ms": 20000,
      "lifecycle": {
        "enabled": true,
        "allow_accept_all": true,
        "viewports": ["desktop", "mobile"],
        "preferences_root": "#cookie-settings",
        "reopen_root": "#cookie-footer",
        "open_preferences": "#open",
        "reopen_control": "#reopen",
        "save_preferences": "#save",
        "withdraw_control": "#withdraw",
        "categories": [
          {"selector": "#analytics", "custom_enabled": true},
          {"selector": "#marketing", "custom_enabled": false}
        ],
        "cookie_names": ["consent"],
        "necessary_scripts": ["https://example.com/necessary.js"],
        "optional_scripts": ["https://example.com/optional.js"],
        "observe_ms": 800
      }
    }
  }
}
~~~

Only configure reviewed optional category checkboxes, not mandatory categories. Simple selectors, unique visible controls, recognized cookie roots; no form submissions. Fresh contexts for reject/accept/custom on first seed, max two viewports. Reload, reopen and verify selected categories; new page within same context, reopen again; accept branch then withdraws, reloads and checks all optional categories off. Only declared controls, existing GET/HEAD public guard, no arbitrary action navigation. CMPs that automatically reload on click, require POST, use unsupported control types or cross-origin frames may be incomplete. Up to 60 seconds cooperative budget per branch; 500–3000ms observation windows; screenshot timeout up to 1500ms. Additional visits are explicit and bounded within existing Capture.

Capture manifest cookie_lifecycle records per-branch phases, expected/observed UI flags, redacted request counts by configured script index, reviewed cookie presence and remaining expiration in seconds or session flag, PNG path/hash/quality. No cookie values, raw network URL/header/payload, storage export or profile data. Script identity matches scheme/host/default port/path, ignores query; classification is user-declared. Unknown scripts, missing optional classification or truncation make negative evidence inconclusive. Script request attempts are not proof of execution; inline code, cached/existing code, other tracking mechanisms and mixed-category mapping are not verified. No localStorage expiration or real retention guarantee. Withdraw assumes reviewed control leaves banner hidden and optional categories off. No general proof of privacy compliance.

Screenshots under design/reference/screenshots/cookie-consent/lifecycle/. Existing selected-run ZIP verification applies. Review screenshots for sensitive material. No test execution or authorized live acceptance yet. Run tests/test_cookie_lifecycle.py, tests/test_cookie_evidence.py and tests/test_cookie_consent.py before full regression.


## PR-20.7A — Pre-consent component analysis (draft)

Existing capture_evidence=true now also samples the recognized banner root before any consent click in first-seed baseline contexts. Shared measurements provide relative structural paths, sampled geometry, computed styles and semantic flags. The sample is bounded and does not collect arbitrary HTML or input values. Exact recognized consent choices are recorded as observations, not new permission to act. The existing handler rechecks the root and selected control, retains the navigation guard and does not retry a click. Analysis is embedded in cookie_evidence[].analysis and referenced in transfer-integration.json and gap tasks. Old manifests remain compatible. The screenshot still uses the original pre-click hook; ambiguous or absent selected controls may prevent that screenshot. Automatic preferences, categories, reopen/withdraw and lifecycle configuration are not yet implemented. No new browser visit or network permissions. Tests authored; execution pending.


## PR-20.7B–E — Automatic discovery and pre-consent intelligence (draft)

Opt in without manually finding preference or category selectors:

~~~json
"cookie_consent": {
  "enabled": true,
  "capture_evidence": true,
  "strategy": "reject_optional",
  "detect_automatically": true,
  "timeout_ms": 20000,
  "lifecycle": {
    "enabled": true,
    "mode": "automatic",
    "allow_accept_all": true,
    "viewports": ["desktop", "mobile"],
    "observe_ms": 800
  }
}
~~~

This is a trusted authorized reference test, not an end-user consent policy. The explicit allow_accept_all grants the accept branch and mixed synthetic custom choice. The standard strategy controls only baseline dismissal. Optional reviewed banner_selector remains supported, including the existing RE/MAX compound root. Do not mix automatic mode with manual lifecycle controls/categories. Manual remains the default lifecycle mode and its existing requirements are unchanged.

First seed per configured viewport: load with observer attached, recognize root, scoped measurements and recognized exact labels, PNG before action, recheck same root/control, click once, sample after handler, then ordinary page capture. In automatic mode incomplete pre-consent analysis/PNG prevents dismissal of an identified banner; capture records a gap and continues subject to existing quality/navigation guards. For each selected lifecycle viewport, reject/accept/custom use independent fresh contexts and the existing lifecycle engine/60s branch budget; each captures its own fresh component and PNG before choice. Baseline may already have completed in a different context, which cannot carry consent to these branches.

Automatic controls: explicit cookie-specific preference labels, recognized cookie-marked roots, native labeled optional checkboxes, exact save/withdraw labels. Re-discover and recheck unique identity immediately before action. Generic Settings/OK, unrecognized labels, unsafe form/link controls, hidden/ambiguous roots, iframe/shadow/custom switch controls and unknown category semantics are not auto-clicked. Mixed custom is a bounded synthetic decision: first recognized category by sorted label key enabled, remaining disabled, requiring at least two; not inferred user preference or policy. Reopen/withdraw missing is a gap, not proof unavailable everywhere. Automatic mode attempts reload and revisit even without verified reopening. Actual category behavior, delayed actions and unsupported CMPs may remain partial.

Evidence: cookie_evidence[].analysis contains scoped hierarchy, computed styles, geometry, semantic flags and recognized labels/relative paths; arbitrary copy is available visually in matching PNG, not raw DOM or arbitrary text export. cookie_evidence[].observation and cookie_lifecycle[].steps[].observation contain bounded request-attempt counts by resource type/origin, ephemeral script aliases, anonymous cookie metadata (expiry and flags) and storage entry counts. Pre-choice/withdraw samples are separate where recorded. Aliases are context-local only; no URL strings, cookie names/values, storage keys/values, headers or payloads. Observation is not optional-script classification. Existing explicit classification is still needed for conclusive negative request observations and neither classification nor silence proves execution or no tracking. Handoff references these records and records discovery gaps. No extra crawler, DB migration or relaxed network gate. Implementation and new tests are authored; user deferred execution until all stages were complete. Live acceptance pending.
