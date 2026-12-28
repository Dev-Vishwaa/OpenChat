import fs from "node:fs";
import path from "node:path";

export function installReplies(root, replace) {
  // The Google SDK can serialize the HTTP status into errorMessage while
  // discarding the transport status. Recover only a complete provider envelope.
  replace("packages/adapter-kit/src/model-errors.ts", "for (const detail of text) {", [
    "for (const detail of text) {",
    "    if (detail.length <= 32768 && detail.trimStart().startsWith('{')) {",
    "      try {",
    "        const providerError = JSON.parse(detail)?.error;",
    "        if (providerError?.status === 'UNAVAILABLE' && providerError.code === 503)",
    "          statuses.add(503);",
    "      } catch { /* Plain provider errors still use the normal rules. */ }",
    "    }",
  ].join("\n"));
  const streaming = "apps/web/src/lib/response-streaming.ts";
  replace(streaming, "Saved choice wins. Nothing saved leaves streaming off.",
    "Stream by default in OpenChat. An explicit preference always wins.");
  replace(streaming, "return normalizeResponseStreamingPreference(stored);",
    'return normalizeResponseStreamingPreference(stored ?? "on");');
  const adapters = "packages/adapters/src/";
  const executor = adapters + "executor.ts";
  const runtime = adapters + "pi-runtime.ts";
  fs.copyFileSync(path.join(import.meta.dirname, "openchat-turn.ts"),
    path.join(root, adapters, "openchat-turn.ts"));
  replace("packages/adapter-kit/src/types.ts", "export interface AgentRunRequest {",
    'export interface AgentRunRequest {\n  openChatReply?: { kind: "social" | "explain" | "rephrase"; instructions: string };');
  replace(executor, 'import { completeRun, consumeRunEvents, failRun } from "./run-turn.js";',
    'import { planReply } from "./openchat-turn.js";\nimport { completeRun, consumeRunEvents, failRun } from "./run-turn.js";');
  const runMarker = "const runtimeEvents = deps.runtime.run(";
  const existing = fs.readFileSync(path.join(root,executor),"utf8");
  const startPlan = existing.indexOf("const openChatReply = run.trigger");
  const endPlan = existing.indexOf(runMarker);
  if (endPlan < 0 || (startPlan >= 0 && (endPlan < startPlan || endPlan - startPlan > 1400)))
    throw Error("Review existing turn routing");
  const plan = [
      "const openChatReply = run.trigger === 'user' && sourceMessage?.role === 'user' &&",
      "            !voiceCall && !messagingChannelRun && !replyContext &&",
      "            !turnCheckpoint && !takeoverResume && !heldForTakeover && !approvalContinuation &&",
      "            !invokedSkill && !currentRunRequiresImageInput && !currentTurnImages?.length &&",
      "            !currentTurnFiles.length && !scripted &&",
      "            Array.isArray(sourceMessage.blocks) && sourceMessage.blocks.length === 1 &&",
      "            typeof sourceMessage.blocks[0] === 'object' && sourceMessage.blocks[0] !== null &&",
      "            !Array.isArray(sourceMessage.blocks[0]) &&",
      "            sourceMessage.blocks[0]?.kind === 'text' && sourceMessage.blocks[0].text === task.prompt",
      "              ? planReply(task.prompt, runIdentityInstruction(bot, run.trigger),",
      "                  thread.groupId ? groupContext ?? null : undefined) : undefined;",
      "          " + runMarker,
    ].join("\n");
  replace(executor, startPlan >= 0 ? existing.slice(startPlan,endPlan+runMarker.length) : runMarker,plan);
  replace(executor,"contextStrategy: deps.contextStrategy,", "openChatReply,\n              contextStrategy: deps.contextStrategy,");
  replace(runtime, 'import { Agent } from "@earendil-works/pi-agent-core";',
    'import { Agent } from "@earendil-works/pi-agent-core";\nimport { replyRouter } from "./openchat-turn.js";');
  replace(runtime, "const fallbackState: FallbackStreamState = {",
    "const route = replyRouter(request.openChatReply, () => seenSteeringIds.length > 0);\n        const fallbackState: FallbackStreamState = {");
  replace(runtime,'withCloudflareAuth(target.config, options),',
    'route.options(target.config, withCloudflareAuth(target.config, options)),');
  replace(runtime, 'steeringMode: "all",', 'steeringMode: "all",\n          prepareRequest: route.prepareRequest,');

  // Only hold text which could still become a secret when another chunk
  // arrives. Preserve the original overlap, skip and UTF-16 handling.
  const core = "packages/core/src/events.ts";
  const start = "      // A match a later chunk completes";
  const end = "      let offset = covered;";
  const source = fs.readFileSync(path.join(root, core), "utf8");
  if (!source.includes("// Hold only possible secret prefixes")) {
    const i = source.indexOf(start);
    const j = source.indexOf(end, i);
    if (i < 0 || j < 0 || j - i > 650) throw Error("Review the streaming redactor");
    replace(core, source.slice(i, j), [
      "      // Hold only possible secret prefixes across chunk boundaries. A full",
      "      // match may still overlap such a prefix, handled by covered below.",
      "      let cut = buffer.length;",
      "      if (!final && maxLength > 1) {",
      "        for (const value of values) {",
      "          const from = Math.max(0, buffer.length - value.length + 1);",
      "          for (let at = buffer.indexOf(value[0]!, from); at >= 0 && at < cut; at = buffer.indexOf(value[0]!, at + 1)) {",
      "            if (value.startsWith(buffer.slice(at))) { cut = at; break; }",
      "          }",
      "        }",
      "      }", "",
    ].join("\n"));
  }
}
