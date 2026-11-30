# ViralForge AI Video

**English** | [Tiếng Việt](README.vi.md)

Turn an idea into a finished short vertical video (TikTok Shop / Reels / Shorts) about any topic with AI: study what already went viral, rebuild it scene by scene, generate clips with Google Flow (Veo / Omni), add an ElevenLabs voiceover, assemble the master video.

The AI agent is the creative brain (it writes `brief.json` and `plan.json`); this toolkit is the deterministic hands: it validates, renders, retries and assembles. **No external LLM API is needed.** Nothing in the code is tied to a product, brand or niche: niche knowledge is JSON data, defaults live in `vforge/config/defaults.py`.

## Core and workspace

| | Core (this repo, installed read-only) | Workspace |
|---|---|---|
| Where | `~/.viralforge/core` (or `$VF_HOME`) | any folder, e.g. `~/viralforge-workspaces/<name>` |
| Holds | code, schemas, templates, examples, docs, tests | projects, product images, database, `.env`, cookies, Chrome profiles, videos |
| While making videos | read-only, sealed with SHA-256 | the only place that is written |
| Changes when | a release is installed with `setup` | all the time |

Several layers keep agents from changing the Core: rules in `AGENTS.md`, a read-only install, one integrity gate in front of every `vf` command, path checks before every write, and Claude Code deny rules plus a `PreToolUse` hook in each workspace. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Setup (new machine)

Requires Python 3.10+, git, `ffmpeg`/`ffprobe` on PATH and Chrome, Edge or Chromium. Full guide: [docs/SETUP.md](docs/SETUP.md).

```powershell
git clone <repo-url> viralforge-ai-video ; cd viralforge-ai-video
.\setup.ps1 -Workspace "$HOME\viralforge-workspaces\main" -WithExample -SetDefault      # Windows
```
```bash
git clone <repo-url> viralforge-ai-video && cd viralforge-ai-video
./setup.sh --workspace ~/viralforge-workspaces/main --with-example --set-default        # macOS / Linux
```
`setup` installs the Core at `~/.viralforge/core`, a virtual environment at `~/.viralforge/venv`, seals the Core and makes it read-only, creates the workspace and runs `vf verify`. Run it again at any time to update (`-Ref <tag>` / `--ref <tag>`) or repair. Then put your keys into `<workspace>/.env` yourself and open your agent in the workspace folder.

## Everyday use (inside the workspace: `.\vf` on Windows, `./vf` on macOS/Linux)

```powershell
.\vf new my-video --title "My video" --product "My product"      # project folder projects/my-video/
# the agent researches, then writes 01_research/brief.json and 02_plan/plan.json (schemas/*.json)
.\vf plan-validate my-video --json
.\vf flow-login                                                    # once: log in to Google Flow in the dedicated Chrome profile
.\vf gen my-video --step videos                                    # render (parallel scenes, several Flow accounts supported)
.\vf edit my-video --json                                          # master video 04_edit/merged_master.mp4
.\vf retry my-video --scenes 3 --ref reference/front.png           # regenerate a defective scene
.\vf studio                                                        # Web Studio at http://127.0.0.1:8765
.\vf verify ; .\vf check-clean ; .\vf new-workspace client-b       # installation checks, another workspace
```
`vf -h` lists every command; all support `--json` and exit with `0` ok, `1` input error, `2` runtime failure.

## Layout of the Core

```text
vf.py, flow_web_studio.py   thin entrypoints        vforge/cli      commands (one module per family)
vforge/config               defaults                vforge/core     paths, integrity, workspace, database ...
vforge/flow                 Google Flow automation  vforge/media    ffmpeg assembly, voice
vforge/studio               Web Studio (FastAPI)    vforge/research playbook, evidence, keywords ...
schemas/  examples/  templates/workspace/  integrations/  tests/  docs/  setup.ps1  setup.sh  VERSION  CHANGELOG.md
```
Working on the toolkit itself: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). For AI agents: [AGENTS.md](AGENTS.md). Upgrading from 1.x: see `CHANGELOG.md` (2.0.0, "Migrating").

## Security

`.env`, `flow_cookies.txt`, `*.db`, Chrome profiles and generated media live in the workspace and are git-ignored; **never commit cookies or API keys**. The Web Studio binds to `127.0.0.1`, needs a login, serves media only to a logged-in session and only from project folders.

## Disclaimer

This project automates third-party web services using your own account cookies; make sure your use complies with their terms of service. TikTok, Google Flow/Veo and ElevenLabs are trademarks of their respective owners and this project is not affiliated with them.

## License

[MIT](LICENSE)
