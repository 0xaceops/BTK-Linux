"""Read the same fresh public pool without transferring benefits/full page blobs."""
from sqlalchemy import func,select

from .job_dates import posted_ago
from .job_freshness import recent_jobs_clause
from .models import Job
from .industries import classify
from .services import resolve_logo


def load_cv_jobs(db):
    fields=[Job.id,Job.title,Job.company,Job.industry,Job.sub_industry,Job.logo_url,
            Job.province,Job.job_type,Job.level,Job.salary_display,Job.published_at,
            Job.source,Job.apply_url,Job.skills,Job.requirements,
            func.substr(Job.description,1,10000).label('description')]
    rows=db.execute(select(*fields).where(Job.is_active.is_(True),Job.is_flagged.is_(False),
                    Job.is_demo.is_(False),recent_jobs_clause()).order_by(Job.published_at.desc(),Job.id.desc())).mappings()
    jobs=[]
    for row in rows:
        item=dict(row)
        item['industry']='ai_training' if item['sub_industry']=='ai_training' else classify(item['title'],item['sub_industry'],fallback=item['industry'])
        item['posted_ago']=posted_ago(item['published_at'])
        item['published_at']=item['published_at'].isoformat() if item['published_at'] else None
        if not item['logo_url'] or item['logo_url']=='/static/logos/default.svg':item['logo_url']=resolve_logo(item['company'],item['source'])
        jobs.append(item)
    return jobs
