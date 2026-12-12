import { FormEvent, useEffect, useState } from "react";
import { authRequest } from "../api";
export default function AdminPage() {
  const [message,setMessage]=useState("");
  const [audit,setAudit]=useState<Record<string,unknown>[]>([]);
  async function submit(e: FormEvent<HTMLFormElement>,path:string,convert:(data:FormData)=>unknown) {
    e.preventDefault(); const form=e.currentTarget;
    try { await authRequest(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(convert(new FormData(form)))}); setMessage("Saved"); form.reset(); }
    catch(e){setMessage(String(e));}
  }
  useEffect(()=>{void authRequest<Record<string,unknown>[]>("/api/admin/audit").then(setAudit).catch(e=>setMessage(String(e)));},[]);
  return <><h1>Administration</h1><p role="status">{message}</p>
    <section className="panel"><h2>Create local account</h2><form onSubmit={e=>void submit(e,"/api/admin/users",d=>({username:d.get("username"),password:d.get("password"),admin:false}))}>
      <label>New username<input name="username" required autoComplete="off" /></label>
      <label>Initial password<input name="password" type="password" minLength={14} required autoComplete="new-password" /></label>
      <button>Create account</button></form></section>
    <section className="panel"><h2>Create project</h2><form onSubmit={e=>void submit(e,"/api/admin/projects",d=>({name:d.get("name")}))}><label>Project name<input name="name" required /></label><button>Create project</button></form></section>
    <section className="panel"><h2>Assign membership</h2><form onSubmit={async e=>{e.preventDefault();const d=new FormData(e.currentTarget);try{await authRequest(`/api/admin/projects/${d.get("project")}/members`,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({user_id:Number(d.get("user")),role:d.get("role")})});setMessage("Membership saved");}catch(e){setMessage(String(e));}}}>
      <label>Project ID<input name="project" type="number" required /></label><label>User ID<input name="user" type="number" required /></label><label>Role<select name="role"><option value="author">Author</option><option value="reviewer">Reviewer</option></select></label><button>Assign membership</button></form></section>
    <details><summary>Recent audit decisions</summary><pre>{JSON.stringify(audit,null,2)}</pre></details>
  </>;
}
