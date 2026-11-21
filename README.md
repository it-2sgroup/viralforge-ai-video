# ViralForge AI Video

**English** | [Tiếng Việt](README.vi.md)

Turn an idea into a finished short vertical video (TikTok Shop / Reels / Shorts) with AI — by studying what already went viral and rebuilding it.

```
Idea → Find viral videos → Deconstruct a reference → Viral motifs → Production pack
     → Generate clips with Google Flow (Veo) → ElevenLabs voiceover → Edit with short-video-kit
```

## Components

| Component | What it does |
|---|---|
| `download_tiktok.py` | Downloads TikTok videos without watermark (reads `links.txt` or CLI args) to use as references |
| `viral_cloner.py` + `viral_cloner/` | Keyword expansion, viral scoring, video deconstruction (shots, cuts, audio, STT), motif synthesis, and generation of storyboard, image/video prompts and an `edit-plan.md` |
| `flow_auto.py` | CLI that generates scenes on Google Flow (Veo) from a `production_pack.json` |
| `flow_web_studio.py` + `flow_studio_app/` | Multi-user web studio (FastAPI + SQLite) for projects, scenes and the generation queue |
| `generate_elevenlabs_voice_and_mux.py` | Generates ElevenLabs v3 voiceover per scene, fits it to scene length and muxes it into the clips |
| `prepare_fixed_model_project5.py` | Locks character / setting / product continuity across scenes |
| `cleanup_flow_cloud.py`, `clear_studio_media.py` | Back up and clean media on Flow cloud / local studio storage |
| `examples/` | Sample output (a 30 s SAIZA MAX-KLEEN production pack) |

Final editing uses the separate [`short-video-kit`](https://github.com/it-2sgroup/short-video-kit) repo — clone it into a `short-video-kit/` folder next to these files.

## Setup

Requires Python 3.12+ and `ffmpeg` on your PATH.

```powershell
git clone https://github.com/it-2sgroup/short-video-kit.git short-video-kit
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
copy .env.example .env   # then set ELEVENLABS_API_KEY
```

## Usage

```powershell
# 1. Download reference videos
python download_tiktok.py "https://www.tiktok.com/@user/video/..."

# 2. Research + deconstruct + generate a production pack
python viral_cloner.py --idea "floor mop pads" --video-dir downloads --top 1 --out work_mop_pads

# 3. Generate clips on Google Flow (paste your cookies into flow_cookies.txt first)
python flow_auto.py --check
python flow_auto.py --all

# Or use the web studio
python flow_web_studio.py --port 8765

# 4. Voiceover (set ELEVENLABS_API_KEY in your environment)
python generate_elevenlabs_voice_and_mux.py
```

## Sample data

`work_saiza_max_kleen_30s/` and `work_papacart_fb_reel/` hold sample research and production packs (text and reference images only; no video). The web studio seeds its demo projects from them. Replace `YOUR_PROJECT_ID` in the Flow URLs with your own Google Flow project URL.

## For AI agents

Read [AGENTS.md](AGENTS.md) first. Roadmap: [docs/ANALYSIS-AND-ROADMAP.md](docs/ANALYSIS-AND-ROADMAP.md).

## Security

`flow_cookies.txt`, `.env`, `*.db` and generated media are git-ignored. **Never commit cookies or API keys.**

## Disclaimer

This project automates third-party web services using your own account cookies; make sure your use complies with their terms of service. TikTok, Google Flow/Veo and ElevenLabs are trademarks of their respective owners and this project is not affiliated with them.

## License

[MIT](LICENSE)
