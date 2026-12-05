"""Summarize expected date exclusions without hiding access or parser failures."""
from collections import Counter
from .services import add_log


class DateExclusions:
    def __init__(self):
        self.counts = Counter()
        self.examples = {}

    def record(self, error, url):
        text = str(error)
        code = next((code for code in ('JOB_EXPIRED', 'JOB_TOO_OLD') if f'[{code}]' in text), None)
        if not code:
            return False
        self.counts[code] += 1
        self.examples.setdefault(code, (url, text))
        return True

    def log(self, db, source, synced):
        for code, count in self.counts.items():
            url, reason = self.examples[code]
            add_log(db, source.name, 'INFO' if synced else 'WARN',
                    f'[{code}] Bộ lọc ngày loại {count} tin; đây là kết quả lọc, không phải link lỗi. '
                    f'Ví dụ: {url}: {reason}')
