from pathlib import Path
from bs4 import BeautifulSoup
from backend.verified_jobs import detail_sections, sections


def test_careerviet_nested_benefits_stay_out_of_requirements():
    html = (Path(__file__).parent / 'fixtures/careerviet_nested_sections.html').read_text(encoding='utf-8')
    result = detail_sections(BeautifulSoup(html, 'html.parser'))
    assert len(result['responsibilities']) == 7
    assert len(result['requirements']) == 9
    assert len(result['benefits']) == 15
    assert result['requirements'][0].startswith('Kinh nghiệm')
    assert result['requirements'][-1].startswith('Độ tuổi')
    assert result['benefits'][0].startswith('Chế độ BHXH')
    assert 'Chế độ bảo hiểm' in result['benefits']
    assert not any('Yêu cầu công việc:' == line for line in result['requirements'])


def test_inline_bold_and_nested_lists_do_not_repeat_or_switch_sections():
    result = sections('<h2>Requirements</h2><ul><li><strong>Python</strong> experience<ul><li>SQL</li></ul></li></ul>'
                      '<p><b>Benefits:</b></p><p>Insurance<br>Paid leave</p>')
    assert result['requirements'] == ['Python experience', 'SQL']
    assert result['benefits'] == ['Insurance', 'Paid leave']


def test_unknown_heading_stops_section_and_no_invented_items():
    result = sections('<h2>Benefits</h2><p>Insurance</p><h2>About the company</h2><p>Company history</p>')
    assert result['benefits'] == ['Insurance']


def test_city_field_is_used_instead_of_careerviet_district():
    from backend.crawlers import province_from_address
    assert province_from_address({'addressRegion': 'Quận 10', 'addressLocality': 'Hồ Chí Minh'}) == 'TP. Hồ Chí Minh'
    assert province_from_address({'addressLocality': 'Huyện Long Thành', 'addressRegion': 'Đồng Nai'}) == 'Đồng Nai'
    assert province_from_address({'addressRegion': 'Quận 1'}) == 'Chưa xác định'
