// Eren's write list: the sites where click, fill and press_key may run (see background.js).
const KEY = "writeSites";
const list = document.getElementById("list");
const msg = document.getElementById("msg");

function clean(raw) {
  let s = (raw || "").trim().toLowerCase();
  if (!s) return "";
  if (!/^[a-z][a-z0-9+.-]*:\/\//.test(s)) s = "https://" + s;
  let host;
  try { host = new URL(s).hostname; } catch (e) { return ""; }
  host = host.replace(/^www\./, "");
  // At least one dot, letters/digits/hyphens only (or localhost for testing).
  if (host !== "localhost" && !/^([a-z0-9-]+\.)+[a-z0-9-]+$/.test(host)) return "";
  return host;
}

function render(sites) {
  list.textContent = "";
  if (!sites.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "No sites yet: Claude is read-only everywhere.";
    list.appendChild(li);
    return;
  }
  for (const site of sites) {
    const li = document.createElement("li");
    const name = document.createElement("span");
    name.textContent = site;
    const del = document.createElement("button");
    del.textContent = "Remove";
    del.addEventListener("click", () => save(sites.filter((s) => s !== site)));
    li.append(name, del);
    list.appendChild(li);
  }
}

function save(sites) {
  chrome.storage.local.set({ [KEY]: sites }, () => render(sites));
}

document.getElementById("add").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = document.getElementById("site");
  const host = clean(input.value);
  if (!host) { msg.textContent = "That does not look like a site name (example: mail.google.com)."; return; }
  msg.textContent = "";
  chrome.storage.local.get({ [KEY]: [] }, (o) => {
    const sites = o[KEY] || [];
    if (!sites.includes(host)) sites.push(host);
    sites.sort();
    input.value = "";
    save(sites);
  });
});

chrome.storage.local.get({ [KEY]: [] }, (o) => render(o[KEY] || []));
