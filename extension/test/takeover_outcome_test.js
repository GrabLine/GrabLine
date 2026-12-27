import { assertEquals } from "./harness.js";

const background = (await Deno.readTextFile(new URL("../background.js", import.meta.url))).replaceAll("\r\n", "\n");
const popup = (await Deno.readTextFile(new URL("../popup/popup.js", import.meta.url))).replaceAll("\r\n", "\n");

// The takeover monitor on its own, with one paused browser download (id 5).
function monitor(replies) {
  const start = background.indexOf("const pendingTakeovers = new Map()");
  const end = background.indexOf("\n}\n", background.indexOf("async function pollTakeovers")) + 3;
  const calls = [];
  const delays = [];
  const api = {
    storage: { session: { get: async () => ({}), set: async () => {} } },
    runtime: {
      sendNativeMessage: async () => {
        const reply = replies.shift();
        if (!reply) throw new Error("host gone");
        return reply;
      },
    },
    downloads: {
      cancel: async () => calls.push("cancel"),
      erase: async () => calls.push("erase"),
      resume: async () => calls.push("resume"),
      search: async () => [{ paused: false }],
    },
  };
  const { pendingTakeovers, pollTakeovers } = new Function(
    "api", "HOST_NAME", "showBrowserDownload", "setTimeout", "clearTimeout",
    background.slice(start, end) + "return { pendingTakeovers, pollTakeovers };",
  )(api, "host", async () => {}, (_fn, delay) => delays.push(delay), () => {});
  pendingTakeovers.set(5, { url: "u", previousJobId: 1, startedAt: Date.now() });
  return { calls, delays, pendingTakeovers, pollTakeovers };
}
const job = (status) => ({ appRunning: true, jobs: [{ id: 2, url: "u", status }] });

Deno.test("a download cancelled in GrabLine does not start again in the browser", async () => {
  const run = monitor([job("cancelled")]);
  await run.pollTakeovers();
  assertEquals(run.calls, ["cancel", "erase"]);
  assertEquals(run.pendingTakeovers.size, 0);
});

Deno.test("a download removed in GrabLine does not start again in the browser", async () => {
  const run = monitor([job("downloading"), { appRunning: true, jobs: [] }]);
  await run.pollTakeovers();
  assertEquals(run.calls, []);
  await run.pollTakeovers();
  assertEquals(run.calls, ["cancel", "erase"]);
});

Deno.test("closing GrabLine mid-download does not start a second copy", async () => {
  const closed = { ...job("paused"), appRunning: false };
  const run = monitor([job("downloading"), closed, null, job("completed")]);
  for (let i = 0; i < 3; i++) await run.pollTakeovers();
  assertEquals(run.calls, []);
  assertEquals(run.delays.at(-1), 30_000);
  await run.pollTakeovers();
  assertEquals(run.calls, ["cancel", "erase"]);
});

Deno.test("a download GrabLine never took or that failed goes back to the browser", async () => {
  for (const reply of [{ appRunning: false, jobs: [] }, null, job("failed")]) {
    const run = monitor([reply]);
    await run.pollTakeovers();
    assertEquals(run.calls, ["resume"]);
  }
});

function popupParts(reply) {
  const start = popup.indexOf("function showNotice");
  const end = popup.indexOf("async function renderQuickActions");
  const notice = { textContent: "", hidden: true, scrollIntoView() {} };
  const window = { closed: false, close() { this.closed = true; } };
  const parts = new Function(
    "byId", "grablineSend", "window", "setTimeout", "icon",
    popup.slice(start, end) + "return { openGrabLine, sendFrom };",
  )(() => notice, async () => reply, window, () => {}, (name) => name);
  return { ...parts, notice, window };
}
const newButton = () => ({
  childNodes: ["Send"],
  disabled: false,
  classList: { contains: () => false, add() {}, remove() {} },
  replaceChildren(...nodes) { this.childNodes = nodes; },
});

Deno.test("the popup says Sent only when GrabLine took the link", async () => {
  for (const [reply, label, hidden] of [
    [{ type: "queued", appRunning: true }, "Sent", true],
    [{ type: "queued", appRunning: false }, "Sent", false],
    [{ type: "error", message: "no" }, "Not sent", false],
    [null, "Not sent", false],
  ]) {
    const { sendFrom, notice } = popupParts(reply);
    const button = newButton();
    assertEquals(await sendFrom(button, {}), label === "Sent");
    assertEquals([button.childNodes[0], notice.hidden], [label, hidden]);
  }
});

Deno.test("Open GrabLine closes the popup only when it worked", async () => {
  for (const [reply, closed] of [
    [{ type: "ok", appRunning: true }, true],
    [{ type: "ok", starting: true }, true],
    [{ type: "ok", appRunning: false }, false],
    [null, false],
  ]) {
    const { openGrabLine, window, notice } = popupParts(reply);
    await openGrabLine();
    assertEquals([window.closed, notice.hidden], [closed, closed]);
  }
});
