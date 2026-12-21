
// Prevent duplicate content-script initialization.
if (!window.__contactlensLoaded) {
  window.__contactlensLoaded = true;

  function isProfilePath() {
    return /\/(?:mock\/)?in\/[^/?#]+/.test(location.pathname);
  }

  function readIdentity() {
    if (!isProfilePath()) {
      return {
        error: "not_a_profile"
      };
    }

    const slug = location.pathname.match(
      /^\/(?:mock\/)?in\/([^/?#]+)/
    )?.[1];

    // Find the profile name.
    const nameElement = [
      ...document.querySelectorAll(
        'main h1, h1, [class*="text-heading-xlarge"], [data-anonymize="person-name"]'
      )
    ].find(el => el.innerText?.trim());

    const fullName =
      nameElement?.innerText?.trim() || "";

    let companyName = "";
    let companySlug = "";

    // Find company information near the profile introduction.
    if (nameElement) {
      const intro =
        nameElement.closest("section") ||
        nameElement.parentElement?.parentElement?.parentElement;

      const companyLink = intro?.querySelector(
        'a[href*="/company/"]'
      );

      if (companyLink) {
        companyName = companyLink.innerText
          .split("\n")[0]
          .trim();

        companySlug =
          companyLink.href.match(
            /\/company\/([^/?#]+)/
          )?.[1] || "";
      }
    }

    // Fallback: inspect the profile headline.
    if (!companyName && nameElement) {
      const introText =
        nameElement.parentElement?.parentElement?.innerText || "";

      const headline = introText.split("\n").find(
        line => line.includes("|")
      );

      if (headline) {
        const parts = headline
          .split("|")
          .map(x => x.trim());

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

  chrome.runtime.onMessage.addListener(
    (msg, _sender, reply) => {
      if (msg.type === "READ_IDENTITY") {
        reply(readIdentity());
      }
    }
  );
}
