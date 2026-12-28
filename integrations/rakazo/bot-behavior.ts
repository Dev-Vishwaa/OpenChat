import type {AgentContext, PrepareRequest} from "@earendil-works/pi-agent-core";
import spec from "./bot-behavior.json" with {type: "json"};

const rules = Object.fromEntries(Object.entries(spec.rules).map(([k, pattern]) =>
  [k, new RegExp(pattern, "i")])) as Record<keyof typeof spec.rules, RegExp>;

// Only the current human message can select an action. Never classify the
// assembled model prompt, which may include quoted messages and file contents.
export function botTurn(text: string, human: boolean, group: boolean) {
  const brief = human ? text.trim().replace(/\s+/g, " ").replaceAll("’", "'") : "";
  const draft = rules.additionalAction.test(brief) ? undefined :
    rules.prompt.test(brief) ? spec.prompt : rules.plan.test(brief) ? spec.plan : undefined;
  const build = !draft && rules.webBuild.test(brief) && rules.action.test(brief) && !rules.advice.test(brief);
  const game = build && !group && /\b(?:game|playable|gameplay)\b/i.test(brief);
  const guidance = [human && spec.core.join("\n"), build && process.env.OPENCHAT_REVIEW_GUIDE]
    .filter(Boolean).join("\n");
  return {draft, game, guidance};
}

const reads = new Set(["read_file", "list_files", "search_history", "read_history"]);

// Keep the full history, plus only read tools already granted for this turn.
// Pi uses context.tools for execution and system.toolsAdded for the provider.
export function draftRequest(instruction: string, steered: () => boolean): PrepareRequest {
  let prior: AgentContext | undefined;
  let length = 0;
  return ({context}) => {
    if (steered()) {
      if (!prior) return;
      const restored = {...prior, messages: [...prior.messages, ...context.messages.slice(length)]};
      prior = undefined;
      return {context: restored};
    }
    if (prior) return;
    prior = context;
    const messages: AgentContext["messages"] = context.messages.map(message =>
      message.role === "system" && message.toolsAdded
        ? {...message, toolsAdded: message.toolsAdded.filter(tool => reads.has(tool.name))}
        : message);
    const last = messages.at(-1);
    if (instruction === spec.prompt && last?.role === "user") {
      const cue = "\n\n" + spec.promptOutput;
      messages[messages.length - 1] = {...last, content: typeof last.content === "string"
        ? last.content + cue : [...last.content, {type: "text", text: cue}]};
    }
    messages.unshift({role: "system", content: instruction, timestamp: Date.now()});
    length = messages.length;
    return {context: {...context, tools: context.tools?.filter(tool => reads.has(tool.name)), messages}};
  };
}
