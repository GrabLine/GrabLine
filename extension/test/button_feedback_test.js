// The hover button reacts to a click at once, and a second click while the
// first is still on its way does not start a second download.
import { assertEquals, load } from "./harness.js";

const page = await load("../content/lib/button-kit.js", {
  document: { createElement: () => ({ style: {} }) },
});
page.chrome = { runtime: { getURL: (path) => path } };
const { startWorking, resetButton } = page.grablineButtonKit;

const fakeButton = () => ({ style: {}, replaceChildren() {} });

Deno.test("a second click while the first is under way is ignored", () => {
  const button = fakeButton();
  assertEquals(startWorking(button), true);
  assertEquals(button.style.cursor, "progress");
  assertEquals(startWorking(button), false);
});

Deno.test("the button can be used again once it is reset", () => {
  const button = fakeButton();
  startWorking(button);
  resetButton(button);
  assertEquals(button.style.opacity, "1");
  assertEquals(startWorking(button), true);
});
