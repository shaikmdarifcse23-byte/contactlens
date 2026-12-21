// Content script. Does nothing until the side panel asks. Reads four identity fields only:
// never the contact-info panel, never page HTML, never anything the member restricted.

function isProfilePath() {
  return /\/in\/[^/?#]+/.test(location.pathname);
}

function readIdentity() {
  if (!isProfilePath()) return { error: "not_a_profile" };
  const slug = location.pathname.match(/\/in\/([^/?#]+)/)[1];
  const main = document.querySelector("main") || document.body;
  const top = main.querySelector("section") || main;
  const name = top.querySelector("h1")?.textContent?.trim() || null;
  const co = top.querySelector('a[href*="/company/"]') || main.querySelector('a[href*="/company/"]');
  const companySlug = co?.getAttribute("href")?.match(/\/company\/([^/?#]+)/)?.[1] || null;
  return {
    linkedin_slug: decodeURIComponent(slug),
    full_name: name,
    company_name: co?.textContent?.trim() || null,
    company_linkedin_slug: companySlug,
  };
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg.type === "READ_IDENTITY") reply(readIdentity());
});
