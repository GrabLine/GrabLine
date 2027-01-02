// GrabLine Connect: toolbar popup, in three tabs like the phone app: what can
// be downloaded from this page, the latest downloads, and the settings.

const api = globalThis.browser ?? globalThis.chrome;
const HOST_NAME = "dev.grabline.host";
const { humanBytes } = globalThis.grablineFormat;
const { mediaName } = globalThis.grablineNaming;
const { icon, iconForName } = globalThis.grablineIcons;

const byId = (id) => document.getElementById(id);

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

// Setting text that did not change would make screen readers repeat it.
function setText(node, text) {
  if (node.textContent !== text) node.textContent = text;
}

async function activeTab() {
  const [tab] = await api.tabs.query({ active: true, currentWindow: true });
  return tab ?? null;
}

const isWebPage = (tab) => /^https?:/i.test(tab?.url ?? "");

// -------------------------------------------------------------- connection

let paired = false;

function showStatus(text, level, title = "") {
  const status = byId("status");
  setText(status, text);
  status.className = `status ${level}`;
  status.title = title;
}

function showAppRunning(running) {
  if (running) showStatus("Connected", "ok");
  else showStatus("App is closed", "warn", "Links you send wait until you open GrabLine.");
}

async function renderStatus() {
  const reply = await api.runtime.sendMessage({ cmd: "ping" }).catch(() => null);
  paired = Boolean(reply);
  byId("pairing-help").hidden = paired;
  if (paired) showAppRunning(reply.appRunning);
  else showStatus("Not connected", "bad");
}

function showNotice(text, bad = true) {
  const notice = byId("notice");
  notice.textContent = text;
  notice.className = bad ? "notice bad" : "notice";
  notice.hidden = !text;
  if (text) notice.scrollIntoView({ block: "nearest" });
}

// Bring GrabLine to the front, starting it if it is closed. The popup only
// goes away once that worked, so a failure can be read.
async function openGrabLine(target = null) {
  showNotice("");
  const reply = await grablineSend({ cmd: "focus", target });
  if (reply?.appRunning || reply?.starting) {
    window.close();
    return;
  }
  showNotice(
    reply?.type === "ok"
      ? "GrabLine could not be started. Open it from the Start menu or your apps."
      : "GrabLine did not answer. Check that it is installed and paired with this browser.",
  );
}

// ----------------------------------------------------------------- sending

// Send something and let the button say what really happened. An icon-only
// button swaps its icon, a labelled one its words.
async function sendFrom(button, message) {
  if (button.disabled) return false;
  const before = [...button.childNodes];
  const iconOnly = button.classList.contains("icon-button");
  const say = (text, name) => button.replaceChildren(...(iconOnly ? [icon(name)] : [text]));
  button.disabled = true;
  if (!iconOnly) say("Sending");
  showNotice("");
  const reply = await grablineSend(message);
  const sent = Boolean(reply) && reply.type !== "error";
  say(sent ? "Sent" : "Not sent", sent ? "check" : "cancel");
  button.classList.add(sent ? "done" : "failed");
  if (!sent) {
    showNotice(
      reply?.notPaired
        ? "GrabLine is not connected to this browser, so nothing was sent."
        : reply?.reason ?? `Not sent: ${reply?.message ?? "GrabLine did not answer"}`,
    );
  } else if (reply.appRunning === false) {
    showNotice("GrabLine is closed. The download starts when you open it.", false);
  } else if (reply.count) {
    showNotice(`${reply.count} found. Choose which to download in GrabLine.`, false);
  }
  setTimeout(() => {
    button.disabled = false;
    button.replaceChildren(...before);
    button.classList.remove("done", "failed");
  }, 1600);
  return sent;
}

// "www.site.com/file" is a link to a person; add what the app needs.
function asLink(text) {
  const typed = text.trim();
  if (/^https?:\/\/\S+$/i.test(typed)) return typed;
  if (/^[\w-]+(\.[\w-]+)+([/?#:]\S*)?$/.test(typed)) return `https://${typed}`;
  return null;
}

async function renderQuickActions(tab) {
  byId("open-app").addEventListener("click", () => void openGrabLine());
  byId("open-settings").addEventListener("click", () => void openGrabLine("settings"));
  byId("pair-retry").addEventListener("click", async () => {
    showStatus("Checking", "");
    await renderStatus();
    startRecent();
  });

  const input = byId("paste-url");
  byId("paste-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!input.value.trim()) {
      input.focus();
      return;
    }
    const url = asLink(input.value);
    if (!url) {
      showNotice("That is not a web link. Paste one that starts with https://");
      return;
    }
    if (await sendFrom(byId("paste-send"), { cmd: "grab", url })) input.value = "";
  });

  const buttons = ["grab-tab", "grab-links", "grab-images"].map(byId);
  if (!isWebPage(tab)) {
    byId("page-title").textContent = "This page can't be downloaded";
    byId("page-host").textContent = "Open a website, then come back here.";
    for (const button of buttons) button.disabled = true;
    byId("media-list").querySelector(".empty").textContent =
      "Nothing to find here. Open a website first.";
    return;
  }
  byId("page-title").textContent = tab.title || tab.url;
  byId("page-host").textContent = new URL(tab.url).hostname.replace(/^www\./, "");
  const [page, links, images] = buttons;
  page.addEventListener("click", () => {
    // sniff: what the page was seen playing goes along, for sites the app
    // does not know by itself.
    void sendFrom(page, { cmd: "grab", url: tab.url, tabId: tab.id, sniff: true });
  });
  links.addEventListener("click", () => {
    void sendFrom(links, { cmd: "collect", what: "links", tabId: tab.id });
  });
  images.addEventListener("click", () => {
    void sendFrom(images, { cmd: "collect", what: "images", tabId: tab.id });
  });
}

// ------------------------------------------------------- found on this page

const KIND_LABEL = { stream: "Video stream", video: "Video", audio: "Audio" };
const mediaRows = new Map(); // url -> row, so a refresh never moves the focus

function mediaRow(item, tab) {
  const row = element("li");
  const name = mediaName(item, tab);
  const file = element("div", "file");
  const title = element("span", "name", name);
  title.title = item.url;
  const meta = element("div", "meta");
  meta.append(
    element("span", "kind", KIND_LABEL[item.kind] ?? item.kind),
    element("span", "size", humanBytes(item.size)),
  );
  file.append(title, meta);
  const grab = element("button", "icon-button");
  grab.type = "button";
  grab.title = "Download";
  grab.setAttribute("aria-label", `Download ${name}`);
  grab.append(icon("download"));
  grab.addEventListener("click", () => {
    void sendFrom(grab, { cmd: "grab", url: item.url, tabId: tab.id, title: name });
  });
  row.append(icon(item.kind === "audio" ? "t-audio" : "t-video"), file, grab);
  return row;
}

async function renderMediaList(tab) {
  const key = `tab:${tab.id}`;
  const draw = (all) => {
    if (!all?.length) return;
    const items = [...all].sort((a, b) => (b.seenAt ?? 0) - (a.seenAt ?? 0)).slice(0, 6);
    for (const item of items) {
      if (!mediaRows.has(item.url)) mediaRows.set(item.url, mediaRow(item, tab));
    }
    const rows = items.map((item) => mediaRows.get(item.url));
    const list = byId("media-list");
    const same = rows.length === list.children.length && rows.every((row) => row.isConnected);
    // The order follows what is playing. Changing it under the pointer would
    // make people download the wrong thing, so only new rows redraw the list.
    if (!same) list.replaceChildren(...rows);
  };
  api.storage.onChanged.addListener((changes, area) => {
    if (area === "session" && changes[key]) draw(changes[key].newValue);
  });
  draw((await api.storage.session.get(key))[key]);
}

// -------------------------------------------------------- latest downloads

const STATUS = {
  downloading: ["Downloading", "var(--accent-text)"],
  queued: ["Queued", "var(--queued)"],
  pending: ["Queued", "var(--queued)"],
  paused: ["Paused", "var(--quiet)"],
  completed: ["Completed", "var(--done)"],
  failed: ["Failed", "var(--failed)"],
  cancelled: ["Cancelled", "var(--quiet)"],
};

function percentOf(job) {
  if (!job.total) return null;
  return Math.min(100, Math.round(((job.downloaded ?? 0) / job.total) * 100));
}

function sizeText(job) {
  const total = humanBytes(job.total);
  if (job.status === "completed") return total;
  const done = humanBytes(job.downloaded);
  return done && total ? `${done} of ${total}` : done || total;
}

function recentRow() {
  const row = element("li", "recent-row");
  row.tabIndex = 0;
  row.setAttribute("role", "button");
  row.title = "Open GrabLine";
  row.addEventListener("click", () => void openGrabLine());
  row.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    void openGrabLine();
  });
  const file = element("div", "file");
  const meta = element("div", "meta");
  meta.append(element("span", "recent-status"), element("span", "size"), element("span", "percent"));
  const bar = element("div", "bar");
  bar.append(element("span"));
  file.append(element("span", "name"), meta, bar);
  row.append(icon("download"), file);
  return row;
}

function fillRecentRow(row, job) {
  const name = job.name || job.url;
  const [label, color] = STATUS[job.status] ?? [job.status, "var(--text2)"];
  const percent = percentOf(job);
  const active = job.status === "downloading" || job.status === "paused";
  const set = (selector, text) => setText(row.querySelector(selector), text);
  if (row.dataset.name !== name) {
    row.dataset.name = name;
    row.firstElementChild.replaceWith(icon(iconForName(name)));
  }
  set(".name", name);
  set(".recent-status", label);
  set(".size", sizeText(job));
  set(".percent", active && percent != null ? `${percent}%` : "");
  row.querySelector(".recent-status").style.color = color;
  // Only something under way has a bar, as in the phone app.
  const bar = row.querySelector(".bar");
  bar.hidden = !active || percent == null;
  bar.firstElementChild.style.width = `${percent ?? 0}%`;
}

function drawRecent(jobs) {
  if (!jobs?.length) return;
  const list = byId("recent-list");
  list.querySelector(".empty")?.remove();
  while (list.children.length > jobs.length) list.lastElementChild.remove();
  while (list.children.length < jobs.length) list.append(recentRow());
  jobs.forEach((job, index) => fillRecentRow(list.children[index], job));
}

// One open line to GrabLine while the popup shows, asked again after every
// answer. A fresh host program per question would be much heavier.
let recentPort = null;

function startRecent() {
  if (!paired || recentPort) return;
  const port = api.runtime.connectNative(HOST_NAME);
  recentPort = port;
  const ask = () => {
    if (recentPort === port) port.postMessage({ type: "recent", limit: 8 });
  };
  port.onMessage.addListener((reply) => {
    if (reply?.type === "recent") {
      showAppRunning(reply.appRunning);
      drawRecent(reply.jobs);
    }
    setTimeout(ask, 1000);
  });
  port.onDisconnect.addListener(() => {
    void api.runtime.lastError;
    if (recentPort === port) recentPort = null;
  });
  ask();
}

// -------------------------------------------------------------------- tabs

function wireTabs() {
  for (const node of document.querySelectorAll("[data-icon]")) node.prepend(icon(node.dataset.icon));
  const tabs = [...document.querySelectorAll('[role="tab"]')];
  const select = (chosen) => {
    for (const tab of tabs) {
      const on = tab === chosen;
      tab.setAttribute("aria-selected", String(on));
      tab.tabIndex = on ? 0 : -1;
      byId(tab.getAttribute("aria-controls")).hidden = !on;
    }
    document.querySelector("main").scrollTop = 0;
  };
  for (const [index, tab] of tabs.entries()) {
    tab.addEventListener("click", () => select(tab));
    tab.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (!step) return;
      const next = tabs[(index + step + tabs.length) % tabs.length];
      select(next);
      next.focus();
    });
  }
}

async function showShortcut() {
  const commands = (await api.commands?.getAll?.()) ?? [];
  const keys = commands.find((command) => command.name === "grab-page")?.shortcut;
  if (!keys) return;
  byId("shortcut").textContent = `Tip: press ${keys} to download the page you are on.`;
  byId("shortcut").hidden = false;
}

// ---------------------------------------------------------------- settings

async function wireToggles(tab) {
  const intercept = document.getElementById("toggle-intercept");
  const hover = document.getElementById("toggle-hover");
  const overlay = document.getElementById("toggle-overlay");
  const images = document.getElementById("toggle-images");
  const { intercept: interceptOn = true } = await api.storage.local.get("intercept");
  intercept.checked = interceptOn;
  intercept.addEventListener("change", () => {
    void api.storage.local.set({ intercept: intercept.checked });
  });

  const hostname = /^https?:/i.test(tab?.url ?? "") ? new URL(tab.url).hostname : null;
  document.getElementById("site-name").textContent = hostname ?? "Open a website to change this.";

  const { hoverButtons = true } = await api.storage.local.get("hoverButtons");
  hover.checked = hoverButtons;
  const reflectHover = () => {
    images.disabled = !hover.checked;
    overlay.disabled = !hover.checked || !hostname;
  };
  reflectHover();
  hover.addEventListener("change", () => {
    void api.storage.local.set({ hoverButtons: hover.checked });
    reflectHover();
  });

  const { overlayImages = false } = await api.storage.local.get("overlayImages");
  images.checked = overlayImages;
  images.addEventListener("change", () => {
    void api.storage.local.set({ overlayImages: images.checked });
  });

  const pill = document.getElementById("toggle-pill");
  const { pagePill = false } = await api.storage.local.get("pagePill");
  pill.checked = pagePill;
  pill.addEventListener("change", () => {
    void api.storage.local.set({ pagePill: pill.checked });
  });

  const cornerSelect = document.getElementById("button-corner");
  const { buttonCorner = "top-right" } = await api.storage.local.get("buttonCorner");
  cornerSelect.value = buttonCorner;
  cornerSelect.addEventListener("change", () => {
    void api.storage.local.set({ buttonCorner: cornerSelect.value });
  });

  if (!hostname) return;
  const { disabledSites = [] } = await api.storage.local.get("disabledSites");
  overlay.checked = !disabledSites.includes(hostname);
  overlay.addEventListener("change", async () => {
    const { disabledSites: current = [] } = await api.storage.local.get("disabledSites");
    const next = current.filter((site) => site !== hostname);
    if (!overlay.checked) next.push(hostname);
    await api.storage.local.set({ disabledSites: next });
  });
}

(async () => {
  document.getElementById("ext-version").textContent =
    `GrabLine Connect ${api.runtime.getManifest().version}`;
  wireTabs();
  const tab = await activeTab();
  // The controls are ready before anything that waits for the app.
  await wireToggles(tab);
  await renderQuickActions(tab);
  if (tab) await renderMediaList(tab);
  void showShortcut();
  await renderStatus();
  startRecent();
})();
