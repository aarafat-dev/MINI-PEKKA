const DEFAULTS = { serverUrl: "http://127.0.0.1:8765", token: "" };
let activeSession = null;
let aiStatus = { configured: false, provider: "", model: "" };
let pageContext = { title: "TryHackMe Room", url: "", selection: "", taskHeadings: [] };
const REVIEWABLE_EVENT_KINDS = ["finding", "observation", "highlight", "objective", "lesson", "question", "task"];

const element = (selector) => document.querySelector(selector);

function showStatus(message, kind = "") {
  const status = element("#status");
  status.textContent = message;
  status.className = `status ${kind}`.trim();
}

async function config() {
  return { ...DEFAULTS, ...(await browser.storage.local.get(DEFAULTS)) };
}

async function api(path, options = {}) {
  const settings = await config();
  if (!settings.token) throw new Error("Open settings and add the companion token.");
  const response = await fetch(`${settings.serverUrl}${path}`, {
    method: options.method || "GET",
    headers: {
      "Content-Type": "application/json",
      "X-Mini-Pekka-Token": settings.token
    },
    body: options.body ? JSON.stringify(options.body) : undefined
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `Companion returned HTTP ${response.status}`);
  return payload;
}

function renderEvents() {
  const list = element("#event-list");
  list.replaceChildren();
  const events = activeSession?.events || [];
  if (!events.length) {
    const empty = document.createElement("p");
    empty.className = "event-empty";
    empty.textContent = "No events captured yet.";
    list.append(empty);
    return;
  }
  for (const event of events) {
    const item = document.createElement("div");
    item.className = "event-item";

    const content = document.createElement("div");
    let meta;
    if (event.kind === "command") {
      meta = document.createElement("p");
      meta.className = "event-meta";
      meta.textContent = [event.kind, event.task].filter(Boolean).join(" · ");
    } else {
      meta = document.createElement("select");
      meta.className = "event-kind-select";
      meta.title = "Change how this event is classified";
      for (const kind of REVIEWABLE_EVENT_KINDS) {
        const option = document.createElement("option");
        option.value = kind;
        option.textContent = kind;
        option.selected = kind === event.kind;
        meta.append(option);
      }
      meta.addEventListener("change", async () => {
        try {
          const payload = await api(`/v1/sessions/${activeSession.id}/events/${event.id}`, {
            method: "PATCH",
            body: { kind: meta.value }
          });
          activeSession = payload.session;
          render();
          showStatus("Event classification updated.", "success");
        } catch (error) {
          render();
          showStatus(error.message, "error");
        }
      });
    }
    const text = document.createElement("p");
    text.className = "event-text";
    text.textContent = event.text.length > 180 ? `${event.text.slice(0, 177)}…` : event.text;
    content.append(meta, text);
    if (event.output) {
      const output = document.createElement("p");
      output.className = "event-output";
      output.textContent = "Selected output attached";
      content.append(output);
    }

    const actions = document.createElement("div");
    actions.className = "event-actions";
    if (event.kind !== "command") {
      const edit = document.createElement("button");
      edit.className = "event-edit";
      edit.textContent = "Edit";
      edit.title = "Edit this captured text";
      edit.addEventListener("click", async () => {
        const replacement = window.prompt("Edit the captured text:", event.text);
        if (replacement === null || replacement.trim() === event.text) return;
        if (!replacement.trim()) return showStatus("Event text cannot be empty.", "error");
        try {
          const payload = await api(`/v1/sessions/${activeSession.id}/events/${event.id}`, {
            method: "PATCH",
            body: { text: replacement }
          });
          activeSession = payload.session;
          render();
          showStatus("Event text updated.", "success");
        } catch (error) {
          showStatus(error.message, "error");
        }
      });
      actions.append(edit);
    }

    const remove = document.createElement("button");
    remove.className = "event-delete";
    remove.textContent = "Delete";
    remove.title = "Delete this captured event";
    remove.addEventListener("click", async () => {
      if (!window.confirm("Delete this captured event?")) return;
      try {
        const payload = await api(`/v1/sessions/${activeSession.id}/events/${event.id}`, { method: "DELETE" });
        activeSession = payload.session;
        render();
        showStatus("Event deleted.", "success");
      } catch (error) {
        showStatus(error.message, "error");
      }
    });
    actions.append(remove);
    item.append(content, actions);
    list.append(item);
  }
}

function render() {
  element("#start-panel").hidden = Boolean(activeSession);
  element("#session-panel").hidden = !activeSession;
  if (activeSession) {
    element("#active-title").textContent = activeSession.title;
    element("#event-count").textContent = `${activeSession.events.length} events`;
    const completed = activeSession.status === "completed";
    element("#save").disabled = false;
    element("#finish").disabled = completed;
    element("#pair-terminal").disabled = completed;
    if (completed) element("#pairing-panel").hidden = true;
    element("#new-session").hidden = !completed;
    renderEvents();
  }
  const aiOptions = document.querySelectorAll('#generation-mode option[value^="ai_"]');
  for (const option of aiOptions) option.disabled = !aiStatus.configured;
  if (!aiStatus.configured && element("#generation-mode").value.startsWith("ai_")) {
    element("#generation-mode").value = "template";
  }
  element("#ai-readiness").textContent = aiStatus.configured
    ? `Configured: ${aiStatus.model}`
    : "Configure the free AI provider in extension settings.";
}

async function currentPage() {
  const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
  if (!tab) return;
  try {
    pageContext = await browser.tabs.sendMessage(tab.id, { type: "MINI_PEKKA_PAGE_CONTEXT" });
  } catch {
    pageContext = { title: tab.title || "TryHackMe Room", url: tab.url || "", selection: "", taskHeadings: [] };
  }
  element("#room-title").value = pageContext.title;
}

async function refresh() {
  try {
    await currentPage();
    const payload = await api("/v1/sessions/active");
    activeSession = payload.session;
    if (!activeSession) {
      const recent = await api("/v1/sessions");
      activeSession = recent.sessions.find((session) => session.status === "completed") || null;
    }
    aiStatus = await api("/v1/ai/status");
    render();
    if (activeSession?.status === "completed") {
      showStatus("Completed session recovered. You can generate its note again.", "success");
    } else {
      showStatus(activeSession ? "Capturing locally." : "Companion connected. Start this room when ready.", "success");
    }
  } catch (error) {
    render();
    showStatus(error.message, "error");
  }
}

element("#settings").addEventListener("click", () => browser.runtime.openOptionsPage());

element("#new-session").addEventListener("click", () => {
  activeSession = null;
  element("#pairing-panel").hidden = true;
  render();
  showStatus("Ready to start another room.", "success");
});

element("#start").addEventListener("click", async () => {
  try {
    const payload = await api("/v1/sessions", {
      method: "POST",
      body: {
        title: element("#room-title").value.trim(),
        url: pageContext.url,
        platform: "TryHackMe",
        difficulty: element("#difficulty").value,
        task_headings: pageContext.taskHeadings || []
      }
    });
    activeSession = payload.session;
    element("#pairing-panel").hidden = true;
    render();
    const count = (pageContext.taskHeadings || []).length;
    showStatus(count ? `Session started with ${count} room task headings.` : "Session started.", "success");
  } catch (error) {
    showStatus(error.message, "error");
  }
});

element("#pair-terminal").addEventListener("click", async () => {
  try {
    const payload = await api("/v1/pairings", {
      method: "POST",
      body: { session_id: activeSession.id }
    });
    element("#pairing-command").textContent = `./mini-pekka-terminal ${payload.code}`;
    element("#pairing-panel").hidden = false;
    showStatus("Pairing code created. Run the displayed command in a terminal.", "success");
  } catch (error) {
    showStatus(error.message, "error");
  }
});

element("#selection").addEventListener("click", async () => {
  await currentPage();
  element("#event-text").value = pageContext.selection || "";
  if (pageContext.selection) {
    element("#event-kind").value = "highlight";
    element("#event-kind").dispatchEvent(new Event("change"));
  }
  if (!pageContext.selection) showStatus("Select text on the room page first.");
});

const EVENT_KIND_HELP = {
  finding: "Finding: what the captured evidence revealed.",
  observation: "Observation: something noticed but not yet interpreted.",
  highlight: "Highlight: reference or explanatory text selected from the room.",
  objective: "Objective: the goal you intended to achieve in this room.",
  lesson: "Lesson: reusable knowledge or a mistake to avoid.",
  question: "Question: something still unresolved.",
  task: "Task: a room step or phase that is not captured automatically."
};

element("#event-kind").addEventListener("change", (event) => {
  element("#event-kind-help").textContent = EVENT_KIND_HELP[event.target.value] || "";
});

element("#save").addEventListener("click", async () => {
  const text = element("#event-text").value.trim();
  if (!text) return showStatus("Enter a note or capture a selection.", "error");
  try {
    const payload = await api(`/v1/sessions/${activeSession.id}/events`, {
      method: "POST",
      body: {
        kind: element("#event-kind").value,
        text,
        task: element("#task").value.trim(),
        source: "firefox"
      }
    });
    activeSession = payload.session;
    element("#event-text").value = "";
    render();
    showStatus("Event saved locally.", "success");
  } catch (error) {
    showStatus(error.message, "error");
  }
});

element("#refresh-events").addEventListener("click", refresh);

element("#finish").addEventListener("click", async () => {
  try {
    const payload = await api(`/v1/sessions/${activeSession.id}/finish`, { method: "POST", body: {} });
    activeSession = payload.session;
    render();
    showStatus(`Finished ${payload.session.title}. Generate the final note when ready.`, "success");
  } catch (error) {
    showStatus(error.message, "error");
  }
});

element("#generate").addEventListener("click", async () => {
  const button = element("#generate");
  button.disabled = true;
  showStatus("Generating note…");
  try {
    const mode = element("#generation-mode").value;
    const payload = await api(`/v1/sessions/${activeSession.id}/generate`, {
      method: "POST",
      body: { mode, restore_placeholders: element("#restore-private").checked }
    });
    if (mode === "ai_full") {
      const changes = (payload.classifications || []).filter((item) => item.applied);
      if (changes.length) {
        const details = changes.map((item) =>
          `${item.from_kind} → ${item.to_kind} (${Math.round(item.confidence * 100)}%)\n${item.reason}`
        ).join("\n\n");
        const accepted = window.confirm(
          `MINI-PEKKA proposes ${changes.length} classification change(s):\n\n${details}\n\nAccept all and download?`
        );
        if (!accepted) {
          showStatus("Full draft cancelled. Adjust classifications in Captured events, then regenerate.");
          return;
        }
        for (const change of changes) {
          const updated = await api(`/v1/sessions/${activeSession.id}/events/${change.event_id}`, {
            method: "PATCH",
            body: { kind: change.to_kind }
          });
          activeSession = updated.session;
        }
        render();
      }
    }
    if (!payload.download_url?.startsWith("http://127.0.0.1:")) {
      throw new Error("Companion did not return a safe local download URL.");
    }
    const filename = `${activeSession.title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "room"}.md`;
    await browser.downloads.download({ url: payload.download_url, filename, saveAs: true });
    const label = mode === "ai_full"
      ? "Full MINI-PEKKA Draft"
      : mode === "ai_summary" ? "MINI-PEKKA Summary" : "the local template";
    showStatus(`Generated with ${label}.`, "success");
  } catch (error) {
    showStatus(error.message, "error");
  } finally {
    button.disabled = false;
  }
});

refresh();
