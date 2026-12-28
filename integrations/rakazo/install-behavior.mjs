// Apply only the shared turn behavior to an existing OpenChat runtime. The
// installed adapters can also contain local game, streaming and review fixes.
import fs from "node:fs";
import path from "node:path";
import {pathToFileURL} from "node:url";

export function installBehavior(root) {
  const adapters = path.join(root, "packages/adapters/src");
  const edits = new Map();
  function patch(file, before, after) {
    const name = path.join(adapters, file);
    const src = edits.get(name) ?? fs.readFileSync(name, "utf8");
    if (src.includes(after)) return;
    if (!src.match(before)) throw Error("Review bot behavior compatibility in " + file);
    edits.set(name, src.replace(before, () => after));
  }
  const executor = "executor.ts";
  const runtime = "pi-runtime.ts";
  patch(executor, /import \{ planReply \} from "\.\/openchat-turn\.js";/,
    'import { botTurn } from "./bot-behavior.js";\nimport { planReply } from "./openchat-turn.js";');
  patch(executor, /const runtimeEvents = deps\.runtime\.run\(/,
    ['const behavior = botTurn(task.prompt, run.trigger === "user" && sourceMessage?.role === "user" &&',
     '            !messagingChannelRun && !invokedSkill && !scripted && !approvalContinuation && !turnCheckpoint, Boolean(thread.groupId));',
     '          const runtimeEvents = deps.runtime.run('].join("\n"));
  patch(executor, /openChatReply,\s+(?:openChatGameBrief:[\s\S]{1,640}?)?contextStrategy: deps\.contextStrategy,/,
    ['openChatReply,',
     '              openChatDraft: behavior.draft,',
     '              openChatGameBrief: behavior.game ? task.prompt : undefined,',
     '              openChatGameBuild: behavior.game,',
     '              contextStrategy: deps.contextStrategy,'].join("\n"));
  patch(executor, /botInstructions: runIdentityInstruction\(bot, run\.trigger\),/,
    'botInstructions: [runIdentityInstruction(bot, run.trigger), behavior.guidance].filter(Boolean).join("\\n"),');
  patch("../../adapter-kit/src/types.ts", /export interface AgentRunRequest \{/,
    'export interface AgentRunRequest {\n  openChatDraft?: string;');
  patch(runtime, /import \{ replyRouter \} from "\.\/openchat-turn\.js";/,
    'import { draftRequest } from "./bot-behavior.js";\nimport { replyRouter } from "./openchat-turn.js";');
  patch(runtime, /prepareRequest: route\.prepareRequest,/,
    'prepareRequest: request.openChatDraft ? draftRequest(request.openChatDraft, () => seenSteeringIds.length > 0) : route.prepareRequest,');
  const identity = "run-instructions.ts";
  if (fs.readFileSync(path.join(adapters, identity),"utf8").includes("OPENCHAT_REVIEW_GUIDE")) {
    patch(identity, /const rawInstructions = bot\.instructions \?\? "";[\s\S]{1,340}?\.join\("\\n"\);/,
      'const instructions = bot.instructions?.trim() ?? "";');
  }
  // The HTML verifier belongs to the artifact type, independent of bot names.
  const review = "web-review.ts";
  if (fs.existsSync(path.join(adapters, review))) {
    patch(review, /needsBraveReview\(botName: string, path: string\) \{\s+return botName\.trim\(\)\.toLowerCase\(\) === "vibe coder" && /,
      'needsBraveReview(_botName: string, path: string) {\n  return ');
  }
  for (const file of ["bot-behavior.ts", "bot-behavior.json"]) {
    fs.copyFileSync(path.join(import.meta.dirname,file), path.join(adapters,file));
  }
  for (const [name, text] of edits) fs.writeFileSync(name,text);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  installBehavior(path.join(import.meta.dirname,"runtime"));
}
