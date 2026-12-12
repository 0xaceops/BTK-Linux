(() => {
  const root = document.querySelector('[data-career-assistant]');
  if (!root) return;
  const panel = root.querySelector('[data-assistant-panel]');
  const toggle = root.querySelector('[data-assistant-toggle]');
  const close = root.querySelector('[data-assistant-close]');
  const messages = root.querySelector('[data-assistant-messages]');
  const form = root.querySelector('[data-assistant-form]');
  const input = root.querySelector('[data-assistant-input]');
  const send = root.querySelector('[data-assistant-send]');
  let busy = false;
  let context = {};

  function setOpen(open) {
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    toggle.setAttribute('aria-label', open ? 'Đóng trợ lý việc làm' : 'Mở trợ lý việc làm');
    if (open) input.focus();
  }

  function scrollToEnd() { messages.scrollTop = messages.scrollHeight; }

  function addMessage(text, role, jobs = []) {
    const bubble = document.createElement('div');
    bubble.className = `career-assistant-message career-assistant-message--${role}`;
    bubble.textContent = text;
    if (jobs.length) {
      const list = document.createElement('div');
      list.className = 'career-assistant-jobs';
      for (const job of jobs) {
        const card = document.createElement(job.url ? 'a' : 'div');
        card.className = 'career-assistant-job';
        if (job.url) {
          card.href = job.url;
          card.target = '_blank';
          card.rel = 'noopener noreferrer';
        }
        const title = document.createElement('strong');
        title.textContent = job.title || 'Vị trí tuyển dụng';
        const details = document.createElement('span');
        details.textContent = [job.company, job.province, job.salary, job.posted_ago].filter(Boolean).join(' · ');
        card.append(title, details);
        list.append(card);
      }
      bubble.append(list);
    }
    messages.append(bubble);
    while (messages.children.length > 30) messages.firstElementChild.remove();
    scrollToEnd();
  }

  async function ask(text) {
    const question = String(text || '').trim();
    if (!question || busy) return;
    addMessage(question, 'user');
    input.value = '';
    busy = true;
    send.disabled = true;
    send.textContent = '…';
    const waiting = document.createElement('div');
    waiting.className = 'career-assistant-message career-assistant-message--assistant';
    waiting.textContent = 'Đang tìm thông tin…';
    messages.append(waiting);
    messages.setAttribute('aria-busy', 'true');
    scrollToEnd();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 28000);
    try {
      const response = await fetch('/api/career-assistant', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({message: question, context}),
        signal: controller.signal
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.message || 'Trợ lý chưa thể trả lời lúc này.');
      context = data.context && typeof data.context === 'object' ? data.context : {};
      waiting.remove();
      addMessage(data.answer || 'Chưa có thông tin trả lời.', 'assistant', Array.isArray(data.jobs) ? data.jobs : []);
    } catch (error) {
      waiting.remove();
      addMessage(error.name === 'AbortError' ? 'Lượt trả lời mất nhiều thời gian. Bạn thử câu hỏi ngắn hơn hoặc gửi lại sau nhé.' :
        error.message || 'Kết nối tới trợ lý không thành công. Vui lòng thử lại.', 'assistant');
    } finally {
      clearTimeout(timer);
      messages.setAttribute('aria-busy', 'false');
      busy = false;
      send.disabled = false;
      send.textContent = 'Gửi';
      input.focus();
    }
  }

  toggle.addEventListener('click', () => setOpen(panel.hidden));
  close.addEventListener('click', () => setOpen(false));
  form.addEventListener('submit', event => { event.preventDefault(); ask(input.value); });
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); form.requestSubmit(); }
  });
  root.querySelectorAll('[data-assistant-prompt]').forEach(button => {
    button.addEventListener('click', () => ask(button.dataset.assistantPrompt));
  });
  addMessage('Xin chào! Mình có thể tìm tin tuyển dụng đang có, tóm tắt mẫu thị trường và hướng dẫn bạn dùng CareerHub. Bạn muốn tìm vị trí nào, ở đâu?', 'assistant');
})();
