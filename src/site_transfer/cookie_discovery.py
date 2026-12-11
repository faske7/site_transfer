"""Conservative discovery of consent UI in the main document only.

No arbitrary text selectors, form actions, inferred policy or stored grants.
Candidates are re-discovered in each ephemeral context immediately before use.
"""
from .cookie_consent import CONTROL_JS, ROOT_JS, _normalize, _matches_control

# Only explicit cookie-specific labels (or save/withdraw in a verified CMP).
LABELS = {
    "preferences": {"cookie settings", "cookie preferences", "manage cookies",
                    "manage cookie preferences", "customize cookies", "nastavení cookies",
                    "nastavení souborů cookie", "upravit nastavení cookies",
                    "spravovat cookies", "cookie-einstellungen", "paramètres des cookies",
                    "настройки cookie"},
    "save": {"save preferences", "save cookie preferences", "save cookie settings",
             "uložit nastavení", "uložit předvolby", "auswahl speichern",
             "enregistrer mes préférences", "сохранить настройки cookie"},
    "withdraw": {"withdraw consent", "withdraw cookie consent", "revoke cookie consent",
                 "odvolat souhlas", "souhlas odvolat", "einwilligung widerrufen",
                 "retirer mon consentement", "отозвать согласие"},
}
CATEGORY_LABELS = {
    "analytics": {"analytics cookies", "analytical cookies", "analytics",
                  "analytické cookies", "analytické soubory cookie"},
    "marketing": {"marketing cookies", "advertising cookies", "marketing",
                  "marketingové cookies", "marketingové soubory cookie"},
    "functional": {"functional cookies", "funkční cookies"},
    "preferences": {"preference cookies", "personalization cookies", "preferenční cookies"},
}
PREFERENCE_ROOTS = (
    "#cookie-settings", "#cookie-preferences", ".cookie-settings", ".cookie-preferences",
    "#onetrust-pc-sdk", "#CybotCookiebotDialog", "#uc-center-container",
    "#cookie-banner", ".cookie-banner", "[role=dialog]", "dialog",
)
REOPEN_ROOTS = ("#cookie-footer", ".cookie-footer", "#cookie-controls",
                ".cookie-controls", "footer", "[role=contentinfo]")
CHECKBOX_JS = r"""
el => el.isConnected && el.localName==='input' &&
 el.type==='checkbox' && !el.form && !el.disabled &&
 !el.closest('form,a,[role=link],[contenteditable],iframe,object,embed') &&
 el.getRootNode()===document
"""
MAX_CONTROLS = 40


class DiscoveryUnavailable(ValueError):
    """A bounded discovery could not establish a unique safe target."""


def main_document(handle):
    return bool(handle.evaluate("el => el.isConnected && el.getRootNode()===document") and
                handle.owner_frame() is not None and handle.owner_frame().parent_frame is None)


def same(a, b):
    return a.evaluate("(a,b)=>a===b", b)


def safe_buttons(root):
    nodes = root.query_selector_all("button,[role=button],input[type=button]")
    if len(nodes) > MAX_CONTROLS:
        raise DiscoveryUnavailable("control_limit")
    return [(node, info) for node in nodes if node.is_visible() and main_document(node)
            and (info := node.evaluate(CONTROL_JS))]


def recognized_controls(root):
    """Export only allowlisted semantic labels, never arbitrary DOM text or IDs."""
    result = []
    for node, info in safe_buttons(root):
        label = _normalize(info["label"])
        kinds = [kind for kind in ("accept_all", "reject_optional", "necessary_only")
                 if _matches_control(info, kind)]
        kinds += [kind for kind, labels in LABELS.items() if label in labels]
        if kinds:
            # Provider ID matches may have unrelated or sensitive labels.
            from .cookie_consent import ACCEPT, REJECT, NECESSARY
            allowed = ACCEPT | REJECT | NECESSARY | set().union(*LABELS.values())
            path = node.evaluate("""(el,root) => {
              const parts=[]; let n=el;
              while(n && n!==root && parts.length<23) {
                let pos=1;
                for(let s=n.previousElementSibling;s;s=s.previousElementSibling)
                  if(s.localName===n.localName) pos++;
                parts.unshift(CSS.escape(n.localName)+':nth-of-type('+pos+')');
                n=n.parentElement;
              }
              return n===root?[':scope',...parts].join(' > '):null;
            }""",root)
            result.append({"kinds": kinds, "label": label if label in allowed else None,
                           "relative_path":path,"rect_viewport_css_px": node.bounding_box()})
    return result


def find_button(root, kind):
    if not main_document(root) or not root.is_visible() or not root.evaluate(ROOT_JS):
        raise DiscoveryUnavailable("unverified_cookie_root")
    matches = [node for node, info in safe_buttons(root)
               if _normalize(info["label"]) in LABELS[kind]]
    if len(matches) != 1:
        raise DiscoveryUnavailable("ambiguous_"+kind if matches else "missing_"+kind)
    return matches[0]


def find_scope(page, selectors, kind):
    roots = page.query_selector_all(",".join(selectors))
    if len(roots) > 20:
        raise DiscoveryUnavailable("scope_limit")
    pairs = []
    for root in roots:
        if not root.is_visible() or not main_document(root) or not root.evaluate(ROOT_JS):
            continue
        try:
            button = find_button(root, kind)
        except DiscoveryUnavailable as exc:
            if str(exc).startswith("missing_"):
                continue
            raise
        if not any(same(button, other) for _, other in pairs):
            pairs.append((root, button))
    if len(pairs) != 1:
        raise DiscoveryUnavailable("ambiguous_"+kind+"_scope" if pairs else "missing_"+kind+"_scope")
    return pairs[0]


def preference_scope(page):
    return find_scope(page, PREFERENCE_ROOTS, "save")[0]


def discover_categories(root):
    nodes = root.query_selector_all("input[type=checkbox],[role=checkbox],[role=switch]")
    if len(nodes) > MAX_CONTROLS:
        raise DiscoveryUnavailable("category_limit")
    result = {}
    for node in nodes:
        if not node.is_visible():
            continue
        if node.evaluate("el=>el.matches(':disabled,[aria-disabled=true]')"):
            continue
        if not main_document(node) or not node.evaluate(CHECKBOX_JS):
            raise DiscoveryUnavailable("unsupported_category_control")
        labels = node.evaluate("""el => [el.getAttribute('aria-label')||'',
              ...Array.from(el.labels||[]).slice(0,4).map(x=>x.innerText||'')]
              .map(x=>x.slice(0,160))""")
        categories = {kind for kind, allowed in CATEGORY_LABELS.items()
                      if any(_normalize(label) in allowed for label in labels)}
        if len(categories) != 1:
            raise DiscoveryUnavailable("unclassified_category")
        kind = next(iter(categories))
        if kind in result:
            raise DiscoveryUnavailable("ambiguous_category")
        result[kind] = node
    if not result or len(result) > 6:
        raise DiscoveryUnavailable("optional_categories_unavailable")
    return dict(sorted(result.items()))
