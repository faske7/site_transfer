"""Bounded, redacted consent storage and request observations.

Identity aliases are local to one ephemeral browser context, not comparable
across branches. No raw URLs, cookie names/values, storage keys or payloads.
"""
from time import time
from .browser import origin
from urllib.parse import urlsplit

MAX_REQUESTS = 10000
MAX_IDENTITIES = 128
TYPES = {"document","stylesheet","image","media","font","script","xhr","fetch",
         "eventsource","websocket","manifest","texttrack","other"}


class ConsentObservation:
    def __init__(self, expected):
        self.expected = expected
        self.scripts = {}
        self.cookies = {}
        self.reset()

    def reset(self):
        self.count = 0
        self.by_type = {}
        self.by_script = {}
        self.request_truncated = False

    def request(self, request):
        if self.count >= MAX_REQUESTS:
            self.request_truncated = True
            return
        self.count += 1
        kind = request.resource_type
        kind = kind if kind in TYPES else "other"
        try:
            key = (origin(request.url),urlsplit(request.url).path or "/")
            scope = "same_origin" if key[0] == self.expected else "other_origin"
        except (ValueError, TypeError):
            scope, key = "unknown", None
        bucket = self.by_type.setdefault(kind, {})
        bucket[scope] = bucket.get(scope, 0) + 1
        if kind == "script" and key is not None:
            if key not in self.scripts:
                if len(self.scripts) >= MAX_IDENTITIES:
                    self.request_truncated = True
                    return
                self.scripts[key] = str(len(self.scripts)+1)
            alias = self.scripts[key]
            self.by_script[alias] = self.by_script.get(alias, 0)+1

    def network(self):
        return {"request_attempts":self.count,
                "by_type_and_origin":{k:dict(v) for k,v in self.by_type.items()},
                "script_attempts_by_context_alias":dict(self.by_script),
                "truncated":self.request_truncated,
                "classification":"unclassified_observations",
                "execution_verified":False}

    def storage(self, context, page, url):
        result = {"status":"observed", "cookies":[], "truncated":False,
                  "identity_scope":"one_ephemeral_context"}
        try:
            cookies = context.cookies([url])
            result["truncated"] = len(cookies) > MAX_IDENTITIES
            now = time()
            for item in cookies[:MAX_IDENTITIES]:
                identity = (item.get("name"),item.get("domain"),item.get("path"),item.get("partitionKey"))
                if identity not in self.cookies:
                    if len(self.cookies) >= MAX_IDENTITIES:
                        result["truncated"] = True
                        continue
                    self.cookies[identity] = str(len(self.cookies)+1)
                expiry = item.get("expires",-1)
                same_site = item.get("sameSite")
                result["cookies"].append({
                    "alias":self.cookies[identity], "session":expiry<=0,
                    "remaining_seconds":max(0,int(expiry-now)) if expiry>0 else None,
                    "secure":item.get("secure") is True,
                    "http_only":item.get("httpOnly") is True,
                    "same_site":same_site if same_site in ("Strict","Lax","None") else None})
        except Exception:
            result["status"] = "partial"
        try:
            counts = page.evaluate("""() => {
                const count = key => {try {return Math.min(window[key].length,10000)}
                                    catch {return null}};
                return {local_storage_entries:count('localStorage'),
                        session_storage_entries:count('sessionStorage')};
            }""")
            result.update(counts)
            if any(value is None for value in counts.values()):
                result["status"] = "partial"
            if any(value == 10000 for value in counts.values()):
                result["truncated"] = True
        except Exception:
            result["status"] = "partial"
        return result

    def snapshot(self, context, page, url):
        return {"network":self.network(),"storage":self.storage(context,page,url)}
