import { FormEvent, ReactNode, useEffect, useState } from "react";
import { authRequest } from "./api";

type Me = { id: number; username: string; admin: boolean; role: string; project_id: number | null };
type Project = { id: number; name: string };
export default function SessionGate({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  async function load() {
    try {
      setMe(await authRequest<Me>("/api/auth/me"));
      setProjects(await authRequest<Project[]>("/api/auth/projects"));
    } catch { setMe(null); } finally { setLoading(false); }
  }
  useEffect(() => { void load(); }, []);
  async function login(e: FormEvent) {
    e.preventDefault(); setError("");
    try {
      await authRequest("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, password }) });
      setPassword(""); await load();
    } catch (e) { setError(String(e)); }
  }
  if (loading) return <p>Loading session…</p>;
  if (!me) return <main className="main"><h1>Sign in to OFC</h1><form onSubmit={login}>
    <label>Username<input autoComplete="username" value={username} onChange={e => setUsername(e.target.value)} /></label>
    <label>Password<input type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} /></label>
    <button type="submit">Sign in</button><p role="alert">{error}</p>
    <p>Ask your administrator for a local account and project membership.</p>
  </form></main>;
  return <><div className="session-bar"><span>{me.username} · {me.role}</span>{" "}
    <label>Project <select aria-label="Project" value={me.project_id ?? ""} onChange={async e => {
      await authRequest(`/api/auth/project/${e.target.value}`, { method: "POST" }); window.location.assign("/");
    }}><option value="" disabled>Select project</option>{projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>{" "}
    <button onClick={async () => { await authRequest("/api/auth/logout", { method: "POST" }); setMe(null); }}>Sign out</button>
  </div>{me.project_id ? children : <p>No projects assigned. Contact your administrator.</p>}</>;
}
