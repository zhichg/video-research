"""Offline, single-model batch ASR with resumable bounded-memory windows."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import wave

from research import digest, export_transcript, now, overview, read, safe_error, save


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--engine", choices=["sensevoice", "faster-whisper"], default="sensevoice")
    parser.add_argument("--model", required=True, help="Existing local model directory; never auto-download")
    parser.add_argument("--vad-model", help="Existing local FSMN VAD directory for SenseVoice")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--language", default="auto")
    parser.add_argument("--key", action="append", help="Optional subset of manifest keys")
    args = parser.parse_args()
    if args.threads < 1:
        parser.error("--threads must be positive")
    root = Path(args.root).resolve()
    model_dir = Path(args.model).resolve()
    if not model_dir.is_dir():
        parser.error("Local model is absent")
    if args.engine == "sensevoice" and (not args.vad_model or not Path(args.vad_model).is_dir()):
        parser.error("SenseVoice requires an existing local --vad-model")
    # Child-process environment only. Offline paths prevent downloads into C:.
    for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        os.environ[key] = "1"
    cache = root / ".runtime"
    cache.mkdir(parents=True, exist_ok=True)
    for key in ("HF_HOME", "MODELSCOPE_CACHE", "TORCH_HOME", "TEMP", "TMP"):
        os.environ[key] = str(cache)
    lock = root / ".writer.lock"
    token = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.write(token, str(os.getpid()).encode())
    os.close(token)
    jobs = []
    try:
        manifest = read(root / "manifest.json")
        jobs = [x for x in manifest["items"].values() if x.get("audio") and x.get("status") != "complete" and (not args.key or x["key"] in args.key)]
        if not jobs:
            print(json.dumps({"jobs": 0, "note": "No pending local ASR"}))
            return 0
        import numpy as np
        if args.engine == "sensevoice":
            import torch
            from funasr import AutoModel
            torch.set_num_threads(args.threads)
            model = AutoModel(model=str(model_dir), device=args.device, disable_update=True, disable_pbar=True, ncpu=args.threads)
            vad = AutoModel(model=str(Path(args.vad_model).resolve()), device="cpu", disable_update=True, disable_pbar=True, max_single_segment_time=20000)
        else:
            from faster_whisper import WhisperModel
            model = WhisperModel(str(model_dir), device=args.device, compute_type="int8" if args.device == "cpu" else "float16", cpu_threads=args.threads, local_files_only=True)
        signature = hashlib.sha256(json.dumps({k: v for k, v in vars(args).items() if k not in {"root", "key"}}, sort_keys=True).encode()).hexdigest()
        failed = 0
        for index, item in enumerate(jobs, 1):
            folder = root / "videos" / item["key"]
            try:
                audio = Path(item["audio"]["path"])
                if digest(audio) != item["audio"]["sha256"]:
                    raise ValueError("Audio checksum changed; recollect before ASR")
                print(f"[{index}/{len(jobs)}] {item['key']} {args.engine}/{args.device}", flush=True)
                item.update(status="transcribing", updated_at=now())
                save(root / "manifest.json", manifest)
                checkpoint_path = folder / "local.progress.json"
                checkpoint = read(checkpoint_path) if checkpoint_path.exists() else {}
                if checkpoint.get("audio_sha256") != item["audio"]["sha256"] or checkpoint.get("config_sha256") != signature:
                    checkpoint = {"audio_sha256": item["audio"]["sha256"], "config_sha256": signature, "next_frame": 0, "segments": [], "raw_spans": []}
                with wave.open(str(audio), "rb") as stream:
                    if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) != (16000, 1, 2):
                        raise ValueError("Expected PCM16 mono 16kHz WAV")
                    rate, frames = 16000, stream.getnframes()
                    cursor = checkpoint["next_frame"]
                    while cursor < frames:
                        stream.setpos(cursor)
                        data = np.frombuffer(stream.readframes(rate * 120), dtype="<i2").astype("float32") / 32768.0
                        if not len(data):
                            raise ValueError("Unexpected empty WAV block")
                        base = cursor / rate
                        if args.engine == "sensevoice":
                            spans = vad.generate(input=data, cache={}, fs=rate, disable_pbar=True)[0].get("value", [])
                            for start_ms, end_ms in spans:
                                # Maximum 20s per recognition; window memory is bounded.
                                for start in range(int(start_ms), int(end_ms), 20000):
                                    end = min(start + 20000, int(end_ms), len(data) * 1000 / rate)
                                    chunk = data[int(start * rate / 1000):int(end * rate / 1000)]
                                    if not len(chunk):
                                        continue
                                    if len(chunk) < rate:
                                        chunk = np.pad(chunk, (0, rate - len(chunk)))
                                    raw_text = model.generate(input=chunk, cache={}, language=args.language, use_itn=False, batch_size_s=20, fs=rate, disable_pbar=True)[0]["text"]
                                    text = re.sub(r"<\|[^|]*\|>", "", raw_text)
                                    checkpoint["raw_spans"].append({"start": base + start / 1000, "end": base + end / 1000, "raw_text": raw_text})
                                    if text.strip():
                                        checkpoint["segments"].append({"start": base + start / 1000, "end": base + end / 1000, "text": text})
                        else:
                            generated, info = model.transcribe(data, language=None if args.language == "auto" else args.language, vad_filter=True, word_timestamps=True)
                            for row in generated:
                                if row.text.strip():
                                    checkpoint["segments"].append({"start": base + row.start, "end": base + row.end, "text": row.text})
                                    checkpoint["raw_spans"].append({"start": base + row.start, "end": base + row.end, "text": row.text, "words": [{"start": base + w.start, "end": base + w.end, "word": w.word, "probability": w.probability} for w in row.words or []]})
                        cursor += len(data)
                        checkpoint["next_frame"] = cursor
                        save(checkpoint_path, checkpoint)
                        print(f"  {min(cursor, frames) / rate:.1f}/{frames / rate:.1f}s", flush=True)
                raw = {"engine": args.engine, "device": args.device, "model": str(model_dir), "audio_sha256": item["audio"]["sha256"],
                       "timestamp_precision": "VAD speech span, approximate; not word aligned" if args.engine == "sensevoice" else "ASR segment; predicted word times in raw_spans",
                       "segments": checkpoint["segments"], "raw_spans": checkpoint["raw_spans"]}
                export_transcript(folder, raw, "local_" + args.engine)
                item.update(status="complete", updated_at=now())
                item.pop("error", None)
            except Exception as exc:
                failed += 1
                item.update(status="local_asr_failed", cloud_fallback_eligible=True, error=safe_error(exc), updated_at=now())
            save(root / "manifest.json", manifest)
            overview(root, manifest)
        print(json.dumps({"jobs": len(jobs), "failed": failed, "cloud_calls": 0}))
        return 2 if failed else 0
    except Exception as exc:
        for item in jobs:
            if item.get("status") != "complete":
                item.update(status="local_asr_failed", cloud_fallback_eligible=True, error=safe_error(exc), updated_at=now())
        if jobs:
            save(root / "manifest.json", manifest)
            overview(root, manifest)
        print(json.dumps({"ok": False, "error": safe_error(exc), "cloud_calls": 0}), file=sys.stderr)
        return 2
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
