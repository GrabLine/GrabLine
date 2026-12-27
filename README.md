<div align="center">

<a href="https://grabline.github.io/"><img src="docs/media/banner.png" width="100%" alt="GrabLine, the download manager that holds on. Files, video and torrents on Windows, macOS, Linux and Android." /></a>

# GrabLine: free, open source download manager

An alternative to Internet Download Manager (IDM) for Windows, macOS, Linux and Android.
No ads, no account, no tracking and no trial period.

[![Latest version][download-badge]][releases]
[![Downloads][count-badge]][releases]
[![CI][ci-badge]][ci]
[![License: AGPL-3.0][license-badge]][license]

**[Download][releases] · [Android app][android] · [Browser extension](#browser-extension) · [Website][website] · [Documentation](docs/README.md) · [Ask a question][discussions]**

<img src="docs/media/demo.gif" width="100%" alt="GrabLine downloading seven files at once, then showing its live dashboard" />

</div>

## Why GrabLine

- **Fast, and it doesn't lose your progress.** One file can use up to 32 connections. Downloads
  continue after a crash, a restart or a dropped connection.
- **One app for everything.** Ordinary files, video and audio from the many sites yt-dlp supports,
  torrents, FTP, SFTP, WebDAV and S3 all go into the same list.
- **Your phone and PC work together.** Scan a QR code once, then send a link from the phone to
  the PC and watch or pause it from either one. It stays on your own network.
- **It works from your browser.** A button on videos and audio, and one click for all the links or
  images on a page, in Firefox, Chrome, Edge and Brave.
- **It's yours.** Free and open source, with no ads, no account and no usage telemetry.

## Download

| System | Get | Or |
| --- | --- | --- |
| **Windows** 10 or 11, x64 | `Grabline-Setup-<version>.exe` | portable zip |
| **macOS**, Apple Silicon | `Grabline-<version>-applesilicon.dmg` | build from source |
| **Linux**, x86-64 | `grabline_<version>_amd64.deb` | AppImage or tarball |
| **Android** 8 or later | [GrabLine for Android][android] | universal APK |

All files are on the **[latest release][releases]**, or let the **[website][website]** pick the
right one. Then add the [browser extension](#browser-extension).

> The desktop builds are not code signed yet, so Windows or macOS may warn you the first time
> you open them. Every release has SHA-256 checksums; the [installation guide](docs/install.md)
> shows how to check them.

## Browser extension

<table>
  <tr>
    <td width="60%" valign="top">
      <p><b>GrabLine Connect</b> sends downloads from your browser to the app.</p>
      <p><a href="https://addons.mozilla.org/en-US/firefox/addon/grabline-connect/"><img src="https://img.shields.io/amo/v/grabline-connect?label=Firefox%20Add-ons&amp;color=2563EB" alt="GrabLine Connect on Firefox Add-ons" /></a></p>
      <ul>
        <li>Click the button on a video or audio player.</li>
        <li>Download a page, all its links or all its images.</li>
        <li>Send files you click in the browser to GrabLine.</li>
        <li>Follow your latest downloads without leaving the page.</li>
        <li>Press Alt+Shift+G to download the page you are on.</li>
      </ul>
      <p><b>Firefox:</b> add it from <a href="https://addons.mozilla.org/en-US/firefox/addon/grabline-connect/">Firefox Add-ons</a>.<br />
      <b>Chrome, Edge and Brave:</b> open GrabLine and follow <b>Browser Setup</b>.</p>
      <p>It needs the GrabLine app and sends your downloads only to that app on your computer. <a href="extension/README.md">More about the extension</a></p>
    </td>
    <td width="40%" valign="top"><img src="docs/screenshots/extension-popup.png" width="100%" alt="GrabLine Connect popup with buttons to download the page, all its links or all its images, and the videos found on it" /></td>
  </tr>
</table>

## Features

| Area | What you get |
| --- | --- |
| **Files** | Up to 32 connections per file, resume, automatic retries, mirrors and checksums |
| **Video and audio** | Choose the quality first; playlists, subtitles, chapters, trimming, conversion and sponsor skipping |
| **Torrents** | Magnet links, `.torrent` files, RSS feeds, watch folders, file selection and seeding limits |
| **Servers and cloud** | FTP, FTPS, SFTP, SCP, WebDAV and S3, plus public Google Drive and Dropbox links |
| **Queues** | Named queues with their own limits, night hours and order; speed limits overall, per download or per site |
| **Phones and PCs** | Send links between devices and control each one's downloads from the others |
| **Organising** | Categories, tags, notes, search, naming rules, duplicate finder and archive extraction |
| **Desktop** | Tray, notifications, shortcuts, light and dark themes, actions when a queue finishes and 14 languages |
| **Safety** | TLS and archive path checks, optional antivirus and VirusTotal scans, passwords kept in the system keyring |

FFmpeg and Deno are fetched the first time a video needs them. RAR and 7z extraction needs 7-Zip.

## Screenshots

<table>
  <tr>
    <td width="58%" valign="top"><img src="docs/screenshots/devices.png" width="100%" alt="Devices page showing a paired phone and its downloads" /><br /><sub>Your phone's downloads, on the PC</sub></td>
    <td width="42%" valign="top"><img src="docs/screenshots/quality.png" width="100%" alt="Choosing a video quality, subtitles and a clip range" /><br /><sub>Pick the quality before a video starts</sub></td>
  </tr>
  <tr>
    <td valign="top"><img src="docs/screenshots/queues.png" width="100%" alt="Queue manager with Movies, Games and Music queues" /><br /><sub>Queues with limits, night hours and order</sub></td>
    <td valign="top"><img src="docs/screenshots/dashboard.png" width="100%" alt="Dashboard with speed, volume and live graphs" /><br /><sub>Speed and totals, live</sub></td>
  </tr>
</table>

## Questions people ask

<details>
<summary><b>Is GrabLine really free?</b></summary>

Yes. There is no paid version, no trial and no ads. The source is here under the AGPL-3.0-or-later
license. If it helps you, you can [support it on Ko-fi][support].
</details>

<details>
<summary><b>How is it different from IDM?</b></summary>

It does the same main job, faster downloads you can resume and a button in the browser, but it is
free, open source and also runs on macOS, Linux and Android. It adds torrents, server folders and
sending downloads between your phone and PC.
</details>

<details>
<summary><b>Can it download videos?</b></summary>

Yes, through [yt-dlp](https://github.com/yt-dlp/yt-dlp), so what works depends on the site. GrabLine
does not get around DRM or paid access. Only download what you are allowed to.
</details>

<details>
<summary><b>Why does Windows or macOS warn me about it?</b></summary>

The desktop builds are not code signed yet. Download them only from this page or the
[website][website], and compare the SHA-256 checksum if you want to be sure.
</details>

<details>
<summary><b>What does it send over the internet?</b></summary>

Only what a download, an update check, a tool download or an integration you turned on needs.
There is no GrabLine server. Phones and PCs talk directly over your own network, encrypted, and
only after you pair them. See the [privacy policy](PRIVACY.md) and the
[security model](docs/security-model.md).
</details>

## Help and contribute

- **Stuck, or have an idea?** Ask in [Discussions][discussions].
- **Found a bug?** [Report it][issues] with your version and the steps.
- **Want to help?** Code, translations and documentation are welcome; start with
  [Contributing](CONTRIBUTING.md).
- **Found a security problem?** Report it privately through the [security policy](SECURITY.md).

If GrabLine is useful to you, a star helps other people find it.

## Documentation

| Start here | Details |
| --- | --- |
| [Install and update](docs/install.md) | Packages, checksums, pairing, backups and uninstall |
| [Using GrabLine](docs/usage.md) | Downloads, media, queues and every settings section |
| [Phones and PCs](docs/devices.md) | Pairing a phone, linking PCs, sending links and fixing connections |
| [Browser extension](extension/README.md) | Setup, what each part does and how to work on it |
| [Troubleshooting](docs/troubleshooting.md) | Pairing, failed transfers, tools, logs and bug reports |
| [Contributing](CONTRIBUTING.md) | Development setup, checks and pull requests |
| [Windows development](docs/windows-development.md) | PowerShell setup and isolated Windows testing |
| [Testing and coverage](docs/testing.md) | Reproduction commands, evidence and known coverage limits |
| [Architecture and learning](docs/learn-grabline.md) | Trace a URL through the app and browser bridge |
| [Release notes](docs/releases/README.md) | Current changes and historical notes |

The [documentation index](docs/README.md) also links packaging, performance,
security, privacy and store-publishing references.

## Run from source

Use **Python 3.12** to match CI. See [Contributing](CONTRIBUTING.md) for Linux
system libraries and additional development tools.

**Windows PowerShell**

```powershell
git clone https://github.com/GrabLine/GrabLine.git
Set-Location GrabLine
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m app
```

**Linux / macOS**

```sh
git clone https://github.com/GrabLine/GrabLine.git
cd GrabLine
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
python -m app
```

## License

[AGPL-3.0-or-later][license]. Dependencies keep their own licenses. FFmpeg and Deno are downloaded
separately, not bundled in the installers.

[releases]: https://github.com/GrabLine/GrabLine/releases/latest
[website]: https://grabline.github.io/
[android]: https://github.com/GrabLine/grabline-android
[issues]: https://github.com/GrabLine/GrabLine/issues
[support]: https://ko-fi.com/zain021xd
[license]: LICENSE
[ci]: https://github.com/GrabLine/GrabLine/actions/workflows/ci.yml
[download-badge]: https://img.shields.io/github/v/release/GrabLine/GrabLine?label=version&color=2563EB
[ci-badge]: https://img.shields.io/github/actions/workflow/status/GrabLine/GrabLine/ci.yml?branch=main&label=CI
[license-badge]: https://img.shields.io/badge/license-AGPL--3.0--or--later-2563EB
[discussions]: https://github.com/GrabLine/GrabLine/discussions
[count-badge]: https://img.shields.io/github/downloads/GrabLine/GrabLine/total?label=downloads&color=2563EB
