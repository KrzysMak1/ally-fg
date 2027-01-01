import { PanelSection, PanelSectionRow, ToggleField, DropdownItem, ButtonItem } from '@decky/ui';
import { callable, definePlugin } from '@decky/api';
import { useEffect, useRef, useState } from 'react';
import { type GameContext, type Model, type Status, type DiagnosticPhase, DIAGNOSTIC_MAX_AGE_MS, isModel, parseStatus, readRunningGame } from './protocol';

// Exact local Decky plugin Python RPCs, no HTTP/network service, no direct
// execution/control of Gamescope. Responses remain untrusted UI data.
const getStatus = callable<[appid: number | null], unknown>('get_status');
const setGame = callable<[appid: number, enabled: boolean, multiplier: 2, model: Model], unknown>('set_game');
const setMaster = callable<[enabled: boolean, expected_appid: number | null], unknown>('set_master');

type View = { game: GameContext | null; status: Status | null; message: string | null };
function runningGame(): GameContext | null {
  try { return readRunningGame(window.SteamUIStore); }
  catch { return null; }
}
function appid(game: GameContext | null): number | null { return game?.appid ?? null; }
const reasons: Record<Status['reason'], string> = {
  no_selected_game: 'No unambiguous currently running Steam game.',
  disabled_by_master: 'Master preference is disabled.',
  disabled_for_game: 'This game preference is disabled.',
  backend_not_verified: 'Preferences saved. Real NPU/runtime admission is not verified; no generated frame is active.',
};
const diagnosticPhases: Record<DiagnosticPhase,string> = {
  source_selection:'Source-selection review',
  npu_admission:'NPU admission review',
  synthetic_stream:'Synthetic transport review',
  output_review:'Output/resource review',
  presentation_review:'Presentation review',
};
function Content() {
  const [view,setView] = useState<View>({game:null,status:null,message:null});
  const [busy,setBusy] = useState(false);
  const epoch = useRef(0);
  const inFlight = useRef(false);
  const live = useRef(false);
  const same = (g: GameContext | null) => appid(g) === appid(runningGame());

  // Serialise all RPCs and re-read actual Steam context before and after each
  // request. Ignore a late result on game switch or plugin unmount. Settings
  // are not optimistic; the backend must acknowledge a coherent preference.
  async function request(game: GameContext | null, rpc: () => Promise<unknown>) {
    if (inFlight.current || !live.current) return;
    const token = epoch.current;
    inFlight.current = true; setBusy(true);
    const publish = (next: View) => { if (live.current && epoch.current === token) setView(next); };
    try {
      if (!same(game)) { publish({game:runningGame(),status:null,message:'Running game changed. Refreshing…'}); return; }
      const requestedAt = performance.now();
      const reply = parseStatus(await rpc(), appid(game));
      if (reply.owner_diagnostic) {
        const age = reply.owner_diagnostic.age_ms + Math.ceil(Math.max(0,performance.now()-requestedAt));
        reply.owner_diagnostic = age < DIAGNOSTIC_MAX_AGE_MS ? {...reply.owner_diagnostic,age_ms:age} : null;
      }
      if (!same(game)) { publish({game:runningGame(),status:null,message:'Running game changed. Refreshing…'}); return; }
      publish({game:runningGame(),status:reply,message:null});
    } catch {
      publish({game:runningGame(),status:null,message:'Ally-FG backend unavailable or incompatible. No activation verified.'});
    } finally {
      inFlight.current=false;
      if (live.current && epoch.current === token) setBusy(false);
    }
  }
  function refresh() {
    if (inFlight.current || !live.current) return;
    const game=runningGame();
    setView(previous => appid(previous.game) === appid(game) ? previous : {game,status:null,message:null});
    void request(game, () => getStatus(appid(game)));
  }
  useEffect(() => {
    live.current=true; ++epoch.current;
    setBusy(false); refresh();
    const poll=window.setInterval(refresh,2000);
    return () => { live.current=false; ++epoch.current; window.clearInterval(poll); };
  },[]);

  useEffect(() => {
    const observed = view.status;
    if (!observed?.owner_diagnostic) return;
    const timer=window.setTimeout(() => setView(previous =>
      previous.status === observed ? {...previous,status:{...observed,owner_diagnostic:null}} : previous),
      Math.max(0,DIAGNOSTIC_MAX_AGE_MS-observed.owner_diagnostic.age_ms));
    return () => window.clearTimeout(timer);
  },[view.status]);

  const status=view.status;
  const gameReady=Boolean(status && view.game && status.settings_appid===view.game.appid);
  function masterChanged(enabled:boolean) {
    if (!status || inFlight.current || typeof enabled!=='boolean') return;
    void request(view.game, () => setMaster(enabled,appid(view.game)));
  }
  function gameChanged(enabled:boolean, model:Model) {
    if (!gameReady || !view.game || inFlight.current || typeof enabled!=='boolean' || !isModel(model)) return;
    const id=view.game.appid;
    void request(view.game, () => setGame(id,enabled,2,model));
  }
  return <>
    <PanelSection title="Ally-FG / Steam game">
      <PanelSectionRow><div>{view.game ? `${view.game.name} (AppID ${view.game.appid})` : 'No exact running Steam game selected'}</div></PanelSectionRow>
      <PanelSectionRow><ToggleField label="Master preference" description="Global permission only; never captures the desktop or all games" checked={status?.master_enabled ?? false} disabled={!status || busy} onChange={masterChanged}/></PanelSectionRow>
      <PanelSectionRow><ToggleField label="Enable for this game" description="Saves a preference for this exact AppID" checked={gameReady ? status!.app_enabled : false} disabled={!gameReady || busy} onChange={enabled=>gameChanged(enabled,status?.model ?? 'rife')}/></PanelSectionRow>
      <PanelSectionRow><DropdownItem label="Model preference" description="RIFE portable export; original DualPyr Linux contexts remain unqualified" selectedOption={status?.model ?? 'rife'} disabled={!gameReady || busy} rgOptions={[{data:'rife',label:'RIFE — portable candidate'},{data:'dualpyr',label:'DualPyr — no qualified Linux model'}]} onChange={option=>{if(status&&gameReady&&isModel(option.data))gameChanged(status.app_enabled,option.data);}}/></PanelSectionRow>
      <PanelSectionRow><div>Frame multiplier policy: 2× only (configured; not measured)</div></PanelSectionRow>
    </PanelSection>
    <PanelSection title="Runtime status">
      <PanelSectionRow><div>{status ? `FG: ${status.runtime_status === 'hold' ? 'HOLD — inactive' : 'Disabled'}` : 'FG: not verified'}</div></PanelSectionRow>
      <PanelSectionRow><div>NPU: {status?.npu_status === 'unavailable' ? 'Unavailable' : 'Unverified'}</div></PanelSectionRow>
      <PanelSectionRow><div>{status?.owner_diagnostic ? `Recent owner report: ${diagnosticPhases[status.owner_diagnostic.phase]} (not verified current launch)` : 'No fresh matching owner diagnostic report.'}</div></PanelSectionRow>
      <PanelSectionRow><div>{view.message ?? (status ? reasons[status.reason] : 'Reading local preferences…')}</div></PanelSectionRow>
      <PanelSectionRow><ButtonItem disabled={busy} onClick={refresh}>Refresh status</ButtonItem></PanelSectionRow>
    </PanelSection>
  </>;
}

export default definePlugin(() => ({
  name:'Ally-FG', titleView:<div>Ally-FG</div>, content:<Content/>, icon:<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/></svg>,
}));
