(() => {
  'use strict';
  const node = (tag, className, text) => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const date = value => new Date(value).toLocaleString('vi-VN', {timeZone: 'Asia/Ho_Chi_Minh', dateStyle: 'medium', timeStyle: 'short'});
  const external = (url, className, text) => {
    const el = node('a', className, text);
    const parsed = new URL(url);
    if (parsed.protocol !== 'https:') throw new Error('Link nguồn không hợp lệ');
    el.href = parsed.href; el.target = '_blank'; el.rel = 'noopener noreferrer';
    return el;
  };
  const get = async url => {
    const response = await fetch(url, {cache: 'no-store'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || 'Không tải được bản tin. Vui lòng thử lại.');
    return data;
  };
  const bell = document.querySelector('[data-news-notifications]');
  const storageKey = 'careerhub.news.read.v1';
  let readId = null, latestId = 0, polling = false, hasSnapshot = false;
  try {
    const saved = localStorage.getItem(storageKey);
    if (saved !== null && /^\d+$/.test(saved) && Number.isSafeInteger(Number(saved))) readId = Number(saved);
  } catch (_) { /* Storage may be disabled; keep state for this visit. */ }
  const saveRead = value => {
    readId = value;
    try { localStorage.setItem(storageKey, String(value)); } catch (_) {}
  };
  async function poll() {
    if (!bell || polling || document.hidden) return;
    polling = true;
    bell.querySelector('[data-news-mark-read]').disabled = true;
    try {
      const data = await get('/api/news/notifications' + (readId === null ? '' : '?after_id=' + readId));
      latestId = data.latest_id;
      hasSnapshot = true;
      if (readId === null || readId > latestId) saveRead(latestId);
      const badge = bell.querySelector('[data-news-badge]');
      badge.hidden = data.unread === 0; badge.textContent = data.unread > 99 ? '99+' : String(data.unread);
      bell.querySelector('[data-news-bell]').setAttribute('aria-label', `Thông báo tin tức: ${data.unread} tin mới`);
      bell.querySelector('[data-news-notification-status]').textContent = data.unread ? `${data.unread} bản tin mới từ lần đọc trước.` : 'Chưa có bản tin mới từ lần đọc trước.';
      const list = bell.querySelector('[data-news-notification-items]'); list.replaceChildren();
      data.articles.forEach(article => {
        const link = external(article.url, 'news-notification-item', article.title);
        link.append(node('small', '', article.publisher + ' · ' + date(article.published_at)));
        list.append(link);
      });
    } catch (_) {
      bell.querySelector('[data-news-notification-status]').textContent = 'Chưa kết nối được bản tin. Hệ thống sẽ thử lại.';
    } finally { polling = false; bell.querySelector('[data-news-mark-read]').disabled = !hasSnapshot; }
  }
  if (bell) {
    const button = bell.querySelector('[data-news-bell]'), panel = bell.querySelector('[data-news-panel]');
    const close = () => { panel.hidden = true; button.setAttribute('aria-expanded', 'false'); };
    button.addEventListener('click', () => { panel.hidden = !panel.hidden; button.setAttribute('aria-expanded', String(!panel.hidden)); poll(); });
    bell.querySelector('[data-news-mark-read]').addEventListener('click', () => { saveRead(latestId); poll(); });
    document.addEventListener('click', event => { if (!bell.contains(event.target)) close(); });
    document.addEventListener('keydown', event => { if (event.key === 'Escape' && !panel.hidden) { close(); button.focus(); } });
    window.addEventListener('storage', event => { if (event.key === storageKey) { readId = /^\d+$/.test(event.newValue || '') ? Number(event.newValue) : null; poll(); } });
    document.addEventListener('visibilitychange', poll);
    poll(); setInterval(poll, 60000);
  }
  const pageRoot = document.querySelector('[data-news-page]');
  if (!pageRoot) return;
  const form = document.querySelector('[data-news-search]'), grid = document.querySelector('[data-news-grid]');
  const message = document.querySelector('[data-news-message]'), topics = document.querySelector('[data-news-topics]');
  const previous = document.querySelector('[data-news-previous]'), next = document.querySelector('[data-news-next]');
  let page = 1, topic = 'all', sequence = 0, filtersLoaded = false;
  function card(article) {
    const item = node('article', 'news-card'), meta = node('div', 'news-card-meta');
    meta.append(node('span', 'news-topic-label', article.topic_label));
    const time = node('time', '', article.posted_ago); time.dateTime = article.published_at; time.title = date(article.published_at); meta.append(time);
    const title = node('h3'); title.append(external(article.url, '', article.title));
    const bottom = node('div', 'news-card-bottom'); bottom.append(node('strong', '', article.publisher), external(article.url, '', 'Đọc bài gốc ↗'));
    item.append(meta, title, node('p', '', article.excerpt), bottom);
    return item;
  }
  async function load() {
    const requestNumber = ++sequence;
    grid.setAttribute('aria-busy', 'true'); message.hidden = true;
    previous.disabled = next.disabled = true;
    const params = new URLSearchParams(new FormData(form)); params.set('page', page); params.set('topic', topic);
    try {
      const data = await get('/api/news?' + params);
      if (requestNumber !== sequence) return;
      if (!filtersLoaded) {
        const publishers = form.querySelector('[data-news-publishers]');
        data.publishers.forEach(value => { const option = node('option', '', value); option.value = value; publishers.append(option); });
        Object.entries(data.topics).forEach(([key, label]) => { const button = node('button', '', label); button.type = 'button'; button.dataset.topic = key; button.setAttribute('aria-pressed', 'false'); topics.append(button); });
        filtersLoaded = true;
      }
      grid.replaceChildren(...data.articles.map(card));
      document.querySelector('[data-news-count]').textContent = `${data.total} bản tin`;
      document.querySelector('[data-news-page-number]').textContent = data.pages ? `${page} / ${data.pages}` : '';
      previous.disabled = page <= 1; next.disabled = page >= data.pages;
      if (!data.articles.length) { message.textContent = 'Chưa có bản tin phù hợp. Bạn có thể đổi bộ lọc hoặc quay lại sau lần cập nhật tiếp theo.'; message.hidden = false; }
    } catch (error) {
      if (requestNumber !== sequence) return;
      grid.replaceChildren(); message.textContent = error.message; message.hidden = false;
      document.querySelector('[data-news-count]').textContent = 'Chưa tải được dữ liệu';
    } finally { if (requestNumber === sequence) grid.setAttribute('aria-busy', 'false'); }
  }
  form.addEventListener('submit', event => { event.preventDefault(); page = 1; load(); });
  form.elements.publisher.addEventListener('change', () => { page = 1; load(); });
  topics.addEventListener('click', event => {
    const button = event.target.closest('[data-topic]'); if (!button) return;
    topic = button.dataset.topic; page = 1;
    topics.querySelectorAll('button').forEach(el => { const active = el === button; el.classList.toggle('is-active', active); el.setAttribute('aria-pressed', String(active)); });
    load();
  });
  previous.addEventListener('click', () => { page--; load(); }); next.addEventListener('click', () => { page++; load(); });
  load();
})();
