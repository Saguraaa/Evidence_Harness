#!/usr/bin/env node
const args = process.argv.slice(2);
const usage = '用法：erh web [--no-open]  启动本地 Harness 网页';
if (!args.length || (args.length === 1 && ['--help', '-h'].includes(args[0]))) {
  console.log(usage);
} else if (args[0] === 'web' && args.slice(1).every(arg => arg === '--no-open')) {
  await import('./launch.mjs');
} else {
  console.error(usage);
  process.exitCode = 2;
}
