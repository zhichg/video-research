"""Guest imports and metadata-only report checks, no network or installed browser required."""
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import douyin_metadata as dy

ID = "7199999999999999999"
PROFILE = {"url": dy.BASE + "/user/test-author", "name": "样本", "douyin_id":"account"}
META = {"platform": "douyin", "id": ID, "url": dy.BASE + "/video/" + ID, "statistics":{"view":None}}
ROW = {"id":ID, "url":META["url"], "author_url":PROFILE["url"], "description":"测试文案 #测试",
       "published_display":"2026-01-01 04:00", "display":["1.5万","0","35","12"],
       "info":{"duration_ms":92123,"shown":"01:32"}, "collected_at":"2026-02-01T12:00:00Z"}


class PageTests(unittest.TestCase):
    def test_profile_share(self):
        with patch.object(dy, "short_target", return_value="https://www.iesdouyin.com/share/user/test-author/?from=app"):
            self.assertEqual(dy.resolve_share("分享 https://v.douyin.com/a_b-1/ "), PROFILE["url"])
        self.assertEqual(dy.resolve_share(PROFILE["url"]+"?from=app"),PROFILE["url"])
        with patch.object(dy, "short_target", return_value="https://evil.example/user/x") as fetch:
            for text in ["123", "https://v.douyin.com.evil.example/abc", META["url"],
                         "https://www.douyin.com/user/123", "https://v.douyin.com/test/"]:
                with self.assertRaises(ValueError):
                    dy.resolve_share(text)
            self.assertEqual(fetch.call_count,1)

    def test_notes_excluded_from_videos(self):
        with tempfile.TemporaryDirectory() as d:
            events=[{"header":{**PROFILE,"total":2}},
                    {"list":{"ids":[ID],"notes":["7200000000000000000"]}},{"id":ID,"row":ROW}]
            result=dy.process(dict(PROFILE),{},events,Path(d),True)
            self.assertEqual((result["status"],result["records"],result["excluded_notes"]),("complete",1,1))

    def test_login_events_never_count_as_video_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            events = [{"session":"awaiting_scan"}, {"session":"checking_restart"},
                      {"sessionIssue":"login_not_confirmed"}]
            audit=dy.process(dict(PROFILE),{},events,Path(d),True)
            self.assertEqual(audit["status"], "partial")
            self.assertEqual(audit["records"], 0)
            self.assertEqual(audit["session_steps"], ["awaiting_scan","checking_restart"])
            self.assertEqual(audit["issues"], {"session":"login_not_confirmed"})

    def test_dedicated_resume_only_exports_new_video(self):
        known = dy.merge(META,ROW,PROFILE)
        second = "7200000000000000001"
        row = {**ROW, "id":second, "url":dy.BASE+"/video/"+second}
        records = {ID:known}
        events = [{"header":{**PROFILE,"total":2}}, {"list":{"ids":[ID,second]}},
                  {"id":second,"row":row},{"session":"signed_in_with_profile"}]
        with tempfile.TemporaryDirectory() as d:
            result = dy.process(dict(PROFILE),records,events,Path(d),True)
            self.assertEqual(result["updated_ids"], [second])
            self.assertEqual(result["scope"], "profile_count_matched")
            self.assertEqual(result["status"], "complete")
            self.assertEqual(records[ID], known)

    def test_count_precision_and_order(self):
        m = dy.merge(META,ROW,PROFILE)
        self.assertEqual(m["statistics"], {"like":None,"reply":0,"favorite":35,"share":12,"view":None})
        self.assertEqual(m["statistics_estimate"]["like"],15000)
        self.assertEqual(m["statistics_display"]["like"],"1.5万")
        self.assertEqual(m["published_at"],"2025-12-31T20:00:00Z")
        self.assertEqual(m["duration_s"],92)
        self.assertEqual(dy.gaps(m),[])
        self.assertEqual(dy.parse_count("1.1亿"),(110000000,True))
        self.assertEqual(dy.parse_count("0"),(0,False))
        for x in [None,True,"","赞","0.2","-1"]:
            self.assertIsNone(dy.parse_count(x))

    def test_no_overwrite_even_when_values_change(self):
        m = dy.merge(META,ROW,PROFILE)
        again = dy.merge(m,{**ROW,"display":["5000","350","20","3"]},PROFILE)
        self.assertEqual(m,again)
        self.assertNotIn("duration_s",META)

    def test_fail_closed(self):
        for changes in ({"author_url":PROFILE["url"]+"x"},{"id":ID+"1"},{"url":META["url"]+"?x"},
                        {"display":["1"]},{"published_display":"昨天"}):
            with self.assertRaises(ValueError):
                dy.merge(META, {**ROW,**changes},PROFILE)
        with self.assertRaises(ValueError):
            dy.merge({**META,"published_at_beijing":"2024-01-01"},ROW,PROFILE)

    def test_unknown_duration_and_counts(self):
        for info in (None,{"duration_ms":0},{"duration_ms":92000,"shown":"03:00"}):
            m = dy.merge(META,{**ROW,"info":info,"display":[None,"0","45","1"]},PROFILE)
            self.assertEqual(dy.gaps(m),["点赞","时长"])

    def test_snapshot_roundtrip_and_exclusion(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)
            records={ID:deepcopy(META)}
            row={**ROW, "asr_text":"ignored", "extra":"ignored"}
            audit=dy.process(PROFILE,records,[{"id":ID,"row":row}],out)
            audit["method"]="offline_replay"
            with patch.object(dy.report, "transcript", side_effect=AssertionError("no reading transcripts")):
                dy.export(out,PROFILE,records,audit)
            self.assertEqual(dy.plan(dy.inventory(out)[1])["pending"],0)
            self.assertEqual(audit["scope"],"inventory_only")
            self.assertEqual(audit["updated_ids"],[ID])
            for file in out.rglob("*.json"):
                self.assertNotIn("ignored",file.read_text(encoding="utf8"))

    def test_profile_coverage_is_distinct_from_detail_coverage(self):
        for count,scope in [(1,"profile_count_matched"),(2,"profile_partial"),(None,"profile_partial")]:
            with tempfile.TemporaryDirectory() as d:
                events=[{"header":{**PROFILE,"total":count}}, {"list":{"ids":[ID,ID]}}, {"id":ID,"row":ROW}]
                audit=dy.process(dict(PROFILE),{},events,Path(d),True)
                self.assertEqual(audit["scope"],scope)
                self.assertEqual(audit["discovered"],1)
                self.assertEqual(audit["pending"],0)
                self.assertEqual(audit["status"],"complete" if count==1 else "partial")

    def test_interrupted_stream_retains_verified_changes(self):
        def events():
            yield {"id": ID, "row": ROW}
            raise RuntimeError("interrupted")
        with tempfile.TemporaryDirectory() as d:
            audit=dy.process(PROFILE,{ID:deepcopy(META)},events(),Path(d))
            self.assertEqual(audit["updated_ids"],[ID])
            self.assertEqual(audit["issues"],{"session":"RuntimeError"})
            self.assertEqual(audit["status"],"partial")

    def test_blocked_preserves_unfinished(self):
        with tempfile.TemporaryDirectory() as d:
            records={ID:deepcopy(META)}
            audit=dy.process(PROFILE,records,[{"id":ID,"issue":"blocked"},{"id":ID,"row":ROW}],Path(d))
            self.assertEqual(audit["status"],"partial")
            self.assertEqual(audit["pending"],1)
            self.assertEqual(records[ID],META)

    def test_mismatched_author_never_enters_discovered_library(self):
        with tempfile.TemporaryDirectory() as d:
            records={}
            events=[{"list":{"ids":[ID]}},{"id":ID,"row":{**ROW,"author_url":dy.BASE+"/user/other"}}]
            audit=dy.process(PROFILE,records,events,Path(d),True)
            self.assertFalse(records)
            self.assertEqual(audit["unverified_ids"],[ID])
            self.assertEqual(audit["status"],"partial")


if __name__ == "__main__":
    unittest.main()
