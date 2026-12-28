import { useEffect, useState } from "react";

type Credential = { id:string; label:string; provider:string };
type Mapping = Record<string,string>;

async function connections(botId:string, change?:{provider:string;credentialId:string|null}) {
  const response = await fetch("/api/openchat/bot-connections", {
    method:"POST", cache:"no-store", signal:AbortSignal.timeout(6000),
    headers:{"Content-Type":"application/json","X-OpenChat-Bots":"1"},
    body:JSON.stringify({botId,...change}),
  });
  if (!response.ok) throw Error();
  return await response.json() as Mapping;
}

export function BotConnections({botId,credentials,active}:{
  botId:string;credentials:readonly Credential[];active?:string|null
}) {
  const [links,setLinks]=useState<Mapping>();
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState("");
  const [load,setLoad]=useState(0);
  useEffect(()=>{
    let cancelled=false;
    setMessage("");
    connections(botId).then(result=>{ if (!cancelled) setLinks(result); },
      ()=>{ if (!cancelled) setMessage("Could not load API connections."); });
    return ()=>{cancelled=true;};
  },[botId,load]);
  async function save(provider:string,id:string) {
    setBusy(true);
    setMessage("Saving…");
    try {
      setLinks(await connections(botId,{provider,credentialId:id || null}));
      setMessage("Saved for the next request.");
    } catch {
      setMessage("Could not save this connection. Try again.");
    } finally {
      setBusy(false);
    }
  }
  const rows=["nvidia","google"].filter(p=>links?.[p] || credentials.some(c=>c.provider===p));
  if (!rows.length) return null;
  return <fieldset className="space-y-2 border-t border-border pt-3">
    <legend className="sr-only">Bot API connections</legend>
    <div className="text-xs font-medium text-muted-foreground">API connections</div>
    {rows.map(provider=>{
      const choices=credentials.filter(c=>c.provider===provider);
      const id=links?.[provider] ?? "";
      const name=provider==="nvidia" ? "NVIDIA" : "Google";
      return <label key={provider} className="flex min-h-9 items-center justify-between gap-3 text-sm">
        <span>{name}{active===provider && <span className="ms-1.5 text-xs text-muted-foreground">Primary</span>}</span>
        <select aria-label={name+" API connection"} value={id} disabled={!links || busy}
          className="max-w-2/3 truncate rounded-lg border border-border bg-background px-2 py-1.5 text-sm text-foreground"
          onChange={e=>void save(provider,e.currentTarget.value)}>
          <option value="">Workspace default</option>
          {id && !choices.some(c=>c.id===id) && <option value={id} disabled>Disconnected</option>}
          {choices.map(c=><option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
      </label>;
    })}
    <div className="text-xs leading-relaxed text-muted-foreground" role="status">
      {message || "Each connection applies when this bot uses that provider. Changes save automatically."}
      {!links && message && <button type="button" className="ms-2 underline" onClick={()=>setLoad(n=>n+1)}>Retry</button>}
    </div>
  </fieldset>;
}
