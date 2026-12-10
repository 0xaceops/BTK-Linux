(() => {
  'use strict';
  const form = document.getElementById('machine-log-filters'), body = document.getElementById('machine-log-rows');
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let page = 1, total = 0, busy = false, names = {};
  const date = value => new Date(value).toLocaleString('vi-VN', {timeZone:'Asia/Ho_Chi_Minh'});
  async function get(url) { const r = await fetch(url, {cache:'no-store'}); const data = await r.json(); if (!r.ok) throw new Error(data.message || `HTTP ${r.status}`); return data; }
  async function load() {
    if (busy) return; busy = true;
    const error = document.getElementById('page-error'); error.hidden = true;
    try {
      const params = new URLSearchParams(new FormData(form)); params.set('page', page);
      const data = await get('/api/system/machine-logs?' + params);
      total = data.total;
      body.innerHTML = data.logs.length ? data.logs.map(row => `<tr><td class="time">${esc(date(row.time))}</td><td>${esc(names[row.node_id] || row.node_id)}</td><td><span class="level-badge level-${esc(row.level)}">[${esc(row.level)}]</span></td><td>${esc(row.source)}</td><td class="message">${esc(row.message)}</td></tr>`).join('') : '<tr><td colspan="5" class="empty">Chưa có log khớp bộ lọc. Kiểm tra agent và bộ thu log trên máy Ubuntu.</td></tr>';
      const picker = document.getElementById('machine-log-source'), selected = picker.value;
      picker.replaceChildren(new Option('Tất cả', ''), ...data.sources.map(s => new Option(s, s))); picker.value = selected;
      document.getElementById('machine-log-total').textContent = `${total.toLocaleString('vi-VN')} dòng`;
      document.getElementById('machine-log-page').textContent = `Trang ${page}/${Math.max(1, Math.ceil(total / 50))}`;
      document.getElementById('machine-log-prev').disabled = page <= 1;
      document.getElementById('machine-log-next').disabled = page * 50 >= total;
    } catch (e) { error.textContent = e.message; error.hidden = false; }
    finally { busy = false; }
  }
  form.addEventListener('submit', e => { e.preventDefault(); page = 1; load(); });
  document.getElementById('machine-log-refresh').addEventListener('click', load);
  document.getElementById('machine-log-prev').addEventListener('click', () => { if (page > 1) { page--; load(); } });
  document.getElementById('machine-log-next').addEventListener('click', () => { if (page * 50 < total) { page++; load(); } });
  get('/api/system/nodes').then(data => {
    const picker = document.getElementById('machine-log-node');
    data.nodes.forEach(node => { names[node.id] = node.name || node.id; picker.append(new Option(names[node.id], node.id)); });
    picker.value = new URLSearchParams(location.search).get('node_id') || ''; return load();
  }).catch(e => { const error = document.getElementById('page-error'); error.textContent = e.message; error.hidden = false; });
  setInterval(() => { if (document.getElementById('machine-log-auto').checked && !document.hidden) load(); }, 15000);
})();
