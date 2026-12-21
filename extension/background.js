// Service worker: owns the API key, every network call, and reading the profile tab.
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

// Runs inside the page (every frame). Must be self-contained: it is serialized by chrome.scripting.
// Reads only name, headline, current company and the profile URL. Never the contact-info panel.
function extractIdentity() {
  const text = (e) => (e?.innerText || e?.textContent || "").trim();
  const deepAll = (sel, root = document, out = []) => {
    root.querySelectorAll(sel).forEach((e) => out.push(e));
    root.querySelectorAll("*").forEach((e) => { if (e.shadowRoot) deepAll(sel, e.shadowRoot, out); });
    return out;
  };
  const m = location.pathname.match(/\/(?:mock\/)?in\/([^/?#]+)/);
  const skip = /^(linkedin|notifications|messaging|home|jobs|my network)$/i;

  // Name: the first non-empty h1 (shadow DOM included), else the tab title "(10) Jani S | LinkedIn".
  const nameEl = deepAll("h1").find((e) => text(e) && !skip.test(text(e)));
  let name = nameEl ? text(nameEl).split("\n")[0].trim() : "";
  if (!name) {
    name = document.title.replace(/^\(\d+\+?\)\s*/, "").split("|")[0].trim();
    if (skip.test(name)) name = "";
  }

  // Headline and company from the card that holds the name.
  let headline = "", company = "", companySlug = "";
  const card = nameEl?.closest("section") || nameEl?.parentElement?.parentElement?.parentElement?.parentElement;
  if (card) {
    const lines = text(card).split("\n").map((s) => s.trim())
      .filter((l) => l && !/^[·•]?\s*(1st|2nd|3rd\+?|·)$/.test(l));
    const i = lines.findIndex((l) => l.startsWith(name));
    headline = i >= 0 ? (lines[i + 1] || "") : "";
    const a = card.querySelector('a[href*="/company/"]');
    if (a) {
      company = text(a).split("\n")[0].trim();
      companySlug = (a.getAttribute("href").match(/\/company\/([^/?#]+)/) || [])[1] || "";
    }
  }
  // Fallback 1: first company link in the main column (Experience), ignoring the sidebar.
  if (!company) {
    const a = deepAll('a[href*="/company/"]').find((x) => x.closest("main") && !x.closest("aside") && text(x));
    if (a) {
      company = text(a).split("\n")[0].trim();
      companySlug = (a.getAttribute("href").match(/\/company\/([^/?#]+)/) || [])[1] || "";
    }
  }
  // Fallback 2: the headline, "Role at Company" or "Role | Company | ...".
  if (!company && headline) {
    const at = headline.match(/\bat\s+([^|,·]+)/i);
    company = at ? at[1].trim() : (headline.split("|")[1] || "").trim();
  }

  return {
    linkedin_slug: m ? decodeURIComponent(m[1]) : "",
    full_name: name,
    company_name: company,
    company_linkedin_slug: companySlug,
    headline,
  };
}

const PROFILE_URL = /^https:\/\/www\.linkedin\.com\/in\/|^http:\/\/localhost:8000\/mock\/in\//;

async function readActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab?.id || !PROFILE_URL.test(tab.url || "")) return { error: "not_a_profile" };

  let results;
  try {
    results = await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, func: extractIdentity });
  } catch {
    try {
      results = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: extractIdentity });
    } catch (e) {
      return { error: "no_access", detail: String(e) };
    }
  }
  // Pick the frame that found the most.
  const score = (r) => (r.full_name ? 2 : 0) + (r.company_name ? 1 : 0) + (r.linkedin_slug ? 1 : 0);
  const best = results.map((r) => r.result).filter(Boolean).sort((a, b) => score(b) - score(a))[0] || {};
  if (!best.linkedin_slug) {
    const m = tab.url.match(/\/in\/([^/?#]+)/);
    best.linkedin_slug = m ? decodeURIComponent(m[1]) : "";
  }
  return best;
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  (async () => {
    if (msg.type === "READ_ACTIVE_TAB") reply(await readActiveTab());
    else if (msg.type === "API") reply(await api(msg.path, msg.body, msg.idempotencyKey));
  })();
  return true; // keep the channel open for the async reply
});