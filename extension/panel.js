
const $ = (id) => document.getElementById(id);

let personId = null;

function send(message) {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage(message, (response) => {
      if (chrome.runtime.lastError) {
        resolve({
          error: "extension_error",
          detail: chrome.runtime.lastError.message
        });
        return;
      }

      resolve(response);
    });
  });
}

function api(path, body, idempotencyKey) {
  return send({
    type: "API",
    path,
    body,
    idempotencyKey
  });
}

function showMsg(text) {
  $("msg").textContent = text || "";
}

function setCredits(c) {
  if (c !== undefined) {
    $("credits").textContent = `Credits: ${c}`;
  }
}

async function refreshMe() {
  const response = await api("/v1/me");

  if (!response || response.error) {
    showMsg("Cannot communicate with the backend.");
    return;
  }

  const { status, data } = response;

  if (status === 200) {
    setCredits(data.credits);
  } else {
    showMsg(
      status === 401
        ? "Add your API key in Settings."
        : data.detail || "Backend error"
    );
  }
}

// Read the active profile.
$("lookup").addEventListener("click", async () => {
  showMsg("");

  personId = null;

  $("fields").hidden = true;
  $("identity").hidden = true;

  for (const id of [
    "full_name",
    "company_name",
    "linkedin_slug",
    "company_linkedin_slug",
    "company_domain"
  ]) {
    $(id).value = "";
  }

  for (const el of document.querySelectorAll(".field")) {
    el.querySelector(".result").textContent = "";
    el.querySelector(".hint").textContent = "";
    el.querySelector(".unlock").disabled = true;
  }

  const id = await send({
    type: "READ_ACTIVE_TAB"
  });

  if (!id || id.error) {
    if (id?.error === "no_access") {
      showMsg(
        "No access to this tab. Enable LinkedIn site access in Edge extension settings, then refresh the page."
      );
    } else if (id?.error === "extension_error") {
      showMsg(id.detail || "Extension communication error.");
    } else {
      showMsg(
        "Open a LinkedIn profile page or the ContactLens mock profile first."
      );
    }

    return;
  }

  for (const key of [
    "full_name",
    "company_name",
    "linkedin_slug",
    "company_linkedin_slug"
  ]) {
    $(key).value = id[key] || "";
  }

  $("identity").hidden = false;
});

// Submit identity and check availability.
$("identity").addEventListener("submit", async (e) => {
  e.preventDefault();

  showMsg("");

  const body = {
    linkedin_slug: $("linkedin_slug").value,
    full_name: $("full_name").value,
    company_name: $("company_name").value || null,
    company_linkedin_slug:
      $("company_linkedin_slug").value || null,
    company_domain:
      $("company_domain").value || null
  };

  const response = await api("/v1/lookup", body);

  if (!response || response.error) {
    showMsg("Cannot communicate with the backend.");
    return;
  }

  const { status, data } = response;

  if (status !== 200) {
    showMsg(data.detail || "Lookup failed");
    return;
  }

  personId = data.person_id;

  setCredits(data.credits);

  for (const el of document.querySelectorAll(".field")) {
    const field = data.fields[el.dataset.field];

    if (!field) {
      continue;
    }

    el.querySelector(".hint").textContent =
      `${field.on_file ? "on file" : "will search"} · ${field.cost} credit${field.cost === 1 ? "" : "s"}`;

    el.querySelector(".result").textContent = "";
    el.querySelector(".unlock").disabled = false;
  }

  $("fields").hidden = false;
});

// Reveal selected contact fields.
for (const el of document.querySelectorAll(".field")) {
  el.querySelector(".unlock").addEventListener(
    "click",
    async (ev) => {
      const field = el.dataset.field;
      const btn = ev.currentTarget;

      if (!personId) {
        showMsg("Look up a profile first.");
        return;
      }

      btn.disabled = true;

      const out = el.querySelector(".result");

      out.textContent = "Searching...";

      const response = await api(
        "/v1/reveal",
        {
          person_id: personId,
          fields: [field]
        },
        crypto.randomUUID()
      );

      if (!response || response.error) {
        out.textContent = "Cannot communicate with backend.";
        btn.disabled = false;
        return;
      }

      const { status, data } = response;

      if (status !== 200) {
        out.textContent = data.detail || "Error";
        btn.disabled = false;
        return;
      }

      setCredits(data.credits);

      const result = data[field];

      if (!result || result.error) {
        const errors = {
          not_found: "Not found. No credits charged.",
          suppressed: "This person opted out.",
          insufficient_credits: "Not enough credits."
        };

        out.textContent =
          errors[result?.error] || result?.error || "No result.";

        btn.disabled = false;
        return;
      }

      out.innerHTML = "";

      const value = document.createElement("span");
      value.className = "value";
      value.textContent = result.value;

      const badge = document.createElement("span");
      badge.className = `badge ${result.status}`;
      badge.textContent =
        `${result.status} · ${Math.round(result.confidence * 100)}%`;

      const copy = document.createElement("button");
      copy.textContent = "Copy";
      copy.style.marginLeft = "8px";

      copy.onclick = async () => {
        await navigator.clipboard.writeText(result.value);
        copy.textContent = "Copied!";
      };

      const report = document.createElement("button");

      report.textContent =
        field === "work_email"
          ? "Report bounce"
          : "Wrong number";

      report.style.marginLeft = "4px";

      report.onclick = async () => {
        const feedback = await api(
          "/v1/feedback",
          {
            contact_point_id: result.contact_point_id,
            kind:
              field === "work_email"
                ? "bounce"
                : "wrong_number"
          }
        );

        if (feedback?.status === 200) {
          report.disabled = true;
          report.textContent = "Reported";
        } else {
          showMsg("Could not submit feedback.");
        }
      };

      out.append(
        value,
        badge,
        document.createElement("br"),
        copy,
        report
      );
    }
  );
}

refreshMe();
