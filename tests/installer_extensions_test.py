#!/usr/bin/env python3
"""Check that installer file associations match the app's supported formats."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def literal_extensions(text: str) -> set[str]:
    return {m.lower() for m in re.findall(r'"(\.[A-Za-z0-9]+)"', text)}


def nsis_extensions(text: str) -> set[str]:
    return {m.lower() for m in re.findall(r'!insertmacro \$\{ACTION\} "(\.[A-Za-z0-9]+)"', text)}


def filter_extensions(text: str) -> set[str]:
    return {"." + m.lower() for m in re.findall(r"\*\.([A-Za-z0-9]+)", text)}


def main() -> int:
    decoder = (ROOT / "PhotoViewer" / "ImageDecoder.cs").read_text(encoding="utf-8")
    window = (ROOT / "PhotoViewer" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    nsis = (ROOT / "installer" / "PhotoViewer.nsi").read_text(encoding="utf-8")

    app = literal_extensions(decoder)
    dialog = filter_extensions(window)
    installer = nsis_extensions(nsis)

    expected = sorted(app)
    report = {
        "expected": expected,
        "dialogFilter": sorted(dialog),
        "installer": sorted(installer),
        "dialogMatches": dialog == app,
        "installerMatches": installer == app,
    }
    print(json.dumps(report, indent=2))
    return 0 if dialog == app and installer == app else 1


if __name__ == "__main__":
    sys.exit(main())
