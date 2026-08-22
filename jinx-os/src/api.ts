export type CapabilityKind = "computer" | "home_assistant" | "background";

export type CapabilityRecord = {
  kind: CapabilityKind;
  enabled: boolean;
  settings: Record<string, unknown>;
};

export type CapabilitiesResponse = {
  ok: boolean;
  dashboard?: string;
  capabilities?: CapabilityRecord[];
  error?: string;
  message?: string;
};

export type TokenResponse = {
  ok: boolean;
  token?: string;
  url?: string;
  room?: string;
  agent_name?: string;
  error?: string;
};

export async function fetchCapabilities(): Promise<CapabilitiesResponse> {
  const res = await fetch("/api/capabilities");
  return res.json();
}

export async function saveCapabilities(body: Record<string, unknown>) {
  const res = await fetch("/api/capabilities", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return res.json() as Promise<CapabilitiesResponse>;
}

export async function fetchLiveKitToken(): Promise<TokenResponse> {
  const res = await fetch("/api/livekit/token", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      identity: "vander",
      name: "Vander",
      room: "jinx_voice_room",
    }),
  });
  return res.json();
}
