# GrabLine Connect

The browser extension for GrabLine. It finds videos and files on a page and sends
them to the GrabLine app, which downloads them. To use it, start with the
[installation guide](../docs/install.md#browser-extension).

<img src="../docs/screenshots/extension-popup.png" width="340" alt="The GrabLine Connect popup listing videos, audio and subtitles found on a page, with recent downloads" />

The popup has three tabs, like the phone app. **This page** downloads the page, all
its links or images, a pasted link, or any media found on it. **Downloads** shows
the latest downloads and their live progress. **Settings** holds the takeover,
page-button and progress switches.

## Install and pair

**Firefox:** use the signed
[Mozilla Add-ons listing](https://addons.mozilla.org/en-US/firefox/addon/grabline-connect/).
For temporary development testing, select `extension/manifest.json` in Firefox's
temporary-add-on loader. A temporary add-on is removed when Firefox restarts.

**Chromium development:** open the browser's extension manager, enable Developer
mode and load this repository's `extension/` folder. The source manifest contains
a key for a stable unpacked identity. Store-targeted release ZIPs omit that key,
so unpacking a store ZIP is not equivalent to loading this source folder.

In the desktop app, open Settings, Browser Integration and click **Pair browsers**.
To pair a source checkout, run this from its Python environment:

```sh
python -m app.native_host.install
```

This changes which copy of GrabLine the browser talks to. Do not move that copy
afterwards, and reload the extension after you edit it. The app only answers
extensions on its allow-list. Never open that list to every extension.

The popup shows the connection:

- **Connected**: the app is open.
- **App is closed**: paired, but the app is not running. Links you send wait until
  you open it. Files you click are downloaded by the browser as usual.
- **Not connected**: the browser cannot find GrabLine. Pair it again.

## Actions and preferences

- Popup: open GrabLine or its settings, download this page, all links or all
  images, paste a URL, detected media, and the latest downloads with live progress.
- Keyboard: Alt+Shift+G downloads the current page. Browsers let you change it on
  their extension shortcuts page.
- Hover: video/audio buttons, opt-in image buttons, master/per-site switches,
  four corner positions and progress display.
- Context menu: send a link/image/media/page or selected URLs; collect images
  or links into the app's selection dialog before Download All. The toolbar icon
  shows OK when it worked and a red ! when it did not.
- Media discovery: list response-derived files and HLS/DASH streams for the tab.
  A protected or expired stream may be listed and still fail to download.

## Download takeover

Takeover is on by default and can be disabled in the popup.

| Browser | Behaviour |
| --- | --- |
| Chromium | Pauses the browser's download and hands it to the app. If the app fails, the browser carries on with it. |
| Firefox | Hands the file to the app before the browser starts it. After that, retries happen in the app. |

These always stay in the browser: files a page makes itself (blobs), files sent
after a form (POST), exports from AI assistants, and sites with a browser check
such as Cloudflare. If the app is closed or refuses a file, the browser
downloads it. Test this in a real browser, not only with a simulated API.

## How the bridge works

1. The page button, popup or right-click menu tells `background.js`.
2. `background.js` sends JSON to the native host over Native Messaging (stdio).
3. The native host checks it and adds it to the `handoffs` table in SQLite.
4. The app picks it up, shows Download Info and adds it to the queue.

Nothing listens on a local port. The native host checks each message's size, link
type, fields and headers. Progress and the latest downloads come from the app's
database. While a download runs, the background script asks for its status.
See [Privacy](../PRIVACY.md) for cookies and retained local request headers.

## Site modules

Shared button machinery lives in `content/sites/button.js`. Dedicated selectors
and canonical URL logic are in:

| Module | Target |
| --- | --- |
| `youtube.js` | Watch pages, thumbnails, Shorts and YouTube Music |
| `vimeo.js` | Video links and supported player embeds |
| `x.js` | Video tweet permalinks |
| `soundcloud.js` | Track titles and the current player |
| `instagram.js` | Supported post/reel permalinks |
| `reddit.js` | Post media, including supported open Shadow DOM |
| `dailymotion.js` | Video links and supported player frames |

The generic overlay handles HTML5 media, permitted frames and open Shadow DOM.
Browsers block extensions on some of their own pages. A site can also change its
pages, ask for an account or block a region, so test on the live site too.

## Verify a change

From the repository root:

```sh
deno test --allow-read extension/test
```

The Deno suite tests isolated JavaScript logic. Real browser/GUI cases live in
the [Windows QA harness](../scripts/windows_qa/README.md): popup actions,
preferences/restarts, collections, overlays, takeover, recovery and progress.
Use disposable profiles with a matching app/native-host database and fresh
fixture URLs. Inspect console/worker logs, jobs and final file hashes.

An actual toolbar popup and `chrome-extension://.../popup/popup.html` opened
as a tab are separate testing levels. Keep Firefox and Chromium results separate.
The [testing guide](../docs/testing.md) records release evidence and limits.

## Package and publish

```sh
python scripts/package_extension.py --out dist
```

The script makes a ZIP for Chrome and one for Firefox, each with its own manifest.
The Firefox ZIP is not signed until Mozilla accepts it. Before publishing, check
that the extension's ID is on the app's allow-list and test pairing.
See the [store listing kit](../docs/store-listing.md) and
[release process](../RELEASING.md).
