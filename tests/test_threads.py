"""Exercise the local Codex session discovery protocol against a stub child."""

import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from gpt_printer import __version__, threads
from gpt_printer.__main__ import main


class LocalThreads(unittest.TestCase):
    def test_paginated_search_filters_bad_ids_and_finds_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "codex"
            program.write_text("""#!/usr/bin/python3
import json,sys
assert sys.argv[1:] == ["app-server","--stdio"]
assert json.loads(input())["method"] == "initialize"
print('{"id":1,"result":{}}',flush=True)
assert json.loads(input())["method"] == "initialized"
for i in range(2):
    req = json.loads(input())
    assert req["method"] == "thread/list"
    assert not req["params"]["archived"] and req["params"]["useStateDbOnly"]
    assert req["params"]["cursor"] == (None if not i else "next")
    print('{"method":"thread/status/changed","params":{}}')
    page = {"data":[{"id":"invalid"},{
        "id":"00000000-0000-0000-0000-00000000000"+str(i),
        "name":"Packing  list" if i else "Unrelated",
        "cwd":"/home/traveler/Weekends" if i else "/home/traveler/Other"
    }], "nextCursor":"next" if not i else None}
    print(json.dumps({"id":req["id"],"result":page}),flush=True)
""")
            program.chmod(0o700)
            with patch.object(threads, "executable", return_value=str(program)):
                for query in ["weekends", "PACKING"]:
                    result = threads.threads(query)
                    self.assertEqual(len(result), 1)
                    self.assertEqual(result[0]["title"], "Packing list")
                    self.assertEqual(result[0]["project"], "Weekends")

    def test_missing_server_is_actionable(self):
        with (
            patch.object(threads, "executable", return_value="/missing/codex"),
            self.assertRaisesRegex(RuntimeError, "Codex installation"),
        ):
            threads.threads("")

    def test_version_without_gtk(self):
        output = StringIO()
        with (
            patch("sys.argv", ["gpt-printer", "--version"]),
            redirect_stdout(output),
            self.assertRaises(SystemExit) as stop,
        ):
            main()
        self.assertEqual(stop.exception.code, 0)
        self.assertIn(__version__, output.getvalue())

    def test_probe_output_contains_no_private_title(self):
        output = StringIO()
        with (
            patch("sys.argv", ["gpt-printer", "probe"]),
            redirect_stdout(output),
            patch(
                "gpt_printer.bridge.status",
                return_value={"ready": True, "dot": "Private dot"},
            ),
        ):
            self.assertEqual(main(), 0)
        self.assertNotIn("Private dot", output.getvalue())
