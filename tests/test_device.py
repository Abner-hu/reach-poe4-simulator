import json
import os
import tempfile
import unittest

from poe4sim.device import (
    ERR_ARGS,
    ERR_BAUD,
    ERR_CAL_FIRST,
    ERR_CLASS,
    ERR_GROUP,
    ERR_PORT,
    ERR_SYNTAX,
    VERSION_STRING,
    Device,
    DeviceConfig,
)


def run(dev, line):
    return [o.text for o in dev.execute(line)]


class Base(unittest.TestCase):
    def setUp(self):
        self.dev = Device()

    def run_cmd(self, line):
        return run(self.dev, line)


class TestGlobalCommands(Base):
    def test_version(self):
        self.assertEqual(self.run_cmd("version"), [VERSION_STRING])
        self.assertEqual(self.run_cmd("vers"), [VERSION_STRING])
        self.assertTrue(VERSION_STRING.startswith("Reach PoE Tester Model RT-PoE4N/24 PN 53-0003-11"))

    def test_version_needs_four_letters(self):
        self.assertEqual(self.run_cmd("ver"), [ERR_SYNTAX])

    def test_help_and_question_mark(self):
        self.assertGreater(len(self.run_cmd("help")), 10)
        self.assertEqual(self.run_cmd("he"), self.run_cmd("?"))
        self.assertEqual(self.run_cmd("h"), [ERR_SYNTAX])

    def test_help_lists_documented_commands(self):
        text = "\n".join(self.run_cmd("help")).replace("[", "").replace("]", "")
        for word in ("version", "errors", "hostname", "baud", "echo", "*boot", "cal", "cap",
                     "class", "upoe", "connect", "detect", "ext", "meas2", "reset", "set",
                     "status", "temp"):
            self.assertIn(word, text)

    def test_errors_flag(self):
        self.assertEqual(self.run_cmd("errors"), ["0 - no errors have occurred"])
        self.assertEqual(self.run_cmd("bogus"), [ERR_SYNTAX])
        self.assertEqual(
            self.run_cmd("err"), ["1 - one or more errors have occurred; error flag reset"]
        )
        self.assertEqual(self.run_cmd("errors"), ["0 - no errors have occurred"])

    def test_informational_output_does_not_set_flag(self):
        self.run_cmd("version")
        self.run_cmd("echo !hello")
        self.run_cmd("p1 status")
        self.assertEqual(self.run_cmd("errors"), ["0 - no errors have occurred"])

    def test_errors_command_itself_does_not_set_flag_and_resets(self):
        self.run_cmd("p25 reset")
        self.run_cmd("errors")
        self.assertEqual(self.run_cmd("errors"), ["0 - no errors have occurred"])

    def test_hostname_changes_prompt(self):
        self.assertEqual(self.dev.prompt, "RT-PoE4>")
        self.assertEqual(self.run_cmd("hostname myTester"), [])
        self.assertEqual(self.dev.prompt, "myTester>")
        self.run_cmd("host Other_1")
        self.assertEqual(self.dev.prompt, "Other_1>")

    def test_hostname_length_limit(self):
        self.run_cmd("hostname " + "a" * 31)
        self.assertEqual(self.dev.hostname, "a" * 31)
        self.assertEqual(self.run_cmd("hostname " + "a" * 32), [ERR_ARGS])
        self.assertEqual(self.dev.hostname, "a" * 31)

    def test_hostname_with_space_rejected(self):
        self.assertEqual(self.run_cmd("hostname two words"), [ERR_ARGS])

    def test_baud(self):
        self.assertEqual(
            self.run_cmd("baudrate 19200"),
            ["Console baud set to 19200. Cycle power or issue *boot to effect change."],
        )
        self.assertEqual(self.dev.pending_baud, 19200)
        self.assertEqual(self.dev.active_baud, 9600)
        self.run_cmd("*boot")
        self.assertEqual(self.dev.active_baud, 19200)

    def test_baud_accepts_all_rates(self):
        for rate in (9600, 19200, 38400, 57600, 115200):
            self.assertIn("Console baud set to %d" % rate, self.run_cmd("baud %d" % rate)[0])

    def test_baud_invalid(self):
        self.assertEqual(self.run_cmd("baud 1200"), [ERR_BAUD])
        self.assertEqual(self.run_cmd("baud fast"), [ERR_BAUD])
        self.assertEqual(self.run_cmd("baud"), [ERR_ARGS])
        self.assertEqual(self.dev.pending_baud, 9600)

    def test_baud_is_sticky_with_state_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            dev = Device(DeviceConfig(state_file=path))
            run(dev, "baud 57600")
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["baud"], 57600)
            again = Device(DeviceConfig(state_file=path))
            self.assertEqual(again.active_baud, 57600)

    def test_echo(self):
        self.assertEqual(self.run_cmd("echo this is a test"), ["this is a test"])
        self.assertEqual(self.run_cmd("*echo  spaced   out"), ["spaced   out"])
        self.assertEqual(self.run_cmd("echo"), [""])

    def test_case_insensitive_commands_preserve_echo_case(self):
        self.assertEqual(self.run_cmd("ECHO Hello"), ["Hello"])
        self.assertEqual(self.run_cmd("VERSION"), [VERSION_STRING])

    def test_boot_resets_state_and_prints_power_on_sequence(self):
        self.run_cmd("hostname foo")
        self.run_cmd("p3 conn on")
        self.run_cmd("bogus")
        out = self.run_cmd("*boot")
        self.assertEqual(out[0], VERSION_STRING)
        self.assertEqual(out[1], "Calibrating all ports..")
        self.assertEqual(out[2:26], [":p%d Autocal OK" % n for n in range(1, 25)])
        self.assertEqual(out[26], "")
        self.assertEqual(self.dev.prompt, "RT-PoE4>")
        self.assertEqual(self.run_cmd("p3 conn"), [":p3 Connect Sig 0"])
        self.assertEqual(self.run_cmd("errors"), ["0 - no errors have occurred"])

    def test_boot_without_star(self):
        self.assertEqual(self.run_cmd("boot")[0], VERSION_STRING)

    def test_star_prefix_only_for_star_commands(self):
        self.assertEqual(self.run_cmd("*version"), [ERR_SYNTAX])

    def test_boot_rejects_arguments(self):
        self.assertEqual(self.run_cmd("*boot now"), [ERR_ARGS])

    def test_line_card_version_mismatch(self):
        dev = Device(DeviceConfig(line_card_mismatch=True))
        out = run(dev, "version")
        self.assertTrue(out[0].startswith("!Reach PoE Tester"))
        self.assertEqual(run(dev, "errors")[0][0], "1")

    def test_empty_line(self):
        self.assertEqual(self.run_cmd(""), [])
        self.assertEqual(self.run_cmd("   "), [])


class TestPrefixes(Base):
    def test_port_prefix_selects_one_port(self):
        self.assertEqual(self.run_cmd("p9 class 3"), [":p9 class 3"])

    def test_no_prefix_applies_to_all_24_ports(self):
        out = self.run_cmd("status")
        self.assertEqual(len(out), 24)
        self.assertEqual(out[0], ":p1 PWR 0, PWR2 0")
        self.assertEqual(out[23], ":p24 PWR 0, PWR2 0")

    def test_group_prefix(self):
        out = self.run_cmd("g2 set 350")
        self.assertEqual(out, [":p%d 350mA" % n for n in range(9, 17)])
        self.assertEqual(len(self.run_cmd("g1 status")), 8)
        self.assertEqual(self.run_cmd("g3 status")[0], ":p17 PWR 0, PWR2 0")
        self.assertEqual(self.run_cmd("g3 status")[-1], ":p24 PWR 0, PWR2 0")

    def test_invalid_port(self):
        for bad in ("p0", "p25", "p", "p100", "p99999999999999999999"):
            self.assertEqual(self.run_cmd(bad + " status"), [ERR_PORT], bad)

    def test_invalid_group(self):
        for bad in ("g0", "g4", "g"):
            self.assertEqual(self.run_cmd(bad + " status"), [ERR_GROUP], bad)

    def test_prefix_is_case_insensitive_and_allows_leading_zero(self):
        self.assertEqual(self.run_cmd("P02 status"), [":p2 PWR 0, PWR2 0"])
        self.assertEqual(len(self.run_cmd("G1 status")), 8)

    def test_prefix_without_command(self):
        self.assertEqual(self.run_cmd("p1"), [ERR_SYNTAX])

    def test_prefix_requires_following_space(self):
        self.assertEqual(self.run_cmd("p1status"), [ERR_SYNTAX])

    def test_prefix_on_global_command_rejected(self):
        self.assertEqual(self.run_cmd("p1 version"), [ERR_SYNTAX])

    def test_unknown_command(self):
        self.assertEqual(self.run_cmd("frobnicate"), [ERR_SYNTAX])
        self.assertEqual(self.run_cmd("p1 frobnicate"), [ERR_SYNTAX])

    def test_ambiguous_abbreviation(self):
        for token in ("c", "ca", "co", "s", "re", "e", "d"):
            self.assertEqual(self.run_cmd(token), [ERR_SYNTAX], token)

    def test_documented_abbreviations(self):
        for line in ("p1 cl 3", "p1 conn on", "p1 det ok", "p1 ext on", "p1 res", "p1 st"):
            self.assertTrue(self.run_cmd(line)[0].startswith(":p1"), line)

    def test_errors_in_prefix_set_flag(self):
        self.run_cmd("p0 status")
        self.assertEqual(self.run_cmd("errors")[0][0], "1")


class TestPortCommands(Base):
    def test_class(self):
        self.assertEqual(self.run_cmd("p9 cl 3"), [":p9 class 3"])
        self.assertEqual(self.run_cmd("p9 class"), [":p9 class 3"])
        self.assertEqual(self.dev.ports[8].cls, 3)

    def test_class_invalid_value(self):
        for bad in ("5", "-1", "x", "10"):
            self.assertEqual(self.run_cmd("p1 class " + bad), [ERR_CLASS], bad)
        self.assertEqual(self.dev.ports[0].cls, 0)

    def test_class_extra_args(self):
        self.assertEqual(self.run_cmd("p1 class 1 2"), [ERR_ARGS])

    def test_cap(self):
        self.assertEqual(self.run_cmd("p2 cap on"), [":p2 cap 1"])
        self.assertEqual(self.run_cmd("p2 cap 0"), [":p2 cap 0"])
        self.assertEqual(self.run_cmd("p2 cap off"), [":p2 cap 0"])
        self.assertEqual(self.run_cmd("p2 cap 1"), [":p2 cap 1"])
        self.assertEqual(self.run_cmd("p2 cap maybe"), [ERR_ARGS])
        self.assertEqual(self.run_cmd("p2 cap"), [":p2 cap 1"])

    def test_on_off_case_insensitive(self):
        self.assertEqual(self.run_cmd("p2 cap ON"), [":p2 cap 1"])

    def test_connect_variants(self):
        self.assertEqual(self.run_cmd("p1 connect on"), [":p1 Connect Sig 1"])
        self.assertEqual(self.dev.ports[0].connect, (1, 1))
        self.assertEqual(self.run_cmd("p1 conn off"), [":p1 Connect Sig 0"])
        self.assertEqual(self.run_cmd("p1 conn 0,1"), [":p1 Connect Sig 0,1"])
        self.assertEqual(self.dev.ports[0].connect, (0, 1))
        self.assertEqual(self.run_cmd("p1 conn 1,0"), [":p1 Connect Sig 1,0"])
        self.assertEqual(self.dev.ports[0].connect, (1, 0))
        self.assertEqual(self.run_cmd("p1 conn 1,1"), [":p1 Connect Sig 1,1"])
        self.assertEqual(self.run_cmd("p1 conn 0,0"), [":p1 Connect Sig 0,0"])
        self.assertEqual(self.run_cmd("p1 conn 2,0"), [ERR_ARGS])
        self.assertEqual(self.run_cmd("p1 conn 1,"), [ERR_ARGS])

    def test_detect(self):
        self.assertEqual(self.run_cmd("p4 det ok"), [":p4 det ok"])
        self.assertEqual(self.run_cmd("p4 detect hi"), [":p4 det hi"])
        self.assertEqual(self.run_cmd("p4 detect low"), [ERR_ARGS])

    def test_ext(self):
        self.assertEqual(self.run_cmd("p1 ext on"), [":p1 Ext Ref 1"])
        self.assertEqual(self.run_cmd("p1 external off"), [":p1 Ext Ref 0"])

    def test_upoe(self):
        self.assertEqual(self.run_cmd("p1 upoe on"), [":p1 upoe 1"])
        self.assertEqual(self.run_cmd("p1 upoe off"), [":p1 upoe 0"])
        self.assertEqual(self.run_cmd("p1 upoe 0,1"), [":p1 upoe 0,1"])
        self.assertEqual(self.run_cmd("p1 upoe 1,1"), [":p1 upoe 1,1"])
        self.assertEqual(self.run_cmd("p1 upoe 3"), [ERR_ARGS])

    def test_reset_restores_defaults(self):
        for cmd in ("conn on", "det ok", "cap on", "cl 3", "ext on", "upoe on", "set 200"):
            self.run_cmd("p5 " + cmd)
        self.assertEqual(self.run_cmd("p5 reset"), [":p5 reset"])
        port = self.dev.ports[4]
        self.assertEqual((port.connect, port.detect, port.cap, port.cls, port.ext), ((0, 0), "hi", 0, 0, 0))
        self.assertEqual(port.upoe_label, "0")

    def test_reset_only_selected_ports(self):
        self.run_cmd("conn on")
        self.run_cmd("g1 reset")
        self.assertEqual(self.dev.ports[0].connect, (0, 0))
        self.assertEqual(self.dev.ports[8].connect, (1, 1))

    def test_reset_rejects_arguments(self):
        self.assertEqual(self.run_cmd("reset connect on"), [ERR_ARGS])

    def test_meas2_unpowered(self):
        self.assertEqual(self.run_cmd("p1 meas2"), [":p1 0.0V, 0.0V"])

    def test_meas2_rejects_arguments(self):
        self.assertEqual(self.run_cmd("p1 meas2 x"), [ERR_ARGS])

    def test_temp(self):
        self.assertEqual(self.run_cmd("p1 temp"), [":p1 temp 25.0C"])

    def test_commands_are_not_chained(self):
        self.assertEqual(self.run_cmd("p1 reset connect on"), [ERR_ARGS])


class TestSet(Base):
    def test_set_reports_value(self):
        self.assertEqual(self.run_cmd("p1 set 350"), [":p1 350mA"])

    def test_set_group_example_from_manual(self):
        out = self.run_cmd("g2 set 350")
        self.assertEqual(out[0], ":p9 350mA")
        self.assertEqual(out[7], ":p16 350mA")

    def test_set_minimum(self):
        self.assertEqual(self.run_cmd("p1 set 3"), [":p1 10mA (min)"])
        self.assertEqual(self.run_cmd("p1 set 0"), [":p1 10mA (min)"])
        self.assertEqual(self.run_cmd("p1 set 10"), [":p1 10mA"])

    def test_set_limit_single_pair(self):
        self.assertEqual(self.run_cmd("p1 set 880"), [":p1 880mA"])
        self.assertEqual(self.run_cmd("p1 set 881"), ["! Error: set limit is 880mA"])
        self.assertEqual(self.dev.ports[0].load_ma, 880)

    def test_set_limit_dual_pair(self):
        self.run_cmd("p1 conn on")
        self.assertEqual(self.run_cmd("p1 set 1399"), [":p1 1399mA"])
        self.assertEqual(self.run_cmd("p1 set 1400"), ["! Error: set limit is 1400mA"])

    def test_set_error_applies_to_no_port(self):
        self.assertEqual(self.run_cmd("set 2000"), ["! Error: set limit is 880mA"])
        self.assertTrue(all(p.load_ma == 10 for p in self.dev.ports))

    def test_set_invalid_args(self):
        for bad in ("", "abc", "-5", "1.5"):
            self.assertEqual(self.run_cmd("p1 set " + bad), [ERR_ARGS], bad)

    def test_set_mps_not_available_by_default(self):
        self.assertEqual(self.run_cmd("g2 set 10 mps 60 240"), [ERR_ARGS])


class TestCalibration(unittest.TestCase):
    def setUp(self):
        self.dev = Device(DeviceConfig(ports={3: {"cal_fail": True}}))

    def test_power_on_failure_sets_flag(self):
        self.assertEqual(run(self.dev, "errors")[0][0], "1")

    def test_boot_shows_failure(self):
        out = run(self.dev, "*boot")
        self.assertIn("!p3 Autocal FAIL", out)
        self.assertIn(":p4 Autocal OK", out)

    def test_set_and_class_need_calibration(self):
        self.assertEqual(run(self.dev, "p3 set 20"), [ERR_CAL_FIRST])
        self.assertEqual(run(self.dev, "p3 class 2"), [ERR_CAL_FIRST])
        self.assertEqual(run(self.dev, "set 20"), [ERR_CAL_FIRST])
        self.assertEqual(run(self.dev, "p4 set 20"), [":p4 20mA"])

    def test_class_query_and_other_commands_work_without_calibration(self):
        self.assertEqual(run(self.dev, "p3 class"), [":p3 class 0"])
        self.assertEqual(run(self.dev, "p3 conn on"), [":p3 Connect Sig 1"])

    def test_cal_command(self):
        self.assertEqual(run(self.dev, "p3 cal"), ["!p3 Autocal FAIL"])
        self.assertEqual(run(self.dev, "p4 cal"), [":p4 Autocal OK"])
        self.assertEqual(len(run(self.dev, "cal")), 24)

    def test_cal_recovers_when_fault_cleared(self):
        self.dev.ports[2].profile.cal_fail = False
        self.assertEqual(run(self.dev, "p3 cal"), [":p3 Autocal OK"])
        self.assertEqual(run(self.dev, "p3 set 20"), [":p3 20mA"])

    def test_cal_rejects_arguments(self):
        self.assertEqual(run(self.dev, "cal now"), [ERR_ARGS])

    def test_calibration_delays(self):
        dev = Device(DeviceConfig(calibration_time=12.0))
        outs = dev.execute("*boot")
        self.assertAlmostEqual(sum(o.delay for o in outs), 12.0)


class TestPowerModel(Base):
    def bring_up(self, port="p1", cls="3", conn="on"):
        for cmd in ("reset", "connect " + conn, "detect ok", "class " + cls, "set 20"):
            self.run_cmd(port + " " + cmd)

    def test_not_powered_until_connected_with_valid_signature(self):
        self.run_cmd("p1 reset")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 0, PWR2 0"])
        self.run_cmd("p1 conn on")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 0, PWR2 0"])
        self.run_cmd("p1 det ok")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 1, PWR2 0"])
        self.assertEqual(self.run_cmd("p1 meas2"), [":p1 50.5V, 0.0V"])

    def test_invalid_signature_not_powered(self):
        self.bring_up()
        self.run_cmd("p1 detect hi")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 0, PWR2 0"])

    def test_capacitor_defeats_detection(self):
        self.bring_up()
        self.run_cmd("p1 cap on")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 0, PWR2 0"])
        self.run_cmd("p1 cap off")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 1, PWR2 0"])

    def test_af_overload_sequence_appendix_b4(self):
        self.bring_up(cls="3")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 1, PWR2 0"])
        self.run_cmd("p1 set 350")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 1, PWR2 0"])
        self.run_cmd("p1 set 390")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 0, PWR2 0"])
        self.assertEqual(self.run_cmd("p1 meas2"), [":p1 0.0V, 0.0V"])

    def test_at_overload_sequence_appendix_b5(self):
        self.bring_up(cls="4")
        self.run_cmd("p1 set 600")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 1, PWR2 0"])
        self.run_cmd("p1 set 660")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 0, PWR2 0"])

    def test_overload_latches_until_reconnect(self):
        self.bring_up(cls="3")
        self.run_cmd("p1 set 390")
        self.run_cmd("p1 set 100")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 0, PWR2 0"])
        self.run_cmd("p1 conn off")
        self.run_cmd("p1 conn on")
        self.assertEqual(self.run_cmd("p1 status"), [":p1 PWR 1, PWR2 0"])

    def test_upoe_pse_powers_both_pairs_appendix_b6(self):
        dev = Device(DeviceConfig(pse_defaults={"alt_capable": True}))
        for cmd in ("reset", "connect on", "detect ok", "class 4", "upoe on", "set 20"):
            run(dev, "p1 " + cmd)
        self.assertEqual(run(dev, "p1 status"), [":p1 PWR 1, PWR2 1"])
        self.assertEqual(run(dev, "p1 meas2"), [":p1 50.5V, 50.5V"])
        run(dev, "p1 set 1200")
        self.assertEqual(run(dev, "p1 status"), [":p1 PWR 1, PWR2 1"])
        run(dev, "p1 set 1320")
        self.assertEqual(run(dev, "p1 status"), [":p1 PWR 0, PWR2 0"])

    def test_pairs_connect_individually(self):
        dev = Device(DeviceConfig(pse_defaults={"alt_capable": True}))
        for cmd in ("connect 0,1", "detect ok"):
            run(dev, "p1 " + cmd)
        self.assertEqual(run(dev, "p1 status"), [":p1 PWR 0, PWR2 1"])
        self.assertEqual(run(dev, "p1 meas2"), [":p1 0.0V, 50.5V"])

    def test_load_gated_to_100ma_until_required_pair_is_good(self):
        dev = Device(DeviceConfig(pse_defaults={"alt_capable": True}))
        for cmd in ("connect 1,0", "detect ok", "class 3", "upoe on", "set 390"):
            run(dev, "p1 " + cmd)
        self.assertEqual(run(dev, "p1 status"), [":p1 PWR 1, PWR2 0"])
        run(dev, "p1 conn 1,1")
        self.assertEqual(run(dev, "p1 status"), [":p1 PWR 1, PWR2 1"])

    def test_absent_pse(self):
        dev = Device(DeviceConfig(ports={2: {"present": False}}))
        for cmd in ("connect on", "detect ok"):
            run(dev, "g1 " + cmd)
        self.assertEqual(run(dev, "p1 status"), [":p1 PWR 1, PWR2 0"])
        self.assertEqual(run(dev, "p2 status"), [":p2 PWR 0, PWR2 0"])

    def test_negative_polarity_and_custom_voltage(self):
        dev = Device(DeviceConfig(ports={1: {"negative_polarity": True, "voltage": 53.2}}))
        for cmd in ("connect on", "detect ok"):
            run(dev, "p1 " + cmd)
        self.assertEqual(run(dev, "p1 meas2"), [":p1 -53.2V, 0.0V"])

    def test_over_temperature_shutdown(self):
        dev = Device(DeviceConfig(ports={1: {"over_temp": True}}))
        for cmd in ("connect on", "detect ok"):
            run(dev, "p1 " + cmd)
        out = run(dev, "p1 status")
        self.assertEqual(out[0], ":p1 PWR 0, PWR2 0")
        self.assertTrue(out[1].startswith("!p1 over temperature"))
        self.assertEqual(run(dev, "errors")[0][0], "1")

    def test_temperature_rises_with_load(self):
        self.bring_up(cls="3")
        self.run_cmd("p1 set 300")
        self.assertAlmostEqual(float(self.run_cmd("p1 temp")[0].split()[2][:-1]), 26.5)
        self.assertEqual(self.run_cmd("p9 temp"), [":p9 temp 25.0C"])


class TestOptionalCommands(unittest.TestCase):
    def test_short_unavailable_by_default(self):
        self.assertEqual(run(Device(), "p1 short on"), [ERR_SYNTAX])
        self.assertEqual(run(Device(), "p1 sh on"), [ERR_SYNTAX])

    def test_short(self):
        dev = Device(DeviceConfig(optional_commands=True))
        for cmd in ("connect on", "detect ok"):
            run(dev, "p1 " + cmd)
        self.assertEqual(run(dev, "p1 short on"), [":p1 short 1"])
        self.assertEqual(run(dev, "p1 status"), [":p1 PWR 0, PWR2 0"])
        self.assertEqual(run(dev, "p1 sh off"), [":p1 short 0"])
        self.assertEqual(run(dev, "p1 status"), [":p1 PWR 1, PWR2 0"])

    def test_set_mps(self):
        dev = Device(DeviceConfig(optional_commands=True))
        out = run(dev, "g2 set 10 mps 60 240")
        self.assertEqual(out[0], ":p9 10mA MPS on 60ms, off 240ms")
        self.assertEqual(len(out), 8)
        self.assertEqual(run(dev, "p1 set 10 mps 60"), [ERR_ARGS])
        self.assertEqual(run(dev, "p1 set 10 foo 60 240"), [ERR_ARGS])


class TestConfig(unittest.TestCase):
    def test_unknown_keys_rejected(self):
        with self.assertRaises(ValueError):
            DeviceConfig.from_dict({"bogus": 1})
        with self.assertRaises(ValueError):
            Device(DeviceConfig.from_dict({"ports": {"1": {"bogus": 1}}}))
        with self.assertRaises(ValueError):
            DeviceConfig.from_dict({"ports": {"25": {}}})

    def test_from_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"ambient_c": 30.0, "ports": {"7": {"voltage": 48.0}}}, fh)
        try:
            dev = Device(DeviceConfig.from_file(fh.name))
        finally:
            os.unlink(fh.name)
        self.assertEqual(dev.ports[6].profile.voltage, 48.0)
        self.assertEqual(run(dev, "p1 temp"), [":p1 temp 30.0C"])


if __name__ == "__main__":
    unittest.main()
