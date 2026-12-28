import {test} from "node:test";
import assert from "node:assert/strict";
import {PiAgentRuntime} from "./runtime/packages/adapters/src/pi-runtime.ts";
import {planReply} from "./runtime/packages/adapters/src/openchat-turn.ts";
import {botTurn,draftRequest} from "./runtime/packages/adapters/src/bot-behavior.ts";
import {needsBraveReview} from "./runtime/packages/adapters/src/web-review.ts";
import {runIdentityInstruction} from "./runtime/packages/adapters/src/run-instructions.ts";
import assertSpec from "./bot-behavior.json" with {type:"json"};

const lightning = "nvidia/nemotron-3.5-lightning-30b-a3b";

test("new profiles inherit behavior, keep their own identity and use task-based checks",()=>{
  const names=["Creative Head","Head of all","Vibe Coder","Patent Searcher","Opportunist","Studio 47"];
  for(const name of names){
    const profile=runIdentityInstruction({name,instructions:"Use editorial language."},"user");
    assert.ok(profile.includes(name) && profile.includes("Use editorial language."));
    assert.equal(needsBraveReview(name,"game.HTML"),true);
    assert.equal(needsBraveReview(name,"game.html.txt"),false);
  }
  for(const text of ["give me prompt for buiding it properly","Write a prompt for a game","Draft an image prompt for a poster"]){
    const turn=botTurn(text,true,false);
    assert.equal(turn.draft,assertSpec.prompt);
    assert.equal(turn.guidance,assertSpec.core.join("\n"));
    assert.equal(turn.game,false);
  }
  assert.equal(botTurn("Make a plan only to build a game",true,false).draft,assertSpec.plan);
  for (const text of ["Write a prompt and then run it","Create a prompt library","Use this prompt to generate an image"])
    assert.equal(botTurn(text,true,false).draft,undefined);
  assert.equal(botTurn("Give me a prompt to build a game",false,false).draft,undefined);
  assert.equal(botTurn("Build a game",true,false).game,true);
  assert.equal(botTurn("Build a game",false,false).game,false);
  assert.equal(botTurn("How can I make a game?",true,false).game,false);
  assert.equal(botTurn("Please write a prompt to build an HTML game",true,true).game,false);
});

test("draft tools remain read-only until steering restores the original grants",()=>{
  let steered=false;
  const prepare=draftRequest(assertSpec.prompt,()=>steered);
  const tools=[{name:"read_file"},{name:"write_file"},{name:"message_bot"}];
  const context={tools,messages:[{role:"system",content:"Local role",toolsAdded:tools},{role:"user",content:"Draft a prompt"}]};
  const limited=prepare({context}).context;
  assert.deepEqual(limited.tools,[tools[0]]);
  assert.deepEqual(limited.messages[1].toolsAdded,[tools[0]]);
  assert.equal(prepare({context:limited}),undefined);
  steered=true;
  const later={role:"user",content:"Now build it."};
  limited.messages.push(later);
  const restored=prepare({context:limited}).context;
  assert.deepEqual(restored.messages,[...context.messages,later]);
  assert.deepEqual(restored.tools,tools);
});

test("a new direct bot keeps history and only reading tools for a prompt about a build",async()=>{
  const bodies=[];
  const runtime=new PiAgentRuntime({modelFetch:async(_url,options)=>{
    bodies.push(JSON.parse(options.body));
    const chunk=(delta,finish_reason=null)=>"data: "+JSON.stringify({
      id:"turn",object:"chat.completion.chunk",created:1,model:lightning,
      choices:[{index:0,delta,finish_reason}]})+"\n\n";
    return new Response(chunk({role:"assistant",content:"Make a 27 second clip."})+
      chunk({},"stop")+"data: [DONE]\n\n",{headers:{"Content-Type":"text/event-stream"}});
  }});
  const prompt="Give me a prompt for building it properly";
  const behavior=botTurn(prompt,true,false);
  const tools=["read_file","attach_file","write_file","shell","web_search","message_bot"]
    .map(name=>({name,description:name,inputSchema:{type:"object",properties:{}}}));
  const events=[];
  for await (const event of runtime.run({runId:"draft",threadId:"studio",botId:"brand-new",
    prompt,instructions:"Studio 47. Use editorial language.\n"+behavior.guidance,
    openChatDraft:behavior.draft,history:[{role:"user",content:"Make a 27 second clip with FFmpeg."}],
    tools,executeTool:async()=>assert.fail("unexpected action"),
    model:{provider:"nvidia",id:lightning,apiKey:"test-only"}})) events.push(event);
  assert.equal(bodies.length,1);
  const request=JSON.stringify(bodies[0].messages);
  for(const term of ["27 second","FFmpeg","Studio 47","editorial language","prompt itself","required acceptance test"])
    assert.ok(request.includes(term),term);
  assert.deepEqual(bodies[0].tools.map(t=>t.function.name),["read_file"]);
});

// The repair loop must stop even on self-hosted builds with no general tool limit.
for (const scenario of ["repeat","stall","recover"]) {
  test("game review "+scenario+" uses a bounded repair loop", async()=>{
    let calls=0,requests=0,answer="";
    const runtime=new PiAgentRuntime({modelFetch:async(_url,options)=>{
      requests++;
      const recovering=scenario==="recover";
      if (recovering && (requests===2 || requests===3)) {
        const tools=JSON.parse(options.body).tools.map(t=>t.function.name).sort();
        assert.deepEqual(tools,requests===2?["read_file","write_file"]:["attach_file","write_file"]);
      }
      const name=recovering && requests===2 ? "write_file" : scenario==="stall" && requests>1 ? "read_file" : "attach_file";
      const done=requests>17 || (recovering && requests===4);
      const chunk=(delta,finish_reason=null)=>"data: "+JSON.stringify({
        id:"request-"+requests,object:"chat.completion.chunk",created:1,model:lightning,
        choices:[{index:0,delta,finish_reason}]})+"\n\n";
      const delta=done?{role:"assistant",content:"Finished."}:{role:"assistant",tool_calls:[
        {index:0,id:"call_"+requests,type:"function",function:{name,arguments:"{}"}}]};
      return new Response(chunk(delta)+chunk({},done?"stop":"tool_calls")+"data: [DONE]\n\n",
        {headers:{"Content-Type":"text/event-stream"}});
    }});
    const prompt="Build a game";
    for await(const event of runtime.run({runId:"game-"+scenario,threadId:"game",botId:"demo",
      prompt,instructions:"Check the game.",openChatReply:planReply(prompt,"Vibe Coder"),
      openChatGameBuild:true,history:[],tools:(scenario==="recover"?["attach_file","read_file","write_file","list_files"]:["attach_file","read_file"]).map(name=>({
        name,description:name,inputSchema:{type:"object",properties:{}}})),
      executeTool:async name=>{
        calls++;
        if(name!=="attach_file")return {ok:true};
        if(calls===3 && scenario==="recover")return {ok:true,reviewedSha256:"ok"};
        return {error:"Invalid inline JavaScript at HTML line "+calls,browserReviewFailed:true};
      },model:{provider:"nvidia",id:lightning,apiKey:"test-only"}})){
      if(event.type==="text")answer+=event.text;
    }
    assert.equal(calls,scenario==="stall"?15:3);
    assert.equal(requests,scenario==="recover"?4:calls);
    assert.match(answer,scenario==="recover"?/Finished/:/stopped retrying/);
  });
}

test("Gemini JSON 503 uses the explicitly selected Lightning backup once",async()=>{
  const original=globalThis.fetch;
  const switches=[],traffic=[];
  globalThis.fetch=async(input,options)=>{
    const url=new URL(typeof input==="string" ? input : input.url ?? input);
    traffic.push(url.hostname);
    if(url.hostname==="generativelanguage.googleapis.com"){
      return Response.json({error:{code:503,status:"UNAVAILABLE",message:"This model is currently experiencing high demand."}},{status:503,statusText:"Service Unavailable"});
    }
    assert.equal(url.hostname,"integrate.api.nvidia.com");
    const header=new Headers(options?.headers ?? input.headers);
    assert.equal(header.get("authorization"),"Bearer dummy-backup");
    const event=(delta,finish_reason=null)=>"data: "+JSON.stringify({id:"demo",object:"chat.completion.chunk",
      created:1,model:lightning,choices:[{index:0,delta,finish_reason}]})+"\n\n";
    return new Response(event({role:"assistant",content:"Backup reply"})+event({},"stop")+"data: [DONE]\n\n",
      {headers:{"Content-Type":"text/event-stream"}});
  };
  try{
    const runtime=new PiAgentRuntime({modelFetch:globalThis.fetch});
    let output="";
    const alt={provider:"nvidia",id:lightning,connectionId:"personal"};
    for await(const event of runtime.run({runId:"test-backup",threadId:"demo",botId:"demo",
      prompt:"hello",instructions:"Hello",openChatReply:planReply("hello","Demo"),history:[],tools:[],
      model:{provider:"google",id:"gemini-3.5-flash",apiKey:"dummy-google"},
      fallbackModels:[alt],resolveFallbackModel:async (provider,id,connectionId)=>{
        assert.deepEqual({provider,id,connectionId},alt);return {...alt,apiKey:"dummy-backup"};
      },onModelChange:async provider=>{switches.push(provider);}
    })) if(event.type==="text")output+=event.text;
    assert.deepEqual(switches,["nvidia"]);
    assert.deepEqual(traffic,["generativelanguage.googleapis.com","integrate.api.nvidia.com"]);
    assert.equal(output,"Backup reply");
  }finally{ globalThis.fetch=original; }
});

test("an actionable request still executes a tool and answers from its result",async()=>{
  const requests=[],calls=[];
  const runtime=new PiAgentRuntime({modelFetch:async (_url,options)=>{
    requests.push(JSON.parse(options.body));
    const first=requests.length===1;
    const chunk = (delta,finish_reason=null) => "data: "+JSON.stringify({
      id:"test-"+requests.length,object:"chat.completion.chunk",created:1,model:lightning,
      choices:[{index:0,delta,finish_reason}]})+"\n\n";
    const delta=first ? {role:"assistant",tool_calls:[
      {index:0,id:"call_1",type:"function",function:{name:"lookup_item",arguments:"{}"}},
    ]} : {role:"assistant",content:"The result is 17."};
    return new Response(chunk(delta)+chunk({},first?"tool_calls":"stop")+"data: [DONE]\n\n",
      {headers:{"Content-Type":"text/event-stream"}});
  }});
  const text="Look up the item in my inventory";
  let answer="";
  for await(const event of runtime.run({runId:"test-action",threadId:"demo",botId:"demo",
    prompt:text,instructions:"Use the tool.",openChatReply:planReply(text,"Demo"),history:[],
    tools:[{name:"lookup_item",description:"Check inventory",inputSchema:{type:"object",properties:{}},readOnly:true}],
    executeTool:async name=>{calls.push(name);return {quantity:17};},
    model:{provider:"nvidia",id:lightning,apiKey:"test-only"}})) {
    if(event.type==="text") answer+=event.text;
  }
  assert.deepEqual(calls,["lookup_item"]);
  assert.equal(requests.length,2);
  assert.ok(requests[1].messages.some(m=>m.role==="tool" && JSON.stringify(m.content).includes("17")));
  assert.match(answer,/17/);
});

for (const [text, fast, gameBuild] of [["hi",true],["What is gravity?",true],["Check the files",false],["Build a game",false,true]]) {
  test("Pi provider request " + text,async () => {
    const requests=[];
    const runtime=new PiAgentRuntime({modelFetch:async (url,options)=>{
      requests.push(JSON.parse(options.body));
      const chunk = delta => "data: "+JSON.stringify({id:"demo",object:"chat.completion.chunk",
        created:1,model:lightning,choices:[{index:0,delta,finish_reason:delta.content ? null:"stop"}]})+"\n\n";
      return new Response(chunk({role:"assistant",content:"Hi"}) + chunk({content:" there"}) +
        chunk({}) + "data: [DONE]\n\n", {headers:{"Content-Type":"text/event-stream"}});
    }});
    const events=[];
    for await(const event of runtime.run({runId:"sample",threadId:"sample",botId:"sample",
      prompt:text,instructions:"full-agent-prompt",openChatReply:planReply(text,"Demo"),openChatGameBuild:gameBuild,
      history:[{role:"user",content:"old irrelevant text"}],
      tools:[{name:"list_files",description:"List files",inputSchema:{type:"object",properties:{}}}],
      model:{provider:"nvidia",id:lightning,apiKey:"test-only"}})) events.push(event);
    assert.equal(requests.length,1);
    const body=requests[0];
    assert.equal(body.stream,true);
    assert.equal(Boolean(body.tools?.length),!fast);
    assert.equal(JSON.stringify(body).includes("old irrelevant text"),!fast);
    assert.equal(JSON.stringify(body).includes("full-agent-prompt"),!fast);
    if(gameBuild) assert.equal(body.chat_template_kwargs.enable_thinking,false);
    if(fast){
      assert.equal(body.chat_template_kwargs.enable_thinking,false);
      assert.ok(JSON.stringify(body).includes("Demo"));
    }
    assert.equal(events.filter(e=>e.type==="text").map(e=>e.text).join(""),"Hi there");
  });
}
