"""Module 2: Viral Video Harvester & Empirical Viral Scorer.

Ingests reference viral videos from:
1. Local directories of downloaded TikTok / Douyin `.mp4` videos (e.g., `downloads`)
2. Specific `.mp4` file paths passed via CLI
3. Optional companion metadata `.json` files (views, likes, saves/collects, shares)

Scores and ranks videos using empirical metrics from `short-video-kit` (16,242 TikTok Shop videos):
- Duration sweet spot (30-44s optimal CTR & conversion band)
- Vertical 9:16 framing & HD quality
- Caption / Hashtag signals (specific problem naming, 3-5 focused hashtags)
- Engagement metrics (when metadata is available)
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import List, Optional

from vforge.core import paths as _paths


@dataclass
class ViralVideoCandidate:
    file_path: str
    video_id: str
    platform: str
    author: str
    title: str
    hashtags: List[str]
    duration_sec: float
    width: int
    height: int
    fps: float
    has_audio: bool
    play_count: int = 0
    digg_count: int = 0
    collect_count: int = 0
    share_count: int = 0
    comment_count: int = 0
    viral_score: float = 0.0
    score_breakdown: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def probe_video_stream(video_path: Path) -> dict:
    """Use ffprobe to inspect duration, resolution, fps, and audio presence."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
        "-of", "json",
        str(video_path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=15)
        data = json.loads(res.stdout)
    except Exception:
        return {"duration": 0.0, "width": 0, "height": 0, "fps": 30.0, "has_audio": False}

    duration = float(data.get("format", {}).get("duration", 0.0) or 0.0)
    width, height, fps = 0, 0, 30.0
    has_audio = False

    for s in data.get("streams", []):
        ctype = s.get("codec_type")
        if ctype == "video" and width == 0:
            width = int(s.get("width", 0) or 0)
            height = int(s.get("height", 0) or 0)
            r_rate = s.get("r_frame_rate", "30/1")
            if "/" in str(r_rate):
                num, den = str(r_rate).split("/", 1)
                fps = round(float(num) / max(float(den), 1.0), 2)
            else:
                fps = float(r_rate or 30.0)
        elif ctype == "audio":
            has_audio = True

    return {
        "duration": round(duration, 2),
        "width": width,
        "height": height,
        "fps": fps,
        "has_audio": has_audio,
    }


def parse_filename_metadata(video_path: Path) -> dict:
    """Parse [author] Title #hashtags_videoid.mp4 convention from download_tiktok.py."""
    stem = video_path.stem
    author = "creator"
    video_id = ""
    title = stem

    # Match [author] prefix
    m_author = re.match(r"^\[([^\]]+)\]\s*(.*)$", stem)
    if m_author:
        author = m_author.group(1).strip()
        title = m_author.group(2).strip()

    # Match trailing _7697943205966351632 video ID
    m_id = re.search(r"_(\d{15,22})$", title)
    if m_id:
        video_id = m_id.group(1)
        title = title[: m_id.start()].strip()
    else:
        video_id = re.sub(r"\W+", "_", stem)[:32]

    hashtags = re.findall(r"#[\w\u00C0-\u024F\u1E00-\u1EFF\u4e00-\u9fff]+", title)
    platform = "douyin" if re.search(r"[\u4e00-\u9fff]", title) else "tiktok"

    return {
        "author": author,
        "video_id": video_id,
        "title": title,
        "hashtags": hashtags,
        "platform": platform,
    }


def score_candidate(c: ViralVideoCandidate) -> None:
    """Compute an empirical Viral Fit Score (0-100) based on TikTok Shop dataset rules."""
    breakdown = {}

    # 1. Duration Sweet Spot (Max 35 pts) - Peak CTR & GMV is 30-44s (niche-winning-patterns.md)
    d = c.duration_sec
    if 30.0 <= d <= 45.0:
        dur_score = 35.0
        dur_note = "Sweet spot vàng (30-45s: Đỉnh CTR 3.37% & Tỷ lệ ra đơn 26.6%)"
    elif 24.0 <= d < 30.0 or 45.0 < d <= 60.0:
        dur_score = 27.0
        dur_note = "Khá tốt (24-30s hoặc 45-60s)"
    elif 15.0 <= d < 24.0:
        dur_score = 18.0
        dur_note = "Hơi ngắn (<24s thường đạt CTR thấp hơn trên TikTok Shop)"
    elif d > 60.0:
        dur_score = 20.0
        dur_note = "Video dài (>60s)"
    else:
        dur_score = 10.0
        dur_note = "Quá ngắn (<15s)"
    breakdown["duration_score"] = dur_score
    breakdown["duration_note"] = dur_note

    # 2. Aspect Ratio & Technical Quality (Max 25 pts)
    tech_score = 0.0
    if c.height > c.width and c.width >= 540:
        tech_score += 15.0  # Vertical 9:16 HD
    elif c.height > c.width:
        tech_score += 10.0
    if c.has_audio:
        tech_score += 10.0  # 88% of TikTok users require sound in hook
    breakdown["technical_score"] = tech_score

    # 3. Caption & Hashtag Signals (Max 20 pts)
    cap_score = 10.0
    if 2 <= len(c.hashtags) <= 6:
        cap_score += 5.0  # Winning videos average ~3.1 specific hashtags
    if len(c.title) >= 25:
        cap_score += 5.0
    breakdown["caption_score"] = cap_score

    # 4. Engagement Score (Max 20 pts)
    if c.play_count > 0:
        er = (c.digg_count + c.collect_count * 2 + c.share_count * 2 + c.comment_count) / max(c.play_count, 1)
        eng_score = min(20.0, round(er * 250, 1))
    else:
        # Local downloaded viral video default baseline
        eng_score = 15.0
    breakdown["engagement_score"] = eng_score

    c.viral_score = round(dur_score + tech_score + cap_score + eng_score, 1)
    c.score_breakdown = breakdown


def harvest_local_videos(
    video_paths: List[Path],
    top_k: int = 5,
) -> List[ViralVideoCandidate]:
    """Scan, probe, score, and rank local viral `.mp4` videos."""
    candidates: List[ViralVideoCandidate] = []
    seen_paths = set()

    for p in video_paths:
        p_resolved = p.resolve()
        if not p_resolved.exists() or p_resolved in seen_paths:
            continue
        if p_resolved.suffix.lower() not in (".mp4", ".mov", ".mkv"):
            continue
        seen_paths.add(p_resolved)

        meta = parse_filename_metadata(p_resolved)
        stream = probe_video_stream(p_resolved)
        if stream["duration"] <= 1.0:
            continue

        # Check optional companion json metadata
        json_meta_path = p_resolved.with_suffix(".json")
        play_count = digg_count = collect_count = share_count = comment_count = 0
        if json_meta_path.exists():
            try:
                jdata = json.loads(json_meta_path.read_text(encoding="utf-8"))
                play_count = int(jdata.get("play_count", 0) or 0)
                digg_count = int(jdata.get("digg_count", 0) or 0)
                collect_count = int(jdata.get("collect_count", 0) or 0)
                share_count = int(jdata.get("share_count", 0) or 0)
                comment_count = int(jdata.get("comment_count", 0) or 0)
            except Exception:
                pass

        cand = ViralVideoCandidate(
            file_path=str(p_resolved),
            video_id=meta["video_id"],
            platform=meta["platform"],
            author=meta["author"],
            title=meta["title"],
            hashtags=meta["hashtags"],
            duration_sec=stream["duration"],
            width=stream["width"],
            height=stream["height"],
            fps=stream["fps"],
            has_audio=stream["has_audio"],
            play_count=play_count,
            digg_count=digg_count,
            collect_count=collect_count,
            share_count=share_count,
            comment_count=comment_count,
        )
        score_candidate(cand)
        candidates.append(cand)

    candidates.sort(key=lambda x: (-x.viral_score, -x.duration_sec))
    return candidates[:top_k]


def download_urls_via_ytdlp(urls: List[str], save_dir: Path) -> List[Path]:
    """Download video URLs (TikTok via TikWM API, Facebook Reels / Shorts / Reels via yt-dlp)."""
    save_dir.mkdir(parents=True, exist_ok=True)
    downloaded_files: List[Path] = []

    for url in urls:
        url = url.strip()
        if not url:
            continue
        print(f"   🌐 Đang tải video từ link: {url} ...")

        # 1. If TikTok URL, try download_tiktok.py (TikWM API) first
        if "tiktok.com" in url.lower():
            try:
                from vforge.research import tiktok as dt
                res = dt.fetch_single_video(url)
                if res.get("code") == 0 and res.get("data"):
                    d = res["data"]
                    vid_id = d.get("video_id") or d.get("id") or "tiktok"
                    dt.save_video_item(d, save_dir, 1, 1)
                    matches = list(save_dir.glob(f"*_{vid_id}.mp4"))
                    if matches:
                        mp4_path = matches[0]
                        downloaded_files.append(mp4_path)
                        meta_json = mp4_path.with_suffix(".json")
                        meta_json.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
                        continue
            except Exception as e:
                print(f"   ⚠️ TikWM fallback sang yt-dlp: {e}")

        # 2. Otherwise use yt-dlp (Facebook Reels, Shorts, Instagram Reels, etc.)
        try:
            import yt_dlp
        except ImportError:
            print("   ⚠️ Chưa cài yt-dlp trong môi trường Python hiện tại.")
            continue

        ydl_opts = {
            "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "merge_output_format": "mp4",
            "outtmpl": str(save_dir / "[%(uploader,creator|Creator)s] %(title).70s_%(id)s.%(ext)s"),
            "quiet": True,
            "no_warnings": True,
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                filename = ydl.prepare_filename(info)
                mp4_path = Path(filename).with_suffix(".mp4")
                if not mp4_path.exists():
                    vid_id = info.get("id", "")
                    matches = list(save_dir.glob(f"*_{vid_id}.mp4"))
                    if matches:
                        mp4_path = matches[0]

                if mp4_path.exists():
                    downloaded_files.append(mp4_path)
                    title_str = info.get("title") or ""
                    play_count = int(info.get("view_count") or 0)
                    digg_count = int(info.get("like_count") or 0)
                    if play_count == 0:
                        m_view = re.search(r"([\d.]+)\s*([MKmk])\s*views", title_str)
                        if m_view:
                            val = float(m_view.group(1))
                            mult = 1_000_000 if m_view.group(2).upper() == "M" else 1_000
                            play_count = int(val * mult)
                    if digg_count == 0:
                        m_like = re.search(r"([\d.]+)\s*([MKmk])\s*reactions", title_str)
                        if m_like:
                            val = float(m_like.group(1))
                            mult = 1_000_000 if m_like.group(2).upper() == "M" else 1_000
                            digg_count = int(val * mult)

                    meta_json = mp4_path.with_suffix(".json")
                    meta_payload = {
                        "url": url,
                        "webpage_url": info.get("webpage_url", url),
                        "video_id": info.get("id", ""),
                        "uploader": info.get("uploader") or info.get("creator") or "Creator",
                        "title": title_str,
                        "description": info.get("description", ""),
                        "duration": info.get("duration", 0),
                        "play_count": play_count,
                        "digg_count": digg_count,
                        "comment_count": int(info.get("comment_count") or 0),
                        "extractor": info.get("extractor_key", ""),
                    }
                    meta_json.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2), encoding="utf-8")
                    print(f"   ✅ Đã tải xong: {mp4_path.name} (Views: {play_count:,} | Reactions: {digg_count:,})")
        except Exception as e:
            print(f"   ❌ Lỗi khi tải URL {url}: {e}")

    return downloaded_files


def collect_videos_from_inputs(
    video_files: Optional[List[str]] = None,
    video_dir: Optional[str] = None,
    urls: Optional[List[str]] = None,
    download_dir: Optional[Path] = None,
    top_k: int = 5,
) -> List[ViralVideoCandidate]:
    """Gather `.mp4` files from URLs, explicit paths, and/or a folder and rank top_k."""
    paths: List[Path] = []
    if urls:
        dl_dir = download_dir or (_paths.data_root() / "downloads")
        dl_paths = download_urls_via_ytdlp(urls, dl_dir)
        paths.extend(dl_paths)

    if video_files:
        for vf in video_files:
            p = Path(vf)
            if p.is_file():
                paths.append(p)
            elif p.is_dir():
                paths.extend(sorted(p.glob("*.mp4")))

    if video_dir:
        d = Path(video_dir)
        if d.is_dir():
            paths.extend(sorted(d.glob("*.mp4")))

    return harvest_local_videos(paths, top_k=top_k)


def save_harvest_report(candidates: List[ViralVideoCandidate], out_dir: Path) -> Path:
    """Save the ranked viral video candidates report."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "02_viral_candidates.json"
    md_path = out_dir / "02_viral_candidates.md"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump([c.to_dict() for c in candidates], f, ensure_ascii=False, indent=2)

    lines = [
        "# 02. Danh sách Video Viral Mẫu Đã Thu Thập & Chấm Điểm",
        "",
    ]
    if not candidates:
        lines.append(
            "> Chưa có file video `.mp4` mẫu nào được truyền vào. Hệ thống sẽ sử dụng **Kho Mô-típ Viral Thực Nghiệm (16,242 video TikTok Shop & Douyin)** để sinh kịch bản và Prompt AI."
        )
    else:
        lines.extend([
            f"Đã quét và chọn ra **{len(candidates)} video mẫu** có cấu trúc phù hợp nhất để giải phẫu:",
            "",
            "| Hạng | Điểm Viral | Thời lượng | Kênh | Tiêu đề & Hashtags | Đánh giá Thời lượng |",
            "|---|---|---|---|---|---|",
        ])
        for idx, c in enumerate(candidates, 1):
            note = c.score_breakdown.get("duration_note", "")
            lines.append(
                f"| #{idx} | **{c.viral_score}/100** | `{c.duration_sec:.1f}s` ({c.width}x{c.height}) | `@{c.author}` | {c.title[:65]} | {note} |"
            )

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    return md_path
