// Service worker: owns the API key and every network call. Keeps no state in globals.
chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});

async function settings() {
  const { apiBase = "http://localhost:8000", apiKey = "" } = await chrome.storage.local.get(["apiBase", "apiKey"]);
  return { apiBase: apiBase.replace(/\/$/, ""), apiKey };
}

async function api(path, body, idempotencyKey) {
  const { apiBase, apiKey } = await settings();
  const headers = { "Content-Type": "application/json", Authorization: `Bearer ${apiKey}` };
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  try {
    const res = await fetch(apiBase + path, {
      method: body ? "POST" : "GET",
      headers,
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    return { status: res.status, data };
  } catch (e) {
    return { status: 0, data: { detail: `Cannot reach ${apiBase}. Is the backend running?` } };
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  (async () => {
    if (msg.type === "READ_ACTIVE_TAB") {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      try {
        reply(await chrome.tabs.sendMessage(tab.id, { type: "READ_IDENTITY" }));
      } catch {
        reply({ error: "not_a_profile" });
      }
    } else if (msg.type === "API") {
      reply(await api(msg.path, msg.body, msg.idempotencyKey));
    }
  })();
  return true; // keep the channel open for the async reply
});
