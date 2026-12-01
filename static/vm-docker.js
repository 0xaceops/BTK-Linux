/* VM snapshots are authenticated; escape every label before rendering them. */
function renderVmDocker(docker, nodeFresh = true) {
  const esc = value => String(value ?? '').replace(/[&<>'"]/g, char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', "'":'&#39;', '"':'&quot;'}[char]));
  const size = value => value == null ? '—' : (value / 2**20).toLocaleString('vi-VN', {maximumFractionDigits: 1}) + ' MiB';
  const states = {running:'Đang chạy', exited:'Đã dừng', paused:'Tạm dừng', restarting:'Đang khởi động lại', dead:'Lỗi', created:'Chưa chạy', removing:'Đang xóa', unknown:'Chưa rõ'};
  const health = {healthy:'healthy', unhealthy:'unhealthy', starting:'đang kiểm tra', none:'chưa có healthcheck'};
  const messages = {not_configured:'Chưa có bộ đọc Docker. Cài hoặc cập nhật agent trên máy này.', stale:'Mẫu Docker đã cũ. Kiểm tra timer thu thập trên máy này.', unavailable:'Chưa đọc được Docker trên máy này. Kiểm tra Docker và bộ thu thập.'};
  const heading = '<div class="mt-4 border-t pt-3"><h4 class="font-semibold text-sm">Container Docker</h4>';
  if (!docker?.available) return heading + `<p class="text-xs text-amber-700 mt-2">${esc(messages[docker?.status] || messages.not_configured)}</p></div>`;
  const old = nodeFresh ? '' : '<p class="text-xs text-amber-700 mt-2">Mẫu cuối đã nhận; trạng thái container có thể đã thay đổi.</p>';
  const partial = docker.status === 'partial' ? '<p class="text-xs text-amber-700 mt-2">Chưa đo được CPU/RAM của một số container.</p>' : '';
  const rows = (docker.containers || []).map(row => {
    const color = !nodeFresh ? 'text-amber-700' : row.state === 'running' && row.health !== 'unhealthy' ? 'text-emerald-700' : 'text-rose-600';
    const cpu = row.cpu_percent == null ? '—' : esc(row.cpu_percent) + '%';
    return `<div class="border rounded-lg p-3 mt-2 text-xs"><div class="flex flex-wrap justify-between gap-1"><strong class="break-all">${esc(row.name)}</strong><span class="${color}">${esc(states[row.state] || states.unknown)}</span></div><p class="text-slate-500 mt-1">CPU ${cpu} · RAM ${size(row.memory_used)} / ${size(row.memory_limit)}</p><p class="mt-1 ${row.health === 'unhealthy' ? 'text-rose-600' : 'text-slate-500'}">Healthcheck: ${esc(health[row.health] || health.none)}</p></div>`;
  }).join('');
  const limited = docker.truncated ? `<p class="text-xs text-amber-700 mt-2">Đang hiện ${docker.containers.length}/${esc(docker.total_containers)} container.</p>` : '';
  const stamp = new Date(docker.sampled_at);
  const time = Number.isNaN(stamp.getTime()) ? 'chưa rõ' : stamp.toLocaleString('vi-VN', {timeZone:'Asia/Ho_Chi_Minh'});
  return heading + old + partial + (rows || '<p class="text-xs text-slate-500 mt-2">Không có container trên máy này.</p>') + limited
    + `<p class="text-xs text-slate-500 mt-2">Đo lúc ${esc(time)} · CPU 100% tương đương một vCPU.</p></div>`;
}
