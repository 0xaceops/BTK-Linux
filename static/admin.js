(() => {
  'use strict';
  const page = document.body.dataset.adminPage;
  const el = id => document.getElementById(id);
  const text = (id, value) => { if (el(id)) el(id).textContent = value; };
  const html = (id, value) => { if (el(id)) el(id).innerHTML = value; };
  const esc = value => String(value ?? '').replace(/[&<>'"]/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', "'":'&#39;', '"':'&quot;'}[c]));
  const number = value => Number.isFinite(value) ? value.toLocaleString('vi-VN') : '—';
  const gib = value => Number.isFinite(value) ? (value / 2**30).toLocaleString('vi-VN', {maximumFractionDigits:1}) + ' GiB' : '—';
  const percent = value => Number.isFinite(value) ? value.toLocaleString('vi-VN', {maximumFractionDigits:1}) + '%' : '—';
  const clock = value => { const d = value ? new Date(value) : null; return d && !Number.isNaN(d.getTime()) ? d.toLocaleString('vi-VN', {timeZone:'Asia/Ho_Chi_Minh'}) : 'Chưa có'; };
  const safeURL = value => { try { const u = new URL(value); return ['http:', 'https:'].includes(u.protocol) ? u.href : null; } catch { return null; } };
  const badge = (label, state = 'neutral') => `<span class="badge ${state}">${esc(label)}</span>`;
  async function request(url, method = 'GET', body) {
    const response = await fetch(url, {method, cache:'no-store', ...(body ? {headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {})});
    if (response.status === 401 || response.status === 403) { window.location.assign('/admin/login'); throw new Error('Phiên đăng nhập đã hết hạn.'); }
    let data;
    try { data = await response.json(); } catch { throw new Error('Máy chủ chưa trả lời được. Thử lại sau.'); }
    if (!response.ok) throw new Error(data.message || data.error || 'Không thực hiện được yêu cầu.');
    return data;
  }
  function showError(error) { text('page-error', error.message + ' Dữ liệu đang hiển thị có thể đã cũ.'); if (el('page-error')) el('page-error').hidden = false; }
  function clearError() { if (el('page-error')) el('page-error').hidden = true; }
  function bind(id, event, fn) { el(id)?.addEventListener(event, fn); }
  async function action(button, status, fn) {
    button.disabled = true;
    try { await fn(); } catch (error) { text(status, error.message); }
    finally { button.disabled = false; }
  }
  function poll(fn, interval) {
    let busy = false;
    const run = async () => { if (busy || document.hidden) return; busy = true; try { await fn(); } catch (error) { showError(error); } finally { busy = false; } };
    run(); setInterval(run, interval);
  }
  function crawlLine(crawl) {
    const states = {unknown:'Chưa có trạng thái crawl', running:'Đang thu thập', completed:'Đã hoàn tất', finished:'Đã hoàn tất', success:'Đã hoàn tất', failed:'Crawl gặp lỗi', error:'Crawl gặp lỗi'};
    const pieces = [states[crawl.state] || 'Trạng thái: ' + (crawl.state || 'chưa rõ')];
    if (crawl.source) pieces.push(crawl.source);
    if (Number.isFinite(crawl.processed) && Number.isFinite(crawl.source_count)) pieces.push(`${crawl.processed}/${crawl.source_count} nguồn`);
    if (Number.isFinite(crawl.synced)) pieces.push(number(crawl.synced) + ' tin đồng bộ');
    if (crawl.totals) {
      const total = Object.values(crawl.totals).filter(Number.isFinite).reduce((sum, value) => sum + value, 0);
      pieces.push(number(total) + ' tin đồng bộ');
    }
    if (crawl.finished_at || crawl.started_at || crawl.latest_source_sync) pieces.push(clock(crawl.finished_at || crawl.started_at || crawl.latest_source_sync));
    text('crawl-progress', pieces.join(' · '));
  }
  function metric(label, value, warning = false) { return `<div class="metric${warning ? ' warning' : ''}"><small>${esc(label)}</small><strong>${esc(value)}</strong></div>`; }
  function renderNodes(nodes, botUsername) {
    const botURL = /^[A-Za-z][A-Za-z0-9_]{4,31}$/.test(botUsername || '') ? 'https://t.me/' + botUsername : null;
    const states = {online:['Đang kết nối','ok'], stale:['Số liệu cũ','warn'], offline:['Mất kết nối','error'], awaiting:['Chưa có số liệu','neutral'], disabled:['Đã tắt','neutral']};
    html('vm-cards', nodes.length ? nodes.map(node => {
      const m = node.metrics, state = states[node.status] || ['Chưa rõ','neutral'];
      const top = `<div class="row"><h3>${esc(node.name || node.id)}</h3>${badge(...state)}</div><p class="meta">${esc([node.owner, node.role].filter(Boolean).join(' · ') || node.id)}</p>`;
      const links = `<div class="actions small"><a href="/admin/machine-logs?node_id=${encodeURIComponent(node.id)}">Xem log máy →</a>${botURL ? `<a href="${botURL}?start=logs_${encodeURIComponent(node.id)}" target="_blank" rel="noopener noreferrer">Xem log trong bot ↗</a>` : ''}</div>`;
      if (!m) return `<article class="vm-card">${top}<p class="muted small">Chưa nhận dữ liệu. Kiểm tra agent trên máy này.</p>${links}</article>`;
      const disks = m.disks || [], root = disks.find(d => d.drive === '/') || disks[0];
      const readings = m.temperature?.sensors || [], hottest = readings.length ? Math.max(...readings.map(r => r.celsius)) : null;
      const temperature = hottest === null ? (m.temperature?.status === 'unsupported' ? 'Không có cảm biến' : 'Cần cập nhật agent') : `${hottest.toFixed(1)} °C`;
      const temperatureHelp = hottest !== null ? 'Nhiệt độ CPU do hệ điều hành máy này cung cấp.' : m.temperature?.status === 'unsupported' ? 'Ubuntu chưa cung cấp cảm biến CPU. Máy ảo có thể không được hypervisor chuyển cảm biến; cài lại agent không tạo ra cảm biến. Muốn đo máy vật lý cần giám sát riêng trên host.' : 'Agent chưa gửi trường nhiệt độ. Cập nhật agent trên chính máy Ubuntu này; nếu máy đang offline, bật máy và dịch vụ agent trước.';
      return `<article class="vm-card${node.status === 'online' ? '' : ' stale'}">${top}<div class="metric-grid vm-metrics">${metric('CPU', percent(m.cpu_percent), m.cpu_percent >= 95)}${metric('Nhiệt độ CPU · cao nhất', temperature, hottest >= 95)}${metric('RAM khả dụng', gib(m.ram?.available), m.ram?.used_percent >= 95)}${metric(root ? `Ổ ${root.drive} trống` : 'Ổ đĩa', gib(root?.free), root?.used_percent >= 98)}</div><p class="muted small">${node.status === 'online' ? 'Cập nhật' : 'Mẫu cuối'}: ${esc(clock(m.received_at || node.last_seen || m.sampled_at))}</p>${links}<details class="vm-detail"><summary>Ổ đĩa, cảm biến và container</summary><p class="muted small">${esc(temperatureHelp)}</p><ul class="disk-list">${disks.map(d => `<li>${esc(d.drive)}: còn ${esc(gib(d.free))} / ${esc(gib(d.total))}</li>`).join('')}${readings.map(r => `<li>${esc(r.sensor)}: ${esc(r.celsius)} °C</li>`).join('')}</ul><div class="vm-docker-output">${window.renderVmDocker(m.docker, node.status === 'online')}</div></details></article>`;
    }).join('') : '<p class="empty">Chưa đăng ký máy Ubuntu. Cài agent cho từng máy để xem số liệu.</p>');
  }
  function renderWindowsHosts(hosts) {
    const states={online:['Đang kết nối','ok'],stale:['Số liệu cũ','warn'],offline:['Mất kết nối','error'],awaiting:['Chưa có số liệu','neutral'],disabled:['Đã tắt','neutral'],monitor_unavailable:['Không đọc được kho số liệu','warn']};
    const sensorStates={provider_unavailable:'Chưa đọc được LibreHardwareMonitor',no_cpu_sensor:'Chưa có cảm biến CPU tương thích'};
    html('windows-host-cards',hosts.length ? hosts.map(host=>{
      const m=host.metrics, state=states[host.status] || ['Chưa rõ','neutral'];
      const sensors=Array.isArray(m?.sensors) ? m.sensors.filter(s=>Number.isFinite(s.celsius)) : [];
      const hottest=m?.status==='ok' && sensors.length ? Math.max(...sensors.map(s=>s.celsius)) : null;
      const reading=hottest===null ? (sensorStates[m?.status] || 'Chưa nhận số đo') : number(hottest)+' °C';
      const links=(host.vms || []).map(vm=>esc(vm.name || vm.id)).join(', ') || 'Chưa liên kết VM';
      return `<article class="vm-card${host.status==='online'?'':' stale'}"><div class="row"><h3>${esc(host.name || host.id)}</h3>${badge(...state)}</div><p class="meta">${esc(host.owner)} · Máy thật Windows</p>${metric('Nhiệt độ CPU máy thật · cao nhất',reading,host.status==='online' && hottest!==null && hottest>=95)}<p class="muted small">VM liên kết: ${links}</p><p class="muted small">${host.status==='online'?'Nhận số liệu':'Mẫu cuối'}: ${esc(clock(m?.received_at))}</p>${m?`<p class="muted small">Đọc cảm biến: ${esc(clock(m.sampled_at))} · LibreHardwareMonitor</p>`:''}<details class="vm-detail"><summary>Cảm biến CPU máy thật</summary>${sensors.length?`<ul class="disk-list">${sensors.map(sensor=>`<li>${esc(sensor.name)}: ${esc(number(sensor.celsius))} °C</li>`).join('')}</ul>`:'<p class="muted small">Kiểm tra thư viện LibreHardwareMonitor và driver PawnIO trên máy Windows. Có thể mở LHM bằng admin để đối chiếu cảm biến CPU.</p>'}</details></article>`;
    }).join(''):'<p class="empty">Chưa đăng ký máy thật Windows. Mỗi thành viên cài agent riêng theo hướng dẫn của nhóm.</p>');
  }
  function renderHost(host) {
    text('local-machine-title', host.display_name || 'Máy giám sát trung tâm');
    html('monitor-cards', metric('CPU', percent(host.cpu_percent)) + metric('RAM khả dụng', gib(host.ram?.available)) + (host.disks || []).map(d => metric(`Ổ ${d.drive} trống`, gib(d.free))).join(''));
    text('monitor-alerts', host.stale ? 'Chưa có mẫu mới. Cập nhật cuối: ' + clock(host.sampled_at) : 'Cập nhật: ' + clock(host.sampled_at));
    const docker = host.docker || {};
    html('docker-services', docker.available ? (docker.containers || []).map(c => `<div class="service-card"><div class="row"><strong>${esc(c.service || c.name)}</strong>${badge(c.state === 'running' ? 'Đang chạy' : c.state || 'Chưa rõ', c.state === 'running' ? 'ok' : 'warn')}</div><p>CPU ${esc(c.cpu || '—')} · RAM ${esc(c.memory || '—')}</p><p>Healthcheck: ${esc(c.health || 'Chưa có')}</p></div>`).join('') : '<p class="muted small">' + (docker.not_collected ? 'Docker của từng VM nằm trong thẻ máy phía trên.' : 'Chưa có số liệu Docker cục bộ.') + '</p>');
  }
  async function loadStatus() {
    const {crawl = {}, host = {}, nodes = [], windows_hosts = []} = await request('/api/system/status');
    clearError();
    if (page === 'overview') {
      text('summary-jobs', number(crawl.active_jobs)); text('summary-sources', number(crawl.active_sources));
      text('summary-nodes', `${nodes.filter(n => n.status === 'online').length}/${nodes.length}`);
      text('summary-errors', number(crawl.errors_15m)); text('summary-updated', 'Cập nhật: ' + clock(new Date()));
    }
    if (['overview','sources'].includes(page)) crawlLine(crawl);
    if (page === 'monitoring') { renderWindowsHosts(windows_hosts); renderNodes(nodes, host.telegram?.bot_username); renderHost(host); text('monitor-updated', 'Làm mới: ' + clock(new Date())); }
    const botLink = el('telegram-machine-logs'), username = host.telegram?.bot_username;
    if (botLink) {
      botLink.hidden = !/^[A-Za-z][A-Za-z0-9_]{4,31}$/.test(username || '');
      if (!botLink.hidden) botLink.href = 'https://t.me/' + username + '?start=logs';
    }
    if (page === 'notifications') {
      const t = host.telegram || {};
      text('telegram-resource-policy', t.resource_policy || 'Hub chưa gửi chính sách hiện tại. Cập nhật hub rồi xem Chính sách khẩn cấp trong bot.');
      text('telegram-status', !host.sampled_at ? 'Chưa nhận trạng thái từ máy giám sát.' : !t.configured ? 'Chưa cấu hình Telegram trên máy giám sát.' : t.channel_connected ? 'Đã kết nối kênh: ' + (t.channel_title || 'Kênh riêng') : 'Đã cấu hình bot · chưa kết nối kênh riêng.');
      if (host.stale) text('telegram-status', el('telegram-status').textContent + ' Trạng thái đã cũ; kiểm tra dịch vụ giám sát.');
      text('telegram-log-policy', t.machine_logs_enabled === undefined ? 'Cập nhật hub giám sát để gửi và xem log máy trong bot.' : t.machine_logs_enabled ? 'Log INFO/WARN gửi theo đợt; ERROR được ưu tiên. Mở Log từng máy trong bot để lọc và xem lại.' : 'Tự gửi log máy đang tắt. Vẫn xem log theo menu trong bot; cảnh báo tài nguyên gửi khi khẩn cấp.');
    }
  }
  let sources = [];
  const sourceResults = {synced:'Đã đồng bộ',access_required:'Cần quyền truy cập',tls_error:'Lỗi TLS',broken_url:'Link lỗi / 404',rate_limited:'Bị giới hạn tốc độ',network_error:'Lỗi mạng',parser_error:'Lỗi đọc dữ liệu',partial_error:'Đồng bộ một phần',no_public_jobs:'Chưa có JD hợp lệ',no_recent_jobs:'Chưa có tin dưới 30 ngày',no_open_jobs:'Chưa có tin còn hạn',unchecked:'Chưa kiểm tra'};
  function renderSources() {
    const q = (el('source-search')?.value || '').trim().toLocaleLowerCase('vi'), state = el('source-state')?.value || 'all';
    const rows = sources.filter(s => (state === 'all' || s.status === state) && (!q || (s.name + ' ' + s.url).toLocaleLowerCase('vi').includes(q)));
    text('source-count', `${rows.length}/${sources.length} nguồn`);
    html('sources-table-body', rows.length ? rows.map(s => {
      const url = safeURL(s.url);
      return `<tr><td><strong>${esc(s.name)}</strong><details><summary>Chi tiết nguồn</summary><div>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(s.url)}</a>` : esc(s.url)}<br>Lần thử: ${esc(clock(s.last_attempt_at))}<br>Thành công: ${esc(clock(s.last_success_at))}${s.next_retry_at ? '<br>Thử lại: ' + esc(clock(s.next_retry_at)) : ''}<br>Lũy kế: ${esc(number(s.total_crawled))} tin${s.last_error ? '<br>' + esc(s.last_error) : ''}${s.duplicate_of ? '<br>Trùng kết nối #' + esc(s.duplicate_of) : ''}</div></details></td><td>${esc(sourceResults[s.last_result] || s.last_result || 'Chưa kiểm tra')}</td><td>${esc(number(s.last_synced))}</td><td>${badge(s.status === 'active' ? 'Đang bật' : 'Tạm dừng', s.status === 'active' ? 'ok' : 'neutral')}</td><td><div class="actions">${s.status === 'active' ? `<button type="button" data-source-action="recheck" data-id="${Number(s.id)}">Kiểm tra lại</button>` : ''}<button type="button" data-source-action="toggle" data-id="${Number(s.id)}">${s.status === 'active' ? 'Tạm dừng' : 'Bật'}</button></div></td></tr>`;
    }).join('') : '<tr><td colspan="5" class="empty">Không có nguồn khớp bộ lọc.</td></tr>');
  }
  async function loadSources() {
    const data = await request('/api/sources'); sources = data.sources;
    if (page === 'sources') renderSources();
    if (page === 'import') {
      const picker = el('import-source'), selected = picker.value;
      picker.replaceChildren(new Option('Chọn nguồn', ''), ...sources.map(s => new Option(s.name, s.id)));
      picker.value = selected;
      picker.disabled = !sources.length;
      if (!sources.length) text('job-import-result', 'Chưa có nguồn. Thêm nguồn tại trang Nguồn tuyển dụng trước.');
    }
  }
  let moderationPage = 1, moderationTotal = 0;
  async function loadModeration() {
    const data = await request(`/api/jobs?include_flagged=1&flagged_only=1&page=${moderationPage}&limit=20`);
    moderationTotal = data.total;
    if (moderationPage > 1 && (moderationPage - 1) * 20 >= data.total) { moderationPage--; return loadModeration(); }
    html('flagged-jobs-list', data.jobs.length ? data.jobs.map(j => {
      const url = safeURL(j.source_url);
      return `<article class="job-card"><div class="row"><h3>${esc(j.title)}</h3>${badge('Rủi ro ' + j.risk_score + '/100', 'warn')}</div><p>${esc(j.company)} · ${esc(j.province)} · ${esc(j.posted_ago)}</p>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">Xem bài gốc ↗</a>` : ''}<div class="actions"><button type="button" class="primary" data-moderate="approve" data-id="${Number(j.id)}">Duyệt tin</button><button type="button" class="danger" data-moderate="ban" data-id="${Number(j.id)}">Ẩn tin</button></div></article>`;
    }).join('') : '<p class="empty">Không có tin đang hiển thị cần kiểm tra.</p>');
    text('moderation-summary', `${data.total} tin · trang ${moderationPage}/${Math.max(1, Math.ceil(data.total/20))}`);
    el('moderation-prev').disabled = moderationPage <= 1; el('moderation-next').disabled = moderationPage * 20 >= data.total;
  }
  if (['overview','sources','monitoring','notifications','machine_logs'].includes(page)) poll(loadStatus, 15000);
  if (page === 'sources') {
    poll(loadSources, 30000); bind('source-search','input',renderSources); bind('source-state','change',renderSources);
    bind('refresh-sources','click',event => action(event.currentTarget,'source-message',loadSources));
    bind('btn-crawl','click',event => action(event.currentTarget,'crawl-message',async () => { await request('/api/crawl/trigger','POST'); text('crawl-message','Đã đưa crawl vào hàng đợi. Xem kết quả tại đây hoặc trong nhật ký.'); setTimeout(() => loadStatus().catch(showError),3000); }));
    bind('source-form','submit',event => { event.preventDefault(); const f = event.currentTarget; action(f.querySelector('button'),'source-message',async () => { await request('/api/sources','POST',Object.fromEntries(new FormData(f))); f.reset(); text('source-message','Đã thêm nguồn.'); await loadSources(); }); });
    bind('sources-table-body','click',event => { const button = event.target.closest('button[data-source-action]'); if (!button) return; action(button,'source-message',async () => { const kind = button.dataset.sourceAction; await request(kind === 'toggle' ? '/api/sources/toggle' : '/api/sources/recheck','POST',{id:Number(button.dataset.id)}); text('source-message',kind === 'toggle' ? 'Đã cập nhật trạng thái nguồn.' : 'Đã xếp hàng kiểm tra lại. Kết quả sẽ cập nhật sau khi worker xử lý.'); await loadSources(); }); });
  }
  if (page === 'moderation') {
    loadModeration().catch(showError);
    bind('refresh-moderation','click',event => action(event.currentTarget,'moderation-message',loadModeration));
    bind('moderation-prev','click',() => { if (moderationPage > 1) { moderationPage--; loadModeration().catch(showError); } });
    bind('moderation-next','click',() => { if (moderationPage * 20 < moderationTotal) { moderationPage++; loadModeration().catch(showError); } });
    bind('flagged-jobs-list','click',event => { const button = event.target.closest('button[data-moderate]'); if (!button) return; action(button,'moderation-message',async () => { await request('/api/jobs/moderate','POST',{id:Number(button.dataset.id),action:button.dataset.moderate}); text('moderation-message',button.dataset.moderate === 'ban' ? 'Đã ẩn tin.' : 'Đã duyệt tin.'); await loadModeration(); }); });
  }
  if (page === 'import') {
    loadSources().catch(showError);
    bind('job-import-form','submit',event => { event.preventDefault(); const form = event.currentTarget; action(form.querySelector('button'),'job-import-result',async () => { text('job-import-result','Đang xác minh JD…'); const data = Object.fromEntries(new FormData(form)); data.source_id = Number(el('import-source').value); const result = await request('/api/jobs/import','POST',data); text('job-import-result',`Đã nhập tin #${result.job.id}${result.job.is_flagged ? ' · cần kiểm duyệt' : ''}.`); }); });
  }
})();
