import { useEffect, useState } from "react";
import { fetchCapabilities, saveCapabilities } from "../api";

export function Capabilities() {
  const [computerOn, setComputerOn] = useState(false);
  const [paths, setPaths] = useState("");
  const [apps, setApps] = useState("");
  const [haOn, setHaOn] = useState(false);
  const [haUrl, setHaUrl] = useState("");
  const [haToken, setHaToken] = useState("");
  const [haDomains, setHaDomains] = useState(
    "light, switch, scene, climate, fan, cover",
  );
  const [bgOn, setBgOn] = useState(true);
  const [status, setStatus] = useState("");
  const [ok, setOk] = useState(false);

  useEffect(() => {
    void reload();
  }, []);

  async function reload() {
    try {
      const data = await fetchCapabilities();
      const byKind = Object.fromEntries(
        (data.capabilities || []).map((item) => [item.kind, item]),
      );
      const computer = byKind.computer;
      if (computer) {
        setComputerOn(!!computer.enabled);
        const savedPaths = computer.settings.allowed_paths;
        const savedApps = computer.settings.allowed_apps;
        setPaths(Array.isArray(savedPaths) ? savedPaths.join("\n") : "");
        setApps(Array.isArray(savedApps) ? savedApps.join(", ") : "");
      }
      const ha = byKind.home_assistant;
      if (ha) {
        setHaOn(!!ha.enabled);
        setHaUrl(String(ha.settings.url || ""));
        const domains = ha.settings.allowed_domains;
        if (Array.isArray(domains) && domains.length) {
          setHaDomains(domains.join(", "));
        }
      }
      const bg = byKind.background;
      if (bg) setBgOn(!!bg.enabled);
      setOk(true);
      setStatus("Loaded what Jinx already has.");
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
    const body = {
      computer: {
        enabled: computerOn,
        allowed_paths: allowedPaths,
        allowed_apps: apps
          .split(/[,;]+/)
          .map((item) => item.trim())
          .filter(Boolean),
      },
      home_assistant: {
        enabled: haOn,
        url: haUrl.trim(),
        token: haToken.trim(),
        allowed_domains: haDomains
          .split(/[,;]+/)
          .map((item) => item.trim())
          .filter(Boolean),
      },
      background: { enabled: bgOn },
    };
    try {
      const data = await saveCapabilities(body);
      setOk(!!data.ok);
      setStatus(
        data.ok
          ? data.message || "Saved. Ask Jinx — she can see this now."
          : data.error || "Save failed.",
      );
      if (data.ok) setHaToken("");
    } catch {
      setOk(false);
      setStatus("Could not reach Jinx. Start her with uv run python src/agent.py dev");
    }
  }

  return (
    <section>
      <h1>PC and devices</h1>
      <p className="lede">
        Register folders and Home Assistant here. Jinx will not take paths or
        tokens over voice. Copy/move/delete/rename only work inside the folders
        you list, including another drive if that folder is listed too.
      </p>

      <div className="card">
        <h2>PC access</h2>
        <div className="row">
          <input
            id="computer-on"
            type="checkbox"
            checked={computerOn}
            onChange={(event) => setComputerOn(event.target.checked)}
          />
          <label htmlFor="computer-on" style={{ margin: 0 }}>
            Enable PC access
          </label>
        </div>
        <label htmlFor="paths">Allowed folders (one per line)</label>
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
        <h2>Home Assistant</h2>
        <div className="row">
          <input
            id="ha-on"
            type="checkbox"
            checked={haOn}
            onChange={(event) => setHaOn(event.target.checked)}
          />
          <label htmlFor="ha-on" style={{ margin: 0 }}>
            Enable Home Assistant
          </label>
        </div>
        <label htmlFor="ha-url">URL</label>
        <input
          id="ha-url"
          type="text"
          value={haUrl}
          onChange={(event) => setHaUrl(event.target.value)}
          placeholder="http://homeassistant.local:8123"
        />
        <label htmlFor="ha-token">Long-lived access token</label>
        <input
          id="ha-token"
          type="password"
          autoComplete="off"
          value={haToken}
          onChange={(event) => setHaToken(event.target.value)}
        />
        <label htmlFor="ha-domains">Allowed domains</label>
        <input
          id="ha-domains"
          type="text"
          value={haDomains}
          onChange={(event) => setHaDomains(event.target.value)}
        />
      </div>

      <div className="card">
        <h2>Background jobs</h2>
        <div className="row">
          <input
            id="bg-on"
            type="checkbox"
            checked={bgOn}
            onChange={(event) => setBgOn(event.target.checked)}
          />
          <label htmlFor="bg-on" style={{ margin: 0 }}>
            Allow background research
          </label>
        </div>
      </div>

      <button className="primary" type="button" onClick={() => void save()}>
        Save for Jinx
      </button>
      <button className="ghost" type="button" onClick={() => void reload()}>
        Reload saved
      </button>
      <p className={`status ${ok ? "ok" : "bad"}`}>{status}</p>
    </section>
  );
}
