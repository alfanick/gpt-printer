"""Exercise an isolated IPP receiver. Never register a real CUPS destination."""

import importlib.util
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "installer", ROOT / "gpt-printer-setup.py"
)
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class IppIntake(unittest.TestCase):
    def test_pdf_staged_by_real_ipp_hook(self):
        try:
            import cairo
        except ImportError:
            self.skipTest("PyCairo is unavailable for generating a PDF")
        for tool in ("ippeveprinter", "ipptool"):
            if not installer.executable(tool):
                self.skipTest(f"Install the CUPS IPP tools for {tool}")
        try:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            with socket.socket(socket.AF_INET6) as probe:
                probe.bind(("::1", port))
        except OSError as exc:
            self.skipTest(f"Loopback IPv4/IPv6 unavailable: {exc}")

        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            env = dict(
                HOME=folder,
                XDG_RUNTIME_DIR=folder,
                XDG_CONFIG_HOME=folder,
                TMPDIR=folder,
                PATH=installer.SYSTEM_PATH,
                LC_ALL="C",
            )
            spool = home / "gpt-printer-ipp"
            spool.mkdir(mode=0o700)
            cli = home / "test-cli"
            cli.write_text(f"""#!{sys.executable} -B
import sys
sys.path.insert(0, {str(ROOT)!r})
from unittest.mock import patch
from gpt_printer.__main__ import main
with patch("gpt_printer.gui._start_queue"):
    sys.exit(main())
""")
            cli.chmod(0o700)
            with patch.dict(os.environ, env), patch.object(installer, "CLI", cli):
                for path, (content, mode) in installer.files().items():
                    self.assertTrue(path.is_relative_to(home))
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(content)
                    path.chmod(mode)
                    if path.name == installer.UNIT:
                        line = next(
                            s
                            for s in content.splitlines()
                            if s.startswith("ExecStart=")
                        )
                        command = shlex.split(line.removeprefix("ExecStart="))
            command[command.index("-p") + 1] = str(port)
            command = [
                part.replace("%h", folder).replace("%t", folder) for part in command
            ]
            self.assertEqual(command[command.index("-n") + 1], "localhost")
            self.assertEqual(command[command.index("-r") + 1], "off")
            pdf = home / "test.pdf"
            with cairo.PDFSurface(str(pdf), 100, 120) as surface:
                ctx = cairo.Context(surface)
                ctx.move_to(8, 42)
                ctx.show_text("IPP test")
                ctx.show_page()
            uri = f"ipp://127.0.0.1:{port}/ipp/print"
            with subprocess.Popen(
                command,
                cwd=home,
                env=env,
                stderr=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                text=True,
            ) as server:
                try:
                    with patch.object(installer, "URI", uri):
                        for _ in range(30):
                            if server.poll() is not None:
                                reason = server.stderr.read()
                                if "Unable to initialize DNS-SD" in reason:
                                    self.skipTest(
                                        "CUPS build requires a working system D-Bus"
                                    )
                                self.fail(reason)
                            if installer.ipp_ready():
                                break
                            time.sleep(0.1)
                        else:
                            self.fail("IPP receiver did not advertise PDF support")
                    result = subprocess.run(
                        [
                            "ipptool",
                            "-tv",
                            "-T",
                            "5",
                            "-f",
                            str(pdf),
                            uri,
                            "print-job.test",
                        ],
                        cwd=home,
                        env=env,
                        timeout=10,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    for _ in range(100):
                        pending = list((home / "gpt-printer/jobs").glob("*/.pending"))
                        if pending:
                            break
                        time.sleep(0.05)
                    if not pending:
                        server.terminate()
                        self.fail(server.communicate(timeout=5)[1])
                    self.assertEqual(len(pending), 1)
                    (staged,) = pending[0].parent.glob("*.pdf")
                    self.assertEqual(staged.read_bytes(), pdf.read_bytes())
                    self.assertEqual(staged.stat().st_mode & 0o777, 0o600)
                finally:
                    server.terminate()
                    try:
                        server.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        server.kill()
