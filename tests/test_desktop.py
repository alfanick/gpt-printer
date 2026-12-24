"""Run a real Chromium transport against offline composer fixtures, never an account."""

import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch, Mock

from gpt_printer import bridge
from gpt_printer.desktop import Desktop, route
from gpt_printer.jobs import stage
from gpt_printer.pipe import Pipe

THREAD = "019bbabb-0000-7000-8000-000000000001"


class Routing(unittest.TestCase):
    def test_valid_destinations(self):
        self.assertEqual(route("dot", None)[1], "codex://dots")
        self.assertEqual(route("new", None)[1], "codex://threads/new?mode=chat")
        self.assertEqual(route("current", "chat:test"), ("chat:test", None))
        self.assertEqual(
            route("thread:" + THREAD, None)[1], "codex://threads/" + THREAD
        )
        self.assertEqual(route("https://chatgpt.com/c/123/", None)[0], "chat:123")

    def test_reject_ambiguous_or_external_destinations(self):
        for target in (
            "current",
            "thread:../",
            "https://chatgpt.com/c/x?prompt=bad",
            "codex://threads/new",
            "https://chatgpt.com.evil/c/x",
            "https://user@chatgpt.com/c/x",
            "file:///tmp/x",
        ):
            with self.subTest(target=target), self.assertRaises(RuntimeError):
                route(target, "thread:" + THREAD)

    def test_socket_only_accepts_pending_jobs(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict(os.environ, XDG_RUNTIME_DIR=root),
        ):
            pdf = Path(root) / "test.pdf"
            pdf.write_bytes(b"%PDF-1.4")
            first, second = stage(pdf), stage(pdf)
            bridge._validate_files([str(first.pdf)])
            link = first.pdf.with_name("unrelated.pdf")
            link.symlink_to(pdf)
            for invalid in (
                [],
                [str(pdf)],
                [str(link)],
                [str(first.pdf), str(second.pdf)],
            ):
                with self.assertRaises(RuntimeError):
                    bridge._validate_files(invalid)
            first.retain()
            with self.assertRaises(RuntimeError):
                bridge._validate_files([str(first.pdf)])

    def test_socket_rejects_other_commands(self):
        sender, receiver = socket.socketpair()
        with sender, receiver:
            bridge._write(sender, dict(op="Runtime.evaluate"))
            bridge._serve_one(receiver, Mock())
            self.assertIn("error", bridge._read(sender))

    def test_status_refuses_ambiguous_window(self):
        fake = Mock()
        fake.call.return_value = {
            "targetInfos": [
                {"type": "page", "url": "app://-/index.html", "targetId": i}
                for i in ("1", "2")
            ]
        }
        with self.assertRaises(RuntimeError):
            Pipe.window(fake)

    def test_never_retry_ambiguous_submission(self):
        driver = Desktop(Mock())
        driver._navigate = Mock(return_value={"destination": "dot"})
        driver._upload = Mock()
        driver.status = Mock(side_effect=OSError)
        driver._ui = Mock(side_effect=[{"verified": True}] * 4 + [{"clicked": True}])
        with (
            patch("gpt_printer.desktop.time.sleep"),
            self.assertRaisesRegex(RuntimeError, "could not be confirmed"),
        ):
            driver.deliver("dot", ["test.pdf"], "", True, {})
        self.assertEqual(
            sum(c.args[0] == "submit" for c in driver._ui.call_args_list), 1
        )


# The mock page uses a real HTML file input and contenteditable. Errors and
# selection changes exercise the same JS that runs in the desktop application.
HTML = """
<button data-sidebar-destination="builtin:orbit:abc" aria-current="page">Juniper</button>
<div data-role="composer">
<input type="file" data-role="file-input" multiple hidden>
<div data-codex-composer-root data-dot-composer="primary">
<div data-composer-surface-variant>
<div role="textbox" contenteditable="true"></div>
<div id="files"></div>
<button aria-label="Send">Send</button>
</div></div></div>
<script>
const editor=document.querySelector('[contenteditable]');
window.sent=0;
document.querySelector('input').onchange=event=>{
 for (let file of event.target.files) {
    const b=document.createElement('button');
    b.ariaLabel="Remove "+file.name;
    document.querySelector('#files').append(b);
 }
};
document.querySelector('button[aria-label=Send]').onclick=()=>{
 window.sent++;
 editor.innerText='';
 document.querySelector('#files').replaceChildren();
};
</script>
"""


@unittest.skipUnless(
    os.environ.get("GPT_PRINTER_CHROMIUM"),
    "Set GPT_PRINTER_CHROMIUM to run offline Chromium integration",
)
class OfflineComposer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.pdf = Path(temp.name) / "旅's print.pdf"
        self.pdf.write_bytes(b"%PDF-1.4")
        self.pipe = Pipe(
            [
                os.environ["GPT_PRINTER_CHROMIUM"],
                "--headless",
                "--no-first-run",
                "--disable-background-networking",
                "--disable-extensions",
                "--user-data-dir=" + temp.name,
                "about:blank",
            ]
        )
        self.addCleanup(self.shutdown)
        target = self.pipe.call(
            "Target.createTarget", {"url": "about:blank"}, timeout=30
        )["targetId"]
        self.pipe.target = target
        self.pipe.session = self.pipe.call(
            "Target.attachToTarget", {"targetId": target, "flatten": True}
        )["sessionId"]
        self.pipe.window = lambda: None
        self.pipe.evaluate(
            f"document.open();document.write({json.dumps(HTML)});document.close()"
        )
        self.desktop = Desktop(self.pipe)
        self.snapshot = self.desktop.status()
        self.assertEqual(self.snapshot["dot"], "Juniper")
        self.assertEqual(self.snapshot["destination"], "dot")

    def shutdown(self):
        try:
            self.pipe.call("Browser.close")
        finally:
            self.pipe.close()
            os.waitpid(self.pipe.pid, 0)

    def deliver(self, send):
        with patch("gpt_printer.desktop.subprocess.run"):
            return self.desktop.deliver(
                "dot", [str(self.pdf)], 'Explain "this".', send, self.snapshot
            )

    def test_real_pipe_attach_and_preserve_draft(self):
        self.assertEqual(self.deliver(False), "Attached to draft")
        self.assertEqual(
            self.pipe.evaluate("document.querySelector('input').files[0].name"),
            self.pdf.name,
        )
        self.assertEqual(self.pipe.evaluate("window.sent"), 0)
        with self.assertRaisesRegex(RuntimeError, "already has a draft"):
            self.deliver(True)
        self.assertEqual(self.pipe.evaluate("window.sent"), 0)

    def test_real_pipe_send(self):
        self.assertEqual(self.deliver(True), "Submitted")
        self.assertEqual(self.pipe.evaluate("window.sent"), 1)

    def test_account_switch_blocks_upload(self):
        self.pipe.evaluate(
            """document.querySelector('button').dataset.sidebarDestination='builtin:orbit:second'"""
        )
        with self.assertRaisesRegex(RuntimeError, "account or chat changed"):
            self.deliver(True)
        self.assertEqual(
            self.pipe.evaluate("document.querySelector('input').files.length"), 0
        )

    def test_work_attachment_uses_native_drop(self):
        self.pipe.evaluate(
            """
            const selected = document.querySelector('[aria-current=page]');
            selected.dataset.appActionSidebarThreadKind = 'local';
            selected.dataset.appActionSidebarThreadId = 'local:' + """
            + json.dumps(THREAD)
            + """;
            document.querySelector('[data-dot-composer]').removeAttribute('data-dot-composer');
            const editorBox = document.querySelector('[contenteditable]');
            editorBox.ondragover = e => e.preventDefault();
            editorBox.ondrop = e => {
                e.preventDefault();
                document.querySelector('input').onchange({target:e.dataTransfer});
            };
            """
        )
        with patch("gpt_printer.desktop.subprocess.run"):
            result = self.desktop.deliver(
                "thread:" + THREAD, [str(self.pdf)], "", False, self.desktop.status()
            )
        self.assertEqual(result, "Attached to draft")
        self.assertEqual(self.pipe.evaluate("window.sent"), 0)

    def test_upload_failure_blocks_send(self):
        self.pipe.evaluate(
            """document.querySelector('input').onchange=()=>{
              document.querySelector('#files').setAttribute('role','alert');
            }"""
        )
        with self.assertRaisesRegex(RuntimeError, "upload error"):
            self.deliver(True)
        self.assertEqual(self.pipe.evaluate("window.sent"), 0)
