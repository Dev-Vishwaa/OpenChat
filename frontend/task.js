// Display only accepted WebSocket events for the active run.
const TaskPanel = (()=>{
    const get=id=>document.getElementById(id), toggle=get('taskToggle'), panel=get('taskPanel');
    let start, timer, usage, phase, steps, sent;
    function draw(){
        const time=((performance.now()-start)/1000).toFixed(1)+'s';
        toggle.textContent='Task · '+time;
        get('taskPhase').textContent=phase;
        const count=usage.requests;
        get('taskCounters').textContent=count+' request'+(count===1?'':'s')+' · '+usage.tools+
            ' tool call'+(usage.tools===1?'':'s')+' · '+time+'\n'+usage.reported.toLocaleString()+
            ' reported tokens · '+usage.estimated.toLocaleString()+' estimated or reserved';
    }
    function clear(){
        clearInterval(timer); timer=null; toggle.hidden=true;
        if(panel.matches(':popover-open'))panel.hidePopover();
        get('taskSteps').replaceChildren();
    }
    function begin(){
        get('taskForecast').hidden=true;
        clear(); toggle.hidden=false; start=performance.now();steps=[];sent=false;
        usage={requests:0,tools:0,reported:0,estimated:0};phase='Sending request';
        draw();timer=setInterval(draw,500);
    }
    function update(event){
        if(!timer)return;
        if(event.type==='token' && sent)return;
        if(event.task_usage)usage=event.task_usage;
        if(event.type==='forecast'){
            const view=get('taskForecast');
            view.hidden=false;
            view.textContent='Request estimate · '+event.units.toLocaleString()+' budget units. '+
                event.expected+' planned · '+event.remaining+' available for this task.'+
                (event.expected>event.remaining?' Some steps may need to resume later.':'')+
                (event.answer_room?' '+event.answer_room.toLocaleString()+' units set aside for the answer.':'');
        }
        if(event.type==='token'){phase='Writing reply';sent=true;}
        if(event.type==='run_started')phase='Request received';
        if(event.type==='model_status')phase=event.label;
        if(event.activity?.steps){
            steps=event.activity.steps;
            if(event.type==='activity'){
                const last=steps.at(-1);
                phase=last?.stage||last?.label||'Working';
                sent=false;
            }
            get('taskSteps').replaceChildren(...steps.map(s=>{
                const li=document.createElement('li');
                const state=({running:'Running',done:'Done',failed:'Failed',stopped:'Stopped'})[s.status]||'';
                li.textContent=state+' · '+s.label+(s.duration_ms?' · '+(s.duration_ms/1000).toFixed(1)+'s':'');
                return li;
            }));
        }
        draw();
    }
    function finish(status){
        if(!timer)return;
        get('taskForecast').hidden=true;
        phase=status==='done'?'Finished':status==='stopped'?'Stopped':'Interrupted';
        clearInterval(timer);timer=null;draw();
    }
    return {begin,update,finish,clear};
})();
