import "@livekit/components-styles";
import { useEffect, useState } from "react";
import {
  BarVisualizer,
  LiveKitRoom,
  RoomAudioRenderer,
  useVoiceAssistant,
} from "@livekit/components-react";
import { fetchLiveKitToken } from "../api";

export function Talk() {
  const [token, setToken] = useState("");
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function connect() {
    setError("");
    setBusy(true);
    try {
      const data = await fetchLiveKitToken();
      if (!data.ok || !data.token || !data.url) {
        throw new Error(
          data.error ||
            "Could not mint a LiveKit token. Start Jinx with uv run python src/agent.py dev",
        );
      }
      setToken(data.token);
      setUrl(data.url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Connect failed.");
    } finally {
      setBusy(false);
    }
  }

  function disconnect() {
    setToken("");
    setUrl("");
  }

  if (token && url) {
    return (
      <LiveKitRoom
        serverUrl={url}
        token={token}
        connect
        audio
        onDisconnected={disconnect}
      >
        <RoomAudioRenderer />
        <TalkingHud onLeave={disconnect} />
      </LiveKitRoom>
    );
  }

  return (
    <section className="talk-stage">
      <h1>Talk</h1>
      <p className="lede">
        This window joins the same LiveKit room as Python Jinx (
        <code>Jinx_3932</code>). Start her with{" "}
        <code>uv run python src/agent.py dev</code>, then connect.
      </p>
      <div className="orb" aria-hidden="true" />
      <div className="talk-actions">
        <button className="primary" onClick={connect} disabled={busy}>
          {busy ? "Connecting…" : "Talk to Jinx"}
        </button>
      </div>
      {error ? <p className="status bad">{error}</p> : null}
    </section>
  );
}

function TalkingHud({ onLeave }: { onLeave: () => void }) {
  const { state, audioTrack } = useVoiceAssistant();
  const [label, setLabel] = useState("connecting");

  useEffect(() => {
    setLabel(state || "listening");
  }, [state]);

  return (
    <section className="talk-stage">
      <h1>Talk</h1>
      <p className="lede">Jinx is in the room. Speak normally. Leave when you are done.</p>
      <div className="orb live" aria-hidden="true" />
      <div className="card visualizer">
        <h2>{label}</h2>
        <BarVisualizer
          state={state}
          barCount={18}
          trackRef={audioTrack}
          style={{ height: 88 }}
        />
      </div>
      <div className="talk-actions">
        <button className="ghost" onClick={onLeave}>
          Leave
        </button>
      </div>
    </section>
  );
}
