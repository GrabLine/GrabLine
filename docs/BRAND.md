# GrabLine brand

The desktop app, the website (grabline.github.io) and the Android app share
these tokens. The source of truth is the logo (`app/ui/assets/logo.png`, exactly `#2563EB`).
In code they live in `app/ui/design.py`.

| Token | Light | Dark |
| --- | --- | --- |
| Brand blue (fills, buttons) | `#2563EB` | `#2563EB` |
| Hover / pressed | `#1D4ED8` | `#1D4ED8` |
| Accent text (links, selected tab) | `#1D4ED8` | `#86AAFF` |
| Background | `#F3F5F9` | `#07090E` |
| Surface / panel | `#FFFFFF` | `#121821` |
| Sidebar | `#EAEEF4` | `#0C1018` |
| Border | `#DBE0EA` | `#1E2736` |
| Text | `#161B24` | `#E8EEF8` |
| Muted text | `#4B5563` | `#A4B0C4` |
| Waiting | `#4B6BB0` | `#6B93E8` |
| Paused, cancelled | `#666C76` | `#8B95A7` |
| Completed | `#17783F` | `#3FB950` |
| Failed | `#CF222E` | `#F85149` |

- Fonts: IBM Plex Sans for UI text, IBM Plex Mono for numbers, sizes and
  speeds (SIL OFL 1.1, bundled in `app/ui/assets/fonts/`).
- Radius: sm 4, md 6 (buttons, inputs, cards), lg 8, pill 999.
- Icon: `app/ui/assets/logo.png`.
- Icons: outlines, 1.5 stroke on a 16 grid, round caps (`app/ui/icons.py`).
- Status: a coloured dot plus the word. Never colour alone.
- Headings and captions: sentence case, never all capitals.
- Main actions carry their name. An icon on its own is only for a small window
  and always has a tooltip.
- Same words in both apps: "Add a link", "Completed", "Waiting to start".

The Android app uses the same tokens.
