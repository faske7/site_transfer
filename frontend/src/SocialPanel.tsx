import { useEffect, useState } from "react";
import { api } from "./api";
import type { SocialApproval, SocialReview, SocialReviewItem } from "./api";

function Preview({src,label}:{src?:string|null;label:string}) {
  const safe=src&&/^data:image\/(svg\+xml|png);base64,[A-Za-z0-9+/=]+$/.test(src);
  return <div className="social-preview">{safe?<img src={src!} alt={label}/>:<span>Unavailable</span>}<small>{label}</small></div>;
}
function Details({label,value}:{label:string;value:unknown}) {
  return <details><summary>{label}</summary><pre>{JSON.stringify(value??null,null,2)}</pre></details>;
}
function GalleryItem({item,onDigest}:{item:SocialReviewItem;onDigest:(digest:string)=>void}) {
  const row=item.row;
  const original=row.asset_provenance?.original_sha256;
  const hashes=[...new Set([typeof original==="string"?original:"",...(row.extraction_issues??[]).map(x=>x.original_sha256??"")].filter(x=>/^[a-f0-9]{64}$/.test(x)))];
  return <article className="social-card">
    <strong>{row.platform} · {row.component}</strong><small>{row.route} · {row.viewport} · {item.sample_kind} {item.state_id??""}</small>
    <div className="social-previews"><Preview src={item.preview} label={"Recorded: "+row.asset.source}/><Preview src={item.registry_candidate?.preview} label="Registry candidate (unverified)"/></div>
    <p>{row.href??"Destination requires review"}<small>{row.href_status??"Unknown"} · {row.target??"Default target"}</small></p>
    <small>License: {String(row.asset_provenance?.license??"Unknown")} · {item.approval_current?"No current grant conflict recorded":"Approval missing or changed"}</small>
    {item.preview_error&&<p role="alert">{item.preview_error}</p>}
    <Details label="Dimensions and CSS" value={{dimensions:row.dimensions,visual:row.visual,icons:row.icon_candidates}}/>
    <Details label="Interaction states" value={row.states}/>
    <Details label="Asset provenance and license" value={{asset:row.asset,provenance:row.asset_provenance,registry:item.registry_candidate?{id:item.registry_candidate.id,license:item.registry_candidate.license,variant:item.registry_candidate.variant}:null}}/>
    <Details label="Missing evidence" value={row.extraction_issues}/>
    {hashes.map(hash=><button key={hash} className="secondary" onClick={()=>onDigest(hash)}>Review grant {hash.slice(0,12)}…</button>)}
  </article>;
}
export default function SocialPanel({projectId,runId,active}:{projectId:string;runId:string;active:boolean}) {
  const [data,setData]=useState<SocialReview|null>(null);
  const [platform,setPlatform]=useState("");
  const [offset,setOffset]=useState(0);
  const [revision,setRevision]=useState(0);
  const [approvals,setApprovals]=useState<SocialApproval[]|null>(null);
  const [digest,setDigest]=useState("");
  const [license,setLicense]=useState("user-authorized");
  const [attribution,setAttribution]=useState("");
  const [confirmed,setConfirmed]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  useEffect(()=>{
    let valid=true;
    setData(null);setError("");
    api.socialReview(projectId,runId,offset,platform).then(value=>{if(valid)setData(value);}).catch(e=>{if(valid)setError(String(e));});
    return ()=>{valid=false;};
  },[projectId,runId,offset,platform,revision]);
  useEffect(()=>{
    let valid=true;
    api.get(projectId).then(project=>{
      const assets=project.config.assets as {social_original_approvals?:SocialApproval[]}|undefined;
      if(valid)setApprovals(assets?.social_original_approvals??[]);
    }).catch(e=>{if(valid)setError(String(e));});
    return ()=>{valid=false;};
  },[projectId,revision]);
  async function save(next:SocialApproval[]) {
    if(!approvals||!confirmed||active||busy)return;
    setBusy(true);setError("");setNotice("");
    try {
      const result=await api.updateSocialApprovals(projectId,approvals,next);
      setApprovals(result.approvals);setConfirmed(false);setNotice("Approval configuration saved. Previously omitted original bytes are not recovered; future authorized captures may use this grant.");
      setRevision(n=>n+1);
    } catch(e){setError(String(e));} finally{setBusy(false);}
  }
  return <section className="social-panel" aria-label="Social Media Intelligence">
    <div className="section-head"><h3>Social Media Intelligence</h3><button className="secondary" disabled={busy} onClick={()=>setRevision(n=>n+1)}>Refresh social evidence</button></div>
    {error&&<p role="alert" className="alert error">{error}</p>}
    {notice&&<p role="status" className="alert success">{notice}</p>}
    {!data&&!error&&<p>Loading social evidence…</p>}
    {data?.status==="unavailable"&&<p>No social evidence recorded for this capture (legacy or disabled).</p>}
    {data?.status==="observed"&&<>
      <div className="social-metrics"><div><strong>{data.occurrences}</strong><small>Observed occurrences</small></div><div><strong>{Object.keys(data.platforms??{}).length}</strong><small>Platforms</small></div><div><strong>{data.unique_assets}</strong><small>Recorded files</small></div><div><strong>{data.public_candidates}</strong><small>Destination candidates</small></div><div><strong>{data.asset_candidates_with_grants}</strong><small>Asset occurrences with grants</small></div></div>
      <p>Responsive comparisons: {data.responsive_count} · Interaction samples: {data.interaction_count}. These counts are not verified ZIP readiness or exact visual parity.</p>
      <Details label="Asset source counts" value={data.sources}/><Details label="Missing Evidence — counts" value={data.gaps}/>
      <label>Platform<select value={platform} onChange={e=>{setPlatform(e.target.value);setOffset(0);}}><option value="">All platforms</option>{Object.entries(data.platforms??{}).sort().map(([p,n])=><option key={p} value={p}>{p} ({n})</option>)}</select></label>
      <div className="social-gallery">{data.items.map(item=><GalleryItem key={item.sample_index+"-"+item.row.id} item={item} onDigest={value=>{setDigest(value);setConfirmed(false);}}/>)}</div>
      {!data.items.length&&<p>No matching observations.</p>}
      <div className="pagination"><button className="secondary" disabled={!offset} onClick={()=>setOffset(n=>Math.max(0,n-12))}>Previous</button><span>{data.total?offset+1:0}–{Math.min(offset+12,data.total)} / {data.total}</span><button className="secondary" disabled={offset+12>=data.total} onClick={()=>setOffset(n=>n+12)}>Next</button></div>
      {data.limitations?.map(l=><p className="muted" key={l}>{l}</p>)}
    </>}
    <h3>Original asset redistribution approvals</h3>
    <p>Declare permission only for the exact source SHA-256. This does not verify legal rights or recover previously omitted bytes. Revocation blocks future exports of affected originals; copies already downloaded cannot be revoked.</p>
    <fieldset disabled={active||busy||!approvals}>
      <label>Original SHA-256<input value={digest} onChange={e=>{setDigest(e.target.value);setConfirmed(false);}} maxLength={64}/></label>
      <label>License<select value={license} onChange={e=>{setLicense(e.target.value);setConfirmed(false);}}>{["user-authorized","CC0-1.0","CC-BY-4.0"].map(l=><option key={l}>{l}</option>)}</select></label>
      <label>Attribution<input value={attribution} maxLength={300} onChange={e=>{setAttribution(e.target.value);setConfirmed(false);}}/></label>
      <label className="capture-consent"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/> I confirm this permission change and understand its scope.</label>
      <button className="primary" disabled={!confirmed||!approvals||!(/^[a-f0-9]{64}$/.test(digest))||!attribution.trim()} onClick={()=>void save([...(approvals??[]).filter(a=>a.sha256!==digest),{sha256:digest,license,attribution:attribution.trim()}])}>Save grant</button>
      {(approvals??[]).map(a=><div className="social-grant" key={a.sha256}><code>{a.sha256}</code><small>{a.license} · {a.attribution}</small><button className="secondary" disabled={!confirmed} onClick={()=>void save((approvals??[]).filter(x=>x.sha256!==a.sha256))}>Revoke grant</button></div>)}
    </fieldset>
    {active&&<p className="muted">Finish the active capture or kit before editing permissions.</p>}
  </section>;
}
