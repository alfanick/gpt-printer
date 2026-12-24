"""Exercise desktop setup without writing a real unit or changing CUPS."""

from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, call

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("helper", ROOT / "gpt-printer-setup.py")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


def result(out="", code=0, err=""):
    return subprocess.CompletedProcess([], code, stdout=out, stderr=err)


class Setup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(
            patch.dict(os.environ, HOME=tmp.name, XDG_CONFIG_HOME=tmp.name)
        )
        self.execute = self.enterContext(patch.object(helper, "execute"))
        self.run = self.enterContext(patch.object(helper, "run", return_value=result()))
        self.enterContext(
            patch.object(
                helper, "executable", side_effect=lambda name: "/usr/bin/" + name
            )
        )
        self.enterContext(
            patch.object(helper, "local_server", return_value="localhost")
        )
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_distributions(self):
        for distro, version, pm in (
            ("ubuntu", "24.04", "apt"),
            ("ubuntu", "26.04", "apt"),
            ("linuxmint", "22.3", "apt"),
            ("linuxmint", "27", "apt"),
            ("debian", "13", "apt"),
            ("fedora", "43", "dnf"),
            ("fedora", "44", "dnf"),
            ("arch", "", "pacman"),
            ("ubuntu", "22.04", None),
            ("other", "22", None),
        ):
            with self.subTest(distro=distro, version=version):
                self.assertEqual(
                    helper.manager({"ID": distro, "VERSION_ID": version}), pm
                )
        self.assertIn("cups-printerapp", helper.PACKAGES["dnf"])

    def test_preflight_dependencies_match_packages(self):
        def values(filename, label):
            lines = (ROOT / "packaging" / filename).read_text().splitlines()
            return ",".join(
                line.removeprefix(label) for line in lines if line.startswith(label)
            )

        deps = {
            "apt": values("control", "Depends:").split(","),
            "dnf": values("gpt-printer.spec", "Requires:").split(","),
            "pacman": shlex.split(values("PKGBUILD.in", "depends=").strip("()")),
        }
        for manager, packages in deps.items():
            # The setup preflight checks for systemd and sudo by command.
            names = {item.split()[0].split(">")[0] for item in packages}
            self.assertSetEqual(
                names, {"systemd", "sudo", *helper.PACKAGES[manager].split()}
            )

    def test_private_spool_preflight_is_read_only(self):
        with patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.home)):
            self.assertTrue(helper.private_runtime())
            self.assertFalse((self.home / "gpt-printer").exists())
            self.home.chmod(0o755)
            self.assertFalse(helper.private_runtime())
            self.home.chmod(0o700)
            (self.home / "gpt-printer").symlink_to(self.home)
            self.assertFalse(helper.private_runtime())

    def test_doctor_json_does_not_install_or_activate(self):
        stream = io.StringIO()
        self.run.return_value = result("", 1)
        with (
            patch.object(
                helper.platform, "freedesktop_os_release", return_value={"ID": "arch"}
            ),
            patch.object(helper, "port_free", return_value=False),
            patch.object(sys, "argv", ["gpt-printer", "doctor", "--json"]),
            redirect_stdout(stream),
        ):
            self.assertEqual(helper.main(), 1)
        checks = json.loads(stream.getvalue())["checks"]
        for key in ("listener", "chatgpt", "repository"):
            self.assertEqual(checks[key]["status"], "blocked")
        self.assertIn(call("pacman", "-Q", "chatgpt-bin"), self.run.call_args_list)
        self.execute.assert_not_called()

    def test_consent_required_for_package_install(self):
        checks = {"packages": {"status": "pending", "detail": "Missing cups"}}
        with (
            patch.object(helper, "preflight", return_value=("apt", ["cups"], checks)),
            patch("builtins.input", return_value=""),
            patch.object(sys, "argv", ["setup.py"]),
        ):
            self.assertEqual(helper.main(), 1)
        self.execute.assert_not_called()

    def test_gpg_requires_exactly_one_pinned_key(self):
        fingerprint = "AB" * 20
        public = f"pub:::::::::\nfpr:::::::::{fingerprint}:\n"
        self.run.return_value = result(
            public + "sub:::::::::\nfpr:::::::::" + "1" * 40 + ":\n"
        )
        key = self.home / "signing-key.asc"
        helper.verify_key(key, fingerprint)
        for response in (
            result(public * 2),
            result(public, 1),
            result(""),
            result(public.replace("AB", "BC")),
        ):
            self.run.return_value = response
            with self.assertRaises(helper.SetupError):
                helper.verify_key(key, fingerprint)

    def test_rejected_key_never_configures_repository(self):
        fake = io.BytesIO(b"invalid")
        fake.geturl = lambda: helper.BASE + "/signing-key.asc"
        with (
            patch.object(helper.urllib.request, "urlopen", return_value=fake),
            patch.object(helper, "FINGERPRINT", "AB" * 20),
            self.assertRaises(helper.SetupError),
        ):
            helper.install_packages("apt", ["gpt-printer"])
        self.execute.assert_not_called()

    def test_rejected_package_transaction_removes_only_new_repo_files(self):
        fake = io.BytesIO(b"key")
        fake.geturl = lambda: helper.BASE + "/signing-key.asc"
        present = self.home / "key"
        present.write_bytes(b"key")
        repo = self.home / "source"
        self.execute.side_effect = [None, helper.SetupError("APT unavailable"), None]
        with (
            patch.object(helper.urllib.request, "urlopen", return_value=fake),
            patch.object(helper, "verify_key"),
            patch.dict(helper.REPOS, apt=(present, repo, "test")),
            self.assertRaises(helper.SetupError),
        ):
            helper.install_packages("apt", ["gpt-printer"])
        self.assertEqual(self.execute.call_args, call("sudo", "rm", "--", repo))
        self.assertEqual(present.read_bytes(), b"key")

    def test_queue_name_uri_and_owner(self):
        self.run.side_effect = [
            result(code=1, err="lpstat: No destinations added."),
            result("device for ChatGPT: ipp://foreign\n"),
            result(),
            result(f"device for Other: {helper.URI}\n"),
            result(f"device for chatgpt: {helper.URI}\n"),
            result("Location: someone else"),
            result(f"device for ChatGPT: {helper.URI}\n"),
            result(f"  Location: {helper.OWNER}\n"),
        ]
        self.assertEqual(helper.queue_state(), "absent")
        self.assertEqual(helper.queue_state(), "conflict")
        self.assertEqual(helper.queue_state(), "conflict")
        self.assertEqual(helper.queue_state(), "conflict")
        self.assertEqual(helper.queue_state(), "owned")

    def test_failed_desktop_probe_rolls_back_disabled_cups_and_user_unit(self):
        self.run.return_value = result(code=1)
        with (
            patch.object(helper, "queue_state", return_value="absent"),
            patch.object(helper, "user_active", side_effect=[False, True]),
            patch.object(helper, "ipp_ready", return_value=True),
            patch.object(helper, "automation_ready", return_value=False),
            self.assertRaisesRegex(helper.SetupError, "ChatGPT integration"),
        ):
            helper.activate()
        self.execute.assert_any_call("sudo", "systemctl", "stop", "cups.service")
        self.execute.assert_any_call("sudo", "systemctl", "disable", "cups.socket")
        self.execute.assert_any_call("systemctl", "--user", "disable", helper.UNIT)
        self.assertFalse(
            any("lpadmin" in item.args for item in self.execute.call_args_list)
        )
        self.assertFalse(any(path.exists() for path in helper.files()))

    def test_owned_printer_not_reinstalled_and_only_added_after_probes(self):
        events = []
        self.execute.side_effect = lambda *args: events.append(args)
        with (
            patch.object(
                helper,
                "queue_state",
                side_effect=["absent", "absent", "owned", "owned"],
            ),
            patch.object(
                helper, "ipp_ready", side_effect=lambda: events.append("ipp") or True
            ),
            patch.object(
                helper,
                "automation_ready",
                side_effect=lambda: events.append("desktop") or True,
            ),
        ):
            helper.activate()
            helper.activate()
        updates = [event for event in events if "lpadmin" in event]
        self.assertEqual(len(updates), 1)
        update = updates[0]
        self.assertLess(events.index("ipp"), events.index(update))
        self.assertLess(events.index("desktop"), events.index(update))
        self.assertIn("printer-is-shared=false", update)
        self.assertIn("allow:" + helper.pwd.getpwuid(os.getuid()).pw_name, update)
        self.assertNotIn("-d", update)

    def test_foreign_unit_and_symlink_are_preserved(self):
        path = self.home / "unrelated"
        path.write_text("unrelated")
        link = self.home / "link"
        link.symlink_to(path)
        for location in (path, link):
            with self.assertRaises(helper.SetupError):
                helper.managed(location, b"ours")
        self.assertEqual(path.read_text(), "unrelated")
        self.assertTrue(link.is_symlink())

    def test_uninstall_ignores_foreign_queue_and_is_repeatable(self):
        for path, (contents, _) in helper.files().items():
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(contents)
        with (
            patch.object(helper.os, "getuid", return_value=123),
            patch.object(helper, "queue_state", return_value="conflict"),
            patch.object(helper, "confirm", return_value=True),
        ):
            helper.uninstall()
            helper.uninstall()
        self.assertEqual(
            self.execute.call_args_list,
            [
                call("systemctl", "--user", "disable", "--now", helper.UNIT),
                call("systemctl", "--user", "daemon-reload"),
            ],
        )
