
function isProfilePath() {
  return /\/(?:mock\/)?in\/[^/?#]+/.test(location.pathname);
}

function readIdentity() {
  if (!isProfilePath()) {
    return { error: "not_a_profile" };
  }

  const slug = location.pathname.match(/^\/(?:mock\/)?in\/([^/?#]+)/)?.[1];

  // Find the profile heading anywhere in the main page.
  const nameElement = [
  ...document.querySelectorAll(
    'main h1, h1, [class*="text-heading-xlarge"], [data-anonymize="person-name"]'
  )
].find(el => el.innerText?.trim());

const fullName = nameElement?.innerText?.trim() || "";

  // Restrict company extraction to the profile introduction area.
  let companyName = "";
  let companySlug = "";

  if (nameElement) {
    const intro = nameElement.closest("section") ||
      nameElement.parentElement?.parentElement?.parentElement;

    const companyLink = intro?.querySelector('a[href*="/company/"]');

    if (companyLink) {
      companyName = companyLink.innerText
        .split("\n")[0]
        .trim();

      companySlug = companyLink.href.match(/\/company\/([^/?#]+)/)?.[1] || "";
    }
  }

  // Fallback: use the profile headline, not unrelated sidebar links.
  if (!companyName && nameElement) {
    const introText = nameElement.parentElement?.parentElement?.innerText || "";
    const headline = introText.split("\n").find(
      line => line.includes("|")
    );

    if (headline) {
      const parts = headline.split("|").map(x => x.trim());
      companyName = parts[1] || "";
    }
  }

  return {
    linkedin_slug: decodeURIComponent(slug || ""),
    full_name: fullName,
    company_name: companyName,
    company_linkedin_slug: companySlug
  };
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg.type === "READ_IDENTITY") {
    reply(readIdentity());
  }
});
