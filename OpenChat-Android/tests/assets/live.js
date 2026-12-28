'use strict';
(async()=>{
 const id=window.botUnderTest;
 const web=id==='search'||id==='deep';
 const briefs={
 storybook:'Create one illustrated PDF storybook titled The Copper Tide. Write 2,400 to 3,300 words across six chapters in Atelier style. Tell an original mystery set on a rocky coast where a clockmaker and a fisherman must restore a lighthouse before the dawn tide. Use short, vivid paragraphs and keep names consistent. Complete the ending in chapter six. Include a cover, contents and numbered pages. Embed three illustrations. No recaps.\n1. The Clock That Stopped\n2. A Boat in the Fog\n3. The Keepers Map\n4. The Copper Wheel\n5. The Last Spark\n6. The Returning Light\nIllustrations\n1. An antique brass tide clock and a white stone lighthouse on a rocky coast, copperplate engraving.\n2. A small red wooden fishing boat in silver sea fog at night, engraved watercolor.\n3. A lantern throwing amber light across the great copper wheel of an old lighthouse mechanism, engraved watercolor.',
 search:'When and where did the NASA Perseverance rover land on Mars?',
 deep:'Compare the Hubble and James Webb space telescopes. How do their main mirrors, observing wavelengths and locations differ? Use independent sources and cite the evidence for each comparison.',
 scout:'Create a ranked Excel spreadsheet for three consulting opportunities. Fees in USD and hours: Atlas 1800 for 24 hours, Beacon 1200 for 12 hours, Cedar 1600 for 20 hours. Compute the hourly USD rate, rank by highest hourly rate first and add a tailored next action for each. Use exactly five columns: Opportunity, Fee USD, Hours, USD per hour, Next action. Use numeric cells for all amounts and hours. Include exactly those three rows.',
 lead:'Make a professional PDF titled Harbor Launch Plan for a four week neighborhood library reopening. Include four sections covering weekly milestones and named role owners, allocation of exactly 12000 USD to 3 budget lines, two risks with concrete mitigations, and a measurable opening day checklist. Name the accountable coordinator and include dates relative to opening day. Use plain English and no Markdown.',
 artist:'Create a PowerPoint presentation titled After Rain for a small independent ceramics studio. Provide exactly four content slides plus a title slide. Give the collection a visual concept and a color palette with three hex codes, a specific product photo direction, and a concrete launch caption with a call to action. Make each slide useful to an art director. Keep the text short.',
 researcher:'Use deep research to compare at least two published patent records on electrolyte design in rechargeable lithium batteries. Make a Word document titled Battery Recovery Evidence. Use exact patent publication identifiers and indexed publication years from the retrieved records. Describe the electrolyte designs, compare differences, and state what cannot be verified from an abstract. Include compact source identifiers and numbered citations for each record used. No legal conclusions.',
 coder:'Build a playable original single-file offline HTML game called Orbit Switch. A 3 by 3 grid of nine lantern buttons. Clicking one toggles itself and its horizontal and vertical neighbors. Initially only the four corners are lit. Light every lantern to win. Show a move counter, a visible win message and a Reset button. Make the center lantern win in one move. Map keyboard number keys 1 to 9 in reading order. Use a midnight sky, luminous amber light, and a polished mobile layout that fits without scrolling. Give me the final file.'
 };
 const before=Date.now();
 let timer,passages='',seen=[],updates=new Set(),earlyFiles=0;
 try{
  await openChat(web?'':id==='storybook'?'artist':id);
  if(chat.turns.length)throw Error('Use a clean QA database for each run.');
  keys=await call('keys');
  if(!keys.includes('nvidia'))throw Error('Provider not configured');
  if(web){
    if(keys.length!==1)throw Error('Expected only the NVIDIA provider to be set.');
    await act('pick',id);
    if(tool!==id)throw Error('Search selection failed');
  }else if(id==='researcher'){tool='patents'}
  $('#prompt').value=briefs[id];resize();refresh();
  timer=setInterval(()=>{
    let turn=chat.turns.at(-1);
    window.liveStep=turn?.log?.at(-1)?.name||'Opening chat';
    if(id==='storybook'&&turn?.working){
     const el=$('#messages .turn:last-child .step.working');
     if(el&&el.getBoundingClientRect().height){
      const name=el.querySelector('span:nth-child(2)').firstChild.textContent;
      if(seen.at(-1)?.name!==name)seen.push({name,ms:Date.now()-before});
      if(el.querySelector('.progress-note'))updates.add(el.querySelector('.progress-note').textContent)
     }
     earlyFiles=Math.max(earlyFiles,$$('#messages .turn:last-child .file').length)
    }
    if(web&&turn?.evidence?.text)passages=turn.evidence.text;
  },150);
  await send();
  const t=chat.turns.at(-1),file=t.files?.[0];
  const cfg=options(web?'':id);
  const evidenceChecks={};
  if(web){
    const target=id==='search'?{site:/jezero/i,date:/\b(?:18\s+Feb(?:ruary)?[ ,]+2021|Feb(?:ruary)?\.?\s+18(?:th)?[ ,]+2021|2021-02-18)\b/i}:
      {hubble:/hubble/i,webb:/webb/i,smallMirror:/\b2\.4(?:0+)?\s*[-– ]?\s*m/i,largeMirror:/\b6\.5(?:0+)?\s*[-– ]?\s*m/i,infrared:/infrared/i,orbit:/lagrange|\bL[\s₂2]/i};
    let contexts=passages.split(/(?:^|\n)\[\d+\] [^\n]* · (?:page|snippet only)\n/).slice(1);
    for(const [key,rx] of Object.entries(target))evidenceChecks[key]=contexts.flatMap((p,i)=>rx.test(p)?[i+1]:[]);
  }
  if(id==='storybook')await openChat(chat.id);
  window.liveResult={id,...(id==='storybook'?{visible:seen,counters:updates.size,earlyFiles,afterReload:$$('#messages .turn:last-child .file').length}:{}),brief:briefs[id],provider:cfg.provider,model:cfg.model,
    ...(web?{evidenceChecks,onlyNvidia:keys.length===1&&keys.includes('nvidia'),mode:chat.turns.at(-2).tool,renderedCitations:$$('#messages .turn:last-child .md .cite').length}:{}),
    elapsedMs:Date.now()-before,error:t.error||'',reply:t.text?.slice(0,web?12000:500),steps:t.log?.map(a=>a.name),
    files:t.files?.length||0,fileId:file?.id||'',filename:file?.name||'',sources:t.sources||[],usage:state.usage[today()]};
 }catch(e){window.liveResult={id,error:e.message}}finally{clearInterval(timer)}
})();
