import { useEffect, useState } from "react";
import { fetchCapabilities, saveCapabilities } from "../api";

export function Jobs() {
  const [bgOn, setBgOn] = useState(true);
  const [status, setStatus] = useState("");
  const [ok, setOk] = useState(false);

  useEffect(() => {
    void reload();
  }, []);

  async function reload() {
    try {
      const data = await fetchCapabilities();
      const bg = (data.capabilities || []).find((item) => item.kind === "background");
      if (bg) setBgOn(!!bg.enabled);
      setOk(true);
      setStatus("Loaded background-job setting.");
    } catch {
      setOk(false);
      setStatus("Nothing saved yet, or Jinx is not running.");
    }
  }

  async function save() {
    try {
      const data = await saveCapabilities({ background: { enabled: bgOn } });
      setOk(!!data.ok);
      setStatus(
        data.ok
          ? data.message || "Saved. Jinx can start background research."
          : data.error || "Save failed.",
      );
    } catch {
      setOk(false);
      setStatus("Could not reach Jinx. Start her with uv run python src/agent.py dev");
    }
  }

  return (
    <section>
      <h1>Jobs</h1>
      <p className="lede">
        Longer research can finish in the background. Reminders are spoken —
        ask Jinx to remember something for later. When a job is done, she tells
        you.
      </p>

      <div className="card">
        <h2>Background research</h2>
        <div className="row">
          <input
            id="bg-on"
            type="checkbox"
            checked={bgOn}
            onChange={(event) => setBgOn(event.target.checked)}
          />
          <label htmlFor="bg-on">Allow background research</label>
        </div>
        <p className="hint">
          In Talk: “look this up and tell me when you are done.” She starts the
          job and keeps talking.
        </p>
      </div>

      <div className="card">
        <h2>Reminders</h2>
        <p>
          Ask her in Talk to set, list, or cancel a reminder. They survive
          hanging up. There is no separate reminder calendar in this window.
        </p>
      </div>

      <div className="actions">
        <button className="primary" type="button" onClick={() => void save()}>
          Save for Jinx
        </button>
        <button className="ghost" type="button" onClick={() => void reload()}>
          Reload saved
        </button>
      </div>
      <p className={`status ${ok ? "ok" : "bad"}`}>{status}</p>
    </section>
  );
}
