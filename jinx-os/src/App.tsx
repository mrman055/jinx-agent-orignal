import { useState } from "react";
import { Capabilities } from "./screens/Capabilities";
import { Connect } from "./screens/Connect";
import { Talk } from "./screens/Talk";

type Screen = "talk" | "pc" | "connect";

export default function App() {
  const [screen, setScreen] = useState<Screen>("talk");

  return (
    <div className="app">
      <aside className="sidebar">
        <p className="brand">Jinx</p>
        <p className="brand-sub">Vander’s companion</p>
        <nav className="nav">
          <button
            className={screen === "talk" ? "active" : ""}
            onClick={() => setScreen("talk")}
          >
            Talk
          </button>
          <button
            className={screen === "pc" ? "active" : ""}
            onClick={() => setScreen("pc")}
          >
            PC and devices
          </button>
          <button
            className={screen === "connect" ? "active" : ""}
            onClick={() => setScreen("connect")}
          >
            How it connects
          </button>
        </nav>
      </aside>
      <main className="main">
        {screen === "talk" ? <Talk /> : null}
        {screen === "pc" ? <Capabilities /> : null}
        {screen === "connect" ? <Connect /> : null}
      </main>
    </div>
  );
}
