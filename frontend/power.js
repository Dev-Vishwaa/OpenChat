// Server-wide controls are independent of the Stop button for one reply.
const Power = (() => {
    const get = id => document.getElementById(id);
    const menu = get('powerPanel');
    const notice = get('shutdownNotice');
    const actions = menu.querySelectorAll('button');
    let offline = false;
    let busy = false;

    function stopLocalWork() {
        Voice.stop();
        Dictation.cancel();
        for (const controller of pendingUploads) controller.abort();
        pendingUploads.clear();
        updateAttachmentStatus();
    }

    function shutdown() {
        if (offline) return;
        offline = true;
        stopLocalWork();
        Interface.persist();
        if (state.isStreaming) handleDone('stopped');
        updateConnectionStatus('disconnected');
        if (menu.matches(':popover-open')) menu.hidePopover();
        if (document.getElementById('previewModal').classList.contains('open')) closeFilePreview();
        notice.showModal();
    }

    async function request(action) {
        if (busy || offline) return;
        busy = true;
        actions.forEach(button => button.disabled = true);
        menu.hidePopover();
        get('powerButton').disabled = true;
        stopLocalWork();
        const inChat = state.isStreaming;
        try {
            const res = await fetch('/api/power/' + action, {method:'POST', signal:AbortSignal.timeout(20000)});
            const result = await res.json();
            if (!res.ok) throw new Error(result.detail || 'Could not stop OpenChat.');
            if (result.shutdown) shutdown();
            else if (result.failed) toast('A task had trouble stopping. Check the activity log.', 'error');
            else if (!inChat) toast(result.tasks ? 'All tasks stopped' : 'No server tasks running');
        } catch (err) {
            if (!offline) toast(err.message || 'Could not reach the local server.', 'error');
        } finally {
            busy = false;
            actions.forEach(button => button.disabled = false);
            get('powerButton').disabled = false;
            if (!offline) get('powerButton').focus();
        }
    }

    get('stopAllTasks').onclick = () => request('stop-all');
    get('shutdownServer').onclick = () => request('shutdown');
    notice.oncancel = event => event.preventDefault();
    get('reconnectServer').onclick = async () => {
        const status = get('reconnectStatus');
        status.textContent = 'Checking server…';
        try {
            const res = await fetch('/api/session', {method:'HEAD',signal:AbortSignal.timeout(3000)});
            if (res.ok || res.status === 401) return location.reload();
        } catch { /* The launcher may still be starting. */ }
        status.textContent = 'Start OpenChat first, then reconnect.';
    };
    return {stopLocalWork, shutdown, get offline() {return offline;}};
})();
