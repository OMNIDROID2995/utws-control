"""Version und Kennungen müssen an allen Stellen dieselben sein."""
import re
from pathlib import Path

import utws5

DESKTOP = Path(__file__).resolve().parent.parent


def read(path: str) -> str:
    return (DESKTOP / path).read_text(encoding="utf-8")


def test_version_is_the_same_everywhere():
    assert re.search(r"version: '([^']+)'", read("meson.build")).group(1) == utws5.VERSION
    assert re.search(r"^pkgver=(.+)$", read("packaging/PKGBUILD"), re.M).group(1) == utws5.VERSION
    assert f'<release version="{utws5.VERSION}"' in read("data/io.github.omnidroid2995.TwsControl.metainfo.xml")


def test_ids_and_names_agree():
    assert f"app_id = '{utws5.APP_ID}'" in read("meson.build")
    assert re.search(r"^pkgname=(.+)$", read("packaging/PKGBUILD"), re.M).group(1) == utws5.PACKAGE
    desktop = read(f"data/{utws5.APP_ID}.desktop")
    assert f"Name={utws5.APP_NAME}\n" in desktop and f"Exec={utws5.PACKAGE}\n" in desktop and f"Icon={utws5.APP_ID}\n" in desktop
    assert f"<id>{utws5.APP_ID}</id>" in read(f"data/{utws5.APP_ID}.metainfo.xml")
    for size in (48, 64, 128, 256, 512):
        assert (DESKTOP / f"data/icons/hicolor/{size}x{size}/apps/{utws5.APP_ID}.png").is_file()
    assert (DESKTOP / f"data/icons/hicolor/symbolic/apps/{utws5.APP_ID}-symbolic.svg").is_file()
