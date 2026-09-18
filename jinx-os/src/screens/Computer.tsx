import { useEffect, useState } from "react";
import { fetchCapabilities, saveCapabilities } from "../api";

export function Computer() {
  const [computerOn, setComputerOn] = useState(false);
  const [paths, setPaths] = useState("");
  const [apps, setApps] = useState("");
  const [status, setStatus] = useState("");
  const [ok, setOk] = useState(false);

  useEffect(() => {
    void reload();
  }, []);

  async function reload() {
    try {
      const data = await fetchCapabilities();
      const computer = (data.capabilities || []).find((item) => item.kind === "computer");
      if (computer) {
        setComputerOn(!!computer.enabled);
        const savedPaths = computer.settings.allowed_paths;
        const savedApps = computer.settings.allowed_apps;
        setPaths(Array.isArray(savedPaths) ? savedPaths.join("\n") : "");
        setApps(Array.isArray(savedApps) ? savedApps.join(", ") : "");
      }
      setOk(true);
      setStatus("Loaded the folders Jinx already has.");
    } catch {
      setOk(false);
      setStatus("Nothing saved yet, or Jinx is not running.");
    }
  }

  async function save() {
    const allowedPaths = paths
      .split(/[\n;]+/)
      .map((item) => item.trim())
      .filter(Boolean);
    if (computerOn && !allowedPaths.length) {
      setOk(false);
      setStatus("Add at least one folder before enabling PC access.");
      return;
    }
    try {
      const data = await saveCapabilities({
        computer: {
          enabled: computerOn,
          allowed_paths: allowedPaths,
          allowed_apps: apps
            .split(/[,;]+/)
            .map((item) => item.trim())
            .filter(Boolean),
        },
      });
      setOk(!!data.ok);
      setStatus(
        data.ok
          ? data.message || "Saved. Ask Jinx — she can use these folders now."
          : data.error || "Save failed.",
      );
    } catch {
      setOk(false);
      setStatus("Could not reach Jinx. Start her with uv run python src/agent.py dev");
    }
  }

  return (
    <section>
      <h1>PC</h1>
      <p className="lede">
        Register folders here. Jinx will not take paths over voice. After this
        is on, you can ask her to copy, move, rename, or delete files inside
        these folders — including another drive if that folder is listed too.
      </p>

      <div className="card">
        <h2>Allowed folders</h2>
        <div className="row">
          <input
            id="computer-on"
            type="checkbox"
            checked={computerOn}
            onChange={(event) => setComputerOn(event.target.checked)}
          />
          <label htmlFor="computer-on">Enable PC access</label>
        </div>
        <label htmlFor="paths">Folders (one per line)</label>
        <textarea
          id="paths"
          value={paths}
          onChange={(event) => setPaths(event.target.value)}
          placeholder={"C:\\Users\\You\\Documents\\JinxWorkspace"}
        />
        <label htmlFor="apps">Allowed apps (optional)</label>
        <input
          id="apps"
          type="text"
          value={apps}
          onChange={(event) => setApps(event.target.value)}
          placeholder="notepad, calc"
        />
      </div>

      <div className="card">
        <h2>What she can do on those folders</h2>
        <div className="chips">
          <span className="chip">list</span>
          <span className="chip">read</span>
          <span className="chip">copy</span>
          <span className="chip">move</span>
          <span className="chip">rename</span>
          <span className="chip">delete</span>
          <span className="chip">open</span>
        </div>
        <p className="hint">
          Destructive work still needs a spoken yes. Secret files like{" "}
          <code>.env</code> stay blocked. She will tell you when a file job is
          done.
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
