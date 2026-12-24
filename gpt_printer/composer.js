// Evaluate only in the main ChatGPT UI. Do not read messages or return draft text.
({ action, expected, prompt, names }) => {
    const all = (node, selector) => Array.from(node.querySelectorAll(selector));
    const shown = node => !!node.getClientRects().length && node.checkVisibility();
    const only = items => items.length === 1 ? items[0] : null;
    const orbit = only(all(document, '[data-sidebar-destination^="builtin:orbit:"]'));
    const dot = orbit?.innerText.trim().split("\n")[0] || null;
    const account = orbit?.dataset.sidebarDestination || "";
    const active = only(all(document, '[aria-current=page]').filter(shown));
    const editor = only(all(document, '[contenteditable=true][role=textbox]').filter(shown));
    const root = editor?.closest('form[data-chatgpt-composer]') ||
        editor?.closest('[data-composer-surface-variant]');
    const local = !!editor?.closest('[data-codex-composer-root]:not([data-dot-composer])');
    const inDot = !!editor?.closest('[data-dot-composer]');
    let destination = null;
    let input = null;
    if (root && !all(document, '[role=dialog][aria-modal=true]').some(shown)) {
        const id = active?.dataset.appActionSidebarThreadId;
        const kind = active?.dataset.appActionSidebarThreadKind;
        if (inDot && orbit && active === orbit) {
            destination = "dot";
            input = editor.closest('[data-role=composer]')?.querySelector('input[type=file][data-role=file-input]');
        } else if (local && kind === "local" && id?.startsWith("local:")) {
            destination = "thread:" + id.slice(6);
        } else if (!local && !inDot) {
            input = only(all(root, 'input[type=file][multiple]:not([accept])'));
            if (active?.dataset.sidebarArchiveChatgptId) {
                destination = "chat:" + active.dataset.sidebarArchiveChatgptId;
            } else if (active?.innerText.trim() === "New chat" && !id) {
                destination = "new";
            }
        }
    }
    const ready = !!(root && (input || local));
    const identity = {destination, account};
    if (action === "status") return { ...identity, dot, ready };
    if (!ready || !destination || destination !== expected.destination ||
        account !== expected.account || !(input || local)) {
        return action === "input" ? null : { error: "The active account or conversation changed. Refresh and try again." };
    }
    const buttons = all(root, 'button');
    const labels = buttons.map(b => b.getAttribute("aria-label") || "");
    const attachments = labels.filter(s => s.startsWith("Remove ")).map(s => s.slice(7));
    const text = editor.innerText.trim();
    const hasDraft = text || attachments.length || root.querySelector('[data-composer-attachments-row]') ||
        editor.querySelector('img, [contenteditable=false]') ||
        labels.some(l => /cancel reply|remove context|cancel edit/i.test(l));
    if (action === "input") return hasDraft ? null : input;
    if (action === "prepare") {
        if (hasDraft) return {error: "This conversation already has a draft. Send or clear it in ChatGPT first."};
        if (labels.some(l => /^(stop|stop generating|stop response|interrupt turn)$/i.test(l)))
            return {error: "Wait for ChatGPT to finish before attaching."};
        const r = editor.getBoundingClientRect();
        return {local, x: r.x + r.width/2, y: r.y + r.height/2};
    }
    if (root.querySelector('[role=alert]') || labels.some(l => /retry|upload failed/i.test(l)))
        return {error: "ChatGPT reported an upload error. Check the draft before retrying."};
    if (action === "submitted") return {cleared: !text && !attachments.length};
    if (root.querySelector('[role=progressbar], [aria-busy=true]') || /\bUploading\b/.test(root.innerText))
        return {pending: true};

    // ChatGPT may suffix duplicate names and transcode a PNG to WebP.
    const remaining = attachments.slice();
    for (const name of names) {
        const stem = name.slice(0, -4);
        const pos = remaining.findIndex(s => {
            if (name === s) return true;
            if (local || inDot || !s.startsWith(stem)) return false;
            const suffix = s.slice(stem.length).replace(/^ ?\(\d+\)/, "");
            return suffix === name.slice(-4) || (name.endsWith(".png") && suffix === ".webp");
        });
        if (pos === -1) return {pending: true};
        remaining.splice(pos, 1);
    }
    if (remaining.length) return {error: "Unexpected attachments. Check the draft in ChatGPT."};
    if (action === "focus") {
        if (text) return {error: "The draft changed. Check it in ChatGPT."};
        editor.focus();
        return {focused: document.activeElement === editor};
    }
    if (text !== prompt.trim()) return {error: "Draft text differs from your instructions. Check ChatGPT."};
    if (action === "submit") {
        const send = only(buttons.filter(b => b.ariaLabel === "Send" && shown(b)));
        if (!send || send.disabled || send.getAttribute('aria-disabled') === 'true')
            return {error: "Send is unavailable. Check your draft in ChatGPT."};
        send.click();
        return {clicked: true};
    }
    return {verified: true};
}
