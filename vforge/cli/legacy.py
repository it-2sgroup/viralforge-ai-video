"""Lower-level pipeline commands (research-niche, analyze-url, plan, generate, postprod).

They are registered both as `vf` subcommands and as the stand-alone `python viralforge.py <command>` CLI.
"""
from __future__ import annotations

import argparse
import sys

from vforge.cli.commands.edit import cmd_postprod
from vforge.cli.commands.generate import cmd_generate
from vforge.cli.commands.plan_io import cmd_plan
from vforge.cli.commands.research import cmd_analyze_url, cmd_research_niche

LEGACY_HANDLERS = {
    "research-niche": cmd_research_niche,
    "analyze-url": cmd_analyze_url,
    "plan": cmd_plan,
    "generate": cmd_generate,
    "postprod": cmd_postprod,
}


def add_legacy_subparsers(sub) -> None:
    # 1A. research-niche
    p_res = sub.add_parser("research-niche", help="[Stage 1A] Research viral content across 6 platforms for an idea/niche")
    p_res.add_argument("--idea", type=str, required=True, help="Product or niche idea (e.g. 'miếng lau sàn')")
    p_res.add_argument("--usps", type=str, default="", help="Optional pipe-separated USPs")
    p_res.add_argument("--out", type=str, default="work_viral_research", help="Output workspace directory")

    # 1B. analyze-url
    p_url = sub.add_parser("analyze-url", help="[Stage 1B] Download reference viral video URLs, deconstruct & extract Golden Keyframes")
    p_url.add_argument("--urls", nargs="*", default=[], help="1 or more TikTok / Facebook Reel / Douyin / Shorts URLs")
    p_url.add_argument("--videos", nargs="*", default=[], help="1 or more local .mp4 files")
    p_url.add_argument("--scenes", type=int, default=9, help="Number of golden scenes/keyframes to extract (default: 9)")
    p_url.add_argument("--target-duration", type=float, default=37.5, help="Target output video duration in seconds (default: 37.5)")
    p_url.add_argument("--speed", type=float, default=1.55, help="Recommended AI video playback speed (default: 1.55)")
    p_url.add_argument("--out", type=str, default="work_url_analysis", help="Output analysis & keyframes directory")

    # 2. plan
    p_plan = sub.add_parser("plan", help="[Stage 2] Export or import unified project_plan.json (Prompts + Reference Images + Expressive VO)")
    p_plan.add_argument("--project-id", type=int, default=0, help="Project ID in flow_studio.db (0 = latest)")
    p_plan.add_argument("--export-json", type=str, default="", help="Export project from DB to project_plan.json")
    p_plan.add_argument("--import-json", type=str, default="", help="Import Agent-crafted project_plan.json into DB")

    # 3. generate
    p_gen = sub.add_parser("generate", help="[Stage 3] Generate Images -> Videos -> Expressive ElevenLabs v3 Voiceover")
    p_gen.add_argument("--project-id", type=int, default=0, help="Project ID in flow_studio.db (0 = latest)")
    p_gen.add_argument("--step", choices=["image", "video", "both", "voice", "all"], default="all", help="Which generation step to run")
    p_gen.add_argument("--scenes", type=str, default="", help="Optional comma-separated scene orders (e.g. '1,2,3')")
    p_gen.add_argument("--parallel-window", type=int, default=5, help="Max scenes submitted concurrently per parallel wave on Google Flow (default: 5, 1 = sequential)")
    p_gen.add_argument("--with-first-frame-images", action="store_true", help="When --step all, generate Nano Banana images before Veo videos")

    # 4. postprod
    p_post = sub.add_parser("postprod", help="[Stage 4] Assemble 1.55x voiced master video & export short-video-kit project")
    p_post.add_argument("--project-id", type=int, default=0, help="Project ID in flow_studio.db (0 = latest)")
    p_post.add_argument("--speed", type=float, default=1.55, help="Playback speed multiplier (default: 1.55)")


def legacy_main() -> None:
    parser = argparse.ArgumentParser(
        description="ViralForge AI Video — Unified 4-Stage Pipeline CLI for AI Agents (Claude / Antigravity)"
    )
    parser.add_argument("--workspace", type=str, default=None, help="Workspace folder (outside the repo) that holds all data; default: $VF_WORKSPACE, or a workspace.json found upwards from the current folder")
    sub = parser.add_subparsers(dest="command", required=True)
    add_legacy_subparsers(sub)
    args = parser.parse_args()
    LEGACY_HANDLERS[args.command](args)
