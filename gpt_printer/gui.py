"""Print intake runs independently of the desktop and returns after spooling."""

import os
from pathlib import Path
import subprocess
import sys

from . import jobs


def _start_queue():
    # Resolve the package in the source tree and installed lib directory alike.
    subprocess.Popen(
        [sys.executable, "-Es", "-m", "gpt_printer", "queue"],
        cwd=Path(__file__).resolve().parent.parent,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def _queue() -> int:
    with jobs.queue_lock():
        if not next(jobs.jobs(), None):
            return 0
        from .chooser import present_queue

        return present_queue()


def main(args: list[str]) -> int:
    try:
        match args:
            case ["clean"] | ["clean", "--yes"]:
                return jobs.clean(yes="--yes" in args)
            case ["open", source]:
                jobs.stage(Path(source), images=True)
                return _queue()
            case ["intake", source]:
                jobs.stage(Path(source), os.environ.get("IPP_JOB_NAME", ""))
                _start_queue()
                return 0
            case ["queue"]:
                return _queue()
            case _:
                print(
                    "Usage: gpt-printer {open FILE | intake FILE | queue | clean [--yes]}",
                    file=sys.stderr,
                )
                return 2
    except RuntimeError as error:
        print(f"gpt-printer: {error}", file=sys.stderr)
    except EOFError:
        print("No confirmation received. Files were kept.", file=sys.stderr)
    except (OSError, ImportError):
        print(
            "Could not open the print queue. Check runtime directory, input and desktop dependencies.",
            file=sys.stderr,
        )
    return 1
