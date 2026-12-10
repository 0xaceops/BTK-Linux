(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const form = byId('log-filters');
  let page = 1, pages = 0, filters = new URLSearchParams({preset:'3days'});
  let controller;
  const clock = new Intl.DateTimeFormat('vi-VN', {timeZone:'Asia/Ho_Chi_Minh',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});

  function fillOptions(select, values, selected) {
    const first = select.options[0].cloneNode(true);
    select.replaceChildren(first);
    for (const [value,label] of Object.entries(values)) select.add(new Option(label,value));
    if ([...select.options].some(option => option.value===selected)) select.value=selected;
  }
  function captureFilters() {
    filters = new URLSearchParams(new FormData(form));
    for (const [key,value] of [...filters.entries()]) if (!value || value==='all') filters.delete(key);
    if (filters.has('date')) filters.delete('preset');
  }
  function setExport() {
    byId('export-logs').href='/api/admin/logs/export?'+filters.toString();
  }
  function renderRows(data) {
    const body=byId('log-rows');
    body.replaceChildren();
    if (!data.logs.length) {
      const row=body.insertRow(), cell=row.insertCell();
      cell.colSpan=5; cell.className='empty'; cell.textContent='Không có bản ghi khớp bộ lọc. Thử chọn loại cảnh báo hoặc khoảng thời gian khác.';
      return;
    }
    for (const log of data.logs) {
      const row=body.insertRow();
      const time=row.insertCell(); time.className='time'; time.textContent=clock.format(new Date(log.time));
      const level=row.insertCell(), badge=document.createElement('span');
      badge.className='level-badge level-'+(['INFO','WARN','ERROR'].includes(log.level) ? log.level : 'INFO');
      badge.textContent='['+log.level+']'; level.append(badge);
      const source=row.insertCell(); source.className='source'; source.textContent=log.source;
      const category=row.insertCell(); category.className='category-label'; category.textContent=data.categories[log.category] || 'Khác';
      const message=row.insertCell(); message.className='message'; message.textContent=log.msg;
    }
  }
  async function loadLogs() {
    if (controller) controller.abort();
    controller=new AbortController();
    const current=controller;
    byId('apply-filters').disabled=true;
    byId('log-error').hidden=true;
    const params=new URLSearchParams(filters);
    params.set('page',String(page)); params.set('limit',byId('page-size').value);
    try {
      const response=await fetch('/api/admin/logs?'+params,{cache:'no-store',signal:current.signal});
      if (response.status===401 || response.status===403) { window.location.assign('/admin/login'); return; }
      const data=await response.json();
      if (!response.ok) throw new Error(data.message || 'Không tải được nhật ký.');
      const chosenCategory=byId('category').value, chosenSource=byId('source').value;
      fillOptions(byId('category'),data.categories,chosenCategory);
      fillOptions(byId('source'),Object.fromEntries(data.sources.map(source=>[source,source])),chosenSource);
      pages=data.pages;
      if (page>Math.max(1,pages)) {page=Math.max(1,pages); await loadLogs(); return;}
      renderRows(data);
      if (data.storage && byId('log-storage-note')) {
        const s=data.storage;
        byId('log-storage-note').textContent=s.stored ? `Kho log: ${s.stored.toLocaleString('vi-VN')} bản ghi · ${s.distinct_days} ngày có sự kiện · từ ${clock.format(new Date(s.first))} đến ${clock.format(new Date(s.last))}.` : 'Kho dữ liệu đang kết nối chưa có log.';
      }
      byId('result-summary').textContent=data.total.toLocaleString('vi-VN')+' bản ghi khớp bộ lọc · cập nhật '+clock.format(new Date());
      byId('page-summary').textContent=data.total ? `Trang ${page} / ${pages}` : 'Không có bản ghi';
      byId('previous-page').disabled=page<=1;
      byId('next-page').disabled=page>=pages;
      setExport();
    } catch (error) {
      if (error.name==='AbortError') return;
      byId('log-error').textContent=error.message+' Bảng dưới đây có thể là dữ liệu cũ; bấm Làm mới để thử lại.';
      byId('log-error').hidden=false;
    } finally {if (controller===current) byId('apply-filters').disabled=false;}
  }
  form.addEventListener('submit',event=>{event.preventDefault(); captureFilters(); page=1; loadLogs();});
  byId('reset-filters').addEventListener('click',()=>{form.reset();captureFilters();page=1;loadLogs();});
  byId('preset').addEventListener('change',()=>{byId('date').value='';});
  byId('refresh-logs').addEventListener('click',()=>loadLogs());
  byId('page-size').addEventListener('change',()=>{page=1;loadLogs();});
  byId('previous-page').addEventListener('click',()=>{if(page>1){page--;loadLogs();}});
  byId('next-page').addEventListener('click',()=>{if(page<pages){page++;loadLogs();}});
  setInterval(()=>{if(byId('auto-refresh').checked && !document.hidden) loadLogs();},15000);
  loadLogs();
})();
