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
        self.assertIn("libglvnd-gles", helper.PACKAGES["dnf"])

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
            self.assertSetEqual(names, {"systemd", *helper.PACKAGES[manager].split()})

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
            patch.object(sys, "argv", ["gpt-printer", "doctor", "--json"]),
            redirect_stdout(stream),
        ):
            self.assertEqual(helper.main(), 1)
        checks = json.loads(stream.getvalue())["checks"]
        for key in ("chatgpt", "repository"):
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
        self.assertEqual(helper.queue_state(), "absent")
        self.assertEqual(helper.queue_state(), "conflict")
        self.assertEqual(helper.queue_state(), "owned")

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

    def test_only_migrate_exact_legacy_queue(self):
        for who, expected in (("1000", "legacy"), ("other", "conflict")):
            self.run.side_effect = [
                result(f"device for ChatGPT: {helper.LEGACY_URI}"),
                result(f"  Location: GPT Printer local uid {who}"),
            ]
            self.assertEqual(helper.queue_state(), expected)

    def test_configure_enabled_local_printer_without_changing_default(self):
        for previous in ("absent", "legacy"):
            self.execute.reset_mock()
            with patch.object(
                helper, "queue_state", side_effect=[previous, "owned", "owned"]
            ):
                helper.configure_queue()
                helper.configure_queue()
            self.execute.assert_called_once()
            args = self.execute.call_args.args
            self.assertEqual(
                args[:10],
                (
                    "lpadmin",
                    "-h",
                    "localhost",
                    "-p",
                    "ChatGPT",
                    "-E",
                    "-v",
                    helper.URI,
                    "-P",
                    helper.PPD,
                ),
            )
            self.assertIn("printer-is-shared=false", args)
            self.assertIn("allow:all", args)
            self.assertNotIn("-d", args)

    def test_foreign_queue_never_modified(self):
        with patch.object(helper, "queue_state", return_value="conflict"):
            with self.assertRaises(helper.SetupError):
                helper.configure_queue()
            helper.configure_queue(remove=True)
        self.execute.assert_not_called()

    def test_remove_managed_queue_once(self):
        with patch.object(helper, "queue_state", side_effect=["owned", "absent"]):
            helper.configure_queue(remove=True)
            helper.configure_queue(remove=True)
        self.execute.assert_called_once_with(
            "lpadmin", "-h", "localhost", "-x", "ChatGPT"
        )

    def test_installer_upgrades_01_without_requiring_live_chatgpt(self):
        with (
            patch.object(
                helper.platform,
                "freedesktop_os_release",
                return_value={"ID": "debian", "VERSION_ID": "13"},
            ),
            patch.object(helper, "present", return_value=True),
            patch.object(helper, "FINGERPRINT", "A" * 40),
            patch.object(helper, "CLI", Path(sys.executable)),
            patch.object(helper, "scheduler_active", return_value=False),
        ):
            self.run.return_value = result("gpt-printer 0.1.0")
            _, missing, checks = helper.preflight()
        self.assertEqual(missing, ["gpt-printer"])
        for key in ("cups", "repository", "automation", "queue"):
            self.assertEqual(checks[key]["status"], "pending")
        self.execute.assert_not_called()

    def test_single_setup_checks_package_hooks_before_reporting_success(self):
        pending = {"status": "pending", "detail": "Missing"}
        checks = dict.fromkeys(("queue", "menu", "cups"), pending)
        for missing, confirmation in ((["gpt-printer"], True), ([], True), ([], False)):
            with (
                patch.object(
                    helper, "preflight", return_value=("apt", missing, checks)
                ),
                patch.object(helper, "install_packages") as install,
                patch.object(helper, "confirm", return_value=confirmation),
                patch.object(helper, "MAINTAIN", Path(sys.executable)),
                patch.object(helper, "scheduler_active", return_value=True),
                patch.object(helper, "queue_state", return_value="owned"),
                patch.object(helper, "menu_installed", return_value=True),
                patch.object(sys, "argv", ["setup.py"]),
            ):
                self.execute.reset_mock()
                self.assertEqual(helper.main(), 0 if confirmation else 1)
                if missing:
                    install.assert_called_once_with("apt", missing)
                    self.execute.assert_called_once_with("sudo", "-v")
                elif confirmation:
                    self.execute.assert_called_once_with(
                        "sudo", helper.MAINTAIN, "configure"
                    )
                else:
                    self.execute.assert_not_called()

    def test_policy_denied_cups_start_is_not_success(self):
        with (
            patch.object(helper, "MAINTAIN", Path(sys.executable)),
            patch.object(helper, "scheduler_active", return_value=False),
            self.assertRaisesRegex(helper.SetupError, "registration is incomplete"),
        ):
            helper.check_integration()
