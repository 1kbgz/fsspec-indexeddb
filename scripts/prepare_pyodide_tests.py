"""Serve the built Python wheel and installed fsspec to browser tests offline."""

import zipfile
from pathlib import Path

import coverage
import fsspec
from build_browser_wheel import build

root = Path(__file__).resolve().parent.parent
output = root / "js/dist/wheels"
build(output)
for module in (fsspec, coverage):
    package = Path(module.__file__).parent
    with zipfile.ZipFile(output / f"{package.name}.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for source in package.rglob("*.py"):
            archive.write(source, str(source.relative_to(package.parent)))
