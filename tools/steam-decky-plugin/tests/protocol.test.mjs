import test from 'node:test';
import assert from 'node:assert/strict';
import { readRunningGame, parseStatus, isAppId } from '../dist-test/protocol.js';
const game = {appid: 620, display_name: 'Portal 2', app_type: 1};
const store = {MainRunningAppID: 620, MainRunningApp: game, RunningApps: [game], IsAnyAppRunning: () => true};
const configured = {settings_appid:620, active_appid:null, master_enabled:true, app_enabled:true, multiplier:2, model:'rife', npu_status:'unverified', runtime_status:'hold', reason:'backend_not_verified'};
test('requires exact currently running Steam Game and never guesses from list', () => {
  assert.deepEqual(readRunningGame(store), {appid:620,name:'Portal 2'});
  for(const candidate of [null, {}, {...store,MainRunningAppID:undefined}, {...store,MainRunningAppID:'620'}, {...store,MainRunningAppID:621}, {...store,RunningApps:[]}, {...store,RunningApps:[game,game]}, {...store,IsAnyAppRunning:()=>false}, {...store,MainRunningApp:{...game,app_type:2}}, {...store,MainRunningApp:{...game,app_type:1073741824}}]) assert.equal(readRunningGame(candidate),null);
  assert.equal(readRunningGame({get MainRunningAppID(){throw new Error('Steam not available')}}),null);
  let calls=0; assert.equal(readRunningGame({...store,get MainRunningAppID(){return ++calls===1?620:621}}),null);
  assert.equal(isAppId(0),false);assert.equal(isAppId(4294967296),false);assert.equal(isAppId(4294967295),true);
});
test('only coherent matching disabled/HOLD preferences, never fabricate activation', () => {
  assert.deepEqual(parseStatus(configured,620),configured);
  const disabled={...configured,master_enabled:false,runtime_status:'disabled',reason:'disabled_by_master'};
  assert.deepEqual(parseStatus(disabled,620),disabled);
  const gameDisabled={...configured,app_enabled:false,runtime_status:'disabled',reason:'disabled_for_game'};
  assert.deepEqual(parseStatus(gameDisabled,620),gameDisabled);
  const none={...configured,settings_appid:null,app_enabled:false,runtime_status:'disabled',reason:'no_selected_game'};
  assert.deepEqual(parseStatus(none,null),none);
  for(const invalid of [{...configured,settings_appid:621},{...configured,active_appid:620},{...configured,runtime_status:'active'},{...configured,npu_status:'verified'},{...configured,model:'other'},{...configured,multiplier:3},{...configured,master_enabled:'true'},{...configured,runtime_status:'disabled'},{...configured,reason:'garbage'}]) assert.throws(()=>parseStatus(invalid,620));
});

test('actual companion Python backend status schema matches frontend parser', async () => {
  const {spawnSync} = await import('node:child_process');
  // Pure status serialization from backend source only. No Decky import,
  // settings file, subprocess/model/device/capture activity in that backend.
  const run = spawnSync('python3',['-B','-c', `import json, main
D=main.defaults()
cases=[]
for master in (False,True):
 for enabled in (False,True):
  for model in main.MODELS:
   D['master_enabled']=master;D['games']['620']=main.game(enabled,2,model)
   cases.append(main.status(D,620));cases.append(main.status(D,None))
print(json.dumps(cases))`],{cwd:new URL('..',import.meta.url),encoding:'utf8'});
  assert.equal(run.status,0,run.stderr);
  const scenarios=JSON.parse(run.stdout);assert.equal(scenarios.length,16);
  for(const raw of scenarios) assert.deepEqual(parseStatus(raw,raw.settings_appid),raw);
});

test('optional owner report is bounded historical diagnostics only', () => {
  const d={scope:'recent_owner_report_unverified_launch',phase:'npu_admission',age_ms:10,
    physical_npu_verified:false,generated_present_verified:false,runtime_active:false};
  const valid=parseStatus({...configured,owner_diagnostic:d},620);
  assert.deepEqual(valid.owner_diagnostic,d);
  assert.equal(valid.active_appid,null);assert.equal(valid.runtime_status,'hold');
  for(const malformed of [{...d,scope:'current_launch'}, {...d,phase:'active'}, {...d,age_ms:5000},
      {...d,age_ms:-1}, {...d,physical_npu_verified:true}, {...d,generated_present_verified:true},
      {...d,runtime_active:true}, {...d,appid:620}, [], 'active']) {
    assert.equal(parseStatus({...configured,owner_diagnostic:malformed},620).owner_diagnostic,null);
  }
  assert.equal(parseStatus({...configured,model:'dualpyr',owner_diagnostic:d},620).owner_diagnostic,null);
  assert.equal(parseStatus({...configured,master_enabled:false,runtime_status:'disabled',
    reason:'disabled_by_master',owner_diagnostic:d},620).owner_diagnostic,null);
});
