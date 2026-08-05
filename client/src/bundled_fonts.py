"""Register bundled ``assets/fonts/*`` with fontconfig before Tk starts (Linux).

Must run from bootstrap before ``customtkinter`` / Tk is imported.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

# Process-level guard: even if init_fonts runs twice, only refresh once per stamp.
_last_fc_stamp: str | None = None


def _repo_root() -> Path:
    # this file: client/src/bundled_fonts.py → repo root
    return Path(__file__).resolve().parent.parent.parent


def fonts_conf_path() -> Path:
    conf_dir = Path(__file__).resolve().parent.parent / "data"
    conf_dir.mkdir(parents=True, exist_ok=True)
    return conf_dir / "fonts.conf"


def fonts_cache_root() -> Path:
    root = Path(__file__).resolve().parent.parent / "data" / "fonts_cache"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _conf_text(
    dirs: list[Path],
    *,
    reject_files: list[Path] | None = None,
) -> str:
    dir_xml = "\n".join(f"  <dir>{d.resolve()}</dir>" for d in dirs)
    reject_xml = ""
    if reject_files:
        patterns = []
        for path in reject_files:
            resolved = path.resolve()
            patterns.append(
                "    <pattern>\n"
                f'      <patelt name="file"><string>{resolved}</string></patelt>\n'
                "    </pattern>"
            )
        reject_xml = (
            "\n  <selectfont>\n"
            "    <rejectfont>\n"
            + "\n".join(patterns)
            + "\n    </rejectfont>\n"
            "  </selectfont>\n"
        )
    return (
        '<?xml version="1.0"?>\n'
        '<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
        "<fontconfig>\n"
        '  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>\n'
        f"{dir_xml}\n"
        f"{reject_xml}"
        "</fontconfig>\n"
    )


def _write_conf(
    dirs: list[Path],
    *,
    reject_files: list[Path] | None = None,
) -> Path | None:
    if not sys.platform.startswith("linux"):
        return None
    if not dirs:
        return None

    conf_path = fonts_conf_path()
    text = _conf_text(dirs, reject_files=reject_files)
    try:
        if conf_path.is_file() and conf_path.read_text(encoding="utf-8") == text:
            os.environ["FONTCONFIG_FILE"] = str(conf_path.resolve())
            return conf_path
    except OSError:
        pass
    conf_path.write_text(text, encoding="utf-8")
    os.environ["FONTCONFIG_FILE"] = str(conf_path.resolve())
    return conf_path


def prepare_fontconfig() -> None:
    if os.environ.get("FONTCONFIG_FILE"):
        return
    fonts_root = _repo_root() / "assets" / "fonts"
    if not fonts_root.is_dir():
        return
    family_dirs = sorted(p for p in fonts_root.iterdir() if p.is_dir())
    _write_conf(family_dirs)


def _fc_stamp(
    conf_text: str,
    active_dir: Path,
    reject_files: list[Path] | None,
) -> str:
    """Fingerprint intended conf + active font files (content, not mtime).

    Conf mtime must not be part of the stamp: rewriting an identical conf
    would otherwise force ``fc-cache`` on every launch.
    """
    parts: list[str] = [conf_text]
    parts.append(str(active_dir.resolve()))
    try:
        for path in sorted(active_dir.glob("*.ttf")):
            st = path.stat()
            parts.append(f"{path.name}:{st.st_mtime_ns}:{st.st_size}")
    except OSError:
        parts.append("missing-active")
    if reject_files:
        for path in reject_files:
            try:
                st = path.stat()
                parts.append(f"r:{path.resolve()}:{st.st_mtime_ns}:{st.st_size}")
            except OSError:
                parts.append(f"r:{path}:missing")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def refresh_fontconfig(
    *,
    active_family: str,
    active_dir: Path,
    reject_files: list[Path] | None = None,
    force: bool = False,
) -> None:
    """Point the active family at ``active_dir`` (tuned cache), keep other bundles.

    Skips ``fc-cache -f`` when the conf + active TTFs are unchanged since the
    last refresh (stamp under ``fonts_cache``). Pass ``force=True`` to rebuild.
    """
    global _last_fc_stamp
    if not sys.platform.startswith("linux"):
        return
    fonts_root = _repo_root() / "assets" / "fonts"
    dirs: list[Path] = [active_dir]
    if fonts_root.is_dir():
        for p in sorted(fonts_root.iterdir()):
            if p.is_dir() and p.name != active_family:
                dirs.append(p)
    if not dirs:
        return

    text = _conf_text(dirs, reject_files=reject_files)
    stamp = _fc_stamp(text, active_dir, reject_files)
    stamp_path = fonts_cache_root() / ".fc_cache_stamp"
    if not force:
        if _last_fc_stamp == stamp:
            _write_conf(dirs, reject_files=reject_files)
            return
        try:
            if (
                stamp_path.is_file()
                and stamp_path.read_text(encoding="utf-8").strip() == stamp
            ):
                _last_fc_stamp = stamp
                _write_conf(dirs, reject_files=reject_files)
                return
        except OSError:
            pass

    conf = _write_conf(dirs, reject_files=reject_files)
    if conf is None:
        return

    subprocess.run(
        ["fc-cache", "-f", str(active_dir.resolve())],
        check=False,
        capture_output=True,
    )
    _last_fc_stamp = stamp
    try:
        stamp_path.write_text(stamp + "\n", encoding="utf-8")
    except OSError:
        pass
