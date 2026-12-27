// The popup's small rules: what counts as a link, what a row says, and that its
// icons are still the desktop app's.
import { assertEquals } from "./harness.js";

const read = (path) => Deno.readTextFile(new URL(path, import.meta.url));
const popup = await read("../popup/popup.js");
const background = await read("../background.js");

function slice(source, from, to) {
  return source.slice(source.indexOf(from), source.indexOf(to));
}

Deno.test("a typed address becomes a link, other text does not", () => {
  const asLink = new Function(
    slice(popup, "function asLink", "async function renderQuickActions") + "return asLink;",
  )();
  assertEquals(asLink(" https://a.example/x.zip "), "https://a.example/x.zip");
  assertEquals(asLink("www.a.example/x.zip"), "https://www.a.example/x.zip");
  assertEquals(asLink("a.example"), "https://a.example");
  for (const text of ["hello", "two words.com", "magnet:?xt=urn:btih:1", "javascript:alert(1)", ""]) {
    assertEquals(asLink(text), null, text);
  }
});

Deno.test("sizes and percent describe the download as it is", () => {
  const { sizeText, percentOf } = new Function(
    "humanBytes",
    slice(popup, "function percentOf", "function recentRow") + "return { sizeText, percentOf };",
  )((n) => (n ? `${n} B` : ""));
  assertEquals(sizeText({ status: "downloading", downloaded: 5, total: 10 }), "5 B of 10 B");
  assertEquals(sizeText({ status: "completed", downloaded: 10, total: 10 }), "10 B");
  assertEquals(sizeText({ status: "queued", downloaded: 0, total: null }), "");
  assertEquals(percentOf({ downloaded: 5, total: 10 }), 50);
  assertEquals(percentOf({ downloaded: 5, total: null }), null);
});

function collector(page, native) {
  const api = {
    tabs: { sendMessage: page },
    runtime: { sendNativeMessage: native },
    storage: { session: { set: async () => {} } },
  };
  return new Function(
    "api", "HOST_NAME",
    slice(background, "async function sendCollection", "// A right-click or a shortcut") +
      "return sendCollection;",
  )(api, "host");
}

Deno.test("collecting links says why nothing was sent", async () => {
  const tab = { id: 1, url: "https://a.example/" };
  const unreadable = collector(async () => { throw new Error("no receiver"); });
  assertEquals((await unreadable(tab, "collectLinks", "links")).type, "error");
  const empty = collector(async () => ({ urls: [] }));
  assertEquals((await empty(tab, "collectLinks", "links")).reason, "No links found here.");
  const unpaired = collector(async () => ({ urls: ["https://a.example/1"] }), async () => {
    throw new Error("no host");
  });
  assertEquals((await unpaired(tab, "collectLinks", "links")).notPaired, true);
  const sent = collector(async () => ({ urls: ["https://a.example/1"] }), async () => ({
    type: "queued", count: 1,
  }));
  assertEquals((await sent(tab, "collectLinks", "links")).count, 1);
});

Deno.test("the popup's icons are the desktop app's drawings", async () => {
  const icons = await read("../popup/icons.js");
  const app = (await read("../../app/ui/icons.py")).replace(/"\s*\n\s*"/g, "");
  const drawn = [...icons.matchAll(/^    "([\w-]+)": "([^"]+)",$/gm)];
  assertEquals(drawn.length > 10, true);
  for (const [, name, path] of drawn) assertEquals(app.includes(path), true, name);
});
