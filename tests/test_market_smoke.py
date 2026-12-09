"""Run with python -m unittest discover -s tests (no third-party dependencies)."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

PLUGIN = Path(__file__).resolve().parents[1]
PROBE = r"""
import asyncio
from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
import re
import sys
import types

plugin_path, data_path, utc_now, tarot_first = sys.argv[1:]

def module(name):
    result = types.ModuleType(name)
    sys.modules[name] = result
    return result

module("astrbot")
module("astrbot.api").logger = types.SimpleNamespace(info=lambda _: None)
event_api = module("astrbot.api.event")
event_api.filter = types.SimpleNamespace(command=lambda _: lambda fn: fn)
event_api.AstrMessageEvent = object
star_api = module("astrbot.api.star")
star_api.Context = object
star_api.Star = type("Star", (), {"__init__": lambda self, context: None})
star_api.StarTools = types.SimpleNamespace(get_data_dir=lambda _: Path(data_path))
star_api.register = lambda *args: lambda cls: cls

# Poison top-level names to detect imports accidentally binding to other plugins.
module("jrrp")
module("tarot")
module("data").__path__ = []
module("data.plugins").__path__ = []
module("data.plugins.jrrp_plus").__path__ = [plugin_path]
main = importlib.import_module("data.plugins.jrrp_plus.main")
fortune = importlib.import_module("data.plugins.jrrp_plus.jrrp")

class FixedTime:
    @staticmethod
    def now(tz=None):
        return datetime.fromisoformat(utc_now).astimezone(tz or timezone.utc)

main.datetime = fortune.datetime = FixedTime
plugin = main.JrrpPlusPlugin(None)

class Event:
    @staticmethod
    def get_sender_name():
        return "测试"
    @staticmethod
    def get_sender_id():
        return "285019"
    @staticmethod
    def plain_result(text):
        return text

async def run():
    first, second = ("tarot", "daily") if tarot_first == "yes" else ("daily", "tarot")
    outputs = {}
    for name in ("jrrp", first, second, "tarot3", "tarot_celtic"):
        outputs[name], = [x async for x in getattr(plugin, name)(Event())]
    record = plugin.tarot_record
    cached = record.load("285019", "single")
    card = main.format_spread_result(cached)
    assert card in outputs["tarot"] and card in outputs["daily"]
    assert len(record.load("285019", "three")["cards"]) == 3
    assert len(record.load("285019", "celtic_cross")["cards"]) == 10
    extract_score = lambda cmd: int(re.search(r"人品值：(\d+)/100", outputs[cmd])[1])
    assert extract_score("jrrp") == extract_score("daily")
    print(json.dumps({
        "date": cached["date"], "card": cached, "score": extract_score("jrrp"),
        "daily_scores": [fortune.generate_fortune(str(i))[0] for i in range(40)]
    }))

asyncio.run(run())
"""

class MarketSmokeTests(unittest.TestCase):
    def probe(self, data, seed, timestamp="2026-12-09T03:00:00+00:00", tarot_first=False):
        return json.loads(subprocess.check_output(
            [sys.executable, "-B", "-c", PROBE, str(PLUGIN), str(data), timestamp,
             "yes" if tarot_first else "no"],
            env={**os.environ, "PYTHONHASHSEED": str(seed)},
        ))

    def test_daily_and_tarot_are_stable_across_process_restarts(self):
        with TemporaryDirectory() as data:
            first = self.probe(data, 1, tarot_first=True)
            later = self.probe(data, 2)
            self.assertEqual(first, later)
            self.assertGreater(len(set(first["daily_scores"])), 1)
            self.assertTrue(all(1 <= score <= 100 for score in first["daily_scores"]))

    def test_rolls_over_at_beijing_midnight(self):
        with TemporaryDirectory() as data:
            before = self.probe(data, 1, "2026-12-09T15:59:59+00:00")
            after = self.probe(data, 2, "2026-12-09T16:00:00+00:00", tarot_first=True)
            self.assertEqual(before["date"], "20261209")
            self.assertEqual(after["date"], "20261210")
            self.assertNotEqual(before["daily_scores"], after["daily_scores"])
            self.assertEqual(len(list(Path(data).glob("*.json"))), 6)

if __name__ == "__main__":
    unittest.main()
