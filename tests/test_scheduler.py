import json
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from src.config import CO2_HIGH, CO2_LOW
from src.control_service import ControlService
from src.device_manager import DeviceManager
from src.schedule_parser import extract_schedule, parse_timed_control
from src.scheduler import Scheduler, TAIPEI, GRACE_SECONDS, iso_time
from src.web_dashboard import DashboardState, DashboardServer


class Fan:
    def __init__(self):
        self.is_on = False

    def on(self):
        self.is_on = True

    def off(self):
        self.is_on = False


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2027, 1, 1, 18, 0, tzinfo=TAIPEI)

    def test_relative_vs_duration(self):
        text, at = extract_schedule("十分鐘後開風扇五分鐘", now=self.now)
        self.assertEqual(text, "開風扇五分鐘")
        self.assertEqual(at, "2027-01-01T18:10:00+08:00")
        self.assertEqual(extract_schedule("幫我開風扇五分鐘", now=self.now),
                         ("幫我開風扇五分鐘", None))

    def test_absolute(self):
        tests = [
            ("晚上七點開風扇十分鐘", "2027-01-01T19:00:00+08:00"),
            ("明天早上八點開始換氣", "2027-01-02T08:00:00+08:00"),
            ("明天08:30開風扇", "2027-01-02T08:30:00+08:00"),
            ("2027-01-03 09:15開風扇", "2027-01-03T09:15:00+08:00"),
            ("明晚七點半開風扇", "2027-01-02T19:30:00+08:00"),
            ("半小時後開風扇", "2027-01-01T18:30:00+08:00"),
            ("一個小時後開風扇", "2027-01-01T19:00:00+08:00"),
            ("3分鐘後恢復自動換氣", "2027-01-01T18:03:00+08:00"),
        ]
        for request, expected in tests:
            with self.subTest(request=request):
                self.assertEqual(extract_schedule(request, now=self.now)[1], expected)

    def test_reject_ambiguous_or_expired_time(self):
        for request in (
            "明天開風扇", "晚上五點開風扇", "每天晚上七點開風扇",
            "如果CO2高就開風扇", "過10分鐘開風扇", "晚點開風扇",
            "開風扇5分鐘後關掉風扇", "7點開風扇", "0分鐘後開風扇",
            "31天後開風扇", "明天25:00開風扇",
            "一分鐘後開風扇，兩分鐘後關風扇", "一小時三十分鐘後開風扇",
            "兩個半小時後開風扇",
        ):
            with self.subTest(request=request), self.assertRaises(ValueError):
                extract_schedule(request, now=self.now)

    def test_ollama_sees_action_not_schedule_time(self):
        with patch("src.schedule_parser.parse_control",
                   return_value={"device": "fan", "action": "on", "minutes": 5}) as parser:
            operation = parse_timed_control("10分鐘後開風扇5分鐘", now=self.now)
        parser.assert_called_once_with("開風扇5分鐘")
        self.assertEqual(operation["minutes"], 5)
        self.assertEqual(operation["run_at"], "2027-01-01T18:10:00+08:00")

    def test_auto_alias_remains_compatible(self):
        operation = parse_timed_control("3分鐘後恢復自動換氣", now=self.now)
        self.assertEqual(operation["action"], "auto")
        self.assertEqual(operation["device"], "fan")


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.fan = Fan()
        self.control = ControlService(self.fan)
        self.scheduler = Scheduler()
        self.addCleanup(self.scheduler.close)
        self.now = time.time()

    def create(self, action="on", seconds=5):
        return self.scheduler.create("fan", action, 1,
                                     iso_time(self.now + seconds), now=self.now)

    def test_no_early_execution_and_dispatch_once(self):
        job = self.create()
        self.assertIsNone(self.scheduler.dispatch(self.control, CO2_LOW, now=self.now))
        self.assertFalse(self.fan.is_on)
        self.assertEqual(self.scheduler.dispatch(self.control, CO2_LOW, now=self.now+5), job["id"])
        self.assertFalse(self.fan.is_on)  # still only queued
        self.assertEqual(self.control.update(CO2_LOW), "MANUAL_FAN_ON")
        self.assertTrue(self.fan.is_on)
        self.assertIsNone(self.scheduler.dispatch(self.control, CO2_LOW, now=self.now+6))
        self.assertEqual(self.scheduler.snapshot(now=self.now+6)["recent"][0]["status"], "submitted")

    def test_off_obeys_original_co2_restriction(self):
        self.fan.on()
        self.create(action="off")
        self.scheduler.dispatch(self.control, CO2_HIGH, now=self.now+5)
        self.control.update(CO2_HIGH)
        self.assertTrue(self.fan.is_on)
        self.assertIn("拒絕關閉", self.control.snapshot()["last_result"])

    def test_cancel_and_expire(self):
        job = self.create()
        cancelled = self.scheduler.cancel(job["id"], now=self.now)
        self.assertEqual(cancelled["status"], "cancelled")
        with self.assertRaises(ValueError):
            self.scheduler.cancel(job["id"], now=self.now)
        self.create()
        self.assertIsNone(self.scheduler.dispatch(self.control, CO2_LOW,
                                                  now=self.now+5+GRACE_SECONDS))
        self.assertEqual(self.scheduler.snapshot(now=self.now+65)["recent"][0]["status"], "expired")

    def test_sensor_unavailable_and_busy_queue(self):
        job = self.create()
        self.assertIsNone(self.scheduler.dispatch(self.control, None, now=self.now+5))
        self.control.submit("fan", "auto")
        self.assertIsNone(self.scheduler.dispatch(self.control, CO2_LOW, now=self.now+5))
        self.control.update(CO2_LOW)
        self.assertEqual(self.scheduler.dispatch(self.control, CO2_LOW, now=self.now+6), job["id"])

    def test_invalid_jobs_and_duplicate(self):
        stamp = iso_time(self.now+10)
        for dev, action, minutes, when in (
            ("heater","on",5,stamp), ("fan","toggle",5,stamp),
            ("fan","on",True,stamp), ("fan","on",31,stamp),
            ("fan","on",5,"2027-01-02T08:00:00"),
            ("fan","on",5,iso_time(self.now-10)),
        ):
            with self.subTest(args=(dev,action,minutes,when)), self.assertRaises(ValueError):
                self.scheduler.create(dev,action,minutes,when,now=self.now)
        self.scheduler.create("fan","on",5,stamp,now=self.now)
        with self.assertRaises(ValueError):
            self.scheduler.create("fan","on",5,stamp,now=self.now)

    def test_reopen_preserves_pending_without_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"schedules.sqlite3"
            one = Scheduler(path)
            job = one.create("fan","on",1,iso_time(self.now+5),now=self.now)
            one.close()
            two = Scheduler(path)
            self.assertEqual(two.snapshot(now=self.now)["pending"][0]["id"], job["id"])
            two.dispatch(self.control, CO2_LOW, now=self.now+5)
            two.close()
            self.control.update(CO2_LOW)
            three = Scheduler(path)
            try:
                self.assertEqual(three.snapshot(now=self.now+6)["pending"], [])
                self.assertIsNone(three.dispatch(self.control, CO2_LOW, now=self.now+6))
            finally:
                three.close()


class ScheduleHTTPTests(unittest.TestCase):
    def setUp(self):
        manager = DeviceManager()
        self.fan = manager.attach("fan", Fan(), simulated=True)
        self.control = ControlService(self.fan)
        self.scheduler = Scheduler()
        self.addCleanup(self.scheduler.close)
        state = DashboardState(demo=True, device_manager=manager,
                               control_service=self.control, scheduler=self.scheduler)
        with patch.dict(os.environ, {"CONTROL_API_TOKEN":"test-token"}):
            self.server = DashboardServer(state, "127.0.0.1", 0).start()
        self.addCleanup(self.server.close)
        self.base = "http://127.0.0.1:" + str(self.server.address[1])

    def request(self, url, body=None, token="test-token"):
        headers = {"Content-Type":"application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        req = Request(self.base+url, headers=headers,
                      data=None if body is None else json.dumps(body).encode())
        try:
            with urlopen(req, timeout=3) as r:
                return r.status, json.load(r)
        except HTTPError as exc:
            return exc.code, json.load(exc)

    def test_authenticated_lifecycle(self):
        job_request = {"device":"fan","action":"on","minutes":5,
                       "run_at":iso_time(time.time()+60)}
        self.assertEqual(self.request("/api/control", job_request, token=None)[0], 401)
        self.assertEqual(self.request("/api/schedules", token="bad")[0], 401)
        code, result = self.request("/api/control", job_request)
        self.assertEqual(code, 201)
        self.assertFalse(self.control.snapshot()["pending"])
        self.assertFalse(self.fan.is_on)
        job_id = result["schedule"]["id"]
        self.assertEqual(self.request("/api/schedules")[1]["pending"][0]["id"], job_id)
        self.assertEqual(self.request("/api/schedules/cancel", {"id":job_id}, token="bad")[0],401)
        self.assertEqual(self.request("/api/schedules/cancel", {"id":job_id})[0],200)
        self.assertEqual(self.request("/api/schedules")[1]["pending"], [])
        self.assertEqual(self.request("/api/control", {"device":"fan","action":"on"})[0],202)
        self.assertTrue(self.control.snapshot()["pending"])


if __name__ == "__main__":
    unittest.main()
