"""Export every built-in reference model at both detail levels, with a size report and a side-by-side viewer.

Usage::

    uv run python scripts/visual_models/export_reference_models.py --output-dir /tmp/reference-models \
        [--only server-rack,oscilloscope] [--three-url https://unpkg.com/three@0.170.0]

Then serve the folder (``python -m http.server -d /tmp/reference-models``) and open ``index.html``. The page
uses the same ACES tone mapping and room-environment lighting as the dashboard inspectors, so a browser
screenshot of it (for example with Playwright) is the visual review for a pull request.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import struct
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

VIEWER = """<!doctype html>
<html><head><meta charset="utf-8"><title>Reference models</title>
<style>
body{margin:0;background:#1b1f24;color:#e6e6e6;font:13px system-ui,sans-serif}
.row{display:grid;grid-template-columns:repeat(2,1fr);gap:4px;padding:4px}
.cell{position:relative;height:340px;background:#2a2f36}
.cell span{position:absolute;left:8px;top:6px;z-index:1}
canvas{display:block;width:100%;height:100%}
</style>
<script type="importmap">{"imports":{"three":"__THREE__/build/three.module.js",
"three/addons/":"__THREE__/examples/jsm/"}}</script></head>
<body><div id="list"></div>
<script type="module">
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
const models = __MODELS__;
const only = new URLSearchParams(location.search).get("k");
const loader = new GLTFLoader();
async function view(cell, file) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.setSize(cell.clientWidth, cell.clientHeight);
  cell.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
  const gltf = await loader.loadAsync(file);
  scene.add(gltf.scene);
  const box = new THREE.Box3().setFromObject(gltf.scene);
  const size = box.getSize(new THREE.Vector3()).length();
  const centre = box.getCenter(new THREE.Vector3());
  const camera = new THREE.PerspectiveCamera(35, cell.clientWidth / cell.clientHeight, size / 100, size * 10);
  camera.position.copy(centre).add(new THREE.Vector3(0.9, 0.6, 1.4).multiplyScalar(size * 0.9));
  camera.lookAt(centre);
  renderer.render(scene, camera);
}
const jobs = [];
for (const m of models.filter((item) => !only || item.key === only)) {
  const row = document.createElement("div");
  row.className = "row";
  for (const [level, file, label] of [["room", m.room, m.room_label], ["detail", m.detail, m.detail_label]]) {
    const cell = document.createElement("div");
    cell.className = "cell";
    cell.innerHTML = `<span>${m.key} · ${level} · ${label}</span>`;
    row.appendChild(cell);
    jobs.push(() => view(cell, file));
  }
  document.getElementById("list").appendChild(row);
}
for (const job of jobs) await job();
document.title = "done";
</script></body></html>
"""


def _stats(content: bytes) -> tuple[int, int]:
    """Triangles and the largest texture side of a GLB."""
    from PIL import Image

    length = struct.unpack_from("<I", content, 12)[0]
    data = json.loads(content[20 : 20 + length])
    triangles = sum(
        data["accessors"][prim["indices"]]["count"] // 3 for mesh in data["meshes"] for prim in mesh["primitives"]
    )
    binary = 28 + length
    largest = 0
    for image in data.get("images", []):
        view = data["bufferViews"][image["bufferView"]]
        start = binary + view.get("byteOffset", 0)
        with Image.open(io.BytesIO(content[start : start + view["byteLength"]])) as picture:
            largest = max(largest, *picture.size)
    return triangles, largest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--only", default="", help="Comma-separated model keys (default: all).")
    parser.add_argument("--three-url", default="https://unpkg.com/three@0.170.0", help="Where the page loads three.")
    options = parser.parse_args()

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")
    import django

    django.setup()
    from core.labs.features.visual_models.reference_models import REFERENCE_MODELS, build_reference_asset

    keys = {key for key in options.only.split(",") if key}
    out = options.output_dir.resolve()
    (out / "glb").mkdir(parents=True, exist_ok=True)
    rows, models = [], []
    for model in REFERENCE_MODELS:
        if keys and model.key not in keys:
            continue
        entry = {"key": model.key}
        for level in ("room", "detail"):
            content, _spec = build_reference_asset(model, detail=level)
            name = f"glb/{model.key}.{level}.glb"
            (out / name).write_bytes(content)
            triangles, texture = _stats(content)
            rows.append([model.key, level, len(content), triangles, texture])
            entry[level] = name
            entry[f"{level}_label"] = f"{len(content) // 1024} KB · {triangles} tris"
        models.append(entry)
    with (out / "stats.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["key", "level", "bytes", "triangles", "largest_texture_px"])
        writer.writerows(rows)
    page = VIEWER.replace("__THREE__", options.three_url.rstrip("/")).replace("__MODELS__", json.dumps(models))
    (out / "index.html").write_text(page, encoding="utf-8")
    sys.stdout.write(f"Wrote {len(models)} model(s) at both levels to {out}\n")


if __name__ == "__main__":
    main()
