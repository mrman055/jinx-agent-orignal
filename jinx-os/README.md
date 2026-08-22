# Jinx window

This is the desktop UI for the Python LiveKit agent in this repo.

The Google AI Studio export had no React source (`App.tsx` was empty) and shipped a second Firebase / Gemini / skill-pack backend. That extra OS is **not** in this folder.

**Kept:** dark Jinx look, Talk (LiveKit), PC / Home Assistant / background registration.

**Removed:** Firebase auth, Gemini Node server, skill packs, automations, companion swap, Tauri/Claude bridge, voice marketplace, fake Composio catalog.

## Run locally

In one terminal, from the repo root:

```powershell
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"; uv run python src/agent.py dev
```

In another:

```powershell
cd jinx-os
npm install
npm run dev
```

Open http://127.0.0.1:5173. Talk joins `jinx_voice_room` and dispatches agent `Jinx_3932`.
