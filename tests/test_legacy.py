"""The legacy receiver belongs to an ordinary desktop account."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from gpt_printer import legacy


class Legacy(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(tmp)
        self.enterContext(patch.dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=""))
        self.run = self.enterContext(patch.object(subprocess, "run"))
        self.service = self.home / ".config/systemd/user/gpt-printer.service"
        self.hook = self.home / ".local/libexec/gpt-printer-intake"
        self.service.parent.mkdir(parents=True)
        self.hook.parent.mkdir(parents=True)
        self.service.write_bytes(
            next(data for data in legacy.SERVICES if b"/usr/bin/ippeveprinter " in data)
        )
        self.hook.write_bytes(b'#!/bin/sh\nexec /usr/bin/gpt-printer intake "$1"\n')
        self.state = (
            b"LoadState=loaded\nFragmentPath="
            + os.fsencode(self.service)
            + b"\nDropInPaths=\nNeedDaemonReload=no\n"
        )
        self.run.return_value.stdout = self.state

    def test_never_migrate_as_root_or_with_mismatched_ids(self):
        for uid, euid in ((0, 0), (1000, 0), (1000, 1001)):
            with (
                patch.object(os, "getuid", return_value=uid),
                patch.object(os, "geteuid", return_value=euid),
            ):
                legacy.migrate()
        self.run.assert_not_called()
        self.assertTrue(self.service.exists())
        self.assertTrue(self.hook.exists())

    def test_disable_only_old_receiver_and_clean_once(self):
        legacy.migrate()
        legacy.migrate()
        prefix = ["/usr/bin/systemctl", "--user", "--no-ask-password"]
        self.assertEqual(
            [c.args[0] for c in self.run.call_args_list],
            [
                [
                    *prefix,
                    "show",
                    "--all",
                    "--property=LoadState,FragmentPath,DropInPaths,NeedDaemonReload",
                    legacy.UNIT,
                ],
                [*prefix, "disable", "--now", legacy.UNIT],
                [*prefix, "daemon-reload"],
            ],
        )
        self.assertFalse(self.service.exists())
        self.assertFalse(self.hook.exists())

    def test_custom_config_home_and_edited_hook(self):
        config = self.home / "local config"
        (self.home / ".config").rename(config)
        os.environ["XDG_CONFIG_HOME"] = str(config)
        self.run.return_value.stdout = self.state.replace(
            b"/.config/", b"/local config/"
        )
        self.hook.write_bytes(b"modified")
        legacy.migrate()
        self.assertFalse((config / "systemd/user" / legacy.UNIT).exists())
        self.assertEqual(self.hook.read_bytes(), b"modified")

    def test_edited_or_linked_unit_is_never_touched(self):
        data = self.service.read_bytes()
        self.service.write_bytes(data.replace(b"8631", b"8632"))
        legacy.migrate()
        self.assertIn(b"8632", self.service.read_bytes())
        self.service.unlink()
        linked = self.home / "custom"
        linked.write_bytes(data)
        self.service.symlink_to(linked)
        legacy.migrate()
        self.assertTrue(self.service.is_symlink())
        self.assertTrue(self.hook.exists())
        self.run.assert_not_called()

    def test_custom_effective_unit_blocks_disable(self):
        for state in (
            self.state.replace(b"LoadState=loaded", b"LoadState=masked"),
            self.state.replace(b"FragmentPath=", b"FragmentPath=/elsewhere"),
            self.state.replace(b"DropInPaths=", b"DropInPaths=/override.conf"),
            self.state.replace(b"Reload=no", b"Reload=yes"),
        ):
            self.run.reset_mock()
            self.run.return_value.stdout = state
            legacy.migrate()
            self.run.assert_called_once()
            self.assertIn("show", self.run.call_args.args[0])
            self.assertTrue(self.service.exists())
            self.assertTrue(self.hook.exists())

    def test_keep_edits_made_during_systemctl_calls(self):
        original = self.service.read_bytes()
        for command, count in (("show", 1), ("disable", 2)):
            self.run.reset_mock()
            self.service.write_bytes(original)

            def modify(args, **kwargs):
                if command in args:
                    self.service.write_bytes(b"changed")
                return self.run.return_value

            self.run.side_effect = modify
            legacy.migrate()
            self.assertEqual(self.run.call_count, count)
            self.assertEqual(self.service.read_bytes(), b"changed")
            self.assertTrue(self.hook.exists())

    def test_offline_or_failed_disable_leaves_files_for_retry(self):
        for error in (
            FileNotFoundError(),
            subprocess.TimeoutExpired("systemctl", 3),
            subprocess.CalledProcessError(1, "systemctl"),
        ):
            self.run.side_effect = [self.run.return_value, error]
            legacy.migrate()
            self.assertTrue(self.service.exists())
            self.assertTrue(self.hook.exists())
        self.run.side_effect = None
        legacy.migrate()
        self.assertFalse(self.service.exists())
        self.assertFalse(self.hook.exists())
