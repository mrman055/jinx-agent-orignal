import { FolderOpen, House, Mic, Plug, Radio, Timer } from "lucide-react";
import { useState } from "react";
import { Apps } from "./screens/Apps";
import { Computer } from "./screens/Computer";
import { Home } from "./screens/Home";
import { Jobs } from "./screens/Jobs";
import { Status } from "./screens/Status";
import { Talk } from "./screens/Talk";

type Screen = "talk" | "pc" | "home" | "apps" | "jobs" | "status";

const NAV: { id: Screen; label: string; hint: string; icon: typeof Mic }[] = [
  { id: "talk", label: "Talk", hint: "Voice with Jinx", icon: Mic },
  { id: "pc", label: "PC", hint: "Folders and files", icon: FolderOpen },
  { id: "home", label: "Home", hint: "Home Assistant", icon: House },
  { id: "apps", label: "Apps", hint: "Gmail, Spotify, more", icon: Plug },
  { id: "jobs", label: "Jobs", hint: "Background and reminders", icon: Timer },
  { id: "status", label: "Status", hint: "What is ready", icon: Radio },
];

export default function App() {
  const [screen, setScreen] = useState<Screen>("talk");

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand-block">
          <p className="brand">Jinx</p>
          <p className="brand-sub">Vander’s companion</p>
        </div>
        <nav className="nav">
          {NAV.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                className={screen === item.id ? "active" : ""}
                onClick={() => setScreen(item.id)}
              >
                <Icon size={18} strokeWidth={1.75} />
                <span>
                  <strong>{item.label}</strong>
                  <em>{item.hint}</em>
                </span>
              </button>
            );
          })}
        </nav>
      </aside>
      <main className="main">
        {screen === "talk" ? <Talk /> : null}
        {screen === "pc" ? <Computer /> : null}
        {screen === "home" ? <Home /> : null}
        {screen === "apps" ? <Apps /> : null}
        {screen === "jobs" ? <Jobs /> : null}
        {screen === "status" ? <Status /> : null}
      </main>
    </div>
  );
}
