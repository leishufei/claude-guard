import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import risk_check
import target_region
from target_region import (
    DEFAULT_REGION, TargetRegion, TargetRegionError, infer_from_node_name,
    region_for, resolve_for_switch, windows_timezone,
)


class FakeClient:
    def __init__(self, pages):
        self.pages = pages
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        page = next((value for key, value in self.pages.items()
                     if key in url), None)
        if isinstance(page, Exception):
            raise page
        if page is None:
            raise OSError("no route")
        return page if isinstance(page, bytes) else json.dumps(page).encode()


def trace(ip, loc):
    return "fl=1\nip={}\nloc={}\n".format(ip, loc).encode()


class NodeNameTests(unittest.TestCase):

    def check(self, node, code, zone):
        region = infer_from_node_name(node)
        self.assertIsNotNone(region, node)
        self.assertEqual((region.country_code, region.timezone_id), (code, zone))
        self.assertEqual(region.source, "node_name")
        self.assertEqual(region.node, node)

    def test_common_node_names(self):
        self.check("🇺🇸 美国 洛杉矶 01 | IEPL 专线", "US", "Pacific Standard Time")
        self.check("US-NewYork-01", "US", "Eastern Standard Time")
        self.check("美国 凤凰城", "US", "US Mountain Standard Time")
        self.check("US-CA-LosAngeles", "US", "Pacific Standard Time")
        self.check("JP01 IPLC", "JP", "Tokyo Standard Time")
        self.check("🇯🇵 日本 东京 01", "JP", "Tokyo Standard Time")
        self.check("新加坡 SG 03", "SG", "Singapore Standard Time")
        self.check("🇬🇧 英国 伦敦", "GB", "GMT Standard Time")
        self.check("🇩🇪 Germany Frankfurt", "DE", "W. Europe Standard Time")

    def test_restricted_regions_are_refused(self):
        for node in ("香港 HK 01", "🇭🇰 中国香港 01", "俄罗斯 01"):
            with self.assertRaises(TargetRegionError, msg=node) as caught:
                infer_from_node_name(node)
            self.assertIn("不支持", str(caught.exception))

    def test_unknown_or_ambiguous_names_give_no_guess(self):
        for node in ("", "IEPL 专线 01", "香港→日本 中转", "🇯🇵🇺🇸 双栈"):
            self.assertIsNone(infer_from_node_name(node), node)


class MappingTests(unittest.TestCase):

    def test_windows_zone_mapping(self):
        self.assertEqual(windows_timezone("Asia/Tokyo"), "Tokyo Standard Time")
        self.assertEqual(windows_timezone("America/New_York"),
                         "Eastern Standard Time")
        self.assertEqual(windows_timezone("Europe/Kyiv"),
                         "FLE Standard Time")
        self.assertEqual(windows_timezone("Not/AZone"), "")

    def test_region_for_uses_observed_zone_and_city(self):
        region = region_for("US", "America/Chicago", "Chicago", "exit_ip")
        self.assertEqual(region.timezone_id, "Central Standard Time")
        self.assertEqual(region.city, "芝加哥")
        self.assertEqual(region.languages, "en-US,en")
        self.assertEqual(region.describe(), "美国 · 芝加哥（en-US）")

    def test_region_for_rejects_restricted_and_china_zones(self):
        with self.assertRaises(TargetRegionError):
            region_for("HK", "Asia/Hong_Kong")
        self.assertIsNone(region_for("ZZ"))
        self.assertIsNone(region_for("SG", "Asia/Shanghai"))
        self.assertIsNone(region_for("not a code"))

    def test_every_country_is_consistent_with_the_device_check(self):
        for code, (_name, zone, _city, languages) in \
                target_region.COUNTRIES.items():
            windows_name = windows_timezone(zone)
            self.assertTrue(windows_name, code)
            self.assertNotEqual(windows_name, "China Standard Time", code)
            primary = languages.split(",")[0].split("-")[0].lower()
            self.assertIn(primary, risk_check.LANG_MAP.get(code, []), code)
        missing = (set(risk_check.LANG_MAP) - set(target_region.COUNTRIES)
                   - target_region.RESTRICTED_COUNTRIES)
        self.assertEqual(missing, set())

    def test_stored_region_validation(self):
        region = region_for("JP", "Asia/Tokyo", "Tokyo", "exit_ip", "JP 01")
        self.assertEqual(TargetRegion.from_dict(region.to_dict()), region)
        for changes in ({"country_code": "jp1"},
                        {"timezone_id": "Pacific Standard Time"},
                        {"languages": ""}):
            self.assertIsNone(TargetRegion.from_dict(
                {**region.to_dict(), **changes}), changes)
        self.assertIsNone(TargetRegion.from_dict("JP"))


class DetectExitTests(unittest.TestCase):
    IP = "106.72.33.10"

    def detect(self, pages):
        client = FakeClient(pages)
        return target_region.detect_exit_region(7890, "node", client=client), client

    def test_measured_exit_wins(self):
        region, _client = self.detect({
            "https://claude.ai/cdn-cgi": trace(self.IP, "JP"),
            "/api/iprisk": {"countryCode": "JP", "timezone": "Asia/Tokyo",
                            "city": "Osaka"},
        })
        self.assertEqual((region.country_code, region.city, region.source),
                         ("JP", "大阪", "exit_ip"))

    def test_geoip_fills_missing_zone(self):
        region, _client = self.detect({
            "https://claude.ai/cdn-cgi": trace(self.IP, "US"),
            "/api/iprisk": {"countryCode": "US"},
            "/api/geoip": {"country_code": "US", "timezone": "America/Denver",
                           "city": "Denver"},
        })
        self.assertEqual(region.timezone_id, "Mountain Standard Time")

    def test_trace_country_is_last_resort(self):
        region, _client = self.detect({
            "https://claude.ai/cdn-cgi": trace(self.IP, "DE"),
            "/api/iprisk": OSError("down"), "/api/geoip": OSError("down"),
        })
        self.assertEqual(region.country_code, "DE")
        self.assertEqual(region.timezone_id, "W. Europe Standard Time")

    def test_no_trace_means_unknown(self):
        region, _client = self.detect({})
        self.assertIsNone(region)

    def test_restricted_exit_raises(self):
        with self.assertRaises(TargetRegionError):
            self.detect({
                "https://claude.ai/cdn-cgi": trace(self.IP, "HK"),
                "/api/iprisk": {"countryCode": "HK"},
            })


class ResolveTests(unittest.TestCase):

    def test_fallback_order(self):
        measured = region_for("JP", "Asia/Tokyo", "", "exit_ip", "x")
        self.assertIs(resolve_for_switch(
            "US 01", 7890, settings={}, detect=lambda port, node: measured),
            measured)

        def broken(port, node):
            raise OSError("offline")

        messages = []
        by_name = resolve_for_switch("US-NewYork-01", 7890, messages.append,
                                     settings={}, detect=broken)
        self.assertEqual((by_name.timezone_id, by_name.source),
                         ("Eastern Standard Time", "node_name"))
        self.assertTrue(messages)

        saved = region_for("FR", "Europe/Paris", "", "exit_ip", "IEPL 01")
        settings = {"appliedRegion": saved.to_dict()}
        again = resolve_for_switch("IEPL 01", 7890, settings=settings,
                                   detect=lambda port, node: None)
        self.assertEqual((again.country_code, again.source), ("FR", "saved"))

        other = resolve_for_switch("IEPL 02", 7890, settings=settings,
                                   detect=lambda port, node: None)
        self.assertEqual(other.timezone_id, DEFAULT_REGION.timezone_id)
        self.assertEqual((other.source, other.node), ("default", "IEPL 02"))

    def test_restricted_exit_is_not_masked_by_fallbacks(self):
        def hong_kong(port, node):
            raise TargetRegionError("出口位于香港")

        with self.assertRaises(TargetRegionError):
            resolve_for_switch("🇺🇸 美国 01", 7890, settings={}, detect=hong_kong)


class StoredRegionTests(unittest.TestCase):

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patcher = mock.patch.object(
            risk_check, "SETTINGS_PATH",
            os.path.join(directory.name, "settings.json"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_save_applied_and_predicted_regions(self):
        self.assertEqual(target_region.applied_region(), DEFAULT_REGION)
        region = region_for("JP", "Asia/Tokyo", "", "exit_ip", "JP 01")
        target_region.save_applied_region(region)
        self.assertEqual(target_region.applied_region(), region)
        self.assertEqual(target_region.predicted_region("JP 01"), region)
        self.assertEqual(
            target_region.predicted_region("US-NewYork-01").timezone_id,
            "Eastern Standard Time")
        self.assertEqual(target_region.predicted_region("IEPL 05"),
                         DEFAULT_REGION)
        target_region.save_applied_region(None)
        self.assertEqual(target_region.applied_region(), DEFAULT_REGION)


if __name__ == "__main__":
    unittest.main()
