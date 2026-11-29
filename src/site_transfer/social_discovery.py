"""Bounded, read-only discovery in an already-loaded capture page.

No extra network calls or clicking; raw handler source, asset URLs and
non-public destination candidates are not persisted. Labels and CSS hints are candidates, not visual proof.
"""
from collections import defaultdict
from hashlib import sha256
from urllib.parse import urlsplit
import re

from .pipeline import CaptureCancelled
from .social_links import classify_social_url, public_social_href, SocialLink, _HOSTS, _SUBDOMAINS, _DEEP
from .social_models import SocialOccurrence
from .social_visual import build_groups, compare_samples, visual_dimensions

MAX_NODES = 6000
MAX_CANDIDATES = 150
MAX_CHILDREN = 40
LIMITATIONS = [
    "Bounded main-document light DOM sample; cross-origin frames and shadow roots are not inspected.",
    "Component/group labels are semantic heuristics; order is DOM order, not visual flex/grid order.",
    "Labels, classes, data attributes and icon mechanisms are candidate evidence, not verified icon identity.",
    "Visibility is sampled rendered-box visibility, not occlusion or viewport intersection.",
    "Only explicit public-looking HTTPS profile destinations are retained; contact, share, invite, query-bearing and dynamic destinations require review. Handler source and asset URLs are not persisted.",
    "No extra navigation, interactions or resource downloads; timeline-only states are not sampled here.",
    "Visual values are sampled computed CSS and rendered rectangles, not a pixel comparison; pseudo-element boxes have no verified rectangle.",
    "Interaction and responsive correspondence uses structural candidates, not proven DOM identity across contexts; absence does not prove hidden.",
    "Active is sampled only when naturally present; no synthetic press, focus or navigation is introduced.",
]
_PLATFORMS = sorted(set(_HOSTS.values()) | set(_SUBDOMAINS.values()) | set(_DEEP.values()) | {"email", "phone"})
_REL = {"noopener", "noreferrer", "nofollow", "external", "ugc", "sponsored", "opener"}
_TARGET = {"_blank", "_self", "_parent", "_top"}

DISCOVERY_JS = r"""
(opts) => {
  const platformSet = new Set(opts.platforms);
  const hostSet = new Set(opts.hosts);
  const schemes = new Set(opts.schemes);
  const started = performance.now();
  const expired = () => performance.now() - started > 350;
  const hints = new Set();
  let payloadBudget=512*1024;
  function payload(n,kind,pseudo) {
    if(!opts.extract || payloadBudget<=0) return null;
    let value=null;
    if(kind==='inline_svg'||kind==='svg_sprite') {
      const markup=new XMLSerializer().serializeToString(n);
      if(markup.length>65536) return null;
      value={markup};
      if(kind==='svg_sprite') {
        const use=n.querySelector('use');
        if(!use) return null;
        const href=use.getAttribute('href')||use.getAttribute('xlink:href')||'';
        try {
          const u=new URL(href,document.baseURI);
          const fragment=u.hash.slice(1);
          if(!fragment) return null;
          value.fragment=fragment;
          if(href.startsWith('#')) {
            const symbol=document.getElementById(fragment);
            if(!symbol||symbol.localName!=='symbol') return null;
            const serialized=new XMLSerializer().serializeToString(symbol);
            if(serialized.length>65536) return null;
            value.symbol='<svg xmlns="http://www.w3.org/2000/svg">'+serialized+'</svg>';
          } else {
            u.hash='';value.url=u.href;
          }
        } catch (_) {return null;}
      }
    } else if(kind==='image') {
      value={url:n.currentSrc||n.src||''};
    } else if(kind==='css_background'||kind==='css_mask') {
      const st=getComputedStyle(n,pseudo);
      const css=kind==='css_background'?st.backgroundImage:(st.maskImage||st.webkitMaskImage||'');
      const match=css.match(/^url\((?:"([^"]*)"|'([^']*)'|([^)]*))\)$/i);
      if(match) value={url:match[1]||match[2]||match[3]};
    }
    if(!value) return null;
    const size=JSON.stringify(value).length;
    if(size>payloadBudget||size>256*1024) return null;
    payloadBudget-=size;
    return value;
  }
  const attr = (el, key) => (el.getAttribute(key) || '').slice(0, 300);
  const role = el => attr(el,'role').toLowerCase();
  const control = el => ['a','button'].includes(el.localName) || ['button','link'].includes(role(el));
  const aliases = {'facebook-f':'facebook','facebook-messenger':'messenger','x-twitter':'x',
    'linkedin-in':'linkedin','reddit-alien':'reddit','pinterest-p':'pinterest',
    'weixin':'wechat','odnoklassniki':'ok','envelope':'email'};
  function match(token, explicit=false) {
    token = token.toLowerCase().trim();
    const branded = /^(?:fa-|icon-|social-|brand-|bi-|mdi-)/.test(token);
    token = token.replace(/^(?:fa-|icon-|social-|brand-|bi-|mdi-)/,'')
      .replace(/^square-/,'').replace(/-square$/,'');
    token = aliases[token] || token;
    if (platformSet.has(token) && (explicit || branded || !['x','line','ok','email','phone'].includes(token))) return token;
    return null;
  }
  function collectHints(el, out) {
    for (const key of ['data-platform','data-social','data-network','data-icon']) {
      const p = match(attr(el,key),true);
      if (p) out.add(p);
    }
    for (const token of attr(el,'class').split(/\s+/).slice(0,30)) {
      const p = match(token);
      if(p) out.add(p);
    }
    for (const key of ['aria-label','title','alt']) {
      let label = attr(el,key).toLowerCase().trim();
      label = label.replace(/^(?:follow us on|follow on|follow|share on|share via|visit us on|visit|contact us on|contact via|open|send via)\s+/,'')
        .replace(/\s+(?:profile|page|channel|icon|logo)$/,'');
      const p = match(label);
      if (p) out.add(p);
    }
    if (el.localName==='use') {
      const href = attr(el,'href') || attr(el,'xlink:href');
      const p = match(href.split('#').pop() || '');
      if(p) out.add(p);
    }
  }
  function urlCandidate(el) {
    for (const key of ['href','data-href','data-url','data-share-url']) {
      const raw = el.getAttribute(key);
      if (!raw || raw.length>8192 || /[\x00-\x1f\x7f\\]/.test(raw)) continue;
      try {
        const u = new URL(raw,document.baseURI);
        const scheme = u.protocol.slice(0,-1).toLowerCase();
        const host = u.hostname.toLowerCase();
        if ((['http','https'].includes(scheme) && !u.username && !u.password &&
             (hostSet.has(host)||hostSet.has(host.replace(/^www\./,'')))) ||
             schemes.has(scheme)) return {href:u.href,attribute:key};
      } catch (_) {}
    }
    return {href:null,attribute:null};
  }
  // A structural locator avoids storing arbitrary IDs, classes or text.
  function locator(el) {
    const steps=[];
    while(el && el.nodeType===1 && steps.length<32) {
      let index=1, prev=el.previousElementSibling;
      while(prev && index<=6000) {index++;prev=prev.previousElementSibling;}
      if(prev) return null;
      steps.unshift(index);el=el.parentElement;
    }
    return el ? null : steps.join('/');
  }
  function component(el) {
    let n=el;
    let fallback='unknown';
    for(let i=0;n && i<16;i++,n=n.parentElement) {
      const tokens=(attr(n,'class')+' '+attr(n,'id')+' '+attr(n,'data-component')).toLowerCase().split(/\s+/);
      if(tokens.some(t=>/^(?:mobile-(?:nav|menu|navigation)|(?:nav|menu)-mobile)$/.test(t))) return 'mobile_navigation';
      if(tokens.some(t=>/^(?:floating-(?:widget|social|contact)|social-float|sticky-social)$/.test(t))) return 'floating_widget';
      if(tokens.some(t=>/^(?:share-buttons|social-share|share-group)$/.test(t))) return 'share_buttons';
      if(tokens.some(t=>/^(?:agent-card|agent-profile|broker-card)$/.test(t))) return 'agent_profile';
      if(tokens.some(t=>/^(?:property-card|listing-card)$/.test(t))) return 'property_card';
      if(n.localName==='dialog'||role(n)==='dialog'||tokens.some(t=>/^(?:contact-modal|contact-dialog)$/.test(t))) return 'contact_modal';
      if(tokens.some(t=>/^(?:contact-block|contact-info|contact-links)$/.test(t))) return 'contact_block';
      if(n.localName==='footer'||role(n)==='contentinfo') return 'footer';
      if(n.localName==='header'||role(n)==='banner') return 'header';
      if(n.localName==='aside'||role(n)==='complementary') return 'sidebar';
      if(n.localName==='nav'||role(n)==='navigation') fallback='navigation';
    }
    return fallback;
  }
  function group(el) {
    let n=el.parentElement;
    for(let i=0;n && i<6;i++,n=n.parentElement) {
      if(['ul','ol','nav'].includes(n.localName)||role(n)==='group'||
         n.hasAttribute('data-social-group')||
         /(?:^|\s)(?:social-links|social-icons|social-media|share-buttons)(?:\s|$)/i.test(attr(n,'class'))) return n;
    }
    return el.parentElement;
  }
  const styleKeys=[
    'display','visibility','position','top','right','bottom','left','z-index','width','height',
    'min-width','min-height','max-width','max-height','box-sizing',
    'color','background-color','fill','stroke','stroke-width','opacity',
    'border-top-width','border-right-width','border-bottom-width','border-left-width',
    'border-top-color','border-right-color','border-bottom-color','border-left-color',
    'border-top-style','border-right-style','border-bottom-style','border-left-style',
    'border-top-left-radius','border-top-right-radius','border-bottom-right-radius','border-bottom-left-radius',
    'padding-top','padding-right','padding-bottom','padding-left',
    'margin-top','margin-right','margin-bottom','margin-left','box-shadow',
    'outline-color','outline-style','outline-width','outline-offset',
    'font-size','font-weight','line-height','text-align','vertical-align','cursor',
    'transform','transform-origin','transition-property','transition-duration','transition-delay',
    'transition-timing-function','animation-duration','animation-delay','animation-timing-function',
    'animation-iteration-count','animation-direction','animation-fill-mode','animation-play-state',
    'flex-direction','flex-wrap','justify-content','align-items','align-content','align-self',
    'row-gap','column-gap','order','grid-auto-flow','grid-template-columns','grid-template-rows',
    'overflow-x','overflow-y','pointer-events','object-fit','object-position',
    'background-size','background-position','background-repeat','mask-size','mask-position','mask-repeat'
  ];
  function cleanCSS(v) {
    v=v.trim();
    // Do not serialize URL-bearing values, strings, custom identifiers with escapes or arbitrary markup.
    if(!v||v.length>240||/url\s*\(|image-set\s*\(|attr\s*\(|var\s*\(/i.test(v)||
       !/^[A-Za-z0-9#.,%+\-()\s/]+$/.test(v)) return null;
    return v;
  }
  function style(el,pseudo=null) {
    const st=getComputedStyle(el,pseudo);
    const out={};
    for(const key of styleKeys) {
      const v=cleanCSS(st.getPropertyValue(key));
      if(v!==null && !(key==='transition-property' && v.includes('--'))) out[key]=v;
    }
    return out;
  }
  const rounded=n=>Number.isFinite(n)?Math.round(n*1000)/1000:null;
  function rect(el) {
    const r=el.getBoundingClientRect();
    return {x:rounded(r.x),y:rounded(r.y),width:rounded(r.width),height:rounded(r.height),
      document_x:rounded(r.x+scrollX),document_y:rounded(r.y+scrollY)};
  }
  function visual(el,pseudo=null) {
    return {rect:pseudo?null:rect(el),style:style(el,pseudo)};
  }
  function states(el) {
    return {hover:el.matches(':hover'),focus:el.matches(':focus'),
      focus_visible:el.matches(':focus-visible'),focus_within:el.matches(':focus-within'),
      active:el.matches(':active'),disabled:el.matches(':disabled,[aria-disabled="true"]')};
  }
  const groupVisuals=new Map();
  function cssKinds(el, pseudo=null) {
    const out=[];
    const st=getComputedStyle(el,pseudo);
    if(pseudo && (st.content==='none'||st.content==='normal')) return out;
    if(/url\(/i.test(st.backgroundImage)) out.push('css_background');
    if(/url\(/i.test(st.maskImage||st.webkitMaskImage||'')) out.push('css_mask');
    if(pseudo && st.content && st.content!=='""' && st.content!=="''") out.push('pseudo_content');
    if(/font awesome|fontawesome|material icons|material symbols|icomoon|bootstrap-icons/i.test(st.fontFamily)) out.push('icon_font');
    return out;
  }
  function inspect(el, children) {
    const kinds=[];
    for (const n of [el,...children]) {
      if(expired()) break;
      const pos=locator(n);
      if(!pos) continue;
      const visuals=new Map();
      const add=(kind,pseudo=null)=>{
        if(kinds.length>=30||expired()) return;
        const key=pseudo||'element';
        if(!visuals.has(key)) visuals.set(key,visual(n,pseudo));
        kinds.push({kind,locator:pos,pseudo,visual:visuals.get(key),_payload:payload(n,kind,pseudo)});
      };
      if(n.localName==='svg') add(n.querySelector('use')?'svg_sprite':'inline_svg');
      if(n.localName==='use') add((attr(n,'href')||attr(n,'xlink:href')).startsWith('#')?'svg_use_local':'svg_use_external');
      if(n.localName==='img') add('image');
      for(const kind of cssKinds(n)) add(kind);
      for(const pseudo of ['::before','::after']) for(const kind of cssKinds(n,pseudo)) add(kind,pseudo);
      if(kinds.length>=30) break;
    }
    return kinds.slice(0,30);
  }
  function rendered(el) {
    const r=el.getBoundingClientRect();
    if(!r.width||!r.height||!el.getClientRects().length) return false;
    if(el.checkVisibility) return el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true,contentVisibilityAuto:true});
    for(let n=el;n;n=n.parentElement) {
      const s=getComputedStyle(n);
      if(s.display==='none'||s.visibility==='hidden'||Number(s.opacity)===0) return false;
    }
    return true;
  }
  const root=document.documentElement;
  if(!root) return {items:[],scanned:0,truncated:false};
  const walker=document.createTreeWalker(root,NodeFilter.SHOW_ELEMENT);
  const items=[];
  let scanned=0,truncated=false;
  for(let el=walker.nextNode();el;el=walker.nextNode()) {
    if(scanned>=opts.maxNodes||items.length>=opts.maxCandidates||expired()) {truncated=true;break;}
    scanned++;
    if(!control(el) && !['svg','img','i','span'].includes(el.localName) &&
       !el.hasAttribute('data-social') && !el.hasAttribute('data-platform') &&
       !el.hasAttribute('data-network')) continue;
    if(!control(el) && el.parentElement && el.parentElement.closest('a,button,[role="link"],[role="button"]')) continue;
    hints.clear();collectHints(el,hints);
    const link=urlCandidate(el);
    let children=[];
    if(control(el)) {
      const childWalker=document.createTreeWalker(el,NodeFilter.SHOW_ELEMENT);
      for(let n=childWalker.nextNode();n && children.length<opts.maxChildren;n=childWalker.nextNode()) {
        children.push(n);collectHints(n,hints);
      }
    }
    if(!link.href && !hints.size) continue;
    const pos=locator(el);
    if(!pos) {truncated=true;continue;}
    const icons=inspect(el,children);
    if(expired()) {truncated=true;break;}
    const groupEl=group(el), groupPos=locator(groupEl);
    if(groupPos&&!groupVisuals.has(groupPos)) groupVisuals.set(groupPos,visual(groupEl));
    items.push({locator:pos,group:groupPos,component:component(el),
      visual:visual(el),states:states(el),
      href:link.href,href_attribute:link.attribute,hints:[...hints].sort(),
      target:attr(el,'target').toLowerCase(),rel:attr(el,'rel').toLowerCase().split(/\s+/),
      has_inline_handler:el.hasAttribute('onclick'),visible:rendered(el),
      icons,dom_index:scanned});
  }
  return {items,scanned,truncated:truncated||expired(),groups:Object.fromEntries(groupVisuals),
    viewport_size:{width:innerWidth,height:innerHeight,dpr:devicePixelRatio,hover_capable:matchMedia('(hover:hover)').matches,
      pointer_coarse:matchMedia('(pointer:coarse)').matches,scroll_x:scrollX,scroll_y:scrollY}};
}
"""


def _route(url):
    return urlsplit(url).path or "/"


def discover_social(page, url, viewport, *, sample_kind="baseline", state_id=None, screenshot=None, screenshot_sha256=None, asset_store=None, loaded_images=None):
    """Return compact evidence. Only vetted public-looking destination candidates survive the transient sample."""
    route = _route(url)
    raw = page.evaluate(DISCOVERY_JS, {
        "platforms": _PLATFORMS, "hosts": sorted(set(_HOSTS) | set(_SUBDOMAINS)),
        "schemes": sorted(set(_DEEP) | {"mailto", "tel"}),
        "maxNodes": MAX_NODES, "maxCandidates": MAX_CANDIDATES, "maxChildren": MAX_CHILDREN,
        "extract": asset_store is not None,
    })
    rows = []
    original_budget = 24
    group_order = defaultdict(int)
    for item in raw["items"]:
        detected = classify_social_url(item["href"])
        hints = tuple(p for p in item["hints"] if p in _PLATFORMS)
        if detected:
            link, basis = detected, "url_shape"
        elif len(hints) == 1:
            link, basis = SocialLink(hints[0], "unknown"), "dom_hint"
        else:
            continue
        locator = item["locator"]
        group = item["group"] or locator
        order = group_order[group]
        group_order[group] += 1
        identity = sha256("\0".join([route, viewport, sample_kind, state_id or "", locator]).encode()).hexdigest()[:20]
        target = item["target"] if item["target"] in _TARGET else None
        rel = tuple(sorted(set(item["rel"]) & _REL))
        occurrence = SocialOccurrence(
            id=f"social-{identity}", link=link, route=route, component=item["component"],
            order=order, viewport=viewport, target=target, rel=rel,
            evidence=(screenshot,) if screenshot else (),
        )
        row = occurrence.to_dict()
        row.update(
            locator=locator, group_locator=group, dom_index=item["dom_index"],
            detection_basis=basis, platform_hints=list(hints),
            hint_conflict=bool(detected and set(hints) - {detected.platform}),
            href_attribute=item["href_attribute"] if detected else None,
            has_inline_handler=item["has_inline_handler"], visible=item["visible"],
            custom_target=bool(item["target"] and not target),
            visual=item.get('visual'), states=item.get('states'),
            dimensions=visual_dimensions(item.get('visual')),
            icon_candidates=[{k:v for k,v in candidate.items() if k != "_payload"} for candidate in item["icons"]],
        )
        row["href"], row["href_status"] = public_social_href(item["href"], attribute=item["href_attribute"])
        if row["hint_conflict"]:
            row["href"], row["href_status"] = None, "platform_conflict"
        if asset_store is not None:
            candidates = item['icons']
            if original_budget <= 0:
                candidates = [{k:v for k,v in x.items() if k != '_payload'} for x in candidates]
            asset, provenance, issues = asset_store.resolve(link.platform, candidates, loaded_images, conflict=row['hint_conflict'])
            original_budget -= 1
            if original_budget < 0:
                issues.append({'kind':'original','code':'sample_original_budget'})
            row.update(asset=asset, asset_provenance=provenance, extraction_issues=issues)
        rows.append(row)
    return {"route": route, "viewport": viewport, "sample_kind": sample_kind,
            "state_id": state_id, "screenshot": screenshot, "screenshot_sha256": screenshot_sha256,
            "status": "partial" if raw["truncated"] else "observed",
            "scanned": raw["scanned"], "truncated": raw["truncated"], "items": rows,
            "viewport_size": raw.get("viewport_size"), "groups": build_groups(rows, raw.get("groups", {}))}


def sample_social(page, url, viewport, *, cancelled=lambda: False, asset_store=None, loaded_images=None, **metadata):
    """A discovery failure never invalidates an otherwise successful capture."""
    if cancelled():
        raise CaptureCancelled("Capture cancelled before social discovery")
    try:
        result = discover_social(page, url, viewport, asset_store=asset_store, loaded_images=loaded_images, **metadata)
    except CaptureCancelled:
        raise
    except Exception:
        # Do not leak Playwright messages, markup or destination parameters.
        result = {"route": _route(url), "viewport": viewport,
                  "sample_kind": "baseline", "state_id": None, "screenshot": None,
                  "screenshot_sha256": None, **metadata,
                  "status": "unavailable", "reason": "social_discovery_failed",
                  "scanned": 0, "truncated": False, "items": []}
    if cancelled():
        raise CaptureCancelled("Capture cancelled after social discovery")
    return result


def combine_social(reports):
    return {"schema_version": 1, "visual_schema_version": 1, "samples": list(reports),
            "count": sum(len(r["items"]) for r in reports),
            "responsive_comparisons": compare_samples(reports),
            "limitations": LIMITATIONS}
