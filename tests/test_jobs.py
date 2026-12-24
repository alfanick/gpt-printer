import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gpt_printer import gui, jobs


def pdf(path, count=1):
    """A little synthetic PDF with distinct page contents."""
    import cairo

    with cairo.PDFSurface(str(path), 96, 72) as surface:
        ctx = cairo.Context(surface)
        for page in range(count):
            ctx.move_to(6, 24)
            ctx.show_text(f"Test {page + 1}")
            ctx.show_page()
    return path


class PrivateQueue(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, XDG_RUNTIME_DIR=tmp.name)
        env.start()
        self.addCleanup(env.stop)


class SpoolTests(PrivateQueue):
    def test_stage_private_unique_files_in_order(self):
        doc = pdf(self.root / "guide.pdf")
        contents = doc.read_bytes()
        first = jobs.stage(doc, "../../guide.pdf")
        second = jobs.stage(doc, ".\\..\\guide.pdf")
        self.assertNotEqual(first, second)
        self.assertEqual(list(jobs.jobs()), [first, second])
        for job in (first, second):
            self.assertEqual(job.pdf.name, "guide.pdf")
            self.assertEqual(job.pdf.parent.parent, jobs.spool())
            self.assertEqual(job.pdf.read_bytes(), contents)
            self.assertEqual(job.pdf.stat().st_mode & 0o777, 0o600)
            self.assertEqual(job.pdf.parent.stat().st_mode & 0o777, 0o700)
        first.retain()
        self.assertEqual(list(jobs.jobs()), [second])
        second.discard()
        self.assertTrue(first.pdf.is_file())
        self.assertEqual(doc.read_bytes(), contents)

    def test_no_partial_job_on_invalid_input(self):
        source = self.root / "not-a-pdf"
        source.write_bytes(b"Not a PDF")
        with self.assertRaises(RuntimeError):
            jobs.stage(source)
        self.assertEqual(list(jobs.spool().iterdir()), [])

    def test_private_runtime_required(self):
        (self.root / "gpt-printer").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(RuntimeError):
            jobs.spool()

    def test_clean_and_lock(self):
        doc = pdf(self.root / "source.pdf")
        job = jobs.stage(doc)
        job.retain()
        with jobs.queue_lock(), self.assertRaises(RuntimeError):
            jobs.clean(yes=True)
        with (
            contextlib.redirect_stdout(io.StringIO()),
            patch("builtins.input", return_value="n"),
        ):
            self.assertEqual(gui.main(["clean"]), 0)
            self.assertTrue(job.pdf.exists())
            self.assertEqual(gui.main(["clean", "--yes"]), 0)
            self.assertFalse(job.pdf.exists())
        self.assertTrue(doc.exists())

    def test_stream_can_be_staged_while_chooser_holds_lock(self):
        source = pdf(self.root / "incoming.pdf")
        original = source.read_bytes()
        with jobs.queue_lock(), source.open("rb") as stream:
            jobs.stage_stream(stream, "/tmp/Trip\nnotes.pdf")
        source.unlink()
        (job,) = jobs.jobs()
        self.assertEqual(job.pdf.name, "Trip notes.pdf")
        self.assertEqual(job.pdf.read_bytes(), original)

    def test_interrupted_stream_never_publishes_a_partial_job(self):
        class Interrupted(io.BytesIO):
            def read(self, size=-1):
                if self.tell():
                    raise OSError("Disconnected")
                return super().read(size)

        with self.assertRaises(OSError):
            jobs.stage_stream(Interrupted(b"%PDF-" + bytes(4096)), "private")
        self.assertEqual(list(jobs.spool().iterdir()), [])

    def test_open_keeps_local_filename(self):
        source = pdf(self.root / "local.pdf")
        with patch("gpt_printer.gui._queue", return_value=0):
            self.assertEqual(gui.main(["open", str(source)]), 0)
        self.assertEqual(next(jobs.jobs()).pdf.name, source.name)


class RenderingTests(PrivateQueue):
    def test_render_order_and_cache(self):
        source = pdf(self.root / "day-2.pdf", 11)
        job = jobs.stage(source)
        self.assertEqual(jobs.page_count(job), 11)
        self.assertNotEqual(jobs.preview(job, 1), jobs.preview(job, 2))
        self.assertEqual(jobs.attachments(job, 11, png=False, dot=True), [job.pdf])
        images = jobs.attachments(job, 11, png=True, dot=True)
        self.assertEqual(
            [int(p.stem.rsplit("-", 1)[1]) for p in images], list(range(1, 12))
        )
        self.assertTrue(all(p.read_bytes().startswith(b"\x89PNG") for p in images))
        with patch("gpt_printer.jobs._run", side_effect=AssertionError):
            self.assertEqual(jobs.attachments(job, 11, png=True, dot=True), images)

    def test_open_png_and_jpeg(self):
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        for kind in ("png", "jpeg"):
            source = self.root / f"test.{kind}"
            bitmap = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 50, 100)
            bitmap.fill(0xFF8866FF)
            bitmap.savev(str(source), kind, [], [])
            original = source.read_bytes()
            job = jobs.stage(source, images=True)
            self.assertEqual(job.pdf.name, "test.pdf")
            self.assertEqual(jobs.page_count(job), 1)
            self.assertTrue(jobs.preview(job, 1).startswith(b"\x89PNG"))
            self.assertEqual(source.read_bytes(), original)

    def test_dot_limits_only_apply_to_dot(self):
        job = jobs.stage(pdf(self.root / "sample.pdf", 21))
        with self.assertRaisesRegex(RuntimeError, "20 files"):
            jobs.attachments(job, 21, png=True, dot=True)
        with patch.object(jobs, "DOT_FILE_LIMIT", 64):
            with self.assertRaisesRegex(RuntimeError, "20 MiB"):
                jobs.attachments(job, 21, png=False, dot=True)
            self.assertEqual(jobs.attachments(job, 21, png=False, dot=False), [job.pdf])

    def test_render_failures_leave_pdf_and_no_stale_images(self):
        job = jobs.stage(pdf(self.root / "sample.pdf"))
        with self.assertRaises(RuntimeError):
            jobs.attachments(job, 3, png=True, dot=False)
        self.assertFalse((job.pdf.parent / "pages").exists())
        self.assertTrue(job.pdf.exists())
        self.assertTrue(job.pending.exists())
