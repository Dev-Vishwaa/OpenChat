import {test} from "node:test";
import assert from "node:assert/strict";
import {classifyTurn, planReply, replyRouter} from "./runtime/packages/adapters/src/openchat-turn.ts";
import {createStreamingRedactor, redactSecrets} from "./runtime/packages/core/src/events.ts";
import {mkdtemp,rm} from "node:fs/promises";
import {join} from "node:path";
import {readConnections,saveConnection,botBackups} from "./bot-connections.ts";

test("bot connections stay scoped to owner, space, bot and provider across reopens",async()=>{
  const dir=await mkdtemp(join(import.meta.dirname,".test-links-"));
  const previous=process.env.DATA_DIR;
  process.env.DATA_DIR=join(dir,"files");
  const a={userId:"user",spaceId:"demo",botId:"one"};
  try{
    await saveConnection(a,"nvidia","slot1");
    await saveConnection({...a,botId:"two"},"nvidia","slot2");
    await saveConnection(a,"google","slot3");
    const links=await readConnections(a);
    assert.deepEqual({...links},{nvidia:"slot1",google:"slot3"});
    assert.equal((await readConnections({...a,botId:"two"})).nvidia,"slot2");
    assert.equal((await readConnections({...a,spaceId:"other"})).nvidia,undefined);
    assert.equal((await readConnections({...a,userId:"other"})).nvidia,undefined);
    await assert.rejects(saveConnection({...a,botId:"../"},"google","slot3"));
    await assert.rejects(saveConnection(a,"other","slot4"));
    const backup={provider:"nvidia",modelId:"lightning",credentialId:"default"};
    assert.deepEqual(botBackups([backup,{...backup,credentialId:"other"}],links),[{...backup,credentialId:"slot1"}]);
    await saveConnection(a,"nvidia",null);
    assert.deepEqual({...await readConnections(a)},{google:"slot3"});
    assert.deepEqual(botBackups([backup],await readConnections(a)),[backup]);
  }finally{
    if(previous===undefined) delete process.env.DATA_DIR; else process.env.DATA_DIR=previous;
    await rm(dir,{recursive:true,force:true});
  }
});

test("conversational, explanatory and follow-up requests", () => {
  for (const q of ["hi", "Hey!", "just responsed hi?", "Just responded hi?", "Please reply with only OK", "who are you?"]) {
    assert.equal(classifyTurn(q), "social", q);
  }
  for (const q of ["What is photosynthesis?", "Define gravity.", "How do magnets work?"]) {
    assert.equal(classifyTurn(q), "explain", q);
  }
  assert.equal(classifyTurn("Make that simpler"), "rephrase");
});
test("group greetings preserve group context; collaborative work stays on the full agent",()=>{
  assert.match(planReply("hey team!", "Designer", "Group: editors").instructions,/Group: editors/);
  assert.equal(planReply("Introduce yourselves","Designer","Group: editors").kind,"social");
  assert.equal(planReply("hi","Designer",null),undefined);
  assert.equal(planReply("What is gravity?", "Designer", "Group: editors"),undefined);
  assert.equal(planReply("hi team, please review my slides","Designer","Group: editors"),undefined);
});
test("preserve full agent on tasks and uncertain inputs", () => {
  for (const q of ["hi run this", "hi\nsearch", "explain this PDF", "What is today's news?",
                   "What's the latest version of Python?", "What is the current price of gold?",
                   "review the code", "what is my task status?", "Research patents and make slides",
                   "what is in my email?", "Do it", "continue", "what did you just do?", "explain the attached file",
                   "compare groups", "who is the prime minister?", "how do I update it?", "check our progress"]) {
    assert.equal(classifyTurn(q), undefined, q);
  }
});
test("strip previous tool declarations, disable Lightning reasoning only on eligible turns, restore on steering", async () => {
  const model = {provider:"nvidia",id:"nvidia/nemotron-3.5-lightning-30b-a3b"};
  const state = {context:{messages:[{role:"system",content:"agent",toolsAdded:[{}]},
    {role:"user",content:"old data"},{role:"user",content:"hi"}],tools:[{name:"shell"}]},model,thinkingLevel:"medium"};
  let steered = false;
  const r = replyRouter(planReply("hi","Specialist"),()=>steered);
  const next = r.prepareRequest(state);
  assert.equal(next.thinkingLevel,"off");
  assert.deepEqual(next.context.tools,[]);
  assert.equal(next.context.messages.length,2);
  assert.match(next.context.messages[0].content,/Specialist/);
  assert.ok(!JSON.stringify(next.context).includes("old data"));
  const opts = r.options(model,{onPayload:body=>({...body,metadata:true})});
  const payload = await opts.onPayload({reasoning_effort:"high", chat_template_kwargs:{x:1}},model);
  assert.deepEqual(payload,{metadata:true,chat_template_kwargs:{x:1,enable_thinking:false}});
  assert.equal(r.options({provider:"google",id:"gemini-3.5-flash"},{}).onPayload,undefined);
  steered = true;
  next.context.messages.push({role:"assistant",content:"hi"},{role:"user",content:"now run a task"});
  const full = r.prepareRequest({...state,context:next.context});
  assert.deepEqual(full.context.tools,state.context.tools);
  assert.equal(full.context.messages.length,5);
  assert.equal(full.thinkingLevel,"medium");
  assert.equal(r.options(model,{}).onPayload,undefined);
  assert.equal(replyRouter(planReply("hi","Bot"),()=>true).prepareRequest(state),undefined);
});
test("do not display a partial secret; safe text streams immediately", () => {
  const s=createStreamingRedactor(["abcdefg-0123456789"]);
  assert.equal(s.push("Hello!"),"Hello!");
  assert.equal(s.push("abc"),"");
  assert.equal(s.push("defg-0123456789 "),"[redacted] ");
  const dropped=createStreamingRedactor(["test-private"]);
  dropped.push("test-"); dropped.skip();
  assert.equal(dropped.push("private done")+dropped.finish()," done");
});
test("redaction agrees with full-message filtering across overlapping matches and arbitrary splits", () => {
  const secrets=["abc","bcdef","efgh","12345","123","aa","aaa","xyz🌎","0123456789abcdef\n0123456789zzzzzz"];
  for (const text of ["abcde","aabcdefgh","abcabc","ab🐈abcde","xyz🌎 done","12345123","aaabaaa","0123456789abcdef!",
       "hi 0123456789zzzzzz","abca","abcdefgh12345","ab abcdefgh 🌎 🚀"]) {
    for(let size=1;size<=text.length;size++) {
      const r=createStreamingRedactor(secrets);
      let actual="";
      for (let i=0;i<text.length;i+=size) actual+=r.push(text.slice(i,i+size));
      assert.equal(actual+r.finish(),redactSecrets(text,secrets));
    }
  }
});
