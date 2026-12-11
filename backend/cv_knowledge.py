"""Small, explicit bilingual vocabulary. Related skills are NOT equivalences."""
import re
import unicodedata


def fold(value):
    return ''.join(c for c in unicodedata.normalize('NFD', str(value or '').casefold().replace('đ', 'd'))
                   if unicodedata.category(c) != 'Mn')


# label: (aliases, occupational group). Blank groups are transferable skills.
TERMS = {
    'Python': ('python 3|python3|lập trình python', 'it'),
    'JavaScript': ('javascript|ecmascript|js', 'it'),
    'TypeScript': ('typescript', 'it'),
    'Java': ('java', 'it'), 'C++': ('c plus plus', 'it'), 'C#': ('c sharp|csharp', 'it'),
    'React': ('reactjs|react.js|react js', 'it'), 'Node.js': ('nodejs|node js', 'it'),
    '.NET': ('dotnet|asp.net|aspnet', 'it'), 'PHP': ('php', 'it'),
    'SQL': ('structured query language|truy vấn sql|ngôn ngữ truy vấn có cấu trúc', 'it'),
    'PostgreSQL': ('postgres|postgresql', 'it'), 'MySQL': ('mysql', 'it'),
    'SQL Server': ('mssql|microsoft sql server', 'it'),
    'Linux': ('gnu/linux|ubuntu|debian|centos|rocky linux|red hat linux', 'it'),
    'Docker': ('docker|docker compose|container hóa', 'it'),
    'Kubernetes': ('k8s|kubernetes', 'it'), 'AWS': ('amazon web services|amazon aws', 'it'),
    'Azure': ('microsoft azure', 'it'), 'Git': ('git|quản lý phiên bản', 'it'),
    'CI/CD': ('ci cd|continuous integration|continuous delivery|tích hợp liên tục', 'it'),
    'REST API': ('restful|rest api|restful api', 'it'),
    'Machine Learning': ('học máy|machine learning', 'it'),
    'Excel': ('microsoft excel|ms excel|bảng tính excel', ''),
    'Google Sheets': ('google spreadsheet|google sheets', ''),
    'Word': ('microsoft word|ms word', ''), 'Power BI': ('powerbi|power bi', 'it'),
    'Tiếng Anh': ('english|tiếng anh|anh văn', ''),
    'Giao tiếp': ('communication skills|kỹ năng giao tiếp', ''),
    'Làm việc nhóm': ('teamwork|team work|làm việc nhóm', ''),
    'Quản lý dự án': ('project management|quản trị dự án', ''),
    'Burp Suite': ('burpsuite|burp suite|burp professional', 'cybersecurity'),
    'OWASP Top 10': ('owasp top10|owasp top ten|owasp top 10', 'cybersecurity'),
    'Web Pentest': ('web penetration testing|web pentesting|web pentest|pentest web|kiểm thử bảo mật web|kiểm thử xâm nhập web|kiểm thử xâm nhập ứng dụng web', 'cybersecurity'),
    'Pentest': ('penetration testing|penetration test|pentesting|kiểm thử xâm nhập', 'cybersecurity'),
    'An toàn thông tin': ('information security|infosec|cybersecurity|cyber security|an ninh mạng|attt', 'cybersecurity'),
    'API Security': ('bảo mật api|kiểm thử bảo mật api|api security', 'cybersecurity'),
    'SIEM': ('security information and event management|siem', 'cybersecurity'),
    'Wazuh': ('wazuh', 'cybersecurity'), 'Splunk': ('splunk', 'cybersecurity'),
    'Wireshark': ('wireshark', 'cybersecurity'), 'Nmap': ('nmap', 'cybersecurity'),
    'Ứng cứu sự cố': ('incident response|ứng phó sự cố|ứng cứu sự cố', 'cybersecurity'),
    'Quản trị mạng': ('network administration|networking|quản trị mạng|mạng máy tính', 'it'),
    'Quản lý rủi ro': ('risk management|quản trị rủi ro', 'legal'),
    'ISO 27001': ('iso27001|iso/iec 27001|iso 27001', 'cybersecurity'),
    'AI Training': ('ai trainer|huấn luyện ai|đào tạo ai', 'ai_training'),
    'Data Labeling': ('data labelling|data annotation|gán nhãn dữ liệu|data labeling', 'ai_training'),
    'RLHF': ('reinforcement learning from human feedback|rlhf', 'ai_training'),
    'NLP': ('natural language processing|xử lý ngôn ngữ tự nhiên', 'it'),
    'Fact-Checking': ('fact checking|kiểm chứng thông tin', 'ai_training'),
    'Prompt Engineering': ('thiết kế prompt|kỹ thuật prompt', 'ai_training'),
    'MISA': ('phần mềm misa|misa', 'finance'), 'SAP': ('sap erp|sap', ''),
    'Kế toán thuế': ('tax accounting|kê khai thuế|kế toán thuế', 'finance'),
    'Báo cáo tài chính': ('financial reporting|financial statements|bctc|lập báo cáo tài chính', 'finance'),
    'Hạch toán': ('bookkeeping|định khoản|hạch toán', 'finance'),
    'ACCA': ('association of chartered certified accountants', 'finance'),
    'Marketing': ('digital marketing|tiếp thị|marketing', 'marketing'),
    'Content Writing': ('copywriting|content creation|viết nội dung|sáng tạo nội dung', 'marketing'),
    'SEO': ('search engine optimization|tối ưu công cụ tìm kiếm', 'marketing'),
    'Google Ads': ('google adwords|google ads', 'marketing'),
    'Facebook Ads': ('meta ads|facebook advertising|quảng cáo facebook', 'marketing'),
    'Bán hàng': ('sales|selling|kỹ năng bán hàng', 'sales'),
    'Đàm phán': ('negotiation|đàm phán|thương lượng', 'sales'),
    'CRM': ('customer relationship management|crm', 'sales'),
    'Chăm sóc khách hàng': ('customer service|customer support|chăm sóc khách hàng', 'retail'),
    'Logistics': ('logistics|vận tải', 'logistics'),
    'Quản lý kho': ('warehouse management|quản trị kho|quản lý kho', 'logistics'),
    'Chuỗi cung ứng': ('supply chain|chuỗi cung ứng', 'logistics'),
    'Xuất nhập khẩu': ('import export|xuất nhập khẩu', 'logistics'),
    'Incoterms': ('incoterms', 'logistics'),
    'PLC': ('programmable logic controller|lập trình plc', 'engineering'),
    'SCADA': ('scada', 'engineering'), 'AutoCAD': ('auto cad|autocad', 'construction'),
    'SolidWorks': ('solid works|solidworks', 'engineering'),
    'BIM': ('building information modeling|building information modelling|bim', 'construction'),
    'Revit': ('autodesk revit|revit', 'construction'),
    'ISO 9001': ('iso9001|iso 9001', 'manufacturing'),
    'Kiểm soát chất lượng': ('quality control|kiểm soát chất lượng', 'manufacturing'),
    'Tuyển dụng': ('talent acquisition|recruitment|tuyển dụng', 'admin_hr'),
    'Tiền lương': ('payroll|c&b|tính lương', 'admin_hr'),
    'Luật lao động': ('labor law|labour law|luật lao động', 'legal'),
    'Soạn thảo hợp đồng': ('contract drafting|soạn thảo hợp đồng', 'legal'),
    'Photoshop': ('adobe photoshop|photoshop', 'design'),
    'Illustrator': ('adobe illustrator|illustrator', 'design'),
    'Figma': ('figma', 'design'), 'UI/UX': ('ux/ui|ui ux|user experience design', 'design'),
    'Giảng dạy': ('teaching|giảng dạy|đứng lớp', 'education'),
    'Soạn giáo án': ('lesson planning|soạn giáo án', 'education'),
    'Chăm sóc người bệnh': ('patient care|chăm sóc người bệnh|chăm sóc bệnh nhân', 'healthcare'),
    'GMP': ('good manufacturing practice|gmp', 'healthcare'),
    'GSP': ('good storage practice|gsp', 'healthcare'),
    'Lễ tân': ('front office|reception|lễ tân', 'hospitality'),
    'Quản lý buồng phòng': ('housekeeping|quản lý buồng phòng', 'hospitality'),
    'Hướng dẫn du lịch': ('tour guiding|tour guide|hướng dẫn du lịch', 'tourism'),
    'HACCP': ('haccp', 'agriculture'), 'VietGAP': ('viet gap|vietgap', 'agriculture'),
    'An toàn thực phẩm': ('food safety|an toàn thực phẩm', 'agriculture'),
    'Điện mặt trời': ('solar energy|solar power|điện mặt trời', 'energy'),
    'Đánh giá môi trường': ('environmental impact assessment|đánh giá tác động môi trường', 'energy'),
    'Bất động sản': ('real estate|bất động sản', 'real_estate'),
    'Tín dụng': ('credit analysis|thẩm định tín dụng|tín dụng', 'banking_insurance'),
    'Bảo hiểm': ('insurance|bảo hiểm', 'banking_insurance'),
    'OSCP': ('offensive security certified professional', 'cybersecurity'),
    'OSCP+': ('offsec certified professional plus', 'cybersecurity'),
    'CEH': ('certified ethical hacker', 'cybersecurity'),
    'CISSP': ('certified information systems security professional', 'cybersecurity'),
    'Security+': ('comptia security+|security plus', 'cybersecurity'),
    'CCNA': ('cisco certified network associate', 'it'),
    'CCNP': ('cisco certified network professional', 'it'),
    'AWS Certified Solutions Architect': ('aws certified solutions architect|aws solutions architect associate|saa-c03', 'it'),
    'IELTS': ('ielts', ''), 'TOEIC': ('toeic', ''), 'PMP': ('project management professional', ''),
}
CERTIFICATES = {'OSCP','OSCP+','CEH','CISSP','Security+','CCNA','CCNP','AWS Certified Solutions Architect','IELTS','TOEIC','PMP','ACCA'}
# Directed support only. A certificate is evidence of related knowledge, not a
# verified substitute for work experience, a tool or another required certificate.
RELATED = {
    'SQL': {'PostgreSQL':.65,'MySQL':.65,'SQL Server':.65},
    'Excel': {'Google Sheets':.55}, 'Google Sheets': {'Excel':.55},
    'Pentest': {'Web Pentest':.8,'OSCP':.65,'OSCP+':.7,'CEH':.4},
    'Web Pentest': {'Pentest':.6,'OSCP':.65,'OSCP+':.7,'CEH':.35},
    'An toàn thông tin': {'Web Pentest':.6,'SIEM':.5,'CISSP':.65,'Security+':.5,'CEH':.4,'OSCP':.5},
    'SIEM': {'Wazuh':.8,'Splunk':.8},
    'Quản trị mạng': {'CCNA':.65,'CCNP':.8},
    'Quản lý rủi ro': {'CISSP':.5},
    'AWS': {'AWS Certified Solutions Architect':.6},
    'Tiếng Anh': {'IELTS':.65,'TOEIC':.6},
    'Quản lý dự án': {'PMP':.65},
    'Báo cáo tài chính': {'ACCA':.5},
    'CCNA': {'CCNP':.65}, 'OSCP': {'OSCP+':.8},
}
PATTERNS = {label: re.compile(r'(?<!\w)(?:'+'|'.join(re.escape(fold(t)) for t in sorted({label,*aliases.split('|')},key=len,reverse=True))+r')(?!\w)')
            for label,(aliases,_) in TERMS.items()}
ALIAS_LABELS={}
for label,(aliases,_) in TERMS.items():
    for alias in {fold(label),*(fold(a) for a in aliases.split('|'))}:
        ALIAS_LABELS.setdefault(alias,set()).add(label)
CANDIDATES=re.compile(r'(?<!\w)(?:'+'|'.join(re.escape(a) for a in sorted(ALIAS_LABELS,key=len,reverse=True))+r')(?!\w)')


def clauses(text):
    return [part.strip(' -•\t') for part in re.split(r'\n|;|(?<=[.!?])\s+|\b(?:nhưng|nhung|but|however|tuy nhiên)\b',str(text)) if part.strip()]


def mentions(text):
    found = {}
    for original in clauses(text):
        normalized = fold(original)
        candidates=set().union(*(ALIAS_LABELS[hit[0]] for hit in CANDIDATES.finditer(normalized)))
        certificate_spans=[hit.span() for cert in CERTIFICATES & candidates for hit in PATTERNS[cert].finditer(normalized)]
        for label, pattern in PATTERNS.items():
            if label not in candidates:continue
            blocked=certificate_spans if label not in CERTIFICATES else []
            if label in ('Pentest','SQL'):
                parent={'Pentest':'Web Pentest','SQL':'SQL Server'}[label]
                blocked=blocked+[hit.span() for hit in PATTERNS[parent].finditer(normalized)]
            hit = next((h for h in pattern.finditer(normalized) if not any(start<=h.start() and h.end()<=end for start,end in blocked)),None)
            if not hit:
                continue
            # OSCP+ and C++ must not be collapsed into shorter names.
            if label=='OSCP' and hit.end()<len(normalized) and normalized[hit.end()]=='+':
                continue
            before = normalized[max(0,hit.start()-65):hit.start()]
            before=re.split(r'da co|da su dung|thanh thao|earned|obtained|proficient in',before)[-1]
            before = re.sub(r'khong chi|not only','',before)
            negated = bool(re.search(r'(?:chua (?:biet|co|tung|su dung|lam)|khong (?:biet|co|su dung)|no (?:experience|knowledge)|not (?:familiar|experienced)|never used|without)\b[^;]{0,45}$',before))
            pending = bool(re.search(r'(?:dang hoc|dang luyen|du dinh|du kien thi|chuan bi|on thi|studying|preparing|planning|working toward|in progress)\b[^;]{0,50}$',before))
            pending = pending or bool(re.match(r'\s*(?:\([^)]*(?:in progress|dang hoc)|in progress)',normalized[hit.end():]))
            status='negated' if negated else 'in_progress' if pending else 'declared'
            practice=bool(re.search(r'\b(?:trien khai|xay dung|phat trien|van hanh|thiet ke|phan tich|hach toan|toi uu|kiem thu|built|implemented|developed|managed|deployed|tested|analyzed)\b',normalized))
            item={'skill':label,'status':status,'evidence':original[max(0,hit.start()-70):hit.end()+130][:240],'practice':practice,
                  'alias':original[hit.start():hit.end()]}
            # A negative or study statement cannot override an independent,
            # affirmative claim. All claims remain self-reported, not verified.
            quality={'negated':0,'in_progress':1,'declared':2}
            current=found.get(label)
            if current is None or (quality[status],practice) > (quality[current['status']],current['practice']):
                found[label]=item
    return found
