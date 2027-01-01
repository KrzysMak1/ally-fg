// Test the actual trusted local Rollup output, not a live Decky/Steam client.
// This controlled VM is a fixture, not a sandbox for untrusted JavaScript.
import { readFile } from 'node:fs/promises';
import { createContext, SourceTextModule } from 'node:vm';
import { test } from 'node:test';
import assert from 'node:assert/strict';

const emitted = await readFile(new URL('../dist/index.js',import.meta.url), 'utf8');
assert.ok(emitted.length > 0 && emitted.length < 1_000_000, 'bounded built entrypoint required');
const init = '__DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit';
const app = id => ({appid:id,app_type:1,display_name:'Neutral fixture game'});
const status = (id, master=false, enabled=false) => ({
  settings_appid:id, active_appid:null, master_enabled:master, app_enabled:enabled,
  multiplier:2, model:'rife', npu_status:'unverified',
  reason:id===null?'no_selected_game':!master?'disabled_by_master':!enabled?'disabled_for_game':'backend_not_verified',
  runtime_status:master&&enabled&&id!==null?'hold':'disabled', owner_diagnostic:null,
});
const flush = () => new Promise(resolve=>setImmediate(resolve));

async function fixture({apiVersion=2, loader=true}={}) {
  const calls=[], registrations=[], connections=[], writes=[];
  const timers=new Map(), slots=[];
  let nextTimer=0, hook=0, pendingEffects=[], mounted=true, id=null;
  let getReply=(requested)=>status(requested);
  let master=false, enabled=false;
  const timer = (kind,cb)=>{const key=++nextTimer; timers.set(key,{kind,cb});return key;};
  const window = {
    SteamUIStore:{
      IsAnyAppRunning:()=>id!==null,
      get MainRunningAppID(){return id;},
      get MainRunningApp(){return id===null?null:app(id);},
      get RunningApps(){return id===null?[]:[app(id)];},
    },
    setInterval:cb=>timer("poll",cb), clearInterval:key=>timers.delete(key),
    setTimeout:cb=>timer("timeout",cb), clearTimeout:key=>timers.delete(key),
  };
  if(loader) window[init]={connect(version,name){
    connections.push([version,name]);
    if(version!==apiVersion)throw new Error('neutral unsupported API version');
    return {_version:apiVersion, callable(name){
      registrations.push(name);
      return async (...args)=>{
        calls.push([name,...args]);
        if(name==='get_status')return getReply(args[0]);
        if(name==='set_game'){
          writes.push([name,...args]);enabled=args[1];
          return status(args[0],master,enabled);
        }
        if(name==='set_master'){
          writes.push([name,...args]);master=args[0];
          return status(args[1],master,enabled);
        }
        throw new Error('unexpected RPC');
      };
    }};
  }};
  const React={
    useState(initial){
      const i=hook++;
      if(!slots[i])slots[i]={kind:'state',value:initial};
      return [slots[i].value, value=>{
        assert.ok(mounted,'state published after unmount');
        slots[i].value=typeof value==='function'?value(slots[i].value):value;
      }];
    },
    useRef(initial){
      const i=hook++;
      if(!slots[i])slots[i]={kind:'ref',value:{current:initial}};
      return slots[i].value;
    },
    useEffect(effect,deps){
      const i=hook++;
      const prior=slots[i];
      if(!prior||prior.deps.length!==deps.length||deps.some((dep,j)=>!Object.is(dep,prior.deps[j]))){
        pendingEffects.push(()=>{
          prior?.cleanup?.();
          slots[i]={kind:'effect',deps:[...deps],cleanup:effect()};
        });
      }
    },
  };
  const make=(type,props)=>({type,props});
  const context=createContext({window, SP_REACT:React,
    SP_JSX:{jsx:make,jsxs:make,Fragment:'Fragment'},
    DFL:Object.fromEntries(['PanelSection','PanelSectionRow','ToggleField','DropdownItem','ButtonItem'].map(n=>[n,n])),
    performance:{now:()=>1000},
    console:{warn(){},error(){}},
  },{codeGeneration:{strings:false,wasm:false}});
  const mod=new SourceTextModule(emitted,{context});
  await mod.link(()=>{throw new Error('unexpected emitted module dependency');});
  await mod.evaluate({timeout:1000});
  assert.equal(typeof mod.namespace.default,'function');
  const plugin=mod.namespace.default();
  assert.equal(plugin.name,'Ally-FG');
  assert.equal(typeof plugin.content.type,'function');
  const Content=plugin.content.type;
  const render=()=>{
    hook=0;pendingEffects=[];
    const result=Content();
    for(const run of pendingEffects)run();
    return result;
  };
  return {calls,registrations,connections,writes,timers,render,
    game(next){id=next;},
    reply(fn){getReply=fn;},
    poll(){const found=[...timers.values()].filter(t=>t.kind==="poll");assert.equal(found.length,1,"one mounted poll");found[0].cb();},
    expire(){const found=[...timers].filter(([,t])=>t.kind==="timeout");assert.equal(found.length,1,"one diagnostic timer");timers.delete(found[0][0]);found[0][1].cb();},
    unmount(){for(const slot of slots)if(slot.kind==='effect')slot.cleanup?.();mounted=false;},
  };
}
function find(tree, type, label){
  if(!tree||typeof tree!=='object')return null;
  if(tree.type===type&&(label===undefined||tree.props.label===label))return tree.props;
  const child=tree.props?.children;
  for(const item of Array.isArray(child)?child:[child]){
    const found=find(item,type,label);if(found)return found;
  }
  return null;
}
function text(tree){
  if(typeof tree==='string'||typeof tree==='number')return String(tree);
  if(!tree||typeof tree!=='object')return '';
  const child=tree.props?.children;
  return (Array.isArray(child)?child:[child]).map(text).join('');
}
function hasText(tree,phrase){return text(tree).includes(phrase);}


test('actual bundle starts on API2, no game and no automatic write',async()=>{
  const f=await fixture();
  assert.deepEqual(f.connections,[[2,'Ally-FG']]);
  assert.deepEqual(f.registrations,['get_status','set_game','set_master']);
  const initial=f.render();
  assert.equal(find(initial,'ToggleField','Master preference').disabled,true);
  assert.equal(find(initial,'ToggleField','Enable for this game').disabled,true);
  assert.ok(hasText(initial,'FG: not verified'));
  await flush();
  const view=f.render();
  assert.deepEqual(f.calls,[['get_status',null]]);
  assert.deepEqual(f.writes,[]);
  assert.equal(find(view,'ToggleField','Master preference').checked,false);
  assert.equal(find(view,'ToggleField','Enable for this game').disabled,true);
  assert.ok(hasText(view,'FG: Disabled'));
  f.unmount();assert.equal(f.timers.size,0);
});

test('API1 fallback, exact per-game preference and stale handler refused',async()=>{
  const f=await fixture({apiVersion:1});
  assert.deepEqual(f.connections,[[2,'Ally-FG'],[1,'Ally-FG']]);
  f.game(42);f.render();await flush();
  let view=f.render();
  assert.deepEqual(f.calls,[['get_status',42]]);
  assert.equal(find(view,'ToggleField','Enable for this game').disabled,false);
  find(view,'ToggleField','Enable for this game').onChange(true);await flush();
  view=f.render();
  assert.deepEqual(f.writes,[['set_game',42,true,2,'rife']]);
  assert.ok(hasText(view,'FG: Disabled')); // master remains off
  find(view,'ToggleField','Master preference').onChange(true);await flush();
  view=f.render();
  assert.deepEqual(f.writes,[['set_game',42,true,2,'rife'],['set_master',true,42]]);
  assert.ok(hasText(view,'FG: HOLD'));
  assert.ok(hasText(view,'NPU: Unverified'));
  // Old rendered handler is not authority for the newly running title.
  const stale=find(view,'ToggleField','Enable for this game').onChange;
  f.game(43);stale(false);await flush();f.render();
  assert.equal(f.writes.length,2);
  assert.ok(hasText(f.render(),'FG: not verified'));
  f.unmount();assert.equal(f.timers.size,0);
});

test('missing loader and false active response fail closed; late unmount reply ignored',async()=>{
  await assert.rejects(fixture({loader:false}),/loader|initialized/);
  const f=await fixture();
  f.game(42);
  f.reply(id=>({...status(id,true,true),active_appid:id,runtime_status:'active'}));
  f.render();await flush();
  const view=f.render();
  assert.ok(hasText(view,'FG: not verified'));
  assert.equal(find(view,'ToggleField','Master preference').disabled,true);
  assert.deepEqual(f.writes,[]);
  let resolve;
  f.reply(()=>new Promise(r=>{resolve=r;}));
  f.poll();f.unmount();resolve(status(42));await flush();
  assert.equal(f.timers.size,0);
  assert.deepEqual(f.writes,[]);
});

test('historical owner output remains HOLD and its timer expires the report',async()=>{
  const f=await fixture();f.game(42);
  const diagnostic={scope:'recent_owner_report_unverified_launch',phase:'npu_admission',
    age_ms:4999,physical_npu_verified:false,generated_present_verified:false,runtime_active:false};
  f.reply(id=>({...status(id,true,true),owner_diagnostic:diagnostic}));
  f.render();await flush();
  let view=f.render();
  assert.ok(hasText(view,'Recent owner report: NPU admission review (not verified current launch)'));
  assert.ok(hasText(view,'FG: HOLD'));
  assert.ok(hasText(view,'NPU: Unverified'));
  f.expire();view=f.render();
  assert.ok(hasText(view,'No fresh matching owner diagnostic report.'));
  f.reply(id=>({...status(id,true,true),owner_diagnostic:{...diagnostic,physical_npu_verified:true}}));
  f.poll();await flush();view=f.render();
  assert.ok(hasText(view,'No fresh matching owner diagnostic report.'));
  assert.ok(hasText(view,'FG: HOLD'));
  assert.deepEqual(f.writes,[]);
  f.unmount();assert.equal(f.timers.size,0);
});
