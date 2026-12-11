/** Types for Elias (Navegante) browser endpoints: /api/browser/*. */

export interface TravelerProfile {
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  /** AAAA-MM-DD */
  birth_date: string;
  nationality: string;
  /** IATA code, e.g. MAD */
  home_airport: string;
  /** ISO 4217, e.g. EUR */
  preferred_currency: string;
  notes: string;
}

export const EMPTY_TRAVELER_PROFILE: TravelerProfile = {
  first_name: "",
  last_name: "",
  email: "",
  phone: "",
  birth_date: "",
  nationality: "",
  home_airport: "",
  preferred_currency: "",
  notes: "",
};

export interface TravelerProfileResponse {
  profile: TravelerProfile;
  status?: string;
}

export interface BrowserSessionStatus {
  session_id: string;
  tabs: number;
  urls: string[];
  current_url: string;
  awaiting_user: boolean;
  handoff_summary: string;
  handoff_at: string;
  idle_sec: number;
  has_screenshot: boolean;
}

export interface BrowserStatus {
  enabled: boolean;
  mode: "playwright" | "mock" | "unavailable" | string;
  installed: boolean;
  running: boolean;
  tabs: number;
  current_url: string;
  current_host: string;
  awaiting_user: boolean;
  active_session_id: string;
  sessions: BrowserSessionStatus[];
  idle_timeout_sec: number;
  memory_mb: number | null;
  memory_note: string;
  last_error: string;
}
