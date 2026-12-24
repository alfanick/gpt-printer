"""Exercise the CUPS boundary without invoking the scheduler or changing UID."""

from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import pwd
import subprocess
import tempfile
import unittest
from unittest.mock import call, Mock, patch

from gpt_printer import backend, jobs


def account(name="visitor", uid=1234, gid=1235):
    return pwd.struct_passwd((name, "x", uid, gid, "", "/home/visitor", "/bin/sh"))


class Backend(unittest.TestCase):
    def setUp(self):
        self.stderr = self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(
            patch.dict(os.environ, DEVICE_URI=backend.URI, UNTRUSTED="job value")
        )
        self.args = ["7", "visitor", "../../Résumé.pdf", "1", ""]
        self.run = self.enterContext(patch.object(backend.subprocess, "run"))
        self.enterContext(patch.object(backend.os, "geteuid", return_value=0))

    def test_discovery_and_argument_validation(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(backend.main([]), 0)
        self.assertIn("direct gpt-printer:/ ", out.getvalue())
        with patch.object(backend, "_owner", side_effect=AssertionError):
            for args in (["1"], ["-1", *self.args[1:]], ["7.service", *self.args[1:]]):
                self.assertEqual(backend.main(args), backend.CANCEL)
            with patch.dict(os.environ, DEVICE_URI="gpt-printer:/unrelated"):
                self.assertEqual(backend.main(self.args), backend.CANCEL)
            with patch.object(backend.os, "geteuid", return_value=7):
                self.assertEqual(backend.main(self.args), backend.CANCEL)
        self.run.assert_not_called()

    def test_unknown_privileged_and_ambiguous_names(self):
        for user in (
            account("other"),
            account(uid=0),
            account(uid=999),
            account(gid=0),
            account(uid=65534),
        ):
            with patch.object(pwd, "getpwnam", return_value=user):
                with self.assertRaises(ValueError):
                    backend._owner("visitor")
        with (
            patch.object(pwd, "getpwnam", return_value=account()),
            patch.object(pwd, "getpwuid", return_value=account("other")),
            self.assertRaises(ValueError),
        ):
            backend._owner("visitor")
        with patch.object(pwd, "getpwnam", side_effect=KeyError):
            self.assertEqual(backend.main(self.args), backend.CANCEL)
        self.run.assert_not_called()

    def test_drop_all_privileges_before_staging_and_activation(self):
        operations = Mock()
        for name in ("umask", "chdir", "setgroups", "setresgid", "setresuid"):
            self.enterContext(patch.object(backend.os, name, getattr(operations, name)))
        self.enterContext(patch.object(pwd, "getpwuid", return_value=account()))
        self.enterContext(patch.object(pwd, "getpwnam", return_value=account()))
        self.enterContext(patch.object(jobs, "stage_stream", operations.stage))
        self.enterContext(patch.object(backend.sys, "stdin", operations.stdin))
        operations.attach_mock(self.run, "activate")
        self.assertEqual(backend.main(self.args), 0)
        self.assertEqual(
            operations.mock_calls[:-1],
            [
                call.chdir("/"),
                call.umask(0o077),
                call.setgroups([]),
                call.setresgid(1235, 1235, 1235),
                call.setresuid(1234, 1234, 1234),
                call.stage(operations.stdin.buffer, self.args[2]),
            ],
        )
        self.assertEqual(
            self.run.call_args.args[0],
            [
                "/usr/bin/systemctl",
                "--user",
                "--no-ask-password",
                "start",
                "gpt-printer-queue@7.service",
            ],
        )
        self.assertNotIn("UNTRUSTED", os.environ)
        self.assertEqual(os.environ["XDG_RUNTIME_DIR"], "/run/user/1234")
        self.assertEqual(
            os.environ["DBUS_SESSION_BUS_ADDRESS"], "unix:path=/run/user/1234/bus"
        )

    def test_failed_drop_never_stages(self):
        with (
            patch.object(backend, "_owner", return_value=account()),
            patch.object(backend, "_become", side_effect=PermissionError),
            patch.object(jobs, "stage_stream") as stage,
        ):
            self.assertEqual(backend.main(self.args), backend.CANCEL)
            stage.assert_not_called()
        self.run.assert_not_called()

    def test_only_the_matching_regular_cups_file_can_be_opened(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(backend, "SPOOL", Path(tmp)),
        ):
            file = Path(tmp, "d00007-001")
            file.write_bytes(b"%PDF-test")
            with patch.object(
                os, "fstat", return_value=Mock(st_uid=0, st_mode=0o100640)
            ):
                with backend._input(7, str(file)) as source:
                    self.assertEqual(source.read(), file.read_bytes())
            with patch.object(
                os, "fstat", return_value=Mock(st_uid=1234, st_mode=0o100640)
            ):
                with self.assertRaises(ValueError):
                    backend._input(7, str(file))
            with self.assertRaises(ValueError):
                backend._input(10, str(file))
            with self.assertRaises(ValueError):
                backend._input(7, str(file.parent.parent / file.name))
            link = Path(tmp, "d00007-002")
            link.symlink_to(file)
            with self.assertRaises(OSError):
                backend._input(7, str(link))

    def test_offline_session_preserves_one_pending_pdf_without_retry(self):
        stream = io.BytesIO(b"%PDF-1.7\n" + b"x" * 5000)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(backend, "_owner", return_value=account()),
            patch.object(
                backend,
                "_become",
                side_effect=lambda _: os.environ.update(XDG_RUNTIME_DIR=tmp),
            ),
            patch.object(backend.sys, "stdin", Mock(buffer=stream)),
        ):
            self.run.side_effect = subprocess.TimeoutExpired("systemctl", 15)
            self.assertEqual(backend.main(self.args), backend.CANCEL)
            self.run.assert_called_once()
            (job,) = jobs.jobs()
            self.assertEqual(job.pdf.read_bytes(), stream.getvalue())
            self.assertEqual(job.pdf.name, "Résumé.pdf")
            self.assertEqual(job.pdf.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("Résumé", self.stderr.getvalue())
