(() => {
  'use strict';
  const el=(tag,cls,text)=>{const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node;};
  const safeLink=value=>{try{const url=new URL(value,location.origin);return ['https:','http:'].includes(url.protocol)?url.href:null;}catch{return null;}};
  function empty(container,message='Chưa có việc làm để gợi ý. Hãy thử lại khi có thêm dữ liệu tuyển dụng.') {
    container.replaceChildren(el('p','cv-match-empty',message));
  }
  function loading(container) {
    container.replaceChildren();
    for(let i=0;i<3;i++){
      const card=el('div','cv-match-skeleton');card.setAttribute('aria-hidden','true');
      card.append(el('div','cv-skeleton-line'),el('div','cv-skeleton-line short'),el('div','cv-skeleton-line medium'));container.append(card);
    }
  }
  function skillGroup(label,values,kind) {
    const row=el('div','cv-match-skills'), title=el('span','cv-match-skill-label',label);
    row.append(title);
    values.slice(0,4).forEach(value=>row.append(el('span','cv-match-skill '+kind,value)));
    if(values.length>4)row.append(el('span','cv-skill-more','+'+(values.length-4)));
    return row;
  }
  function render(container,jobs,{onDetail}={}) {
    if(!jobs.length){empty(container);return;}
    container.replaceChildren();
    jobs.forEach((job,index)=>{
      const card=el('article','cv-match-card');
      const top=el('div','cv-match-top'), logo=el('img','cv-match-logo');
      logo.src=safeLink(job.logo_url || '/static/logos/default.svg') || '/static/logos/default.svg';logo.alt='';logo.loading='lazy';
      logo.addEventListener('error',()=>{logo.src='/static/logos/default.svg';},{once:true});
      const info=el('div','cv-match-info'), title=el('h4','cv-match-title',job.title || 'Chưa có tiêu đề');
      info.append(el('span','cv-match-rank','GỢI Ý '+String(index+1).padStart(2,'0')),title,el('p','cv-match-company',job.company || 'Chưa rõ doanh nghiệp'));
      const meta=el('div','cv-match-meta');
      if(job.province)meta.append(el('span','cv-location',job.province));
      if(job.job_type==='remote')meta.append(el('span','cv-remote','Làm từ xa'));
      if(job.salary_display)meta.append(el('span','cv-salary',job.salary_display));
      info.append(meta);
      const score=Number.isFinite(job.match_score) ? Math.max(0,Math.min(100,Math.round(job.match_score))) : null;
      const match=el('div','cv-match-score');
      match.append(el('strong','',score===null?'—':score+'%'),el('span','','Tương đồng'));
      if(score!==null){
        const track=el('div','cv-score-track'), fill=el('div','cv-score-fill');fill.style.width=score+'%';track.append(fill);
        track.setAttribute('role','meter');track.setAttribute('aria-label','Độ tương đồng nội dung CV');
        track.setAttribute('aria-valuemin','0');track.setAttribute('aria-valuemax','100');track.setAttribute('aria-valuenow',String(score));match.append(track);
      }
      top.append(logo,info,match);card.append(top);
      const details=el('div','cv-match-detail');
      const matched=Array.isArray(job.matched_skills)?job.matched_skills:[];
      const missing=Array.isArray(job.missing_skills)?job.missing_skills:[];
      if(matched.length)details.append(skillGroup('Trùng trong CV',matched,'matched'));
      else details.append(el('p','cv-no-skill','Chưa nhận diện kỹ năng trùng với tin này.'));
      if(missing.length)details.append(skillGroup('Cần đối chiếu',missing,'missing'));
      card.append(details);
      const footer=el('div','cv-match-footer'), provenance=el('p','cv-match-source');
      provenance.textContent=[job.source,job.posted_ago].filter(Boolean).join(' · ');
      const actions=el('div','cv-match-actions');
      if(Number.isInteger(job.id) && typeof onDetail==='function'){
        const button=el('button','cv-detail-button','Xem chi tiết');button.type='button';
        button.addEventListener('click',()=>onDetail(job.id));actions.append(button);
      }
      const url=job.apply_url && safeLink(job.apply_url);
      if(url){const apply=el('a','cv-original-link','Bài đăng gốc ↗');apply.href=url;apply.target='_blank';apply.rel='noopener noreferrer';actions.append(apply);}
      footer.append(provenance,actions);card.append(footer);container.append(card);
    });
  }
  window.CVResults={render,loading,empty};
})();
