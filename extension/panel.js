const $ = (id) => document.getElementById(id);
let personId = null;

function send(message) {
  return new Promise((resolve) => chrome.runtime.sendMessage(message, resolve));
}
function api(path, body, idempotencyKey) {
  return send({ type: "API", path, body, idempotencyKey });
}
function showMsg(text) { $("msg").textContent = text || ""; }
function setCredits(c) { if (c !== undefined) $("credits").textContent = `Credits: ${c}`; }

async function refreshMe() {
  const { status, data } = await api("/v1/me");
  if (status === 200) setCredits(data.credits);
  else showMsg(status === 401 ? "Add your API key in Settings." : data.detail || "Backend error");
}


$("lookup").addEventListener("click", async () => {
  showMsg("");

  // Clear previous person's data immediately
  personId = null;
  $("fields").hidden = true;

  for (const el of document.querySelectorAll(".field")) {
    el.querySelector(".result").textContent = "";
    el.querySelector(".hint").textContent = "";
    el.querySelector(".unlock").disabled = true;
  }

  const id = await send({ type: "READ_ACTIVE_TAB" });

  if (!id || id.error) {
    $("identity").hidden = true; // don't leave the previous person's fields on screen
    showMsg(id?.error === "no_access"
      ? "No access to this tab. Turn on site access for linkedin.com in the extension's settings, then reload the page."
      : "Open a profile page first (linkedin.com/in/... or the mock page).");
    return;
  }

  for (const k of [
    "full_name",
    "company_name",
    "linkedin_slug",
    "company_linkedin_slug"
  ]) {
    $(k).value = id[k] || "";
  }

  console.log("ContactLens read:", id);
  $("identity").hidden = false;
  if (!id.full_name || !id.company_name) {
    showMsg("Couldn't read " + (!id.full_name ? "the name" : "the company") + " from this page. Type it in, then Check availability.");
  }
});


$("identity").addEventListener("submit", async (e) => {
  e.preventDefault();
  showMsg("");
  const body = {
    linkedin_slug: $("linkedin_slug").value,
    full_name: $("full_name").value,
    company_name: $("company_name").value || null,
    company_linkedin_slug: $("company_linkedin_slug").value || null,
    company_domain: $("company_domain").value || null,
  };
  const { status, data } = await api("/v1/lookup", body);
  if (status !== 200) return showMsg(data.detail || "Lookup failed");
  personId = data.person_id;
  setCredits(data.credits);
  for (const el of document.querySelectorAll(".field")) {
    const f = data.fields[el.dataset.field];
    el.querySelector(".hint").textContent = `${f.on_file ? "on file" : "will search"} · ${f.cost} credit${f.cost === 1 ? "" : "s"}`;
    el.querySelector(".result").textContent = "";
    el.querySelector(".unlock").disabled = false;
  }
  $("fields").hidden = false;
});

for (const el of document.querySelectorAll(".field")) {
  el.querySelector(".unlock").addEventListener("click", async (ev) => {
    const field = el.dataset.field;
    const btn = ev.currentTarget;
    btn.disabled = true;
    el.querySelector(".result").textContent = "Searching...";
    const { status, data } = await api("/v1/reveal", { person_id: personId, fields: [field] }, crypto.randomUUID());
    const out = el.querySelector(".result");
    if (status !== 200) { out.textContent = data.detail || "Error"; btn.disabled = false; return; }
    setCredits(data.credits);
    const r = data[field];
    if (r.error) {
      const reasons = {
        no_company: "No company on this profile. Type the company or its domain, then Check availability again.",
        no_domain: "Couldn't work out the company's email domain. Type it (e.g. google.com) and Check availability again.",
        no_match: "Searched, nothing found. No credits charged.",
        no_phone_provider: "No phone data source is connected on the backend. Mobiles are never guessed; they need a licensed provider.",
      };
      out.textContent = r.error === "not_found" ? (reasons[r.reason] || "Not found. No credits charged.")
        : ({ suppressed: "This person opted out.", insufficient_credits: "Not enough credits." }[r.error] || r.error);
      btn.disabled = false;
      return;
    }
    out.innerHTML = "";
    const v = document.createElement("span");
    v.className = "value"; v.textContent = r.value;
    const b = document.createElement("span");
    b.className = `badge ${r.status}`; b.textContent = `${r.status} · ${Math.round(r.confidence * 100)}%`;
    const copy = document.createElement("button");
    copy.textContent = "Copy"; copy.style.marginLeft = "8px";
    copy.onclick = () => navigator.clipboard.writeText(r.value);
    const bad = document.createElement("button");
    bad.textContent = field === "work_email" ? "Report bounce" : "Wrong number"; bad.style.marginLeft = "4px";
    bad.onclick = async () => {
      await api("/v1/feedback", { contact_point_id: r.contact_point_id, kind: field === "work_email" ? "bounce" : "wrong_number" });
      bad.disabled = true; bad.textContent = "Reported";
    };
    out.append(v, b, document.createElement("br"), copy, bad);
  });
}

refreshMe();