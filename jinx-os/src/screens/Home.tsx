import { useEffect, useState } from "react";
import { fetchCapabilities, saveCapabilities } from "../api";

export function Home() {
  const [haOn, setHaOn] = useState(false);
  const [haUrl, setHaUrl] = useState("");
  const [haToken, setHaToken] = useState("");
  const [haDomains, setHaDomains] = useState(
    "light, switch, scene, climate, fan, cover",
  );
  const [status, setStatus] = useState("");
  const [ok, setOk] = useState(false);

  useEffect(() => {
    void reload();
  }, []);

  async function reload() {
    try {
      const data = await fetchCapabilities();
      const ha = (data.capabilities || []).find(
        (item) => item.kind === "home_assistant",
      );
      if (ha) {
        setHaOn(!!ha.enabled);
        setHaUrl(String(ha.settings.url || ""));
        const domains = ha.settings.allowed_domains;
        if (Array.isArray(domains) && domains.length) {
          setHaDomains(domains.join(", "));
        }
      }
      setOk(true);
      setStatus("Loaded Home Assistant settings.");
    } catch {
      setOk(false);
      setStatus("Nothing saved yet, or Jinx is not running.");
    }
  }

  async function save() {
    try {
      const data = await saveCapabilities({
        home_assistant: {
          enabled: haOn,
          url: haUrl.trim(),
          token: haToken.trim(),
          allowed_domains: haDomains
            .split(/[,;]+/)
            .map((item) => item.trim())
            .filter(Boolean),
        },
      });
      setOk(!!data.ok);
      setStatus(
        data.ok
          ? data.message || "Saved. Ask Jinx to use the house now."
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
      <h1>Home</h1>
      <p className="lede">
        Paste the Home Assistant URL and a long-lived token here. Jinx will not
        take that token over voice. Listing device state is fine; turning things
        on still needs a spoken yes.
      </p>

      <div className="card">
        <h2>Home Assistant</h2>
        <div className="row">
          <input
            id="ha-on"
            type="checkbox"
            checked={haOn}
            onChange={(event) => setHaOn(event.target.checked)}
          />
          <label htmlFor="ha-on">Enable Home Assistant</label>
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
