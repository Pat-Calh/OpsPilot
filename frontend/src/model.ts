export type Host = {name:string;role:string;cpu:number;memory:number;status:string;uptime:string};
export type Incident = {id:number;title:string;host:string;severity:string;status:'open'|'acknowledged'|'resolved';created_at:string};
export type Audit = {id:number;incident_id:number;action:string;created_at:string};
export type Dashboard = {mode:string;hosts:Host[];incidents:Incident[];audit:Audit[];runbook:{title:string;hypothesis:string;steps:string[];mode:string}};
export function summarize(d:Dashboard) {
  return {hosts:d.hosts.length,healthy:d.hosts.filter(h=>h.status==='healthy').length,active:d.incidents.filter(i=>i.status!=='resolved').length};
}
export function nextAction(status:Incident['status']):'acknowledge'|'resolve'|null {
  return status==='open'?'acknowledge':status==='acknowledged'?'resolve':null;
}
