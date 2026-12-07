(() => {
  'use strict';
  const root = document.querySelector('[data-news-admin]'); if (!root) return;
  const message = root.querySelector('[data-news-admin-message]'), list = root.querySelector('[data-news-admin-sources]');
  const request = async (url, method = 'GET') => {
    const response = await fetch(url, {method, cache: 'no-store'}), data = await response.json();
    if (!response.ok) throw new Error(data.message || 'Không kết nối được nguồn tin.');
    return data;
  };
  const node = (tag, css, text) => { const el = document.createElement(tag); el.className = css; el.textContent = text; return el; };
  async function load() {
    try {
      const data = await request('/api/admin/news/sources');
      list.replaceChildren(...data.sources.map(source => {
        const card = node('div', 'border border-slate-200 rounded-lg p-3', '');
        const row = node('div', 'flex justify-between gap-3 items-center', '');
        const label = node('strong', 'text-xs', source.publisher + ' · ' + source.name);
        const toggle = node('button', 'text-xs text-blue-600 shrink-0', source.status === 'active' ? 'Tạm dừng' : 'Bật nguồn');
        toggle.type = 'button'; toggle.addEventListener('click', async () => {
          toggle.disabled = true;
          try { await request(`/api/admin/news/sources/${source.id}/toggle`, 'POST'); await load(); }
          catch (error) { message.textContent = error.message; toggle.disabled = false; }
        });
        row.append(label, toggle); card.append(row);
        const checked = source.last_checked_at ? new Date(source.last_checked_at).toLocaleString('vi-VN', {timeZone: 'Asia/Ho_Chi_Minh'}) : 'Chưa kiểm tra';
        card.append(node('p', 'text-xs text-slate-500 mt-2', `${source.status === 'active' ? 'Đang bật' : 'Tạm dừng'} · ${checked} · Lượt gần nhất: ${source.last_added} tin mới`));
        if (source.last_error) card.append(node('p', 'text-xs text-amber-700 mt-2 break-words', source.last_error));
        return card;
      }));
      if (!message.dataset.queued) message.textContent = 'Nguồn tin tức được thu thập riêng với tin tuyển dụng.';
    } catch (error) { message.textContent = error.message; }
  }
  const button = root.querySelector('[data-news-crawl]');
  button.addEventListener('click', async () => {
    button.disabled = true; message.textContent = 'Đang gửi yêu cầu…';
    try { await request('/api/admin/news/crawl', 'POST'); message.dataset.queued = '1'; message.textContent = 'Đã đưa tin tức vào hàng đợi. Kết quả từng nguồn sẽ cập nhật bên dưới.'; setTimeout(load, 7000); }
    catch (error) { message.textContent = error.message; }
    finally { button.disabled = false; }
  });
  load(); setInterval(() => { if (!document.hidden) load(); }, 30000);
})();
