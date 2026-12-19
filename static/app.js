const $ = (sel) => document.querySelector(sel);

function onExpiryChange() {
    const type = $("#expiryType").value;
    for (const [input, active] of [
        [$("#expiryHours"), type === "time"],
        [$("#maxClicks"), type === "clicks"],
    ]) {
        input.classList.toggle("hidden", !active);
        input.disabled = !active;
    }
}

let creatingLink = false;
let createFormRevision = 0;

async function createLink(event) {
    event.preventDefault();
    if (creatingLink) return;

    const form = event.currentTarget;
    const submit = $("#createButton");
    const status = $("#createStatus");
    const error = $("#createError");
    const focusOnSubmit = document.activeElement;
    const revisionOnSubmit = createFormRevision;
    const url = $("#urlInput").value.trim();
    const slug = $("#slugInput").value.trim();
    const expiryType = $("#expiryType").value;
    const expiryHours = parseInt($("#expiryHours").value) || null;
    const maxClicks = parseInt($("#maxClicks").value) || null;

    if (!url) return;

    const payload = { url, slug: slug || undefined, expiry_type: expiryType };
    if (expiryType === "time" && expiryHours) payload.expiry_hours = expiryHours;
    if (expiryType === "clicks" && maxClicks) payload.max_clicks = maxClicks;

    creatingLink = true;
    submit.setAttribute("aria-disabled", "true");
    status.textContent = "Shortening…";
    error.textContent = "";
    try {
        const resp = await fetch("/api/links", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok) {
            status.textContent = "";
            error.textContent = typeof data.error === "string" && data.error
                ? data.error : "Couldn’t create the link. Try again.";
            return;
        }

        $("#shortUrl").textContent = data.short_url;
        $("#shortUrl").dataset.slug = data.slug;
        $("#copyResultStatus").textContent = "";
        $("#resultArea").classList.remove("hidden");
        $("#qrArea").classList.add("hidden");
        status.textContent = "Short link created.";
        if (createFormRevision === revisionOnSubmit) {
            $("#urlInput").value = "";
            $("#slugInput").value = "";
            $("#expiryHours").value = "";
            $("#maxClicks").value = "";
            if (document.hasFocus() && form.contains(focusOnSubmit) && document.activeElement === focusOnSubmit) {
                $("#copyResultButton").focus();
            }
        }
        void fetchLinks();
    } catch {
        status.textContent = "";
        error.textContent = "Couldn’t create the link. Try again.";
    } finally {
        creatingLink = false;
        submit.removeAttribute("aria-disabled");
    }
}

async function copyShortLink(link, button, status) {
    const text = link.textContent.trim();
    if (!text) {
        status.textContent = "No short link to copy.";
        return;
    }

    button.disabled = true;
    status.textContent = "";
    try {
        await navigator.clipboard.writeText(text);
        status.textContent = "Copied!";
    } catch {
        const selection = window.getSelection();
        if (selection) {
            const range = document.createRange();
            range.selectNodeContents(link);
            selection.removeAllRanges();
            selection.addRange(range);
        }
        status.textContent = selection && selection.toString() === text
            ? "Link selected. Copy it manually."
            : "Couldn't copy automatically. Select and copy the link.";
    } finally {
        button.disabled = false;
    }
}

async function showQr() {
    const slug = $("#shortUrl").dataset.slug;
    if (!slug) return;
    const area = $("#qrArea");
    area.classList.toggle("hidden");
    if (!area.classList.contains("hidden")) {
        try {
            const resp = await fetch(`/api/links/${slug}/qr`);
            const data = await resp.json();
            area.innerHTML = `<img src="${data.qr_url}" alt="QR Code" class="rounded-lg" style="border: 1px solid var(--border)">`;
        } catch (err) {
            console.error(err);
        }
    }
}

async function fetchLinks() {
    try {
        const resp = await fetch("/api/links");
        const data = await resp.json();
        renderLinks(data.links || []);
        $("#linkCount").textContent = data.total || 0;
    } catch (err) {
        console.error(err);
    }
}

function getExpiryBadge(link) {
    if (link.is_expired) {
        return `<span class="badge badge-expired">Expired</span>`;
    }
    if (link.expiry_type === "time") {
        const hours = link.expiry_hours || "?";
        return `<span class="badge badge-time">${hours}h</span>`;
    }
    if (link.expiry_type === "clicks") {
        const max = link.max_clicks || "?";
        return `<span class="badge badge-clicks">${link.clicks}/${max}</span>`;
    }
    return `<span class="badge badge-permanent">Permanent</span>`;
}

function renderLinks(links) {
    const container = $("#linksList");
    if (links.length === 0) {
        container.innerHTML = `<div class="px-6 py-8 text-center" style="color: var(--text-secondary)"><span class="text-sm">No links yet. Create one above.</span></div>`;
        return;
    }

    container.innerHTML = links.map((link) => `
        <div class="px-6 py-4 flex items-center gap-4" style="border-bottom: 1px solid var(--border); opacity: ${link.is_expired ? 0.5 : 1}">
            <div class="flex-1 min-w-0">
                <div class="flex items-center gap-2 mb-1 flex-wrap">
                    <a href="${link.short_url}" target="_blank" class="font-mono text-sm font-semibold truncate" style="color: ${link.is_expired ? 'var(--text-secondary)' : 'var(--accent)'}; text-decoration: ${link.is_expired ? 'line-through' : 'none'}">${link.short_url}</a>
                    ${getExpiryBadge(link)}
                    <button type="button" data-copy-link class="text-xs px-2 py-0.5 rounded font-mono" style="background: var(--bg-elevated); color: var(--text-secondary)">Copy</button>
                    <span class="text-xs" data-copy-status role="status" style="color: var(--text-secondary)"></span>
                </div>
                <div class="text-xs font-mono truncate" style="color: var(--text-secondary)">${escapeHtml(link.url)}</div>
            </div>
            <div class="flex items-center gap-2">
                <span class="text-xs font-mono" style="color: var(--text-secondary)">${link.clicks} clicks</span>
                <button onclick="showStats('${link.slug}')" class="text-xs px-3 py-1.5 rounded font-mono" style="background: var(--bg-elevated); color: var(--text-secondary)">Stats</button>
                <button onclick="deleteLink('${link.slug}')" class="text-xs px-3 py-1.5 rounded font-mono" style="background: #ef535022; color: #ef5350">Delete</button>
            </div>
        </div>
    `).join("");
}

let statsRequest = 0;

async function showStats(slug) {
    const dialog = $("#statsModal");
    const content = $("#statsContent");
    const request = ++statsRequest;
    content.textContent = "Loading analytics…";
    if (!dialog.open) dialog.showModal();

    try {
        const resp = await fetch(`/api/links/${slug}/clicks`);
        if (!resp.ok) throw new Error("Analytics request failed");
        const data = await resp.json();
        if (!dialog.open || request !== statsRequest) return;
        const stats = data.stats || {};

        let html = `
            <div class="grid grid-cols-2 md:grid-cols-4 gap-3">
                ${Object.entries(stats.devices || {}).map(([k, v]) => `
                    <div class="p-3 rounded-lg" style="background: var(--bg-primary); border: 1px solid var(--border)">
                        <div class="text-xs font-mono" style="color: var(--text-secondary)">${k || "Unknown"}</div>
                        <div class="text-lg font-bold font-mono" style="color: var(--accent)">${v}</div>
                    </div>
                `).join("")}
            </div>
            <div class="mt-4">
                <h4 class="text-sm font-semibold mb-2">Recent Clicks</h4>
                <div class="space-y-1">
                    ${(data.clicks || []).slice(0, 10).map((c) => `
                        <div class="flex items-center gap-3 px-3 py-2 rounded text-xs font-mono" style="background: var(--bg-primary)">
                            <span style="color: var(--text-secondary)">${new Date(c.clicked_at).toLocaleString()}</span>
                            <span style="color: var(--accent)">${c.browser || "?"}</span>
                            <span style="color: var(--text-secondary)">${c.os || "?"}</span>
                            <span class="truncate flex-1" style="color: var(--text-secondary)">${c.referer || "direct"}</span>
                        </div>
                    `).join("") || '<span style="color: var(--text-secondary)">No clicks yet</span>'}
                </div>
            </div>
        `;
        content.innerHTML = html;
    } catch {
        if (dialog.open && request === statsRequest) {
            content.textContent = "Couldn’t load analytics. Close and try again.";
        }
    }
}

function closeStats() {
    $("#statsModal").close();
}

async function deleteLink(slug) {
    if (!confirm("Delete this link?")) return;
    try {
        await fetch(`/api/links/${slug}`, { method: "DELETE" });
        fetchLinks();
    } catch (err) {
        console.error(err);
    }
}

function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str;
    return div.innerHTML;
}

$("#copyResultButton").addEventListener("click", (e) => {
    void copyShortLink($("#shortUrl"), e.currentTarget, $("#copyResultStatus"));
});

$("#linksList").addEventListener("click", (e) => {
    const button = e.target.closest("[data-copy-link]");
    if (!button) return;
    const row = button.parentElement;
    void copyShortLink(row.querySelector("a"), button, row.querySelector("[data-copy-status]"));
});

const createForm = $("#createForm");
createForm.addEventListener("submit", createLink);
createForm.addEventListener("input", () => { createFormRevision++; });
$("#expiryType").addEventListener("change", () => {
    createFormRevision++;
    onExpiryChange();
});
onExpiryChange();

document.addEventListener("DOMContentLoaded", fetchLinks);
