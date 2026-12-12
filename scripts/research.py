"""Batch Bilibili/Douyin research collection. No browser or cloud calls."""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import datetime as dt
import hashlib
import gzip
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse as up
import urllib.request as ur
import zlib
import threading

sys.path.insert(0, str(Path(__file__).parent / "vendor"))
import bililens_extract as bili


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe_error(exc):
    # Signed CDN URLs and request bodies never go into the state/console.
    return re.sub(r"https?://[^\s\"'<>]+", "[url redacted]", str(exc))[:500]


@contextlib.contextmanager
def writer_lock(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".writer.lock"
    token = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(token, str(os.getpid()).encode())
        os.close(token)
        yield
    finally:
        lock.unlink(missing_ok=True)


class Network:
    def __init__(self, mode="direct", delay=0.6):
        self.mode, self.delay, self.last = mode, delay, 0
        self.opener = ur.build_opener(ur.ProxyHandler({})) if mode == "direct" else ur.build_opener()
        self.events = []
        self.rate_lock = threading.Lock()

    def bytes(self, url, headers=None, cap=32 * 1024 * 1024):
        if up.urlsplit(url).scheme != "https":
            raise ValueError("Only HTTPS transport is supported")
        with self.rate_lock:
            time.sleep(max(0, self.delay - (time.monotonic() - self.last)))
            self.last = time.monotonic()
        head = {"User-Agent": bili.USER_AGENT, "Referer": "https://www.bilibili.com/"}
        head.update(headers or {})
        # Two bounded retries for transport/5xx only. Auth/risk responses stop.
        for attempt in range(3):
            try:
                with self.opener.open(ur.Request(url, headers=head), timeout=30) as response:
                    value = response.read(cap + 1)
                    if len(value) > cap:
                        raise ValueError("Response size limit exceeded")
                    encoding = response.headers.get("Content-Encoding", "").lower()
                    if encoding == "gzip":
                        value = gzip.decompress(value)
                    elif encoding == "deflate":
                        try:
                            value = zlib.decompress(value)
                        except zlib.error:
                            value = zlib.decompress(value, -zlib.MAX_WBITS)
                    if len(value) > cap:
                        raise ValueError("Decoded response size limit exceeded")
                    self.events.append({"host": up.urlsplit(response.url).hostname, "http": response.status})
                    return value
            except Exception as exc:
                code = getattr(exc, "code", None)
                if code in {401, 403, 412, 429} or isinstance(exc, ValueError) or attempt == 2:
                    raise
                if code is not None and code < 500:
                    raise
                time.sleep(0.8 * (2 ** attempt))

    def json(self, url, headers=None):
        return json.loads(self.bytes(url, headers))

    def resolve(self, url):
        with self.opener.open(ur.Request(url, headers={"User-Agent": bili.USER_AGENT}), timeout=30) as r:
            return r.url


DY_HEADERS = {"Origin": "https://open.douyin.com", "Referer": "https://open.douyin.com/"}


def dy_json(net, url):
    # curl_cffi is an optional transport, not a login/browser dependency.
    try:
        from curl_cffi import requests
    except ImportError:
        return net.json(url, DY_HEADERS)
    time.sleep(max(0, net.delay - (time.monotonic() - net.last)))
    net.last = time.monotonic()
    with requests.Session(impersonate="chrome", trust_env=net.mode != "direct") as session:
        response = session.get(url, headers=DY_HEADERS, timeout=30)
        response.raise_for_status()
        net.events.append({"host": up.urlsplit(response.url).hostname, "http": response.status_code})
        if len(response.content) > 32 * 1024 * 1024:
            raise ValueError("Response size limit exceeded")
        result = response.json()
    if result.get("status_code", 0) != 0:
        raise ValueError("Douyin API status=" + str(result.get("status_code")))
    return result


def reference(value, platform=None):
    url = re.search(r"https?://[^\s<>\"'，。]+", value)
    value = url.group(0).rstrip(").,，。") if url else value.strip()
    if value.startswith("bilibili:"):
        platform, value = "bilibili", value[9:]
    elif value.startswith("douyin:"):
        platform, value = "douyin", value[7:]
    if re.fullmatch(r"BV[0-9A-Za-z]{10}|av\d+", value, re.I):
        return "https://www.bilibili.com/video/" + value
    if re.fullmatch(r"\d{16,24}", value) and platform == "douyin":
        return "https://www.douyin.com/video/" + value
    if value.isdigit() and platform == "bilibili":
        return "https://space.bilibili.com/" + value + "/video"
    if value.startswith("https://"):
        host = (up.urlsplit(value).hostname or "").lower()
        allowed = ("bilibili.com", "b23.tv", "douyin.com", "iesdouyin.com")
        if any(host == d or host.endswith("." + d) for d in allowed):
            return value
    raise ValueError("需要 B站 BV/UID、抖音带平台标记的作品ID或主页/分享链接；账号昵称不能猜成作品ID")


def item_for(url):
    host = up.urlsplit(url).hostname or ""
    if host.endswith("bilibili.com"):
        ref = bili.parse_reference(url)
        if not (ref.get("bvid") or ref.get("aid")):
            raise ValueError("Only public video references are supported")
        vid = ref.get("bvid") or "av" + str(ref["aid"])
        page = ref.get("page", 1)
        return {"key": f"bilibili_{vid}_p{page}", "platform": "bilibili", "url": url, "status": "pending"}
    match = re.search(r"/(?:video|note)/(\d{16,24})|(?:modal_id|aweme_id|item_id)=(\d{16,24})", url)
    if not match:
        raise ValueError("No video ID in resolved reference")
    vid = next(x for x in match.groups() if x)
    return {"key": "douyin_" + vid, "id": vid, "platform": "douyin", "url": "https://www.douyin.com/video/" + vid, "status": "pending"}


def ydl_options(net):
    return {"quiet": True, "no_warnings": True, "cachedir": False,
            "socket_timeout": 30, "retries": 2, "extractor_retries": 1,
            **({"proxy": ""} if net.mode == "direct" else {})}


def enumerate_profile(url, net, limit):
    if "space.bilibili.com" in url:
        import yt_dlp
        options = {**ydl_options(net), "extract_flat": True, "skip_download": True}
        if limit:
            options["playlistend"] = limit
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
            entries = list(info.get("entries") or [])
        urls = []
        for entry in entries:
            candidate = entry.get("url") or entry.get("webpage_url") or entry.get("id", "")
            if "BV" in candidate:
                urls.append(reference(candidate, "bilibili"))
            else:
                raise ValueError("Nested/unsupported profile entry; collection completeness is unverified")
        if not urls:
            raise ValueError("Profile returned no works; cannot treat an empty page as success")
        return urls, {"status": "limited" if limit else "pagination_exhausted_unverified", "count": len(urls)}
    sec = up.urlsplit(url).path.split("/user/", 1)[-1].split("/")[0]
    if not sec or "/user/" not in url:
        raise ValueError("需要可验证的抖音主页 sec_uid 链接")
    cursor, seen_cursors, urls, seen_ids = 0, set(), [], set()
    # Public unsigned endpoint may be blocked; never escalate to browser/login.
    while cursor not in seen_cursors:
        seen_cursors.add(cursor)
        payload = dy_json(net, "https://www.douyin.com/aweme/v1/web/aweme/post/?" + up.urlencode({"aid": 6383, "sec_user_id": sec, "count": 20, "max_cursor": cursor}))
        works = payload.get("aweme_list")
        if not isinstance(works, list) or not works:
            raise ValueError("Anonymous profile pagination unavailable/empty; supplied video links or verified cached inventory are needed")
        for work in works:
            if work.get("author", {}).get("sec_uid") != sec:
                raise ValueError("Profile work author mismatch")
            vid = str(work["aweme_id"])
            if vid not in seen_ids:
                seen_ids.add(vid)
                urls.append("https://www.douyin.com/video/" + vid)
        if limit and len(urls) >= limit:
            return urls[:limit], {"status": "limited", "count": min(len(urls), limit)}
        if not payload.get("has_more"):
            return urls, {"status": "pagination_exhausted_unverified", "count": len(urls)}
        cursor = payload.get("max_cursor")
    raise ValueError("Pagination cursor repeated; collection is incomplete")


def plan(args, net):
    root = Path(args.root).resolve()
    path = root / "manifest.json"
    data = read(path) if path.exists() else {"schema_version": "1.0", "created_at": now(), "items": {}, "sources": []}
    inputs = list(args.input or [])
    if args.input_file:
        text = Path(args.input_file).read_text(encoding="utf-8-sig")
        inputs += json.loads(text) if args.input_file.lower().endswith(".json") else [s for s in text.splitlines() if s.strip() and not s.startswith("#")]
    if not inputs:
        raise ValueError("No inputs")
    errors = 0
    for raw in inputs:
        spec = raw if isinstance(raw, dict) else {"url": raw}
        try:
            url = reference(spec["url"], spec.get("platform") or args.platform)
            if up.urlsplit(url).hostname in {"b23.tv", "v.douyin.com", "www.iesdouyin.com"}:
                url = net.resolve(url)
            if "space.bilibili.com/" in url or "/user/" in url:
                urls, coverage = enumerate_profile(url, net, args.limit)
                data["sources"].append({"url": url, "at": now(), **coverage})
            else:
                urls = [url]
                data["sources"].append({"url": url, "at": now(), "status": "explicit_video"})
            for value in urls:
                expanded = [value]
                if "bilibili.com/video/" in value:
                    ref = bili.parse_reference(value)
                    query = {"bvid": ref["bvid"]} if ref.get("bvid") else {"aid": ref["aid"]}
                    payload = net.json("https://api.bilibili.com/x/web-interface/view?" + up.urlencode(query))
                    if payload.get("code") != 0:
                        raise ValueError("Bilibili metadata code=" + str(payload.get("code")))
                    view = payload["data"]
                    pages = view.get("pages") or [{"page": 1}]
                    chosen = [ref.get("page", 1)] if "p=" in value or not args.all_parts else [p["page"] for p in pages]
                    expanded = [f"https://www.bilibili.com/video/{view['bvid']}?p={p}" for p in chosen]
                if len(expanded) > 1 and (spec.get("media_path") or spec.get("transcript_path")):
                    raise ValueError("多P本地文件须逐P对应，请分别提供带 ?p= 的输入")
                for expanded_url in expanded:
                    item = item_for(expanded_url)
                    previous = data["items"].setdefault(item["key"], item)
                    for field in ("media_path", "transcript_path"):
                        if spec.get(field):
                            previous[field] = str(Path(spec[field]).resolve())
        except Exception as exc:
            errors += 1
            data["sources"].append({"input": spec.get("url"), "at": now(), "status": "blocked", "error": safe_error(exc)})
        save(path, data)
    print(json.dumps({"items": len(data["items"]), "blocked_sources": errors, "manifest": str(path)}, ensure_ascii=False))
    return 2 if errors else 0


def normalize_transcript(raw, source):
    if "transcripts" in raw:  # Bailian raw result: milliseconds -> seconds.
        segments = [{"start": x["begin_time"] / 1000, "end": x["end_time"] / 1000, "text": x["text"]}
                    for track in raw["transcripts"] for x in track.get("sentences", [])]
        precision = "sentence; words retained in raw provider JSON"
    elif "body" in raw:
        segments = [{"start": x["from"], "end": x["to"], "text": x["content"]} for x in raw["body"]]
        precision = "subtitle segment"
    else:
        segments = [{"start": x.get("start", x.get("start_s")), "end": x.get("end", x.get("end_s")), "text": x["text"]} for x in raw.get("segments", [])]
        precision = raw.get("timestamp_precision", "ASR segment")
    if not segments:
        raise ValueError("Empty transcript; no successful transcript will be recorded")
    for row in segments:
        if not isinstance(row["text"], str) or row["start"] is None or row["end"] is None:
            raise ValueError("Missing text/timestamps")
        row["start"], row["end"] = float(row["start"]), float(row["end"])
        if not (0 <= row["start"] < row["end"] < float("inf")):
            raise ValueError("Invalid timestamps")
    return {"source": source, "timestamp_precision": precision, "segments": segments, "text": "\n".join(x["text"] for x in segments)}


def stamp(seconds):
    value = round(seconds * 1000)
    return f"{value // 3600000:02d}:{value // 60000 % 60:02d}:{value // 1000 % 60:02d},{value % 1000:03d}"


def export_transcript(folder, raw, source):
    value = normalize_transcript(raw, source)
    folder = Path(folder)
    if (folder / "metadata.json").exists():
        duration = read(folder / "metadata.json").get("duration_s")
        if duration and max(x["end"] for x in value["segments"]) > duration + max(2, duration * .01):
            raise ValueError("Transcript exceeds selected video's duration")
    save(folder / "transcript.raw.json", raw)
    save(folder / "transcript.json", value)
    (folder / "transcript.txt").write_text(value["text"] + "\n", encoding="utf-8")
    lines = [f"[{stamp(x['start'])} → {stamp(x['end'])}] {x['text']}" for x in value["segments"]]
    (folder / "transcript.md").write_text(f"# 原始逐字稿\n\n来源：{source}\n\n时间精度：{value['timestamp_precision']}\n\n" + "\n\n".join(lines) + "\n", encoding="utf-8")
    (folder / "transcript.srt").write_text("\n\n".join(f"{i}\n{stamp(x['start'])} --> {stamp(x['end'])}\n{x['text']}" for i, x in enumerate(value["segments"], 1)) + "\n", encoding="utf-8")
    return value


def transcript_complete(folder):
    names = ["transcript.raw.json", "transcript.json", "transcript.txt", "transcript.md", "transcript.srt"]
    if not all((folder / name).is_file() and (folder / name).stat().st_size for name in names):
        return False
    try:
        value = read(folder / "transcript.json")
        normalize_transcript(value, value["source"])
        return True
    except (ValueError, KeyError, TypeError):
        return False


def collect_bili(item, net, folder):
    # Reuse the audited MIT extractor, redirecting transport only. Auth is off.
    class Client(bili.BilibiliClient):
        def request_bytes(self, url, stage, referer=None):
            try:
                payload = net.bytes(url, {"Referer": referer or "https://www.bilibili.com/"})
                if "subtitle" in stage:
                    save(folder / "platform-subtitle.raw.json", json.loads(payload))
                return payload
            except Exception as exc:
                raise bili.ParserError(stage, safe_error(exc)) from exc

        def resolve_redirect(self, url):
            return net.resolve(url)

    base_client = bili.BilibiliClient
    bili.BilibiliClient = Client
    args = argparse.Namespace(video=item["url"], page=None, subtitle_language=None,
                              include_danmaku=False, danmaku_limit=0, use_env_cookie=False, retries=1)
    try:
        raw = asyncio.run(bili.extract(args))
    finally:
        bili.BilibiliClient = base_client
    save(folder / "platform.raw.json", raw)
    m = raw["metadata"]
    item["id"] = m["bvid"]
    return {"platform": "bilibili", "id": m["bvid"], "aid": m["aid"], "cid": raw["selection"]["cid"],
            "page": raw["selection"]["page"], "title": m["title"], "author": m["uploader"],
            "description": m.get("description", ""), "tags": m.get("tags", []),
            "published_at": m["published_at"], "duration_s": next((p["duration_seconds"] for p in m["pages"] if p["cid"] == raw["selection"]["cid"]), None),
            "url": raw["source"]["canonical_url"], "collected_at": now(), "statistics": m["stats"],
            "statistics_scope": "whole_video_all_parts", "warnings": raw["diagnostics"]["warnings"]}, raw["content"]


def collect_dy(item, net, folder):
    raw = dy_json(net, "https://www.douyin.com/aweme/v1/web/aweme/detail/?" + up.urlencode({"aweme_id": item["id"], "aid": 6383})).get("aweme_detail")
    if not raw or str(raw.get("aweme_id")) != item["id"]:
        raise ValueError("Unavailable video or mismatched ID")
    if not raw.get("video", {}).get("play_addr"):
        raise ValueError("Not a supported public video work")
    save(folder / "platform.raw.json", raw)
    s, author = raw.get("statistics", {}), raw.get("author", {})
    stats = {k: s.get(v) for k, v in {"like": "digg_count", "favorite": "collect_count", "reply": "comment_count", "share": "share_count"}.items()}
    stats.update(view=None, coin=None, danmaku=None)  # Public zero placeholders are not verified play counts.
    published = raw.get("create_time")
    return {"platform": "douyin", "id": item["id"], "title": raw.get("desc"),
            "author": {"name": author.get("nickname"), "id": author.get("unique_id"), "sec_uid": author.get("sec_uid")},
            "published_at": dt.datetime.fromtimestamp(published, dt.timezone.utc).isoformat() if published else None,
            "duration_s": raw.get("video", {}).get("duration", 0) / 1000,
            "url": item["url"], "collected_at": now(), "statistics": stats,
            "warnings": ["作品发布文案不是字幕；music.play_url 可能只是背景音乐；本适配器没有稳定的抖音软字幕接口"]}, {"segments": []}


def interaction_rows(payload, platform, parent=None):
    rows = []
    for obj in payload or []:
        key = str(obj.get("rpid") if platform == "bilibili" else obj.get("cid"))
        rows.append({"id": key, "parent_id": parent, "text": obj.get("content", {}).get("message", "") if platform == "bilibili" else obj.get("text", ""),
                     "like_count": obj.get("like") if platform == "bilibili" else obj.get("digg_count"),
                     "created_unix": obj.get("ctime") if platform == "bilibili" else obj.get("create_time"),
                     "reply_count": obj.get("rcount") if platform == "bilibili" else obj.get("reply_comment_total")})
        rows.extend(interaction_rows(obj.get("replies", []), platform, key))
    return rows


def interactions(item, meta, net, folder, pages, replies, comment_limit=10, reply_limit=5):
    if item['platform'] == 'bilibili':
        from bili_interactions import collect
        return collect(net, meta, folder, pages=1 if pages is None else pages,
                       limit=comment_limit, reply_limit=reply_limit if replies else 0)
    pages = 3 if pages is None else pages
    # Bounded hot-comment sample. Never claim these are all comments/replies.
    status = {"collected_at": now(), "comments": {"status": "disabled"}, "danmaku": {"status": "unsupported"}}
    if pages:
        rows, seen = [], set()
        comment_status = {"status": "sample", "order": "hot", "page_limit": pages, "replies": "embedded_preview", "complete": False}
        try:
            for page in range(1, pages + 1):
                data = dy_json(net, "https://www.douyin.com/aweme/v1/web/comment/list/?" + up.urlencode({"aid": 6383, "aweme_id": item["id"], "cursor": (page - 1) * 20, "count": 20}))
                if "comments" not in data:
                    raise ValueError("No comments field")
                objects = data["comments"] or []
                if not objects:
                    comment_status["empty_page_observed"] = True
                    break
                for row in interaction_rows(objects, item["platform"]):
                    if row["id"] not in seen:
                        seen.add(row["id"])
                        rows.append(row)
        except Exception as exc:
            comment_status.update(status="partial" if rows else "blocked", error=safe_error(exc))
        save(folder / "comments.json", rows)
        write_csv(folder / "comments.csv", rows, ["id", "parent_id", "text", "like_count", "created_unix", "reply_count"])
        status["comments"] = {**comment_status, "count": len(rows)}
    save(folder / "interactions.status.json", status)
    return status


def write_csv(path, rows, fields):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            # Preserve exact content in JSON; prevent spreadsheet formula evaluation.
            writer.writerow({k: "'" + str(v) if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v for k, v in row.items()})


def prepare_audio(item, meta, folder, net, ffmpeg, ffprobe):
    dest = folder / "audio.wav"
    remote = None
    if item.get("media_path"):
        source = Path(item["media_path"])
        if not source.is_file():
            raise ValueError("Local media does not exist")
        input_args = ["-i", str(source)]
    elif item["platform"] == "bilibili":
        import yt_dlp
        # No /best fallback: reject progressive video when audio-only is unavailable.
        options = {**ydl_options(net), "format": "bestaudio[ext=m4a]/bestaudio", "noplaylist": True,
                   "outtmpl": str(folder / "audio.source.%(ext)s"), "continuedl": True,
                   "ffmpeg_location": str(Path(ffmpeg).parent)}
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(item["url"], download=True)
            source = Path(ydl.prepare_filename(info))
        input_args = ["-i", str(source)]
    else:
        raw = read(folder / "platform.raw.json")
        urls = raw.get("video", {}).get("play_addr", {}).get("url_list") or []
        if not urls:
            raise ValueError("No video audio source")
        # Douyin frequently has muxed A/V only. Pipe it through FFmpeg, save WAV
        # only. This can still transfer video bytes; it is not audio-only bandwidth.
        url = next((u for u in urls if u.startswith("https://")), None)
        if not url:
            raise ValueError("No HTTPS media source")
        remote = url
        input_args = ["-i", "pipe:0"]
        meta["media_transfer"] = "muxed_stream_audio_extraction; may transfer video bytes"
    temp = dest.with_suffix(".part.wav")
    env = os.environ.copy()
    if net.mode == "direct":
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            env.pop(name, None)
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *input_args,
               "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(temp)]
    if remote:
        with tempfile.TemporaryFile(dir=folder) as error_log:
            proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=error_log, env=env)
            try:
                head = {"User-Agent": bili.USER_AGENT, "Referer": "https://www.douyin.com/"}
                with net.opener.open(ur.Request(remote, headers=head), timeout=30) as response:
                    net.events.append({"host": up.urlsplit(response.url).hostname, "http": response.status})
                    while chunk := response.read(1024 * 1024):
                        proc.stdin.write(chunk)
                proc.stdin.close()
                proc.wait(timeout=300)
            except BaseException:
                proc.kill()
                proc.wait()
                raise
            error_log.seek(0)
            if proc.returncode:
                raise RuntimeError("FFmpeg stream extraction failed: " + safe_error(error_log.read().decode("utf-8", "replace")))
    else:
        proc = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=7200)
        if proc.returncode:
            raise RuntimeError("FFmpeg audio extraction failed: " + safe_error(proc.stderr.decode("utf-8", "replace")))
    proc = subprocess.run([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(temp)], capture_output=True, check=True, timeout=60)
    probe = json.loads(proc.stdout)
    duration = float(probe["format"]["duration"])
    if not any(s.get("codec_type") == "audio" for s in probe["streams"]):
        raise ValueError("No audio stream")
    if duration <= 0 or (meta.get("duration_s") and abs(duration - meta["duration_s"]) > max(3, meta["duration_s"] * .01)):
        raise ValueError("Audio duration mismatch")
    temp.replace(dest)
    item["audio"] = {"path": str(dest), "sha256": digest(dest), "duration_s": duration}
    return dest


def collection(args, net):
    root = Path(args.root).resolve()
    manifest = read(root / "manifest.json")
    total, failed = len(manifest["items"]), 0
    for index, item in enumerate(manifest["items"].values(), 1):
        folder = root / "videos" / item["key"]
        folder.mkdir(parents=True, exist_ok=True)
        if item.get("status") == "transcribing":
            item["status"] = "interrupted_local"
        try:
            print(f"[{index}/{total}] {item['key']}", file=sys.stderr, flush=True)
            if not args.refresh and (folder / "metadata.json").exists():
                meta, content = read(folder / "metadata.json"), {"segments": []}
            else:
                meta, content = (collect_bili if item["platform"] == "bilibili" else collect_dy)(item, net, folder)
                save(folder / "metadata.json", meta)
            if item.get("transcript_path") and not transcript_complete(folder):
                export_transcript(folder, read(item["transcript_path"]), "imported_existing_result")
            elif content.get("segments") and not transcript_complete(folder):
                raw_subtitle = folder / "platform-subtitle.raw.json"
                export_transcript(folder, read(raw_subtitle) if raw_subtitle.exists() else content, content.get("source_type", "platform_subtitle"))
            elif (folder / "transcript.raw.json").exists() and not transcript_complete(folder):
                export_transcript(folder, read(folder / "transcript.raw.json"), "recovered_raw_result")
            if args.interactions and (args.refresh or not (folder / "interactions.status.json").exists()):
                interactions(item, meta, net, folder, args.comment_pages, args.reply_pages,
                             getattr(args, 'comment_limit', 10), getattr(args, 'reply_limit', 5))
            if transcript_complete(folder):
                normalize_transcript(read(folder / "transcript.json"), "cached")
                item["status"] = "complete"
            elif args.audio:
                audio = item.get("audio", {})
                existing = Path(audio.get("path", folder / "audio.wav"))
                if not (existing.is_file() and audio.get("sha256") == digest(existing)):
                    prepare_audio(item, meta, folder, net, args.ffmpeg, args.ffprobe)
                    save(folder / "metadata.json", meta)
                item["status"] = "awaiting_local_asr"
            else:
                item["status"] = "metadata_only"
            item.pop("error", None)
        except Exception as exc:
            failed += 1
            item.update(status="failed", error=safe_error(exc))
        item["updated_at"] = now()
        save(root / "manifest.json", manifest)
        overview(root, manifest)
    save(root / "network.json", {"requested_mode": net.mode, "events": net.events,
         "actual_route": "unverified", "note": "禁用显式代理不证明绕过TUN；以连接链路观测为准。FFmpeg单独进程也需验证。"})
    print(json.dumps({"items": total, "failed": failed, "root": str(root)}, ensure_ascii=False))
    return 2 if failed else 0


def overview(root, manifest):
    rows = []
    for item in manifest["items"].values():
        path = root / "videos" / item["key"] / "metadata.json"
        meta = read(path) if path.exists() else {}
        rows.append({"key": item["key"], "platform": item["platform"], "title": meta.get("title"),
                     "published_at": meta.get("published_at"), "duration_s": meta.get("duration_s"),
                     "status": item["status"], "url": item["url"], **meta.get("statistics", {})})
    write_csv(root / "overview.csv", rows, ["key", "platform", "title", "published_at", "duration_s", "status", "url", "view", "like", "favorite", "reply", "share", "coin", "danmaku"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "collect", "status", "import-transcript"])
    parser.add_argument("--root", required=True)
    parser.add_argument("--input", action="append")
    parser.add_argument("--input-file")
    parser.add_argument("--platform", choices=["bilibili", "douyin"])
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--all-parts", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--network", choices=["direct", "system"], default="direct")
    parser.add_argument("--audio", action="store_true")
    parser.add_argument("--interactions", action="store_true")
    parser.add_argument("--comment-pages", type=int, help="Bounded candidate pages: Bilibili defaults to 1; Douyin to 3")
    parser.add_argument("--reply-pages", type=int, default=1, help="Bilibili: 0 disables replies; positive values use one sample page")
    parser.add_argument("--comment-limit", type=int, default=10, help="Bilibili root comment sample cap, not a global rank")
    parser.add_argument("--reply-limit", type=int, default=5, help="Bilibili replies per selected root, 0-20")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--ffmpeg", default=shutil.which("ffmpeg"))
    parser.add_argument("--ffprobe", default=shutil.which("ffprobe"))
    parser.add_argument("--key")
    parser.add_argument("--file")
    parser.add_argument("--source", default="imported")
    args = parser.parse_args()
    if min(args.limit, args.comment_pages if args.comment_pages is not None else 0,
           args.reply_pages, args.comment_limit, args.reply_limit) < 0:
        parser.error("Limits must be nonnegative")
    if args.reply_limit > 20:
        parser.error("Reply sample limit must be at most 20")
    if args.action == "collect" and args.audio and not (args.ffmpeg and args.ffprobe):
        parser.error("Audio mode requires --ffmpeg and --ffprobe")
    try:
        net = Network(args.network)
        if args.action == "plan":
            with writer_lock(args.root):
                return plan(args, net)
        if args.action == "collect":
            with writer_lock(args.root):
                return collection(args, net)
        root = Path(args.root).resolve()
        data = read(root / "manifest.json")
        if args.action == "import-transcript":
            if not args.key or not args.file:
                parser.error("Import requires --key and --file")
            with writer_lock(root):
                data = read(root / "manifest.json")
                item = data["items"][args.key]
                export_transcript(root / "videos" / args.key, read(args.file), args.source)
                item.update(status="complete", updated_at=now())
                item.pop("error", None)
                save(root / "manifest.json", data)
                overview(root, data)
        print(json.dumps({"sources": data["sources"], "items": [{"key": x["key"], "status": x["status"], "error": x.get("error"),
              "interactions": read(root / "videos" / x["key"] / "interactions.status.json")
              if (root / "videos" / x["key"] / "interactions.status.json").exists() else None}
              for x in data["items"].values()]}, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": safe_error(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
