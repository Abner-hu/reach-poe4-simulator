import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from poe4sim.cli import build_device, build_parser

SRC = os.path.join(os.path.dirname(__file__), "..", "src")


class TestArgs(unittest.TestCase):
    def test_defaults(self):
        args = build_parser().parse_args([])
        self.assertEqual((args.bind, args.port, args.no_tcp, args.pty), ("127.0.0.1", 7001, False, None))

    def test_pty_default_link(self):
        self.assertEqual(build_parser().parse_args(["--pty"]).pty, "/tmp/ttyPOE4")
        self.assertEqual(build_parser().parse_args(["--pty", "/x/y"]).pty, "/x/y")

    def test_pty_mode_is_octal(self):
        self.assertEqual(build_parser().parse_args(["--pty-mode", "666"]).pty_mode, 0o666)

    def test_upoe_profile_enables_alt_pair(self):
        dev = build_device(build_parser().parse_args(["--pse-profile", "upoe"]))
        self.assertTrue(all(p.profile.alt_capable for p in dev.ports))
        dev = build_device(build_parser().parse_args([]))
        self.assertFalse(any(p.profile.alt_capable for p in dev.ports))

    def test_config_file_and_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cfg.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"ports": {"2": {"cal_fail": True}}}, fh)
            args = build_parser().parse_args(
                ["--config", path, "--calibration-time", "5", "--enable-optional-commands"]
            )
            dev = build_device(args)
        self.assertFalse(dev.ports[1].calibrated)
        self.assertEqual(dev.config.calibration_time, 5)
        self.assertTrue(dev.config.optional_commands)


class TestProcess(unittest.TestCase):
    def test_serves_tcp_and_pty(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with tempfile.TemporaryDirectory() as tmp:
            link = os.path.join(tmp, "tty")
            env = dict(os.environ, PYTHONPATH=SRC)
            proc = subprocess.Popen(
                [sys.executable, "-m", "poe4sim", "--port", str(port), "--pty", link, "--lf-terminates"],
                stdout=subprocess.PIPE,
                env=env,
                text=True,
            )
            try:
                for line in proc.stdout:
                    if "ready" in line:
                        break
                with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                    sock.sendall(b"echo hello\n")
                    buf = b""
                    while not buf.endswith(b"RT-PoE4>"):
                        buf += sock.recv(1024)
                self.assertEqual(buf, b"echo hello\r\nhello\r\nRT-PoE4>")
                self.assertTrue(os.path.islink(link))
                fd = os.open(link, os.O_RDWR | os.O_NOCTTY)
                try:
                    os.write(fd, b"version\r")
                    buf = b""
                    deadline = time.monotonic() + 5
                    while not buf.endswith(b"RT-PoE4>") and time.monotonic() < deadline:
                        buf += os.read(fd, 1024)
                finally:
                    os.close(fd)
                self.assertIn(b"RT-PoE4N/24", buf)
            finally:
                proc.terminate()
                proc.wait(10)
                proc.stdout.close()
            self.assertEqual(proc.returncode, 0)
            self.assertFalse(os.path.lexists(link))

    def test_nothing_to_do(self):
        env = dict(os.environ, PYTHONPATH=SRC)
        res = subprocess.run(
            [sys.executable, "-m", "poe4sim", "--no-tcp"], env=env, capture_output=True, text=True, timeout=20
        )
        self.assertNotEqual(res.returncode, 0)


if __name__ == "__main__":
    unittest.main()
