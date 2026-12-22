import React,{useEffect,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {type Dashboard,type Incident,nextAction,summarize} from './model';
import './style.css';

function App(){
  const [data,setData]=useState<Dashboard|null>(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [view,setView]=useState<'Overview'|'Incidents'|'Audit log'>('Overview');
  async function load(){
    try{const r=await fetch('/api/dashboard');if(!r.ok)throw new Error('Unable to load lab data');setData(await r.json());setError('');}
    catch(e){setError(String(e));}
  }
  useEffect(()=>{void load()},[]);
  async function transition(i:Incident){
    const action=nextAction(i.status);if(!action)return;
    setBusy(true);setError('');
    try{const r=await fetch('/api/incidents/'+i.id+'/transition',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action})});if(!r.ok)throw new Error((await r.json()).detail||'Update failed');await load();}
    catch(e){setError(String(e));}finally{setBusy(false);}
  }
  const stats=data?summarize(data):null;
  const incidentList=data?.incidents.map(i=><article className="incident" key={i.id}><div className="incidenttop"><span className={'status '+(i.status==='resolved'?'good':'warn')}>{i.status}</span><span className="muted">INC-{String(i.id).padStart(4,'0')}</span></div><h3>{i.title}</h3><p className="muted">{i.host} · {i.severity} severity</p><div className="runbook"><div className="eyebrow">RUNBOOK GUIDANCE</div><h4>{data.runbook.title}</h4><p>{data.runbook.hypothesis}</p><ol>{data.runbook.steps.map(s=><li key={s}>{s}</li>)}</ol><small>{data.runbook.mode}</small></div>{nextAction(i.status)&&<button disabled={busy} className="primary" onClick={()=>void transition(i)}>{nextAction(i.status)==='acknowledge'?'Acknowledge incident':'Mark incident resolved'}</button>}<p className="muted small">Updates the lab incident record only. No infrastructure changes are executed.</p></article>);
  return <div className="shell"><aside><div className="brand"><span className="logo">◈</span> OpsPilot<span className="version">v0.1</span></div><div className="workspace"><span className="dot"/> Local lab</div><nav>{(['Overview','Incidents','Audit log'] as const).map((v,n)=><button key={v} className={view===v?'nav active':'nav'} onClick={()=>setView(v)}><span>{['▦','◉','≡'][n]}</span>{v}</button>)}</nav><div className="asidebottom">Synthetic environment<br/><small>No production access</small></div></aside><main><header><div><div className="eyebrow">OPERATIONS / LOCAL LAB</div><h1>{view}</h1></div><button className="secondary" onClick={()=>void load()}>↻ Refresh</button></header><div className="banner"><span className="dot"/> Demo mode <span>All host readings are simulated.</span></div>{error&&<div role="alert" className="error">{error}</div>}{!data&&!error&&<p>Loading lab data…</p>}{data&&<>{view==='Overview'&&<><section className="stats">{[{name:'Monitored hosts',value:stats?.hosts,sub:'Lab inventory'},{name:'Healthy hosts',value:stats?.healthy,sub:'Simulated checks'},{name:'Active incidents',value:stats?.active,sub:'Requires review'}].map(s=><div className="panel stat" key={s.name}><span>{s.name}</span><strong>{s.value}</strong><small>{s.sub}</small></div>)}</section><section className="panel"><div className="sectionhead"><h2>Infrastructure health</h2><span className="muted">Snapshot</span></div><div className="tablewrap"><table><thead><tr><th>Host</th><th>Status</th><th>CPU</th><th>Memory</th></tr></thead><tbody>{data.hosts.map(h=><tr key={h.name}><td><b>{h.name}</b><small>{h.role}</small></td><td><span className={'status '+(h.status==='healthy'?'good':'warn')}>{h.status}</span></td>{[h.cpu,h.memory].map((v,n)=><td key={n}><div className="meter"><div style={{width:v+'%',background:v>80?'#f1a85c':'#50c8ad'}}/></div><small>{v}%</small></td>)}</tr>)}</tbody></table></div></section><section className="panel"><div className="sectionhead"><h2>Incident queue</h2><button className="secondary" onClick={()=>setView('Incidents')}>View incidents</button></div>{incidentList}</section></>}{view==='Incidents'&&<section className="panel">{incidentList}</section>}{view==='Audit log'&&<section className="panel"><h2>Incident activity</h2>{data.audit.length===0?<p className="muted">No activity yet. Acknowledge an incident to create an audit entry.</p>:<div className="tablewrap"><table><thead><tr><th>Action</th><th>Incident</th><th>Time</th></tr></thead><tbody>{data.audit.map(e=><tr key={e.id}><td>{e.action}</td><td>INC-{String(e.incident_id).padStart(4,'0')}</td><td>{new Date(e.created_at).toLocaleString()}</td></tr>)}</tbody></table></div>}</section>}</>}</main></div>;
}
createRoot(document.getElementById('root')!).render(<App/>);
