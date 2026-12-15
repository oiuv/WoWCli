import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from navpath import nav


RESPONDER = """
import json
import sys

for line in sys.stdin:
    request = json.loads(line)
    print(json.dumps({"id": request["id"], "ok": True, "path": [request["from"], request["to"]]}), flush=True)
"""


class NativeNavigationTests(unittest.TestCase):
    def test_expired_request_reaps_helper_and_next_request_succeeds(self):
        actual_popen = subprocess.Popen
        children = []
        scripts = iter(("import sys, time; sys.stdin.readline(); time.sleep(30)", RESPONDER))

        def start(_args, **kwargs):
            child = actual_popen([sys.executable, "-u", "-c", next(scripts)], **kwargs)
            children.append(child)
            return child

        with patch.object(nav.subprocess, "Popen", side_effect=start):
            with nav.NavClient(data_dir="unused", exe=sys.executable, timeout=5.0) as client:
                origin, goal = (0, 0, 0), (10, 0, 0)
                start_time = time.monotonic()
                with nav.limit_deadline(start_time + 0.5):
                    with self.assertRaises(nav.NavTimeout):
                        client.find_path(0, origin, goal)
                self.assertLess(time.monotonic() - start_time, 3.0)
                self.assertIsNotNone(children[0].poll())
                self.assertEqual(client.find_path(0, origin, goal), [origin, goal])
                self.assertEqual(client.find_path(0, goal, origin), [goal, origin])
                self.assertEqual(len(children), 2)
            self.assertIsNotNone(children[1].poll())

    def test_already_expired_deadline_does_not_start_helper(self):
        with patch.object(nav.subprocess, "Popen") as popen, nav.limit_deadline(time.monotonic()):
            with nav.NavClient(data_dir="unused", exe=sys.executable) as client:
                with self.assertRaises(nav.NavTimeout):
                    client.stats()
        popen.assert_not_called()
