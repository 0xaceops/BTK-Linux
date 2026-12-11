"""Transparent occupational groups; unknown postings never default to software."""
import re
from urllib.parse import urlparse

INDUSTRIES = {
    'it': 'CNTT & Phần mềm', 'cybersecurity': 'An toàn thông tin', 'ai_training': 'Đào tạo AI & Gán nhãn',
    'engineering': 'Kỹ thuật & Điện tử', 'manufacturing': 'Sản xuất & Chất lượng',
    'logistics': 'Logistics & Xuất nhập khẩu', 'finance': 'Tài chính & Kế toán',
    'banking_insurance': 'Ngân hàng & Bảo hiểm', 'sales': 'Kinh doanh & Bán hàng',
    'marketing': 'Marketing & Thương mại điện tử', 'admin_hr': 'Hành chính & Nhân sự',
    'healthcare': 'Y tế & Dược phẩm', 'education': 'Giáo dục & Đào tạo',
    'hospitality': 'Nhà hàng & Khách sạn', 'tourism': 'Du lịch & Lữ hành',
    'retail': 'Bán lẻ & Dịch vụ khách hàng', 'real_estate': 'Bất động sản',
    'construction': 'Xây dựng & Kiến trúc', 'legal': 'Pháp lý & Tuân thủ',
    'design': 'Thiết kế & Sáng tạo', 'agriculture': 'Nông nghiệp & Thực phẩm',
    'energy': 'Năng lượng & Môi trường', 'other': 'Khác / Chưa xác định',
}
PATTERNS = [
    ('ai_training', r'ai train|gán nhãn|rlhf|annotation|label(?:l)?ing'),
    ('cybersecurity', r'cyber|\binfosec\b|information security|\b(?:cloud|network|application|data|product|systems?|it) security\b|\bsecurity (?:engineer|analyst|architect|consultant|operations|research|compliance|standards?)\b|penetration test|pentest|an toàn thông tin|an ninh mạng|bảo mật|\bsoc (?:analyst|engineer|lead|manager)\b|\b(?:red|blue) team\b'),
    ('finance', r'kế toán|kiểm toán|accountant|accounting|auditor|finance|financial|investment|đầu tư'),
    ('banking_insurance', r'ngân hàng|bảo hiểm|banking|insurance|tín dụng|credit officer'),
    ('admin_hr', r'nhân sự|hành chính|thư ký|human resource|recruiter|recruitment|talent acquisition|payroll|\bhr\b|secretary'),
    ('healthcare', r'bác sĩ|dược|điều dưỡng|y tế|medical|healthcare|pharmac|nurse|clinical'),
    ('education', r'giáo viên|giảng viên|giáo dục|teacher|lecturer|education|tutor|academic'),
    ('tourism', r'du lịch|lữ hành|tour guide|tourism|travel consultant'),
    ('hospitality', r'nhà hàng|khách sạn|đầu bếp|phục vụ|hotel|restaurant|chef|hospitality|barista'),
    ('construction', r'xây dựng|kiến trúc|construction|architectural|civil engineer|bim engineer'),
    ('real_estate', r'bất động sản|real estate|property manager'),
    ('legal', r'pháp lý|luật sư|pháp chế|legal|lawyer|paralegal|compliance'),
    ('agriculture', r'nông nghiệp|thực phẩm|agricultur|food science|thủy sản|chăn nuôi'),
    ('energy', r'năng lượng|môi trường|renewable|solar|environmental|energy engineer'),
    ('logistics', r'logistics|kho vận|xuất nhập khẩu|supply chain|warehouse|procurement|mua hàng|purchasing|giao nhận|vận tải|vận chuyển'),
    ('marketing', r'marketing|truyền thông|content|seo\b|e-commerce|thương mại điện tử|brand manager|social media|copywrit'),
    ('design', r'thiết kế|designer|graphic|creative director|illustrator|motion graphic'),
    ('sales', r'kinh doanh|sales|business development|account manager|account executive|telesales'),
    ('retail', r'bán lẻ|thu ngân|chăm sóc khách hàng|customer support|customer service|customer success|retail|cashier|store manager'),
    ('manufacturing', r'sản xuất|chất lượng|manufactur|production|quality control|qc supervisor|công nhân|\bcnc\b'),
    ('it', r'phần mềm|lập trình|công nghệ thông tin|software|developer|devops|full[ -]?stack|back[ -]?end|front[ -]?end|data scien|data engineer|machine learning|cloud engineer|platform engineer|\bIT\b|\bCNTT\b|\bSRE\b'),
    ('engineering', r'kỹ sư|kỹ thuật|engineer|cơ khí|điện tử|electrical|mechanical|maintenance|bảo trì|telecom|\b(?:soc|asic|fpga)\b'),
]


def classify(title, original='', fallback='other'):
    generic_engineer = False
    for value in (str(title or ''), str(original or '')):
        for industry, pattern in PATTERNS:
            if re.search(pattern, value, re.I):
                if industry == 'engineering':
                    generic_engineer = True
                    continue
                return industry
    return 'engineering' if generic_engineer else fallback if fallback in INDUSTRIES and fallback != 'it' else 'other'


def market_scope(job, country_hint=''):
    if any(x in str(job.province or '').casefold() for x in ('quốc tế', 'thị trường các nước')):
        return 'international'
    country = str(country_hint or '').strip().casefold()
    if country and country not in ('vn', 'vietnam', 'viet nam', 'việt nam', 'not available'):
        return 'international'
    if country in ('vn', 'vietnam', 'viet nam', 'việt nam'):
        return 'vietnam'
    location = (str(job.province or '') + ' ' + str(job.address or '')).casefold()
    if any(name in location for name in ('hà nội', 'hồ chí minh', 'đà nẵng', 'đồng nai', 'bình dương', 'long an', 'hải phòng', 'cần thơ', 'vietnam', 'việt nam', 'ha noi', 'ho chi minh')):
        return 'vietnam'
    host = (urlparse(job.source_url or '').hostname or '').removeprefix('www.')
    if host in ('careerviet.vn', 'itviec.com') and not any(name in location for name in ('quốc tế', 'nhật bản', 'japan', 'singapore', 'peru', 'usa', 'canada')):
        return 'vietnam'
    if job.job_type == 'remote' or any(name in location for name in ('quốc tế', 'thị trường các nước', 'peru', 'canada', 'germany')):
        return 'international'
    return 'unknown'
