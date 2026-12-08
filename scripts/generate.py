#!/usr/bin/env python3
"""Generate the terminal-style GitHub profile card (dark.svg + light.svg).

Run by .github/workflows/profile.yml every day. Reads profile.json, pulls live
stats from the GitHub GraphQL API, turns the GitHub avatar into ASCII art and
writes the SVGs into the output folder.

    python scripts/generate.py --out dist            # live data (needs GH_TOKEN)
    python scripts/generate.py --out dist --mock     # offline preview
"""
import argparse
import base64
import datetime as dt
import io
import json
import math
import os
import sys
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parent.parent
W = 800
MONO = "'Consolas', 'Menlo', 'DejaVu Sans Mono', 'JetBrains Mono', monospace"
SANS = "'Inter Tight', 'Inter', 'Segoe UI', sans-serif"
RAMP = " `.-':_,^=;><+!rc*/z?sLTv)J7(|Fi{C}fI31tlu[neoZ5Yxjya]2ESwqkP6h9d4VpOGbUAKXHm8RD#$Bg0MNWQ%&@"

THEMES = {
    "dark": dict(bg="#060606", panel="#060606", stroke="#252525", corner="#c5ff4a",
                 title="#e5e5e5", accent="#c5ff4a", muted="#7a7a7a", rule="#3d444d",
                 head="#58a6ff", key="#ffa657", dots="#484f58", val="#c9d1d9", num="#79c0ff",
                 term_top="#060606", term_bot="#0d1117", prompt="#7d8590", ascii="#c5ff4a",
                 card_bg="#111418", card_text="#e5e5e5"),
    "light": dict(bg="#ffffff", panel="#ffffff", stroke="#d0d7de", corner="#4d7c0f",
                  title="#1f2328", accent="#4d7c0f", muted="#656d76", rule="#d0d7de",
                  head="#0969da", key="#bc4c00", dots="#afb8c1", val="#1f2328", num="#0550ae",
                  term_top="#f6f8fa", term_bot="#ffffff", prompt="#656d76", ascii="#2f5200",
                  card_bg="#fbfbf7", card_text="#1f2328"),
}

LANG_COLORS = {
    "Python": "#3572A5", "Jupyter Notebook": "#DA5B0B", "JavaScript": "#f1e05a",
    "TypeScript": "#3178c6", "HTML": "#e34c26", "CSS": "#663399", "C++": "#f34b7d",
    "C": "#555555", "Java": "#b07219", "Go": "#00ADD8", "Rust": "#dea584", "Shell": "#89e051",
    "MATLAB": "#e16737", "R": "#198CE7", "Kotlin": "#A97BFF", "Dart": "#00B4AB",
    "TeX": "#3D6117", "SCSS": "#c6538c", "Vue": "#41b883", "PHP": "#4F5D95", "C#": "#178600",
}
FALLBACK_COLORS = ["#c5ff4a", "#a371f7", "#ff7b72", "#d2a8ff", "#56d4dd"]


# --------------------------------------------------------------------------- data
def gql(query, variables, token):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}", "User-Agent": "profile-card"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.load(r)
    if out.get("errors"):
        raise RuntimeError(out["errors"])
    return out["data"]


def fetch_stats(user, token):
    q = """query($login:String!,$cursor:String){ user(login:$login){
      createdAt followers{totalCount}
      contributionsCollection{ contributionYears }
      repositories(first:100, after:$cursor, ownerAffiliations:OWNER, privacy:PUBLIC, isFork:false){
        totalCount pageInfo{hasNextPage endCursor}
        nodes{ stargazerCount languages(first:10, orderBy:{field:SIZE,direction:DESC}){ edges{size node{name}} } } } } }"""
    stars, langs, cursor, data = 0, {}, None, None
    while True:
        u = gql(q, {"login": user, "cursor": cursor}, token)["user"]
        data = data or u
        for repo in u["repositories"]["nodes"]:
            stars += repo["stargazerCount"]
            for e in repo["languages"]["edges"]:
                langs[e["node"]["name"]] = langs.get(e["node"]["name"], 0) + e["size"]
        page = u["repositories"]["pageInfo"]
        if not page["hasNextPage"]:
            break
        cursor = page["endCursor"]

    commits = 0
    for year in data["contributionsCollection"]["contributionYears"]:
        cq = """query($login:String!,$from:DateTime!,$to:DateTime!){ user(login:$login){
          contributionsCollection(from:$from,to:$to){ totalCommitContributions restrictedContributionsCount } } }"""
        c = gql(cq, {"login": user, "from": f"{year}-01-01T00:00:00Z",
                     "to": f"{year}-12-31T23:59:59Z"}, token)["user"]["contributionsCollection"]
        commits += c["totalCommitContributions"] + c["restrictedContributionsCount"]

    return dict(created=data["createdAt"], followers=data["followers"]["totalCount"],
                repos=data["repositories"]["totalCount"], stars=stars, commits=commits, langs=langs)


def fetch_avatar(user):
    try:
        req = urllib.request.Request(f"https://github.com/{user}.png?size=460",
                                     headers={"User-Agent": "profile-card"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return Image.open(io.BytesIO(r.read())).convert("RGB")
    except Exception as exc:  # keep going with a placeholder
        print(f"avatar download failed: {exc}", file=sys.stderr)
        return placeholder_avatar()


def placeholder_avatar():
    img = Image.new("RGB", (400, 400), (28, 30, 34))
    d = ImageDraw.Draw(img)
    d.ellipse((120, 60, 280, 240), fill=(205, 170, 140))
    d.pieslice((110, 40, 290, 200), 180, 360, fill=(40, 30, 25))
    d.ellipse((60, 250, 340, 520), fill=(70, 90, 140))
    d.ellipse((160, 130, 178, 148), fill=(30, 20, 20))
    d.ellipse((222, 130, 240, 148), fill=(30, 20, 20))
    d.arc((165, 160, 235, 210), 20, 160, fill=(120, 50, 50), width=5)
    return img.filter(ImageFilter.GaussianBlur(2))


def uptime(created_iso, today):
    start = dt.date.fromisoformat(created_iso[:10])
    months = (today.year - start.year) * 12 + today.month - start.month
    if today.day < start.day:
        months -= 1
    anchor_y, anchor_m = start.year + (start.month - 1 + months) // 12, (start.month - 1 + months) % 12 + 1
    try:
        anchor = dt.date(anchor_y, anchor_m, start.day)
    except ValueError:
        anchor = dt.date(anchor_y, anchor_m, 28)
    days = (today - anchor).days
    y, m = divmod(months, 12)
    parts = [f"{y} year{'s' * (y != 1)}"] if y else []
    if m or y:
        parts.append(f"{m} month{'s' * (m != 1)}")
    parts.append(f"{days} day{'s' * (days != 1)}")
    return ", ".join(parts)


# --------------------------------------------------------------------------- svg bits
def corners(w, t):
    return (f'<text x="6" y="14" font-family="{MONO}" font-size="10" fill="{t["corner"]}">+</text>'
            f'<text x="{w - 12}" y="14" font-family="{MONO}" font-size="10" fill="{t["corner"]}">+</text>')


def panel(x, y, w, h, t, body):
    return (f'<g transform="translate({x}, {y})"><rect width="{w}" height="{h}" fill="{t["panel"]}" '
            f'stroke="{t["stroke"]}" stroke-width="1"/>{corners(w, t)}{body}</g>')


def tline(y, spans):
    inner = "".join(f'<tspan fill="{c}">{escape(s)}</tspan>' for s, c in spans)
    return f'<text x="12" y="{y}" font-family="{MONO}" xml:space="preserve" font-size="14">{inner}</text>'


def kv(key, val, width, t, val_color=None):
    left = f". {key}: "
    dots = max(2, width - len(left) - len(val) - 1)
    return [(left, t["key"]), ("." * dots, t["dots"]), (" " + val, val_color or t["val"])]


def section(title, width, t):
    return [("─", t["rule"]), (f" {title} ", t["head"]), ("─" * (width - len(title) - 3), t["rule"])]


def ascii_art(img, cols, rows, invert):
    # smooth busy backgrounds, then equalize so the face carries the contrast
    g = ImageOps.grayscale(img)
    g = ImageOps.fit(g, (cols * 4, rows * 4), method=Image.LANCZOS, centering=(0.5, 0.4))
    g = g.filter(ImageFilter.MedianFilter(5))
    g = ImageOps.equalize(g)
    g = ImageEnhance.Contrast(g).enhance(1.3)
    g = g.resize((cols, rows), Image.LANCZOS)
    px = g.load()
    n = len(RAMP) - 1
    lines = []
    for r in range(rows):
        row = []
        for c in range(cols):
            v = px[c, r] / 255.0
            if invert:
                v = 1 - v
            v = max(0.0, (v - 0.18) / 0.82)
            row.append(RAMP[int(round((v ** 1.3) * n))])
        lines.append("".join(row))
    return lines


def portrait(user, name, img, t, invert, w=296, h=336):
    vw, vh = 370, 420
    top, bottom = 37, vh - 52
    cols = 104
    char_w = 330 / cols
    rows = int((bottom - top) / (char_w * 1.42))
    lh = (bottom - top) / rows
    art = ascii_art(img, cols, rows, invert)
    step = 0.05
    out = [f'<svg x="0" y="0" width="{w}" height="{h}" viewBox="0 0 {vw} {vh}" preserveAspectRatio="xMidYMid meet" '
           f'font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">',
           f'<defs><linearGradient id="pbg-{invert}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{t["term_top"]}"/>'
           f'<stop offset="1" stop-color="{t["term_bot"]}"/></linearGradient></defs>',
           f'<rect width="{vw}" height="{vh}" rx="12" fill="url(#pbg-{invert})"/>',
           f'<rect x="0.5" y="0.5" width="{vw - 1}" height="{vh - 1}" rx="12" fill="none" stroke="{t["stroke"]}"/>',
           f'<line x1="0" y1="30" x2="{vw}" y2="30" stroke="{t["stroke"]}"/>',
           '<circle cx="20" cy="15" r="5" fill="#ff5f56"/><circle cx="36" cy="15" r="5" fill="#ffbd2e"/>'
           '<circle cx="52" cy="15" r="5" fill="#27c93f"/>',
           f'<text x="72" y="19" fill="{t["prompt"]}" font-size="11">{user}@github: ~$ ./portrait.sh</text>']
    for i, line in enumerate(art):
        y0 = top + i * lh
        b = f"{i * step:.2f}s"
        out.append(f'<clipPath id="r{invert}-{i}"><rect x="20" y="{y0:.1f}" height="{lh + 0.2:.1f}" width="0">'
                   f'<animate attributeName="width" from="0" to="330" begin="{b}" dur="{step}s" fill="freeze"/></rect></clipPath>'
                   f'<g clip-path="url(#r{invert}-{i})"><text xml:space="preserve" x="20" y="{y0 + lh * 0.78:.1f}" '
                   f'fill="{t["ascii"]}" font-size="{lh * 0.86:.2f}" textLength="330" lengthAdjust="spacing">{escape(line)}</text></g>')
    end = len(art) * step
    py = vh - 24
    out.append(f'<line x1="0" y1="{vh - 46}" x2="{vw}" y2="{vh - 46}" stroke="{t["stroke"]}"/>')
    prompt = f"{user}@github:~$ whoami "
    cx = 20 + (len(prompt) + len(name)) * 7.8 + 4
    out.append(f'<text x="20" y="{py}" fill="{t["prompt"]}" font-size="13">{escape(prompt)}'
               f'<tspan fill="{t["accent"]}" opacity="0">{escape(name)}<set attributeName="opacity" to="1" begin="{end:.2f}s"/></tspan></text>')
    out.append(f'<rect x="{cx:.0f}" y="{py - 12}" width="8" height="14" fill="{t["accent"]}">'
               '<animate attributeName="opacity" values="1;1;0;0" keyTimes="0;0.5;0.51;1" dur="1s" repeatCount="indefinite"/></rect>')
    out.append("</svg>")
    return "".join(out)


def card(img, cfg, user, t, suffix):
    w, h = 136, 176
    buf = io.BytesIO()
    ImageOps.fit(img, (232, 168), centering=(0.5, 0.4)).save(buf, "JPEG", quality=82)
    b64 = base64.b64encode(buf.getvalue()).decode()
    c = cfg["card"]
    s = suffix
    return f'''<defs>
<filter id="cs{s}" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="10" stdDeviation="12" flood-color="#000" flood-opacity="0.45"/></filter>
<linearGradient id="frame{s}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#c5ff4a"/><stop offset="0.5" stop-color="#58a6ff"/><stop offset="1" stop-color="#a371f7"/></linearGradient>
<linearGradient id="holo{s}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ff6464" stop-opacity="0.22"/><stop offset="0.25" stop-color="#ffc864" stop-opacity="0.22"/><stop offset="0.5" stop-color="#64ff64" stop-opacity="0.22"/><stop offset="0.75" stop-color="#64c8ff" stop-opacity="0.22"/><stop offset="1" stop-color="#c864ff" stop-opacity="0.22"/></linearGradient>
<linearGradient id="sheen{s}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset="0.5" stop-color="#fff" stop-opacity="0.45"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
<clipPath id="cc{s}"><rect width="{w}" height="{h}" rx="8"/></clipPath>
<clipPath id="ci{s}"><rect x="10" y="30" width="116" height="84" rx="4"/></clipPath>
</defs>
<g filter="url(#cs{s})"><g clip-path="url(#cc{s})">
<rect width="{w}" height="{h}" fill="url(#frame{s})"/>
<rect x="5" y="5" width="{w - 10}" height="{h - 10}" rx="5" fill="{t["card_bg"]}"/>
<text x="12" y="22" font-family="{MONO}" font-size="10" font-weight="700" letter-spacing="1.5" fill="{t["accent"]}">{escape(c["title"])}</text>
<text x="{w - 12}" y="22" text-anchor="end" font-family="{MONO}" font-size="11" fill="{t["accent"]}">&lt;/&gt;</text>
<image x="10" y="30" width="116" height="84" preserveAspectRatio="xMidYMid slice" clip-path="url(#ci{s})" href="data:image/jpeg;base64,{b64}"/>
<rect x="10" y="30" width="116" height="84" rx="4" fill="none" stroke="{t["stroke"]}"/>
<text x="12" y="130" font-family="{MONO}" font-size="11" font-weight="700" fill="{t["card_text"]}">@{escape(user)}</text>
<text x="12" y="143" font-family="{SANS}" font-size="9" fill="{t["muted"]}">{escape(c["role"])}</text>
<text x="12" y="155" font-family="{MONO}" font-size="8" letter-spacing="1" fill="{t["muted"]}">{escape(c["since"])}</text>
<rect x="12" y="161" width="{w - 24}" height="3" rx="1.5" fill="url(#frame{s})" opacity="0.8"/>
<rect width="{w}" height="{h}" fill="url(#holo{s})"/>
<rect x="-90" y="-40" width="60" height="{h + 80}" fill="url(#sheen{s})" transform="rotate(20)">
<animate attributeName="x" values="-90;260;260" keyTimes="0;0.45;1" dur="5s" repeatCount="indefinite"/></rect>
</g><rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="8" fill="none" stroke="rgba(255,255,255,0.25)"/></g>'''


def languages_panel(langs, t, w, h):
    total = sum(langs.values()) or 1
    top = [(k, v) for k, v in sorted(langs.items(), key=lambda kv: -kv[1]) if v / total >= 0.01][:5]
    body = [f'<text x="24" y="32" font-family="{SANS}" font-size="11" font-weight="500" fill="{t["muted"]}" letter-spacing="2">[ TOP LANGUAGES ]</text>']
    if not top:
        body.append(f'<text x="24" y="70" font-family="{SANS}" font-size="12" fill="{t["muted"]}">No public code yet, first repos coming soon.</text>')
        return body
    shown = sum(v for _, v in top)
    x, bar_w = 24.0, w - 48
    colors = {}
    for i, (name, size) in enumerate(top):
        colors[name] = LANG_COLORS.get(name, FALLBACK_COLORS[i % len(FALLBACK_COLORS)])
        seg = bar_w * size / shown
        body.append(f'<rect x="{x:.2f}" y="52" width="{max(seg - 1, 1):.2f}" height="8" fill="{colors[name]}" rx="2"/>')
        x += seg
    for i, (name, size) in enumerate(top):
        gx, gy = (24 if i % 2 == 0 else 312), 80 + (i // 2) * 24
        pct = round(100 * size / total)
        body.append(f'<g transform="translate({gx}, {gy})"><circle cx="6" cy="-4" r="4" fill="{colors[name]}"/>'
                    f'<text x="16" y="0" font-family="{SANS}" font-size="12" fill="{t["title"]}">{escape(name)} '
                    f'<tspan fill="{t["muted"]}">{pct}%</tspan></text></g>')
    return body


def build(cfg, stats, avatar, theme, today):
    t = THEMES[theme]
    user = cfg["username"]
    lang_total = sum(stats["langs"].values()) or 1
    top_langs = [n for n, v in sorted(stats["langs"].items(), key=lambda kv: -kv[1])
                 if v / lang_total >= 0.01][:4] or ["Python"]
    fills = {"uptime": uptime(stats["created"], today), "languages": ", ".join(top_langs)}

    width = 54
    info_x, info_w, top_y, info_h = 312, W - 312, 106, 336
    rows, y = [], 20
    rows.append(tline(y, section(f"{user}@github", width, t))); y += 18
    for k, v in cfg["about"]:
        v = v.format(**fills)
        room = width - len(k) - 7
        if len(v) > room:
            v = v[: room - 1] + "…"
        rows.append(tline(y, kv(k, v, width, t))); y += 18
    y += 8
    rows.append(tline(y, section("Contact", width, t))); y += 18
    for k, v in cfg["contact"]:
        rows.append(tline(y, kv(k, v, width, t))); y += 18
    y += 8
    rows.append(tline(y, section("GitHub Stats", width, t))); y += 18
    half = (width - 3) // 2
    for (k1, v1), (k2, v2) in [(("Repos", stats["repos"]), ("Stars", stats["stars"])),
                               (("Commits", stats["commits"]), ("Followers", stats["followers"]))]:
        spans = kv(k1, f"{v1:,}", half, t, t["num"]) + [(" | ", t["rule"])] + kv(k2, f"{v2:,}", half, t, t["num"])
        rows.append(tline(y, spans)); y += 18

    bottom_y = top_y + info_h + 16
    height = bottom_y + 160 + 20
    header = (f'<text x="24" y="44" font-family="\'JetBrains Mono\', {MONO}" font-size="28" font-weight="300" fill="{t["title"]}">{escape(cfg["name"])}</text>'
              f'<text x="24" y="72" font-family="\'JetBrains Mono\', {MONO}" font-size="14" fill="{t["accent"]}">@{escape(user)}</text>'
              f'<text x="{W - 24}" y="44" text-anchor="end" font-family="{SANS}" font-size="12" fill="{t["muted"]}">{escape(cfg["header_right"])}</text>')
    parts = [
        f'<svg width="{W}" height="{height}" viewBox="0 0 {W} {height}" fill="none" xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">',
        f'<title>{escape(cfg["name"])} (@{escape(user)})</title>',
        f'<rect width="{W}" height="{height}" fill="{t["bg"]}"/>',
        panel(0, 0, W, 90, t, header),
        f'<g transform="translate(8, {top_y})">{portrait(user, cfg["name"], avatar, t, theme == "light", 296, info_h)}</g>',
        panel(info_x, top_y, info_w, info_h, t, "".join(rows)),
        panel(8, bottom_y, 624, 160, t, "".join(languages_panel(stats["langs"], t, 624, 160))),
        f'<g transform="translate({652}, {bottom_y - 8})">{card(avatar, cfg, user, t, theme)}</g>',
        "</svg>",
    ]
    return "\n".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="dist")
    ap.add_argument("--config", default=str(ROOT / "profile.json"))
    ap.add_argument("--mock", action="store_true", help="offline preview with sample data")
    args = ap.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    user = os.environ.get("GH_USER") or cfg["username"]
    cfg["username"] = user
    today = dt.date.today()

    if args.mock:
        stats = dict(created="2022-03-14T00:00:00Z", followers=12, repos=8, stars=21, commits=347,
                     langs={"Python": 620, "Jupyter Notebook": 410, "TeX": 90, "HTML": 60, "C++": 40})
        avatar = placeholder_avatar()
    else:
        token = os.environ.get("GH_TOKEN")
        if not token:
            sys.exit("GH_TOKEN is not set")
        stats = fetch_stats(user, token)
        avatar = fetch_avatar(user)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for theme in THEMES:
        (out / f"{theme}.svg").write_text(build(cfg, stats, avatar, theme, today), encoding="utf-8")
    print(f"wrote {out}/dark.svg and {out}/light.svg")


if __name__ == "__main__":
    main()
