// Dictation is a local recording session. A transcript is inserted only after finish.
const Dictation = (() => {
    let current = null;
    const mic = document.getElementById('micBtn');
    const panel = document.getElementById('voicePanel');
    const status = document.getElementById('voiceStatus');
    const level = document.getElementById('voiceLevel');
    const input = document.getElementById('input');

    function release(s) {
        s.stream?.getTracks().forEach(track => track.stop());
        s.node?.disconnect();
        s.source?.disconnect();
        if (s.context && s.context.state !== 'closed') s.context.close().catch(() => {});
    }

    function reset(s, message, insert = false) {
        if (current !== s) return;
        current = null;
        s.listening = false;
        clearTimeout(s.timer);
        clearTimeout(s.pause);
        clearInterval(s.keepAlive);
        release(s);
        s.ws?.close();
        mic.disabled = false;
        mic.classList.remove('recording');
        mic.title = 'Dictate';
        mic.setAttribute('aria-label', mic.title);
        mic.setAttribute('aria-pressed', 'false');
        panel.hidden = true;
        input.readOnly = false;
        FormattedText.lock(false);
        const text = s.words.join(' ').trim();
        if (s.handsfree) {
            if (insert && !message && text && Voice.active) return Voice.sent(Voice.punctuation(text));
            Voice.stop();
        } else if (insert && text) {
            FormattedText.insertSpeech(input.value.trim() ? text : Voice.punctuation(text), s.selection);
        }
        if (message) toast(message);
        else if (insert && !text) toast('No speech detected. Check your microphone and try again.');
    }

    function limit(s, ms, action) {
        clearTimeout(s.timer);
        s.timer = setTimeout(() => { if (s === current) action(); }, ms);
    }

    function finish(s) {
        if (!s.listening) return reset(s);
        s.listening = false;
        clearTimeout(s.pause);
        mic.disabled = true;
        status.textContent = 'Finishing dictation…';
        level.value = 0;
        // Drain the last partial audio buffer before sending the end marker.
        const flush = () => {
            if (s !== current || s.finished) return;
            s.finished = true;
            release(s);
            if (s.ws.readyState === WebSocket.OPEN) s.ws.send('finish');
            limit(s, 30000, () => reset(s, 'Dictation timed out. Please try again.', true));
        };
        s.flush = flush;
        s.node.port.postMessage('finish');
        limit(s, 500, flush);
    }

    function openMonitor(){
        if(!current?.monitor)return false;
        current.monitor=false;
        clearInterval(current.keepAlive);
        current.buffer=[];
        status.textContent='Listening locally…';
        return true;
    }
    async function start(handsfree=false,monitor=false) {
        if (current) return;
        if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) {
            if (handsfree) Voice.stop();
            return toast('Use Brave on localhost or HTTPS to enable the microphone.');
        }
        const s = {words: [], selection: FormattedText.selection(),handsfree,monitor,buffer:[],noise:150};
        function afterPause() {
            if (!s.handsfree || !s.listening || !s.words.length) return;
            clearTimeout(s.pause);
            s.pause=setTimeout(()=>{ if (current===s && s.listening) finish(s); },Voice.pauseMs);
        }
        current = s;
        input.readOnly = true;
        FormattedText.lock(true);
        panel.hidden = false;
        status.textContent = 'Waiting for microphone access…';
        level.value = 0;
        mic.setAttribute('aria-pressed', 'true');
        mic.classList.add('recording');
        mic.title = 'Cancel dictation';
        mic.setAttribute('aria-label', mic.title);
        try {
            s.context = new AudioContext();
            await s.context.resume();
            if (s !== current) return;
            s.stream = await navigator.mediaDevices.getUserMedia({audio: {
                channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true
            }});
            if (s !== current) return release(s);
            status.textContent = 'Starting local dictation…';
            limit(s, 22000, () => reset(s, 'Local dictation did not start. Please try again.'));
            await s.context.audioWorklet.addModule('/microphone.js?v=1');
            if (s !== current) return;
            s.node = new AudioWorkletNode(s.context, 'openchat-microphone', {
                channelCount:1, channelCountMode:'explicit', outputChannelCount:[1]
            });
            s.source = s.context.createMediaStreamSource(s.stream);
            s.stream.getAudioTracks()[0].onended = () => {
                if (s === current && s.listening) finish(s);
            };
            const ws = s.ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') +
                location.host + '/ws/transcribe'+(Voice.language?'?language='+encodeURIComponent(Voice.language):''));
            s.node.onprocessorerror = () => reset(s, 'Audio processing stopped. Please try again.');
            s.node.port.onmessage = ({data}) => {
                if (current !== s || s.finished || ws.readyState !== WebSocket.OPEN) return;
                if (data === 'flushed') return s.flush?.();
                const samples = new Int16Array(data);
                let peak = 0, power = 0;
                for (const sample of samples){
                    peak = Math.max(peak, Math.abs(sample));
                    power += sample*sample;
                }
                level.value = Math.min(1, peak / 12000);
                const rms=Math.sqrt(power/Math.max(1,samples.length));
                const speech=rms>Math.max(s.monitor?850:320,s.noise*3.2);
                if(!speech)s.noise=.92*s.noise+.08*Math.min(rms,600);
                if(s.monitor){
                    // Hold candidate speech locally. Discard isolated spikes and playback silence.
                    if(!speech){s.buffer=[];return;}
                    s.buffer.push(data);
                    if(s.buffer.length<3)return;
                    const audio=s.buffer;
                    Voice.takeTurn();
                    if(current===s && !s.monitor && Voice.active)for(const part of audio)ws.send(part);
                    return;
                }
                if (speech) afterPause();
                ws.send(data);
            };
            ws.onmessage = e => {
                if (current !== s) return;
                const event = JSON.parse(e.data);
                if (event.type === 'ready') {
                    s.listening = true;
                    if(s.monitor)s.keepAlive=setInterval(()=>{
                        // Keep the loopback decoder alive during long readouts without sending room audio.
                        if(current===s && s.monitor && s.listening && ws.readyState===WebSocket.OPEN)
                            ws.send(new Int16Array(160).buffer);
                    },15000);
                    s.source.connect(s.node);
                    s.node.connect(s.context.destination);
                    mic.title = 'Finish dictation';
                    mic.setAttribute('aria-label', mic.title);
                    status.textContent = s.monitor?'Mic on · Speak to interrupt':'Listening locally…';
                    limit(s, 175000, () => finish(s));
                } else if (event.type === 'status') status.textContent = event.message;
                else if (event.type === 'error') reset(s, event.message, true);
                else if (event.type === 'final' || event.type === 'partial') {
                    if(s.monitor)return;
                    if (event.type === 'final' && event.text.trim()) s.words.push(event.text);
                    if(event.text.trim())afterPause();
                    status.textContent = [...s.words, event.type === 'partial' ? event.text : ''].join(' ').trim();
                    status.scrollTop = status.scrollHeight;
                } else if (event.type === 'done') reset(s, '', true);
            };
            ws.onclose = () => reset(s, 'Local speech connection closed. Try the microphone again.', true);
        } catch (err) {
            const messages = {
                NotAllowedError:'Allow microphone access for this site in Brave, then try again.',
                NotFoundError:'No microphone was found. Connect one and try again.',
                NotReadableError:'The microphone is unavailable. Close any other app using it and retry.'
            };
            reset(s, messages[err.name] || 'Could not start microphone audio. Please try again.');
        }
    }
    function cancel() { if (current) reset(current); }
    mic.onclick = () => {
        if (current) return finish(current);
        Voice.stop();
        start();
    };
    document.getElementById('cancelVoice').onclick = cancel;
    window.addEventListener('pagehide', cancel);
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && current) cancel(); });
    return {cancel, start, openMonitor, get active() { return current !== null; }};
})();
