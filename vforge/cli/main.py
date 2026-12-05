"""==============================================================================
🚀 vf.py — Unified Agent-Driven CLI for ViralForge AI Video (`projects/<slug>/`)
==============================================================================
Architecture: "AI Agent (Claude Code / Antigravity) is the Creative Brain;
Code is the Deterministic Hands & Validator."

Folder structure per project (`projects/<slug>/`):
  projects/<slug>/
    project.json            # Master state manifest (current stage, locked models, speed, aspect ratio)
    01_research/
      sources.jsonl         # Collected multi-platform URLs, web articles, viral metrics
      refs/                 # Downloaded reference videos (.mp4) + keyframes/keyframe_01..NN.jpg + contact_sheet.jpg
      brief.json            # Agent-authored (or tool-seeded) Content Brief (USPs, pain points, visual triggers, visual anchors)
    02_plan/
      plan.json             # Agent-authored Scene Plan (consistency_lock, scenes[{image_prompt, video_prompt, voiceover_vi, ref_image_relpath}])
      edit-plan.md          # Auto-generated short-video-kit Edit Plan
    03_assets/
      state.json            # Per-scene generation state (image_status, video_status, voice_status)
      images/               # scene_01_first_frame.jpg .. scene_NN_first_frame.jpg
      videos/               # scene_01_clip.mp4 .. scene_NN_clip.mp4
      voice/                # scene_01_raw.mp3, scene_01_fitted.wav, full_voiceover.mp3
    04_edit/
      merged_master.mp4     # sped-up (speed_multiplier, default in vforge/config/defaults.py) + voiced final video
      project.json          # Compiled short-video-kit Remotion project

Commands (All non-interactive, support `--json`, clear exit codes; `vf -h` lists them all):
  python vf.py new-workspace <name> | verify | check-clean | workspace init|doctor|migrate|upgrade
  python vf.py campaign new|list|show|add|flow-project ...      # a campaign groups the final videos made for one product / ad push
  python vf.py new <slug> [--title "..."] [--product "..."] [--campaign <campaign>]
  python vf.py research-plan <slug> [--depth quick|standard|deep]   # deep research: waves of searches + the minimums to reach
  python vf.py source add <slug> --url ... --hook ... --structure ...   # evidence ledger, one entry per source examined
  python vf.py research-check <slug> [--strict]   # depth gate: what is still missing
  python vf.py step <slug> [<step> --status running|done|error --note "..."]   # live progress of the research phase on the Web Studio
  python vf.py status <slug> [--json]
  python vf.py flow-doctor [--json]
  python vf.py research-add <slug> --urls <url1> <url2> [--scenes 9] [--json]
  python vf.py brief-validate <slug> [--json]
  python vf.py plan-validate <slug> [--sync-db] [--json]
  python vf.py scene-model <slug> [--scenes 1,8 --key --reason "..." | --model auto|omni-flash|veo3-quality]   # key scenes render with Veo 3 Quality
  python vf.py edit-request list|watch|show|claim|done|fail ...   # requests from the "Nhờ AI dựng" button of the Web Studio
  python vf.py gen <slug> --step <images|videos|voice|all> [--scenes 1,2,3] [--json]
  python vf.py edit <slug> [--speed X] [--resolution 720p|1080p] [--json]
  python vf.py upscale [<slug> | --file <video.mp4> | --check] [--preset crisp|ultra|fast|realesrgan] [--json]
  python vf.py retry | batch | plan-export | flow-accounts | flow-login | flow-rotate | flow-cleanup | studio
==============================================================================
"""
from __future__ import annotations

import argparse
import sys

from vforge.cli import common as C
from vforge.cli import extra_commands
from vforge.cli.commands.batch import cmd_batch
from vforge.cli.commands.campaign import cmd_campaign
from vforge.cli.commands.deep_research import cmd_research_check, cmd_research_plan, cmd_source
from vforge.cli.commands.edit import cmd_edit
from vforge.cli.commands.edit_request import cmd_edit_request
from vforge.cli.commands.flow_accounts import cmd_flow_accounts
from vforge.cli.commands.flow_auth import cmd_flow_doctor, cmd_flow_login, cmd_flow_rotate
from vforge.cli.commands.generate import cmd_gen
from vforge.cli.commands.project import cmd_new, cmd_status
from vforge.cli.commands.research import cmd_research_add
from vforge.cli.commands.step import cmd_step
from vforge.cli.commands.retry import cmd_retry
from vforge.cli.commands.scene_model import cmd_scene_model
from vforge.cli.commands.upscale import cmd_upscale
from vforge.cli.commands.validate import cmd_brief_validate, cmd_plan_validate
from vforge.cli.commands.plan_io import cmd_plan_export
from vforge.cli.commands.workspace_cmd import (
    cmd_check_clean, cmd_flow_cleanup, cmd_guard_hook, cmd_new_workspace, cmd_studio, cmd_verify, cmd_workspace,
)
from vforge.config import defaults
from vforge.core import integrity, timing


TIMED_COMMANDS = {"new", "research-plan", "research-add", "plan-validate", "gen", "retry", "edit", "upscale", "flow-collect", "compose", "checklist"}


def _timed(args: argparse.Namespace, handler):
    """Run a command; for the ones that build a video, record how long it took in projects/<slug>/project.json (`vf time`)."""
    slug = C.normalize_slug(getattr(args, "slug", "") or "")
    if args.cmd not in TIMED_COMMANDS or not slug:
        return handler(args)
    try:
        pdir = C.get_project_dir(slug)
    except (C.InputError, C.vf_paths.WorkspaceError):
        return handler(args)
    step = args.cmd + (f":{args.step}" if args.cmd == "gen" and getattr(args, "step", "") else "")
    return timing.run_timed(pdir, step, lambda: handler(args))


def main() -> None:
    parser = argparse.ArgumentParser(description="vf — Unified Agent-Driven CLI for ViralForge AI Video")
    parser.add_argument("--workspace", type=str, default=None, help="Workspace folder (outside the repo) that holds all data; default: $VF_WORKSPACE, or a workspace.json found upwards from the current folder")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_new = sub.add_parser("new", help="Create a new standardized project folder under projects/<slug>/")
    p_new.add_argument("slug", type=str)
    p_new.add_argument("--title", type=str, default="")
    p_new.add_argument("--product", type=str, default="")
    p_new.add_argument("--scenes", type=int, default=None, help="Number of scenes (default: config scene_count)")
    p_new.add_argument("--duration", type=float, default=None, help="Length of the final video in seconds, after the speed-up (default: config target_duration_sec)")
    p_new.add_argument("--campaign", type=str, default="", help="Campaign (slug or id) this final video belongs to; see `campaign new` / `campaign list`")
    p_new.add_argument("--json", action="store_true")

    p_cp = sub.add_parser("campaign", help="Group the final videos (projects/<slug>/) of one product / ad push into a campaign")
    cp_sub = p_cp.add_subparsers(dest="cp_cmd", required=True)
    c_new = cp_sub.add_parser("new", help="Create a campaign")
    c_new.add_argument("slug", type=str)
    c_new.add_argument("--title", type=str, default="")
    c_new.add_argument("--product", type=str, default="")
    c_new.add_argument("--notes", type=str, default="")
    c_new.add_argument("--json", action="store_true")
    c_list = cp_sub.add_parser("list", help="List campaigns with their video counts")
    c_list.add_argument("--json", action="store_true")
    c_show = cp_sub.add_parser("show", help="Every video of a campaign with its pipeline progress (images / videos / voice / master)")
    c_show.add_argument("ref", type=str, help="Campaign slug or id")
    c_show.add_argument("--json", action="store_true")
    c_add = cp_sub.add_parser("add", help="Put existing video projects into a campaign")
    c_add.add_argument("ref", type=str, help="Campaign slug or id")
    c_add.add_argument("slugs", nargs="+", help="Video project slugs (projects/<slug>/)")
    c_add.add_argument("--json", action="store_true")
    c_fp = cp_sub.add_parser("flow-project", help="Show / bind / forget the campaign's own Google Flow project (created automatically on the first render)")
    c_fp.add_argument("ref", type=str, help="Campaign slug or id")
    c_fp.add_argument("--account", type=int, default=0, help="Flow account id (default: the default account)")
    c_fp.add_argument("--set", dest="set_url", type=str, default="", help="Bind an existing Flow project URL (https://flow.google.com/u/<n>/project/<id>) instead of creating a new one")
    c_fp.add_argument("--forget", action="store_true", help="Forget the binding: the next render creates a fresh Flow project (the old one stays in Flow)")
    c_fp.add_argument("--json", action="store_true")

    p_sm = sub.add_parser("scene-model", help="Choose Flow video/image model & input mode (ingredients vs Start->End frames) per scene; no flags = show current choices")
    p_sm.add_argument("slug", type=str)
    p_sm.add_argument("--scenes", type=str, default="", help="Scene numbers to change, e.g. 1,8,14")
    p_sm.add_argument("--model", type=str, default=None, help="Video model: auto (by key scene) | omni-flash | veo3-quality")
    p_sm.add_argument("--image-model", type=str, default=None, help="Image model: auto | nano-banana-2.1 | nano-banana-pro | nano-banana-lite")
    p_sm.add_argument("--input-mode", type=str, default=None, help="Video input mode: auto | ingredients (up to 5 refs) | frames (Start -> End)")
    p_sm.add_argument("--start-frame", type=str, default=None, help="Start frame relative path for frames mode (empty string clears)")
    p_sm.add_argument("--end-frame", type=str, default=None, help="End frame relative path for frames mode (empty string clears)")
    p_sm.add_argument("--end-image-prompt", type=str, default=None, help="Prompt to auto-generate End frame locked to Start frame")
    p_sm.add_argument("--key", action="store_true", help="Mark the scenes as key scenes (rendered with Veo 3 Quality unless a model is forced)")
    p_sm.add_argument("--no-key", action="store_true", help="Unmark the scenes")
    p_sm.add_argument("--reason", type=str, default=None, help="Why this scene decides whether the video goes viral")
    p_sm.add_argument("--json", action="store_true")

    p_er = sub.add_parser("edit-request", help='Requests from the "Nhờ AI dựng" button: an agent lists / watches them, claims one, plans the edit with short-video-kit and reports done')
    er_sub = p_er.add_subparsers(dest="er_cmd", required=True)
    e_list = er_sub.add_parser("list", help="List edit requests")
    e_list.add_argument("--status", choices=["open", "pending", "claimed", "done", "failed", "cancelled"], default="")
    e_list.add_argument("--json", action="store_true")
    e_watch = er_sub.add_parser("watch", help="Print one line per NEW pending request (run it as a background monitor so a button click wakes the agent)")
    e_watch.add_argument("--once", action="store_true", help="Exit after the first new request")
    e_watch.add_argument("--interval", type=float, default=3.0, help="Seconds between checks")
    e_watch.add_argument("--timeout", type=int, default=0, help="Stop after N seconds without a new request (0 = never)")
    e_show = er_sub.add_parser("show", help="A request with its brief (what to do, the scenes)")
    e_show.add_argument("id", type=str)
    e_show.add_argument("--json", action="store_true")
    e_claim = er_sub.add_parser("claim", help="Take a pending request (the Studio then shows the agent is editing)")
    e_claim.add_argument("id", type=str)
    e_claim.add_argument("--agent", type=str, default="", help="Name of the agent, e.g. Claude")
    e_claim.add_argument("--json", action="store_true")
    for name, text in (("done", "Mark a request finished"), ("fail", "Mark a request failed")):
        e_end = er_sub.add_parser(name, help=text)
        e_end.add_argument("id", type=str)
        e_end.add_argument("--note", type=str, default="", help="What was made and where (done) or why not (fail)")
        e_end.add_argument("--json", action="store_true")

    p_sp = sub.add_parser("step", help="Report a research step of projects/<slug>/ (sources, analysis, brief, plan, validate) so the Web Studio shows it live; no step = list them")
    p_sp.add_argument("slug", type=str)
    p_sp.add_argument("step", nargs="?", default="", help="init | sources | analysis | brief | plan | validate")
    p_sp.add_argument("--status", choices=["pending", "running", "done", "error", "skipped"], default="running")
    p_sp.add_argument("--note", type=str, default="", help="What is being done / what was found (shown on the screen and in the activity feed)")
    p_sp.add_argument("--json", action="store_true")

    p_st = sub.add_parser("status", help="Inspect current stage, asset counts, and next action for projects/<slug>/")
    p_st.add_argument("slug", type=str)
    p_st.add_argument("--json", action="store_true")

    p_doc = sub.add_parser("flow-doctor", help="Check Google Flow cookie session validity and ElevenLabs API key")
    p_doc.add_argument("--account", type=int, default=None, help="Flow account id (default: the default account)")
    p_doc.add_argument("--all", action="store_true", help="Check every usable Flow account")
    p_doc.add_argument("--json", action="store_true")

    p_log = sub.add_parser("flow-login", help="Open persistent Chrome profile window to log in to Google Flow once permanently")
    p_log.add_argument("--timeout", type=int, default=240, help="Max seconds to wait for login completion")
    p_log.add_argument("--account", type=int, default=None, help="Flow account id whose own Chrome profile to log in (default: default account)")
    p_log.add_argument("--json", action="store_true")

    p_rot = sub.add_parser("flow-rotate", help="Immediately rotate & refresh Google Flow cookies using persistent Chrome profile")
    p_rot.add_argument("--daemon-interval", type=int, default=0, help="If >0, run continuous keep-alive rotation loop every N seconds")
    p_rot.add_argument("--account", type=int, default=None, help="Rotate only this Flow account (default: default account; the daemon loop covers all)")
    p_rot.add_argument("--json", action="store_true")

    p_ra = sub.add_parser("research-add", help="Download reference viral video URLs, deconstruct & extract Golden Keyframes")
    p_ra.add_argument("slug", type=str)
    p_ra.add_argument("--urls", nargs="*", default=[])
    p_ra.add_argument("--videos", nargs="*", default=[])
    p_ra.add_argument("--scenes", type=int, default=None, help="Keyframes to extract (default: config scene_count)")
    p_ra.add_argument("--target-duration", type=float, default=None, help="Default: config target_duration_sec")
    p_ra.add_argument("--speed", type=float, default=None, help="Default: config speed_multiplier")
    p_ra.add_argument("--json", action="store_true")

    p_rp = sub.add_parser("research-plan", help="Plan DEEP research: pick a depth level (quick|standard|deep) and get waves of searches, creative techniques and the minimums research-check will enforce")
    p_rp.add_argument("slug", type=str)
    p_rp.add_argument("--depth", choices=["quick", "standard", "deep"], default="standard")
    p_rp.add_argument("--idea", type=str, default="", help="Product / idea to build queries from (default: the brief / project product)")
    p_rp.add_argument("--json", action="store_true")

    p_so = sub.add_parser("source", help="Evidence ledger of the research: add a structured source (hook, structure, why viral, metrics, customer quotes), list, or --fetch public metadata")
    so_sub = p_so.add_subparsers(dest="src_cmd", required=True)
    s_add = so_sub.add_parser("add", help="Record ONE source you examined")
    s_add.add_argument("slug", type=str)
    s_add.add_argument("--url", type=str, default="")
    s_add.add_argument("--kind", choices=["viral", "competitor", "review", "comment", "forum", "trend", "article", "ad"], default="viral")
    s_add.add_argument("--platform", type=str, default="", help="tiktok | douyin | youtube | facebook | xiaohongshu | shopee | reddit ... (guessed from the link when empty)")
    s_add.add_argument("--title", type=str, default="")
    s_add.add_argument("--author", type=str, default="")
    s_add.add_argument("--lang", type=str, default="")
    s_add.add_argument("--views", type=int, default=None)
    s_add.add_argument("--likes", type=int, default=None)
    s_add.add_argument("--comments", type=int, default=None)
    s_add.add_argument("--shares", type=int, default=None)
    s_add.add_argument("--hook", type=str, default="", help="What happens / is said in the first 3 seconds")
    s_add.add_argument("--structure", type=str, default="", help="Shot-by-shot structure, e.g. 'result -> problem -> demo -> proof -> CTA'")
    s_add.add_argument("--emotion", type=str, default="")
    s_add.add_argument("--why-viral", dest="why_viral", type=str, default="")
    s_add.add_argument("--takeaway", type=str, default="", help="What to reuse or avoid for our video")
    s_add.add_argument("--note", type=str, default="")
    s_add.add_argument("--quote", action="append", default=[], help="A customer sentence, verbatim (repeat the flag for several)")
    s_add.add_argument("--relevance", type=int, default=0, help="1-5: how relevant to our product")
    s_add.add_argument("--fetch", action="store_true", help="Fill title / author / counts from the public page (reads metadata only, downloads NO video)")
    s_add.add_argument("--with-comments", type=int, default=0, help="With --fetch: also keep the top N public comments as customer quotes")
    s_add.add_argument("--json", action="store_true")
    s_list = so_sub.add_parser("list", help="List the sources recorded so far")
    s_list.add_argument("slug", type=str)
    s_list.add_argument("--json", action="store_true")

    p_rc = sub.add_parser("research-check", help="Measure research depth against the plan's level; lists exactly what is missing (--strict exits 1 until it passes)")
    p_rc.add_argument("slug", type=str)
    p_rc.add_argument("--depth", choices=["quick", "standard", "deep"], default=None, help="Override the level of research_plan.json")
    p_rc.add_argument("--strict", action="store_true", help="Exit code 1 while the depth gate is not met")
    p_rc.add_argument("--json", action="store_true")

    p_bv = sub.add_parser("brief-validate", help="Validate projects/<slug>/01_research/brief.json schema")
    p_bv.add_argument("slug", type=str)
    p_bv.add_argument("--json", action="store_true")

    p_pv = sub.add_parser("plan-validate", help="Validate projects/<slug>/02_plan/plan.json (Consistency lock, Veo filter, VO speed) and sync to DB")
    p_pv.add_argument("slug", type=str)
    p_pv.add_argument("--sync-db", action=argparse.BooleanOptionalAction, default=True, help="Sync plan.json into the Studio DB (default: on; use --no-sync-db to validate only)")
    p_pv.add_argument("--skip-depth-check", action="store_true", help="Do not block on research depth (only when the person explicitly asks; normally run `research-check --strict` first)")
    p_pv.add_argument("--script-provided", action="store_true", help="The person supplied the full script and prompts: skip the research-depth gate and record the waiver (with --reason) in project.json")
    p_pv.add_argument("--reason", type=str, default="", help="Why the research gate is waived (required with --script-provided)")
    p_pv.add_argument("--json", action="store_true")

    p_gen = sub.add_parser("gen", help="Run generation step: images | videos | voice | all")
    p_gen.add_argument("slug", type=str)
    p_gen.add_argument("--step", choices=["images", "image", "videos", "video", "voice", "both", "all"], default="all")
    p_gen.add_argument("--scenes", type=str, default="")
    p_gen.add_argument("--batch-size", type=int, default=5, help="Số cảnh mỗi phiên trình duyệt khi tạo ảnh/video (0 = một phiên duy nhất)")
    p_gen.add_argument("--parallel-window", type=int, default=None, help="Số cảnh gửi tạo song song cùng lúc trên Google Flow trong 1 đợt (mặc định: config parallel_window = 1, tuần tự; >1 có nguy cơ gán nhầm kết quả giữa các cảnh)")
    p_gen.add_argument("--force-images", action="store_true", help="Regenerate the AI images even when one is already recorded/cached (use `images-clear` to delete bad ones first)")
    p_gen.add_argument("--collect", action="store_true", help="With --step videos: do not render, only download clips already rendered on Flow (see `flow-collect`)")
    p_gen.add_argument("--no-parallel-accounts", action="store_true", help="Tắt tự động chia cảnh của 1 dự án qua nhiều tài khoản Flow song song")
    p_gen.add_argument("--account", type=int, default=None, help="Render with this Flow account (own Chrome profile); default: default account")
    p_gen.add_argument("--json", action="store_true")

    p_ed = sub.add_parser("edit", help="Assemble the sped-up, voiced master video (720p or 1080p Full HD) & export the short-video-kit project")
    p_ed.add_argument("slug", type=str)
    p_ed.add_argument("--speed", type=float, default=None, help="Playback speed (default: the speed_multiplier of the project)")
    p_ed.add_argument("--resolution", type=str, default=None, help="Output resolution: 720p (default) | 1080p (Full HD Lanczos + CAS upscale)")
    p_ed.add_argument("--json", action="store_true")

    p_up = sub.add_parser("upscale", help="Render & upgrade video quality from 720p to 1080p Full HD (project master, scene clips, or standalone file)")
    p_up.add_argument("slug", type=str, nargs="?", default="", help="Project slug under projects/<slug>/ (omit when using --file or --check)")
    p_up.add_argument("--file", type=str, default="", help="Standalone video file inside the workspace to upscale to 1080p")
    p_up.add_argument("--out", type=str, default="", help="Output file path inside workspace (default: <stem>_1080p.mp4)")
    p_up.add_argument("--preset", type=str, default=None, help="crisp (default, Lanczos+CAS) | ultra (denoise+Cinema) | fast | realesrgan")
    p_up.add_argument("--scenes", type=str, default="", help="Also upscale specific scene clips, e.g. '1,3,5'")
    p_up.add_argument("--all-scenes", action="store_true", help="Also upscale every scene clip in the project to 1080p")
    p_up.add_argument("--keep-720p", action="store_true", help="Keep merged_master.mp4 at 720p and only write merged_master_1080p.mp4")
    p_up.add_argument("--aspect-ratio", type=str, default="", help="Optional aspect ratio hint for --file (e.g. 9:16, 16:9)")
    p_up.add_argument("--fps", type=int, default=None, help="Optional output frame rate (e.g. 24, 30, 60)")
    p_up.add_argument("--check", action="store_true", help="Inspect available ffmpeg filters and AI super-resolution binaries")
    p_up.add_argument("--json", action="store_true")

    p_rt = sub.add_parser("retry", help="Force-regenerate specific scene(s) with updated product reference image(s), frames & prompt, then re-mux voice & master video")
    p_rt.add_argument("slug", type=str)
    p_rt.add_argument("--scenes", type=str, required=True, help="Comma-separated scene orders to retry (e.g. '4' or '3,4')")
    p_rt.add_argument("--ref", type=str, default="", help="Optional reference product image relpath(s), '|'-separated up to 5 images")
    p_rt.add_argument("--video-prompt", type=str, default="", help="Optional updated video prompt")
    p_rt.add_argument("--image-prompt", type=str, default="", help="Optional updated image prompt")
    p_rt.add_argument("--input-mode", type=str, default="", help="Optional video input mode: auto | ingredients | frames")
    p_rt.add_argument("--video-model", type=str, default="", help="Optional video model override: auto | omni-flash | veo3-quality")
    p_rt.add_argument("--image-model", type=str, default="", help="Optional image model override: auto | nano-banana-2.1 | nano-banana-pro | nano-banana-lite")
    p_rt.add_argument("--start-frame", type=str, default="", help="Optional Start frame relpath for frames mode")
    p_rt.add_argument("--end-frame", type=str, default="", help="Optional End frame relpath for frames mode")
    p_rt.add_argument("--end-image-prompt", type=str, default="", help="Optional End frame generation prompt")
    p_rt.add_argument("--force-images", action="store_true", help="Regenerate the AI image too (default: an existing AI image is kept and only the video is redone)")
    p_rt.add_argument("--images-only", action="store_true", help="Redo only the AI image(s): no video, no voice, no master; existing clips are kept")
    p_rt.add_argument("--speed", type=float, default=None, help="Playback speed (default: the speed_multiplier of the project)")
    p_rt.add_argument("--parallel-window", type=int, default=None, help="Số cảnh retry gửi song song cùng lúc trên Google Flow (mặc định: config parallel_window)")
    p_rt.add_argument("--account", type=int, default=None, help="Render with this Flow account (default: default account)")
    p_rt.add_argument("--json", action="store_true")

    p_fa = sub.add_parser("flow-accounts", help="List / add / disable / enable / remove Google Flow accounts (each gets its own persistent Chrome profile)")
    p_fa.add_argument("action", choices=["list", "add", "disable", "enable", "remove"])
    p_fa.add_argument("account_id", nargs="?", type=int, default=None, help="Account id for disable | enable | remove")
    p_fa.add_argument("--yes", action="store_true", help="Confirm `remove` (irreversible)")
    p_fa.add_argument("--delete-profile", action="store_true", help="With `remove`: also delete the account's Chrome profile folder")
    p_fa.add_argument("--label", type=str, default="")
    p_fa.add_argument("--project-url", type=str, default=defaults.DEFAULTS["flow_url"])
    p_fa.add_argument("--visible", action="store_true", help="Run this account's Chrome visibly (default: headless)")
    p_fa.add_argument("--json", action="store_true")

    p_ba = sub.add_parser("batch", help="Render many projects in parallel across several Flow accounts (one project per account at a time)")
    p_ba.add_argument("slugs", nargs="*", help="Project slugs (each needs a validated 02_plan/plan.json)")
    p_ba.add_argument("--campaign", type=str, default="", help="Also render every video of this campaign (slug or id) that has a local project folder; finished videos are skipped unless --include-done")
    p_ba.add_argument("--include-done", action="store_true", help="With --campaign: also re-render videos that already have a master")
    p_ba.add_argument("--accounts", type=str, default="", help="Comma-separated Flow account ids (default: every usable account)")
    p_ba.add_argument("--step", choices=["images", "videos"], default="videos")
    p_ba.add_argument("--batch-size", type=int, default=5)
    p_ba.add_argument("--no-edit", action="store_true", help="Skip `vf.py edit` (master video) after rendering")
    p_ba.add_argument("--speed", type=float, default=None, help="Playback speed of `edit` (default: the speed_multiplier of each project)")
    p_ba.add_argument("--dry-run", action="store_true", help="Only print which accounts/projects would run")
    p_ba.add_argument("--json", action="store_true")

    extra_commands.register(sub)

    p_cl = sub.add_parser("flow-cleanup", help="DANGEROUS: back up then delete ALL media on the Google Flow project (needs --yes)")
    p_cl.add_argument("--yes", action="store_true", help="Confirm the irreversible deletion")
    p_cl.add_argument("--json", action="store_true")

    p_pe = sub.add_parser("plan-export", help="Write the scenes as edited on the Web Studio to projects/<slug>/02_plan/plan.from-db.json")
    p_pe.add_argument("slug", type=str)
    p_pe.add_argument("--json", action="store_true")

    p_nw = sub.add_parser("new-workspace", help="Create a workspace named <name> under $VF_WORKSPACES (default ~/viralforge-workspaces)")
    p_nw.add_argument("name", type=str)
    p_nw.add_argument("--root", type=str, default="", help="Parent folder instead of $VF_WORKSPACES / ~/viralforge-workspaces")
    p_nw.add_argument("--set-default", action="store_true", help="Also remember it in ~/.viralforge/workspace")
    p_nw.add_argument("--with-example", action="store_true", help="Also copy the neutral demo project")
    p_nw.add_argument("--json", action="store_true")

    p_vf = sub.add_parser("verify", help="Check the installation: Python, packages, ffmpeg, Chrome, Core integrity, workspace")
    p_vf.add_argument("--json", action="store_true")

    p_cc = sub.add_parser("check-clean", help="Is the Core exactly as installed / committed? Exit 1 when files were modified, removed or added")
    p_cc.add_argument("--seal", action="store_true", help=argparse.SUPPRESS)  # used by setup only
    p_cc.add_argument("--json", action="store_true")

    sub.add_parser("guard-hook", help="Claude Code PreToolUse hook of a workspace: reads the tool call on stdin, blocks writes into the Core")

    p_su = sub.add_parser("studio", help="Start the Web Studio of the active workspace")
    p_su.add_argument("--host", type=str, default=None, help="Default: config studio_host")
    p_su.add_argument("--port", type=int, default=None, help="Default: config studio_port")

    p_ws = sub.add_parser("workspace", help="Create / inspect / upgrade / migrate the workspace folder that holds all data (outside the Core)")
    ws_sub = p_ws.add_subparsers(dest="ws_cmd", required=True)
    w_init = ws_sub.add_parser("init", help="Create a workspace folder with AGENTS.md, .env, vf.cmd, ...")
    w_init.add_argument("path", type=str)
    w_init.add_argument("--set-default", action="store_true", help="Also remember it in ~/.viralforge/workspace")
    w_init.add_argument("--with-example", action="store_true", help="Also copy the neutral demo project (projects/demo-product + reference image)")
    w_init.add_argument("--json", action="store_true")
    w_doc = ws_sub.add_parser("doctor", help="Check workspace, toolkit cleanliness, ffmpeg, Chrome, .env (never prints secret values)")
    w_doc.add_argument("--json", action="store_true")
    w_up = ws_sub.add_parser("upgrade", help="Refresh the files generated from templates (vf launchers, agent rules, Claude settings) after the Core moved or was updated; data is never touched")
    w_up.add_argument("path", type=str, nargs="?", default="", help="Workspace folder (default: the active one)")
    w_up.add_argument("--json", action="store_true")
    w_mig = ws_sub.add_parser("migrate", help="COPY data of an old in-repo layout into the workspace (source is never modified)")
    w_mig.add_argument("--from", dest="src", type=str, required=True, help="Old repo folder that still holds projects/, flow_studio.db, ...")
    w_mig.add_argument("--to", type=str, default=None, help="Destination workspace (default: the active workspace)")
    w_mig.add_argument("--dry-run", action="store_true")
    w_mig.add_argument("--merge", action="store_true", help="Only add files that do not exist yet in the destination")
    w_mig.add_argument("--include-chrome-profile", action="store_true", help="Also copy studio_storage/chrome_flow_profile* (logins may not survive a copy)")
    w_mig.add_argument("--sha256", action="store_true", help="Verify every copied tree with SHA-256 (slower)")
    w_mig.add_argument("--json", action="store_true")

    args = parser.parse_args()
    handlers = {
        "new": cmd_new, "campaign": cmd_campaign, "research-plan": cmd_research_plan, "source": cmd_source, "research-check": cmd_research_check, "step": cmd_step, "status": cmd_status, "flow-doctor": cmd_flow_doctor, "flow-login": cmd_flow_login,
        "flow-rotate": cmd_flow_rotate, "research-add": cmd_research_add, "brief-validate": cmd_brief_validate,
        "plan-validate": cmd_plan_validate, "gen": cmd_gen, "edit": cmd_edit, "upscale": cmd_upscale, "retry": cmd_retry,
        "flow-accounts": cmd_flow_accounts, "scene-model": cmd_scene_model, "edit-request": cmd_edit_request, "batch": cmd_batch, "workspace": cmd_workspace, "flow-cleanup": cmd_flow_cleanup,
        "plan-export": cmd_plan_export, "new-workspace": cmd_new_workspace, "verify": cmd_verify, "check-clean": cmd_check_clean,
        "guard-hook": cmd_guard_hook, "studio": cmd_studio,
        **extra_commands.HANDLERS,
    }
    blocked = integrity.operating_block(args.cmd)  # one gate for every command: the Core must be exactly as installed
    if blocked is not None:
        C.emit_output(blocked, as_json=getattr(args, "json", False))
        sys.exit(C.EXIT_INPUT)
    try:
        code = _timed(args, handlers[args.cmd])
        code = 0 if code is None else code
    except (C.InputError, C.vf_paths.WorkspaceError) as exc:
        C.emit_output({"ok": False, "command": args.cmd, "summary": str(exc)}, as_json=getattr(args, "json", False))
        code = C.EXIT_INPUT
    sys.exit(code)
