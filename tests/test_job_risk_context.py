import unittest
from backend.job_risk import assess


class ContextScreeningTests(unittest.TestCase):
    def test_contact_platforms_and_beauty_sales_are_not_evidence(self):
        result = assess('Tuyển tư vấn mỹ phẩm. Liên hệ Zalo hoặc Telegram. Thu nhập 1 triệu/ngày.')
        self.assertEqual(result['reasons'], [])

    def test_negative_fee_statements_are_not_payment_demands(self):
        for text in ['Không thu phí tuyển dụng, không cần đặt cọc.',
                     'Cảnh báo lừa đảo yêu cầu đặt cọc trước khi nhận việc.',
                     'Thu phí khách hàng theo bảng giá dịch vụ.']:
            with self.subTest(text=text):
                self.assertFalse(assess(text)['needs_review'])

    def test_explicit_payment_request_has_quoted_evidence(self):
        text = 'Yêu cầu đặt cọc và liên hệ Telegram.'
        result = assess(text)
        self.assertTrue(result['needs_review'])
        self.assertIn('Yêu cầu đặt cọc', result['reasons'][0]['evidence'])

    def test_denial_does_not_cancel_later_payment_demand(self):
        self.assertTrue(assess('Không thu phí tuyển dụng, nhưng cần nạp tiền để nhận việc.')['needs_review'])

    def test_secret_request_and_safety_instruction_are_distinct(self):
        self.assertTrue(assess('Ứng viên gửi mã OTP để xác nhận.')['needs_review'])
        self.assertFalse(assess('Không chia sẻ mã OTP cho bất kỳ ai.')['needs_review'])

    def test_salary_and_inexperience_alone_do_not_flag(self):
        self.assertFalse(assess('Lương 30 triệu/tháng. Không cần kinh nghiệm, được đào tạo.')['needs_review'])

    def test_repeated_text_does_not_inflate_score(self):
        text = 'Yêu cầu đặt cọc trước khi nhận việc.'
        self.assertEqual(assess(text)['score'], assess(text * 10)['score'])


if __name__ == '__main__':
    unittest.main()
