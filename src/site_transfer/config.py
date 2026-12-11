"""Read and validate the versioned configuration without network access."""
import json
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator


class ConfigError(ValueError):
    """Invalid or unreadable configuration."""


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ConfigError(f"Non-standard JSON constant: {value}")


def _validate_url(url):
    if any(ch.isspace() or ord(ch) < 32 for ch in url) or "\\" in url:
        raise ConfigError("source.url must not contain whitespace or backslashes")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise ConfigError("source.url is malformed") from exc
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.fragment or port == 0):
        raise ConfigError("source.url must be an HTTP(S) URL without credentials or fragment")


def load_config(path: Path | str) -> dict:
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"),
                            object_pairs_hook=_unique_keys,
                            parse_constant=_invalid_constant)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Cannot read configuration: {exc}") from exc
    return validate_config(config)


def validate_config(config: object) -> dict:
    """Validate an already decoded JSON value for CLI and API callers."""
    schema = json.loads(files("site_transfer").joinpath("resources", "transfer.schema.json").read_text(encoding="utf-8"))
    error = next(Draft202012Validator(schema).iter_errors(config), None)
    if error:
        location = ".".join(map(str, error.absolute_path)) or "<root>"
        # Do not echo entire values; configuration must not contain secrets.
        raise ConfigError(f"Invalid configuration at {location} ({error.validator})")
    _validate_url(config["source"]["url"])
    consent = config.get("browser", {}).get("cookie_consent", {})
    if consent.get("capture_evidence") and (not consent.get("enabled") or consent.get("strategy") == "disabled"):
        raise ConfigError("Cookie evidence requires enabled cookie consent preflight")
    approvals = config.get("assets", {}).get("social_original_approvals", [])
    digests = [entry["sha256"] for entry in approvals]
    if len(digests) != len(set(digests)):
        raise ConfigError("Social original approvals must have unique SHA-256 values")
    if any(not entry["attribution"].strip() or any(ord(c) < 32 or ord(c) == 127 for c in entry["attribution"]) for entry in approvals):
        raise ConfigError("Social original attribution must be nonempty single-line text")
    if config.get("assets", {}).get("original_files", {}).get("enabled"):
        from .original_assets import validate_grants
        try:
            validate_grants(config)
        except ValueError as exc:
            raise ConfigError("Invalid original asset authorization or scope") from exc
    names = [v["name"] for v in config.get("viewports", [])]
    if len(names) != len(set(names)):
        raise ConfigError("Viewport names must be unique")
    lifecycle = consent.get("lifecycle", {})
    if lifecycle.get("enabled"):
        automatic = lifecycle.get("mode") == "automatic"
        if not consent.get("enabled") or consent.get("strategy") == "disabled":
            raise ConfigError("Lifecycle requires enabled preflight")
        if automatic:
            if not consent.get("capture_evidence") or consent.get("strategy") == "manual_selector":
                raise ConfigError("Automatic lifecycle requires capture_evidence and a standard consent strategy")
        elif not consent.get("banner_selector"):
            raise ConfigError("Manual lifecycle requires reviewed banner selector")
        if not set(lifecycle["viewports"]).issubset(set(names or ["desktop", "mobile"])):
            raise ConfigError("Lifecycle references unknown viewport")
        selectors = [c["selector"] for c in lifecycle.get("categories", [])]
        if len(selectors) != len(set(selectors)):
            raise ConfigError("Lifecycle category selectors must be unique")
        classified = set()
        for url in lifecycle.get("optional_scripts", []) + lifecycle.get("necessary_scripts", []):
            _validate_url(url)
            parsed = urlsplit(url)
            if parsed.query or parsed.port not in (None, 80 if parsed.scheme == "http" else 443):
                raise ConfigError("Script URLs must omit query and use default ports")
            key = (parsed.scheme, parsed.hostname.lower(), parsed.path or "/")
            if key in classified:
                raise ConfigError("Script classification must be unique")
            classified.add(key)
    scenarios = config.get("interactions", {}).get("scenarios", [])
    sequences = config.get("interactions", {}).get("sequences", [])
    if scenarios or sequences:
        from .discovery import seed_routes
        ids = [s["id"] for s in scenarios + sequences]
        if len(ids) != len(set(ids)):
            raise ConfigError("Interaction scenario IDs must be unique")
        if not config["interactions"].get("enabled", True):
            raise ConfigError("Enable interactions before declaring scenarios")
        allowed_views = set(names or ["desktop", "mobile"])
        try:
            routes, _ = seed_routes(config)
        except ValueError as exc:
            raise ConfigError("Interaction scenarios require default HTTP(S) ports") from exc
        allowed_routes = {urlsplit(url).path or "/" for url in routes}
        for scenario in scenarios + sequences:
            if scenario["route"] not in allowed_routes:
                raise ConfigError("Interaction scenario route must be an explicit seed within the capture limit")
            if not set(scenario.get("viewports", allowed_views)).issubset(allowed_views):
                raise ConfigError("Interaction scenario references an unknown viewport")
    if sequences:
        from .behavior_sequence import MAX_ATTEMPTS, MAX_ACTIONS
        if (sum(len(s["viewports"]) for s in sequences) > MAX_ATTEMPTS or
                sum(len(s["steps"]) * len(s["viewports"]) for s in sequences) > MAX_ACTIONS):
            raise ConfigError("Behavior sequence budget exceeded")
        for sequence in sequences:
            for step in sequence["steps"]:
                if step["action"] == "fill_fixture" and sequence["kind"] != "form":
                    raise ConfigError("Synthetic fixture requires form sequence")
                if step["action"] in ("select_option", "set_checked") and sequence["kind"] != "filters":
                    raise ConfigError("Native filter controls require filter sequence")
                if step["action"] == "inspect_link" and step["destination"] not in allowed_routes:
                    raise ConfigError("Navigation destination must be an explicit seed within the capture limit")
    timeline = config.get("scroll_timeline", {})
    if timeline.get("enabled", False):
        from .discovery import seed_routes
        allowed_views = set(names or ["desktop", "mobile"])
        profiles = [p["viewport"] for p in timeline["profiles"]]
        if len(profiles) != len(set(profiles)) or not set(profiles).issubset(allowed_views):
            raise ConfigError("Timeline profiles must reference unique known viewports")
        try:
            routes, _ = seed_routes(config)
        except ValueError as exc:
            raise ConfigError("Timeline requires default HTTP(S) ports") from exc
        if not set(timeline.get("routes", ["/"])).issubset({urlsplit(url).path or "/" for url in routes}):
            raise ConfigError("Timeline routes must be explicit seeds within the capture limit")
        if len(profiles) * len(timeline.get("routes", ["/"])) > 2:
            raise ConfigError("Timeline supports at most two route/viewport sequences per run")
        if timeline.get("max_frames",150) <= timeline.get("stable_steps",5):
            raise ConfigError("Timeline frame budget must exceed stable steps")
    if config.get("documentation", {}).get("language", "en") != "en":
        raise ConfigError("PR-01 documentation supports only English")
    return config
