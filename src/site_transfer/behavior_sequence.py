"""Ordered, bounded behavior evidence using the existing interaction session.

All actions stay offline after the shared preflight. No arbitrary code,
submitted forms, actual transactions, or navigation clicks.
"""
import re
from time import monotonic
from urllib.parse import urlsplit

from .cookie_evidence import capture_viewport
from .page_readiness import check_cancelled, remaining_ms, pause

MAX_STEPS = 8
MAX_ATTEMPTS = 12
MAX_ACTIONS = 48
MAX_SECONDS = 60
KEYS = {"Tab", "Shift+Tab", "Escape", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"}
FIXTURES = {"text": "Synthetic test", "email": "test@example.invalid",
            "number": "7", "empty": ""}
LIMITATIONS = [
    "Offline after shared preflight; server-backed outcomes are not verified.",
    "Only reviewed controls; no submission, authentication, payment or navigation clicks.",
    "Native filter controls must be outside forms; only declared option indexes and checkbox booleans.",
    "Navigation links are observed against declared seed paths, not followed.",
    "Loading/error selectors are sampled; unobserved transient states remain unknown.",
    "Screenshots require review for sensitive content; no field values read into JSON.",
]

FORM_JS = r"""
el => {
  if(!el.isConnected || el.getRootNode()!==document ||
     !el.closest('form') || el.matches(':disabled,[readonly],[aria-disabled="true"]') ||
     el.closest('[contenteditable],a,[role="link"]')) return null;
  const type=el.localName==='textarea'?'text':el.localName==='input'?el.type:null;
  if(!['text','email','number'].includes(type)) return null;
  const marker=[el.name,el.id,el.autocomplete,el.getAttribute('aria-label')].join(' ');
  if(/password|token|secret|card|credit|cvv|otp|auth|login|phone|address|passport|payment/i.test(marker))return null;
  return type;
}
"""


def planned_sequences(config, routes, views):
    by_path = {urlsplit(url).path or "/": url for url in routes}
    result = []
    for item in config.get("interactions", {}).get("sequences", []):
        for view in views:
            if view["name"] in item["viewports"]:
                result.append({"id": item["id"], "url": by_path[item["route"]],
                               "viewport": view["name"], "width": view["width"],
                               "height": view["height"], "action": "sequence",
                               "kind": item["kind"], "steps": item["steps"],
                               "status": "not_attempted"})
    return result


def frame_path(state, index, phase):
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", state["id"])
            or not re.fullmatch(r"[A-Za-z0-9_-]+", state["viewport"])
            or type(index) is not int or not 1 <= index <= MAX_STEPS
            or phase not in ("before", "loading", "error", "after")):
        raise ValueError("Invalid behavior screenshot identity")
    return f'screenshots/behavior/{state["viewport"]}/{state["id"]}/{index:02d}-{phase}.png'


def visibility(page, selector):
    if selector is None:
        return None
    locator = page.locator("css="+selector)
    count = locator.count()
    if count > 1:
        return None  # ambiguous, not false
    return count == 1 and locator.is_visible()


def assertions(page, step):
    results = {}
    for key, expected in (("expect_visible", True), ("expect_hidden", False)):
        if key in step:
            actual = visibility(page, step[key])
            results[key] = actual is expected
    if "expect_focus" in step:
        loc = page.locator("css="+step["expect_focus"])
        results["expect_focus"] = loc.count() == 1 and loc.evaluate(
            "el=>el.getRootNode()===document && document.activeElement===el")
    if "expect_invalid" in step:
        loc = page.locator("css="+step["expect_invalid"])
        results["expect_invalid"] = loc.count() == 1 and loc.evaluate(
            "el=>!!el.validity && el.willValidate && !el.validity.valid")
    return results


def _safe_form_action(page, step):
    from .interaction_capture import unique_target, SkippedState
    handle = unique_target(page, step["selector"])
    kind = handle.evaluate(FORM_JS)
    fixture = step["fixture"]
    if (kind is None or not handle.is_visible() or
            (fixture != "empty" and fixture != kind)):
        raise SkippedState("Synthetic form field is unsupported or unsafe")
    handle.fill(FIXTURES[fixture], timeout=2000)
    # No field value, label, validation message or HTML retained.
    return {"valid": handle.evaluate("el=>el.validity.valid"),
            "value_missing": handle.evaluate("el=>el.validity.valueMissing")}


def _filter_control(page, step):
    from .interaction_capture import unique_target, SkippedState
    handle = unique_target(page, step["selector"])
    kind = handle.evaluate("""el => {
        if (!el.isConnected || el.getRootNode()!==document ||
            el.matches(':disabled,[readonly],[aria-disabled="true"]') ||
            el.closest('form,a,[role=link],[contenteditable],iframe,object,embed')) return null;
        const marker=[el.id,el.name,el.getAttribute('aria-label'),el.className].join(' ');
        if (/cookie|consent|password|token|secret|payment|checkout|auth|login|subscribe/i.test(marker)) return null;
        if (el.localName==='select' && !el.multiple) return 'select';
        if (el.localName==='input' && el.type==='checkbox') return 'checkbox';
        return null;
    }""")
    if not handle.is_visible():
        raise SkippedState("Filter control not visible")
    if step["action"] == "select_option" and kind == "select":
        index = step["option_index"]
        allowed = handle.evaluate("(el,i)=>!!el.options[i] && !el.options[i].disabled && !el.options[i].closest('optgroup[disabled]')", index)
        if not allowed:
            raise SkippedState("Reviewed option unavailable")
        handle.select_option(index=index, timeout=2000)
        return {"selected_index": handle.evaluate("el=>el.selectedIndex")}
    if step["action"] == "set_checked" and kind == "checkbox":
        handle.set_checked(step["checked"], timeout=2000)
        return {"checked": handle.is_checked()}
    raise SkippedState("Unsupported or unsafe native filter control")


def _inspect_link(page, step, expected):
    from .browser import origin
    from .interaction_capture import unique_target, SkippedState
    handle = unique_target(page, step["selector"])
    href = handle.evaluate("el=>el.localName==='a' && el.getRootNode()===document && !el.hasAttribute('download') ? el.href : null")
    if not href or not handle.is_visible():
        raise SkippedState("Reviewed navigation link not visible")
    try:
        url = urlsplit(href)
        matched = origin(href) == expected and not url.query and not url.fragment and (url.path or "/") == step["destination"]
    except ValueError:
        matched = False
    return {"declared_destination_matched": matched, "navigation_performed": False}


def sequence_target_guard(handle):
    from .interaction_capture import SkippedState
    if not handle.evaluate("""el=>el.isConnected && el.getRootNode()===document &&
        !el.closest('form,a,[role=link],[contenteditable],iframe,object,embed') &&
        !/cookie|consent|onetrust|cookiebot/i.test([el.id,el.className,el.getAttribute("aria-label"),el.innerText].join(" ").slice(0,500))"""):
        raise SkippedState("Unsafe sequence target")


def observe_sequence(page, state, root, expected, result, verify_location,
                     cancelled=lambda: False):
    """Run inside capture_state's guarded session; keep completed phase records."""
    from .interaction_capture import observe, reject_application_crash, StateFailure, SkippedState, unique_target
    deadline = monotonic() + MAX_SECONDS
    records = []
    result["sequence_observations"] = records
    result["sequence_limitations"] = list(LIMITATIONS)

    def check():
        check_cancelled(cancelled)
        verify_location()
        if remaining_ms(deadline) <= 0:
            raise StateFailure("sequence_budget_exhausted", "Sequence budget exhausted")

    def image(index, phase):
        check()
        path = frame_path(state, index, phase)
        record = capture_viewport(page, root, path, min(1500, remaining_ms(deadline)), cancelled)
        try:
            check()
            reject_application_crash(page)
        except Exception:
            if record["status"] == "captured":
                (root / path).unlink(missing_ok=True)
            raise
        return record

    for index, step in enumerate(state["steps"], 1):
        check()
        record = {"index": index, "action": step["action"], "status": "failed",
                  "images": {}, "assertions": {}, "loading_observed": None,
                  "error_observed": None}
        records.append(record)
        record["images"]["before"] = image(index, "before")
        if record["images"]["before"]["status"] != "captured":
            raise StateFailure("sequence_before_unavailable", "Before evidence unavailable")
        action = step["action"]
        reject_application_crash(page)
        if action in ("click", "hover", "focus", "scroll"):
            # Existing scroll engine and target safety checks, with no network
            # exception for scroll inside a mixed sequence.
            legacy = dict(state, action=action, selector=step.get("selector"),
                          scroll_y=step.get("scroll_y"), expect_visible=None,
                          wait_ms=0)
            before, after, _ = observe(page, legacy, cancelled, target_guard=sequence_target_guard, deadline=deadline)
            record.update(before=before, after=after)
        elif action == "key":
            key = step["key"]
            if key not in KEYS:
                raise SkippedState("Unsupported keyboard action")
            # No Enter, Space, printable text or modifier shortcuts.
            # Keyboard events must not operate links, form submit controls,
            # editable content, or sensitive widgets other than safe Tab navigation.
            safe = page.evaluate("""() => {const e=document.activeElement;
                return !e || e===document.body || !e.closest(\'a,form,input,textarea,select,[contenteditable],[role=link],iframe\');}""")
            if key not in ("Tab", "Shift+Tab", "Escape") and not safe:
                raise SkippedState("Unsafe focused keyboard target")
            page.keyboard.press(key)
        elif action == "fill_fixture":
            if state["kind"] != "form":
                raise SkippedState("Form fixture requires declared form sequence")
            record["field_state"] = _safe_form_action(page, step)
        elif action in ("select_option", "set_checked"):
            if state["kind"] != "filters":
                raise SkippedState("Native filter actions require declared filter sequence")
            record["filter_state"] = _filter_control(page, step)
            if (action == "select_option" and record["filter_state"]["selected_index"] != step["option_index"] or
                    action == "set_checked" and record["filter_state"]["checked"] != step["checked"]):
                raise StateFailure("filter_state_not_observed", "Requested native filter state not observed")
        elif action == "inspect_link":
            record["link"] = _inspect_link(page, step, expected)
            if not record["link"]["declared_destination_matched"]:
                raise StateFailure("navigation_destination_mismatch", "Reviewed link destination differs")
        elif action != "observe":
            raise SkippedState("Unsupported behavior action")
        check()
        loading = step.get("loading_selector")
        error = step.get("error_selector")
        # Poll bounded windows; capture first observed loading state, no
        # fabricated spinner or error. Absence means not observed.
        end = min(deadline, monotonic()+step.get("wait_ms", 350)/1000)
        while True:
            check()
            if loading:
                visible = visibility(page, loading)
                if visible is True and record["loading_observed"] is not True:
                    record["loading_observed"] = True
                    record["images"]["loading"] = image(index, "loading")
                elif record["loading_observed"] is None and visible is False:
                    record["loading_observed"] = False
            if error:
                visible = visibility(page, error)
                if visible is True and record["error_observed"] is not True:
                    record["error_observed"] = True
                    record["images"]["error"] = image(index, "error")
                elif record["error_observed"] is None and visible is False:
                    record["error_observed"] = False
            if not remaining_ms(end):
                break
            pause(page, end, cancelled, 100)
        record["assertions"] = assertions(page, step)
        record["images"]["after"] = image(index, "after")
        if (record["images"]["after"]["status"] != "captured"
                or any(i["status"] != "captured" for i in record["images"].values())
                or not all(record["assertions"].values())
                or (step.get("expect_loading") and record["loading_observed"] is not True)
                or (step.get("expect_error") and record["error_observed"] is not True)):
            raise StateFailure("sequence_expectation_failed", "Step evidence or assertion failed")
        record["status"] = "observed"
    return {"sequence_steps": len(records)}, {"sequence_steps": len(records)}, (
        True if any(r["assertions"] for r in records) else None)


def selected_sequence_files(state):
    if "sequence_observations" not in state:
        if state.get("action") == "sequence" and state.get("status") == "captured":
            raise ValueError("Missing captured sequence evidence")
        return {}
    if state.get("action") != "sequence":
        raise ValueError("Sequence evidence on legacy interaction")
    rows = state["sequence_observations"]
    if not isinstance(rows, list) or len(rows) > MAX_STEPS:
        raise ValueError("Invalid sequence observation count")
    steps = state.get("steps", [])
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS or len(rows) > len(steps):
        raise ValueError("Invalid declared sequence steps")
    if state.get("status") == "captured" and len(rows) != len(steps):
        raise ValueError("Incomplete captured sequence")
    files = {}
    for index, row in enumerate(rows, 1):
        if type(row["index"]) is not int or row["index"] != index:
            raise ValueError("Invalid sequence step order")
        if row.get("action") != steps[index-1].get("action") or row.get("status") not in ("observed", "failed"):
            raise ValueError("Invalid sequence observation")
        if state.get("status") == "captured" and row["status"] != "observed":
            raise ValueError("Failed step in captured sequence")
        images = row["images"]
        if not isinstance(images, dict) or len(images) > 4:
            raise ValueError("Invalid sequence image count")
        if row["status"] == "observed" and any(images.get(p, {}).get("status") != "captured" for p in ("before", "after")):
            raise ValueError("Incomplete observed sequence step")
        for phase, image in images.items():
            path = frame_path(state, index, phase)
            if image["status"] == "captured":
                checksum = image.get("sha256", "")
                if (image.get("path") != path or not re.fullmatch(r"[a-f0-9]{64}", checksum)
                        or image.get("quality", {}).get("status") not in ("valid", "warning")):
                    raise ValueError("Invalid sequence screenshot")
                files[path] = checksum
            elif image["status"] != "unavailable" or "path" in image or "sha256" in image:
                raise ValueError("Invalid missing sequence screenshot")
    return files
