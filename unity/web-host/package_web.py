"""Package the Unity web build (SceneBuilder.BuildWeb, Build/Web) for a static host that caps file size.

Splits each build file over --part-mb into parts, writes index.html from web-host/index.html with the part list
filled in, copies StreamingAssets, and prints the published-path -> source-path map as JSON.

    python unity/web-host/package_web.py unity/TurbineIQSite/Build/Web dist/web
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent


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
    build = {"loader": f"Build/{loader.name}", "parts": {}, "sizes": {}}
    published: dict[str, str] = {}

    shutil.copy2(loader, out / "Build" / loader.name)
    published[f"Build/{loader.name}"] = str(out / "Build" / loader.name)

    for key, path in files.items():
        name = f"Build/{path.name}"
        build[key] = name
        blob = path.read_bytes()
        build["sizes"][name] = len(blob)
        parts = []
        for i in range(0, max(1, len(blob)), limit):
            part = f"{name}.part{i // limit}.bin"
            (out / part).write_bytes(blob[i : i + limit])
            parts.append(part)
            published[part] = str(out / part)
        build["parts"][name] = parts

    streaming = src / "StreamingAssets"
    if streaming.is_dir():
        for path in streaming.rglob("*"):
            if path.is_file():
                rel = path.relative_to(src).as_posix()
                (out / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, out / rel)
                published[rel] = str(out / rel)

    page = (HERE / "index.html").read_text(encoding="utf-8")
    page, count = re.subn(r"/\*BUILD\*/.*?/\*END\*/", lambda _: json.dumps(build), page, flags=re.S)
    if count != 1:
        raise SystemExit("index.html has no /*BUILD*/ ... /*END*/ block")
    (out / "index.html").write_text(page, encoding="utf-8")

    total = sum(build["sizes"].values())
    print(json.dumps({"page": str(out / "index.html"), "files": published, "total_mb": round(total / 1048576, 1)}, indent=2))


if __name__ == "__main__":
    main()
