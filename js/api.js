// =====================================================================
// api.js - the only door between the pages and the data
//
// Every function calls the backend (backend/app.py), which runs it on a
// MariaDB connection opened as the logged-in user:
//   reads   -> the views in sql/04_views.sql
//   writes  -> the procedures in sql/05_procedures.sql
//   sign-up -> register_user(), called by the forge_registrar account
// Errors come back with MariaDB's own message (for example a procedure's
// SIGNAL), so the pages show exactly what the database refused and why.
// =====================================================================

// The demo accounts created by sql/03_accounts.sql (shown on the login page)
const DEMO_ACCOUNTS = [
  { username: "gm_vesemir", password: "demo-vesemir-2026" },
  { username: "player_ciri", password: "demo-ciri-2026" },
  { username: "player_lambert", password: "demo-lambert-2026" },
  { username: "outsider_zoltan", password: "demo-zoltan-2026" },
];

async function request(method, path, data) {
  const options = { method, credentials: "same-origin", headers: {} };
  if (data !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(data);
  }
  let res;
  try {
    res = await fetch(`/api${path}`, options);
  } catch {
    throw new Error("Can't reach the server");
  }
  const payload = await res.json().catch(() => null);
  if (!res.ok) {
    // logged out (or the session expired): back to the login page, unless already there
    const onHome = /(^|\/)(index\.html)?$/.test(location.pathname);
    if (res.status === 401 && !onHome && !path.startsWith("/login") && !path.startsWith("/signup")) {
      location.href = "index.html";
    }
    throw new Error(payload?.error || `Request failed (${res.status})`);
  }
  return payload;
}

const get = (path) => request("GET", path);
const post = (path, data = {}) => request("POST", path, data);

// ---------------------------------------------------------------- auth
export const signup = (username, password) => post("/signup", { username, password });
export const login = (username, password) => post("/login", { username, password });
export const logout = () => post("/logout");
export const getMe = () => get("/me");
export const demoAccounts = () => DEMO_ACCOUNTS.map((a) => ({ ...a }));

// ---------------------------------------------------------------- reads (views)
export const getMySessions = () => get("/sessions");                              // my_sessions
export async function getMySessionByCode(code) {
  const sessions = await getMySessions();
  return sessions.find((s) => s.join_code === String(code || "").toUpperCase()) || null;
}
export const getPartyMembers = (sessionId) => get(`/sessions/${sessionId}/members`);       // party_members
export const getPartyCharacters = (sessionId) => get(`/sessions/${sessionId}/characters`); // party_characters
export const getFullCharacter = (charId) => get(`/characters/${charId}`);        // full_<game>_characters, or null
export const getPublicCharacter = (charId) => get(`/characters/${charId}/public`);
export const getWitcherSkills = (charId) => get(`/characters/${charId}/witcher-skills`);
export const getVtmSkills = (charId) => get(`/characters/${charId}/vtm-skills`);
export const getVtmDisciplines = (charId) => get(`/characters/${charId}/vtm-disciplines`);
export const getCyberpunkSkills = (charId) => get(`/characters/${charId}/cyberpunk-skills`);

// ---------------------------------------------------------------- writes (procedures)
export const createSession = (name, gameType) => post("/sessions", { name, game_type: gameType });
export const joinSession = (code) => post("/sessions/join", { code });

export const createWitcherCharacter = (c) => post("/characters/witcher", c);
export const setWitcherSkill = (charId, skill, level) =>
  post(`/characters/${charId}/witcher-skills`, { skill, level });

export const VTM_ATTRIBUTES = ["strength", "dexterity", "stamina", "charisma", "manipulation",
  "composure", "intelligence", "wits", "resolve"];
export const createVtmCharacter = (c) => post("/characters/vtm", c);
export const setVtmSkill = (charId, skill, level, specialty = null) =>
  post(`/characters/${charId}/vtm-skills`, { skill, level, specialty });
export const setVtmDiscipline = (charId, discipline, level) =>
  post(`/characters/${charId}/vtm-disciplines`, { discipline, level });

export const CP_STATS = ["int", "ref", "tech", "cool", "attr", "luck", "ma", "body", "emp"];
export const createCyberpunkCharacter = (c) => post("/characters/cyberpunk", c);
export const setCyberpunkSkill = (charId, skill, level) =>
  post(`/characters/${charId}/cyberpunk-skills`, { skill, level });
export const setCyberpunkVisibility = (charId, showName, showHandle) =>
  post(`/characters/${charId}/name-visibility`, { show_name: showName, show_handle: showHandle });

export const setLoreVisible = (charId, visible) => post(`/characters/${charId}/lore-visible`, { visible });
