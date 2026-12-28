// Only display choices and generation preferences live in the browser.
const Runtime = (() => {
    const key = 'openchat.preferences.v1';
    const defaults = {
        mode: 'Balanced', provider: 'default', temperature: null, showActivity: true,
        collapseActivity: true, ambientBackground: true
    };
    const byId = id => document.getElementById(id);
    const toggles = ['showActivity', 'collapseActivity', 'ambientBackground'];
    const prefs = {...defaults};
    let modes = {};

    function load() {
        try {
            const saved = JSON.parse(localStorage.getItem(key) || '{}');
            if (['lightning','ultra','gemini'].includes(saved.provider)) prefs.provider = saved.provider;
            if (['Fast', 'Balanced', 'Precise'].includes(saved.mode)) prefs.mode = saved.mode;
            if (Number.isFinite(saved.temperature) && saved.temperature >= 0 && saved.temperature <= 1)
                prefs.temperature = saved.temperature;
            for (const name of toggles) {
                if (typeof saved[name] === 'boolean') prefs[name] = saved[name];
            }
        } catch {
            byId('preferenceStatus').textContent = 'Session only';
        }
    }

    function render() {
        const policy = modes[prefs.mode];
        byId('runtimeMode').value = prefs.mode;
        byId('chatProvider').value = prefs.provider;
        byId('modeText').textContent = prefs.mode;
        for (const item of document.querySelectorAll('#modeMenu [data-mode]')) {
            const selected = item.dataset.mode === prefs.mode.toLowerCase();
            item.classList.toggle('active', selected);
            item.querySelector('.check-icon').classList.toggle('hidden', !selected);
        }
        byId('modeLimits').textContent = policy
            ? 'Up to ' + policy.max_tokens.toLocaleString() + ' tokens per call · ' + policy.tools + ' tools per turn'
            : 'Mode limits unavailable';
        const value = prefs.temperature ?? policy?.temperature;
        byId('temperature').disabled = !policy;
        byId('temperature').value = value ?? 0;
        byId('temperatureValue').value = value == null ? '—' : value.toFixed(2);
        byId('defaultTemperature').disabled = prefs.temperature === null;
        for (const name of toggles) byId(name).checked = prefs[name];
        byId('collapseActivity').disabled = !prefs.showActivity;
        document.body.classList.toggle('hide-activity', !prefs.showActivity);
        document.body.classList.toggle('plain-background', !prefs.ambientBackground);
    }

    function update(values) {
        Object.assign(prefs, values);
        if ('collapseActivity' in values) {
            document.querySelectorAll('.activity:not([data-status="running"])').forEach(log => {
                log.open = !prefs.collapseActivity;
            });
        }
        try {
            localStorage.setItem(key, JSON.stringify(prefs));
            byId('preferenceStatus').textContent = 'Saved in this browser';
        } catch {
            byId('preferenceStatus').textContent = 'Session only';
        }
        render();
    }

    async function checkServer() {
        const button = byId('checkRuntime');
        const status = byId('runtimeStatus');
        const model = byId('runtimeModel');
        const badge = byId('runtimeKey');
        button.disabled = true;
        status.textContent = 'Checking…';
        try {
            const res = await fetch('/api/runtime', {cache: 'no-store', signal: AbortSignal.timeout(5000)});
            if (res.status === 404) {
                modes = {};
                model.textContent = 'Stop the running server and reopen OpenChat with the start file for all settings and detailed history.';
                badge.textContent = 'Unavailable';
                badge.classList.remove('ready');
                byId('addRuntimeKey').hidden = true;
                status.textContent = 'Restart needed';
                return;
            }
            if (!res.ok) throw new Error();
            const runtime = await res.json();
            const gemini = prefs.provider === 'gemini';
            const configured = gemini ? Boolean(runtime.gemini_source) : runtime.key_configured;
            model.textContent = gemini ? runtime.gemini_model : runtime.models?.[prefs.provider] || runtime.model;
            modes = runtime.modes;
            badge.textContent = gemini && runtime.gemini_source === 'bots' ? 'Via Bots' : configured ? 'Configured' : 'Missing';
            badge.classList.toggle('ready', configured);
            byId('addRuntimeKey').hidden = gemini || configured;
            status.textContent = gemini && !configured ? 'Open Bots to connect Google or set GEMINI_API_KEY.' : 'Local server ready';
        } catch {
            modes = {};
            status.textContent = 'Check failed';
            model.textContent = 'Restart OpenChat to refresh the server configuration.';
            badge.textContent = 'Unavailable';
            badge.classList.remove('ready');
            byId('addRuntimeKey').hidden = true;
        } finally {
            button.disabled = false;
            render();
        }
    }

    function setMode(mode) {
        if (prefs.mode !== mode) update({mode, temperature: null});
    }

    function init() {
        load();
        render();
        const panel = byId('settingsPanel');
        panel.addEventListener('toggle', e => {
            const open = e.newState === 'open';
            byId('settingsButton').setAttribute('aria-expanded', String(open));
            if (open && !byId('checkRuntime').disabled) checkServer();
        });
        byId('checkRuntime').onclick = checkServer;
        window.addEventListener('focus', () => {
            if (!byId('addRuntimeKey').hidden && panel.matches(':popover-open')) checkServer();
        });
        byId('runtimeMode').onchange = e => setMode(e.target.value);
        byId('chatProvider').onchange = e => { update({provider:e.target.value}); checkServer(); };
        byId('temperature').oninput = e => update({temperature: Number(e.target.value)});
        byId('defaultTemperature').onclick = () => update({temperature: null});
        for (const name of toggles) {
            byId(name).onchange = e => update({[name]: e.target.checked});
        }
        byId('resetSettings').onclick = () => { update(defaults); checkServer(); };
    }

    return {
        init, setMode,
        get collapse() { return prefs.collapseActivity; },
        generation() {
            const values = {mode:prefs.mode};
            if (prefs.provider !== 'default') values.provider = prefs.provider;
            if (prefs.temperature !== null) values.temperature = prefs.temperature;
            return values;
        }
    };
})();
