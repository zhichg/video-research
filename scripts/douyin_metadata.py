"""Offline inventory / replay and explicitly authorized Douyin browser collection."""
import argparse
import csv
import datetime as dt
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from collections import Counter
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import douyin_report as report
import research

FIELDS = ("like", "reply", "favorite", "share")  # page order, not the report's legend order
CN = dt.timezone(dt.timedelta(hours=8))
BASE = "https://www.douyin.com"
PROFILE = re.compile(r"https://www\.douyin\.com/user/([\w-]+)")
ID = re.compile(r"[0-9]{16,24}")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def short_target(url):
    try:
        with urllib.request.build_opener(NoRedirect).open(url, timeout=20):
            raise ValueError("Expected a profile redirect")
    except urllib.error.HTTPError as exc:
        with exc:
            if exc.code not in (301,302,303,307,308):
                raise ValueError("Share request refused or unavailable") from None
            return exc.headers.get("Location", "")


def resolve_share(text):
    urls = re.findall(r'https?://[^\s，。！？、<>"“”]+', text)
    if len(urls) != 1:
        raise ValueError("请提供一条抖音主页分享链接，可直接粘贴整段分享文字")
    url = urls[0]
    for _ in range(4):
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc not in (
                "v.douyin.com", "www.douyin.com", "www.iesdouyin.com"):
            break
        if parts.netloc == "v.douyin.com" and re.fullmatch(r"/[a-zA-Z0-9_-]+/?",parts.path):
            url = short_target("https://v.douyin.com"+parts.path)
            continue
        match = re.fullmatch(r"/(?:share/)?user/([a-zA-Z0-9_-]+)/?",parts.path)
        if match and parts.netloc != "v.douyin.com" and match[1] != "self" and not match[1].isdigit():
            return BASE+"/user/"+match[1]
        break
    raise ValueError("请提供抖音作者主页分享链接，不能用作品链接或数字 ID 替代")


def gaps(meta):
    result = [report.METRICS[k] for k in FIELDS if report.metric(meta, k)["value"] is None]
    if not (report.nonnegative(meta.get("duration_s")) or 0):
        result.append("时长")
    if not meta.get("published_at"):
        result.append("发布时分" if meta.get("published_at_beijing") else "发布日期")
    if not (meta.get("author") or {}).get("sec_uid"):
        result.append("作者复核")
    if meta.get("description_precision") == "title_only" or not (meta.get("description") or meta.get("title")):
        result.append("完整文案")
    return result


def inventory(root):
    manifest = research.read(root / "manifest.json")
    profile = research.read(root / "profile.json") if (root / "profile.json").exists() else {}
    records = {}
    for key, item in manifest["items"].items():
        if item.get("platform") != "douyin":
            continue
        vid = str(item["id"])
        if not re.fullmatch(r"[0-9]{16,24}", vid) or key != "douyin_" + vid or vid in records:
            raise ValueError("invalid_inventory")
        path = root / "videos" / key / "metadata.json"
        if not path.resolve().is_relative_to(root):
            raise ValueError("invalid_metadata_path")
        meta = research.read(path) if path.exists() else {
            "platform": "douyin", "id": vid, "url": "https://www.douyin.com/video/" + vid,
            "statistics": {}, "transcript_status": "not_requested"}
        if meta.get("id") != vid or meta.get("platform") != "douyin":
            raise ValueError("metadata_id_mismatch")
        records[vid] = meta
        meta["url"] = f"{BASE}/video/{vid}"
    return profile, records


def plan(records):
    pending = {i: missing for i, m in records.items() if (missing := gaps(m))}
    return {"records": len(records), "pending": len(pending), "pending_fields": pending,
            "missing_counts": dict(Counter(k for fields in pending.values() for k in fields))}


def parse_count(text):
    if not isinstance(text, str) or not re.fullmatch(r"(?:\d+|\d+(?:\.\d+)?[万亿])", text):
        return None
    unit = {"万": 10000, "亿": 100000000}.get(text[-1], 1)
    return int(Decimal(text.rstrip("万亿")) * unit), unit != 1


def duration(info):
    ms = info.get("duration_ms")
    if type(ms) is not int or ms <= 0:
        return None
    shown = info.get("shown") or ""
    if re.fullmatch(r"\d+:[0-5]\d(?::[0-5]\d)?", shown):
        seconds = sum(int(v)*60**n for n,v in enumerate(reversed(shown.split(":"))))
        if seconds and abs(seconds-ms/1000) > 2:
            return None
    return ms


def merge(old, row, profile):
    """Fill only absent fields, using page values verified against this one author's profile."""
    vid = old["id"]
    url = f"{BASE}/video/{vid}"
    if row.get("id") != vid or row.get("url") != url:
        raise ValueError("id_mismatch")
    sec = profile["url"].split("/")[-1]
    author = old.get("author") or {}
    if row.get("author_url") != profile["url"] or author.get("sec_uid") not in (None, "", sec):
        raise ValueError("author_mismatch")
    stamp = row["collected_at"]
    if dt.datetime.fromisoformat(stamp).tzinfo is None:
        raise ValueError("invalid_timestamp")
    when = row["published_display"]
    local = dt.datetime.strptime(when, "%Y-%m-%d %H:%M").replace(tzinfo=CN)
    if old.get("published_at_beijing") and not when.startswith(old["published_at_beijing"][:10]):
        raise ValueError("date_conflict")
    values = row["display"]
    if not isinstance(values, list) or len(values) != 4:
        raise ValueError("invalid_counts")
    m = deepcopy(old)
    fields = []
    if not author.get("sec_uid"):
        m["author"] = {"name": profile.get("name") or author.get("name"),
                       "id": profile.get("douyin_id") or author.get("id"), "sec_uid": sec}
        m["author_verification"] = "详情页作者链接与主页匹配"
        fields.append("author")
    desc = row.get("description") or ""
    if "完整文案" in gaps(old) and desc.strip() and not desc.rstrip().endswith(("...展开", "…展开")):
        m.update(description=desc, description_precision="caption",
                 title=old.get("title") or desc.splitlines()[0].split("#")[0].strip() or desc[:60],
                 hashtags=re.findall(r"#([^\s#]+)", desc))
        fields.append("description")
    if not old.get("published_at"):
        m.update(published_at=local.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 published_at_beijing=when, published_at_page_display=when, page_display_timezone="Asia/Shanghai",
                 page_display_utc_offset_minutes=480, publication_precision="minute", publication_source=url)
        fields.append("published_at")
    ms = duration(row.get("info") or {})
    if "时长" in gaps(old) and ms:
        seconds = max(1, round(ms/1000))
        m.update(duration_ms=ms, duration_s=seconds, duration_source=url,
                 duration_display=f"{seconds//60:02}:{seconds%60:02}")
        fields.append("duration_s")
    for k, text in zip(FIELDS, values):
        number = parse_count(text)
        if not number or report.metric(old, k)["value"] is not None:
            continue
        n, approx = number
        for section, val in (("statistics", None if approx else n), ("statistics_estimate", n),
                             ("statistics_display", text), ("statistics_is_approximate", approx)):
            m.setdefault(section, {})[k] = val
        fields.append(k)
        if k == "reply" and n == 0 and row.get("comment_empty") is True:
            m["comment_count_evidence"] = "评论按钮显示抢首评，评论区显示暂无评论"
    if fields:
        m.setdefault("collected_at", stamp)
        m.setdefault("statistics", {}).setdefault("view", None)
        m.setdefault("metadata_updates", []).append({"source": url, "at": stamp, "fields": fields})
        m["missing_fields"] = gaps(m)
    return m


def browser_output(lines):
    for line in lines:
        event = json.loads(line)
        if "session" in event or "sessionIssue" in event:
            print(line.strip(), file=sys.stderr, flush=True)
        yield event


def guest_events(job, stdio=False):
    if stdio:
        # The Node launcher owns the browser. Exchange only the plan and metadata.
        print(json.dumps({"browser_job":job}), flush=True)
        sys.stdin.reconfigure(encoding="utf-8")
        yield from browser_output(sys.stdin)
        return
    script = Path(__file__).with_name("douyin_guest.cjs")
    with subprocess.Popen(["node", str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          encoding="utf-8") as proc:
        proc.stdin.write(json.dumps(job))
        proc.stdin.close()
        yield from browser_output(proc.stdout)
        if proc.wait():
            raise RuntimeError("headless_session_failed")


def replay_events(files, allowed):
    for path in files:
        for vid, row in research.read(path).items():
            if vid in allowed:
                yield {"id": vid, "row": row}


def session_events(events, issues):
    # Keep the verified changes and discovery counters if the source stops mid-stream.
    try:
        yield from events
    except (OSError, RuntimeError, ValueError, KeyboardInterrupt) as exc:
        issues["session"] = type(exc).__name__


def process(profile, records, events, out, discover=False):
    issues, updated, found, verified = {}, set(), set(), set()
    total = None
    session_steps = []
    notes = set()
    for event in session_events(events, issues):
        if "sessionIssue" in event:
            issues["session"] = event["sessionIssue"]
            break
        if "session" in event:
            session_steps.append(event["session"])
            continue
        if "header" in event:
            header = event["header"]
            if header.get("issue") or header.get("url") != profile["url"]:
                issues["profile"] = header.get("issue", "mismatch")
                break
            total = header.get("total")
            profile.update(name=header["name"], douyin_id=header.get("douyin_id") or profile.get("douyin_id"))
            if total is not None:
                profile["works_display"] = str(total)
            continue
        if "list" in event:
            page = event["list"]
            found = {i for i in page["ids"] if isinstance(i, str) and ID.fullmatch(i)}
            notes = {i for i in page.get("notes", []) if isinstance(i, str) and ID.fullmatch(i)} - found
            issues.pop("discovery", None)
            if page.get("issue"):
                issues["discovery"] = page["issue"]
            research.save(out / "discovery.json", page)
            continue
        vid = event["id"]
        if not ID.fullmatch(vid) or (vid not in records and vid not in found):
            raise ValueError("unexpected_id")
        if event.get("issue"):
            issues[vid] = event["issue"]
            if event["issue"] == "blocked":
                break
            continue
        old = records.get(vid, {"platform": "douyin", "id": vid, "url": f"{BASE}/video/{vid}",
                                "transcript_status": "not_requested"})
        try:
            row = event["row"]
            meta = merge(old, row, profile)
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
            issues[vid] = "invalid_or_mismatched_observation"
            continue
        verified.add(vid)
        issues.pop(vid, None)
        if meta != old:
            updated.add(vid)
            records[vid] = meta
            folder = out / "videos" / ("douyin_" + vid)
            research.save(folder / "metadata.json", meta)
            # A replay can supply metrics and time separately. Keep evidence for both.
            evidence = folder / "headless-page.raw.json"
            rows = research.read(evidence) if evidence.exists() else []
            safe = {k:row.get(k) for k in ("id","url","author_url","description","published_display","display","collected_at")}
            safe["info"] = {k:(row.get("info") or {}).get(k) for k in ("duration_ms","shown")}
            if row.get("comment_empty") is True:
                safe["comment_empty"] = True
            research.save(evidence, rows+[safe])
    missing_ids = sorted(found - records.keys())
    matched = bool(discover and total and len(found)+len(notes) == total and not missing_ids and not issues)
    audit = dict(plan(records), issues=issues, at=research.now(), updated_ids=sorted(updated),
                 verified_count=len(verified), profile_total=total, discovered=len(found), excluded_notes=len(notes),
                 unverified_ids=missing_ids, actual_route="unverified",
                 scope=("profile_count_matched" if matched else "profile_partial") if discover else "inventory_only")
    if session_steps:
        audit["session_steps"] = session_steps
    audit["status"] = "partial" if issues or audit["pending"] or (discover and not matched) else "complete"
    return audit


def export(out, profile, records, audit):
    research.save(out / "metadata-status.json", audit)
    research.save(out / "profile.json", profile)
    manifest = {"schema_version": "1.0", "items": {}, "transcripts_requested": False,
                "sources": [{"method": audit["method"], "scope": audit["scope"], "status": audit["status"], "at": audit["at"],
                             "pending": audit["pending"], "selected_count": len(records)}]}
    ordered = sorted(records.values(), key=report.publication_order, reverse=True)
    overview = []
    for rank, m in enumerate(ordered, 1):
        vid = m["id"]
        key = "douyin_" + vid
        m["rank"] = rank
        missing = gaps(m)
        m["missing_fields"] = missing
        item = {"id": vid, "key": key, "platform": "douyin", "url": m["url"],
                "transcript_status": "not_requested", "status": "metadata_only",
                "metadata_coverage": "partial" if missing else "complete"}
        manifest["items"][key] = item
        research.save(out / "videos" / key / "metadata.json", m)
        shown = {k+"_display": (m.get("statistics_display") or {}).get(k) for k in FIELDS}
        overview.append({**item, **m, **m.get("statistics", {}), **shown, "missing_fields": "、".join(missing)})
    research.save(out / "manifest.json", manifest)
    research.save(out / "videos.json", {"schema_version": "1.0", "profile": profile, "count": len(records),
                                        "selection": manifest["sources"][0], "videos": ordered})
    research.write_csv(out / "overview.csv", overview, ["key", "platform", "title", "published_at",
                       "published_at_beijing", "duration_s", "status", "url", "like", "favorite", "reply",
                       "share", "like_display", "favorite_display", "reply_display", "share_display", "missing_fields"])
    data, _ = report.generate(out, metadata_only=True)
    if data["warnings"] or [r["id"] for r in data["records"]] != [r["id"] for r in ordered]:
        raise ValueError("report_validation_failed")
    with (out / "report" / "视频总表.csv").open(encoding="utf-8-sig", newline="") as stream:
        table = list(csv.reader(stream))
    changed = set(audit["updated_ids"])
    with (out / "增量.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows([table[0]] + [r for r in table[1:] if r[1] in changed])
    for m, r in zip(ordered, data["records"]):
        if any(report.metric(m, k)["value"] != r[k] for k in FIELDS):
            raise ValueError("report_metric_mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Read-only source library")
    parser.add_argument("--profile", "--share", help="Douyin homepage share text, short link or canonical URL")
    parser.add_argument("--expected-id", help="Require a matching displayed Douyin ID")
    parser.add_argument("--output", type=Path, help="New library directory")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--session-dir", type=Path, help="Dedicated directory for authorized manual Douyin sign-in and reuse")
    parser.add_argument("--reauth", action="store_true", help="Open the manual sign-in window even with an existing profile")
    parser.add_argument("--login-timeout", type=int, default=300, help="Seconds allowed for manual sign-in (30 to 1800)")
    parser.add_argument("--browser-stdio", action="store_true", help=argparse.SUPPRESS)
    source.add_argument("--replay", type=Path, action="append", help="Offline ID-keyed page observations")
    parser.add_argument("--discover", action="store_true", help="Also enumerate the public works tab")
    parser.add_argument("--playwright-core", type=Path, help="Existing local playwright-core package directory")
    args = parser.parse_args()
    browser = args.session_dir is not None
    if args.discover and not browser:
        parser.error("--discover requires --session-dir (dedicated headless browser)")
    if args.reauth and not args.session_dir:
        parser.error("--reauth requires --session-dir")
    if not 30 <= args.login_timeout <= 1800:
        parser.error("--login-timeout must be 30 to 1800 seconds")
    if not args.root and not (args.discover and args.profile):
        parser.error("Provide --root or --discover --profile with an authorized browser mode")
    profile, records = inventory(args.root.resolve()) if args.root else ({}, {})
    if not records and not args.discover:
        parser.error("No Douyin IDs in this library")
    preview = plan(records)
    if not browser and not args.replay:
        print(json.dumps({"dry_run": True, "network_requests": 0, **preview}, ensure_ascii=False, indent=2))
        return 0
    if args.profile:
        if not args.session_dir:
            parser.error("Homepage share collection requires --session-dir")
        try:
            url = resolve_share(args.profile)
        except (OSError,ValueError) as exc:
            parser.error(str(exc) if isinstance(exc,ValueError) else "主页分享链接解析失败")
    else:
        url = (profile.get("url") or "").rstrip("/")
    if args.expected_id:
        if profile.get("douyin_id") and profile["douyin_id"] != args.expected_id:
            parser.error("抖音号与已有资料库不符")
        profile["douyin_id"] = args.expected_id
    match = PROFILE.fullmatch(url)
    if not match or (profile.get("url") and profile["url"].rstrip("/") != url):
        parser.error("Provide one matching canonical https://www.douyin.com/user/... profile")
    if any((r.get("author") or {}).get("sec_uid") not in ("", None, match[1]) for r in records.values()):
        parser.error("Conflicting author in source library")
    profile["url"] = url
    if not args.output or args.output.exists():
        parser.error("A new --output directory is required")
    out = args.output.resolve()
    if args.root and out.is_relative_to(args.root.resolve()):
        parser.error("Keep --output outside the original library")
    if args.replay and any(not f.is_file() for f in args.replay):
        parser.error("Replay file missing")
    pending = list(preview["pending_fields"])
    job = {"profile": url, "douyin_id": profile.get("douyin_id"), "known": list(records), "pending": pending,
           "withDuration": [i for i in pending if records[i].get("duration_s")],
           "module": str(args.playwright_core.resolve()) if args.playwright_core else None,
           "discover": args.discover}
    if args.session_dir:
        session = args.session_dir.absolute()
        if session.is_symlink() or not session.name:
            parser.error("Use a new, dedicated, non-linked session directory")
        for folder in [out, *([args.root.resolve()] if args.root else [])]:
            if session.resolve().is_relative_to(folder) or folder.is_relative_to(session.resolve()):
                parser.error("Keep the session directory separate from all libraries")
        job.update(sessionDir=str(session), reauth=args.reauth, loginTimeout=args.login_timeout)
    live = browser and bool(pending or args.discover)
    events = guest_events(job, args.browser_stdio) if live else replay_events(args.replay or [], pending)
    out.mkdir(parents=True, exist_ok=False)
    try:
        audit = process(profile, records, events, out, args.discover)
    except (OSError, RuntimeError, ValueError, KeyboardInterrupt) as exc:
        audit = process(profile, records, [], out, args.discover)
        audit.update(status="partial", issues={"session":type(exc).__name__})
    finally:
        events.close()
    audit.update(method="dedicated_browser" if live else "offline_replay" if args.replay else "cached",
                 initial_pending=len(pending))
    export(out, profile, records, audit)
    print(json.dumps({"records":len(records), "updated":len(audit["updated_ids"]),
                      "pending":audit["pending"], "status":audit["status"], "scope":audit["scope"],
                      "issues":audit["issues"], "output":str(out)}, ensure_ascii=False))
    return 0 if audit["status"] == "complete" else 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
