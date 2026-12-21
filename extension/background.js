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
// Text-based on purpose: LinkedIn's class names and tags change, the visible text does not.
function extractIdentity() {
  const text = (e) => (e?.innerText || e?.textContent || "").trim();
  const deepAll = (sel, root = document, out = []) => {
    root.querySelectorAll(sel).forEach((e) => out.push(e));
    root.querySelectorAll("*").forEach((e) => { if (e.shadowRoot) deepAll(sel, e.shadowRoot, out); });
    return out;
  };
  const slugOf = (href) => ((href || "").match(/\/company\/([^/?#]+)/) || [])[1] || "";
  const m = location.pathname.match(/\/(?:mock\/)?in\/([^/?#]+)/);
  const NOISE = /^(·|•|\d+(st|nd|rd|th)\+?|[·•]\s*\d+(st|nd|rd|th)\+?|(he|she|they)\s*\/\s*(him|her|them)(\s*\/\s*\w+)?|verified|contact info|message|follow|connect|more|save|pending)$/i;
  const META = /(\b(he|she|they)\s*\/\s*(him|her|them)\b|(^|[·•\s])(1st|2nd|3rd\+?)$)/i; // pronouns, degree
  const cleanLines = (t) => t.split("\n").map((l) => l.trim())
    .filter((l) => l && !NOISE.test(l) && !(l.length < 30 && META.test(l)));

  // 1. Name: tab title "(10) Syed Ayaz Ali | LinkedIn" is the most stable source; h1 if present.
  let name = document.title.replace(/^\(\d+\+?\)\s*/, "").split("|")[0].trim();
  if (/^linkedin$/i.test(name)) name = "";
  const h1 = deepAll("h1").map(text).find((t) => t && !/^linkedin$/i.test(t));
  if (!name && h1) name = h1.split("\n")[0].trim();

  // 2. The element that shows the name, then the smallest ancestor that also holds the headline.
  let nameEl = null;
  if (name) {
    for (const e of deepAll("h1, h2, h3, p, span, div, a")) {
      if (text(e) === name) nameEl = e; // later matches are deeper, keep the innermost
    }
  }
  let card = nameEl;
  for (let i = 0; card && i < 10; i++) {
    if (cleanLines(text(card)).length >= 3) break;
    card = card.parentElement;
  }

  // 3. Headline: the first real line after the name inside that card.
  let headline = "";
  if (card) {
    const lines = cleanLines(text(card));
    const i = lines.findIndex((l) => l === name || l.startsWith(name));
    headline = (i >= 0 ? lines[i + 1] : lines[1]) || "";
  }

  // 4. Company, best source first.
  let company = "", companySlug = "";
  const labelled = deepAll('[aria-label*="Current company" i]')[0];
  if (labelled) {
    company = labelled.getAttribute("aria-label").replace(/^.*current company:?\s*/i, "").split(/[.,]\s/)[0].trim();
    companySlug = slugOf(labelled.getAttribute("href") || labelled.closest("a")?.getAttribute("href"));
  }
  if (!company && card) {
    const a = (card.closest("section") || card).querySelector('a[href*="/company/"]');
    if (a && text(a)) { company = text(a).split("\n")[0].trim(); companySlug = slugOf(a.getAttribute("href")); }
  }
  if (!company && headline) {
    const at = headline.match(/(?:@|\bat\s+)\s*([A-Za-z0-9][^|,·@]*)/i);
    company = at ? at[1].trim() : (headline.split("|")[1] || "").trim();
  }
  if (!company) {
    const a = deepAll('a[href*="/company/"]').find((x) => x.closest("main") && !x.closest("aside") && text(x));
    if (a) { company = text(a).split("\n")[0].trim(); companySlug = slugOf(a.getAttribute("href")); }
  }

  return {
    linkedin_slug: m ? decodeURIComponent(m[1]) : "",
    full_name: name,
    company_name: company,
    company_linkedin_slug: companySlug,
    headline,
    debug: { found_name_el: !!nameEl, card_lines: card ? cleanLines(text(card)).slice(0, 6) : [] },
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