"""Conservative Chromium navigation classification for cookie lifecycle only."""
from time import monotonic

SYNC_MS = 250
MAX_EVENTS_PER_VISIT = 256


class NavigationViolation(ValueError):
    def __init__(self, reason, code="unexpected_navigation"):
        super().__init__(code)
        self.reason = reason  # fixed internal category; no site data


class NavigationEvents:
    """Reconcile Playwright main-frame events with Chromium CDP commits.

    Only exact-URL History API events with unchanged document identity are
    benign outside an explicit visit. A violation is sticky for this page.
    No navigation is performed by this observer.
    """

    def __init__(self, page, url):
        self.page, self.url = page, url
        self.failure = None
        self.pw_count = self.document_count = self.history_count = 0
        self.visiting = self.started = False
        self.cdp = None
        try:
            self.cdp = page.context.new_cdp_session(page)
            self.cdp.send("Page.enable")
            frame = self._frame()
            self.frame_id, self.loader = frame["id"], frame["loaderId"]
            if not self.frame_id or not self.loader:
                raise ValueError("Missing document identity")
            self.cdp.on("Page.frameNavigated", self._document)
            self.cdp.on("Page.navigatedWithinDocument", self._within)
            page.on("framenavigated", self._playwright)
        except Exception as exc:
            self.close()
            raise NavigationViolation("cdp_setup_failed", "navigation_observer_unavailable") from exc

    def _frame(self):
        return self.cdp.send("Page.getFrameTree")["frameTree"]["frame"]

    @staticmethod
    def _url(frame):
        return frame.get("url", "") + frame.get("urlFragment", "")

    def _fail(self, reason):
        if self.failure is None:
            self.failure = reason

    def _check_failure(self):
        if self.failure is not None:
            raise NavigationViolation(self.failure)
        if max(self.pw_count, self.document_count + self.history_count) > MAX_EVENTS_PER_VISIT:
            self._fail("event_limit")
            raise NavigationViolation(self.failure)

    def _playwright(self, frame):
        if frame == self.page.main_frame:
            self.pw_count += 1
            if frame.url != self.url:
                self._fail("playwright_url_changed")

    def _document(self, event):
        frame = event.get("frame", {})
        if frame.get("parentId") and frame.get("id") != self.frame_id:
            return
        self.document_count += 1
        loader = frame.get("loaderId")
        if (not self.visiting or self.document_count != 1 or
                frame.get("id") != self.frame_id or self._url(frame) != self.url or
                not loader or loader == self.loader):
            self._fail("unexpected_document_commit")
        else:
            self.loader = loader

    def _within(self, event):
        if event.get("frameId") != self.frame_id:
            return
        self.history_count += 1
        if (event.get("navigationType") != "historyApi" or
                event.get("url") != self.url or not self.document_count):
            self._fail("unexpected_same_document_event")

    def begin_visit(self, deadline, check_cancelled):
        if self.started:
            self.verify(deadline, check_cancelled)
        else:
            self._check_failure()
            if self.pw_count or self.document_count or self.history_count:
                raise NavigationViolation("events_before_first_visit")
        self.started = self.visiting = True
        self.pw_count = self.document_count = self.history_count = 0

    def finish_visit(self, deadline, check_cancelled):
        self.verify(deadline, check_cancelled)
        self.visiting = False

    def verify(self, deadline, check_cancelled):
        """Wait only for unmatched events, using the existing branch deadline."""
        end = min(deadline, monotonic() + SYNC_MS / 1000)
        while True:
            check_cancelled()
            self._check_failure()
            if monotonic() >= deadline:
                raise NavigationViolation("branch_deadline", "branch_budget_exhausted")
            try:
                # A CDP round trip also checks current document identity.
                frame = self._frame()
            except Exception as exc:
                raise NavigationViolation("cdp_read_failed", "navigation_observer_unavailable") from exc
            check_cancelled()
            self._check_failure()
            if self.page.url != self.url or self._url(frame) != self.url or frame.get("id") != self.frame_id:
                self._fail("current_url_or_frame_changed")
                raise NavigationViolation(self.failure)
            if self.document_count == 1 and self.pw_count == self.document_count + self.history_count:
                if frame.get("loaderId") != self.loader:
                    self._fail("document_identity_changed")
                    raise NavigationViolation(self.failure)
                if monotonic() >= deadline:
                    raise NavigationViolation("branch_deadline", "branch_budget_exhausted")
                return
            left = int((end - monotonic()) * 1000)
            if left <= 0:
                self._fail("unmatched_navigation_events")
                raise NavigationViolation(self.failure)
            self.page.wait_for_timeout(min(20, left))

    def close(self):
        try:
            self.page.remove_listener("framenavigated", self._playwright)
        except Exception:
            pass
        if self.cdp is not None:
            try:
                self.cdp.detach()
            except Exception:
                pass
