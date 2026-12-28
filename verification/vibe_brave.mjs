// Run with the checkpoint's tsx loader and the worker's OPENCHAT_REVIEW_* paths.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import test from 'node:test';
import {publishReviewedOnce,reviewWebAttachment} from '../integrations/rakazo/runtime/packages/adapters/src/web-review.ts';

test('same-turn duplicate delivery coalesces, distinct builds and failed sends can retry',async()=>{
  const turn={};
  let calls=0;
  const send=async()=>String(++calls);
  const twice=await Promise.all([publishReviewedOnce(turn,'a',send),publishReviewedOnce(turn,'a',send)]);
  assert.deepEqual(twice,['1','1']);
  assert.equal(await publishReviewedOnce(turn,'a',send),'1');
  assert.equal(await publishReviewedOnce(turn,'b',send),'2');
  assert.equal(await publishReviewedOnce({},'a',send),'3');
  await assert.rejects(publishReviewedOnce(turn,'c',async()=>{throw Error('offline')}));
  assert.equal(await publishReviewedOnce(turn,'c',send),'4');
});

const review = html => reviewWebAttachment('Vibe Coder','demo.html',Buffer.from(
    '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">'+html));
const checks = '<script type="application/json" id="openchat-checks">[{"click":"advance"},{"expect":"result","text":"2"}]</script>';

test('new bots and renamed bots also check HTML and skip other formats', async () => {
  for (const bot of ['Creative Head','Studio 47']) {
    const blank = await reviewWebAttachment(bot,'demo.html',Buffer.from('<body></body>'));
    assert.match(blank.error,/blank or unreadable/);
    assert.equal(await reviewWebAttachment(bot,'notes.md',Buffer.alloc(0)), null);
  }
  assert.equal(await reviewWebAttachment('Vibe Coder','notes.md',Buffer.alloc(0)), null);
});

test('refuses a mobile overflow, a script error and a button with no effect', async () => {
  const report = await review('<div style="width:680px">This overflows a phone.</div>' +
    '<button id="advance" onclick="missingFunction()">Next</button><output id="result">1</output>'+checks);
  assert.match(report.error,/390px: horizontal overflow/);
  assert.match(report.error,/ReferenceError/);
  assert.match(report.error,/expected visible outcome missing/);
  assert.match(report.error,/No file attached/);
});

test('a responsive corrected build passes the same checks on both screen sizes', async () => {
  const report = await review('<button id="advance" onclick="document.querySelector(\'#result\').textContent=2">Next</button>' +
    '<output id="result">1</output>'+checks);
  assert.equal(report.error, undefined,report.error);
  assert.deepEqual(report.views.map(v=>[v.width,v.actions]),[[1366,1],[390,1]]);
});

test('a game needs a real move and the exact tested bytes', async () => {
  const page = '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<button id="advance" onclick="document.querySelector(\'#result\').textContent=2">Next</button><output id="result">1</output>';
  const smoke = await reviewWebAttachment('Vibe Coder','game.html',Buffer.from(page),true);
  assert.match(smoke.error,/openchat-checks/);
  const bytes=Buffer.from(page+checks);
  const valid = await reviewWebAttachment('Studio 47','game.html',bytes,true);
  assert.equal(valid.error,undefined,valid.error);
  assert.equal(valid.sha256,createHash('sha256').update(bytes).digest('hex'));
});

test('no false success on blank, inaccessible or incomplete pages', async () => {
  assert.match((await review('<body></body>')).error,/blank or unreadable/);
  const issue = await review('<button style="background:#222;color:#232323">Go</button><img src="missing.png">');
  assert.match(issue.error,/low text contrast/);
  assert.match(issue.error,/missing (resource|image)/);
});

test('the parser pinpoints syntax errors without forwarding arbitrary source',async()=>{
  const issue = await review('\n<script>\nconst = "private draft";\n</script>');
  assert.match(issue.error,/Invalid inline JavaScript at HTML line 3, column 7/);
  assert.doesNotMatch(issue.error,/private draft/);
});

test('quote-only repair preserves UTF-8 and reviews the corrected bytes, including both branches',async()=>{
  const html = '<meta name="viewport" content="width=device-width, initial-scale=1">🐚' +
    '<button id="advance">Play</button><output id="result">1</output>' +
    '<script>const b=document.getElementById("advance"); b.style.color=true?var(--a):var(--b);' +
    'b.onclick=()=>document.getElementById("result").textContent="2"</script>'+checks;
  const report=await reviewWebAttachment('Vibe Coder','shell.html',Buffer.from(html),true);
  assert.equal(report.error,undefined,report.error);
  const fixed=html.replace('var(--a):var(--b)',"'var(--a)':'var(--b)'");
  assert.equal(report.corrected.toString(),fixed);
  assert.equal(report.sha256,createHash('sha256').update(fixed).digest('hex'));
  assert.deepEqual(report.views.map(v=>[v.width,v.actions]),[[1366,1],[390,1]]);
});

test('a runtime failure after syntax repair blocks delivery with a useful diagnostic',async()=>{
  const issue = await review('<button id="advance">Play</button><output id="result">1</output>\n'+
    '<script>document.body.style.color=var(--a);\n'+
    'document.querySelectorAll("button").map(x=>x.id)</script>'+checks);
  assert.match(issue.error,/TypeError at HTML line 3, column \d+/);
  assert.match(issue.error,/Array.from/);
  assert.equal(issue.corrected,undefined);
  assert.equal(issue.sha256,undefined);
});

test('a fresh standalone game repairs a broken move before the only successful delivery', async()=>{
  const {PiAgentRuntime}=await import('../integrations/rakazo/runtime/packages/adapters/src/pi-runtime.ts');
  const model="nvidia/nemotron-3.5-lightning-30b-a3b";
  const parts={path:"demo.html",title:"Shell",body:'<button id="take">Take</button><output id="left">7</output>',
    css:"body{background:white;color:black}",
    script:'document.querySelector("#take").onclick=()=>missingHandler()',
    checks:[{click:"#take"},{expect:"left",text:6}]};
  const fixed={edits:[{part:'script',find:'missingHandler()',replace:'document.querySelector("#left").textContent="6"'}]};
  const path={path:parts.path};
  const actions=[["write_file",parts],["attach_file",path],["write_file",fixed],["attach_file",path]];
  let index=0,file,rejected=0,delivered=0,answer="";
  const runtime=new PiAgentRuntime({modelFetch:async(_url,options)=>{
    const body=JSON.parse(options.body);
    const tools=body.tools?.map(t=>t.function);
    const call=actions[index++];
    assert.doesNotMatch(JSON.stringify(body),/ObsoletePuzzle/);
    if(index===3)assert.ok(tools.find(t=>t.name==="write_file").parameters.properties.edits);
    if(index===1) {
      assert.ok(tools.find(t=>t.name==="write_file").parameters.properties.checks);
      assert.ok(!tools.find(t=>t.name==="message_user"));
    }
    const chunk=(delta,finish_reason=null)=>"data: "+JSON.stringify({
      id:"request-"+index,object:"chat.completion.chunk",created:1,model,
      choices:[{index:0,delta,finish_reason}]})+"\n\n";
    const delta=call?{role:"assistant",tool_calls:[
      {index:0,id:"call_"+index,type:"function",function:{name:call[0],arguments:JSON.stringify(call[1])}}]}:
      {role:"assistant",content:"Ready."};
    return new Response(chunk(delta)+chunk({},call?"tool_calls":"stop")+"data: [DONE]\n\n",
      {headers:{"Content-Type":"text/event-stream"}});
  }});
  for await(const e of runtime.run({runId:"test-game-build",threadId:"demo",botId:"demo",prompt:"Build a new HTML game called Shell.",
    openChatGameBuild:true,instructions:"Make the game.",history:[{role:'user',content:'ObsoletePuzzle'}],
    tools:["write_file","attach_file","message_user"].map(name=>({name,description:name,inputSchema:{type:"object",properties:{}}})),
    executeTool:async(name,args)=>{
      if(name==="write_file"){
        file=Buffer.from(args.content);
        return {ok:true};
      }
      assert.equal(name,"attach_file");
      const report=await reviewWebAttachment("Vibe Coder",path.path,file,true);
      if(report.error) {
        assert.match(report.error,/missingHandler is undefined/);
        rejected++;
        return {browserReviewFailed:true,error:report.error};
      }
      assert.equal(createHash("sha256").update(file).digest("hex"),report.sha256);
      delivered++;
      return {ok:true,reviewedSha256:report.sha256};
    },model:{provider:"nvidia",id:model,apiKey:"test-only"}})) if(e.type==="text")answer+=e.text;
  assert.equal(rejected,1);
  assert.equal(delivered,1);
  assert.equal(index,4);
  assert.equal(answer,"Attached the game after desktop and phone checks in Brave.");
});

test("standalone routing preserves follow-ups and rejects a previous game title",async()=>{
  const {standaloneGame,matchesGameTitle,reviseGame}=await import('../integrations/rakazo/runtime/packages/adapters/src/standalone-game.ts');
  const req={prompt:'Build an offline HTML game called Moon Match. Three moons.',openChatGameBuild:true,tools:[{name:'write_file'},{name:'attach_file'}]};
  assert.equal(standaloneGame(req),true);
  assert.equal(standaloneGame({...req,prompt:'Build on the previous HTML game'}),false);
  assert.equal(matchesGameTitle(req.prompt,"Pearl Duel"),false);
  assert.equal(matchesGameTitle(req.prompt,"Moon-Match | Night"),true);
  const draft={path:'g.html',title:'Moon Match',css:'',body:'<b></b>',script:'a();a();',checks:[]};
  assert.throws(()=>reviseGame(draft,{edits:[{part:'script',find:'a()',replace:'b()'}]}),/unique/);
  assert.equal(reviseGame(draft,{cssAppend:'b{color:red}'}).script,draft.script);
  assert.equal(draft.css,'');
});

test('icon-only toggle state and reset must actually match',async()=>{
  const html='<meta name="viewport" content="width=device-width,initial-scale=1">'+
    '<button aria-pressed="false" id="a" onclick="this.ariaPressed=String(this.ariaPressed!==\'true\')"> </button>'+
    '<button aria-pressed="true" id="b">B</button><button id="reset" onclick="document.querySelector(\'#a\').ariaPressed=\'false\'">Reset</button>'+
    '<script type="application/json" id="openchat-checks">[{"click":"a"},{"expect":"a","text":"on"}]</script>';
  const check=page=>reviewWebAttachment("Vibe Coder","game.html",Buffer.from(page),true);
  const ok=await check(html);
  assert.equal(ok.error,undefined,ok.error);
  assert.equal(ok.views[0].actions,4);
  assert.match((await check(html.replace('"on"','"off"'))).error,/changed from false to true/);
});

test('switch engine reads the stated starting pattern and plays to completion',async()=>{
  const {switchBoard,switchGame}=await import('../integrations/rakazo/runtime/packages/adapters/src/switch-game.ts');
  const {gameFile}=await import('../integrations/rakazo/runtime/packages/adapters/src/standalone-game.ts');
  const prompt="Build a HTML game of four lamps. Start off, on, off, on. Each click flips only that lamp. Light all four to win.";
  const initial=switchBoard(prompt);
  assert.deepEqual(initial,[false,true,false,true]);
  assert.deepEqual(switchBoard(prompt+"\n\nCurrent date and time for the user"),initial);
  assert.equal(switchBoard(prompt+" Include three levels."),undefined);
  const data=switchGame({path:'lamp.html',title:'Lamp Row',css:'--night:#222234;--light:#ffd372;',body:'lamp'},initial);
  const file=gameFile(data);
  const ok=await reviewWebAttachment("Vibe Coder",file.path,Buffer.from(file.content),true);
  assert.equal(ok.error,undefined,ok.error);
  assert.deepEqual(ok.views.map(v=>v.actions),[6,6]);
});

test("short scoring game must move, win, stop scoring and reset on both screens", async()=>{
  const {gameFile}=await import('../integrations/rakazo/runtime/packages/adapters/src/standalone-game.ts');
  const brief="Each time I tap the star, add one point and move it to the next corner. At 5 points show You win and stop scoring. Reset starts over.";
  const file=gameFile({title:"Sky",path:"sky.html",
    body:'<main><button id="star">Star</button></main><p id="score">0</p><p id="note"></p><button id="reset">Reset</button>',
    css:"@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600&display=swap');main{position:relative;width:220px;height:220px}#star{position:absolute;width:58px;height:58px}",
    script:'let n=0;function draw(){score.textContent=n;star.style.left=[0,162,162,0][n%4]+"px";star.style.top=[0,0,162,162][n%4]+"px";star.disabled=n===5;note.textContent=n===5?"You win":""}star.onclick=()=>{n++;draw()};reset.onclick=()=>{n=0;draw()};draw()',
    checks:[{action:"click",target:"star",text:""},{action:"expect",target:"score",text:"1"}]});
  assert.ok(!file.content.includes("googleapis"));
  assert.ok(file.content.includes("main{position:relative"));
  const review=source=>reviewWebAttachment("Vibe Coder",file.path,Buffer.from(source),true,brief);
  assert.match((await review(file.content.replace("position:absolute","position:static"))).error,/move to a new corner/);
  assert.match((await review(file.content.replace("You win","Done"))).error,/requested You win/);
  const ok=await review(file.content);
  assert.equal(ok.error,undefined,ok.error);
  assert.deepEqual(ok.views.map(v=>v.actions),[7,7]);
});

test("corner repair keeps the requested score and path and passes the full reviewer", async()=>{
  const {gameFile}=await import('../integrations/rakazo/runtime/packages/adapters/src/standalone-game.ts');
  const {targetRepairGoal,repairTarget}=await import('../integrations/rakazo/runtime/packages/adapters/src/target-repair.ts');
  const brief="Tap the moon in the night sky for one point. Move to the next corner. At 6 points show You win and allow reset.";
  const issue="Target did not move to a new corner.";
  const goal=targetRepairGoal(brief,issue,1);
  assert.equal(goal,6);
  assert.equal(targetRepairGoal(brief,issue,2),undefined);
  assert.equal(targetRepairGoal(brief+" Include a timer.",issue,1),undefined);
  assert.equal(targetRepairGoal(brief,"missing controls",1),undefined);
  const file=gameFile(repairTarget({path:"test.html",title:"Moon & Stars"},goal,{subject:"moon",symbol:"☽",accent:"#ffe495"}));
  assert.equal(file.path,"test.html");
  assert.ok(file.content.includes("Moon &amp; Stars"));
  const report=await reviewWebAttachment("Vibe Coder",file.path,Buffer.from(file.content),true,brief);
  assert.equal(report.error,undefined,report.error);
  assert.deepEqual(report.views.map(v=>v.actions),[9,9]);
});
