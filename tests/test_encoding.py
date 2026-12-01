from backend.text_normalization import normalize_text, html_text
from backend.verified_jobs import sections


def test_encoding_repair_preserves_vietnamese_and_is_idempotent():
    corrupted = 'Zimperium\xe2\x80\x99s \xc2\xa0 \xe2\x80\xa2 Python'
    fixed = normalize_text(corrupted)
    assert fixed == 'Zimperium’s • Python'
    assert normalize_text(fixed) == fixed
    good = 'Kế toán viên — Yêu cầu ứng viên: BHXH, BHYT'
    assert normalize_text(good) == good


def test_remote_div_bullets_and_combined_requirement_heading():
    html = '<div><strong>Key Responsibilities</strong></div><div>\xe2\x80\xa2 Build systems</div>' \
           '<div><strong>Requirements and Qualifications</strong></div><div>\xe2\x80\xa2 5+ years experience</div>'
    result = sections(html)
    assert result['responsibilities'] == ['• Build systems']
    assert result['requirements'] == ['• 5+ years experience']


def test_remotive_span_headings_and_brief_bullets():
    html = '<p><span>About the Role</span></p><p>Build WordPress sites.</p>' \
           '<p><strong>Key Responsibilities</strong></p><ul><li>Develop plugins</li></ul>' \
           '<p><span>You have:</span></p><ul><li>PHP experience</li></ul>'
    result = sections(html)
    assert result['responsibilities'] == ['Build WordPress sites.', 'Develop plugins']
    assert result['requirements'] == ['PHP experience']
    assert result['benefits'] == []
    assert '\n' in html_text(html)
