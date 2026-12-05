#!/usr/bin/env node
import {spawn} from 'node:child_process';
import {createServer} from 'node:net';
import {mkdirSync} from 'node:fs';
import {homedir} from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createInterface} from 'node:readline';
import {setTimeout as sleep} from 'node:timers/promises';

const root = path.dirname(fileURLToPath(import.meta.url));
const windows = process.platform === 'win32';
const mac = process.platform === 'darwin';
const python = path.join(root, 'runtime', windows ? 'python.exe' : 'bin/python3.11');
const dataBase = windows ? process.env.LOCALAPPDATA || homedir() : mac ? path.join(homedir(),'Library','Application Support') : process.env.XDG_DATA_HOME || path.join(homedir(),'.local','share');
const data = path.resolve(process.env.EVIDENCE_HOME || path.join(dataBase, 'EvidenceHarnessDemo'));
const host = '127.0.0.1';
const origin = `http://${host}:8766`;
const services = [
  [8765,'er_mcp.protocol.server:app','/health'],
  [8767,'fakes.fake_agent01:app','/openapi.json'],
  [8766,'harness.app:app','/api/mode'],
];
const env = Object.fromEntries(Object.entries(process.env).filter(([key]) =>
  /^(systemroot|windir|path|pathext|comspec|temp|tmp|tmpdir|userprofile|localappdata|appdata|home|display|wayland_display|xauthority|xdg_runtime_dir|lang|lc_all)$/i.test(key)));
Object.assign(env, {PYTHONNOUSERSITE:'1', PYTHONDONTWRITEBYTECODE:'1', PYTHONUTF8:'1',
  HARNESS_DATA_DIR:data, HARNESS_MODE:'fake', ER_AGENT_MODE:'mock', ER_MCP_API_KEY:'dev-key',
  ER_MCP_STORE_URL:'sqlite:///'+path.join(data,'mcp.db').replaceAll('\\','/'),
  FAKE_MCP_URL:`http://${host}:8765/mcp`, FAKE_AGENT01_URL:`http://${host}:8767/v1/chat/completions`});
const running = new Set();
let stopping = false;
function stop(code) {
  if (stopping) return;
  stopping = true;
  process.exitCode = code;
  for (const child of running) child.kill();
  process.stdin.pause();
}
function run(args, service=false) {
  const child = spawn(python, args, {cwd:path.join(root,'app'),env,stdio:['ignore','inherit','inherit'],windowsHide:true});
  running.add(child);
  return new Promise((resolve,reject) => {
    child.once('error', reject);
    child.once('close',code => {
      running.delete(child);
      if (service && !stopping) { console.error(`服务提前退出: ${args[2]} (${code})`); stop(1); }
      resolve(code);
    });
  });
}
async function available(port) {
  await new Promise((resolve,reject) => {
    const server=createServer();
    server.once('error',()=>reject(Error(`端口 ${port} 不可用；如已启动，请使用原窗口。`)));
    server.listen(port,host,()=>server.close(resolve));
  });
}
try {
  for (const [port] of services) await available(port);
  mkdirSync(data,{recursive:true});
  process.on('SIGINT',()=>stop(0)); process.on('SIGTERM',()=>stop(0));
  createInterface({input:process.stdin}).on('line',line=>{if(line.trim()==='q') stop(0);});
  for(const [port,app] of services) run(['-m','uvicorn',app,'--host',host,'--port',String(port),'--no-access-log'],true)
    .catch(error=>{console.error(error.message);stop(1);});
  for(const [port,,route] of services) {
    const deadline=Date.now()+60000;
    while(!stopping) {
      if(Date.now()>deadline) throw Error(`服务 ${port} 启动超时`);
      try { if((await fetch(`http://${host}:${port}${route}`,{signal:AbortSignal.timeout(1500)})).ok) break; } catch {}
      await sleep(150);
    }
  }
  if(!stopping && await run(['-m','scripts.demo_seed'])!==0) throw Error('演示数据初始化失败');
  if(!stopping) {
    console.log(`READY ${origin}\n输入 q 并回车即可退出。数据目录：${data}`);
    if(!process.argv.includes('--no-open')) {
      const browser=spawn(windows ? 'rundll32.exe' : mac ? 'open' : 'xdg-open',windows ? ['url.dll,FileProtocolHandler',origin] : [origin],{detached:true,stdio:'ignore',windowsHide:true});
      browser.on('error',()=>console.warn(`请手动打开 ${origin}`)); browser.unref();
    }
  }
} catch(error) { console.error(error.message); stop(1); }
