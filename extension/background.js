
// Service worker: owns the API key and all network calls.

chrome.sidePanel.setPanelBehavior({
  openPanelOnActionClick: true
}).catch(() => {});

async function settings() {
  const {
    apiBase = "http://localhost:8000",
    apiKey = ""
  } = await chrome.storage.local.get(["apiBase", "apiKey"]);

  return {
    apiBase: apiBase.replace(/\/$/, ""),
    apiKey
  };
}

async function api(path, body, idempotencyKey) {
  const { apiBase, apiKey } = await settings();

  const headers = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${apiKey}`
  };

  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }

  try {
    const res = await fetch(apiBase + path, {
      method: body ? "POST" : "GET",
      headers,
      body: body ? JSON.stringify(body) : undefined
    });

    const data = await res.json().catch(() => ({}));

    return {
      status: res.status,
      data
    };
  } catch (e) {
    return {
      status: 0,
      data: {
        detail: `Cannot reach ${apiBase}. Is the backend running?`
      }
    };
  }
}

async function readActiveTab() {
  try {
    const [tab] = await chrome.tabs.query({
      active: true,
      lastFocusedWindow: true
    });

    const url = tab?.url || "";

    const isLinkedInProfile =
      /^https:\/\/www\.linkedin\.com\/in\/[^/?#]+/.test(url);

    const isMockProfile =
      /^http:\/\/localhost:8000\/mock\/in\/[^/?#]+/.test(url);

    if (!tab?.id || (!isLinkedInProfile && !isMockProfile)) {
      return {
        error: "not_a_profile"
      };
    }

    // First try the content script already loaded on the page.
    try {
      return await chrome.tabs.sendMessage(tab.id, {
        type: "READ_IDENTITY"
      });
    } catch {
      // If missing, inject it and retry.
      await chrome.scripting.executeScript({
        target: {
          tabId: tab.id
        },
        files: ["profile.js"]
      });

      return await chrome.tabs.sendMessage(tab.id, {
        type: "READ_IDENTITY"
      });
    }

  } catch (e) {
    return {
      error: "no_access",
      detail: String(e)
    };
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  (async () => {
    if (msg.type === "READ_ACTIVE_TAB") {
      reply(await readActiveTab());

    } else if (msg.type === "API") {
      reply(
        await api(
          msg.path,
          msg.body,
          msg.idempotencyKey
        )
      );
    }
  })();

  return true;
});
