"""Deterministic classifier tests independent of browser timing."""
from types import SimpleNamespace

import pytest

from site_transfer import navigation_events as nav

URL = "https://example.com/"


class FakeCDP:
    def __init__(self):
        self.frame = {"id": "main", "loaderId": "blank", "url": "about:blank"}
        self.handlers = {}
        self.detached = False
        self.broken = False

    def send(self, method):
        if self.broken:
            raise RuntimeError("transport failure")
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": dict(self.frame)}}
        assert method == "Page.enable"

    def on(self, name, callback):
        self.handlers[name] = callback

    def emit(self, name, event):
        self.handlers[name](event)

    def detach(self):
        self.detached = True


class FakePage:
    def __init__(self, clock):
        self.clock = clock
        self.main_frame = SimpleNamespace(url="about:blank")
        self.cdp = FakeCDP()
        self.context = SimpleNamespace(new_cdp_session=lambda page: self.cdp)
        self.handlers = {}
        self.pending = []

    @property
    def url(self):
        return self.main_frame.url

    def on(self, name, callback):
        self.handlers[name] = callback

    def remove_listener(self, name, callback):
        del self.handlers[name]

    def wait_for_timeout(self, ms):
        self.clock[0] += ms / 1000
        if self.pending:
            self.pending.pop(0)()

    def pw(self, url=URL):
        self.main_frame.url = url
        self.handlers["framenavigated"](self.main_frame)

    def document(self, loader="one", url=URL):
        self.cdp.frame.update(loaderId=loader, url=url)
        self.cdp.emit("Page.frameNavigated", {"frame": dict(self.cdp.frame)})

    def history(self, url=URL, kind="historyApi"):
        self.cdp.frame["url"] = url
        self.cdp.emit("Page.navigatedWithinDocument", {
            "frameId": "main", "navigationType": kind, "url": url})


def active():
    pass


@pytest.fixture
def setup(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(nav, "monotonic", lambda: clock[0])
    page = FakePage(clock)
    tracker = nav.NavigationEvents(page, URL)
    tracker.begin_visit(10, active)
    page.document()
    page.pw()
    tracker.finish_visit(10, active)
    return page, tracker


@pytest.mark.parametrize("first", ["playwright", "cdp"])
def test_same_url_history_reconciles_both_orders(setup, first):
    page, tracker = setup
    one, two = (page.pw, page.history) if first == "playwright" else (page.history, page.pw)
    one()
    page.pending.append(two)
    tracker.verify(10, active)
    assert tracker.history_count == 1
    assert tracker.pw_count == 2
    assert page.clock[0] > 0
    # A second completed observation cannot be reused as credit.
    page.pw()
    with pytest.raises(nav.NavigationViolation, match="unexpected_navigation") as error:
        tracker.verify(10, active)
    assert error.value.reason == "unmatched_navigation_events"


@pytest.mark.parametrize("kind", ["fragment", "other", None])
def test_unknown_same_document_event_rejected(setup, kind):
    page, tracker = setup
    page.history(kind=kind)
    page.pw()
    with pytest.raises(nav.NavigationViolation):
        tracker.verify(10, active)


@pytest.mark.parametrize("changed", [URL + "?secret=1", URL + "#hash", URL + "other"])
def test_changed_url_then_restored_is_still_rejected(setup, changed):
    page, tracker = setup
    page.history(changed)
    page.pw(changed)
    page.history()
    page.pw()
    assert page.url == URL
    with pytest.raises(nav.NavigationViolation) as error:
        tracker.verify(10, active)
    assert error.value.reason == "unexpected_same_document_event"


def test_unplanned_same_url_commit_rejected(setup):
    page, tracker = setup
    page.document("two")
    page.pw()
    with pytest.raises(nav.NavigationViolation) as error:
        tracker.verify(10, active)
    assert error.value.reason == "unexpected_document_commit"


def test_loader_change_without_event_rejected(setup):
    page, tracker = setup
    page.cdp.frame["loaderId"] = "unknown"
    with pytest.raises(nav.NavigationViolation) as error:
        tracker.verify(10, active)
    assert error.value.reason == "document_identity_changed"


def test_planned_reload_reconciles_delayed_initial_event(setup):
    page, tracker = setup
    tracker.begin_visit(10, active)
    page.pw()
    page.pending.append(lambda: page.document("two"))
    tracker.finish_visit(10, active)
    assert tracker.loader == "two"
    assert tracker.document_count == tracker.pw_count == 1
    tracker.verify(10, active)


def test_subframe_events_do_not_count(setup):
    page, tracker = setup
    page.handlers["framenavigated"](SimpleNamespace(url="https://other.example/"))
    page.cdp.emit("Page.frameNavigated", {"frame": {"id": "sub", "parentId": "main"}})
    page.cdp.emit("Page.navigatedWithinDocument", {"frameId": "sub"})
    tracker.verify(10, active)
    assert tracker.document_count == tracker.pw_count == 1


def test_observer_transport_error_fails_closed(setup):
    page, tracker = setup
    page.cdp.broken = True
    with pytest.raises(nav.NavigationViolation, match="navigation_observer_unavailable"):
        tracker.verify(10, active)


def test_event_limit_fails_closed(setup, monkeypatch):
    page, tracker = setup
    monkeypatch.setattr(nav, "MAX_EVENTS_PER_VISIT", 2)
    for _ in range(2):
        page.history()
        page.pw()
    with pytest.raises(nav.NavigationViolation) as error:
        tracker.verify(10, active)
    assert error.value.reason == "event_limit"


def test_sync_obeys_branch_budget_and_cancellation(setup):
    page, tracker = setup
    page.pw()
    with pytest.raises(nav.NavigationViolation):
        tracker.verify(0.03, active)
    assert page.clock[0] <= 0.03
    class Cancelled(Exception):
        pass
    def cancelled():
        raise Cancelled()
    with pytest.raises(Cancelled):
        tracker.verify(10, cancelled)


def test_close_releases_listener_and_session(setup):
    page, tracker = setup
    tracker.close()
    assert page.handlers == {}
    assert page.cdp.detached
