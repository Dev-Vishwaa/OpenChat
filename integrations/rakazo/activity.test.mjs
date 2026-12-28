import test from "node:test";
import assert from "node:assert/strict";
import { projectMessages } from "./runtime/packages/core/src/events.ts";
import { reduceThreadSnapshot } from "./runtime/apps/web/src/lib/thread-events.ts";
import { resolveToolActivityPreference } from "./runtime/apps/web/src/lib/tool-activity-preference.ts";
import { flushPendingTools } from "./runtime/packages/adapters/src/run-progress.ts";
import { appendToolCompletionAudit } from "./runtime/packages/adapters/src/tool-completion-audit.ts";
import { finalBlocksAfterMidTurnProgress } from "./runtime/packages/adapters/src/user-progress.ts";
import { MessageBlock } from "./runtime/packages/contracts/src/events.ts";
import { renderableMessageBlocks } from "./runtime/apps/web/src/lib/tool-activity-view.ts";
import { completionMessageSegments } from "./runtime/packages/adapters/src/run-replies.ts";

test("first launch shows activity and explicit off survives reload", () => {
  assert.equal(resolveToolActivityPreference({stored:null}), "on");
  assert.equal(resolveToolActivityPreference({stored:"OFF"}), "off");
  assert.equal(resolveToolActivityPreference({storage:{getItem(){ throw Error(); }}}), "on");
});

const event = (seq, type, executionId, extra={}) => ({
  id:String(seq),runId:"r",botId:"b",threadId:"t",seq,type,
  createdAt:new Date(0).toISOString(),payload:{name:"attach_file", executionId,...extra},
});
test("no serialized file receipts in verified game replies or file-only fallback",()=>{
  const receipt = JSON.stringify({ok:true,artifactId:"test",browserReview:[{},{}],reviewedSha256:"a".repeat(64)});
  const confirmation = "Attached the game after desktop and phone checks in Brave.";
  const step={kind:"steps",steps:[{label:"Attach file",count:1,reviewedInBrave:true}]};
  const raw={kind:"text",text:receipt+confirmation};
  assert.deepEqual(renderableMessageBlocks([step,raw],true),[step,{kind:"text",text:confirmation}]);
  assert.deepEqual(renderableMessageBlocks([step,raw],false),[{kind:"text",text:confirmation}]);
  assert.deepEqual(renderableMessageBlocks([raw],true),[raw]);
  assert.deepEqual(renderableMessageBlocks([step,{kind:"text",text:receipt}],true),[step]);
  assert.deepEqual(completionMessageSegments([step],{emptyResponseText:"Missing text"}),[step]);
});
test("live, reloaded and interleaved steps agree even with incomplete text", () => {
  const events=[
    event(1,"thread.progress",null,{text:"Here is"}),
    event(2,"agent.tool.called","one",{braveReview:true}),
    event(3,"agent.tool.called","two"),
    event(4,"agent.tool.completed","two",{outcome:"error",error:"private diagnostic",durationMs:34}),
    event(5,"agent.tool.completed","one",{outcome:"succeeded",reviewedSha256:"a".repeat(64),browserReview:[{},{}],durationMs:5020}),
  ];
  let state={messages:[],cursor:0};
  for(const e of events) {
    state=reduceThreadSnapshot(state,e);
    const blocks=state.messages[0].blocks;
    assert.deepEqual(blocks, projectMessages(events.slice(0,e.seq))[0].blocks);
    if(e.seq===2) assert.equal(blocks[0].steps[0].label,"Check in brave and attach");
    if(e.seq===4) assert.equal(blocks[0].steps[0].outcome,undefined);
  }
  const [a,b]=state.messages[0].blocks[0].steps;
  assert.equal(a.reviewedInBrave,true);
  assert.equal(a.durationMs,5020);
  assert.equal(b.outcome,"error");
  assert.ok(!JSON.stringify(state).includes("private diagnostic"));
});

test("durable activity survives a tool-only finish including early or late completion",async()=>{
  const reply={messageSegments:[],pendingToolNames:[],completedSteps:new Map()};
  const target={completedSteps:reply.completedSteps};
  const deps={events:{append:async()=>{}}};
  for (const id of ["1","2"]) {
    reply.pendingToolNames.push({name:"read_file",executionId:id});
    if(id==="2") flushPendingTools(reply);
    await appendToolCompletionAudit(deps,target,{name:"read_file",executionId:id,durationMs:8,paused:id==="2"});
    flushPendingTools(reply);
  }
  const saved=finalBlocksAfterMidTurnProgress(reply.messageSegments,true);
  const block=MessageBlock.parse(saved[0]);
  assert.deepEqual(block.steps.map(s=>s.outcome),["succeeded","paused"]);
  assert.equal(reply.completedSteps.size,0);
});
