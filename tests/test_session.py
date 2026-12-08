import unittest

from wowcli.session import _command


class SessionCommandTests(unittest.TestCase):
    def test_json_commands_keep_request_ids_and_reject_multiple_lines(self):
        self.assertEqual(_command('{"id":"turn","command":"  state  "}', 5), ("turn", "state"))
        with self.assertRaises(ValueError):
            _command(r'{"command":"state\nexit"}', 5)
