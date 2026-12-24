#!/usr/bin/python3
"""Render the actual chooser under a private Xvfb with a synthetic print job.

Developer dependencies in addition to the application: xvfb, xauth, python3-pil.
Usage: /usr/bin/python3 tools/screenshot.py [--dark] [output.png]
"""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import cairo

ROOT = Path(__file__).resolve().parents[1]


def itinerary(path):
    """A tiny, original vector travel guide for the page preview."""
    with cairo.PDFSurface(str(path), 480, 640) as surface:
        ctx = cairo.Context(surface)

        def ink(rgb):
            ctx.set_source_rgb(*(c / 255 for c in bytes.fromhex(rgb)))

        def text(x, y, size, label, color="133b43", weight=cairo.FONT_WEIGHT_NORMAL):
            ink(color)
            ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, weight)
            ctx.set_font_size(size)
            ctx.move_to(x, y)
            ctx.show_text(label)

        def polygon(color, *points):
            ink(color)
            for point in points:
                ctx.line_to(*point)
            ctx.close_path()
            ctx.fill()

        for page, (title, route) in enumerate(
            [
                ("Lake Lucerne", "LUCERNE   /   VITZNAU   /   RIGI"),
                ("Mount Rigi", "RIGI KULM   /   KALTBAD   /   WEGGIS"),
                ("Old Town", "CHAPEL BRIDGE   /   OLD TOWN"),
            ],
            1,
        ):
            ink("fffaf0")
            ctx.paint()
            text(31, 43, 13, "WEEKEND GUIDE", weight=cairo.FONT_WEIGHT_BOLD)
            text(391, 43, 13, f"0{page} / 03")
            text(29, 113, 56, title, weight=cairo.FONT_WEIGHT_BOLD)
            text(33, 151, 14, route, "527876", cairo.FONT_WEIGHT_BOLD)
            ctx.save()
            ctx.rectangle(30, 185, 420, 359)
            ctx.clip()
            ink("aedfd9")
            ctx.paint()
            ink("ff9c53")
            ctx.arc(323 + 9 * page, 263, 50, 0, 6.29)
            ctx.fill()
            polygon(
                "699fac",
                (0, 420),
                (108, 277),
                (138, 294),
                (202, 226),
                (305, 332),
                (335, 310),
                (455, 412),
                (455, 544),
                (0, 544),
            )
            polygon(
                "fffaf0",
                (144, 287),
                (202, 226),
                (257, 282),
                (222, 267),
                (207, 279),
                (194, 253),
                (178, 278),
                (174, 268),
            )
            polygon(
                "498292",
                (201, 228),
                (304, 332),
                (344, 415),
                (235, 417),
                (195, 321),
                (222, 278),
            )
            polygon(
                "225566",
                (0, 332),
                (89, 315),
                (247, 398),
                (480, 316),
                (480, 482),
                (0, 482),
            )
            polygon("459f9e", (0, 402), (480, 402), (480, 550), (0, 550))
            for x, y, width in [
                (81, 419, 94),
                (318, 439, 102),
                (220, 517, 55),
                (307, 490, 71),
                (155, 456, 52),
                (200, 500, 110),
            ]:
                ink("b6e6d5")
                ctx.rectangle(x, y, width, 2)
                ctx.fill()
            polygon("fffaf0", (267, 405), (267, 479), (219, 479))
            polygon("ffae67", (272, 422), (272, 479), (298, 479))
            polygon("133b43", (214, 484), (305, 484), (292, 494), (227, 494))
            polygon("133b43", (0, 365), (192, 544), (0, 544))
            for x, h in [(60, 114), (86, 151), (118, 93), (142, 57), (31, 80)]:
                polygon("133b43", (x, 507 - h), (x - h * 0.2, 519), (x + h * 0.2, 519))
            ctx.restore()
            text(32, 594, 17, "Central Switzerland", weight=cairo.FONT_WEIGHT_BOLD)
            text(350, 594, 15, "3 days by rail")
            ctx.show_page()


def capture(output):
    from PIL import ImageGrab

    sys.path.insert(0, str(ROOT))
    from gpt_printer import chooser, jobs

    class Demo:
        @staticmethod
        def status():
            return {"ready": True, "dot": "Juniper", "current": True}

    source = Path(os.environ["XDG_RUNTIME_DIR"]) / "Lake Lucerne.pdf"
    itinerary(source)
    app = chooser.Gtk.Application(flags=chooser.Gio.ApplicationFlags.NON_UNIQUE)

    def show(app):
        chooser.install_style()
        window = chooser.Chooser(app, jobs.stage(source), Demo, app.quit)
        window.prompt.get_buffer().set_text(
            "Make a packing list for this trip and flag any tight train connections."
        )
        window.present()
        window.set_focus(None)

        def snap():
            if not window.picture.get_paintable() or not window.attach.get_sensitive():
                return True
            surface = window.get_surface()
            ImageGrab.grab(
                bbox=(0, 0, surface.get_width(), surface.get_height()),
                xdisplay=os.environ["DISPLAY"],
            ).save(output)
            app.quit()
            return False

        chooser.GLib.timeout_add(500, snap)
        chooser.GLib.timeout_add_seconds(8, app.quit)

    app.connect("activate", show)
    app.run([])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dark", action="store_true")
    parser.add_argument(
        "output", nargs="?", type=Path, default=ROOT / "docs/screenshot.png"
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as runtime:
        output = Path(runtime) / "chooser.png"
        subprocess.run(
            [
                "xvfb-run",
                "-a",
                sys.executable,
                "-c",
                "from screenshot import capture; import sys; capture(sys.argv[1])",
                str(output),
            ],
            cwd=ROOT / "tools",
            check=True,
            env={
                **os.environ,
                "XDG_RUNTIME_DIR": runtime,
                "GDK_BACKEND": "x11",
                "GTK_THEME": "Adwaita:dark" if args.dark else "Adwaita",
                "GTK_A11Y": "none",
                "GSK_RENDERER": "cairo",
                "GSETTINGS_BACKEND": "memory",
            },
        )
        args.output.write_bytes(output.read_bytes())


if __name__ == "__main__":
    main()
