const DEFAULTS = {
  serverUrl: "http://127.0.0.1:8765",
  token: ""
};

browser.action.setIcon({
  path: {
    16: "icons/mini-pekka-v2-16.png",
    32: "icons/mini-pekka-v2-32.png"
  }
}).catch((error) => console.error("MINI-PEKKA could not refresh its toolbar icon:", error));

async function settings() {
  return { ...DEFAULTS, ...(await browser.storage.local.get(DEFAULTS)) };
}

async function api(path, options = {}) {
  const config = await settings();
  if (!config.token) throw new Error("Configure the companion token in extension settings.");
  const response = await fetch(`${config.serverUrl}${path}`, {
    method: options.method || "GET",
    headers: {
      "Content-Type": "application/json",
      "X-Mini-Pekka-Token": config.token
    },
    body: options.body ? JSON.stringify(options.body) : undefined
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `Companion returned HTTP ${response.status}`);
  return payload;
}

browser.runtime.onInstalled.addListener(async () => {
  await browser.contextMenus.removeAll();
  browser.contextMenus.create({
    id: "mini-pekka-save-selection",
    title: "Save selection to MINI-PEKKA",
    contexts: ["selection"],
    documentUrlPatterns: ["https://tryhackme.com/*", "https://*.tryhackme.com/*"]
  });
});

browser.contextMenus.onClicked.addListener(async (info) => {
  if (info.menuItemId !== "mini-pekka-save-selection" || !info.selectionText?.trim()) return;
  try {
    const { session } = await api("/v1/sessions/active");
    if (!session) throw new Error("Start a room session first.");
    await api(`/v1/sessions/${session.id}/events`, {
      method: "POST",
      body: { kind: "highlight", text: info.selectionText.trim(), source: "firefox-selection" }
    });
    await browser.action.setBadgeBackgroundColor({ color: "#2563eb" });
    await browser.action.setBadgeText({ text: "✓" });
    setTimeout(() => browser.action.setBadgeText({ text: "" }), 1500);
  } catch (error) {
    await browser.action.setBadgeBackgroundColor({ color: "#b3261e" });
    await browser.action.setBadgeText({ text: "!" });
    console.error("MINI-PEKKA:", error);
  }
});
