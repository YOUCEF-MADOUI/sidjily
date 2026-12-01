"""Point d'entrée de SIDJILY.exe (PyInstaller).

Chromium : celui livré à côté de l'exe (dossier « ms-playwright », version installée par le setup),
sinon celui que Playwright a installé sur ce PC (%LOCALAPPDATA%\\ms-playwright).
Les données restent dans %LOCALAPPDATA%\\SIDJILY, comme avec « python -m sidjily.main ».

« SIDJILY.exe --verifier-chromium » lance Chromium hors de l'écran et écrit le résultat dans
%LOCALAPPDATA%\\SIDJILY\\logs\\verification-chromium.txt (l'exe n'a pas de console).
"""

import os
import sys
from pathlib import Path

# Dans un exe, Playwright cherche Chromium à l'intérieur de l'exe (PLAYWRIGHT_BROWSERS_PATH=0) :
# on lui indique le Chromium livré à côté, ou à défaut celui installé sur ce PC.
_BUNDLED = Path(sys.executable).resolve().parent / "ms-playwright"
_LOCAL = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
os.environ.setdefault(
    "PLAYWRIGHT_BROWSERS_PATH",
    str(_BUNDLED) if getattr(sys, "frozen", False) and _BUNDLED.is_dir() else str(Path(_LOCAL) / "ms-playwright"),
)


def _verify_chromium() -> int:
    from sidjily.paths import user_data_dir

    report = user_data_dir() / "logs" / "verification-chromium.txt"
    report.parent.mkdir(parents=True, exist_ok=True)
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            # Même Chromium que l'application (avec fenêtre), placé hors de l'écran.
            browser = playwright.chromium.launch(headless=False, args=["--window-position=-32000,-32000"])
            version = browser.version
            browser.close()
        report.write_text(f"OK - Chromium {version} ({os.environ['PLAYWRIGHT_BROWSERS_PATH']})\n", encoding="utf-8")
        return 0
    except Exception as exc:  # pragma: no cover - diagnostic sur le PC de l'utilisateur
        report.write_text(f"ECHEC - {type(exc).__name__}: {exc}\n", encoding="utf-8")
        return 1


if __name__ == "__main__":
    if "--verifier-chromium" in sys.argv:
        sys.exit(_verify_chromium())
    from sidjily.main import main

    main()
