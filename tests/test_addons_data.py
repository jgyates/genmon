#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_addons_data.py
# PURPOSE: Tests for the add-ons that read a tank or sensor and send the data to
#          genmon (set_tank_data and similar commands): what they read, what
#          they send, and what happens when a reading fails.
#
#          Nothing is read or sent: genmon, threads, the web services and the
#          hardware are fakes, see addon_fixture.py. The add-ons' own API
#          clients (genmonlib/mytankutility.py, mycentriconnect.py) are real;
#          the web requests under them are fakes.
#
#   USAGE: from the root of the repository:
#              python3 -m unittest discover -s tests
#          or only these tests:
#              python3 -m unittest tests.test_addons_data
#
# -------------------------------------------------------------------------------

import configparser
import contextlib
import datetime
import io
import os
import runpy
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import requests  # noqa: E402

from addon_fixture import AddOnFixture  # noqa: E402

TANK_DATA = "generator: set_tank_data="


class FakeResponse(object):
    def __init__(self, status_code, data):
        self.status_code, self.data = status_code, data
        self.text = str(data)

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code != 200:
            raise requests.exceptions.HTTPError("HTTP %d" % self.status_code)


class FakeWeb(object):
    """requests.get: answers by the end of the URL; a value of an int is an
    HTTP error with that status."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        for end, answer in self.answers.items():
            if url.endswith(end):
                if isinstance(answer, int):
                    return FakeResponse(answer, {})
                return FakeResponse(200, answer)
        return FakeResponse(404, {})


def epoch_ms(when):
    return int(when.timestamp() * 1000)


# -------------------------------------------------------------------------------
class TankUtilityTests(unittest.TestCase):
    """gentankutil.py with genmonlib/mytankutility.py"""

    READING = datetime.datetime(2026, 11, 1, 8, 30, 0)

    def tank(self, name, percent, **extra):
        device = {"name": name, "capacity": 500, "battery_crit": False, "battery_warn": False,
                  "lastReading": {"tank": percent, "temperature": 41.5,
                                  "time": epoch_ms(self.READING)}}
        device.update(extra)
        return {"device": device}

    def start(self, answers, **settings):
        self.web = FakeWeb(answers)
        conf = {"username": "me", "password": "pw", "tank_name": "Main Tank", "tank_name_2": ""}
        conf.update(settings)
        fixture = AddOnFixture("gentankutil", "GenTankData", conf,
                               patches=[((requests, "get"), self.web)])
        self.addCleanup(fixture.stop)
        return fixture.start()

    def answers(self, tank2=None):
        return {"getToken": {"token": "TOKEN"}, "devices": {"devices": ["d1", "d2"]},
                "devices/d1": self.tank("Main Tank", 55.256),
                "devices/d2": tank2 if tank2 is not None else self.tank("Shed Tank", 80)}

    def test_one_tank(self):
        fixture = self.start(self.answers())
        fixture.run_thread("TankCheckThread")
        self.assertEqual(fixture.commands(TANK_DATA), [{
            "Tank Name": "Main Tank", "Capacity": 500, "Percentage": 55.26, "Battery": "OK",
            "Temperature": 41.5, "Reading Time": str(self.READING)}])
        # the token is sent with each request
        self.assertEqual(self.web.calls[-1][1]["params"], (("token", "TOKEN"),))

    def test_two_tanks(self):
        fixture = self.start(self.answers(), tank_name_2="Shed Tank")
        fixture.run_thread("TankCheckThread")
        data = fixture.commands(TANK_DATA)[0]
        self.assertEqual(data["Percentage"], 55.26)
        self.assertEqual(data["Percentage2"], 80.0)
        self.assertEqual(data["Reading Time2"], str(self.READING))

    def test_second_tank_reading_fails(self):
        # tank 2's reading fails after it was found at login: tank 1's values
        # must not be sent as tank 2's
        fixture = self.start(self.answers(), tank_name_2="Shed Tank")
        fixture.run_thread("TankCheckThread")  # logs in and finds both tanks
        self.web.answers["devices/d2"] = 500
        fixture.run_thread("TankCheckThread")
        data = fixture.commands(TANK_DATA)[-1]
        self.assertEqual(data["Percentage"], 55.26)
        self.assertNotIn("Percentage2", data)

    def test_battery(self):
        fixture = self.start(self.answers())
        self.web.answers["devices/d1"] = self.tank("Main Tank", 50, battery_warn=True)
        fixture.run_thread("TankCheckThread")
        self.assertEqual(fixture.commands(TANK_DATA)[0]["Battery"], "Warning")

    def test_login_fails(self):
        fixture = self.start({"getToken": 401})
        fixture.run_thread("TankCheckThread")
        self.assertEqual(fixture.commands(TANK_DATA), [])


# -------------------------------------------------------------------------------
class CentriConnectTests(unittest.TestCase):
    """gencentriconnect.py with genmonlib/mycentriconnect.py"""

    def start(self, data):
        self.web = FakeWeb({"/centriconnect/U1/device/D1/all-data": data})
        fixture = AddOnFixture("gencentriconnect", "GenTankData",
                               {"user_id": "U1", "device_id": "D1", "device_auth": "123456"},
                               patches=[((requests, "get"), self.web)])
        self.addCleanup(fixture.stop)
        return fixture.start()

    def test_tank_data(self):
        fixture = self.start({"D1": {"DeviceName": "White Cloud", "TankLevel": 42.0, "TankSize": 500,
                                     "BatteryVolts": 4.0, "LastPostTimeIso": "2024-10-25 18:00:35.378000"}})
        fixture.run_thread("TankCheckThread")
        data = fixture.commands(TANK_DATA)[0]
        self.assertEqual(data["Tank Name"], "White Cloud")
        self.assertEqual(data["Capacity"], 500)
        self.assertEqual(data["Percentage"], 42.0)
        self.assertEqual(data["Reading Time"], "2024-10-25 18:00:35.378000")
        self.assertEqual(self.web.calls[0][1]["params"], {"device_auth": "123456"})

    def test_unknown_device(self):
        fixture = self.start({"Result": "Device does not exist."})
        fixture.run_thread("TankCheckThread")
        self.assertEqual(fixture.commands(TANK_DATA), [])


# -------------------------------------------------------------------------------
class NeeVoTests(unittest.TestCase):
    """genneevo.py"""

    TANKS = [{"SerialNumber": "111", "Level": 30, "TankCapacity": 1000, "CustomName": "Front",
              "LastReadingDate": "2026-11-01T08:00:00"},
             {"SerialNumber": "222", "Level": 70, "TankCapacity": 400, "CustomName": ""}]

    def start(self, data, **settings):
        self.web = FakeWeb({"GetAllDisplayPropaneDevices": data})
        conf = {"username": "me", "password": "pw", "capacity": "0", "serial_number": ""}
        conf.update(settings)
        fixture = AddOnFixture("genneevo", "GenNeeVo", conf,
                               patches=[((requests, "get"), self.web)])
        self.addCleanup(fixture.stop)
        return fixture.start()

    def test_first_tank(self):
        fixture = self.start(self.TANKS)
        fixture.run_thread("TankCheckThread")
        # the API's capacity is in liters
        self.assertEqual(fixture.commands(TANK_DATA), [{
            "Tank Name": "Front", "Capacity": 264.2, "Percentage": 30,
            "Reading Time": "2026-11-01T08:00:00"}])

    def test_tank_by_serial_number(self):
        fixture = self.start(self.TANKS, serial_number="222", capacity="100", tank_name="Back")
        fixture.run_thread("TankCheckThread")
        # the configured capacity and name are used when given
        self.assertEqual(fixture.commands(TANK_DATA), [{
            "Tank Name": "Back", "Capacity": 100.0, "Percentage": 70}])

    def test_unknown_serial_number(self):
        fixture = self.start(self.TANKS, serial_number="999")
        fixture.run_thread("TankCheckThread")
        self.assertEqual(fixture.commands(TANK_DATA), [])



# -------------------------------------------------------------------------------
class TempTests(unittest.TestCase):
    """gentemp.py: 1-wire temperature sensors"""

    SENSORS = {
        "/sys/bus/w1/devices/28-000001/w1_slave":
            "72 01 4b 46 7f ff 0e 10 57 : crc=57 YES\n72 01 4b 46 7f ff 0e 10 57 t=25000\n",
        "/sys/bus/w1/devices/3b-000002/w1_slave":
            "10 0d 00 : crc=a1 YES\n10 0d 00 t=210500\n",
        "/sys/bus/w1/devices/28-000003/w1_slave":
            "00 00 : crc=00 NO\n00 00 t=0\n",   # a CRC error: not used
    }

    def start(self, **settings):
        self.files = dict(self.SENSORS)

        def fake_glob(pattern):
            prefix = pattern.split("devices/")[1].split("*")[0]
            return [p for p in self.files if p.split("devices/")[1].startswith(prefix)]

        def fake_open(path, mode="r"):
            return io.StringIO(self.files[path])

        import glob as glob_module
        fixture = AddOnFixture("gentemp", "GenTemp", settings,
                               patches=[((glob_module, "glob"), fake_glob),
                                        ("open", fake_open)])
        self.addCleanup(fixture.stop)
        return fixture.start()

    def test_readings_sent(self):
        fixture = self.start(use_metric="False", device_labels="", blacklist="")
        fixture.run_thread("GenTempThread")
        self.assertEqual(fixture.commands("generator: set_sensor_data="), [[
            {"28-000001": "77.00 F"}, {"3b-000002": "410.90 F"}]])

    def test_labels_metric_and_gauges(self):
        fixture = self.start(use_metric="True", device_labels="Engine, Exhaust",
                             device_nominal_values="40, 300", device_max_values="120, 600",
                             blacklist="")
        # the gauges are sent once, when the add-on starts
        self.assertEqual(fixture.commands("generator: set_external_gauge_data="), [[
            {"max": 120, "min": 0, "nominal": 40, "title": "Engine", "units": "C",
             "type": "temperature", "exclude_gauge": False, "from": "gentemp"},
            {"max": 600, "min": 0, "nominal": 300, "title": "Exhaust", "units": "C",
             "type": "temperature", "exclude_gauge": False, "from": "gentemp"}]])
        fixture.run_thread("GenTempThread")
        self.assertEqual(fixture.commands("generator: set_sensor_data="),
                         [[{"Engine": "25.00 C"}, {"Exhaust": "210.50 C"}]])

    def test_only_changed_readings_sent(self):
        fixture = self.start(use_metric="True", device_labels="", blacklist="")
        fixture.run_thread("GenTempThread")
        self.files["/sys/bus/w1/devices/3b-000002/w1_slave"] = "10 : crc=a1 YES\n10 t=211000\n"
        fixture.run_thread("GenTempThread")
        self.assertEqual(fixture.commands("generator: set_sensor_data=")[-1],
                         [{"3b-000002": "211.00 C"}])

    def test_labels_in_device_id_order(self):
        # the folders can be listed in any order: the labels follow the IDs
        self.SENSORS = dict(reversed(list(self.SENSORS.items())))
        self.SENSORS["/sys/bus/w1/devices/28-000000/w1_slave"] = (
            "50 01 : crc=57 YES\n50 01 t=21000\n")
        fixture = self.start(use_metric="True", device_labels="First, Second, Third", blacklist="")
        fixture.run_thread("GenTempThread")
        self.assertEqual(fixture.commands("generator: set_sensor_data="), [[
            {"First": "21.00 C"}, {"Second": "25.00 C"}, {"Third": "210.50 C"}]])

    def test_wait_after_an_error(self):
        # the normal poll time (it was 60 times the poll time)
        fixture = self.start(poll_frequency="30", blacklist="")
        waits = []
        with mock.patch.object(fixture.addon, "ParseData", side_effect=ValueError("bad")), \
                mock.patch.object(fixture.addon, "WaitForExit",
                                  side_effect=lambda name, t: waits.append(t) or True), \
                mock.patch.object(fixture.module.time, "sleep"):
            fixture.addon.GenTempThread()
        self.assertEqual(waits, [30.0])

    def test_blacklist(self):
        fixture = self.start(use_metric="True", device_labels="", blacklist="3b-000002")
        fixture.run_thread("GenTempThread")
        self.assertEqual(fixture.commands("generator: set_sensor_data="),
                         [[{"28-000001": "25.00 C"}]])



# -------------------------------------------------------------------------------
class TankDIYTests(unittest.TestCase):
    """gentankdiy.py with genmonlib/gaugediy.py, gauge type 1: an ADS1115 ADC on I2C"""

    # the ADC input of each tank, from the config byte genmon writes
    CHANNEL = {0xC1: 0, 0xD1: 1, 0xE1: 2, 0xF1: 3}

    def start(self, readings, **settings):
        """readings: ADC steps (0.1875 mV each) for each tank, or an exception"""
        test = self

        class SMBus(object):
            def __init__(self, channel):
                self.tank = 0

            def write_byte(self, address, value):
                pass

            def write_i2c_block_data(self, address, register, data):
                self.tank = test.CHANNEL[data[0]]

            def read_i2c_block_data(self, address, register, length):
                reading = readings[self.tank]
                if isinstance(reading, Exception):
                    raise reading
                reading &= 0xFFFF  # the ADC sends a signed 16 bit value
                return [reading >> 8, reading & 0xFF]

        conf = {"gauge_type": "1", "nb_tanks": "1", "mv_per_step": "187.5",
                "volts_to_percent_multiplier": "20.0"}
        conf.update(settings)
        return self.start_with_bus(SMBus, conf)

    @staticmethod
    def angle_bus(volts):
        """the ADC of gauge type 2. volts: for each ADC input, or an exception"""

        class SMBus(object):
            def __init__(self, channel):
                self.pin = 0

            def write_byte(self, address, value):
                pass

            def write_word_data(self, address, register, value):
                self.pin = ((value >> 4) & 0x07) - 4

            def read_word_data(self, address, register):
                return 0x8000  # conversion complete

            def read_i2c_block_data(self, address, register, length):
                reading = volts[self.pin]
                if isinstance(reading, Exception):
                    raise reading
                steps = int(round(reading / 4.096 * 32767))
                return [steps >> 8, steps & 0xFF]

            def close(self):
                pass

        return SMBus

    def start_angle_gauge(self, volts, **settings):
        """gauge type 2, a magnetic angle sensor. volts: for each ADC input, or an exception"""
        conf = {"gauge_type": "2", "nb_tanks": "1"}
        conf.update(settings)
        return self.start_with_bus(self.angle_bus(volts), conf)

    def start_with_bus(self, bus_class, conf):
        smbus = types.ModuleType("smbus")
        smbus.SMBus = bus_class
        # gaugediy looks for /dev/i2c-<n> to check i2c is enabled
        import glob as glob_module
        real_glob = glob_module.glob

        def fake_glob(pattern, *args, **kwargs):
            if pattern.startswith("/dev/i2c-"):
                return ["/dev/i2c-1"]
            return real_glob(pattern, *args, **kwargs)

        fixture = AddOnFixture("gentankdiy", "GenTankData", conf, modules={"smbus": smbus},
                               patches=[((glob_module, "glob"), fake_glob)],
                               reimport=["genmonlib.gaugediy"])
        self.addCleanup(fixture.stop)
        return fixture.start()

    def test_one_tank(self):
        # 13333 steps = 2.50 V = 50%
        fixture = self.start({0: 13333})
        fixture.run_thread("TankCheckThread")
        self.assertEqual(fixture.commands(TANK_DATA),
                         [{"Tank Name": "External Tank", "Capacity": 0, "Percentage": 50.0}])

    def test_two_tanks(self):
        fixture = self.start({0: 13333, 1: 21333}, nb_tanks="2")
        fixture.run_thread("TankCheckThread")
        data = fixture.commands(TANK_DATA)[0]
        self.assertEqual((data["Percentage"], data["Percentage2"]), (50.0, 80.0))

    def test_read_error_is_not_an_empty_tank(self):
        # a failed I2C read must not be sent as 0% (a false low fuel warning)
        fixture = self.start({0: OSError("I2C error")})
        fixture.run_thread("TankCheckThread")
        self.assertEqual(fixture.commands(TANK_DATA), [])

    def test_second_tank_read_error(self):
        fixture = self.start({0: 13333, 1: OSError("I2C error")}, nb_tanks="2")
        fixture.run_thread("TankCheckThread")
        data = fixture.commands(TANK_DATA)[0]
        self.assertEqual(data["Percentage"], 50.0)
        self.assertNotIn("Percentage2", data)

    def test_negative_reading(self):
        # just below 0 V (noise) is a small negative number, not 245%
        fixture = self.start({0: -16})
        fixture.run_thread("TankCheckThread")
        self.assertEqual(fixture.commands(TANK_DATA)[0]["Percentage"], 0.0)

    # 19.4 degrees, 40% in the table of conf/gentankdiy.conf: input 0 is the
    # cosine and 1 the sine, each around VDD / 2; input 2 is VDD
    ANGLE_40_PERCENT = {0: 1.65 + 0.3322, 1: 1.65 + 0.9432, 2: 3.3}

    def test_angle_gauge(self):
        fixture = self.start_angle_gauge(self.ANGLE_40_PERCENT)
        fixture.run_thread("TankCheckThread")
        self.assertEqual(fixture.commands(TANK_DATA)[0]["Percentage"], 40.0)

    def test_angle_gauge_read_error_is_not_half_full(self):
        # a failed I2C read must not be sent as an angle of 0 degrees (50.4%)
        fixture = self.start_angle_gauge({0: OSError("I2C error"), 1: 2.5, 2: 3.3})
        fixture.run_thread("TankCheckThread")
        self.assertEqual(fixture.commands(TANK_DATA), [])

    def test_angle_gauge_skips_bad_table_line(self):
        # no comma: this line is reported, the rest of the table still works
        fixture = self.start_angle_gauge(self.ANGLE_40_PERCENT, ang_pct_pnt_9="-140.23 100.0")
        fixture.run_thread("TankCheckThread")
        self.assertEqual(fixture.commands(TANK_DATA)[0]["Percentage"], 40.0)

    def calibrate(self, volts, answers):
        """run OtherApps/DIY2TankSensorCalibrate.py. answers: what the user types; a dict
        changes volts at that point. Returns the output and the saved table"""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        volts = dict(volts)
        answers = iter(answers)

        def fake_input(prompt=""):
            answer = next(answers)
            while isinstance(answer, dict):
                volts.update(answer)
                answer = next(answers)
            return answer

        smbus = types.ModuleType("smbus")
        smbus.SMBus = self.angle_bus(volts)
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        conf = os.path.join(folder, "gentankdiy.conf")
        shutil.copy(os.path.join(root, "conf", "gentankdiy.conf"), conf)
        output = io.StringIO()
        with mock.patch.dict(sys.modules, {"smbus": smbus}), \
                mock.patch.object(sys, "path", list(sys.path)), \
                mock.patch.object(sys, "argv", ["DIY2TankSensorCalibrate.py", "-c", folder]), \
                mock.patch("glob.glob", return_value=["/dev/i2c-1"]), \
                mock.patch("time.sleep"), mock.patch("builtins.input", fake_input), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            sys.modules.pop("genmonlib.gaugediy", None)
            with self.assertRaises(SystemExit):
                runpy.run_path(os.path.join(root, "OtherApps", "DIY2TankSensorCalibrate.py"),
                               run_name="__main__")
        config = configparser.RawConfigParser()
        config.read(conf, encoding="utf-8")
        table = [tuple(float(n) for n in value.split(","))
                 for name, value in config.items("gentankdiy") if name.startswith("ang_pct_pnt_")]
        return output.getvalue(), table

    I2C_ERROR = {0: OSError("I2C error")}
    LOW = {0: 1.65 + 0.5, 1: 1.65 - 0.5}  # 135 degrees
    HIGH = {0: 1.65 - 0.5, 1: 1.65 - 0.5}  # -135 degrees

    def test_calibrate(self):
        volts = dict(self.ANGLE_40_PERCENT)
        output, table = self.calibrate(
            volts, ["7", self.LOW, "3", "5", self.HIGH, "100",
                    "4", self.ANGLE_40_PERCENT, "40", "", "6", "0"])
        self.assertIn("Current dial angle is 19.40 degrees which is 40.0%", output)
        self.assertEqual(table, [(135.0, 5.0), (19.4, 40.0), (-135.0, 100.0)])

    def test_calibrate_read_error(self):
        # a failed read must not be used as an angle of 0 degrees
        output, table = self.calibrate(
            self.ANGLE_40_PERCENT,
            [self.I2C_ERROR, "7", "3", "5",
             self.LOW, "3", "5", self.HIGH, "100",
             "4", self.I2C_ERROR, "40", "", "6", "0"])
        self.assertNotIn("Current dial angle is", output)
        self.assertNotIn("added angle", output)
        self.assertEqual(output.count("could not read the sensor"), 3)
        self.assertEqual(table, [(135.0, 5.0), (-135.0, 100.0)])

    def test_calibrate_rising_dial(self):
        # the angle goes up with the percentage, unlike in the default table
        output, table = self.calibrate(
            self.ANGLE_40_PERCENT,
            [self.HIGH, "3", "5", self.LOW, "100",
             "4", self.ANGLE_40_PERCENT, "40", "", "6", "0"])
        self.assertIn("added angle 19.40", output)
        self.assertEqual(table, [(-135.0, 5.0), (19.4, 40.0), (135.0, 100.0)])

    def test_calibrate_wrong_order(self):
        # 20% at a lower angle than 40% on a falling dial: the new entry is
        # refused, the entries already in the table stay
        output, table = self.calibrate(
            self.ANGLE_40_PERCENT,
            [self.LOW, "3", "5", self.HIGH, "100",
             "4", self.ANGLE_40_PERCENT, "40", {0: 1.65 - 0.5, 1: 1.65 + 0.5}, "20", "",
             "6", "0"])
        self.assertIn("value not added to calibration table", output)
        self.assertEqual(output.count("added angle"), 1)
        self.assertEqual(table, [(135.0, 5.0), (19.4, 40.0), (-135.0, 100.0)])

    def test_calibrate_delete_entry(self):
        output, table = self.calibrate(
            self.ANGLE_40_PERCENT, ["5", "10", "1.5", "2", "", "6", "0"])
        self.assertEqual(output.count("Index must be from 1 to 9"), 2)
        self.assertEqual(len(table), 8)
        self.assertEqual(table[:2], [(149.02, 5.0), (68.87, 20.0)])

    def test_calibrate_one_failed_reading(self):
        # one failed reading of the ten must not pull the average toward 0 degrees
        fixture = self.start_angle_gauge({**self.ANGLE_40_PERCENT, **self.LOW})
        gauge = fixture.addon.gauge
        good = gauge._read_voltage
        calls = []

        def flaky(pin):
            calls.append(pin)
            if len(calls) == 5:
                raise OSError("I2C error")
            return good(pin)

        with mock.patch.object(gauge, "_read_voltage", flaky):
            self.assertIsNone(gauge.GetAvgGaugeAngle(secs=0))
        self.assertEqual(gauge.GetAvgGaugeAngle(secs=0), 135.0)


# -------------------------------------------------------------------------------
class CTHatTests(unittest.TestCase):
    """gencthat.py: two current clamps read with an MCP3008 ADC on SPI"""

    def start(self, waveforms, **settings):
        """waveforms: the ADC values (0-1023, 512 = no current) each clamp cycles through"""

        class SpiDev(object):
            max_speed_hz = 0

            def __init__(self):
                self.positions = {0: 0, 1: 0}

            def open(self, bus, device):
                pass

            def close(self):
                pass

            def xfer2(self, data):
                channel = (data[1] >> 4) - 8
                values = waveforms[channel]
                value = values[self.positions[channel] % len(values)]
                self.positions[channel] += 1
                return [0, value >> 8, value & 0xFF]

        spidev = types.ModuleType("spidev")
        spidev.SpiDev = SpiDev
        conf = {"sample_time_ms": "2", "multiplier": "0.2", "powerfactor": "1.0",
                "singlelegthreshold": "0.6", "strict": "False"}
        conf.update(settings)
        fixture = AddOnFixture("gencthat", "GenCTHat", conf, modules={"spidev": spidev})
        self.addCleanup(fixture.stop)
        return fixture.start()

    def test_current(self):
        # peak 100 and 10 from the middle (512), times the multiplier
        fixture = self.start({0: [512, 612, 412], 1: [512, 522, 502]})
        fixture.run_thread("SensorCheckThread")
        data = fixture.commands("generator: set_power_data=")[0]
        self.assertEqual(data["ctdata"], [20.0, 2.0])
        self.assertEqual(data["current"], 22.0)
        self.assertEqual((data["powerfactor"], data["strict"], data["from"]), (1.0, False, "gencthat"))

    def test_below_threshold_is_zero(self):
        # 2 steps is noise; 5 steps * 0.1 = 0.5 is below the single leg threshold
        fixture = self.start({0: [512, 514], 1: [512, 517]}, multiplier="0.1")
        fixture.run_thread("SensorCheckThread")
        self.assertEqual(fixture.commands("generator: set_power_data=")[0]["ctdata"], [0, 0])



# -------------------------------------------------------------------------------
class OtodataTests(unittest.TestCase):
    """genotodata.py: an Otodata TM6030 sensor, read from its Bluetooth name"""

    def start(self, devices, **settings):
        """devices: (address, name) of the Bluetooth devices the scan finds"""

        class BleakScanner(object):
            def __init__(self, detection_callback):
                self.callback = detection_callback

            async def start(self):
                for address, name in devices:
                    self.callback(types.SimpleNamespace(address=address, name=name), None)

            async def stop(self):
                pass

        bleak = types.ModuleType("bleak")
        bleak.BleakScanner = BleakScanner
        conf = {"tank_name": "Propane", "capacity": "120", "scan_time": "0", "mac_address": ""}
        conf.update(settings)
        shell = types.SimpleNamespace(run=lambda *a, **k: None)
        fixture = AddOnFixture("genotodata", "GenOtodataData", conf, modules={"bleak": bleak},
                               patches=[("subprocess", shell)])
        self.addCleanup(fixture.stop)
        return fixture.start()

    def test_level_from_name(self):
        fixture = self.start([("AA:BB:CC:00:00:01", "Phone"),
                              ("AA:BB:CC:00:00:02", "Level: 42.5 %")])
        # the thread waits 5 seconds before its first scan
        fixture.run_thread("TankCheckThread", waits=[False])
        self.assertEqual(fixture.commands(TANK_DATA),
                         [{"Tank Name": "Propane", "Percentage": 42.5, "Capacity": 120}])

    def test_only_the_configured_sensor(self):
        fixture = self.start([("AA:BB:CC:00:00:02", "Level: 42 %"),
                              ("AA:BB:CC:00:00:03", "level: 77%")],
                             mac_address="aa:bb:cc:00:00:03")
        fixture.run_thread("TankCheckThread", waits=[False])
        self.assertEqual(fixture.commands(TANK_DATA)[0]["Percentage"], 77.0)

    def test_no_sensor_found(self):
        fixture = self.start([("AA:BB:CC:00:00:01", "Phone")])
        fixture.run_thread("TankCheckThread", waits=[False])
        self.assertEqual(fixture.commands(TANK_DATA), [])


# -------------------------------------------------------------------------------
class MopekaTests(unittest.TestCase):
    """genmopeka.py: Mopeka Pro sensors (Bluetooth), a custom tank (min / max mm)"""

    def start(self, addresses, **settings):
        sensors = {}

        class Sensor(object):
            def __init__(self, address, **kwargs):
                self.address, self.last_reading = address, None

        class Scanner(object):
            def __init__(self, **kwargs):
                self.sensors = sensors

            def AddSensor(self, sensor):
                sensors[sensor.address.upper()] = sensor

            def Start(self):
                pass

            def Stop(self):
                pass

            def LogStats(self):
                pass

        fakes = {}
        for name in ["bleson", "bleson.core", "bleson.core.hci", "bleson.core.hci.type_converters",
                     "bleson.core.hci.constants", "fluids", "fluids.geometry"]:
            fakes[name] = types.ModuleType(name)
        fakes["bleson"].get_provider = lambda: None
        fakes["bleson"].BDAddress = str.upper
        fakes["bleson.core.hci.type_converters"].rssi_from_byte = lambda value: value
        fakes["bleson.core.hci.constants"].GAP_MFG_DATA = 0xFF
        fakes["bleson.core.hci.constants"].GAP_NAME_COMPLETE = 0x09
        fakes["fluids.geometry"].TANK = object
        conf = {"tank_address": ", ".join(addresses), "tank_type": "Custom", "min_mm": "100",
                "max_mm": "1100", "scan_time": "0", "use_old_lib": "False", "send_notices": "False"}
        conf.update(settings)
        fixture = AddOnFixture("genmopeka", "GenMopekaData", conf, modules=fakes,
                               patches=[("MopekaBT", Scanner), ("MopekaBTSensor", Sensor)],
                               reimport=["genmonlib.mymopeka"])
        self.addCleanup(fixture.stop)
        fixture.start()
        return fixture, sensors

    def reading(self, mm, battery=80):
        return types.SimpleNamespace(TankLevelInMM=mm, TemperatureInCelsius=20,
                                     BatteryPercent=battery)

    def test_custom_tank(self):
        fixture, sensors = self.start(["aa:bb:cc:dd:ee:01"])
        sensors["AA:BB:CC:DD:EE:01"].last_reading = self.reading(600)
        # the thread scans (a wait), then sends
        fixture.run_thread("TankCheckThread", waits=[False])
        self.assertEqual(fixture.commands(TANK_DATA),
                         [{"Percentage": 50.0, "Tank Name": "Mopeka Sensor Tank"}])

    def test_two_tanks_and_limits(self):
        fixture, sensors = self.start(["aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"])
        sensors["AA:BB:CC:DD:EE:01"].last_reading = self.reading(1500)  # above max: full
        sensors["AA:BB:CC:DD:EE:02"].last_reading = self.reading(50)    # below min: empty
        fixture.run_thread("TankCheckThread", waits=[False])
        data = fixture.commands(TANK_DATA)[0]
        self.assertEqual((data["Percentage"], data["Percentage2"]), (100.0, 0.0))

    def test_no_reading_yet_is_not_an_empty_tank(self):
        # a sensor not heard from yet (e.g. the first scan after a restart) must
        # not be sent as 0% (a false low fuel warning)
        fixture, sensors = self.start(["aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"])
        sensors["AA:BB:CC:DD:EE:01"].last_reading = self.reading(600)
        fixture.run_thread("TankCheckThread", waits=[False])
        data = fixture.commands(TANK_DATA)[0]
        self.assertEqual(data["Percentage"], 50.0)
        self.assertNotIn("Percentage2", data)

    def test_last_good_reading_kept(self):
        fixture, sensors = self.start(["aa:bb:cc:dd:ee:01"])
        # what the sensor sends in each scan: nothing in the second
        self.scans = [self.reading(600), None]

        def start_scan():
            sensors["AA:BB:CC:DD:EE:01"].last_reading = self.scans.pop(0)

        fixture.addon.mopeka.Start = start_scan
        # two passes of the loop: scan, poll wait, scan, then exit
        fixture.run_thread("TankCheckThread", waits=[False, False, False])
        self.assertEqual([d["Percentage"] for d in fixture.commands(TANK_DATA)], [50.0, 50.0])

    def test_stale_reading_warns_once(self):
        # genmon#1610: the Bluetooth adapter hung, the library kept the last
        # reading and it was sent for hours with no warning
        fixture, sensors = self.start(["aa:bb:cc:dd:ee:01"], send_notices="True")
        sensor = sensors["AA:BB:CC:DD:EE:01"]
        sensor.last_reading = self.reading(600)
        clock = [1000.0]

        def run(passes):
            with mock.patch.object(fixture.module.time, "time", side_effect=lambda: clock[0]):
                for _ in range(passes):
                    fixture.run_thread("TankCheckThread", waits=[False])
                    clock[0] += 60

        def notices():
            return [n for n in fixture.commands("generator: notify_message=")
                    if "No new readings" in n["body"]]

        run(5)      # the same reading for 5 minutes: not stale yet
        self.assertEqual(notices(), [])
        clock[0] += fixture.addon.StaleSeconds
        run(3)      # stale: one notice, and the level is still sent
        self.assertEqual(len(notices()), 1)
        self.assertEqual(fixture.commands(TANK_DATA)[-1]["Percentage"], 50.0)
        sensor.last_reading = self.reading(600)   # a new reading: current again
        run(1)
        self.assertNotIn("AA:BB:CC:DD:EE:01", fixture.addon.StaleSensors)


if __name__ == "__main__":
    unittest.main()
