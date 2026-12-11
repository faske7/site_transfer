"""Opt-in consent lifecycle inside Capture's existing Chromium/guard.

Only reviewed CMP controls, ephemeral contexts, bounded observations.
Never export cookie values, storage state, request URLs or headers.
"""
import hashlib
import re
from time import monotonic, time
from urllib.parse import urlsplit

from .browser import origin
from .cookie_consent import CONTROL_JS, ROOT_JS, handle_cookie_consent, _roots
from .cookie_discovery import (DiscoveryUnavailable, CHECKBOX_JS, main_document, same,
    find_button, find_scope, preference_scope, discover_categories, REOPEN_ROOTS)
from .consent_observation import ConsentObservation
from .cookie_evidence import capture_viewport, inspect_banner
from .page_readiness import check_cancelled, remaining_ms, pause
from .pipeline import CaptureCancelled
from .navigation_events import NavigationEvents, NavigationViolation

BRANCHES = ("reject", "accept", "custom")
PHASES = (
    "fresh", "preferences_open", "categories_selected", "choice",
    "reload", "reload_preferences", "revisit", "revisit_preferences",
    "withdraw", "withdraw_reload", "withdraw_preferences",
)
MAX_REQUESTS = 10000
BRANCH_SECONDS = 60
LIMITATIONS = [
    "Only declared optional script URLs; unclassified scripts and inline execution are not verified.",
    "Custom category-to-script mapping is not established; mixed choices do not prove selective script blocking.",
    "Cookie expiry samples do not establish localStorage retention or declared retention policy.",
    "Requests are attempts, not proof of script execution or absence of tracking.",
    "Cookie metadata is sampled for reviewed names only; no values or storage state exported.",
    "Revisit uses a new page in the same ephemeral context, not browser restart.",
    "Only reviewed main-document controls; no forms, iframes, cross-origin navigation or custom action navigation.",
    "Observation windows are bounded; late behavior and retention over real time are not verified.",
]


class LifecycleError(ValueError):
    pass


def lifecycle_path(url, viewport, branch, phase):
    if (not re.fullmatch(r"[A-Za-z0-9_-]+", viewport)
            or branch not in BRANCHES or phase not in PHASES):
        raise ValueError("Invalid lifecycle screenshot identity")
    return ("screenshots/cookie-consent/lifecycle/" + viewport + "/" +
            hashlib.sha256(url.encode()).hexdigest() + "/" + branch + "/" + phase + ".png")


def script_key(url):
    parsed = urlsplit(url)
    return origin(url), parsed.path or "/"


class ScriptObserver:
    def __init__(self, urls, necessary=()):
        self.keys = {script_key(url): str(i + 1) for i, url in enumerate(urls)}
        self.necessary = {script_key(url) for url in necessary}
        self.reset()

    def reset(self):
        self.count = 0
        self.unknown = 0
        self.necessary_count = 0
        self.optional = {}
        self.truncated = False

    def request(self, request):
        if request.resource_type != "script":
            return
        if self.count >= MAX_REQUESTS:
            self.truncated = True
            return
        self.count += 1
        try:
            destination = script_key(request.url)
        except ValueError:
            destination = None
        key = self.keys.get(destination)
        if key is None:
            if destination in self.necessary:
                self.necessary_count += 1
            else:
                self.unknown += 1
        else:
            self.optional[key] = self.optional.get(key, 0) + 1

    def report(self, expect_none):
        count = sum(self.optional.values())
        return {"script_requests": self.count, "unclassified": self.unknown,
                "declared_necessary": self.necessary_count,
                "optional_by_config_index": dict(self.optional), "truncated": self.truncated,
                "expected_no_optional": expect_none,
                "result": ("optional_request_observed" if count and expect_none else
                           "inconclusive" if not self.keys or self.truncated or self.unknown else
                           "no_declared_optional_request_observed" if expect_none else "observed_only"),
                "execution_verified": False}


def cookie_metadata(context, url, names):
    """Read only reviewed cookie metadata; never retain or serialize values."""
    result = []
    cookies = context.cookies([url])
    now = time()
    for i, name in enumerate(names, 1):
        matches = [c for c in cookies if c.get("name") == name]
        durations = []
        for cookie in matches[:8]:
            expiry = cookie.get("expires", -1)
            durations.append({"session": expiry <= 0,
                              "remaining_seconds": max(0, int(expiry - now)) if expiry > 0 else None})
        result.append({"config_index": i, "present": bool(matches),
                       "matches": len(matches), "expiration": durations})
    return result


def _unique_visible(page, selector, deadline, cancelled):
    locator = page.locator(selector)
    while remaining_ms(deadline):
        check_cancelled(cancelled)
        count = locator.count()
        if count > 1:
            raise LifecycleError("ambiguous_control_or_root")
        if count == 1 and locator.is_visible():
            handle = locator.element_handle(timeout=min(1000, remaining_ms(deadline)))
            if handle is not None:
                return handle
        pause(page, deadline, cancelled, 100)
    raise LifecycleError("reviewed_control_unavailable")


def _root(page, selector, deadline, cancelled):
    root = _unique_visible(page, selector, deadline, cancelled)
    if not root.evaluate(ROOT_JS):
        raise LifecycleError("unrecognized_consent_root")
    return root


def _control(root, selector, checkbox=False):
    matches = root.query_selector_all(selector)
    if len(matches) != 1 or not matches[0].is_visible():
        raise LifecycleError("ambiguous_or_hidden_control")
    control = matches[0]
    if checkbox:
        safe = control.evaluate(CHECKBOX_JS)
    else:
        safe = control.evaluate(CONTROL_JS) and control.evaluate("el => el.getRootNode()===document")
    if not safe or not root.evaluate("(root,el)=>root.isConnected&&el.isConnected&&root.contains(el)", control):
        raise LifecycleError("unsafe_control")
    return control


def _visible(page, selector):
    locator = page.locator(selector)
    if locator.count() > 1:
        raise LifecycleError("ambiguous_banner")
    return locator.count() == 1 and locator.is_visible()


def capture_lifecycle(browser, context_factory, viewport, expected, root, url,
                      consent_config, branch, cancelled, *, original_store=None, capture_unrecognized=False):
    cfg = consent_config["lifecycle"]
    automatic = cfg.get("mode") == "automatic"
    privacy = ConsentObservation(expected) if automatic else None
    deadline = monotonic() + BRANCH_SECONDS
    row = {"url": url, "viewport": viewport["name"], "branch": branch,
           "status": "partial", "steps": [], "limitations": list(LIMITATIONS),
           "storage_metadata_status": "sampled_when_available" if cfg.get("cookie_names") else "not_configured"}
    if automatic:
        row.update(mode="automatic", discovery_gaps=[],
                   storage_metadata_status="redacted_context_sample",
                   limitations=list(LIMITATIONS)+[
                       "Automatic category labels are UI observations, not verified legal classifications.",
                       "Anonymous storage and script aliases are scoped to one branch; no cross-context identity.",
                       "Only supported main-document controls are exercised; unknown controls remain gaps."])
    gate = {"scroll_read_only": True}
    observer = ScriptObserver(cfg.get("optional_scripts", []), cfg.get("necessary_scripts", []))
    context = None
    page = None
    popups = []
    navigation = None

    def check_active():
        check_cancelled(cancelled)

    def budget(cap=4000):
        check_cancelled(cancelled)
        left = min(cap, remaining_ms(deadline))
        if left <= 0:
            raise LifecycleError("branch_budget_exhausted")
        return left

    def popup(other):
        popups.append(True)
        other.close()

    def new_page():
        nonlocal navigation
        p = context.new_page()
        if original_store is not None:
            original_store.attach(p, url, viewport["name"], "cookie:"+branch)
        p.on("popup", popup)
        navigation = NavigationEvents(p, url)
        return p

    def verify_guard():
        if page.url != url or popups or gate.get("navigation_attempted"):
            raise LifecycleError("unexpected_navigation")

    def verify_location():
        verify_guard()
        navigation.verify(deadline, check_active)
        verify_guard()

    def close_page():
        verify_location()
        navigation.close()
        page.close()

    def visit(reload=False):
        if reload:
            verify_location()
        navigation.begin_visit(deadline, check_active)
        if popups or gate.get("navigation_attempted"):
            raise LifecycleError("unexpected_navigation")
        gate["scroll_read_only"] = False
        try:
            response = (page.reload(wait_until="domcontentloaded", timeout=budget(12000)) if reload else
                        page.goto(url, wait_until="domcontentloaded", timeout=budget(12000)))
            if (response is None or response.status >= 400 or page.url != url
                    or response.request.redirected_from is not None or popups):
                raise LifecycleError("visit_failed_or_redirected")
        finally:
            gate["scroll_read_only"] = True
        # The planned document commit and any same-URL History API events
        # must reconcile; never discard a delayed event at this boundary.
        navigation.finish_visit(deadline, check_active)
        verify_guard()

    def wait_observation():
        end = monotonic() + budget(cfg.get("observe_ms", 800)) / 1000
        while remaining_ms(end):
            pause(page, end, cancelled, 100)
        verify_location()

    def button(root_selector, selector):
        scope = _root(page, root_selector, monotonic() + budget(3000)/1000, cancelled)
        control = _control(scope, selector)
        verify_location()
        control.click(timeout=budget(2000), no_wait_after=True)
        verify_location()

    def categories():
        scope = _root(page, cfg["preferences_root"], monotonic() + budget(3000)/1000, cancelled)
        return [bool(_control(scope, c["selector"], checkbox=True).is_checked())
                for c in cfg["categories"]]

    def snapshot(phase, *, expect_none=False, expected_categories=None, observed_categories=None,
                 banner_expected=None, banner_visible=None, component=None):
        wait_observation()
        if banner_expected is not None:
            banner_visible = bool(auto_banner(required=False)) if automatic else _visible(page, consent_config["banner_selector"])
        if expected_categories is not None:
            observed_categories = (auto_category_states(preference_scope(page)) if automatic
                                   else categories())
        image = capture_viewport(page, root, lifecycle_path(url, viewport["name"], branch, phase),
                                 budget(1500), cancelled)
        verify_location()
        network = observer.report(expect_none)
        checks = {"banner_expected": banner_expected, "banner_visible": banner_visible,
                  "categories_expected": expected_categories, "categories_observed": observed_categories}
        passed = ((banner_expected is None or banner_expected == banner_visible) and
                  (expected_categories is None or expected_categories == observed_categories) and
                  image["status"] == "captured" and
                  network["result"] != "optional_request_observed")
        row["steps"].append({"phase": phase, "status": "observed" if passed else "failed",
                             "checks": checks, "image": image, "network": network,
                             "cookies": cookie_metadata(context, url, cfg.get("cookie_names", []))})
        if automatic:
            step = row["steps"][-1]
            if component is not None:
                step["component"] = component
            step["observation"] = privacy.snapshot(context, page, url)
            verify_location()
            privacy.reset()
        observer.reset()
        if not passed:
            raise LifecycleError("state_assertion_or_evidence_failed")

    def pre_choice_check(_budget=None):
        verify_location()
        row["pre_choice_network"] = observer.report(True)
        if automatic:
            row["pre_choice_observation"] = privacy.snapshot(context,page,url)
            verify_location()
            privacy.reset()
        observer.reset()
        if row["pre_choice_network"]["result"] == "optional_request_observed":
            raise LifecycleError("optional_request_before_choice")

    def reopen(phase, desired, expect_none):
        button(cfg["reopen_root"], cfg["reopen_control"])
        snapshot(phase, expect_none=expect_none, expected_categories=desired)

    def auto_banner(required=True):
        roots, ambiguous = _roots(page, expected, consent_config)
        if ambiguous or len(roots)>1:
            raise LifecycleError("ambiguous_banner")
        if not roots:
            if required:
                raise DiscoveryUnavailable("missing_banner")
            return None
        if not main_document(roots[0]):
            raise DiscoveryUnavailable("unsupported_banner_scope")
        return roots[0]

    def await_discovery(find):
        end = monotonic() + budget(3000)/1000
        while remaining_ms(end):
            check_cancelled(cancelled)
            verify_location()
            try:
                return find()
            except DiscoveryUnavailable as exc:
                if not str(exc).startswith("missing_"):
                    raise
                code = str(exc)
            pause(page, end, cancelled, 100)
        raise DiscoveryUnavailable(locals().get("code","discovery_timeout"))

    def component(scope):
        return inspect_banner(scope, consent_config, budget(1000), cancelled)

    def auto_category_states(scope):
        return {k:bool(node.is_checked()) for k,node in discover_categories(scope).items()}

    def click_discovered(scope, kind, target, rediscover=None):
        verify_location()
        if rediscover is not None:
            new_scope, new_target = rediscover()
            if not same(scope,new_scope) or not same(target,new_target):
                raise DiscoveryUnavailable("changed_"+kind+"_scope")
        if not same(target,find_button(scope,kind)):
            raise DiscoveryUnavailable("changed_"+kind)
        verify_location()
        target.click(timeout=budget(2000),no_wait_after=True)
        verify_location()

    def open_automatic_preferences(phase, expected_states, expect_none):
        try:
            scope, target = await_discovery(lambda:find_scope(page,REOPEN_ROOTS,"preferences"))
        except DiscoveryUnavailable as exc:
            row["discovery_gaps"].append(str(exc))
            return None
        click_discovered(scope,"preferences",target,
                         lambda:find_scope(page,REOPEN_ROOTS,"preferences"))
        try:
            prefs = await_discovery(lambda:preference_scope(page))
        except DiscoveryUnavailable as exc:
            row["discovery_gaps"].append(str(exc))
            return None
        report = component(prefs)
        if report["status"] != "observed":
            row["discovery_gaps"].append("preference_component_unavailable")
            snapshot(phase,expect_none=expect_none,component=report)
            return None
        try:
            observed = auto_category_states(prefs)
        except DiscoveryUnavailable as exc:
            row["discovery_gaps"].append(str(exc))
            snapshot(phase,expect_none=expect_none,component=report)
            return None
        # Accept/reject expectations concern recognized labels only. For
        # custom, preserve the exact declared-by-observation category set.
        labels = sorted(observed)
        if "observed_category_labels" in row and row["observed_category_labels"] != labels:
            row["discovery_gaps"].append("category_set_changed")
            snapshot(phase,expect_none=expect_none,observed_categories=observed,component=report)
            return None
        row["observed_category_labels"] = labels
        desired_states = (dict.fromkeys(observed,expected_states)
                          if isinstance(expected_states,bool) else expected_states)
        snapshot(phase,expect_none=expect_none,expected_categories=desired_states,
                 component=report)
        return prefs

    def auto_flow():
        try:
            banner = await_discovery(auto_banner)
        except (DiscoveryUnavailable, LifecycleError) as exc:
            # Dedicated cookie diagnostics retain an unverified fresh view even
            # if no unique supported banner was identified. Never click it.
            if capture_unrecognized and str(exc) in ("missing_banner", "ambiguous_banner", "unsupported_banner_scope"):
                try:
                    snapshot("fresh", expect_none=True,
                             component={"status": "unavailable", "code": str(exc)})
                except CaptureCancelled:
                    raise
                except Exception:
                    pass
                if row["steps"]:
                    row["steps"][-1]["status"] = "failed"
            raise
        report = component(banner)
        snapshot("fresh",expect_none=True,banner_expected=True,component=report)
        if report["status"] != "observed":
            raise DiscoveryUnavailable("pre_consent_component_unavailable")
        desired_states = branch == "accept"
        expect_none = branch == "reject"
        if branch == "custom":
            scope = auto_banner()
            if not same(banner,scope):
                raise DiscoveryUnavailable("banner_changed_after_analysis")
            target = find_button(scope,"preferences")
            click_discovered(scope,"preferences",target,
                lambda:(current := auto_banner(),find_button(current,"preferences")))
            prefs = await_discovery(lambda:preference_scope(page))
            report = component(prefs)
            try:
                initial = discover_categories(prefs)
            except DiscoveryUnavailable:
                snapshot("preferences_open",expect_none=True,component=report)
                raise
            snapshot("preferences_open",expect_none=True,component=report,
                     observed_categories={key:bool(node.is_checked()) for key,node in initial.items()})
            if report["status"] != "observed":
                raise DiscoveryUnavailable("preference_component_unavailable")
            row["observed_category_labels"] = sorted(initial)
            # A custom choice needs both an enabled and a disabled optional
            # category; never guess the semantics of unknown controls.
            if len(initial)<2:
                raise DiscoveryUnavailable("mixed_categories_unavailable")
            desired_states = {key:i==0 for i,key in enumerate(initial)}
            row["automatic_custom_choice"] = desired_states
            for key, enabled in desired_states.items():
                verify_location()
                current_scope = preference_scope(page)
                if not same(prefs,current_scope):
                    raise DiscoveryUnavailable("preferences_changed")
                current = discover_categories(current_scope)
                if set(current)!=set(initial) or not same(current[key],initial[key]):
                    raise DiscoveryUnavailable("category_identity_changed")
                if current[key].is_checked()!=enabled:
                    current[key].click(timeout=budget(2000),no_wait_after=True)
                    verify_location()
            report = component(prefs)
            snapshot("categories_selected",expect_none=True,
                     expected_categories=desired_states,component=report)
            if report["status"] != "observed":
                raise DiscoveryUnavailable("preference_component_unavailable")
            pre_choice_check()
            click_discovered(prefs,"save",find_button(prefs,"save"),
                lambda:(current := preference_scope(page),find_button(current,"save")))
            expect_none = False
        else:
            options = dict(consent_config,strategy="accept_all" if branch=="accept" else "reject_optional",
                           timeout_ms=budget(6000))
            options.pop("selectors",None)
            def verify_inspected(root,_budget):
                if not same(banner,root):
                    raise LifecycleError("banner_changed_after_analysis")
                verify_location()
            result = handle_cookie_consent(page,expected,options,cancelled,
                                          before_click=pre_choice_check,inspect_root=verify_inspected)
            row["preflight"] = {"status":result["status"],"code":result["code"]}
            verify_location()
            if result["status"]!="dismissed":
                raise LifecycleError("preflight_choice_unverified")
        snapshot("choice",expect_none=expect_none,banner_expected=False)
        visit(reload=True)
        snapshot("reload",expect_none=expect_none,banner_expected=False)
        open_automatic_preferences("reload_preferences",desired_states,expect_none)
        close_page()
        return desired_states,expect_none

    desired = [branch == "accept" if branch != "custom" else c["custom_enabled"]
               for c in cfg.get("categories",[])]
    no_optional = not any(desired)
    try:
        if automatic and cfg.get("allow_accept_all") is not True:
            raise LifecycleError("automatic_lifecycle_not_authorized")
        context = context_factory(browser, viewport, expected, network_gate=gate)
        context.on("request", observer.request)
        if automatic:
            context.on("request",privacy.request)
        page = new_page()
        visit()
        if automatic:
            desired_states,expect_none = auto_flow()
            page = new_page()
            visit()
            snapshot("revisit",expect_none=expect_none,banner_expected=False)
            prefs = open_automatic_preferences("revisit_preferences",desired_states,expect_none)
            if branch=="accept":
                if prefs is None:
                    row["discovery_gaps"].append("withdraw_preferences_unavailable")
                else:
                    try:
                        target = find_button(prefs,"withdraw")
                    except DiscoveryUnavailable as exc:
                        row["discovery_gaps"].append(str(exc))
                    else:
                        row["pre_withdraw_network"] = observer.report(False)
                        row["pre_withdraw_observation"] = privacy.snapshot(context,page,url)
                        verify_location()
                        privacy.reset()
                        observer.reset()
                        click_discovered(prefs,"withdraw",target,
                            lambda:(current := preference_scope(page),find_button(current,"withdraw")))
                        snapshot("withdraw",expect_none=True,banner_expected=False)
                        visit(reload=True)
                        snapshot("withdraw_reload",expect_none=True,banner_expected=False)
                        open_automatic_preferences("withdraw_preferences",False,True)
            verify_location()
            row["status"] = "partial" if row["discovery_gaps"] else "observed"
            row["code"] = "automatic_discovery_incomplete" if row["discovery_gaps"] else "bounded_ui_sequence_observed"
        else:
            # Wait for explicitly reviewed banner before first screenshot.
            _unique_visible(page, consent_config["banner_selector"], monotonic()+budget(4000)/1000, cancelled)
            snapshot("fresh", expect_none=True, banner_expected=True)
            if branch == "custom":
                button(consent_config["banner_selector"], cfg["open_preferences"])
                snapshot("preferences_open", expect_none=True, observed_categories=categories())
                for c in cfg["categories"]:
                    scope = _root(page, cfg["preferences_root"], monotonic()+budget(3000)/1000, cancelled)
                    control = _control(scope, c["selector"], checkbox=True)
                    if control.is_checked() != c["custom_enabled"]:
                        verify_location()
                        control.click(timeout=budget(2000), no_wait_after=True)
                        verify_location()
                snapshot("categories_selected", expect_none=True, expected_categories=desired)
                pre_choice_check()
                button(cfg["preferences_root"], cfg["save_preferences"])
            else:
                # Reuse the original guarded consent handler; custom action navigation
                # stays blocked, including automatic document reload in this mode.
                options = dict(consent_config, strategy="accept_all" if branch == "accept" else "reject_optional",
                               detect_automatically=False, timeout_ms=budget(6000))
                options.pop("selectors", None)
                result = handle_cookie_consent(page, expected, options, cancelled, before_click=pre_choice_check)
                row["preflight"] = {"status": result["status"], "code": result["code"]}
                verify_location()
                if result["status"] != "dismissed":
                    raise LifecycleError("preflight_choice_unverified")
            snapshot("choice", expect_none=no_optional, banner_expected=False)
            visit(reload=True)
            snapshot("reload", expect_none=no_optional, banner_expected=False)
            reopen("reload_preferences", desired, no_optional)
            close_page()
            page = new_page()
            visit()
            snapshot("revisit", expect_none=no_optional, banner_expected=False)
            reopen("revisit_preferences", desired, no_optional)
            if branch == "accept":
                row["pre_withdraw_network"] = observer.report(False)
                observer.reset()
                button(cfg["preferences_root"], cfg["withdraw_control"])
                snapshot("withdraw", expect_none=True, banner_expected=False)
                visit(reload=True)
                snapshot("withdraw_reload", expect_none=True, banner_expected=False)
                reopen("withdraw_preferences", [False]*len(desired), True)
            verify_location()
            row["status"] = "observed"
            row["code"] = "bounded_ui_sequence_observed"
    except CaptureCancelled:
        raise
    except DiscoveryUnavailable as exc:
        if automatic:
            row["discovery_gaps"].append(str(exc))
        row["code"] = str(exc)
    except (LifecycleError, NavigationViolation) as exc:
        row["code"] = str(exc)
    except Exception:
        row["code"] = "lifecycle_observation_failed"
    finally:
        if navigation is not None:
            navigation.close()
        if context is not None:
            context.close()
    observations = [step["network"] for step in row["steps"]]
    if "pre_choice_network" in row:
        observations.append(row["pre_choice_network"])
    negatives = [item for item in observations if item["expected_no_optional"]]
    row["network_status"] = ("optional_request_observed" if any(item["result"] == "optional_request_observed" for item in negatives)
                             else "inconclusive" if row["status"] != "observed" or not negatives or any(item["result"] == "inconclusive" for item in negatives)
                             else "no_declared_optional_request_observed")
    return row


def selected_lifecycle_files(manifest):
    """Select only registry-backed, fixed-phase screenshots from first route."""
    rows = manifest.get("cookie_lifecycle", [])
    if not isinstance(rows, list) or len(rows) > 6:
        raise ValueError("Invalid lifecycle branch count")
    files, seen = {}, set()
    routes = manifest.get("routes", [])
    for row in rows:
        url, viewport, branch = row["url"], row["viewport"], row["branch"]
        identity = (url, viewport, branch)
        if not routes or url != routes[0] or identity in seen or branch not in BRANCHES:
            raise ValueError("Invalid lifecycle branch scope")
        seen.add(identity)
        steps = row["steps"]
        if not isinstance(steps, list) or len(steps) > len(PHASES):
            raise ValueError("Invalid lifecycle steps")
        phases = set()
        for step in steps:
            phase = step["phase"]
            path = lifecycle_path(url, viewport, branch, phase)
            if phase in phases:
                raise ValueError("Duplicate lifecycle phase")
            phases.add(phase)
            image = step["image"]
            if image["status"] == "captured":
                sha = image.get("sha256", "")
                if (image.get("path") != path or not re.fullmatch(r"[a-f0-9]{64}", sha)
                        or image.get("quality", {}).get("status") not in ("valid", "warning")):
                    raise ValueError("Invalid lifecycle screenshot")
                files[path] = sha
            elif image["status"] != "unavailable" or "path" in image or "sha256" in image:
                raise ValueError("Invalid missing lifecycle screenshot")
    return files
