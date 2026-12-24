// GrabLine Connect - toolbar popup: pairing status, quick actions, the tab's
// detected media, recent downloads, and the interception / hover preferences.

const api = globalThis.browser ?? globalThis.chrome;
const { humanBytes } = globalThis.grablineFormat;
const { mediaName } = globalThis.grablineNaming;

async function activeTab() {
  const [tab] = await api.tabs.query({ active: true, currentWindow: true });
  return tab ?? null;
}

let paired = false;

async function renderStatus() {
  const status = document.getElementById("status");
  const help = document.getElementById("pairing-help");
  const reply = await api.runtime.sendMessage({ cmd: "ping" });
  if (!reply) {
    status.textContent = "not paired";
    status.className = "status bad";
    help.hidden = false;
    paired = false;
  } else if (reply.appRunning) {
    status.textContent = "connected";
    status.className = "status ok";
    paired = true;
  } else {
    status.textContent = "app not running";
    status.className = "status warn";
    status.title = "Links you send wait until you open GrabLine.";
    paired = true;
  }
}

const STATUS_LABEL = {
  downloading: "Downloading",
  queued: "Queued",
  paused: "Paused",
  completed: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
  pending: "Pending",
};
const STATUS_COLOR = {
  completed: "var(--ok)",
  failed: "var(--warn)",
  cancelled: "var(--text3)",
  paused: "var(--text3)",
};

function showNotice(text) {
  const notice = document.getElementById("notice");
  notice.textContent = text;
  notice.hidden = !text;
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

// Send a link and let the button say what really happened.
async function sendFrom(button, message) {
  const label = button.textContent;
  button.disabled = true;
  button.textContent = "Sending…";
  showNotice("");
  const reply = await grablineSend(message);
  const sent = Boolean(reply) && reply.type !== "error";
  button.textContent = sent ? "Sent" : "Failed";
  button.classList.toggle("done", sent);
  if (!sent) {
    showNotice(
      reply?.notPaired
        ? "GrabLine is not connected to this browser, so the link was not sent."
        : `The link was not sent: ${reply?.message ?? "GrabLine did not answer"}`,
    );
  } else if (reply.appRunning === false) {
    showNotice("GrabLine is closed. The download starts when you open it.");
  }
  setTimeout(() => {
    button.disabled = false;
    button.textContent = label;
    button.classList.remove("done");
  }, 1600);
  return sent;
}

async function renderQuickActions(tab) {
  document.getElementById("open-app").addEventListener("click", () => {
    void openGrabLine();
  });
  const grabTab = document.getElementById("grab-tab");
  grabTab.addEventListener("click", async () => {
    if (!tab?.url) return;
    await sendFrom(grabTab, { cmd: "grab", url: tab.url, tabId: tab.id });
  });

  const input = document.getElementById("paste-url");
  const send = document.getElementById("paste-send");
  const submit = async () => {
    const url = input.value.trim();
    if (send.disabled || !url) return;
    if (!/^https?:\/\//i.test(url)) {
      showNotice("Paste a full link that starts with http:// or https://");
      return;
    }
    if (await sendFrom(send, { cmd: "grab", url })) input.value = "";
  };
  send.addEventListener("click", submit);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") void submit();
  });

  document.getElementById("open-settings").addEventListener("click", () => {
    void openGrabLine("settings");
  });
}

async function renderMediaList(tab) {
  const list = document.getElementById("media-list");
  const key = `tab:${tab.id}`;
  const stored = await api.storage.session.get(key);
  const all = stored[key] ?? [];
  if (!all.length) return;
  const items = [...all].sort((a, b) => (b.seenAt ?? 0) - (a.seenAt ?? 0)).slice(0, 6);
  list.textContent = "";
  for (const item of items) {
    const row = document.createElement("li");
    const kind = document.createElement("span");
    kind.className = "kind";
    kind.textContent = item.kind;
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = mediaName(item, tab);
    name.title = item.url;
    const size = document.createElement("span");
    size.className = "size";
    size.textContent = humanBytes(item.size);
    const grab = document.createElement("button");
    grab.textContent = "Download";
    grab.addEventListener("click", () => {
      void sendFrom(grab, {
        cmd: "grab",
        url: item.url,
        tabId: tab.id,
        title: mediaName(item, tab),
      });
    });
    row.append(kind, name, size, grab);
    list.appendChild(row);
  }
}

async function renderRecent() {
  const reply = await api.runtime.sendMessage({ cmd: "recent" });
  const jobs = reply?.jobs ?? [];
  if (!jobs.length) return;
  document.getElementById("recent-section").hidden = false;
  const list = document.getElementById("recent-list");
  list.textContent = "";
  for (const job of jobs) {
    const row = document.createElement("li");
    row.className = "recent-row";
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.addEventListener("click", () => void openGrabLine());
    row.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      void openGrabLine();
    });

    const top = document.createElement("div");
    top.className = "recent-top";
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = job.name || job.url;
    const state = document.createElement("span");
    state.className = "recent-status";
    state.textContent = STATUS_LABEL[job.status] ?? job.status;
    state.style.color = STATUS_COLOR[job.status] ?? "var(--accent)";
    top.append(name, state);

    const bar = document.createElement("div");
    bar.className = "bar";
    const fill = document.createElement("span");
    const pct =
      job.status === "completed"
        ? 100
        : job.total
          ? Math.round((job.downloaded / job.total) * 100)
          : 0;
    fill.style.width = `${pct}%`;
    if (STATUS_COLOR[job.status]) fill.style.background = STATUS_COLOR[job.status];
    bar.appendChild(fill);

    row.append(top, bar);
    list.appendChild(row);
  }
}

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

  const { hoverButtons = true } = await api.storage.local.get("hoverButtons");
  hover.checked = hoverButtons;
  const reflectHover = () => {
    overlay.disabled = images.disabled = !hover.checked;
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

  const hostname = tab?.url ? new URL(tab.url).hostname : null;
  if (!hostname) {
    overlay.disabled = true;
    return;
  }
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
  const ver = document.getElementById("ext-version");
  if (ver) ver.textContent = `v${api.runtime.getManifest().version}`;
  const tab = await activeTab();
  // Connected means the controls are ready; recent-job loading can be slow.
  await wireToggles(tab);
  await renderQuickActions(tab);
  await renderStatus();
  if (tab) await renderMediaList(tab);
  if (paired) await renderRecent();
})();
