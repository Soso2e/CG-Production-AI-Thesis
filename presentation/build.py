"""Build presentation/index.html: one offline file with subsetted fonts inlined.

Needs: pip install fonttools brotli, and the Inter / JetBrains Mono fonts (OFL).
"""
import base64
import io
from pathlib import Path

import json
import sys

ROOT = Path(__file__).parent
FONTS = [
    ("Inter", 400, "/usr/share/fonts/opentype/inter/Inter-Regular.otf"),
    ("Inter", 600, "/usr/share/fonts/opentype/inter/Inter-SemiBold.otf"),
    ("InterDisplay", 600, "/usr/share/fonts/opentype/inter/InterDisplay-SemiBold.otf"),
    ("InterDisplay", 700, "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf"),
    ("InterDisplay", 800, "/usr/share/fonts/opentype/inter/InterDisplay-ExtraBold.otf"),
    ("JetBrains Mono", 400, "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf"),
]
CHARS = [*range(0x20, 0x7F), *range(0xA0, 0x100), 0x2013, 0x2014, 0x2018, 0x2019,
         0x201C, 0x201D, 0x2022, 0x2026, *range(0x2190, 0x2194), 0x21B6, 0x2212,
         0x2260, 0x2264, 0x25A0, 0x2713, 0x2715]


def face(family, weight, path):
    from fontTools import subset
    options = subset.Options(flavor="woff2", layout_features=["*"])
    font = subset.load_font(path, options)
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=CHARS)
    subsetter.subset(font)
    buffer = io.BytesIO()
    subset.save_font(font, buffer, options)
    data = base64.b64encode(buffer.getvalue()).decode()
    return (f"@font-face{{font-family:'{family}';font-weight:{weight};"
            f"src:url(data:font/woff2;base64,{data}) format('woff2')}}")


source = (ROOT / "src/index.html").read_text(encoding="utf-8")
if "--reuse-fonts" in sys.argv:
    import re
    old_page = (ROOT / "index.html").read_text(encoding="utf-8")
    css = "\n".join(re.findall(r"@font-face\{[^}]+}", old_page.split("</style>", 1)[0]))
    if len(css.splitlines()) != len(FONTS):
        raise RuntimeError("Existing index.html does not contain the expected embedded fonts")
else:
    css = "\n".join(face(*item) for item in FONTS)
pack = ROOT / "src/debug-audio.json"
clips = json.loads(pack.read_text(encoding="utf-8")) if pack.is_file() else {}
if not isinstance(clips, dict):
    raise ValueError("debug-audio.json must map step IDs to base64 MP3s")
debug = (ROOT / "src/debug.js").read_text(encoding="utf-8").replace("/*DEBUG_AUDIO*/{}", json.dumps(clips, separators=(",", ":")).replace("<", "\\u003c"))
source = source.replace("/*DEBUG*/", debug)
(ROOT / "index.html").write_text(source.replace("/*FONTS*/", css).replace("/*NOTES*/", (ROOT / "src/notes.js").read_text(encoding="utf-8")).replace("/*CONTROL*/", (ROOT / "src/control.js").read_text(encoding="utf-8")), encoding="utf-8")
# screenshots are inlined too: {{img:name}} -> assets/name.png
page = (ROOT / "index.html").read_text(encoding="utf-8")
for image in sorted((ROOT / "assets").glob("*.png")):
    uri = "data:image/png;base64," + base64.b64encode(image.read_bytes()).decode()
    page = page.replace("{{img:" + image.stem + "}}", uri)
page = page.replace("/*IMAGES*/", ",".join(f"'{i.stem}':'data:image/png;base64,{base64.b64encode(i.read_bytes()).decode()}'" for i in sorted((ROOT / "assets").glob("*.png")) if i.stem.startswith(("jar-", "undo-"))))
(ROOT / "index.html").write_text(page, encoding="utf-8")
print(f"{(ROOT / 'index.html').stat().st_size / 1024:.0f} KB")
