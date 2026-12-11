import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import SocialPanel from "./SocialPanel";
import type { Capture } from "./api";

export default function CapturePanel({projectId}:{projectId:string}) {
  const [items,setItems] = useState<Capture[]>([]);
  const [selected,setSelected] = useState("");
  const [authorized,setAuthorized] = useState(false);
  const [allowAcceptAll,setAllowAcceptAll] = useState(false);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [loaded,setLoaded] = useState(false);
  const alive = useRef(false);
  const active = items.some(j => j.status === "queued" || j.status === "running");
  useEffect(() => {
    alive.current = true;
    let running = false;
    async function refresh() {
      if (running) return;
      running = true;
      try { const result = await api.captures(projectId); if (alive.current) {setItems(result.items); setLoaded(true); setError("");} }
      catch(e) {if(alive.current) setError(e instanceof Error ? e.message : String(e));}
      finally {running=false;}
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2500);
    return () => {alive.current=false; window.clearInterval(timer);};
  },[projectId]);
  async function start(pipeline=false,cookieOnly=false) {
    if (!authorized || busy || active || (cookieOnly && !allowAcceptAll)) return;
    setBusy(true);setError("");
    try {const job=await (cookieOnly?api.startCookieCapture(projectId):api.startCapture(projectId,pipeline)); if(alive.current){setItems(old=>[job,...old.filter(x=>x.id!==job.id)]);setSelected(job.id);setAuthorized(false);setAllowAcceptAll(false);}}
    catch(e){if(alive.current)setError(e instanceof Error ? e.message : String(e));}
    finally{if(alive.current)setBusy(false);}
  }
  async function action(kind:"cancel"|"kit"|"retry",id:string){setBusy(true);setError("");try{if(kind==="cancel")await api.cancelCapture(projectId,id);else if(kind==="kit")await api.buildKit(projectId,id);else {const cookieOnly=items.find(x=>x.id===id)?.capture_mode==="cookie_only";if(!authorized||(cookieOnly&&!allowAcceptAll))return;const next=await api.retryCapture(projectId,id,cookieOnly);setItems(old=>[next,...old.filter(x=>x.id!==next.id)]);setSelected(next.id);setAuthorized(false);setAllowAcceptAll(false); }}catch(e){setError(e instanceof Error?e.message:String(e));}finally{setBusy(false);}}
  const job=items.find(x=>x.id===selected) ?? items[0];
  const cookieOnly=job?.capture_mode==="cookie_only";
  return <div className="capture-panel">
    <h3>Reference capture</h3>
    <p>Public reference routes · desktop and mobile · computed design evidence · immutable run history.</p>
    <label className="capture-consent"><input type="checkbox" checked={authorized} onChange={e=>setAuthorized(e.target.checked)}/> I am authorized to capture this reference site.</label>
    <button className="primary" disabled={!loaded||!authorized||active||busy} onClick={()=>void start()}>{active?"Capture in progress":busy?"Starting…":"Start capture"}</button>
    <button className="secondary" disabled={!loaded||!authorized||active||busy} onClick={()=>void start(true)}>Run pipeline (capture + kit)</button>
    <label className="capture-consent"><input type="checkbox" checked={allowAcceptAll} onChange={e=>setAllowAcceptAll(e.target.checked)}/> I authorize Accept all, Reject optional and Custom choices in isolated cookie test contexts.</label>
    <button className="secondary" disabled={!loaded||!authorized||!allowAcceptAll||active||busy} onClick={()=>void start(false,true)}>Capture cookies only</button>
    <p className="muted">Cookie-only: first source route, desktop and mobile, independent consent branches. No full-site discovery, design, scroll or asset capture.</p>
    {error&&<p role="alert" className="alert error">{error}</p>}
    {job&&<>
      <label>Capture run<select value={job.id} onChange={e=>setSelected(e.target.value)}>{items.map(x=><option key={x.id} value={x.id}>{new Date(x.created_at).toLocaleString()} · {x.capture_mode==="cookie_only"?"Cookies only":"Full capture"} · {x.status}</option>)}</select></label>
      <p role="status">Status: <strong>{job.status}</strong> · {job.manifest.completed??0}/{job.manifest.total??0} attempts</p>
      {(["queued","running"].includes(job.status)||["pending","building"].includes(job.kit_status??"")&&["completed","partial"].includes(job.status))&&<button className="secondary" disabled={busy||job.cancel_requested} onClick={()=>void action("cancel",job.id)}>{job.cancel_requested?"Cancellation requested" :"Cancel active stage"}</button>}
      <p>Capture attempt {job.attempt??1}/3 · Dispatch reservations {job.dispatch_attempts??0} · Kit attempt {job.kit_attempt??0}/3</p>
      {job.heartbeat_at&&<p>Last recorded progress: {new Date(job.heartbeat_at).toLocaleString()}</p>}
      {job.status==="failed"&&(job.attempt??1)<3&&<button className="secondary" disabled={busy||active||!authorized||(cookieOnly&&!allowAcceptAll)} onClick={()=>void action("retry",job.id)}>Retry capture as new run</button>}
      <a className="secondary" href={"/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/events"} target="_blank" rel="noreferrer">Lifecycle events (JSON)</a>
      {!cookieOnly&&<>
      <h3>Pipeline checkpoint</h3>
      <p>Kit: {job.kit_status??"not_requested"}</p>
      {job.kit_info?.error&&<p role="alert">{job.kit_info.error}</p>}
      {["completed","partial"].includes(job.status)&&!job.cancel_requested&&["failed","not_requested"].includes(job.kit_status??"not_requested")&&(job.kit_attempt??0)<3&&<button className="secondary" disabled={busy} onClick={()=>void action("kit",job.id)}>Build / retry kit from saved capture</button>}
      {job.kit_status==="ready"&&<><p>SHA256: <code>{job.kit_info?.sha256}</code></p><a className="primary" href={"/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/pipeline-kit"} download>Download pipeline kit</a><p>Review ZIP locally before using site-transfer publish.</p></>}
      </>}
      {job.error&&<p className="alert error">{job.error}</p>}
      {job.manifest.cookie_lifecycle&&<section>
        <h3>Cookie lifecycle evidence</h3>
        <p>{job.manifest.cookie_lifecycle.length} branch records · UI status and network evidence are independent. Unknown network evidence does not prove tracking is absent.</p>
        {job.manifest.cookie_lifecycle.map(row=><div className="project-row" key={row.viewport+"-"+row.branch}>
          <span><strong>{row.viewport} · {row.branch} · {row.status}</strong><small>{row.code} · network: {row.network_status}</small>{row.discovery_gaps?.map((gap,i)=><small key={i}>{gap}</small>)}{row.steps.map((step,i)=><small key={i}>{step.phase}: {step.status} · screenshot: {step.image.status} · component: {step.component?.status??"not sampled"}</small>)}</span>
        </div>)}
        {cookieOnly&&<div className="capture-grid">{job.manifest.cookie_lifecycle.flatMap(row=>row.steps.filter(step=>step.image.status==="captured"&&step.image.path).map(step=>({row,step}))).map(({row,step},i)=>{
          const src="/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/cookie-screenshots/"+i;
          return <figure key={step.image.path}><a href={src} target="_blank" rel="noreferrer"><img loading="lazy" src={src} alt={row.viewport+" "+row.branch+" "+step.phase}/></a><figcaption>{row.viewport} · {row.branch} · {step.phase}<small>{step.status}</small></figcaption></figure>;
        })}</div>}
        {cookieOnly&&["completed","partial"].includes(job.status)&&job.manifest.cookie_lifecycle.length>0&&<p><a className="primary" href={"/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/cookie-evidence"} download>Download Cookie Evidence (.zip)</a></p>}
      </section>}
      {!cookieOnly&&<>
      <h3>Cookie consent</h3>
      {(job.manifest.capture_quality??[]).some(a=>a.cookie_consent) ?
        <p>{(job.manifest.capture_quality??[]).filter(a=>a.cookie_consent?.status==="dismissed").length} baseline banners dismissed · {(job.manifest.capture_quality??[]).filter(a=>["failed","unresolved"].includes(a.cookie_consent?.status??"")).length} unresolved · not detected is not proof of absence</p>
        : <p className="muted">Legacy run: cookie consent not recorded.</p>}
      {(job.manifest.capture_quality??[]).filter(a=>a.cookie_consent).map((a,i)=><small key={i}>{a.viewport} · {a.url} · {a.cookie_consent?.status} ({a.cookie_consent?.code})</small>)}
      <h3>Screenshot quality</h3>
      {job.manifest.capture_quality_version ? <p>{(job.manifest.capture_quality??[]).filter(a=>a.quality.status==="invalid").length} rejected baseline captures · {(job.manifest.capture_quality??[]).filter(a=>a.quality.status==="warning").length} warnings</p> : <p className="muted">Legacy run: screenshot quality unknown.</p>}
      {(job.manifest.capture_quality??[]).filter(a=>a.quality.status==="invalid").map((a,i)=><p key={i} className="alert error">{a.viewport} · {a.url}: {a.quality.code} ({a.quality.attempts?.map(t=>t.quality?.code).join(", ")})</p>)}
      <div className="capture-grid">{(job.manifest.artifacts??[]).map((a,i)=>{
        const src="/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/screenshots/"+i;
        return <figure key={a.path}><a href={src} target="_blank" rel="noreferrer"><img loading="lazy" src={src} alt={a.viewport+" screenshot of "+a.url}/></a><figcaption>{a.viewport} · {a.width} × {a.height}<small>{a.url}</small><small>Quality: {a.quality?.status??"unknown"} {a.quality?.warnings?.join(", ")}</small></figcaption></figure>;
      })}</div>
      <h3>Device emulation</h3>
      {job.manifest.device_manifest ? <>
        <p>{(job.manifest.device_captures??[]).filter(d=>d.status==="captured").length}/{(job.manifest.device_captures??[]).length} profile captures · first {job.manifest.device_route_limit} routes · Chromium emulation</p>
        <a className="secondary" href={"/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/devices"} target="_blank" rel="noreferrer">Device manifest (JSON)</a>
        <div className="capture-grid">{(job.manifest.device_captures??[]).map((d,i)=>{
          const src="/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/devices/"+i;
          return <figure key={d.id+"-"+d.url}>
            {d.status==="captured"&&<a href={src} target="_blank" rel="noreferrer"><img loading="lazy" src={src} alt={d.label+" "+d.url}/></a>}
            <figcaption><strong>{d.label}</strong> · {d.width} × {d.height} · DPR {d.dpr} · {d.status}<small>{d.url}</small><small>{d.screenshot_mode??d.reason}</small><small>Cookie consent: {d.cookie_consent?.status??"unknown"} · {d.cookie_consent?.code}</small><small>Quality: {d.quality?.status??"unknown"} · {d.quality?.warnings?.join(", ") || d.quality?.code}</small></figcaption>
          </figure>;
        })}</div>
      </> : <p className="muted">No device profile evidence for this run.</p>}
      <h3>Interaction states</h3>
      {job.manifest.interaction_manifest ? <>
        <p>{(job.manifest.interaction_states??[]).filter(s=>s.status==="captured").length}/{(job.manifest.interaction_states??[]).length} states captured · separate viewport screenshots</p>
        <a className="secondary" href={"/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/interactions"} target="_blank" rel="noreferrer">Interaction manifest (JSON)</a>
        <div className="capture-grid">{(job.manifest.interaction_states??[]).map((state,i)=>{
          const src="/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/interactions/"+i;
          return <figure key={state.id+"-"+state.viewport}>
            {state.status==="captured"&&<a href={src} target="_blank" rel="noreferrer"><img loading="lazy" src={src} alt={state.id+" "+state.viewport+" state"}/></a>}
            <figcaption><strong>{state.id}</strong> · {state.action} · {state.viewport} · {state.status}<small>{state.url}</small>
              {state.reason&&<small>{state.reason}</small>}
              <small>Cookie consent: {state.cookie_consent?.status??"unknown"} · {state.cookie_consent?.code}</small>
              {state.expectation_verified===true&&<small>Visibility expectation verified</small>}
            </figcaption>
          </figure>;
        })}</div>
      </> : <p className="muted">No explicit state scenarios. Import a project JSON with interactions.scenarios to enable them; existing baseline captures remain unchanged.</p>}
      <h3>Assets &amp; Reference Kit</h3>
      {job.manifest.asset_manifest ? <p><a className="secondary" href={"/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/assets"} target="_blank" rel="noreferrer">Asset inventory ({job.manifest.asset_count??0} entries)</a></p> : <p className="muted">No asset inventory for this run.</p>}
      <p>Inventory only. Source asset licenses are unknown; verify permission before reuse.</p>
      {["completed","partial"].includes(job.status) && (job.manifest.artifacts??[]).length>0 && <p><a className="primary" href={"/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/reference-kit"} download>Download Reference Kit (.zip)</a></p>}
      <p className="muted">Review reference evidence before sharing. The kit contains only the selected run, generated Codex instructions and observed evidence.</p>
      {["completed","partial"].includes(job.status)&&<SocialPanel key={job.id} projectId={projectId} runId={job.id} active={active||["pending","building"].includes(job.kit_status??"")}/>}
      <h3>Design intelligence</h3>
      {job.manifest.design_tokens && <p><a className="secondary" href={"/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/design-tokens"} target="_blank" rel="noreferrer">Open design tokens and responsive observations (JSON)</a></p>}
      {(job.manifest.design_reports??[]).length===0 && <p className="muted">No design reports recorded for this run. Older PR-04 captures remain available; start a new capture if you need design data.</p>}
      {(job.manifest.design_reports??[]).map((report,i)=><div className="project-row" key={report.path}>
        <span><strong>{report.viewport} · {report.element_count} sampled elements</strong><small>{report.url}</small><small>{report.hover_count} hover attempts · {report.animation_count} observed animations</small>{report.report_schema_version===2&&<small>Design v2 · responsive probes: {report.probe_count??0}/5 · {report.probe_status}</small>}</span>
        <a className="secondary" href={"/api/v1/projects/"+encodeURIComponent(projectId)+"/captures/"+encodeURIComponent(job.id)+"/design/"+i} target="_blank" rel="noreferrer">JSON report</a>
      </div>)}
      </>}
      {(job.manifest.errors??[]).map((e,i)=><p key={i} className="alert error">{e.viewport} · {e.url}: {e.error}</p>)}
    </>}
  </div>;
}
