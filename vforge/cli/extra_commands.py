"""Parsers and handlers of the commands added in 2.3.0 (kept out of main.py so that file stays readable)."""
from __future__ import annotations

import argparse

from vforge.cli.commands.autonomy_cmd import cmd_autonomy
from vforge.cli.commands.checklist import cmd_checklist
from vforge.cli.commands.collect import cmd_flow_collect, cmd_images_clear, cmd_sync
from vforge.cli.commands.compose import cmd_compose
from vforge.cli.commands.preflight import cmd_preflight
from vforge.cli.commands.timing_cmd import cmd_time

HANDLERS = {
    "preflight": cmd_preflight, "flow-collect": cmd_flow_collect, "images-clear": cmd_images_clear, "autonomy": cmd_autonomy,
    "compose": cmd_compose, "checklist": cmd_checklist, "time": cmd_time, "sync": cmd_sync,
}


def register(sub) -> None:
    p = sub.add_parser("preflight", help="Check EVERYTHING before spending credits: plan, ElevenLabs key + voice (real call), Flow session, disabled accounts, ffmpeg, short-video-kit")
    p.add_argument("slug", nargs="?", default="", help="Video project to check the plan of (omit for a workspace-level check)")
    p.add_argument("--voice-gender", choices=["male", "female"], default=None, help="Required voice gender (default: config voice_gender; empty = no requirement)")
    p.add_argument("--account", type=int, default=None, help="Check only this Flow account (default: every usable account)")
    p.add_argument("--offline", action="store_true", help="Do not call any external service (ElevenLabs, Flow)")
    p.add_argument("--skip-voice", action="store_true", help="Skip the ElevenLabs checks")
    p.add_argument("--skip-flow", action="store_true", help="Skip the Google Flow checks")
    p.add_argument("--skip-flow-session", action="store_true", help="List Flow accounts but do not open Chrome to test the session")
    p.add_argument("--need-kit", action="store_true", help="Fail (instead of warn) when short-video-kit is missing")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("flow-collect", help="Download clips ALREADY rendered on Google Flow for scenes that have none (after a timeout); submits nothing, costs no credit")
    p.add_argument("slug", type=str)
    p.add_argument("--scenes", type=str, default="", help="Scene numbers to look for (default: every scene without a clip)")
    p.add_argument("--all", action="store_true", help="Also replace scenes that already have a clip")
    p.add_argument("--account", type=int, default=None, help="Flow account whose project to read (default: default account)")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("images-clear", help="Delete the AI images of scenes everywhere (DB, storage, PNG cache, project folder) so gen/retry cannot restore the old picture")
    p.add_argument("slug", type=str)
    p.add_argument("--scenes", type=str, default="", help="Scene numbers, e.g. 1,3")
    p.add_argument("--all", action="store_true", help="Every scene of the video")
    p.add_argument("--include-clips", action="store_true", help="Also delete the scenes' video clips")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("autonomy", help="Show what the person pre-approved in <workspace>/autonomy.json (read-only: only the person writes that file)")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("compose", help="Finish a master: 3-panel cover with big text, subtitles, music under the voice, loudness; text kept off the printed graphic")
    p.add_argument("slug", type=str)
    p.add_argument("--source", type=str, default="", help="Video to finish (default: 04_edit/merged_master_1080p.mp4 or merged_master.mp4)")
    p.add_argument("--cover", action="store_true", help="Make cover.jpg from 3 scene pictures")
    p.add_argument("--cover-text", type=str, default="", help="Big text on the cover")
    p.add_argument("--cover-scenes", type=str, default="", help="Three scene numbers for the cover (default: first, middle, last)")
    p.add_argument("--cover-layout", choices=["columns", "rows"], default="columns")
    p.add_argument("--subtitles", action="store_true", help="Subtitles from the plan's voiceover text (writes .srt and burns them in)")
    p.add_argument("--text-position", choices=["bottom", "top"], default="bottom", help="Preferred side for subtitles (moves away from --avoid-box)")
    p.add_argument("--avoid-box", action="append", default=[], help="x,y,w,h (0..1) of a printed graphic text must not cover; repeat for several")
    p.add_argument("--font", type=str, default="Arial", help="Font name for burned text (must cover Vietnamese)")
    p.add_argument("--music", type=str, default="", help="synth:warm|bright|calm (generated, no licence) | library:<name> (assets/music/library.json, commercial_ok) | a file in the workspace")
    p.add_argument("--music-licensed", action="store_true", help="The person confirms a --music file may be used commercially")
    p.add_argument("--music-gain", type=float, default=-22.0, help="Music level in dB under the voice")
    p.add_argument("--loudnorm", action="store_true", help="Re-encode with the loudness standard even with no music/subtitles")
    p.add_argument("--out", type=str, default="", help="Output video inside the workspace (default: 04_edit/compose/final.mp4)")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("checklist", help="Contact sheets (reference vs frames, clips) to LOOK at + machine checks + the visual questions; record answers with --set")
    p.add_argument("slug", type=str)
    p.add_argument("--kind", choices=["all", "images", "videos"], default="all")
    p.add_argument("--ref", action="append", default=[], help="Extra reference image (workspace-relative) to compare with")
    p.add_argument("--expect", action="append", default=[], help="An extra thing to verify by eye, e.g. 'số dây rút = 2' (repeat)")
    p.add_argument("--set", action="append", default=[], help="Record a visual answer: <id>=pass|fail (repeat)")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("time", help="How long each step of a video really took (recorded automatically by gen, retry, edit, ...)")
    p.add_argument("slug", type=str)
    p.add_argument("--reset", action="store_true", help="Forget the recorded timings of this video first")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("sync", help="Copy every saved picture / clip / master of a video from the Studio storage to projects/<slug>/ now (the renderer already does it scene by scene)")
    p.add_argument("slug", type=str)
    p.add_argument("--json", action="store_true")
