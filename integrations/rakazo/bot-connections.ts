import { mkdir, readFile, rename, unlink, writeFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import { join, resolve } from "node:path";

type Scope = { userId:string; spaceId:string; botId:string };
export const botProviders = ["nvidia", "google"] as const;

// Only opaque connection IDs live here. The API and worker resolve them using
// the existing tenant-scoped, encrypted credential store on every run.
function fileFor(scope: Scope, provider:string) {
  if (!process.env.DATA_DIR || !botProviders.some(p => p === provider))
    throw Error("Unavailable bot provider");
  for (const part of [scope.userId,scope.spaceId,scope.botId]) {
    if (!/^[a-zA-Z0-9_-]{1,128}$/.test(part)) throw Error("Invalid workspace identity");
  }
  const root = resolve(process.env.DATA_DIR, "../bot-connections");
  return {root, file:join(root,[scope.userId,scope.spaceId,scope.botId,provider].join("."))};
}

export async function readConnections(scope: Scope) {
  const result: Record<string,string> = Object.create(null);
  if (!process.env.DATA_DIR) return result;
  for (const provider of botProviders) {
    const {file}=fileFor(scope,provider);
    try {
      const id=(await readFile(file,"utf8")).trim();
      if (!/^[a-zA-Z0-9_-]{1,128}$/.test(id)) throw Error("Invalid bot connection");
      result[provider]=id;
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    }
  }
  return result;
}

export async function saveConnection(scope:Scope,provider:string,id:string|null) {
  const {root,file}=fileFor(scope,provider);
  if (id===null) {
    await unlink(file).catch(error=>{if (error.code!=="ENOENT") throw error;});
    return;
  }
  if (!/^[a-zA-Z0-9_-]{1,128}$/.test(id)) throw Error("Invalid connection");
  await mkdir(root,{recursive:true,mode:0o700});
  const temp=join(root,randomUUID());
  try {
    await writeFile(temp,id,{flag:"wx",mode:0o600});
    await rename(temp,file);
  } finally {
    await unlink(temp).catch(()=>{});
  }
}

export function botBackups<T extends {provider:string;modelId:string;credentialId?:string|null}>(
    backups:T[], connections:Record<string,string>) {
  const seen=new Set<string>();
  return backups.flatMap(choice=>{
    const id=connections[choice.provider];
    if (!id) return [choice];
    const identity=JSON.stringify([choice.provider,choice.modelId,id]);
    if (seen.has(identity)) return [];
    seen.add(identity);
    return [{...choice,credentialId:id}];
  });
}
