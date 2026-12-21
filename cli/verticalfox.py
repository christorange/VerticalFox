#!/usr/bin/env python3
"""
VerticalFox — Zero-dependency Opt-In Installer & Updater CLI for Firefox 162+.

Commands:
  install     Install VerticalFox into a Firefox profile with chosen features
  update      Update installed feature files in-place (keeps feature choices)
  configure   Enable or disable features without re-fetching from GitHub
  rollback    Restore the previous VerticalFox snapshot from .backup/
  uninstall   Remove VerticalFox files and fenced blocks from a profile
  status      Show installed version, features, and Firefox compatibility
  self-install Copy this CLI to ~/.local/bin/verticalfox for quick updates
"""

from __future__ import annotations

import argparse
import configparser
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_REPO = "christorange/VerticalFox"
DEFAULT_REF = "main"

CSS_BEGIN = "/* BEGIN VERTICALFOX */"
CSS_END = "/* END VERTICALFOX */"
JS_BEGIN = "// BEGIN VERTICALFOX"
JS_END = "// END VERTICALFOX"

MANAGED_DIR_NAME = "verticalfox"
BACKUP_DIR_NAME = ".backup"


def _repo_root_if_local() -> Path | None:
    """Return repository root when running directly from a cloned checkout."""
    candidate = Path(__file__).resolve().parent.parent
    if (candidate / "manifest.json").is_file() and (candidate / "chrome" / MANAGED_DIR_NAME).is_dir():
        return candidate
    return None


def default_firefox_root() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Firefox"
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        return (Path(appdata) if appdata else Path.home() / "AppData" / "Roaming") / "Mozilla" / "Firefox"
    return Path.home() / ".mozilla" / "firefox"


def discover_profiles(firefox_root: Path | None = None) -> list[dict[str, Any]]:
    """Parse profiles.ini and return discovered Firefox profiles."""
    root = firefox_root if firefox_root is not None else default_firefox_root()
    ini_path = root / "profiles.ini"
    if not ini_path.is_file():
        return []

    cfg = configparser.RawConfigParser()
    cfg.optionxform = str  # preserve case
    cfg.read(ini_path, encoding="utf-8")

    install_defaults: set[str] = set()
    for section in cfg.sections():
        if section.startswith("Install"):
            default_rel = cfg.get(section, "Default", fallback="").strip()
            if default_rel:
                install_defaults.add(os.path.normpath(default_rel))

    profiles: list[dict[str, Any]] = []
    for section in cfg.sections():
        if not section.startswith("Profile"):
            continue
        raw_path = cfg.get(section, "Path", fallback="").strip()
        if not raw_path:
            continue
        is_rel = cfg.get(section, "IsRelative", fallback="1").strip() == "1"
        resolved = (root / raw_path).resolve() if is_rel else Path(raw_path).expanduser().resolve()
        name = cfg.get(section, "Name", fallback=resolved.name).strip()
        is_default = (
            os.path.normpath(raw_path) in install_defaults
            or cfg.get(section, "Default", fallback="0").strip() == "1"
        )
        profiles.append(
            {
                "name": name,
                "path": resolved,
                "exists": resolved.is_dir(),
                "is_default": is_default,
                "firefox_version": detect_firefox_version(resolved),
            }
        )

    # Sort default profile first, then alphabetically by name
    profiles.sort(key=lambda p: (not p["is_default"], p["name"].lower()))
    return profiles


def detect_firefox_version(profile_dir: Path) -> str | None:
    """Read LastVersion from <profile>/compatibility.ini, else fall back to binary."""
    compat = profile_dir / "compatibility.ini"
    if compat.is_file():
        for line in compat.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("LastVersion="):
                raw = line.split("=", 1)[1].strip()
                if raw:
                    return raw.split("_", 1)[0]

    candidates: list[str] = []
    if sys.platform == "darwin":
        candidates.append("/Applications/Firefox.app/Contents/MacOS/firefox")
    found = shutil.which("firefox")
    if found:
        candidates.append(found)
    for bin_path in candidates:
        if bin_path and Path(bin_path).exists():
            try:
                out = subprocess.check_output([bin_path, "--version"], text=True, stderr=subprocess.DEVNULL).strip()
                m = re.search(r"(\d+\.\d+(?:\.\d+)?)", out)
                if m:
                    return m.group(1)
            except Exception:
                pass
    return None


def _version_tuple(ver: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", ver)
    return tuple(int(n) for n in nums[:3]) if nums else ()


def _fetch_url_text(url: str, timeout: float = 20.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "VerticalFox-CLI/2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def load_source(
    source_dir: Path | None = None,
    repo: str = DEFAULT_REPO,
    ref: str = DEFAULT_REF,
    remote: bool = False,
) -> tuple[dict[str, Any], dict[str, str], str]:
    """
    Load manifest.json and all referenced feature CSS files atomically into memory.
    Returns (manifest, files_map, origin_label).
    files_map maps relative path under chrome/verticalfox/ (e.g. 'features/sidebar-motion.css') to text.
    """
    local_root: Path | None = None
    if source_dir is not None:
        local_root = Path(source_dir).expanduser().resolve()
    elif not remote:
        local_root = _repo_root_if_local()

    files_map: dict[str, str] = {}
    if local_root is not None:
        manifest_path = local_root / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"manifest.json not found in {local_root}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for feat in manifest.get("features", []):
            for rel in list(feat.get("chrome", [])) + list(feat.get("content", [])):
                fp = local_root / "chrome" / MANAGED_DIR_NAME / rel
                if not fp.is_file():
                    raise FileNotFoundError(f"Feature file missing: {fp}")
                files_map[rel] = fp.read_text(encoding="utf-8")
        return manifest, files_map, f"local:{local_root}"

    base_url = f"https://raw.githubusercontent.com/{repo}/{ref}"
    try:
        manifest_text = _fetch_url_text(f"{base_url}/manifest.json")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Failed to fetch manifest from {base_url}/manifest.json: {exc}") from exc
    manifest = json.loads(manifest_text)
    for feat in manifest.get("features", []):
        for rel in list(feat.get("chrome", [])) + list(feat.get("content", [])):
            url = f"{base_url}/chrome/{MANAGED_DIR_NAME}/{rel}"
            try:
                files_map[rel] = _fetch_url_text(url)
            except urllib.error.URLError as exc:
                raise RuntimeError(f"Failed to fetch feature file from {url}: {exc}") from exc
    return manifest, files_map, f"github:{repo}@{ref}"


def _strip_fenced(text: str, begin: str, end: str) -> tuple[str, bool]:
    pattern = re.compile(
        rf"(?:\r?\n)?{re.escape(begin)}[\s\S]*?{re.escape(end)}(?:\r?\n)?",
        re.MULTILINE,
    )
    new_text, count = pattern.subn("\n", text)
    return new_text, count > 0


def upsert_fenced_block(path: Path, begin: str, end: str, body: str, prepend: bool) -> None:
    """Insert or replace a fenced managed block while preserving surrounding user content."""
    block = f"{begin}\n{body.strip()}\n{end}\n"
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""

    pattern = re.compile(
        rf"{re.escape(begin)}[\s\S]*?{re.escape(end)}\r?\n?",
        re.MULTILINE,
    )
    if pattern.search(existing):
        updated = pattern.sub(lambda _: block, existing, count=1)
    elif not existing.strip():
        updated = block
    elif prepend:
        # Preserve leading @charset declaration if present (CSS spec requires @charset first).
        m = re.match(r'^(\s*@charset\s+"[^"]+";\s*\r?\n)', existing)
        if m:
            updated = m.group(1) + "\n" + block + "\n" + existing[m.end() :].lstrip("\r\n")
        else:
            updated = block + "\n" + existing.lstrip("\r\n")
    else:
        sep = "\n" if existing.endswith("\n") else "\n\n"
        updated = existing + sep + block

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(updated, encoding="utf-8")


def remove_fenced_block(path: Path, begin: str, end: str) -> bool:
    """Remove a fenced managed block; delete the file if nothing meaningful remains."""
    if not path.is_file():
        return False
    original = path.read_text(encoding="utf-8")
    cleaned, removed = _strip_fenced(original, begin, end)
    if not removed:
        return False
    if not cleaned.strip():
        path.unlink()
    else:
        path.write_text(cleaned.strip() + "\n", encoding="utf-8")
    return True


def _format_js_pref_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    return json.dumps(str(val))


def _render_imports(rel_files: list[str], header: str) -> str:
    lines = [f"/* {header} */"]
    for rel in rel_files:
        lines.append(f'@import url("./{rel}");')
    return "\n".join(lines) + "\n"


def _selected_files(manifest: dict[str, Any], features: list[str]) -> tuple[list[str], list[str], list[str]]:
    feat_map = {f["id"]: f for f in manifest.get("features", [])}
    unknown = [fid for fid in features if fid not in feat_map]
    if unknown:
        raise ValueError(f"Unknown feature(s): {', '.join(unknown)}. Valid: {', '.join(feat_map)}")
    required_ids = {f["id"] for f in manifest.get("features", []) if f.get("required")}
    selected_set = set(features) | required_ids
    ordered_ids: list[str] = []
    chrome_files: list[str] = []
    content_files: list[str] = []
    # Preserve manifest order for deterministic CSS cascade
    for feat in manifest.get("features", []):
        fid = feat["id"]
        if fid not in selected_set:
            continue
        ordered_ids.append(fid)
        for rel in feat.get("chrome", []):
            if rel not in chrome_files:
                chrome_files.append(rel)
        for rel in feat.get("content", []):
            if rel not in content_files:
                content_files.append(rel)
    return ordered_ids, chrome_files, content_files


def _backup_managed_dir(managed_dir: Path) -> None:
    if not managed_dir.is_dir():
        return
    entries = [p for p in managed_dir.iterdir() if p.name != BACKUP_DIR_NAME]
    if not entries:
        return
    backup_dir = managed_dir / BACKUP_DIR_NAME
    with tempfile.TemporaryDirectory(prefix="vf_bak_") as tmp:
        stage = Path(tmp) / BACKUP_DIR_NAME
        stage.mkdir(parents=True, exist_ok=True)
        for item in entries:
            dest = stage / item.name
            if item.is_dir():
                shutil.copytree(item, dest)
            else:
                shutil.copy2(item, dest)
        if backup_dir.exists():
            shutil.rmtree(backup_dir)
        shutil.copytree(stage, backup_dir)


def _seed_feature_prefs(profile_dir: Path, manifest: dict[str, Any], ordered_ids: list[str]) -> None:
    """Seed missing toggleable feature prefs into prefs.js without overwriting user choices."""
    selected = set(ordered_ids)
    prefs_to_seed = [
        feat["pref"]
        for feat in manifest.get("features", [])
        if feat.get("id") in selected and feat.get("pref")
    ]
    if not prefs_to_seed:
        return

    prefs_path = profile_dir / "prefs.js"
    existing = prefs_path.read_text(encoding="utf-8") if prefs_path.is_file() else ""
    new_lines: list[str] = []
    for pref_name in prefs_to_seed:
        pattern = re.compile(rf'^\s*user_pref\("{re.escape(pref_name)}"\s*,', re.MULTILINE)
        if not pattern.search(existing):
            new_lines.append(f'user_pref("{pref_name}", true);')

    if not new_lines:
        return

    if not existing:
        updated = "\n".join(new_lines) + "\n"
    else:
        sep = "" if existing.endswith("\n") else "\n"
        updated = existing + sep + "\n".join(new_lines) + "\n"
    prefs_path.write_text(updated, encoding="utf-8")


def _write_entrypoints(
    profile_dir: Path,
    manifest: dict[str, Any],
    ordered_ids: list[str],
    chrome_files: list[str],
    content_files: list[str],
    write_prefs: bool = True,
) -> None:
    chrome_dir = profile_dir / "chrome"
    managed_dir = chrome_dir / MANAGED_DIR_NAME
    managed_dir.mkdir(parents=True, exist_ok=True)

    user_chrome = chrome_dir / "userChrome.css"
    if chrome_files:
        (managed_dir / "index.css").write_text(
            _render_imports(chrome_files, "Generated by VerticalFox CLI — do not edit manually."),
            encoding="utf-8",
        )
        upsert_fenced_block(
            user_chrome,
            CSS_BEGIN,
            CSS_END,
            f'@import url("./{MANAGED_DIR_NAME}/index.css");',
            prepend=True,
        )
    else:
        idx = managed_dir / "index.css"
        if idx.exists():
            idx.unlink()
        remove_fenced_block(user_chrome, CSS_BEGIN, CSS_END)

    user_content = chrome_dir / "userContent.css"
    if content_files:
        (managed_dir / "content.css").write_text(
            _render_imports(content_files, "Generated by VerticalFox CLI — do not edit manually."),
            encoding="utf-8",
        )
        upsert_fenced_block(
            user_content,
            CSS_BEGIN,
            CSS_END,
            f'@import url("./{MANAGED_DIR_NAME}/content.css");',
            prepend=True,
        )
    else:
        cnt = managed_dir / "content.css"
        if cnt.exists():
            cnt.unlink()
        remove_fenced_block(user_content, CSS_BEGIN, CSS_END)

    if write_prefs and manifest.get("required_prefs"):
        pref_lines = [
            f'user_pref("{k}", {_format_js_pref_value(v)});'
            for k, v in manifest["required_prefs"].items()
        ]
        upsert_fenced_block(
            profile_dir / "user.js",
            JS_BEGIN,
            JS_END,
            "\n".join(pref_lines),
            prepend=False,
        )

    if write_prefs:
        _seed_feature_prefs(profile_dir, manifest, ordered_ids)


def install_to_profile(
    profile_dir: Path,
    features: list[str] | None = None,
    source_dir: Path | None = None,
    repo: str = DEFAULT_REPO,
    ref: str = DEFAULT_REF,
    remote: bool = False,
    write_prefs: bool = True,
    backup: bool = True,
) -> dict[str, Any]:
    """Install or update VerticalFox in a specific Firefox profile directory."""
    profile_dir = Path(profile_dir).expanduser().resolve()
    if not profile_dir.is_dir():
        raise FileNotFoundError(f"Profile directory does not exist: {profile_dir}")

    manifest, files_map, origin = load_source(source_dir=source_dir, repo=repo, ref=ref, remote=remote)
    if features is None:
        features = [f["id"] for f in manifest.get("features", []) if f.get("required") or f.get("default")]

    ordered_ids, chrome_files, content_files = _selected_files(manifest, features)

    managed_dir = profile_dir / "chrome" / MANAGED_DIR_NAME
    if backup and managed_dir.is_dir():
        _backup_managed_dir(managed_dir)
    managed_dir.mkdir(parents=True, exist_ok=True)

    # Refresh feature files cleanly while preserving .backup/
    features_dir = managed_dir / "features"
    if features_dir.exists():
        shutil.rmtree(features_dir)
    for rel, text in files_map.items():
        dest = managed_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")

    (managed_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    config = {
        "version": manifest.get("version", "0.0.0"),
        "tested_firefox": manifest.get("tested_firefox"),
        "min_firefox": manifest.get("min_firefox"),
        "repo": repo,
        "ref": ref,
        "features": ordered_ids,
        "origin": origin,
        "installed_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    (managed_dir / "config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    _write_entrypoints(profile_dir, manifest, ordered_ids, chrome_files, content_files, write_prefs=write_prefs)

    ff_ver = detect_firefox_version(profile_dir)
    warnings: list[str] = []
    tested = manifest.get("tested_firefox")
    if ff_ver and tested and _version_tuple(ff_ver) != _version_tuple(tested):
        warnings.append(
            f"Firefox {ff_ver} differs from tested version {tested}. "
            "If UI breaks after updating, run 'verticalfox rollback'."
        )

    return {"config": config, "firefox_version": ff_ver, "warnings": warnings, "profile_dir": str(profile_dir)}


def read_config(profile_dir: Path) -> dict[str, Any]:
    cfg_path = Path(profile_dir) / "chrome" / MANAGED_DIR_NAME / "config.json"
    if not cfg_path.is_file():
        raise FileNotFoundError(f"VerticalFox is not installed in {profile_dir}")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def update_profile(
    profile_dir: Path,
    source_dir: Path | None = None,
    repo: str | None = None,
    ref: str | None = None,
    remote: bool = False,
) -> dict[str, Any]:
    """Update an existing VerticalFox installation keeping the user's saved features."""
    cfg = read_config(profile_dir)
    return install_to_profile(
        profile_dir=profile_dir,
        features=cfg.get("features", []),
        source_dir=source_dir,
        repo=repo or cfg.get("repo", DEFAULT_REPO),
        ref=ref or cfg.get("ref", DEFAULT_REF),
        remote=remote,
        write_prefs=True,
        backup=True,
    )


def configure_profile(profile_dir: Path, features: list[str]) -> dict[str, Any]:
    """Toggle features locally using the cached manifest & feature files in the profile."""
    profile_dir = Path(profile_dir).expanduser().resolve()
    managed_dir = profile_dir / "chrome" / MANAGED_DIR_NAME
    manifest_path = managed_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"No cached manifest.json in {managed_dir}. Run 'verticalfox install' first.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cfg = read_config(profile_dir)
    ordered_ids, chrome_files, content_files = _selected_files(manifest, features)

    _backup_managed_dir(managed_dir)
    cfg["features"] = ordered_ids
    cfg["installed_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    (managed_dir / "config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

    _write_entrypoints(profile_dir, manifest, ordered_ids, chrome_files, content_files, write_prefs=True)
    return {"config": cfg, "profile_dir": str(profile_dir)}


def rollback_profile(profile_dir: Path) -> dict[str, Any]:
    """Restore VerticalFox files and config.json from chrome/verticalfox/.backup/."""
    profile_dir = Path(profile_dir).expanduser().resolve()
    managed_dir = profile_dir / "chrome" / MANAGED_DIR_NAME
    backup_dir = managed_dir / BACKUP_DIR_NAME
    if not backup_dir.is_dir():
        raise FileNotFoundError(f"No backup found at {backup_dir}")

    # Copy backup outside managed_dir temporarily, replace non-backup entries, re-sync entrypoints
    with tempfile.TemporaryDirectory(prefix="vf_restore_") as tmp:
        stage = Path(tmp) / "restore"
        shutil.copytree(backup_dir, stage)
        for item in list(managed_dir.iterdir()):
            if item.name == BACKUP_DIR_NAME:
                continue
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()
        for item in stage.iterdir():
            dest = managed_dir / item.name
            if item.is_dir():
                shutil.copytree(item, dest)
            else:
                shutil.copy2(item, dest)

    manifest_path = managed_dir / "manifest.json"
    cfg = read_config(profile_dir)
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        ordered_ids, chrome_files, content_files = _selected_files(manifest, cfg.get("features", []))
        _write_entrypoints(profile_dir, manifest, ordered_ids, chrome_files, content_files, write_prefs=True)
    return {"config": cfg, "profile_dir": str(profile_dir)}


def uninstall_profile(profile_dir: Path) -> dict[str, Any]:
    """Remove VerticalFox managed directory and fenced blocks from userChrome/userContent/user.js."""
    profile_dir = Path(profile_dir).expanduser().resolve()
    managed_dir = profile_dir / "chrome" / MANAGED_DIR_NAME
    removed_dir = False
    if managed_dir.exists():
        shutil.rmtree(managed_dir)
        removed_dir = True

    removed_chrome = remove_fenced_block(profile_dir / "chrome" / "userChrome.css", CSS_BEGIN, CSS_END)
    removed_content = remove_fenced_block(profile_dir / "chrome" / "userContent.css", CSS_BEGIN, CSS_END)
    removed_prefs = remove_fenced_block(profile_dir / "user.js", JS_BEGIN, JS_END)

    chrome_dir = profile_dir / "chrome"
    if chrome_dir.is_dir() and not any(chrome_dir.iterdir()):
        chrome_dir.rmdir()

    return {
        "profile_dir": str(profile_dir),
        "removed_dir": removed_dir,
        "removed_user_chrome_block": removed_chrome,
        "removed_user_content_block": removed_content,
        "removed_user_js_block": removed_prefs,
    }


def profile_status(profile_dir: Path) -> dict[str, Any]:
    profile_dir = Path(profile_dir).expanduser().resolve()
    managed_dir = profile_dir / "chrome" / MANAGED_DIR_NAME
    installed = (managed_dir / "config.json").is_file()
    info: dict[str, Any] = {
        "profile_dir": str(profile_dir),
        "installed": installed,
        "firefox_version": detect_firefox_version(profile_dir),
        "has_backup": (managed_dir / BACKUP_DIR_NAME).is_dir(),
    }
    if installed:
        info["config"] = json.loads((managed_dir / "config.json").read_text(encoding="utf-8"))
    return info


def _prompt_profile(firefox_root: Path | None = None) -> Path:
    profiles = [p for p in discover_profiles(firefox_root) if p["exists"]]
    if not profiles:
        raise RuntimeError("No Firefox profiles found. Pass --profile <path> explicitly.")
    if len(profiles) == 1:
        p = profiles[0]
        print(f"Using Firefox profile: {p['name']} ({p['path']})")
        return p["path"]

    print("Detected Firefox profiles:")
    for i, p in enumerate(profiles, 1):
        tag = " (default)" if p["is_default"] else ""
        ver = f" [Firefox {p['firefox_version']}]" if p["firefox_version"] else ""
        print(f"  {i}. {p['name']}{tag}{ver} — {p['path']}")
    while True:
        raw = input("Select profile [1]: ").strip()
        if not raw:
            return profiles[0]["path"]
        if raw.isdigit() and 1 <= int(raw) <= len(profiles):
            return profiles[int(raw) - 1]["path"]
        print(f"Enter a number between 1 and {len(profiles)}.")


def _prompt_features(manifest: dict[str, Any], initial_ids: list[str] | None = None) -> list[str]:
    feats = manifest.get("features", [])
    required_feats = [f for f in feats if f.get("required")]
    optional_feats = [f for f in feats if not f.get("required")]
    if initial_ids is None:
        selected = {f["id"] for f in optional_feats if f.get("default")}
    else:
        selected = set(initial_ids)

    while True:
        if required_feats:
            print("\nAlways on:")
            for f in required_feats:
                print(f"  [x] {f['id']} — {f['name']}")
                print(f"      {f['description']}")
        if not optional_feats:
            return [f["id"] for f in required_feats]
        print("\nOptional features (enter numbers separated by spaces to toggle, Enter to confirm):")
        for i, f in enumerate(optional_feats, 1):
            mark = "x" if f["id"] in selected else " "
            tag = " [default]" if f.get("default") else ""
            print(f"  {i}. [{mark}] {f['id']}{tag} — {f['name']}")
            print(f"        {f['description']}")
        raw = input("Toggle / Enter to continue: ").strip()
        if not raw:
            return [f["id"] for f in feats if f.get("required") or f["id"] in selected]
        for tok in re.split(r"[\s,]+", raw):
            if tok.isdigit() and 1 <= int(tok) <= len(optional_feats):
                fid = optional_feats[int(tok) - 1]["id"]
                if fid in selected:
                    selected.remove(fid)
                else:
                    selected.add(fid)
            else:
                print(f"Ignoring invalid input: {tok}")


def _resolve_profile_arg(profile_arg: str | None, assume_yes: bool = False) -> Path:
    if profile_arg:
        return Path(profile_arg).expanduser().resolve()
    if assume_yes or not sys.stdin.isatty():
        profiles = [p for p in discover_profiles() if p["exists"]]
        if not profiles:
            raise RuntimeError("No Firefox profiles found. Pass --profile <path> explicitly.")
        return profiles[0]["path"]
    return _prompt_profile()


def _parse_features_arg(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    if not raw.strip():
        return []
    return [tok.strip() for tok in raw.split(",") if tok.strip()]


def cmd_self_install(dest: Path) -> int:
    src = Path(__file__).resolve()
    dest = dest.expanduser().resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    dest.chmod(0o755)
    print(f"Installed VerticalFox CLI to {dest}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="VerticalFox installer and updater CLI for Firefox 162+")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--profile", help="Target Firefox profile directory")
        p.add_argument("--source", help="Local VerticalFox repository path")
        p.add_argument("--repo", default=DEFAULT_REPO, help=f"GitHub repo (default: {DEFAULT_REPO})")
        p.add_argument("--ref", default=DEFAULT_REF, help=f"Git branch or tag (default: {DEFAULT_REF})")
        p.add_argument("--remote", action="store_true", help="Force fetching from GitHub instead of local repo")

    p_install = sub.add_parser("install", help="Install VerticalFox into a Firefox profile")
    add_common(p_install)
    p_install.add_argument("--features", help="Comma-separated feature IDs to enable")
    p_install.add_argument("--no-prefs", action="store_true", help="Do not modify user.js")
    p_install.add_argument("-y", "--yes", action="store_true", help="Use defaults without prompting")

    p_update = sub.add_parser("update", help="Update installed VerticalFox files (keeps feature choices)")
    add_common(p_update)
    p_update.add_argument("-y", "--yes", action="store_true", help="Non-interactive profile selection")

    p_cfg = sub.add_parser("configure", help="Toggle installed features locally")
    p_cfg.add_argument("--profile", help="Target Firefox profile directory")
    p_cfg.add_argument("--features", help="Comma-separated feature IDs to enable")
    p_cfg.add_argument("-y", "--yes", action="store_true", help="Non-interactive profile selection")

    p_rb = sub.add_parser("rollback", help="Restore previous VerticalFox snapshot from .backup/")
    p_rb.add_argument("--profile", help="Target Firefox profile directory")
    p_rb.add_argument("-y", "--yes", action="store_true", help="Non-interactive profile selection")

    p_un = sub.add_parser("uninstall", help="Remove VerticalFox from a Firefox profile")
    p_un.add_argument("--profile", help="Target Firefox profile directory")
    p_un.add_argument("-y", "--yes", action="store_true", help="Non-interactive profile selection")

    p_st = sub.add_parser("status", help="Show VerticalFox status for a Firefox profile")
    p_st.add_argument("--profile", help="Target Firefox profile directory")
    p_st.add_argument("--json", action="store_true", help="Output JSON")
    p_st.add_argument("-y", "--yes", action="store_true", help="Non-interactive profile selection")

    p_si = sub.add_parser("self-install", help="Copy CLI to ~/.local/bin/verticalfox")
    p_si.add_argument("--dest", default="~/.local/bin/verticalfox", help="Destination path")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "self-install":
            return cmd_self_install(Path(args.dest))

        if args.command == "install":
            profile_dir = _resolve_profile_arg(args.profile, assume_yes=args.yes)
            features = _parse_features_arg(args.features)
            if features is None and not args.yes and sys.stdin.isatty():
                manifest, _, _ = load_source(
                    source_dir=Path(args.source) if args.source else None,
                    repo=args.repo,
                    ref=args.ref,
                    remote=args.remote,
                )
                features = _prompt_features(manifest)
            res = install_to_profile(
                profile_dir=profile_dir,
                features=features,
                source_dir=Path(args.source) if args.source else None,
                repo=args.repo,
                ref=args.ref,
                remote=args.remote,
                write_prefs=not args.no_prefs,
            )
            cfg = res["config"]
            print(f"Installed VerticalFox {cfg['version']} ({cfg['origin']}) into {res['profile_dir']}")
            print(f"Enabled features: {', '.join(cfg['features']) or '(none)'}")
            for w in res["warnings"]:
                print(f"Warning: {w}")
            print("Restart Firefox to apply changes.")
            return 0

        if args.command == "update":
            profile_dir = _resolve_profile_arg(args.profile, assume_yes=args.yes)
            res = update_profile(
                profile_dir=profile_dir,
                source_dir=Path(args.source) if args.source else None,
                repo=args.repo if args.repo != DEFAULT_REPO else None,
                ref=args.ref if args.ref != DEFAULT_REF else None,
                remote=args.remote,
            )
            cfg = res["config"]
            print(f"Updated VerticalFox to {cfg['version']} ({cfg['origin']}) in {res['profile_dir']}")
            print(f"Kept features: {', '.join(cfg['features']) or '(none)'}")
            for w in res["warnings"]:
                print(f"Warning: {w}")
            print("Restart Firefox to apply changes.")
            return 0

        if args.command == "configure":
            profile_dir = _resolve_profile_arg(args.profile, assume_yes=args.yes)
            features = _parse_features_arg(args.features)
            if features is None:
                manifest = json.loads(
                    (profile_dir / "chrome" / MANAGED_DIR_NAME / "manifest.json").read_text(encoding="utf-8")
                )
                current = read_config(profile_dir).get("features", [])
                if sys.stdin.isatty() and not args.yes:
                    features = _prompt_features(manifest, initial_ids=current)
                else:
                    features = current
            res = configure_profile(profile_dir, features)
            print(f"Configured features in {res['profile_dir']}: {', '.join(res['config']['features']) or '(none)'}")
            print("Restart Firefox to apply changes.")
            return 0

        if args.command == "rollback":
            profile_dir = _resolve_profile_arg(args.profile, assume_yes=args.yes)
            res = rollback_profile(profile_dir)
            print(f"Rolled back VerticalFox in {res['profile_dir']} to version {res['config']['version']}")
            print("Restart Firefox to apply changes.")
            return 0

        if args.command == "uninstall":
            profile_dir = _resolve_profile_arg(args.profile, assume_yes=args.yes)
            res = uninstall_profile(profile_dir)
            print(f"Uninstalled VerticalFox from {res['profile_dir']}")
            print("Restart Firefox to apply changes.")
            return 0

        if args.command == "status":
            profile_dir = _resolve_profile_arg(args.profile, assume_yes=args.yes)
            info = profile_status(profile_dir)
            if args.json:
                print(json.dumps(info, indent=2))
            else:
                print(f"Profile: {info['profile_dir']}")
                print(f"Firefox version: {info['firefox_version'] or 'unknown'}")
                if info["installed"]:
                    cfg = info["config"]
                    print(f"VerticalFox: {cfg['version']} (tested on Firefox {cfg.get('tested_firefox', 'unknown')})")
                    print(f"Features: {', '.join(cfg.get('features', [])) or '(none)'}")
                    print(f"Backup available: {'yes' if info['has_backup'] else 'no'}")
                else:
                    print("VerticalFox: not installed")
            return 0

    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
