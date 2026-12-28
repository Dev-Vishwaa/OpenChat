// Apply integration points to the independent local runtime, never the source checkout.
import fs from "node:fs";
import path from "node:path";
import { brandWorkspace } from "./branding.mjs";
import { installReplies } from "./replies.mjs";
import { installBehavior } from "./install-behavior.mjs";
const root = path.join(import.meta.dirname, "runtime");
// Restore pnpm peer type lookups within the offline copy. The upstream
// manifests pin each of these packages, already installed in the local store.
const typeRoot = path.join(root,"node_modules","@types");
fs.mkdirSync(typeRoot,{recursive:true});
for (const [name, local] of Object.entries({
    node:"node_modules/.pnpm/@types+node@24.19.2/node_modules/@types/node",
    ws:"packages/adapters/node_modules/@types/ws",
    react:"packages/ui-web/node_modules/@types/react",
    "react-dom":"packages/ui-web/node_modules/@types/react-dom",
})) {
    const target = path.join(typeRoot,name);
    const source = fs.realpathSync(path.join(root,local));
    if (!source.startsWith(root+path.sep)) throw Error("External dependency: "+name);
    if (!fs.existsSync(target)) fs.symlinkSync(source,target,"junction");
    if (fs.realpathSync(target)!==source) throw Error("Review local types: "+name);
}
const supervisor = "infra/sandboxes/supervisor/src/";
fs.copyFileSync(path.join(import.meta.dirname,"windows-home.ts"),path.join(root,supervisor,"windows-home.ts"));
replace(supervisor+"index.ts", 'import { assertComputerHomeWritable } from "./home-ownership.js";',
    'import { assertComputerHomeWritable } from "./home-ownership.js";\nimport {checkWindowsHome} from "./windows-home.js";');
replace(supervisor+"index.ts", "await assertComputerHomeWritable(serviceHomePath, effectiveUid, effectiveGid);",
    'if(process.platform === "win32") await checkWindowsHome(docker,dataDir,serviceHomePath,COMPUTER_IMAGE,computerUser);\n        else await assertComputerHomeWritable(serviceHomePath, effectiveUid, effectiveGid);');
// Imported bots keep their IDs. Scope Docker discovery and cleanup to this
// installation even when the original supervisor is running alongside it.
for (const file of ["computer-spec.ts","supervisor-logic.ts","index.ts"]) {
    const name = path.join(root,"infra/sandboxes/supervisor/src",file);
    const text = fs.readFileSync(name,"utf8");
    const scoped = text.replace(/\brakazo\.(botId|managed|spaceId|workspaceId|computerOwner)\b/g,"openchatRz.$1")
        .replace(/`rakazo-(computer|bot)-\$/g,"`openchat-rz-$1-$");
    if (text!==scoped) fs.writeFileSync(name,scoped);
}
fs.copyFileSync(path.join(import.meta.dirname,"openchat.ts"),path.join(root,"apps/api/src/openchat.ts"));
function replace(file, source, replacement) {
    const name = path.join(root,file);
    const text = fs.readFileSync(name,"utf8");
    if (text.includes(replacement)) return;
    if (!text.includes(source)) throw Error("Review compatibility for "+file);
    fs.writeFileSync(name,text.replace(source,()=>replacement));
}
// Only the authenticated OpenChat page may embed this build. Nested HTML
// viewers still require their own parent and their existing sandbox.
replace("apps/api/src/app.ts",'import { healthRoutes } from "./health.js";',
    'import { healthRoutes } from "./health.js";\nimport { linkOpenChat } from "./openchat.js";');
replace("apps/api/src/app.ts",'if (userDeviceHub && userDevices) {',
    'linkOpenChat(app,prisma,secrets,sessionActor);\n  if (userDeviceHub && userDevices) {');
replace("apps/web/vite.config.ts",'res.setHeader("content-security-policy", policy);',
    'const port = Number(process.env.OPENCHAT_PORT || 8000);\n' +
    '              const parent = "http://127.0.0.1:" + port;\n' +
    '              const framed = policy.replace("frame-ancestors \'none\'", "frame-ancestors " + parent)\n' +
    '                .replace("frame-ancestors \'self\'", "frame-ancestors \'self\' " + parent);\n' +
    '              res.setHeader("content-security-policy", framed);');
replace("packages/auth/src/index.ts",'advanced: { ipAddress:', 'advanced: { cookiePrefix: "openchat-rakazo", ipAddress:');
fs.copyFileSync(path.join(import.meta.dirname,"openchat-session.ts"),path.join(root,"packages/auth/src/openchat-session.ts"));
replace("packages/auth/src/index.ts",'import { betterAuth } from "better-auth";',
    'import { betterAuth } from "better-auth";\nimport { openChatSession } from "./openchat-session.js";');
replace("packages/auth/src/index.ts",'      signedBearer,',
    '      openChatSession(prisma),\n      signedBearer,');
brandWorkspace(root);
installReplies(root, replace);
installBehavior(root);
for (const folder of ["packages/adapters/src", "apps/api/src"]) {
    fs.copyFileSync(path.join(import.meta.dirname, "bot-connections.ts"), path.join(root,folder,"bot-connections.ts"));
}
const executor = "packages/adapters/src/executor.ts";
replace(executor, 'import { planReply } from "./openchat-turn.js";',
    'import { botBackups, readConnections } from "./bot-connections.js";\nimport { planReply } from "./openchat-turn.js";');
replace(executor, "const selected = selectConfiguredModel({",
    "const botLinks = await readConnections(run);\n        const selected = selectConfiguredModel({");
replace(executor, "if (pinError) {", [
    "const connection = selectedProvider && botLinks[selectedProvider];",
    "        if (connection && selectedProvider && selectedModelId) {",
    "          const linked = await findConnectedModelCredential(deps.prisma, deps.secretStore, run,",
    "            selectedProvider, selectedModelId, {credentialId:connection});",
    "          if (!linked) {",
    "            await failRunBeforeModel('Reconnect the API in this bot’s model settings.');",
    "            return;",
    "          }",
    "          selected.credential = linked;",
    "        }",
    "        if (pinError) {",
].join("\n"));
replace(executor, "(role) => role.backups,", "(role) => botBackups(role.backups, botLinks),");
replace(executor, "selectedModelId,\n                (values) => runSecrets.push(...values),",
    "selectedModelId,\n                (values) => runSecrets.push(...values),\n                { requireStoredSecret: Boolean(connection) },");
const panel = "apps/web/src/pages/shell/bot-panel.tsx";
fs.copyFileSync(path.join(import.meta.dirname,"BotConnections.tsx"),path.join(root,"apps/web/src/pages/shell/BotConnections.tsx"));
replace(panel, 'import { ChatModelPicker } from "./chat-model-picker";',
    'import { BotConnections } from "./BotConnections";\nimport { ChatModelPicker } from "./chat-model-picker";');
replace(panel, "{thinkingOptions.length ? (",
    "<BotConnections key={bot.id} botId={bot.id} active={effectiveProvider} credentials={credentials} />\n                {thinkingOptions.length ? (");
replace("packages/auth/src/index.ts",'appName: "OpenChat",',
    'appName: "OpenChat",\n    session: { expiresIn: 43200, disableSessionRefresh: true },');
replace("apps/web/public/theme.js",'const stored = localStorage.getItem(key);',
    'if (!localStorage.getItem(key)) localStorage.setItem(key, "dark");\n    const stored = localStorage.getItem(key);');
replace("apps/worker/src/health.ts",'= "/tmp/rakazo-worker-health.json";',
    '= process.env.OPENCHAT_WORKER_HEALTH || "/tmp/rakazo-worker-health.json";');
replace("packages/adapters/src/deployment-model.ts",'openrouter: env.OPENROUTER_API_KEY,',
    'nvidia: env.NVIDIA_API_KEY,\n    google: env.GEMINI_API_KEY,\n    openrouter: env.OPENROUTER_API_KEY,');
fs.writeFileSync(path.join(root,'.env'), '# Configuration is supplied by OpenChat.\n');
