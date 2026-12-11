"""Local-only CV scoring. A multilingual embedding model is loaded on CPU."""
import io
import math
import os
import re
import zipfile

SKILL_TERMS = ["Python", "Linux", "Docker", "AWS", "SQL", "Excel", "MISA", "Kế toán thuế", "Báo cáo tài chính", "Marketing", "Content Writing", "React", "Java", "AI Training", "RLHF", "NLP", "Fact-Checking", "Tiếng Anh", "Prompt Engineering", "Kubernetes", "Burp Suite", "OWASP Top 10", "Web Pentest", "SIEM", "Wazuh", "Wireshark", "PLC", "SCADA", "Logistics", "Quản lý kho", "Data Labeling", "CI/CD", "API Security"]
_model = None


def extract_text(filename, contents):
    if len(contents) > 5_000_000:
        raise ValueError("CV vượt quá 5 MB")
    lower = filename.lower()
    if lower.endswith(".pdf"):
        if not contents.startswith(b"%PDF"):
            raise ValueError("Tệp PDF không hợp lệ")
        import pymupdf as fitz
        try:
            with fitz.open(stream=contents, filetype="pdf") as doc:
                if len(doc) > 20:
                    raise ValueError("CV vượt quá 20 trang")
                return "\n".join(page.get_text() for page in doc)[:30000]
        except fitz.FileDataError as exc:
            raise ValueError("Không đọc được tệp PDF") from exc
    if lower.endswith(".docx"):
        if not contents.startswith(b"PK"):
            raise ValueError("Tệp DOCX không hợp lệ")
        from docx import Document
        try:
            with zipfile.ZipFile(io.BytesIO(contents)) as archive:
                members = archive.infolist()
                if len(members) > 200 or sum(member.file_size for member in members) > 10_000_000:
                    raise ValueError("Tệp DOCX quá lớn sau giải nén")
            doc = Document(io.BytesIO(contents))
            from docx.text.paragraph import Paragraph
            from docx.table import Table
            parts=[]
            for element in doc.element.body.iterchildren():
                if element.tag.endswith('}p'):parts.append(Paragraph(element,doc).text)
                elif element.tag.endswith('}tbl'):
                    for row in Table(element,doc).rows:
                        parts.append(' | '.join(dict.fromkeys(cell.text for cell in row.cells)))
            return "\n".join(parts)[:30000]
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Không đọc được tệp DOCX") from exc
    raise ValueError("Chỉ hỗ trợ PDF hoặc DOCX")


def skills(text):
    from .cv_knowledge import mentions
    return [label for label,item in mentions(text).items() if item['status']=='declared']


def semantic_similarities(cv_text, jobs):
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(os.getenv("AI_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"), device="cpu")
    descriptions=[' '.join([str(j.get('title','')), ' '.join(j.get('requirements') or []), str(j.get('description',''))[:6000]]) for j in jobs]
    vectors=_model.encode([cv_text[:30000]]+descriptions,normalize_embeddings=True)
    scores={}
    for job,vector in zip(jobs,vectors[1:]):
        if isinstance(job.get('id'),int):
            value=float(vectors[0] @ vector)
            scores[job['id']]=max(0.0,min(1.0,value)) if math.isfinite(value) else 0.0
    return scores


def match(cv_text, jobs, *, use_embeddings=True, semantic_scores=None):
    from .cv_assessment import assess
    if not isinstance(cv_text,str) or not cv_text.strip():
        raise ValueError('CV chưa có nội dung có thể đọc')
    cv_text=cv_text.strip()[:30000]
    result=assess(cv_text,jobs,semantic_scores)
    if use_embeddings and not semantic_scores and result['candidate_job_ids']:
        try:
            shortlist=[j for j in jobs if j.get('id') in result['candidate_job_ids']]
            semantic_scores=semantic_similarities(cv_text,shortlist)
            result=assess(cv_text,jobs,semantic_scores)
        except Exception:
            pass  # Never download or require the model in the gateway fallback.
    if semantic_scores:result['engine']='local_embedding'
    return result
