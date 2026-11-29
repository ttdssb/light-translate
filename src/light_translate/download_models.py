from __future__ import annotations

import sys

from light_translate.core.translator import OfflineTranslator


def main() -> int:
    translator = OfflineTranslator()
    required = [("en", "zh"), ("zh", "en")]
    installed = set(translator.get_installed_pairs())

    for src, dst in required:
        if (src, dst) in installed:
            print(f"[OK] Offline model already installed: {src} -> {dst}")
            continue
        print(f"[INFO] Downloading offline model: {src} -> {dst} ...")
        translator.install_package(src, dst, progress_cb=lambda m: print(f"  {m}"))
        print(f"[OK] Installed: {src} -> {dst}")

    print("\nInstalled offline pairs:", translator.get_installed_pairs())
    return 0


if __name__ == "__main__":
    sys.exit(main())
