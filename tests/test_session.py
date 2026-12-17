import unittest

from poe4sim.device import Device, DeviceConfig
from poe4sim.session import Session, join, total_delay


def feed(session, data):
    return join(session.feed(data))


class TestSession(unittest.TestCase):
    def setUp(self):
        self.dev = Device()
        self.s = Session(self.dev)

    def test_characters_are_echoed_as_typed(self):
        self.assertEqual(feed(self.s, b"he"), b"he")
        self.assertEqual(feed(self.s, b"lp"), b"lp")

    def test_cr_runs_command_and_prints_prompt(self):
        out = feed(self.s, b"echo hi\r")
        self.assertEqual(out, b"echo hi\r\nhi\r\nRT-PoE4>")

    def test_empty_line_prints_prompt(self):
        self.assertEqual(feed(self.s, b"\r"), b"\r\nRT-PoE4>")

    def test_commands_split_across_reads(self):
        feed(self.s, b"echo ab")
        self.assertEqual(feed(self.s, b"cd\r"), b"cd\r\nabcd\r\nRT-PoE4>")

    def test_bare_lf_is_ignored_by_default(self):
        self.assertEqual(feed(self.s, b"echo x\n"), b"echo x")
        self.assertEqual(feed(self.s, b"\r"), b"\r\nx\r\nRT-PoE4>")

    def test_crlf_runs_command_once(self):
        out = feed(self.s, b"echo x\r\n")
        self.assertEqual(out, b"echo x\r\nx\r\nRT-PoE4>")

    def test_lf_terminates_option(self):
        s = Session(self.dev, lf_terminates=True)
        self.assertEqual(feed(s, b"echo x\n"), b"echo x\r\nx\r\nRT-PoE4>")
        self.assertEqual(feed(s, b"echo y\r\n"), b"echo y\r\ny\r\nRT-PoE4>")

    def test_backspace_edits_line(self):
        out = feed(self.s, b"echx\x08o ok\r")
        self.assertEqual(out, b"echx\x08 \bo ok\r\nok\r\nRT-PoE4>")
        self.assertEqual(feed(self.s, b"\x7f\r"), b"\r\nRT-PoE4>")

    def test_non_printable_ignored(self):
        self.assertEqual(feed(self.s, b"\x00\xff\x1b"), b"")

    def test_prompt_follows_hostname(self):
        self.assertEqual(feed(self.s, b"hostname bench1\r"), b"hostname bench1\r\nbench1>")

    def test_error_output(self):
        self.assertEqual(feed(self.s, b"p25 status\r"), b"p25 status\r\n! invalid port value\r\nRT-PoE4>")

    def test_overlong_line_is_syntax_error(self):
        out = feed(self.s, b"x" * 400 + b"\r")
        self.assertTrue(out.endswith(b"!Syntax error\r\nRT-PoE4>"))
        self.assertEqual(feed(self.s, b"errors\r").split(b"\r\n")[1][:1], b"1")

    def test_raw_eol_uses_manual_terminators(self):
        s = Session(self.dev, normalize_eol=False)
        feed(s, b"p1 conn on\r")
        out = feed(s, b"p1 meas2\r")
        self.assertEqual(out, b"p1 meas2\r\n:p1 0.0V, 0.0V\n\rRT-PoE4>")
        self.assertEqual(feed(s, b"p1 cl 3\r"), b"p1 cl 3\r\n:p1 class 3\nRT-PoE4>")
        self.assertEqual(feed(s, b"p1 reset\r"), b"p1 reset\r\n:p1 reset\nRT-PoE4>")
        self.assertEqual(feed(s, b"errors\r"), b"errors\r\n0 - no errors have occurred\r\nRT-PoE4>")

    def test_greetings(self):
        self.assertEqual(join(self.s.greeting("none")), b"")
        self.assertEqual(join(self.s.greeting("prompt")), b"RT-PoE4>")
        banner = join(self.s.greeting("banner"))
        self.assertTrue(banner.startswith(b"Reach PoE Tester Model RT-PoE4N/24"))
        self.assertIn(b"Calibrating all ports..\r\n:p1 Autocal OK\r\n", banner)
        self.assertTrue(banner.endswith(b":p24 Autocal OK\r\n\r\nRT-PoE4>"))

    def test_input_dropped_while_busy(self):
        self.s.busy = True
        self.assertEqual(feed(self.s, b"echo x\r"), b"")
        self.s.busy = False
        self.assertEqual(feed(self.s, b"\r"), b"\r\nRT-PoE4>")

    def test_boot_chunks_carry_calibration_delay(self):
        dev = Device(DeviceConfig(calibration_time=2.4))
        s = Session(dev)
        chunks = s.feed(b"*boot\r")
        self.assertAlmostEqual(total_delay(chunks), 2.4)
        self.assertTrue(join(chunks).endswith(b":p24 Autocal OK\r\n\r\nRT-PoE4>"))


if __name__ == "__main__":
    unittest.main()
