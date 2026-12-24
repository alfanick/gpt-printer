"""Exercise the real GTK widgets against a synthetic, local bridge."""

import time
import unittest
import warnings
from unittest.mock import Mock

from gpt_printer import jobs
from tests.test_jobs import PrivateQueue, pdf

try:
    from gpt_printer import chooser
except ImportError:
    chooser = None


@unittest.skipUnless(
    chooser and chooser.Gdk.Display.get_default(),
    "Requires GTK4 and a display (Xvfb works)",
)
class ChooserTests(PrivateQueue):
    @classmethod
    def setUpClass(cls):
        cls.app = chooser.Gtk.Application(flags=chooser.Gio.ApplicationFlags.NON_UNIQUE)
        cls.app.register(None)

    def setUp(self):
        super().setUp()
        self.enterContext(warnings.catch_warnings())
        warnings.filterwarnings(
            "ignore", category=DeprecationWarning, module=r"gi\.events"
        )
        self.bridge = Mock()
        self.bridge.status.return_value = {
            "ready": True,
            "current": True,
            "dot": "Juniper",
        }
        self.bridge.threads.return_value = [
            {"id": "test", "project": "Plans", "title": "Travel"}
        ]
        self.bridge.deliver.return_value = "ok"
        self.job = jobs.stage(pdf(self.root / "test.pdf", 2))
        self.finished = Mock()
        self.window = chooser.Chooser(self.app, self.job, self.bridge, self.finished)
        self.addCleanup(self.window.destroy)
        self.wait(
            lambda: self.window.picture.get_paintable() and not self.window.checking
        )

    def wait(self, predicate):
        context = chooser.GLib.MainContext.default()
        deadline = time.monotonic() + 5
        while not predicate():
            if time.monotonic() > deadline:
                self.fail("Timed out waiting for GTK")
            context.iteration(False)
            time.sleep(0.002)

    def test_preview_paging_and_cancel(self):
        window = self.window
        self.assertEqual(window._target(), "dot")
        self.assertEqual(
            window.destination.get_selected_item().get_string(), "My Dot · Juniper"
        )
        first = window.picture.get_paintable()
        window.next.emit("clicked")
        self.wait(lambda: window.picture.get_paintable() is not first)
        self.assertEqual(window.page, 2)
        self.assertFalse(window.next.get_sensitive())
        window.cancel.emit("clicked")
        self.assertFalse(self.job.pdf.exists())
        self.bridge.deliver.assert_not_called()
        self.finished.assert_called_once()

    def test_default_pdf_draft_and_retention(self):
        window = self.window
        window.prompt.get_buffer().set_text("Review")
        window.attach.emit("clicked")
        self.wait(lambda: window.closed)
        self.bridge.deliver.assert_called_once_with(
            "dot", [self.job.pdf], "Review", False
        )
        self.assertTrue(self.job.pdf.exists())
        self.assertFalse(self.job.pending.exists())

    def test_targets_search_and_image_send(self):
        window = self.window
        window.destination.set_selected(1)
        self.assertEqual(window._target(), "new")
        window.destination.set_selected(2)
        self.assertEqual(window._target(), "current")
        window.destination.set_selected(3)
        for bad in [
            "http://chatgpt.com/c/abc",
            "https://example.org/c/abc",
            "https://chatgpt.com/",
        ]:
            window.link.set_text(bad)
            self.assertFalse(window.send.get_sensitive())
        url = "https://chatgpt.com/c/abc"
        window.link.set_text(url)
        self.assertEqual(window._target(), url)
        window.destination.set_selected(4)
        window.search.set_text("Travel")
        self.wait(
            lambda: window.results and self.bridge.threads.call_args.args == ("Travel",)
        )
        self.assertFalse(window.send.get_sensitive())
        window.threads.set_selected(1)
        self.assertEqual(window._target(), "thread:test")
        window.png.set_active(True)
        window.send.emit("clicked")
        window.send.emit("clicked")
        self.wait(lambda: window.closed)
        self.bridge.deliver.assert_called_once()
        target, files, prompt, send = self.bridge.deliver.call_args.args
        self.assertEqual((target, prompt, send), ("thread:test", "", True))
        self.assertEqual([p.name for p in files], ["test-1.png", "test-2.png"])

    def test_disconnected_refresh_and_absent_dot(self):
        window = self.window
        for ready in (False, True):
            self.bridge.status.return_value = {
                "ready": ready,
                "dot": None,
                "current": False,
            }
            window.refresh.emit("clicked")
            self.wait(lambda: not window.checking)
            self.assertFalse(window.attach.get_sensitive())
        window.destination.set_selected(1)
        self.assertTrue(window.attach.get_sensitive())
        window.destination.set_selected(2)
        self.assertFalse(window.attach.get_sensitive())
        self.bridge.deliver.assert_not_called()

    def test_failed_action_retains_files_and_never_resends(self):
        window = self.window
        self.bridge.deliver.side_effect = RuntimeError("Delivery unconfirmed")
        window.send.emit("clicked")
        self.wait(lambda: not window.busy)
        self.assertEqual(window.notice.get_label(), "Delivery unconfirmed")
        self.assertTrue(window.keep.get_visible())
        window.keep.emit("clicked")
        self.assertTrue(self.job.pdf.exists())
        self.assertFalse(self.job.pending.exists())
        self.bridge.deliver.assert_called_once()
