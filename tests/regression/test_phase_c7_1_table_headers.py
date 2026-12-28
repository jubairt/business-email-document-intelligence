import unittest

import document_processor


class TestPhaseC71TableHeaders(unittest.TestCase):
    def test_def01_multi_year_header_repair_p229_p230(self):
        # Page 229 table 0
        raw_229 = ["", "2017-18", "", "", "", "2021-22 2022-23 2023-24 2024-25"]
        exp_229 = ["", "2017-18", "2021-22", "2022-23", "2023-24", "2024-25"]
        act_229 = document_processor._repair_merged_date_headers(raw_229)
        self.assertEqual(len(act_229), len(raw_229))
        self.assertEqual(act_229, exp_229)

        # Page 230 table 0 (stray '2' + merged pair)
        raw_230_0 = ["", "2017-18", "2021-22", "2022-23 2", "", "2023-24 2024-25"]
        exp_230_0 = ["", "2017-18", "2021-22", "2022-23", "2023-24", "2024-25"]
        act_230_0 = document_processor._repair_merged_date_headers(raw_230_0)
        self.assertEqual(len(act_230_0), len(raw_230_0))
        self.assertEqual(act_230_0, exp_230_0)

        # Page 230 table 1
        raw_230_1 = ["", "", "2017-18", "2021-22", "", "", "2022-23 2023-24 2024-25"]
        exp_230_1 = ["", "", "2017-18", "2021-22", "2022-23", "2023-24", "2024-25"]
        act_230_1 = document_processor._repair_merged_date_headers(raw_230_1)
        self.assertEqual(len(act_230_1), len(raw_230_1))
        self.assertEqual(act_230_1, exp_230_1)

    def test_def02_multi_level_department_header_repair_p156_162(self):
        raw_156 = [
            "In £m",
            "2024-25.Core Department & Departmental Department & Departmental Agencies",
            "2024-25.Group",
            "2023-24.Core Agencies",
            "2023-24.Group",
        ]
        exp_156 = [
            "In £m",
            "2024-25.Core Department & Departmental Agencies",
            "2024-25.Group",
            "2023-24.Core Agencies",
            "2023-24.Group",
        ]
        act_156 = document_processor._repair_merged_date_headers(raw_156)
        self.assertEqual(len(act_156), 5)
        self.assertEqual(act_156, exp_156)

        # Negative test: unrelated 5-col header without structural evidence must remain untouched
        unrelated = ["In £m", "2024-25.Debt", "2024-25.Equity", "2023-24.Debt", "2023-24.Equity"]
        self.assertEqual(document_processor._repair_merged_date_headers(unrelated), unrelated)

    def test_def03_displaced_maturity_headers_p201_p202_p203(self):
        raw_202 = ["In £m", "Within 1 year", "1 to 2 years", "2 to 5 years", "years", "At Over 5 31 March 2025", "At 31 March 2024"]
        exp_202 = ["In £m", "Within 1 year", "1 to 2 years", "2 to 5 years", "Over 5 years", "At 31 March 2025", "At 31 March 2024"]
        self.assertEqual(document_processor._repair_merged_date_headers(raw_202), exp_202)

        raw_203 = ["In £m", "On demand", "Up to 3 months", "3 to 12 months", "1 to 5 years", "years", "At Over 5 31 March 2025"]
        exp_203 = ["In £m", "On demand", "Up to 3 months", "3 to 12 months", "1 to 5 years", "Over 5 years", "At 31 March 2025"]
        self.assertEqual(document_processor._repair_merged_date_headers(raw_203), exp_203)

    def test_def05_currency_footnote_header_p94_p95(self):
        raw_94 = ["£56", "2024-25.Actual Severance Received", "2024-25.Severance Entitlement", "2023-24.Actual Severance Received", "2023-24.Severance Entitlement"]
        act_94 = document_processor._repair_merged_date_headers(raw_94)
        self.assertEqual(act_94[0], "£ (footnote 56)")
        self.assertEqual(act_94[1:], raw_94[1:])

        # Negative test: normal currency label or non-col0 numeric not altered
        normal = ["In £m", "2024-25", "2023-24"]
        self.assertEqual(document_processor._repair_merged_date_headers(normal), normal)


if __name__ == "__main__":
    unittest.main()
