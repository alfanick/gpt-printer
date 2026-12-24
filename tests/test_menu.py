"""Check upgrades and desktop activations using isolated desktop entries."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gpt_printer import bridge, menu


class MenuTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.vendor = self.root / "chatgpt.desktop"
        self.overlay = self.root / "local/chatgpt.desktop"
        self.source = (
            "[Desktop Entry]\nName=ChatGPT\nName[pl]=ChatGPT\n"
            "Exec=chatgpt %U\nIcon=chatgpt\n"
            "[Desktop Action Help]\nExec=chatgpt --help\n"
        )
        self.vendor.write_text(self.source)
        self.enterContext(
            patch.multiple(
                menu, VENDOR=self.vendor, OVERLAY=self.overlay, BINARY=Path("/bin/true")
            )
        )
        self.enterContext(patch.object(menu.shutil, "which", return_value=None))

    def test_same_id_update_and_removal(self):
        menu.sync()
        original = self.overlay.stat()
        self.assertEqual(original.st_mode & 0o777, 0o644)
        self.assertEqual(
            self.overlay.read_text().split("\n", 1)[1],
            self.source.replace(
                "Exec=chatgpt %U", "Exec=/usr/bin/gpt-printer --desktop-entry %U"
            ),
        )
        menu.sync()
        self.assertEqual(original.st_ino, self.overlay.stat().st_ino)
        new = self.source.replace("Icon=chatgpt", "Icon=chatgpt2").replace(
            "Exec=chatgpt %U", "Exec=/usr/bin/chatgpt %F"
        )
        self.vendor.write_text(new)
        menu.sync()
        self.assertIn("--desktop-entry %F\nIcon=chatgpt2", self.overlay.read_text())
        menu.sync(remove=True)
        menu.sync(remove=True)
        self.assertFalse(self.overlay.exists())
        self.assertEqual(self.vendor.read_text(), new)

    def test_no_stale_wrapper_after_unsupported_vendor_change(self):
        for entry in (
            "Exec=other",
            "Exec=chatgpt --new-flag",
            "DBusActivatable=true\nExec=chatgpt",
            None,
        ):
            self.vendor.write_text(self.source)
            menu.sync()
            if entry:
                self.vendor.write_text("[Desktop Entry]\n" + entry + "\n")
            else:
                self.vendor.unlink()
            menu.sync()
            self.assertFalse(self.overlay.exists())

    def test_keep_local_edits_and_symlinks(self):
        menu.sync()
        changed = self.overlay.read_text() + "# local changes\n"
        self.overlay.write_text(changed)
        for remove in (False, True):
            menu.sync(remove=remove)
            self.assertEqual(self.overlay.read_text(), changed)
        self.overlay.unlink()
        self.overlay.symlink_to(self.vendor)
        menu.sync()
        menu.sync(remove=True)
        self.assertTrue(self.overlay.is_symlink())
        self.assertEqual(self.vendor.read_text(), self.source)

    def test_open_vendor_app_even_if_unable_to_start_bridge(self):
        with (
            patch.object(bridge, "spool", side_effect=OSError),
            patch.object(os, "execv", side_effect=SystemExit) as launch,
            self.assertRaises(SystemExit),
        ):
            bridge.start_chatgpt(["codex://threads/example"])
        launch.assert_called_once_with(
            "/usr/bin/chatgpt", ["/usr/bin/chatgpt", "codex://threads/example"]
        )

    def test_cannot_inject_flags(self):
        with self.assertRaises(RuntimeError):
            bridge.start_chatgpt(["--help"])
