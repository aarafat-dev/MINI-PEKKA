const DEFAULTS = { serverUrl: "http://127.0.0.1:8765", token: "" };

async function companionRequest(path, options = {}) {
  const serverUrl = document.querySelector("#server-url").value.trim().replace(/\/$/, "");
  const token = document.querySelector("#token").value.trim();
  const response = await fetch(`${serverUrl}${path}`, {
    method: options.method || "GET",
    headers: {
      "Content-Type": "application/json",
      "X-Mini-Pekka-Token": token
    },
    body: options.body ? JSON.stringify(options.body) : undefined
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `Companion returned HTTP ${response.status}`);
  return payload;
}

async function loadAiStatus() {
  const result = document.querySelector("#ai-result");
  try {
    const status = await companionRequest("/v1/ai/status");
    if (!status.configured) return;
    document.querySelector("#cloudflare-account").value = status.account_id || "";
    result.hidden = false;
    result.textContent = `Configured: ${status.model}`;
    result.className = "status success";
  } catch {
    // The Firefox connection form reports companion errors separately.
  }
}

async function load() {
  const values = { ...DEFAULTS, ...(await browser.storage.local.get(DEFAULTS)) };
  document.querySelector("#server-url").value = values.serverUrl;
  document.querySelector("#token").value = values.token;
  await loadAiStatus();
}

document.querySelector("#save").addEventListener("click", async () => {
  const result = document.querySelector("#result");
  const serverUrl = document.querySelector("#server-url").value.trim().replace(/\/$/, "");
  const token = document.querySelector("#token").value.trim();
  result.hidden = false;
  result.className = "status";
  try {
    if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(serverUrl)) {
      throw new Error("Use a loopback URL such as http://127.0.0.1:8765");
    }
    await browser.storage.local.set({ serverUrl, token });
    const response = await fetch(`${serverUrl}/v1/sessions/active`, {
      headers: { "X-Mini-Pekka-Token": token }
    });
    if (!response.ok) throw new Error(`Companion returned HTTP ${response.status}`);
    result.textContent = "Connected successfully.";
    result.classList.add("success");
  } catch (error) {
    result.textContent = error.message;
    result.classList.add("error");
  }
});

document.querySelector("#save-ai").addEventListener("click", async () => {
  const result = document.querySelector("#ai-result");
  result.hidden = false;
  result.className = "status";
  try {
    const payload = await companionRequest("/v1/ai/config", {
      method: "POST",
      body: {
        provider: "cloudflare",
        account_id: document.querySelector("#cloudflare-account").value.trim(),
        api_token: document.querySelector("#cloudflare-token").value.trim(),
        model: "@cf/openai/gpt-oss-20b"
      }
    });
    document.querySelector("#cloudflare-token").value = "";
    result.textContent = `MINI-PEKKA is configured with ${payload.model}.`;
    result.classList.add("success");
  } catch (error) {
    result.textContent = error.message;
    result.classList.add("error");
  }
});

load();
