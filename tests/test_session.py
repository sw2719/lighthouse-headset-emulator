import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from emulator import motion, session, steamvr

STATE = struct.Struct("<4sIQ" + "B13f" + ("B13f" + "BH8f") * 2)  # native/protocol.h


class Questions(unittest.TestCase):
    def test_recording(self):
        text = '"x"\n{\n"GameRecording"\n{\n"BackgroundRecordMode"\t\t"%s"\n"PerGame" { "1" { } }\n}\n}'
        self.assertTrue(session.recording(text % "1"))
        self.assertFalse(session.recording(text % "0"))
        self.assertFalse(session.recording('"x" { }'))

    def test_quests(self):
        listing = ("List of devices attached\n1WM10 device usb:1-2 product:seacliff model:Quest_Pro transport_id:3\n"
                   "R5CT device usb:1-3 model:SM_S908N transport_id:2\n192.168.1.5:5555 device product:seacliff model:Quest_Pro device:seacliff transport_id:1\n"
                   "2G0Y unauthorized usb:1-4 transport_id:4\n\n")
        self.assertEqual(session.quests(listing), [("192.168.1.5:5555", "device", "seacliff"), ("1WM10", "device", ""), ("2G0Y", "unauthorized", "")])
        self.assertEqual(session.quests("List of devices attached\n\n"), [])

    def test_link_speed(self):
        status = "Link speed: {0}Mbps, Tx Link speed: {0}Mbps, Max Supported Tx Link speed: {1}Mbps, Rx Link speed: 1080Mbps, Max Supported Rx Link speed: {1}Mbps"
        slow = lambda now, best: session.alvr.link_slow(*session.alvr.link_speed(status.format(now, best)))
        self.assertEqual(session.alvr.link_speed(status.format(2041, 2401)), (2041, 2401))
        self.assertFalse(slow(2041, 2401))
        self.assertTrue(slow(1200, 2401))   # fell back to 80 MHz
        self.assertFalse(slow(1200, 1201))  # all that an 80 MHz router does
        self.assertFalse(session.alvr.link_slow(*session.alvr.link_speed("")))
        self.assertFalse(session.alvr.link_slow(1200, 0))

    def test_room_universe(self):
        rooms = {"universes": [{"universeID": "17"}, {"universeID": "42"}]}
        self.assertEqual(session.room_universe(rooms, 17), 17)
        self.assertEqual(session.room_universe(rooms, 99), 42)
        self.assertIsNone(session.room_universe({}, 17))


class Poses(unittest.TestCase):
    def test_packet(self):
        n = len(STATE.unpack(bytes(245)))
        values = [0] * n
        values[:3] = [b"TPS1", 7, 5_250_000_000]
        values[3:11] = [31, 1.0, 1.5, -2.0, 0.0, 0.6, 0.0, 0.8]
        row = session.quest_position(STATE.pack(*values))
        np.testing.assert_allclose([row[0], *row[5:]], [5.25, 1, 1.5, -2, 0.8, 0, 0.6, 0], atol=1e-6)
        self.assertIsNone(session.quest_position(b"hello"))

    def test_moved_to_other_times(self):
        t = np.linspace(0, 1, 60)
        tracker = np.column_stack([t, 0.1 * t, 1.6 + 0 * t, -t, np.cos(t / 2), 0 * t, np.sin(t / 2), 0 * t])
        rows = [[r[0], "Q", True, 200, True, *(r[1:4]), *(-r[4:] if i % 2 else r[4:])] for i, r in enumerate(tracker)]
        got = motion.at([0.5], rows)[0]
        np.testing.assert_allclose(got[5:8], [0.05, 1.6, -0.5], atol=1e-6)
        self.assertAlmostEqual(abs(got[8]), np.cos(0.25), 5)


class Learning(unittest.TestCase):
    """A made-up Quest with a tracker on it, turned by hand."""

    def rows(self, tilt=0.5, late=0.0):
        rm = motion.matrices
        q, angle = motion.quaternion, lambda t: (tilt * np.sin(2 * t), 0.8 * np.sin(1.3 * t + 1), tilt * np.sin(1.7 * t + 2))
        turn = lambda i, a: rm(np.array([[np.cos(a / 2), *(np.sin(a / 2) * (np.arange(3) == i))]]))[0]
        space, m = turn(1, 0.6), turn(0, -0.8)
        tracker, own = [], []
        for t in np.arange(0, 12, 0.004):
            r = np.linalg.multi_dot([turn(i, a) for i, a in enumerate(angle(t))])
            p = np.array([0.1 * np.sin(t), 1.2, 0.1 * np.cos(1.5 * t)])
            own.append([t + late, "Quest", True, 200, True, *p, *q(r)])
            tracker.append([t, "LHR-A", True, 200, True, *(space @ (p + r @ [0, 0.03, -0.08]) + [1, -2, 0]), *q(space @ r @ m)])
        return tracker, own

    def test_progress(self):
        tracker, _ = self.rows()
        self.assertEqual(session.progress(tracker[:50], 60, 10), 0)
        self.assertAlmostEqual(session.progress(tracker, 5, 10), 0.5)
        self.assertEqual(session.progress(tracker, 20, 10), 1)
        flat, _ = self.rows(tilt=0.02)
        self.assertLess(session.progress(flat, 60, 10), 0.3)

    def test_learn(self):
        with tempfile.TemporaryDirectory() as d:
            old = session.alvr.OVERRIDE, steamvr.OVERRIDE, steamvr.trackers, session.chime, session.DATA, session.SETTINGS
            session.alvr.OVERRIDE = steamvr.OVERRIDE = os.path.join(d, "o.txt")
            session.DATA, session.SETTINGS = d, os.path.join(d, "s.json")
            steamvr.trackers, session.chime = lambda: ["LHR-A"], lambda: None
            try:
                s = session.Session()
                s.record = lambda *a: self.rows(late=-0.004)
                s.learn(grace=0.05)
                self.assertIsNone(s.learning)
                got = np.array(session.alvr.read_override()["mount"], float)
                np.testing.assert_allclose(got[:4], [np.cos(0.4), np.sin(0.4), 0, 0], atol=0.002)
                s.record = lambda *a: (None, None)
                with self.assertRaises(SystemExit):
                    s.learn(grace=0.05)
                threading.Timer(0.1, s.cancel.set).start()
                s.learn(grace=5)
                self.assertIsNone(s.learning)
            finally:
                session.alvr.OVERRIDE, steamvr.OVERRIDE, steamvr.trackers, session.chime, session.DATA, session.SETTINGS = old


class Running(unittest.TestCase):
    def setUp(self):
        self.said = []
        self.dir = tempfile.TemporaryDirectory()
        self.old = session.DATA, session.SETTINGS, steamvr.OVERRIDE, session.alvr.OVERRIDE
        session.DATA, session.SETTINGS = self.dir.name, os.path.join(self.dir.name, "s.json")
        steamvr.OVERRIDE = session.alvr.OVERRIDE = os.path.join(self.dir.name, "override.txt")
        self.s = session.Session(self.said.append)

    def tearDown(self):
        session.DATA, session.SETTINGS, steamvr.OVERRIDE, session.alvr.OVERRIDE = self.old
        self.dir.cleanup()

    def do(self, action):
        done = threading.Event()
        self.assertTrue(self.s.do("Test", action, done.set))
        self.assertTrue(done.wait(5))

    def test_tools_that_give_up(self):
        self.do(lambda: sys.exit("the tracker is off"))
        self.assertEqual(self.s.error, "the tracker is off")
        self.do(lambda: 1 / 0)
        self.assertIn("ZeroDivisionError", self.s.error)
        self.do(lambda: print("fine"))
        self.assertIsNone(self.s.error)
        self.assertEqual(self.said[-1], "fine")

    def test_printing_by_default(self):
        self.s = session.Session()
        self.do(lambda: print("not in circles"))
        self.assertIsNone(self.s.error)

    def test_one_thing_at_a_time(self):
        go, done = threading.Event(), threading.Event()
        self.assertTrue(self.s.do("Slow", go.wait, done.set))
        self.assertFalse(self.s.do("Other", print))
        go.set()
        self.assertTrue(done.wait(5))

    def test_settings_stay(self):
        self.s.set(pause_boundary=False)
        self.assertFalse(session.Session().settings["pause_boundary"])

    def test_options(self):
        old, session.alvr.virtual_microphone = session.alvr.virtual_microphone, lambda: "Steam Streaming Microphone"
        try:
            self.assertEqual({**self.s.options(), "microphone": None}, session.alvr.OPTIONS)  # what was tried and found good
            self.assertIsNone(self.s.options()["microphone"])
            self.s.set(microphone=True, codec="Hevc", resolution="Low", bitrate=95)
            self.assertEqual(self.s.options(), {**session.alvr.OPTIONS, "width": 1728, "codec": "Hevc", "mbps": 95,
                                                "microphone": "Steam Streaming Microphone"})
            self.s.set(ten_bit=True, contrast=120)
            self.assertEqual((self.s.options()["ten_bit"], self.s.options()["color"]), (True, (1.0, 1.2, 1.0, 1.0)))
            self.s.set(codec="H264")
            self.assertFalse(self.s.options()["ten_bit"])
        finally:
            session.alvr.virtual_microphone = old

    def test_av1_only_where_it_can_be_decoded(self):
        self.s.set(codec="AV1", ten_bit=True)
        for device, codec in (("", "H264"), ("seacliff", "H264"), ("eureka", "AV1"), ("panther", "AV1")):
            self.s.device = device
            self.assertEqual((self.s.options()["codec"], self.s.options()["ten_bit"]), (codec, False))
        self.assertEqual(self.s.settings["codec"], "AV1")  # still there when the Quest 3 comes back

    def test_which_quest(self):
        old, listing = session.subprocess.run, ["192.0.2.1:5555 device product:eureka model:Quest_3 device:eureka transport_id:1\n"]
        session.subprocess.run = lambda cmd, **_: subprocess.CompletedProcess(cmd, 0, "List of devices attached\n" + listing[0], "")
        try:
            self.s.find_quest()
            self.assertTrue(self.s.av1())
            self.s.settings["quest"], listing[0] = "", ""
            self.assertRaises(RuntimeError, self.s.find_quest)
            self.assertFalse(self.s.av1())
        finally:
            session.subprocess.run = old

    def test_microphone_goes_back(self):
        old, mics = session.default_mic, [["mine", "mine", "calls"]]

        def fake(change=None):
            if change:
                mics[0] = list(change)
            return list(mics[0])
        session.default_mic = fake
        try:
            self.s.keep_mic()
            mics[0] = ["steam"] * 3
            self.s.keep_mic(during=True)
            self.s.keep_mic()  # started again after a crash: must not take SteamVR's for the user's own
            mics[0][1] = "chosen meanwhile"
            self.s.give_mic_back()
            self.assertEqual(mics[0], ["mine", "chosen meanwhile", "calls"])
            mics[0] = ["later"] * 3
            self.s.give_mic_back()  # nothing noted any more
            self.assertEqual(mics[0], ["later"] * 3)
        finally:
            session.default_mic = old

    def test_nonsense_in_the_file(self):
        with open(session.SETTINGS, "w") as f:
            f.write('{"resolution": "Huge", "fps": 72, "bitrate": 9000, "touch_pro": true}')
        s = session.Session().settings
        self.assertEqual((s["resolution"], s["fps"], s["bitrate"]), ("Ultra", 72, 150))
        self.assertNotIn("touch_pro", s)

    def test_clear_room(self):
        self.s.running = lambda: False
        self.do(self.s.clear_room)
        self.assertIn("no room", self.s.error)
        room = os.path.join(self.dir.name, "config", "chaperone_info.vrchap")
        os.makedirs(os.path.dirname(room))
        with open(room, "w") as f:
            f.write("mine")
        self.do(self.s.clear_room)
        self.assertIsNone(self.s.error)
        self.assertFalse(os.path.exists(room))
        with open(room.replace(".vrchap", ".last.vrchap")) as f:
            self.assertEqual(f.read(), "mine")

    def test_another_tracker_forgets_the_mount(self):
        session.alvr.write_override(tracker="LHR-A", mount=[1, 0, 0, 0, 0, 0, 0])
        self.assertEqual(self.s.pick_tracker(["LHR-B", "LHR-A"]), "LHR-A")
        self.assertIn("mount", session.alvr.read_override())
        self.assertEqual(self.s.pick_tracker([]), "LHR-A")
        self.assertEqual(self.s.pick_tracker(["LHR-B"]), "LHR-B")
        self.assertNotIn("mount", session.alvr.read_override())


class QuestAsleep(unittest.TestCase):
    def test_says_so_soon(self):
        """adb waits 20 s for a sleeping Quest; the window mustn't."""
        s, asked = session.Session(), []
        s.settings["quest"] = "192.0.2.1:5555"  # an address nobody has
        old = session.subprocess.run, steamvr.built, s.running, session.steam_records

        def run(cmd, **more):
            asked.append(cmd[:2])
            return subprocess.CompletedProcess(cmd, 0, "List of devices attached\n\n", "")
        session.subprocess.run, steamvr.built, s.running, session.steam_records = run, lambda: True, lambda: False, lambda: False
        try:
            begin = time.time()
            got = s.checks()
            self.assertLess(time.time() - begin, 3)
            self.assertEqual(got[0], ("Quest", session.BAD, "Connect in ADB", None))
            self.assertNotIn(["adb", "connect"], asked)
        finally:
            session.subprocess.run, steamvr.built, s.running, session.steam_records = old

    def test_nothing_to_knock_at(self):
        self.assertFalse(session.quest.there(""))


class Picture(unittest.TestCase):
    def test_h264_can_do_it(self):
        self.assertEqual(session.alvr.sent_width(2688, "Medium"), 3776)
        for width in session.RESOLUTIONS.values():
            for area in session.alvr.SHARP_AREAS:
                self.assertLessEqual(session.alvr.sent_width(width, area), 4096)

    def test_every_setting_arrives(self):
        """In a file like ALVR's, where a wrong name is an error."""
        a = session.alvr
        if not os.path.exists(a.SESSION):
            self.skipTest("ALVR hasn't run here yet")
        with tempfile.TemporaryDirectory() as d:
            old = a.SESSION, a.OVERRIDE
            with open(a.SESSION, encoding="utf-8") as f:
                before = json.load(f)
            a.SESSION, a.OVERRIDE = os.path.join(d, "s.json"), os.path.join(d, "o.txt")
            try:
                with open(a.SESSION, "w", encoding="utf-8") as f:
                    json.dump(before, f)
                a.configure(preset="Quality", multi_pass="Disabled", quantization="Temporal", ten_bit=True, color=(0.9, 1.2, 1.0, 1.1), sound=False,
                            sound_buffer=70, mic_buffer=100, protocol="Tcp", sharp_area="Large")
                t = a.session()["session_settings"]
                video, encoder, audio = t["video"], t["video"]["encoder_config"], t["audio"]
                self.assertEqual((encoder["quality_preset"]["variant"], encoder["nvenc"]["quality_preset"]["variant"]), ("Quality", "P5"))
                self.assertEqual((encoder["nvenc"]["multi_pass"]["variant"], encoder["nvenc"]["adaptive_quantization_mode"]["variant"]), ("Disabled", "Temporal"))
                self.assertTrue(encoder["use_10bit"] and encoder["server_overrides_use_10bit"])
                color = video["color_correction"]
                self.assertEqual([color["enabled"], *(color["content"][k] for k in (*session.COLORS, "sharpening"))], [True, -0.1, 0.2, 0.0, 1.1, 0.0])
                self.assertEqual(video["foveated_encoding"]["content"]["center_size_x"], 0.62)
                self.assertFalse(audio["game_audio"]["enabled"])
                self.assertEqual([audio[k]["content"]["buffering"]["average_buffering_ms"] for k in ("game_audio", "microphone")], [70, 100])
                self.assertEqual(t["connection"]["stream_protocol"]["variant"], "Tcp")
                a.configure()
                self.assertFalse(a.session()["session_settings"]["video"]["color_correction"]["enabled"])
            finally:
                a.SESSION, a.OVERRIDE = old

    def test_everything_the_patch_needs(self):
        """A new user's file must have what was tuned, not only the old one's."""
        with tempfile.TemporaryDirectory() as d:
            a = session.alvr
            old = a.SESSION, a.OVERRIDE, a.put
            a.SESSION, a.OVERRIDE, a.put = os.path.join(d, "s.json"), os.path.join(d, "o.txt"), lambda *_: None
            try:
                with open(a.SESSION, "w") as f:
                    json.dump({"session_settings": {"headset": {"controllers": {"content": dict.fromkeys(a.GRIP_AGAIN)}}, "extra": {}}}, f)
                a.configure(fps=72)
                got = a.read_override()
                self.assertEqual((got["quest_ahead_ms"], got["predict_ms"], got["phase_ms"]), (["55"], ["55", "10"], ["37.5"]))
            finally:
                a.SESSION, a.OVERRIDE, a.put = old


class NewHeadset(unittest.TestCase):
    """The profile of a first start must hold no room: that is what makes SteamVR open Room Setup."""

    def test_no_room(self):
        with tempfile.TemporaryDirectory() as d:
            old, steamvr.DATA = steamvr.DATA, d
            try:
                steamvr.make_profile()
                self.assertFalse(os.path.exists(os.path.join(d, "config", "chaperone_info.vrchap")))
                with open(os.path.join(d, "openvrpaths.vrpath"), encoding="utf-8") as f:
                    self.assertEqual(len(json.load(f)["external_drivers"]), 1)
            finally:
                steamvr.DATA = old


if __name__ == "__main__":
    unittest.main()
