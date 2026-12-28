// Voice chat is opt-in per session. Ordinary microphone use always leaves a draft.
const Voice = (()=>{
    const get = id=>document.getElementById(id);
    const locale = get('dictationLanguage'), punct = get('voicePunctuation');
    const strip = get('voiceSession'), interrupt = get('voiceInterrupt');
    const synth = window.speechSynthesis;
    const pause=get('voicePause'), rate=get('voiceRate'), overlap=get('voiceOverlap');
    let interrupting=false;
    for(const field of [pause,rate]){
        try{
            const saved=localStorage.getItem('openchat.'+field.id);
            if([...field.options].some(o=>o.value===saved))field.value=saved;
        }catch{}
        field.onchange=()=>{try{localStorage.setItem('openchat.'+field.id,field.value);}catch{}};
    }
    get('resetSettings').addEventListener('click',()=>{
        pause.value='1300'; rate.value='1'; overlap.checked=false;
        pause.onchange();rate.onchange();stop();
    });
    let active = false, utterance, waiting, generation=0, languages;
    let language = '';
    try {
        language = localStorage.getItem('openchat.voiceLanguage')||'';
        punct.checked = localStorage.getItem('openchat.punctuation')!=='off';
    } catch {}
    function save() {
        try {
            localStorage.setItem('openchat.voiceLanguage',language);
            localStorage.setItem('openchat.punctuation',punct.checked?'on':'off');
        } catch {}
    }
    locale.onchange=()=>{language=locale.value; save();};
    punct.onchange=save;
    get('resetSettings').addEventListener('click',()=>{language=locale.value=''; punct.checked=true; save();});
    get('settingsPanel').addEventListener('toggle',async event=>{
        if(event.newState!=='open'||languages) return;
        try {
            languages=fetch('/api/speech/languages');
            const data=await (await languages).json();
            for (const id of data.languages) locale.add(new Option(id,id));
            if (!data.languages.includes(language)) language='';
            locale.value=language;
        } catch {languages=null;}
    });

    function punctuation(text) {
        if(!text || !punct.checked || /[{}\x60<>]|https?:|^\/|[.!?。！？]$/i.test(text)) return text;
        const isQuestion=/^(what|where|why|who|when|how|which|is|was|are|were|can|could|should|would|do|does|did|will)\b/i.test(text);
        return text.charAt(0).toLocaleUpperCase()+text.slice(1)+(isQuestion?'?':'.');
    }

    function localVoice() {
        const voices = synth?.getVoices().filter(v=>v.localService) || [];
        const wanted = (language||navigator.language).toLowerCase().split('-')[0];
        const match = voices.find(v=>v.lang===language) || voices.find(v=>v.lang?.toLowerCase().startsWith(wanted));
        return match || (!language && voices[0]);
    }
    function show(text,canInterrupt) {
        strip.hidden=false;
        get('voiceState').textContent=text;
        interrupt.hidden=!canInterrupt;
        get('endVoice').textContent=active?'End voice chat':'Stop reading';
    }
    function stop() {
        generation++;
        waiting=null; interrupting=false;
        const wasActive=active;
        active=false;
        strip.hidden=true;
        if (utterance) {utterance=null; synth.cancel();}
        if(wasActive) Dictation.cancel();
    }
    function listen() {
        if(!active) return;
        if (state.isStreaming || document.hidden || get('input').value || document.querySelector('.file-tags > *') ||
            state.ws?.readyState!==WebSocket.OPEN) {
            stop();
            return toast('Open a connected, empty composer to use voice chat.');
        }
        show('Voice chat · Waiting for speech',false);
        Dictation.start(true);
    }
    function speak(text,auto=false) {
        if (!auto) stop();
        if (Dictation.active) return toast('Finish dictation before reading aloud.');
        const voice = localVoice();
        if(!voice) {stop();return toast('No matching on-device voice is available in this browser.');}
        const blocks = text.replace(/\x60{3}[\s\S]*?\x60{3}/g,' Code block. ')
            .replace(/\[([^\]]+)\]\([^)]+\)/g,'$1').replace(/https?:\/\/\S+/g,'').replace(/[*#_~\x60|]/g,' ')
            .match(/[\s\S]{1,230}(?:\s|$)|[\s\S]{1,230}/g)||[];
        const id=++generation;
        show('Reading aloud · On device',auto);
        if(auto && overlap.checked)Dictation.start(true,true);
        function next() {
            if(id!==generation) return;
            const block=blocks.shift();
            if(!block) {
                utterance=null;
                if(auto){
                    if(Dictation.openMonitor())show('Voice chat · Waiting for speech',false);
                    else listen();
                }else stop();
                return;
            }
            const utter=utterance=new SpeechSynthesisUtterance(block);
            utter.voice=voice;
            utter.lang=voice.lang;
            utter.rate=Number(rate.value)||1;
            utter.onend=next;
            utter.onerror=()=>{if(id===generation){stop();toast('The local voice stopped unexpectedly.');}};
            synth.speak(utter);
        }
        next();
    }
    function sent(text) {
        if(!active) return;
        if (!text || /^(?:end voice chat|stop listening|cancel)[.!?]?$/i.test(text.trim())) return stop();
        if (get('input').value || document.querySelector('.file-tags > *') || state.isStreaming ||
            state.ws?.readyState!==WebSocket.OPEN || document.hidden) {
            stop();return toast('Voice chat stopped without sending.');
        }
        sendMessage(text);
        if(!state.isStreaming) return stop();
        waiting=state.runId;
        show('Voice chat · Waiting for reply',true);
    }
    function done(status,text) {
        if(!active) return;
        if(interrupting && waiting===state.runId && ['done','stopped'].includes(status)){
            waiting=null;interrupting=false;queueMicrotask(listen);return;
        }
        if(status!=='done' || !text || !waiting || waiting!==state.runId) return stop();
        waiting=null;
        speak(text,true);
    }
    get('startVoice').onclick=()=>{
        if(!localVoice()) return toast('No matching on-device voice is available in this browser.');
        if (Dictation.active || state.isStreaming) return toast('Finish the current turn first.');
        get('settingsPanel').hidePopover();
        stop(); active=true; listen();
    };
    get('endVoice').onclick=stop;
    function takeTurn(){
        if(!active)return;
        if(waiting && waiting===state.runId){
            interrupting=true;show('Stopping the current reply…',false);stopGeneration();return;
        }
        generation++;utterance=null;synth.cancel();
        if(Dictation.openMonitor())show('Voice chat · Waiting for speech',false);
        else listen();
    }
    interrupt.onclick=takeTurn;
    overlap.onchange=()=>{if(active)stop();};
    document.addEventListener('keydown',e=>{if(e.key==='Escape') stop();});
    document.addEventListener('visibilitychange',()=>{if(document.hidden && active) stop();});
    window.addEventListener('pagehide',stop);
    // Trigger asynchronous device voice enumeration on Chromium.
    synth?.getVoices();
    return {punctuation,stop,speak,sent,done,takeTurn,get pauseMs(){return Number(pause.value)||1300;},get active(){return active;},get language(){return language;}};
})();
