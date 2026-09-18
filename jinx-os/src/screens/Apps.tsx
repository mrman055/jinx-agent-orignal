import { useEffect, useState } from "react";
import { fetchStatus } from "../api";

export function Apps() {
  const [configured, setConfigured] = useState(false);
  const [labels, setLabels] = useState<string[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    void fetchStatus()
      .then((data) => {
        setConfigured(!!data.apps?.composio_configured);
        setLabels(data.apps?.labels || []);
      })
      .catch(() => setError("Start Jinx to see which apps are loaded."));
  }, []);

  return (
    <section>
      <h1>Apps</h1>
      <p className="lede">
        Gmail, Spotify, WhatsApp, GitHub, and Calendar stay on Python Jinx
        through Composio. They are not wired in this window. Connect the account
        in Composio, keep <code>COMPOSIO_MCP_URL</code> in <code>.env.local</code>
        , then ask Jinx in Talk.
      </p>

      <div className="card">
        <h2>Loaded this session</h2>
        {error ? <p className="status bad">{error}</p> : null}
        <p className="hint">
          Composio: {configured ? "configured" : "not configured on this run"}
        </p>
        <div className="chips">
          {labels.length ? (
            labels.map((label) => (
              <span key={label} className="chip ready">
                {label} · ready
              </span>
            ))
          ) : (
            <p className="hint">
              {configured
                ? "Composio is on. Ask Jinx in Talk — this window will not invent app names."
                : "No apps reported. Start Jinx with COMPOSIO_MCP_URL set."}
            </p>
          )}
        </div>
      </div>

      <div className="card">
        <h2>How to use them</h2>
        <p>
          In Talk, ask Jinx to check mail, play a track, or send a message. She
          switches to Apps mode herself. Do not paste API keys here.
        </p>
      </div>
    </section>
  );
}
