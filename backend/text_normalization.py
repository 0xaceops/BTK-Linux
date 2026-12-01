"""Repair encoding mistakes without discarding valid Vietnamese characters."""
import re
import unicodedata
from ftfy import fix_text
from bs4 import BeautifulSoup

TEXT_FIELDS = ('title', 'company', 'province', 'address', 'salary_display', 'description',
               'skills', 'responsibilities', 'requirements', 'benefits')


def normalize_text(value):
    repaired = fix_text(str(value or ''), uncurl_quotes=False)
    repaired = unicodedata.normalize('NFC', repaired).replace('\xa0', ' ')
    repaired = re.sub(r'[ \t]+', ' ', repaired)
    return '\n'.join(line.strip() for line in repaired.splitlines()).strip()


def html_text(value):
    soup = BeautifulSoup(normalize_text(value), 'html.parser')
    for node in soup.select('script,style'):
        node.decompose()
    for node in soup.find_all(['p', 'li', 'div', 'h1', 'h2', 'h3', 'h4', 'br']):
        node.insert_before('\n')
    return normalize_text(soup.get_text(' ', strip=False))


def normalize_job(job):
    for field in TEXT_FIELDS:
        value = getattr(job, field)
        if isinstance(value, list):
            setattr(job, field, [normalize_text(item) for item in value])
        elif isinstance(value, str):
            setattr(job, field, normalize_text(value))
