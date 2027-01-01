// Pure QAM preference protocol. Steam context is not capture authority.
export type Model = 'rife' | 'dualpyr';
export type GameContext = { appid: number; name: string };
export const DIAGNOSTIC_MAX_AGE_MS = 5000;
export type DiagnosticPhase = 'source_selection' | 'npu_admission' | 'synthetic_stream' | 'output_review' | 'presentation_review';
export type OwnerDiagnostic = {
  scope: 'recent_owner_report_unverified_launch';
  phase: DiagnosticPhase;
  age_ms: number;
  physical_npu_verified: false;
  generated_present_verified: false;
  runtime_active: false;
};
export type Status = {
  settings_appid: number | null;
  active_appid: null; // No independently verified active backend in v1.
  master_enabled: boolean;
  app_enabled: boolean;
  multiplier: 2;
  model: Model;
  npu_status: 'unverified' | 'unavailable';
  runtime_status: 'disabled' | 'hold';
  reason: 'no_selected_game' | 'disabled_by_master' | 'disabled_for_game' | 'backend_not_verified';
  owner_diagnostic?: OwnerDiagnostic | null;
};
function obj(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null ? value as Record<string, unknown> : null;
}
export function isAppId(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 1 && value <= 0xffffffff;
}
export function isModel(value: unknown): value is Model {
  return value === 'rife' || value === 'dualpyr';
}
// Decky @decky/ui SteamUIStore declares MainRunningAppID, MainRunningApp,
// RunningApps and IsAnyAppRunning(), SteamAppOverview appid/app_type/display_name.
// EAppType.Game == 1: refuse tools, shortcuts, unknown or ambiguous contexts.
// Never select the first running app, a library route or window title instead.
export function readRunningGame(value: unknown): GameContext | null {
  try {
    const store = obj(value);
    if (!store || typeof store.IsAnyAppRunning !== 'function' || store.IsAnyAppRunning() !== true) return null;
    const id = store.MainRunningAppID;
    const main = obj(store.MainRunningApp);
    const running = store.RunningApps;
    if (!isAppId(id) || !main || main.appid !== id || main.app_type !== 1 ||
        typeof main.display_name !== 'string' || !Array.isArray(running) || running.length > 1024) return null;
    const matches = running.filter(item => obj(item)?.appid === id);
    if (matches.length !== 1 || obj(matches[0])?.app_type !== 1 || store.MainRunningAppID !== id) return null;
    const name = main.display_name.trim().slice(0, 128);
    return {appid: id, name: name || `Steam AppID ${id}`};
  } catch {
    // Steam client internals vary and can disappear as the UI navigates.
    return null;
  }
}
function parseDiagnostic(value: unknown): OwnerDiagnostic | null {
  const d = obj(value);
  if (!d || Array.isArray(value) || Object.keys(d).sort().join(',') !==
      'age_ms,generated_present_verified,phase,physical_npu_verified,runtime_active,scope' ||
      d.scope !== 'recent_owner_report_unverified_launch' ||
      (d.phase !== 'source_selection' && d.phase !== 'npu_admission' && d.phase !== 'synthetic_stream' &&
       d.phase !== 'output_review' && d.phase !== 'presentation_review') ||
      typeof d.age_ms !== 'number' || !Number.isInteger(d.age_ms) || d.age_ms < 0 ||
      d.age_ms >= DIAGNOSTIC_MAX_AGE_MS || d.physical_npu_verified !== false ||
      d.generated_present_verified !== false || d.runtime_active !== false) return null;
  return {scope:'recent_owner_report_unverified_launch',phase:d.phase,age_ms:d.age_ms,
          physical_npu_verified:false,generated_present_verified:false,runtime_active:false};
}
export function parseStatus(value: unknown, expected: number | null): Status {
  const s = obj(value);
  if (!s || (expected !== null && !isAppId(expected)) || s.settings_appid !== expected ||
      s.active_appid !== null || typeof s.master_enabled !== 'boolean' || typeof s.app_enabled !== 'boolean' ||
      s.multiplier !== 2 || !isModel(s.model) || (s.npu_status !== 'unverified' && s.npu_status !== 'unavailable') ||
      (s.runtime_status !== 'disabled' && s.runtime_status !== 'hold')) throw new Error('Unsupported or stale Ally-FG status');
  let reason: Status['reason'];
  if (expected === null) {
    if (s.app_enabled) throw new Error('No game setting without AppID');
    reason = 'no_selected_game';
  } else if (!s.master_enabled) reason = 'disabled_by_master';
  else if (!s.app_enabled) reason = 'disabled_for_game';
  else reason = 'backend_not_verified';
  if (s.reason !== reason || s.runtime_status !== (reason === 'backend_not_verified' ? 'hold' : 'disabled'))
    throw new Error('Inconsistent Ally-FG status');
  const result: Status = {settings_appid: expected,active_appid:null,master_enabled:s.master_enabled,app_enabled:s.app_enabled,
    multiplier:2,model:s.model,npu_status:s.npu_status,runtime_status:s.runtime_status,reason};
  if (Object.prototype.hasOwnProperty.call(s,'owner_diagnostic')) {
    result.owner_diagnostic = reason === 'backend_not_verified' && result.model === 'rife' ?
      parseDiagnostic(s.owner_diagnostic) : null;
  }
  return result;
}
