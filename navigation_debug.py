"""Opt-in Chrome navigation diagnostics. No request bodies, answers or credentials logged."""
from collections import Counter, defaultdict, deque
from datetime import datetime
import hashlib
import json
import re
import time
from urllib.parse import urlsplit, parse_qs


def enable_performance_logging(options):
    # Page events only; don't enable network collection.
    options.set_capability("goog:loggingPrefs", {"performance": "ALL"})
    options.add_experimental_option("perfLoggingPrefs", {"enableNetwork": False, "enablePage": True})


def safe_page(url):
    try:
        p = urlsplit(url or "")
        if p.scheme not in {"http", "https"}:
            return (p.scheme if p.scheme in {"about", "file", "data", "chrome"} else "unknown") + ":<redacted>"
        host = p.hostname or "unknown"
        if host == "linkedin.com" or host.endswith(".linkedin.com"):
            if p.path.startswith("/jobs/search"):
                offset = parse_qs(p.query).get("start", ["0"])[0]
                return host + "/jobs/search offset=" + (offset if offset.isdecimal() else "?")
            job = re.search(r"/jobs/view/(?:[^/?#]*-)?(\d+)(?:/|$)", p.path)
            if job:
                return host + "/jobs/view/" + job.group(1)
        # Never record employer paths, query strings, fragments or applicant identifiers.
        return host
    except ValueError:
        return "<redacted>"


def page_key(url):
    return hashlib.sha256((url or "").split("#", 1)[0].encode("utf-8")).hexdigest()


class NavigationDebug:
    TRACKED = {"get", "refresh", "goBack", "goForward", "switchToWindow",
               "newWindow", "close", "clickElement"}
    TIMING = """const n=performance.getEntriesByType('navigation')[0];
        return n ? {origin:performance.timeOrigin,type:n.type,url:location.href} : null;"""

    def __init__(self, driver, path):
        self.driver = driver
        self.path = path
        self.file = open(path, "w", encoding="utf-8")
        self.original = driver.execute
        self.busy = False
        self.closed = False
        self.last_poll = 0
        self.performance_available = True
        self.counters = Counter()
        self.documents = {}
        self.timing_seen = set()
        self.loaders_seen = set()
        self.page_ids = {}
        self.per_page = defaultdict(Counter)
        self.recent = defaultdict(deque)
        self.emit("START navigation diagnostics; URLs redacted, no form data recorded")
        driver.execute = self.execute
        driver._navigation_debug = self
        self.sample()

    def emit(self, message, console=True):
        line = datetime.now().isoformat(timespec="milliseconds") + " | " + message
        try:
            self.file.write(line + "\n")
            self.file.flush()
        except OSError:
            pass
        if console:
            print("[NAV] " + message, flush=True)

    def label(self, url):
        key = page_key(url)
        if key not in self.page_ids:
            self.page_ids[key] = (f"P{len(self.page_ids)+1}", safe_page(url))
        return self.page_ids[key]

    def event(self, kind, url):
        self.counters[kind] += 1
        pid, location = self.label(url)
        self.per_page[pid][kind] += 1
        self.emit(f"{kind} #{self.counters[kind]} | {pid} {location} | page count={self.per_page[pid][kind]}",
                  console=kind in {"CONFIRMED_RELOAD", "SAME_URL_DOCUMENT", "RELOAD_REQUEST"})

    def consume(self, entries):
        for entry in entries:
            try:
                outer = json.loads(entry["message"])
                message = outer["message"]
                method = message["method"]
                p = message.get("params", {})
                view = str(outer.get("webview", ""))
                if method == "Page.frameNavigated":
                    frame = p["frame"]
                    if frame.get("parentId"):
                        continue
                    url = frame.get("url", "")
                    if not url:
                        continue
                    key = (view, frame["id"])
                    loader = frame.get("loaderId")
                    if loader:
                        token = (key, loader)
                        if token in self.loaders_seen:
                            continue
                        self.loaders_seen.add(token)
                    prior = self.documents.get(key)
                    self.documents[key] = page_key(url)
                    self.event("DOCUMENT_LOAD", url)
                    if prior == self.documents[key]:
                        self.event("SAME_URL_DOCUMENT", url)
                        recent = self.recent[(key, prior)]
                        now = time.monotonic()
                        recent.append(now)
                        while recent and now-recent[0] > 30:
                            recent.popleft()
                        if len(recent) == 3:
                            self.emit("WARNING: 3 same-URL document loads within 30 seconds; possible reload loop")
                elif method == "Page.frameRequestedNavigation" and p.get("reason") == "reload":
                    if (view, p.get("frameId")) in self.documents:
                        self.event("RELOAD_REQUEST", p.get("url", ""))
                elif method == "Page.navigatedWithinDocument":
                    if (view, p.get("frameId")) in self.documents:
                        self.event("SAME_DOCUMENT_CHANGE", p.get("url", ""))
            except (KeyError, TypeError, ValueError):
                self.counters["MALFORMED_EVENT"] += 1

    def sample(self):
        if self.busy or self.closed:
            return
        self.busy = True
        self.last_poll = time.monotonic()
        try:
            if self.performance_available:
                try:
                    self.consume(self.driver.get_log("performance"))
                except Exception as exc:
                    self.performance_available = False
                    self.counters["DIAGNOSTIC_ERROR"] += 1
                    self.emit("Page-event logging unavailable (" + type(exc).__name__ + "); using navigation timing only")
            try:
                result = self.driver.execute_script(self.TIMING)
                if result and result.get("origin") is not None:
                    handle = self.driver.current_window_handle
                    key = (handle, result["origin"])
                    if key not in self.timing_seen:
                        self.timing_seen.add(key)
                        if result.get("type") == "reload":
                            self.event("CONFIRMED_RELOAD", result.get("url", ""))
            except Exception:
                # Closing a tab or transitioning to a new document can temporarily
                # leave no executable context. Do not interfere with the runner.
                self.counters["TIMING_UNAVAILABLE"] += 1
        finally:
            self.busy = False

    def execute(self, command, params=None):
        if self.busy or self.closed:
            return self.original(command, params)
        tracked = command in self.TRACKED
        if tracked:
            self.sample()
            self.counters["COMMAND_" + command] += 1
            target = " | " + safe_page((params or {}).get("url", "")) if command == "get" else ""
            self.emit(f"COMMAND {command} #{self.counters['COMMAND_' + command]}{target}",
                      console=command in {"get", "refresh"})
        try:
            return self.original(command, params)
        except Exception as exc:
            self.counters["WEBDRIVER_ERROR"] += 1
            # Do not log exception text or command parameters: they may contain PII.
            self.emit(f"WEBDRIVER_ERROR #{self.counters['WEBDRIVER_ERROR']} | {command} | {type(exc).__name__}")
            raise
        finally:
            if tracked or time.monotonic()-self.last_poll >= 1:
                self.sample()

    def mark(self, action):
        # Callers pass fixed diagnostic labels only, never user-entered answers.
        self.sample()
        self.emit("ACTION " + action)

    def finish(self):
        if self.closed:
            return
        self.sample()
        self.emit("SUMMARY | " + " | ".join(
            f"{key}={self.counters[key]}" for key in (
                "CONFIRMED_RELOAD", "SAME_URL_DOCUMENT", "DOCUMENT_LOAD",
                "RELOAD_REQUEST", "SAME_DOCUMENT_CHANGE", "COMMAND_get",
                "COMMAND_refresh", "COMMAND_switchToWindow", "COMMAND_newWindow",
                "WEBDRIVER_ERROR", "DIAGNOSTIC_ERROR", "TIMING_UNAVAILABLE")))
        for pid, location in self.page_ids.values():
            counts = self.per_page[pid]
            if counts:
                self.emit(f"PAGE TOTALS | {pid} {location} | " + " | ".join(
                    f"{k}={v}" for k,v in sorted(counts.items())), console=False)
        self.closed = True
        self.driver.execute = self.original
        self.file.close()


def mark_navigation(driver, action):
    diagnostic = getattr(driver, "_navigation_debug", None)
    if isinstance(diagnostic, NavigationDebug):
        diagnostic.mark(action)
