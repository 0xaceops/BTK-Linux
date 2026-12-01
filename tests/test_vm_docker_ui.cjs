const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const context = {};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/vm-docker.js'), 'utf8'), context);
const render = context.renderVmDocker;
const data = () => ({available:true, status:'ok', sampled_at:new Date().toISOString(), total_containers:1, truncated:false,
  containers:[{id:'aaaaaaaaaaaa', name:'api', state:'running', health:'healthy', cpu_percent:153.2, memory_used:64*2**20, memory_limit:2**30}]});

test('VM Docker cards show counters and safely escape container names', () => {
  const snapshot = data();
  snapshot.containers[0].name = '<img src=x onerror=alert(1)>';
  const html = render(snapshot);
  assert.ok(html.includes('153.2%') && html.includes('64 MiB'));
  assert.ok(html.includes('&lt;img') && !html.includes('<img'));
  assert.ok(html.includes('healthy') && html.includes('một vCPU'));
});

test('missing and stale Docker snapshots never display invented resource values', () => {
  assert.match(render(undefined), /Chưa có bộ đọc Docker/);
  assert.match(render({available:false,status:'stale'}), /Mẫu Docker đã cũ/);
  const snapshot = data();
  Object.assign(snapshot.containers[0], {state:'exited', health:'none', cpu_percent:null, memory_used:null, memory_limit:null});
  const html = render(snapshot, false);
  assert.match(html, /Mẫu cuối đã nhận/);
  assert.match(html, /Đã dừng/);
  assert.match(html, /CPU —/);
  assert.match(html, /chưa có healthcheck/);
  assert.ok(!html.includes('CPU 0%'));
});

test('empty, partial, unhealthy and capped samples stay distinct', () => {
  const snapshot = data();
  Object.assign(snapshot, {status:'partial',truncated:true,total_containers:40});
  snapshot.containers[0].health = 'unhealthy';
  const html = render(snapshot);
  assert.match(html, /Chưa đo được CPU\/RAM/);
  assert.match(html, /unhealthy/);
  assert.match(html, /1\/40/);
  assert.match(render({...snapshot,containers:[],total_containers:0,truncated:false,status:'ok'}), /Không có container/);
});
