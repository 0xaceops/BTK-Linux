"""Local-only CV scoring. A multilingual embedding model is loaded on CPU."""
import io
import math
import os
import re
import zipfile
from collections import Counter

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
            return "\n".join(p.text for p in doc.paragraphs)[:30000]
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Không đọc được tệp DOCX") from exc
    raise ValueError("Chỉ hỗ trợ PDF hoặc DOCX")


def skills(text):
    normalized = text.casefold()
    return [term for term in SKILL_TERMS if re.search(r"(?<!\w)" + re.escape(term.casefold()) + r"(?!\w)", normalized)]


def _lexical_cosine(a, b):
    words = lambda text: Counter(re.findall(r"\w+", text.casefold()))
    aa, bb = words(a), words(b)
    dot = sum(v * bb[k] for k, v in aa.items())
    denom = math.sqrt(sum(v * v for v in aa.values()) * sum(v * v for v in bb.values()))
    return dot / denom if denom else 0.0


def match(cv_text, jobs):
    global _model
    cv_text = cv_text.strip()[:30000]
    if not cv_text:
        raise ValueError("CV chưa có nội dung có thể đọc")
    detected = skills(cv_text)
    descriptions = [" ".join([j.get("title", ""), j.get("description", ""), " ".join(j.get("skills") or [])]) for j in jobs]
    similarities = []
    engine = "lexical"
    try:
        if _model is None:
            from sentence_transformers import SentenceTransformer
            _model = SentenceTransformer(os.getenv("AI_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"), device="cpu")
        vectors = _model.encode([cv_text] + descriptions, normalize_embeddings=True)
        similarities = [max(0.0, min(1.0, float(vectors[0] @ vector))) for vector in vectors[1:]]
        engine = "local_embedding"
    except Exception:
        similarities = [_lexical_cosine(cv_text, desc) for desc in descriptions]
    ranked = sorted(zip(jobs, similarities), key=lambda item: item[1], reverse=True)[:3]
    detected_names = {s.casefold() for s in detected}
    matched = [{**job, 'match_score':round(similarity*100),
                'matched_skills':[s for s in (job.get('skills') or []) if s.casefold() in detected_names],
                'missing_skills':[s for s in (job.get('skills') or []) if s.casefold() not in detected_names]}
               for job,similarity in ranked]
    market_skills = Counter(skill for j in matched for skill in (j.get("skills") or []) if skill)
    missing = [s for s, _ in market_skills.most_common() if s.casefold() not in {d.casefold() for d in detected}][:8]
    score = round(ranked[0][1] * 100) if ranked else 0
    advice = (f"Độ tương đồng nội dung cao nhất là {score}% trong {len(jobs)} tin đã đối chiếu."
              if ranked else 'Chưa có tin tuyển dụng để đối chiếu.')
    return {"score": score, "skills_detected": detected, "missing_skills": missing,
            "advice": advice, "matched_jobs": matched, "engine": engine, 'jobs_compared':len(jobs)}
