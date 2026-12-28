'use strict';

// Persist epoch-based timestamps for existing conversations. Measure a running
// turn on a monotonic clock so wall-clock corrections cannot move it backwards.
const ActivityLog=(()=>{
 const ms=n=>Number.isFinite(n)?Math.max(0,n):0;
 const checkpoint=run=>'activity.'+run.chat;
 const instant=run=>run.stoppedAt??(run.t.start+Math.floor(ms(performance.now()-run.origin)));
 // Android's elapsedRealtime includes deep sleep. Only cross the native bridge
 // at start, resume and completion, never on every animation tick.
 function syncClock(run){
  if(run.deviceStart!=null&&!run.stoppedAt){
   run.origin=Math.min(run.origin,performance.now()-(Mobile.elapsedMs()-run.deviceStart))
  }
 }
 function duration(value){
  const ticks=Math.floor(ms(value)/100);
  if(!ticks)return '<0.1s';
  if(ticks<600)return (ticks/10).toFixed(1)+'s';
  const sec=Math.floor(ticks/10),h=Math.floor(sec/3600),m=Math.floor(sec/60)%60;
  return (h?h+'h ':'')+m+'m '+String(sec%60).padStart(2,'0')+'s'
 }
 function lastKnown(t){
  return (t.log||[]).reduce((n,a)=>Math.max(n,ms(a.start),ms(a.done)),ms(t.start))
 }
 function row(a,now,last,t){
  const live=last&&t.working&&!a.done;
  const failed=last&&t.error;
  const mark=failed?'!':live?'•':'✓';
  return '<div class="step'+(live?' working':failed?' bad':'')+'"><span aria-hidden="true">'+mark+
   '</span><span>'+esc(a.name)+(a.detail?'<small class="progress-note" style="display:block">'+esc(a.detail)+'</small>':'')+'</span><small>'+esc(duration((a.done??now)-a.start))+'</small></div>'
 }
 function html(t){
  if(!t.log?.length)return '';
  const live=t.working&&task?.t===t,now=live?instant(task):t.end??lastKnown(t);
  const label=live?(task.stopped?'Stopping':'Working'):t.interrupted?'Interrupted':t.error==='Stopped'?'Stopped after':t.error?'Failed after':'Worked for';
  return '<details class="log"'+(live?' open':'')+'><summary class="'+(live?'working':'')+'">'+label+
   ' <span class="elapsed">'+esc(duration(now-t.start))+'</span></summary><div>'+
   t.log.map((a,i)=>row(a,now,i===t.log.length-1,t)).join('')+'</div></details>'
 }
 function snapshot(run,now){
  run.saved=now;
  // Only the log is needed for recovery, never write the entire chat each tick.
  put(checkpoint(run),{start:run.t.start,at:now,log:run.t.log}).catch(warn)
 }
 function tick(run){
  if(task!==run||!run.t.working)return;
  const now=instant(run),log=$('#messages .turn:last-child .log');
  if(log){
   log.querySelector('.elapsed').textContent=duration(now-run.t.start);
   const current=log.querySelector('.step.working > small');
   if(current)current.textContent=duration(now-run.t.log.at(-1).start)
  }
  if(now-run.saved>=5000)snapshot(run,now)
 }
 function start(run){
  run.origin=performance.now();run.saved=run.t.start;
  run.deviceStart=window.Mobile?.elapsedMs?.();
  run.interval=setInterval(()=>tick(run),100)
 }
 function step(run,label){
  const t=run.t,now=instant(run),last=t.log.at(-1);
  if(last)last.done=now;
  t.log.push({name:label,start:now});
  if(now-run.saved>=1000)snapshot(run,now);
  const section=$('#messages .turn:last-child'),log=section?.querySelector('.log');
  if(!log)section?.querySelector('.md').insertAdjacentHTML('beforebegin',html(t));
  else {
   const list=log.lastElementChild;
   if(last)list.lastElementChild.outerHTML=row(last,now,false,t);
   list.insertAdjacentHTML('beforeend',row(t.log.at(-1),now,true,t));
   tick(run)
  }
  if(autoScroll)end()
 }
 function progress(run,text){
  if(task!==run||run.stopped||!run.t.log.length)return;
  const a=run.t.log.at(-1);
  a.detail=text;
  const cell=$('#messages .turn:last-child .log .step.working > span:nth-child(2)');
  if(!cell)return;
  let note=cell.querySelector('.progress-note');
  if(!note){note=document.createElement('small');note.className='progress-note';note.style.display='block';cell.append(note)}
  note.textContent=text;
  if(autoScroll)end()
 }
 function stream(run){
  if(run.frame)return;
  run.frame=requestAnimationFrame(()=>{
   run.frame=0;
   if(task!==run||run.stopped)return;
   const el=$('#messages .turn:last-child .md');
   el.classList.add('live');el.textContent=run.t.text;
   if(autoScroll)end()
  })
 }
 function stop(run){
  syncClock(run);
  run.stoppedAt??=instant(run);
  clearInterval(run.interval);
  tick(run)
 }
 function finish(run){
  stop(run);cancelAnimationFrame(run.frame);
  const t=run.t;
  t.end=run.stoppedAt;t.working=false;
  if(t.log.length)t.log.at(-1).done=t.end
 }
 async function recover(thread){
  const stale=thread.turns.filter(t=>t.working);
  if(!stale.length)return false;
  const saved=await read('activity.'+thread.id);
  for(const t of stale){
   const matched=saved?.start===t.start&&Array.isArray(saved?.log)&&saved.at>=lastKnown(t);
   if(matched)t.log=saved.log;
   t.end=matched?saved.at:lastKnown(t);
   if(t.log?.length)t.log.at(-1).done=t.end;
   t.working=false;t.interrupted=true;t.error='Interrupted. Tap Retry to continue.'
  }
  return true
 }
 function pause(){
  if(task?.t.working)snapshot(task,instant(task));
  if(chat&&!loading)draft().catch(warn)
 }
 function resume(){
  if(task){syncClock(task);tick(task)}
 }
 document.addEventListener('visibilitychange',()=>{
  if(document.hidden)pause();else resume()
 });
 return {start,step,progress,stream,stop,finish,html,duration,recover,pause,resume,
  clear:run=>call('remove',{key:checkpoint(run)})}
})();
const logHtml=ActivityLog.html;
