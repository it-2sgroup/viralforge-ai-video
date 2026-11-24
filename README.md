# ViralForge AI Video

**English** | [Tiếng Việt](README.vi.md)

Turn an idea into a finished short vertical video (TikTok Shop / Reels / Shorts) with AI: study what already went viral, rebuild it scene by scene, generate clips with Google Flow (Veo / Omni), add an ElevenLabs voiceover, assemble the master video.

The AI agent is the creative brain (it writes `brief.json` and `plan.json`); this toolkit is the deterministic hands: it validates, renders, retries and assembles. **No external LLM API is needed.**

## Two folders, two roles

| | Toolkit (this repo) | Workspace |
|---|---|---|
| Holds | code, schemas, templates, examples, docs, tests | projects, product images, database, `.env`, cookies, Chrome profiles, videos |
| While making videos | read-only, stays clean | the only place that is written |
| Changes when | a feature or fix is added (branch + tests + `CHANGELOG.md`) | all the time |

Agents operating the toolkit are told (workspace `AGENTS.md`, plus a permission rule in `.claude/settings.json`) not to edit the toolkit; operating commands refuse to run if tracked toolkit files were modified.

## Setup (new machine)

Requires Python 3.12+, `ffmpeg`/`ffprobe` on PATH and Chrome or Edge installed. Full step-by-step setup guide: [docs/SETUP.md](docs/SETUP.md) (or run the one-command bootstrap `setup.ps1` / `setup.bat`):

```powershell
git clone https://github.com/it-2sgroup/viralforge-ai-video.git
cd viralforge-ai-video
powershell -ExecutionPolicy Bypass -File .\setup.ps1   # creates .venv, installs deps & initializes ..\viralforge-workspace
```

Or run step by step manually:

```powershell
python -m venv .venv ; .venv\Scripts\activate
pip install -r requirements.txt

python vf.py workspace init D:\project\viralforge-workspace --with-example --set-default
notepad D:\project\viralforge-workspace\.env                                  # put your keys here yourself
cd D:\project\viralforge-workspace                                            # open your agent here
.\vf workspace doctor                                                         # checks workspace, ffmpeg, Chrome, .env (never prints secrets)
.\vf plan-validate demo-product                                               # try the example
```
The short-video-kit editor is cloned separately into `<workspace>\tools\short-video-kit` (optional; needed for motion graphics and the shot analysis).

## Everyday use

```powershell
.\vf new my-video --title "My video" --product "My product"      # project folder
# the agent writes projects\my-video\01_research\brief.json  and  02_plan\plan.json  (schemas\*.json)
.\vf plan-validate my-video --json
.\vf flow-login                                                    # once: log in to Google Flow in the dedicated Chrome profile
.\vf gen my-video --step videos                                    # render (several scenes in parallel; several Flow accounts supported)
.\vf edit my-video --speed 1.55 --json                             # master video 04_edit\merged_master.mp4
.\vf retry my-video --scenes 3 --ref reference\front.png           # regenerate a defective scene
python flow_web_studio.py --workspace D:\project\viralforge-workspace   # Web Studio at http://localhost:8765
```
`vf -h` lists every command; all support `--json` and exit with `0` ok, `1` input error, `2` runtime failure. Existing data of the old in-repo layout moves with `vf workspace migrate --from <old repo> --dry-run` (copies, never deletes).

## Layout of the toolkit

```text
vf.py, viralforge.py     thin entrypoints          vforge/cli      commands (one module per family)
vforge/core              paths/workspace, database vforge/flow     Google Flow: accounts, lock, chrome, ui, render ...
vforge/media             ffmpeg assembly, voice    vforge/studio   Web Studio (FastAPI)
vforge/research          keywords, harvester, deconstructor, tiktok
schemas/  examples/  templates/workspace/  tests/  docs/  VERSION  CHANGELOG.md
```
Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Working on the toolkit itself: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). For AI agents: [AGENTS.md](AGENTS.md).

## Security

`.env`, `flow_cookies.txt`, `*.db`, Chrome profiles and generated media live in the workspace and are git-ignored; **never commit cookies or API keys**. The Web Studio binds to `127.0.0.1`, needs a login, serves media only to a logged-in session and only from project folders.

## Disclaimer

This project automates third-party web services using your own account cookies; make sure your use complies with their terms of service. TikTok, Google Flow/Veo and ElevenLabs are trademarks of their respective owners and this project is not affiliated with them.

## License

[MIT](LICENSE)
