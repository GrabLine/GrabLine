# GrabLine Connect store listing kit

Reviewed against extension version **1.34.3**, 27 December 2026. This is a submission
reference, not a claim that every store currently publishes that version. Verify
the live listing and current store requirements before each submission.

## Build and identity

```sh
python scripts/package_extension.py --out dist
```

The script emits Chrome/Firefox ZIPs with their respective manifests. They are
unminified and omit development tests/docs. Firefox signing and store publication
are separate operations. The source manifest's pinned unpacked Chromium key is
removed from store packages; verify the actual store-assigned identity against
`CHROME_EXTENSION_IDS` in `app/native_host/__init__.py` before shipping a desktop
host. Never relax the allow-list to accept arbitrary extensions.

| Field | Value |
| --- | --- |
| Name | GrabLine Connect |
| Homepage | https://grabline.github.io/ |
| Source / support | https://github.com/GrabLine/GrabLine |
| Privacy policy | https://github.com/GrabLine/GrabLine/blob/main/PRIVACY.md |
| Firefox identity | `grabline@grabline.dev` |
| Existing Firefox listing | https://addons.mozilla.org/en-US/firefox/addon/grabline-connect/ |

## Suggested listing text

**Summary:** Send videos, files and links from Firefox to GrabLine, the free
download manager for Windows, macOS and Linux. Download a video, a whole page, all its
links or all its images. Needs the free GrabLine app.

**Description:**

> Send videos, files and links from Firefox to GrabLine, the free and open-source download manager for Windows, macOS and Linux.
>
> You need the free GrabLine app on your computer: https://grabline.github.io
>
> What you can do
> • Hover over a video or audio player and click the GrabLine button
> • Right-click any link, image, video or page and choose "Download with GrabLine"
> • Open the toolbar popup to download the page, all its links or all its images
> • See the video and audio files found on the page, and pick one
> • Follow your latest downloads with live progress
> • Press Alt+Shift+G to download the page you are on
>
> Files you click in Firefox can go straight to GrabLine while the app is open. This is on by default, and you can switch it off in the popup's Settings. If GrabLine is closed, Firefox downloads as usual.
>
> On YouTube and many other video sites, the app lets you choose the quality, save only the audio, or add subtitles. Other files download in several parts at once, and can be paused and resumed.
>
> How to connect it
> 1. Install GrabLine from https://grabline.github.io and open it.
> 2. Go to Settings, Browser Integration, and click Pair browsers.
> 3. Open the GrabLine popup in Firefox. It should say Connected.
>
> Your privacy
> The add-on passes the page address, page title, the link and, when a download needs them, that site's cookies to the GrabLine app on your own computer. Nothing is sent to the developers. There are no accounts, ads or tracking.
>
> GrabLine does not bypass copy protection (DRM) or paywalls. Only download what you have the right to.

## Data shown at install (Firefox)

Mozilla's policies count data handed to a native application as transmission, even
though it stays on the computer. The manifest therefore declares
`browsingActivity` (page and download addresses) and `websiteContent` (page titles,
links and matching cookies), never `none`. Existing users are asked to accept them
when they update.

## Permission justifications

Use the **generated target manifest**, not the cross-browser source manifest,
when completing store forms:

| Permission | Purpose |
| --- | --- |
| `nativeMessaging` | Send handoffs to the local app and read its status |
| `contextMenus` | Download and collection actions from genuine context menus |
| `storage` | Preferences, per-tab media and recovery state |
| `alarms` | Scheduled background/recovery work |
| `webRequest` and `<all_urls>` | Detect media responses and eligible handoff context |
| `webRequestBlocking`, Firefox only | Intercept eligible downloads before a browser item is created |
| `downloads` | Observe/manage browser downloads and takeover fallback |
| `downloads.shelf` / `downloads.ui`, Chromium only | Control download UI where the browser exposes it |
| `cookies` | Include matching session context when handing selected downloads to the app |
| `tabs` | Current page URL/title and per-tab media/actions |
| `commands` (no prompt) | Alt+Shift+G downloads the current page |
| Content scripts on permitted sites | Hover buttons and page image/link collection |

Data sent through the host remains local at handoff; the desktop app then makes
the requested transfer/service connections. Disclose cookie/URL handling using
[PRIVACY.md](../PRIVACY.md), not an absolute “no data access” statement.

## Reviewer notes and final checks

Reviewers need the desktop app or a Python 3.12 source environment. Follow
[Contributing](../CONTRIBUTING.md), run `python -m app.native_host.install`, launch
the app and load the matching extension. An unpaired popup without that native
counterpart is expected. Packaging performs no source minification.

Before submission, verify actual permissions/IDs, pairing, takeover and browser
recovery, popup/media actions, and the published privacy URL. Capture current
screenshots at the store's requested dimensions and supply any required developer
account/listing fields. See [extension testing](../extension/README.md#verify-a-change)
and [release instructions](../RELEASING.md). Do not claim store approval or live-site
certification from package generation alone.
