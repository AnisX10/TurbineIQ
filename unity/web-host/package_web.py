"""Package the Unity web build (SceneBuilder.BuildWeb, Build/Web) for a static host that caps file size.

Splits each build file into parts of at most --part-mb and writes each part as base64 text (.txt), since the host
serves text and known web types but not raw binary files; the page decodes them. Writes index.html from
web-host/index.html with the part list filled in, copies StreamingAssets (a file the host would not serve gets a
.txt name the page maps requests to), and prints the published-path -> source-path map as JSON.

    python unity/web-host/package_web.py unity/TurbineIQSite/Build/Web dist/web
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Extensions the artifact host serves as they are; anything else in StreamingAssets is published with .txt added.
SERVED = {".html", ".css", ".js", ".mjs", ".wasm", ".json", ".csv", ".txt", ".xml", ".png", ".jpg", ".jpeg", ".webp",
          ".gif", ".svg", ".ico", ".mp3", ".mp4", ".ogg", ".wav", ".webm", ".woff", ".woff2", ".ttf", ".otf"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("build", type=Path, help="Unity web build folder (has Build/ and StreamingAssets/)")
    parser.add_argument("out", type=Path)
    parser.add_argument("--part-mb", type=float, default=14.0)
    args = parser.parse_args()

    src, out = args.build.resolve(), args.out.resolve()
    if out.exists():
        shutil.rmtree(out)
    (out / "Build").mkdir(parents=True)
    limit = int(args.part_mb * 1024 * 1024)

    def find(suffix: str) -> Path:
        hits = sorted((src / "Build").glob("*" + suffix))
        if not hits:
            raise SystemExit(f"no *{suffix} in {src / 'Build'}")
        return hits[0]

    loader = find(".loader.js")
    files = {"data": find(".data.unityweb"), "framework": find(".framework.js.unityweb"), "code": find(".wasm.unityweb")}
    build = {"loader": f"Build/{loader.name}", "parts": {}, "sizes": {}, "total": 0, "renamed": {}}
    published: dict[str, str] = {}

    shutil.copy2(loader, out / "Build" / loader.name)
    published[f"Build/{loader.name}"] = str(out / "Build" / loader.name)

    for key, path in files.items():
        name = f"Build/{path.name}"
        build[key] = name
        blob = path.read_bytes()
        # The page lets the browser keep the parts, so a new build needs new names or it would load old ones.
        stamp = hashlib.sha256(blob).hexdigest()[:8]
        build["sizes"][name] = len(blob)
        parts = []
        for i in range(0, max(1, len(blob)), limit):
            part = f"{name}.{stamp}.part{i // limit}.txt"
            text = base64.b64encode(blob[i : i + limit])
            (out / part).write_bytes(text)
            build["total"] += len(text)
            parts.append(part)
            published[part] = str(out / part)
        build["parts"][name] = parts

    streaming = src / "StreamingAssets"
    if streaming.is_dir():
        for path in streaming.rglob("*"):
            if path.is_file():
                rel = path.relative_to(src).as_posix()
                served = rel if path.suffix.lower() in SERVED else rel + ".txt"
                if served != rel:
                    build["renamed"][rel] = served
                (out / served).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, out / served)
                published[served] = str(out / served)

    page = (HERE / "index.html").read_text(encoding="utf-8")
    page, count = re.subn(r"/\*BUILD\*/.*?/\*END\*/", lambda _: json.dumps(build), page, flags=re.S)
    if count != 1:
        raise SystemExit("index.html has no /*BUILD*/ ... /*END*/ block")
    (out / "index.html").write_text(page, encoding="utf-8")

    total = sum(build["sizes"].values())
    print(json.dumps({"page": str(out / "index.html"), "files": published, "build_mb": round(total / 1048576, 1),
                      "published_mb": round(sum(Path(p).stat().st_size for p in published.values()) / 1048576, 1)}, indent=2))


if __name__ == "__main__":
    main()
