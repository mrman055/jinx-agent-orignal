import { useEffect, useState } from "react";
import { fetchStatus, type CapabilityRecord } from "../api";

export function Status() {
  const [caps, setCaps] = useState<CapabilityRecord[]>([]);
  const [agent, setAgent] = useState("Jinx_3932");
  const [actions, setActions] = useState<string[]>([]);
  const [apps, setApps] = useState<string[]>([]);
  const [api, setApi] = useState("http://127.0.0.1:8788");

  useEffect(() => {
    void fetchStatus()
      .then((data) => {
        setCaps(data.capabilities || []);
        if (data.agent_name) setAgent(data.agent_name);
        if (data.computer_actions) setActions(data.computer_actions);
        if (data.apps?.labels) setApps(data.apps.labels);
        if (data.api) setApi(data.api);
        else if (data.dashboard) setApi(data.dashboard);
      })
      .catch(() => undefined);
  }, []);

  const computerReady = !!caps.find((item) => item.kind === "computer")?.enabled;

  function chip(kind: string, label: string) {
    const record = caps.find((item) => item.kind === kind);
    const ready = !!record?.enabled;
    return (
      <span className={`chip ${ready ? "ready" : ""}`}>
        {label}: {ready ? "ready" : "off"}
      </span>
    );
  }

  return (
    <section>
      <h1>Status</h1>
      <p className="lede">
        This UI is the window. Python Jinx is the voice. They meet in a LiveKit
        Cloud room as <code>{agent}</code>.
      </p>
      <div className="chips">
        {chip("computer", "PC")}
        {chip("home_assistant", "Home Assistant")}
        {chip("background", "Background jobs")}
        {apps.map((label) => (
          <span key={label} className="chip ready">
            {label}
          </span>
        ))}
      </div>
      {computerReady && actions.length ? (
        <p className="hint">PC actions: {actions.join(", ")}.</p>
      ) : null}

      <div className="card">
        <h2>Local loop</h2>
        <p>
          1. <code>uv run python src/agent.py dev</code> — Jinx waits in LiveKit
          Cloud as <code>{agent}</code>.
        </p>
        <p>
          2. <code>npm run dev</code> in <code>jinx-os</code> — this window on
          port 5173.
        </p>
        <p>
          3. Talk asks the Python API ({api}) for a LiveKit token. This window
          never holds <code>LIVEKIT_API_SECRET</code>.
        </p>
      </div>

      <div className="card">
        <h2>Ask her in Talk</h2>
        <p>
          Weather, time, memory, home location, and web research stay in voice.
          They are not forms in this window.
        </p>
      </div>
    </section>
  );
}
