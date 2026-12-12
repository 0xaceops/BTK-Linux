"""Explainable local screening; signals request human review, not fraud verdicts."""
import re

VERSION = 'context-v1'


def assess(text):
    text = str(text or '')[:60000]
    reasons = {}
    for sentence in re.split(r'[\n!?;]|(?<!\d)\.(?!\d)', text):
        sentence = re.sub(r'\s+', ' ', sentence).strip()
        if not sentence:
            continue
        # Clauses keep a denial of fees separate from a later positive request.
        for clause in re.split(r'[,]|\b(?:nhưng|tuy nhiên|but|however)\b', sentence, flags=re.I):
            lower = clause.casefold()
            def add(code, label, weight):
                reasons.setdefault(code, {'code': code, 'label': label, 'evidence': clause.strip()[:240], 'weight': weight})
            denial = re.search(r'\b(?:không|chẳng|miễn|no|never|without)\b.{0,60}(?:thu|phí|cọc|nạp|payment|fee|deposit)', lower)
            warning = re.search(r'cảnh báo|cảnh giác|lừa đảo|không (?:được|nên)|do not|beware|scam', lower)
            customer = re.search(r'khách hàng|customer|client', lower)
            payment = re.search(r'nạp tiền|đặt cọc|tiền cọc|phí tuyển dụng|phí nhận việc|phí hồ sơ|recruitment fee|upfront payment', lower)
            request = re.search(r'yêu cầu|phải|cần|nộp|đóng|chuyển|thanh toán|trước khi|để (?:nhận|được)|required|must|pay', lower)
            if payment and request and not (denial or warning or customer):
                add('upfront_payment', 'Có yêu cầu ứng viên nộp tiền/cọc liên quan đến nhận việc', 80)
            if not warning and not re.search(r'không (?:cung cấp|chia sẻ|gửi)|do not share|never share', lower):
                if re.search(r'(?:gửi|cung cấp|chuyển|chia sẻ|send|share).{0,45}(?:mã otp|mật khẩu|password|one.time password)', lower):
                    add('secret_request', 'Có yêu cầu gửi mã OTP hoặc mật khẩu', 85)
            if not (denial or warning):
                if re.search(r'làm nhiệm vụ|gõ captcha|hoàn thành đơn', lower) and re.search(r'nạp tiền|chuyển tiền|đặt cọc|ứng tiền', lower):
                    add('paid_tasks', 'Nhiệm vụ/đơn hàng đi kèm việc ứng hoặc nạp tiền', 80)
                if re.search(r'cam kết|đảm bảo|guaranteed', lower) and re.search(r'(?:\d+\s*triệu.{0,12}(?:ngày|giờ))|thu nhập cao|high income', lower) and re.search(r'không cần (?:làm|kinh nghiệm)|việc nhẹ|no experience|no work', lower):
                    add('income_promise', 'Cam kết thu nhập cao kèm mô tả việc nhẹ/không cần kinh nghiệm', 40)
    rows = list(reasons.values())
    score = min(100, sum(row['weight'] for row in rows))
    return {'version': VERSION, 'score': score, 'needs_review': score > 70,
            'level': 'Cần kiểm tra' if score > 70 else 'Có dấu hiệu cần đối chiếu' if rows else 'Chưa thấy dấu hiệu theo bộ sàng lọc',
            'reasons': rows, 'method': 'Sàng lọc nội dung có ngữ cảnh trên máy nội bộ; chưa xác minh doanh nghiệp hay tính thật của tin.'}


def assess_job(job):
    parts = [job.title or '', job.description or '']
    for field in ('responsibilities', 'requirements', 'benefits'):
        parts.extend(str(value) for value in (getattr(job, field, None) or []))
    return assess('\n'.join(parts))
