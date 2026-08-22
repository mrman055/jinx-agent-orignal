import { useEffect, useState } from "react";
import { fetchCapabilities, type CapabilityRecord } from "../api";

export function Connect() {
  const [caps, setCaps] = useState<CapabilityRecord[]>([]);
  const [dashboard, setDashboard] = useState("http://127.0.0.1:8788");

  useEffect(() => {
    void fetchCapabilities()
      .then((data) => {
        setCaps(data.capabilities || []);
        if (data.dashboard) setDashboard(data.dashboard);
      })
      .catch(() => undefined);
  }, []);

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
      <h1>How it connects</h1>
      <p className="lede">
        This UI is the window. Python Jinx is the voice. They meet in a LiveKit
        Cloud room. Gmail and Spotify stay on the agent through Composio — they
        are not configured in this page.
      </p>
      <div className="chips">
        {chip("computer", "PC")}
        {chip("home_assistant", "Home Assistant")}
        {chip("background", "Background jobs")}
      </div>
      <div className="card">
        <h2>Local loop</h2>
        <p>
          1. <code>uv run python src/agent.py dev</code> — Jinx waits in LiveKit
          Cloud as <code>Jinx_3932</code>.
        </p>
        <p>
          2. <code>npm run dev</code> in <code>jinx-os</code> — this window on
          port 5173.
        </p>
        <p>
          3. Talk mints a token from {dashboard} and joins{" "}
          <code>jinx_voice_room</code>. Jinx is dispatched into that room.
        </p>
      </div>
    </section>
  );
}
