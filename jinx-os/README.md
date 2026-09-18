# Spare window

Do not use this folder for the designed Jinx UI.

The original interface is:

`C:\Users\derri\Downloads\JONX FRONTEND ORG`

**In the window:** Talk (LiveKit), PC folders, Home Assistant, Apps via Composio, background jobs, status.

**Not in the window:** Firebase, skill packs, automations, portals, companion swap, fake app chips, or a second Gemini backend. Those stay out so they cannot fight this agent.

## Run locally

From the repo root:

```powershell
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"; uv run python src/agent.py dev
```

Then:

```powershell
cd jinx-os
npm install
npm run dev
```

Open http://127.0.0.1:5173. Talk joins `jinx_voice_room` and dispatches `Jinx_3932`.
