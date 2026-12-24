"""Per-login print jobs. A job is visible to consumers only after staging."""

import fcntl
import io
import os
import re
import secrets
import shutil
import stat
import subprocess
import tempfile
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

DOT_FILE_LIMIT = 20 * 1024 * 1024
DOT_COUNT_LIMIT = 20


def spool() -> Path:
    root = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    if not root.is_absolute():
        raise RuntimeError("The session runtime directory must be an absolute path.")
    for directory in (root, root / "gpt-printer", root / "gpt-printer/jobs"):
        if directory != root:
            directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise RuntimeError(
                "The print queue needs a private session runtime directory."
            )
    return directory


@contextmanager
def queue_lock(*, wait=True):
    """Serialize choosers. A second intake waits in its detached child only."""
    with (spool() / ".queue.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            raise RuntimeError(
                "Close the print dialog before cleaning the queue."
            ) from None
        yield


def _filename(name: str) -> str:
    name = re.split(r"[/\\]", name)[-1]
    name = "".join(ch if unicodedata.category(ch)[0] != "C" else " " for ch in name)
    name = " ".join(name.split()).strip(" .-")
    name = (
        re.sub(r"(?i)\.(pdf|png|jpe?g)$", "", name)
        .encode()[:160]
        .decode(errors="ignore")
    )
    return (name.strip(" .-") or "Print job") + ".pdf"


@dataclass(frozen=True)
class Job:
    pdf: Path

    @property
    def pending(self):
        return self.pdf.parent / ".pending"

    def retain(self):
        self.pending.unlink(missing_ok=True)

    def discard(self):
        shutil.rmtree(self.pdf.parent)


def _image_pdf(source, dest):
    # Normalize orientation once. The PNG option then renders at the input dimensions.
    import cairo
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib

    try:
        image = GdkPixbuf.Pixbuf.new_from_file(str(source)).apply_embedded_orientation()
        scale = 72 / 150
        _, encoded = image.save_to_bufferv("png", [], [])
        pixels = cairo.ImageSurface.create_from_png(io.BytesIO(encoded))
        with cairo.PDFSurface(
            dest, image.get_width() * scale, image.get_height() * scale
        ) as page:
            ctx = cairo.Context(page)
            ctx.scale(scale, scale)
            ctx.set_source_surface(pixels)
            ctx.paint()
    except (GLib.Error, cairo.Error):
        raise RuntimeError("Unable to read the selected image.") from None


def stage(source: Path, title: str = "", *, images=False) -> Job:
    """Copy the printer's temporary input before acknowledging the print job."""
    if not source.is_file():
        raise RuntimeError("Choose a regular document file.")
    with source.open("rb") as src:
        return stage_stream(
            src, title or source.name, image_path=source if images else None
        )


def stage_stream(src: BinaryIO, title: str, *, image_path: Path | None = None) -> Job:
    """Publish only completed jobs. CUPS streams a PDF to stdin by default."""
    root = spool()
    draft = Path(tempfile.mkdtemp(dir=root, prefix=".staging-"))
    name = _filename(title)
    try:
        with (draft / name).open("xb") as dst:
            header = src.read(1024)
            if image_path is not None and header.startswith(
                (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")
            ):
                _image_pdf(image_path, dst)
            elif b"%PDF-" in header:
                dst.write(header)
                shutil.copyfileobj(src, dst)
            else:
                raise RuntimeError(
                    "Choose a PDF, PNG or JPEG file."
                    if image_path is not None
                    else "The print job must be a PDF."
                )
        (draft / name).chmod(0o600)
        (draft / ".pending").touch(mode=0o600)
        ready = root / f"{time.time_ns()}-{secrets.token_hex(4)}"
        draft.rename(ready)
        return Job(ready / name)
    except BaseException:
        shutil.rmtree(draft, ignore_errors=True)
        raise


def jobs(*, pending_only=True):
    for directory in sorted(spool().glob("[0-9]*-*")):
        if (
            not re.fullmatch(r"[0-9]+-[a-z0-9_]{8}", directory.name)
            or directory.is_symlink()
            or not directory.is_dir()
        ):
            continue
        for pdf in directory.glob("*.pdf"):
            if pdf.is_symlink() or not pdf.is_file():
                continue
            job = Job(pdf)
            if not pending_only or job.pending.exists():
                yield job


def clean(*, yes=False) -> int:
    with queue_lock(wait=False):
        queued = list(jobs(pending_only=False))
        if not queued:
            print("The print queue is empty.")
            return 0
        print(
            f"Cleaning removes {len(queued)} staged job(s). Local drafts may still need these files."
        )
        if not yes and input("Remove them? [y/N] ").strip().lower() not in {"y", "yes"}:
            return 0
        for job in queued:
            job.discard()
    return 0


def _run(*args) -> bytes:
    try:
        return subprocess.run(
            args,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            timeout=120,
            env={**os.environ, "LC_ALL": "C"},
        ).stdout
    except FileNotFoundError:
        raise RuntimeError(
            "Install Poppler utilities to read and render PDFs."
        ) from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            "Rendering took too long. Try a smaller print range."
        ) from None
    except subprocess.CalledProcessError:
        raise RuntimeError(
            "Could not read this PDF. Check the file and available disk space."
        ) from None


def page_count(job: Job) -> int:
    pages = re.search(rb"^Pages:\s+(\d+)", _run("pdfinfo", job.pdf), re.MULTILINE)
    if not pages or int(pages[1]) < 1:
        raise RuntimeError("The document has no printable pages.")
    return int(pages[1])


def preview(job: Job, page: int) -> bytes:
    return _run(
        "pdftocairo",
        "-png",
        "-singlefile",
        "-f",
        str(page),
        "-scale-to",
        "960",
        job.pdf,
        "-",
    )


def attachments(job: Job, pages: int, *, png: bool, dot: bool) -> list[Path]:
    if dot and png and pages > DOT_COUNT_LIMIT:
        raise RuntimeError(
            "My Dot accepts up to 20 files. Choose PDF or print fewer pages."
        )
    files = [job.pdf]
    if png:
        output = job.pdf.parent / "pages"
        if not output.exists():
            with tempfile.TemporaryDirectory(dir=job.pdf.parent) as tmp:
                _run(
                    "pdftocairo", "-png", "-r", "150", job.pdf, Path(tmp) / job.pdf.stem
                )
                if len(list(Path(tmp).glob("*.png"))) != pages:
                    raise RuntimeError(
                        "Some pages could not be rendered. Try PDF instead."
                    )
                Path(tmp).rename(output)
        files = sorted(
            output.glob("*.png"), key=lambda p: int(p.stem.rsplit("-", 1)[-1])
        )
        if len(files) != pages:
            raise RuntimeError("Some page images are missing. Try PDF instead.")
    for file in files:
        if dot and file.stat().st_size > DOT_FILE_LIMIT:
            raise RuntimeError(
                "My Dot accepts up to 20 MiB per file. Try another format or a smaller print range."
            )
        file.chmod(0o600)
    return files
