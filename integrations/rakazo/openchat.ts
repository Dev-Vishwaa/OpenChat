// The bot API keeps Google credentials private and checks membership and
// session on every generation.
import { timingSafeEqual } from "node:crypto";
import { parseModelSecret } from "@rakazo/adapters";
import { runAsTenant } from "@rakazo/db";
import type { Hono } from "hono";
import type { Actor } from "@rakazo/contracts";
import type { RouterDeps } from "./router.js";
import { botProviders, readConnections, saveConnection } from "./bot-connections.js";

export function linkOpenChat(
  app: Hono,
  prisma: RouterDeps["prisma"],
  secrets: RouterDeps["secrets"],
  sessionActor: (request: Request) => Promise<Actor | null>,
) {
  const token = process.env.OPENCHAT_BOT_LINK;
  if (!token) return;
  const expected = Buffer.from(token);
  app.post("/api/openchat/bot-connections", async c => {
    c.header("Cache-Control","no-store");
    if (c.req.header("origin") !== process.env.WEB_ORIGIN ||
        c.req.header("x-openchat-bots") !== "1" ||
        !c.req.header("content-type")?.startsWith("application/json")) return c.notFound();
    const actor = await sessionActor(c.req.raw);
    if (!actor || actor.userId !== process.env.OPENCHAT_BOT_OWNER) return c.notFound();
    const input = await c.req.json().catch(()=>null);
    if (typeof input?.botId !== "string") return c.notFound();
    const scope = { userId:actor.userId,spaceId:actor.spaceId,botId:input.botId };
    return runAsTenant(actor,async()=>{
      const bot = await prisma.bot.findFirst({
        where:{id:scope.botId,userId:scope.userId,spaceId:scope.spaceId,archivedAt:null},
        select:{id:true}
      });
      if (!bot) return c.notFound();
      if ("credentialId" in input) {
        const {provider,credentialId} = input;
        if (!botProviders.some(p=>p===provider)) return c.notFound();
        if (credentialId !== null && (typeof credentialId !== "string" ||
            !await prisma.userModelCredential.findFirst({
              where:{id:credentialId,userId:actor.userId,provider},select:{id:true}
            }))) return c.notFound();
        await saveConnection(scope,provider,credentialId);
      }
      return c.json(await readConnections(scope));
    });
  });
  // Only the paired OpenChat server can resolve a specialist. Never return
  // credentials, credential IDs or private instructions to the web client.
  app.get("/internal/openchat/team", async c => {
    const given = Buffer.from(c.req.header("x-openchat-link") ?? "");
    if (given.length !== expected.length || !timingSafeEqual(given, expected)) return c.notFound();
    const actor = await sessionActor(new Request(c.req.url, {
      headers:{cookie:c.req.header("cookie") ?? ""}
    }));
    if (!actor || actor.userId !== process.env.OPENCHAT_BOT_OWNER) return c.notFound();
    c.header("Cache-Control","no-store");
    const id = c.req.query("id");
    return runAsTenant(actor,async()=>{
      const bots = await prisma.bot.findMany({
        where:{userId:actor.userId,spaceId:actor.spaceId,archivedAt:null,...(id ? {id} : {})},
        select:{id:true,name:true,modelProvider:true,modelId:true,description:!!id,instructions:!!id},
        orderBy:{name:"asc"}
      });
      const primary = await prisma.userModelRoleChoice.findFirst({
        where:{userId:actor.userId,role:"main",position:0}
      });
      return c.json(bots.map(bot=>({
        id:bot.id,name:bot.name,
        provider:bot.modelProvider ?? primary?.provider,
        model:bot.modelId ?? primary?.modelId,
        ...(id ? {instructions:bot.instructions,description:bot.description} : {})
      })));
    });
  });
  app.on(["GET","POST"],"/internal/openchat/chat/completions", async c => {
    const given = Buffer.from(c.req.header("x-openchat-link") ?? "");
    if (given.length !== expected.length || !timingSafeEqual(given, expected)) return c.notFound();
    const actor = await sessionActor(new Request(c.req.url, {
      headers: {cookie:c.req.header("cookie") ?? ""}
    }));
    if (!actor) return c.json({error:{message:"Open Bots to refresh your session."}},401);
    const botId = c.req.header("x-openchat-bot");
    const input = c.req.method === "POST" ? await c.req.json() : null;
    let provider = "google";
    const saved = await runAsTenant(actor, async () => {
      let credential: string | undefined;
      if (botId) {
        if (actor.userId !== process.env.OPENCHAT_BOT_OWNER || !input) return;
        const scope = {userId:actor.userId,spaceId:actor.spaceId,botId};
        const bot = await prisma.bot.findFirst({
          where:{id:botId,userId:scope.userId,spaceId:scope.spaceId,archivedAt:null},
          select:{modelProvider:true,modelId:true}
        });
        if (!bot) return;
        const primary = await prisma.userModelRoleChoice.findFirst({
          where:{userId:actor.userId,role:"main",position:0}
        });
        provider = bot.modelProvider ?? primary?.provider ?? "";
        if (!botProviders.some(p=>p===provider) || input.model !== (bot.modelId ?? primary?.modelId)
            || provider !== c.req.header("x-openchat-provider")) return;
        credential = (await readConnections(scope))[provider] ??
          (primary?.provider === provider ? primary.credentialId ?? undefined : undefined);
      }
      const credentials = await prisma.userModelCredential.findMany({
        where:{userId:actor.userId,provider,...(credential ? {id:credential} : {})}, orderBy:{updatedAt:"desc"}, take:2,
        select:{secretId:true}
      });
      // Never choose between multiple personal billing accounts implicitly.
      const [connection] = credentials;
      if (credentials.length !== 1 || !connection) return;
      const row = await prisma.secret.findFirst({
        where:{id:connection.secretId,userId:actor.userId,spaceId:null,kind:"model"}
      });
      if (row) return parseModelSecret(await secrets.load(row.ciphertext,row.id));
    });
    if (saved?.kind !== "api_key") return c.json({error:{message:"Select a valid API connection in Bots."}},403);
    if (c.req.method !== "POST") return new Response(null,{status:204});
    if ((!botId && input?.model !== process.env.OPENCHAT_GEMINI_MODEL) || !Array.isArray(input?.messages) ||
        input.stream !== true) return c.json({error:{message:"Invalid model request."}},400);
    try {
      const endpoint = provider === "nvidia" ? "https://integrate.api.nvidia.com/v1/chat/completions"
        : "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions";
      const response = await fetch(endpoint,{
        method:"POST",redirect:"error",signal:c.req.raw.signal,
        headers:{"Content-Type":"application/json",Authorization:"Bearer "+saved.key},
        body:JSON.stringify(input)
      });
      if (!response.ok) {
        await response.body?.cancel();
        return new Response(JSON.stringify({error:{message:"The provider declined the model request."}}),
          {status:response.status,headers:{"Content-Type":"application/json"}});
      }
      return new Response(response.body,{headers:{"Content-Type":"text/event-stream","Cache-Control":"no-store"}});
    } catch {
      return c.json({error:{message:"Model connection failed."}},502);
    }
  });
}
