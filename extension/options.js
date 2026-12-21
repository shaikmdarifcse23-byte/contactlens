const $ = (id) => document.getElementById(id);
chrome.storage.local.get(["apiBase", "apiKey"]).then(({ apiBase, apiKey }) => {
  $("apiBase").value = apiBase || "http://localhost:8000";
  $("apiKey").value = apiKey || "";
});
$("save").addEventListener("click", async () => {
  await chrome.storage.local.set({ apiBase: $("apiBase").value.trim(), apiKey: $("apiKey").value.trim() });
  $("saved").textContent = "Saved.";
});
