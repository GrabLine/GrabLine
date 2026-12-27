// GrabLine Connect - the apps' own outline icons (app/ui/icons.py: 16 grid,
// 1.5 stroke, "|" between paths). Copy a changed path from there, never redraw.
(() => {
  const PATHS = {
    "download": "M8 2v8|M5 7l3 3 3-3|M3 13h10",
    "link": "M6.5 9.5l3-3|M7 4.5l1.8-1.8a3.2 3.2 0 014.5 4.5L11.5 9|M9 11.5l-1.8 1.8a3.2 3.2 0 01-4.5-4.5L4.5 7",
    "globe": "M8 2a6 6 0 100 12A6 6 0 008 2z|M2 8h12|M8 2c-1.8 1.6-1.8 10.4 0 12M8 2c1.8 1.6 1.8 10.4 0 12",
    "settings": "M2 5h6|M11 5h3|M9.5 6.5a1.5 1.5 0 100-3 1.5 1.5 0 000 3z|M2 11h3|M8 11h6|M6.5 12.5a1.5 1.5 0 100-3 1.5 1.5 0 000 3z",
    "open": "M12 9v3a1 1 0 01-1 1H4a1 1 0 01-1-1V5a1 1 0 011-1h3|M9 3h4v4|M13 3L7 9",
    "check": "M3 8.5L6.5 12 13 4",
    "cancel": "M4 4l8 8|M12 4l-8 8",
    "queue": "M2 4h12|M2 8h8|M2 12h10",
    "t-video": "M2 5a1 1 0 011-1h7a1 1 0 011 1v6a1 1 0 01-1 1H3a1 1 0 01-1-1V5z|M11 7l3-2v6l-3-2",
    "t-audio": "M9 4v8|M6 6v4|M3 7v2|M12 5v6",
    "t-image": "M2 4a1 1 0 011-1h10a1 1 0 011 1v8a1 1 0 01-1 1H3a1 1 0 01-1-1V4z|M2 10l3-3 3 3 2-2 3 4",
    "t-document": "M4 2h6l4 4v8a1 1 0 01-1 1H4a1 1 0 01-1-1V3a1 1 0 011-1z|M10 2v4h4|M5 8h6|M5 11h4",
    "t-archive": "M5 2h6l3 3v9a1 1 0 01-1 1H4a1 1 0 01-1-1V3a1 1 0 011-1z|M7 2v4|M9 2v4|M7 6h2",
    "t-program": "M2 4a1 1 0 011-1h10a1 1 0 011 1v8a1 1 0 01-1 1H3a1 1 0 01-1-1V4z|M5 8l2-2 2 2|M9 8l2 2",
  };
  const SVGNS = "http://www.w3.org/2000/svg";

  function icon(name) {
    const svg = document.createElementNS(SVGNS, "svg");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("class", "icon");
    svg.setAttribute("aria-hidden", "true");
    for (const d of (PATHS[name] ?? PATHS.download).split("|")) {
      const path = document.createElementNS(SVGNS, "path");
      path.setAttribute("d", d);
      svg.appendChild(path);
    }
    return svg;
  }

  // Which drawing stands for a file, as in the apps' lists.
  const TYPES = [
    ["t-video", /\.(mp4|mkv|webm|mov|avi|m4v|ts|m3u8|mpd)$/i],
    ["t-audio", /\.(mp3|m4a|flac|wav|ogg|opus|aac)$/i],
    ["t-image", /\.(jpe?g|png|gif|webp|avif|bmp|svg)$/i],
    ["t-archive", /\.(zip|rar|7z|tar|gz|xz|iso)$/i],
    ["t-program", /\.(exe|msi|dmg|apk|deb|rpm|appimage)$/i],
    ["t-document", /\.(pdf|docx?|xlsx?|pptx?|epub|txt|vtt|srt)$/i],
  ];
  function iconForName(name) {
    return TYPES.find(([, pattern]) => pattern.test(name ?? ""))?.[0] ?? "download";
  }

  globalThis.grablineIcons = { icon, iconForName };
})();
