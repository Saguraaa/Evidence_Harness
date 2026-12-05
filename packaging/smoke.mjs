import assert from 'node:assert/strict';
import {spawn, spawnSync} from 'node:child_process';
import {existsSync, mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';

const archive = path.resolve(process.argv[2]);
assert.ok(existsSync(archive), 'Build the npm archive first');
const scratch = mkdtempSync(path.join(tmpdir(), 'Harness 验收 '));
const env = {SystemRoot:process.env.SystemRoot, ComSpec:process.env.ComSpec, TEMP:scratch, TMP:scratch,
  LOCALAPPDATA:scratch, APPDATA:scratch, USERPROFILE:scratch, PATHEXT:process.env.PATHEXT,
  PATH:`${path.dirname(process.execPath)};${process.env.SystemRoot}\\System32`,
  EVIDENCE_HOME:path.join(scratch,'user data'), npm_config_cache:path.join(scratch,'cache'),
  npm_config_offline:'true', npm_config_audit:'false', npm_config_fund:'false'};
const windows = process.platform === 'win32';
if (!windows) Object.assign(env, {HOME:scratch, PATH:`${path.dirname(process.execPath)}:/usr/bin:/bin`});
const npm = path.join(path.dirname(process.execPath),'node_modules/npm/bin/npm-cli.js');
const prefix = path.join(scratch,'global');
const install = spawnSync(windows ? process.execPath : 'npm',[...(windows ? [npm] : []),'install','--global','--prefix',prefix,archive],{cwd:scratch,env,encoding:'utf8'});
assert.equal(install.status,0,install.stderr);
env.PATH = (windows ? prefix : path.join(prefix,'bin')) + path.delimiter + env.PATH;
const command = windows ? env.ComSpec : 'erh';
const shellArgs = windows ? ['/d','/c','erh'] : [];
const cli = (...args)=>spawnSync(command,[...shellArgs,...args],{cwd:scratch,env,encoding:'utf8',timeout:10000});
const help = cli('--help');
assert.equal(help.status,0,help.stderr);
assert.match(help.stdout,/erh web/);
assert.equal(cli('unknown').status,2);
function start() {
  const child = spawn(command,[...shellArgs,'web','--no-open'],{cwd:scratch,env,windowsHide:true});
  let output = '';
  for (const stream of [child.stdout,child.stderr]) stream.on('data',data=>{output+=data;});
  return {child,done:new Promise(resolve=>child.once('close',resolve)),output:()=>output};
}
async function ready(proc) {
  for(let count=0;count<1800;count++) {
    if(proc.output().includes('READY http://')) return;
    assert.equal(proc.child.exitCode,null,proc.output());
    await sleep(100);
  }
  throw Error('Startup timeout: '+proc.output());
}
async function stop(proc) {
  proc.child.stdin.end('q\n');
  assert.equal(await proc.done,0,proc.output());
  for(const port of [8765,8766,8767]) await assert.rejects(fetch(`http://127.0.0.1:${port}/`,{signal:AbortSignal.timeout(2000)}));
}
const origin='http://127.0.0.1:8766';
async function json(route,body) {
  const response=await fetch(origin+'/api'+route,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
  assert.ok(response.ok,`${route}: ${response.status}`);
  return response.json();
}
let proc=start();
try {
  await ready(proc);
  const html=await(await fetch(origin)).text();
  const asset=html.match(/src="(\/assets\/[^" ]+\.js)"/);
  assert.ok(asset && (await fetch(origin+asset[1])).ok,'built web asset');
  const [ws]=await json('/workspaces');
  const rows=await json(`/workspaces/${ws.task_id}/conversations`);
  const conversation=rows.find(row=>row.title==='小样本研究 · 证据核查').id;
  const {run_id}=await json(`/conversations/${conversation}/runs`,{query:'核查证据 #scenario=paper_applicability'});
  const view=()=>json(`/conversations/${conversation}`);
  const trace=async()=>(await view()).events.find(event=>event.run_id===run_id && event.type==='case.fetched')?.data.snapshot.trace;
  for(let count=0;count<300 && !(await trace())?.length;count++) await sleep(200);
  assert.ok((await trace())?.length,'new nonempty case trace');
  const duplicate=start();
  assert.notEqual(await duplicate.done,0);
  assert.match(duplicate.output(),/8765/);
  await stop(proc);
  proc=start(); await ready(proc);
  console.log('Recovered trace entries:',(await trace()).length);
} finally {
  if(proc.child.exitCode===null) await stop(proc);
}
console.log('PASS: offline npm install and launch, web asset, fresh trace, duplicate refusal, restart persistence, released ports.',scratch);
