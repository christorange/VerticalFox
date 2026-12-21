#!/usr/bin/env python3
"""Unit and integration tests for cli/verticalfox.py (pure stdlib unittest)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cli.verticalfox import (  # noqa: E402
    CSS_BEGIN,
    CSS_END,
    JS_BEGIN,
    JS_END,
    configure_profile,
    detect_firefox_version,
    discover_profiles,
    install_to_profile,
    profile_status,
    rollback_profile,
    uninstall_profile,
    update_profile,
)

CLI_SCRIPT = ROOT / "cli" / "verticalfox.py"


class TestVerticalFoxCLI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="vf_cli_test_"))
        self.profile = self.tmp / "profile"
        self.profile.mkdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_fake_source(self, version: str = "2.1.0", extra_css: str = "/* v2.1 */") -> Path:
        src = self.tmp / f"src_{version}"
        feat_dir = src / "chrome" / "verticalfox" / "features"
        feat_dir.mkdir(parents=True)
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        manifest["version"] = version
        manifest["tested_firefox"] = "163.0"
        (src / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        for f in (ROOT / "chrome" / "verticalfox" / "features").iterdir():
            if f.is_file():
                (feat_dir / f.name).write_text(
                    extra_css + "\n" + f.read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
        return src

    def test_discover_profiles_relative_absolute_and_default(self) -> None:
        ff_root = self.tmp / "Firefox"
        rel_prof = ff_root / "Profiles" / "abc.default"
        abs_prof = self.tmp / "external-prof"
        rel_prof.mkdir(parents=True)
        abs_prof.mkdir(parents=True)
        (rel_prof / "compatibility.ini").write_text("[Compatibility]\nLastVersion=162.0.1_20261201\n", encoding="utf-8")

        (ff_root / "profiles.ini").write_text(
            f"""[InstallABCDEF]
Default=Profiles/abc.default

[Profile0]
Name=External
IsRelative=0
Path={abs_prof}

[Profile1]
Name=Main
IsRelative=1
Path=Profiles/abc.default
""",
            encoding="utf-8",
        )
        found = discover_profiles(ff_root)
        self.assertEqual(len(found), 2)
        self.assertEqual(found[0]["name"], "Main")
        self.assertTrue(found[0]["is_default"])
        self.assertEqual(found[0]["path"], rel_prof.resolve())
        self.assertEqual(found[0]["firefox_version"], "162.0.1")
        self.assertEqual(found[1]["name"], "External")
        self.assertFalse(found[1]["is_default"])
        self.assertEqual(found[1]["path"], abs_prof.resolve())

    def test_detect_firefox_version_from_compatibility_ini(self) -> None:
        (self.profile / "compatibility.ini").write_text(
            "[Compatibility]\nLastVersion=164.2.0_20270101000000/20270101000000\n",
            encoding="utf-8",
        )
        self.assertEqual(detect_firefox_version(self.profile), "164.2.0")

    def test_install_preserves_existing_user_css_and_prefs(self) -> None:
        chrome_dir = self.profile / "chrome"
        chrome_dir.mkdir()
        (chrome_dir / "userChrome.css").write_text(
            '@charset "utf-8";\n#nav-bar { opacity: 0.99; }\n',
            encoding="utf-8",
        )
        (self.profile / "user.js").write_text(
            'user_pref("my.custom.pref", "keep");\n',
            encoding="utf-8",
        )

        res = install_to_profile(self.profile, features=None, source_dir=ROOT)
        self.assertEqual(res["config"]["features"], ["sidebar-motion"])

        uc = (chrome_dir / "userChrome.css").read_text(encoding="utf-8")
        self.assertTrue(uc.startswith('@charset "utf-8";'))
        self.assertLess(uc.index(CSS_BEGIN), uc.index("#nav-bar"))
        self.assertIn("#nav-bar { opacity: 0.99; }", uc)

        idx = (chrome_dir / "verticalfox" / "index.css").read_text(encoding="utf-8")
        self.assertIn("features/sidebar-motion.css", idx)
        self.assertNotIn("features/arc-pinned-tabs.css", idx)

        ujs = (self.profile / "user.js").read_text(encoding="utf-8")
        self.assertIn('user_pref("my.custom.pref", "keep");', ujs)
        self.assertIn(JS_BEGIN, ujs)
        self.assertIn('user_pref("sidebar.visibility", "expand-on-hover");', ujs)
        self.assertIn(JS_END, ujs)

    def test_configure_toggles_features_locally(self) -> None:
        install_to_profile(self.profile, features=["sidebar-motion"], source_dir=ROOT)
        res = configure_profile(self.profile, ["sidebar-motion", "arc-pinned-tabs"])
        self.assertEqual(res["config"]["features"], ["sidebar-motion", "arc-pinned-tabs"])
        idx = (self.profile / "chrome" / "verticalfox" / "index.css").read_text(encoding="utf-8")
        self.assertIn("features/sidebar-motion.css", idx)
        self.assertIn("features/arc-pinned-tabs.css", idx)
        self.assertLess(idx.index("sidebar-motion.css"), idx.index("arc-pinned-tabs.css"))

        res2 = configure_profile(self.profile, ["sidebar-motion"])
        self.assertEqual(res2["config"]["features"], ["sidebar-motion"])
        idx2 = (self.profile / "chrome" / "verticalfox" / "index.css").read_text(encoding="utf-8")
        self.assertNotIn("features/arc-pinned-tabs.css", idx2)

    def test_required_motion_always_enabled(self) -> None:
        res = install_to_profile(self.profile, features=["arc-pinned-tabs"], source_dir=ROOT)
        self.assertEqual(res["config"]["features"], ["sidebar-motion", "arc-pinned-tabs"])
        idx = (self.profile / "chrome" / "verticalfox" / "index.css").read_text(encoding="utf-8")
        self.assertLess(idx.index("features/sidebar-motion.css"), idx.index("features/arc-pinned-tabs.css"))

        res2 = configure_profile(self.profile, [])
        self.assertEqual(res2["config"]["features"], ["sidebar-motion"])
        idx2 = (self.profile / "chrome" / "verticalfox" / "index.css").read_text(encoding="utf-8")
        self.assertIn("features/sidebar-motion.css", idx2)
        self.assertNotIn("features/arc-pinned-tabs.css", idx2)

    def test_update_backup_and_rollback(self) -> None:
        (self.profile / "compatibility.ini").write_text("[Compatibility]\nLastVersion=162.0.1_x\n", encoding="utf-8")
        install_to_profile(self.profile, features=["sidebar-motion", "arc-pinned-tabs"], source_dir=ROOT)
        v2_src = self._make_fake_source(version="2.1.0", extra_css="/* v2.1 marker */")

        upd = update_profile(self.profile, source_dir=v2_src)
        self.assertEqual(upd["config"]["version"], "2.1.0")
        self.assertEqual(upd["config"]["features"], ["sidebar-motion", "arc-pinned-tabs"])
        self.assertTrue(any("162.0.1" in w and "163.0" in w for w in upd["warnings"]))
        motion_css = (self.profile / "chrome" / "verticalfox" / "features" / "sidebar-motion.css").read_text(
            encoding="utf-8"
        )
        self.assertIn("/* v2.1 marker */", motion_css)
        self.assertTrue((self.profile / "chrome" / "verticalfox" / ".backup").is_dir())

        rb = rollback_profile(self.profile)
        self.assertEqual(rb["config"]["version"], "2.0.0")
        restored_css = (self.profile / "chrome" / "verticalfox" / "features" / "sidebar-motion.css").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("/* v2.1 marker */", restored_css)

    def test_uninstall_removes_only_managed_blocks(self) -> None:
        chrome_dir = self.profile / "chrome"
        chrome_dir.mkdir()
        (chrome_dir / "userChrome.css").write_text("#custom-keep { color: red; }\n", encoding="utf-8")
        (self.profile / "user.js").write_text('user_pref("keep.me", true);\n', encoding="utf-8")

        install_to_profile(self.profile, features=["sidebar-motion", "arc-pinned-tabs"], source_dir=ROOT)
        uninstall_profile(self.profile)

        self.assertFalse((chrome_dir / "verticalfox").exists())
        uc = (chrome_dir / "userChrome.css").read_text(encoding="utf-8")
        self.assertNotIn(CSS_BEGIN, uc)
        self.assertNotIn(CSS_END, uc)
        self.assertIn("#custom-keep { color: red; }", uc)

        ujs = (self.profile / "user.js").read_text(encoding="utf-8")
        self.assertNotIn(JS_BEGIN, ujs)
        self.assertNotIn(JS_END, ujs)
        self.assertIn('user_pref("keep.me", true);', ujs)

    def test_cli_subprocess_lifecycle(self) -> None:
        def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, str(CLI_SCRIPT), *args],
                capture_output=True,
                text=True,
                check=True,
            )

        run_cli("install", "--profile", str(self.profile), "--source", str(ROOT), "--yes")
        st = json.loads(run_cli("status", "--profile", str(self.profile), "--json").stdout)
        self.assertTrue(st["installed"])
        self.assertEqual(st["config"]["features"], ["sidebar-motion"])

        run_cli("configure", "--profile", str(self.profile), "--features", "sidebar-motion,arc-pinned-tabs", "--yes")
        st2 = json.loads(run_cli("status", "--profile", str(self.profile), "--json").stdout)
        self.assertEqual(st2["config"]["features"], ["sidebar-motion", "arc-pinned-tabs"])

        v2_src = self._make_fake_source(version="2.2.0", extra_css="/* v2.2 */")
        run_cli("update", "--profile", str(self.profile), "--source", str(v2_src), "--yes")
        st3 = json.loads(run_cli("status", "--profile", str(self.profile), "--json").stdout)
        self.assertEqual(st3["config"]["version"], "2.2.0")
        self.assertTrue(st3["has_backup"])

        run_cli("rollback", "--profile", str(self.profile), "--yes")
        st4 = json.loads(run_cli("status", "--profile", str(self.profile), "--json").stdout)
        self.assertEqual(st4["config"]["version"], "2.0.0")

        run_cli("uninstall", "--profile", str(self.profile), "--yes")
        st5 = json.loads(run_cli("status", "--profile", str(self.profile), "--json").stdout)
        self.assertFalse(st5["installed"])
        self.assertFalse((self.profile / "chrome").exists())

    def test_opt_in_extras_and_prefs_js_seeding(self) -> None:
        # Pre-seed zen-mode as false to ensure seeding never overwrites an existing user choice.
        prefs_js = self.profile / "prefs.js"
        prefs_js.write_text('user_pref("verticalfox.zen-mode", false);\n', encoding="utf-8")

        # Default install excludes opt-in features.
        res_default = install_to_profile(self.profile, features=None, source_dir=ROOT)
        self.assertEqual(res_default["config"]["features"], ["sidebar-motion"])
        idx_default = (self.profile / "chrome" / "verticalfox" / "index.css").read_text(encoding="utf-8")
        self.assertNotIn("floating-urlbar.css", idx_default)
        self.assertNotIn("zen-mode.css", idx_default)

        # Configure enables arc-pinned-tabs, floating-urlbar, and zen-mode in manifest order.
        res_all = configure_profile(
            self.profile,
            ["zen-mode", "floating-urlbar", "arc-pinned-tabs"],
        )
        self.assertEqual(
            res_all["config"]["features"],
            ["sidebar-motion", "arc-pinned-tabs", "floating-urlbar", "zen-mode"],
        )
        idx_all = (self.profile / "chrome" / "verticalfox" / "index.css").read_text(encoding="utf-8")
        self.assertIn("features/floating-urlbar.css", idx_all)
        self.assertIn("features/zen-mode.css", idx_all)
        self.assertLess(idx_all.index("arc-pinned-tabs.css"), idx_all.index("floating-urlbar.css"))
        self.assertLess(idx_all.index("floating-urlbar.css"), idx_all.index("zen-mode.css"))

        # Missing prefs are seeded as true; existing zen-mode=false is preserved.
        prefs_text = prefs_js.read_text(encoding="utf-8")
        self.assertIn('user_pref("verticalfox.arc-style-pinned-tabs", true);', prefs_text)
        self.assertIn('user_pref("verticalfox.floating-urlbar", true);', prefs_text)
        self.assertIn('user_pref("verticalfox.zen-mode", false);', prefs_text)
        self.assertNotIn('user_pref("verticalfox.zen-mode", true);', prefs_text)

        # Toggleable feature prefs must NOT be written to user.js.
        ujs = (self.profile / "user.js").read_text(encoding="utf-8")
        self.assertNotIn("verticalfox.arc-style-pinned-tabs", ujs)
        self.assertNotIn("verticalfox.floating-urlbar", ujs)
        self.assertNotIn("verticalfox.zen-mode", ujs)


if __name__ == "__main__":
    unittest.main()
