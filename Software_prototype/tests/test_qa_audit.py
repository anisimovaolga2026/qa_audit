import datetime as dt
import importlib.util
import tempfile
import unittest
import sys
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "qa_audit.py"
spec = importlib.util.spec_from_file_location("qa_audit", MODULE_PATH)
qa = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = qa
assert spec.loader is not None
spec.loader.exec_module(qa)


class QaAuditTests(unittest.TestCase):
    def case(self, **overrides):
        data = dict(
            id="TC-1",
            title="Авторизація з коректними даними",
            preconditions="Користувач зареєстрований",
            steps="1. Відкрити сторінку входу. 2. Ввести логін і пароль. 3. Натиснути Увійти.",
            expected_result="Відкрито головну сторінку користувача.",
            last_updated="2026-08-01",
            status="Active",
        )
        data.update(overrides)
        return qa.TestCase(**data)

    def test_completeness_full(self):
        self.assertEqual(qa.metric_completeness(self.case()), 1.0)

    def test_completeness_missing_expected(self):
        self.assertEqual(qa.metric_completeness(self.case(expected_result="")), 0.75)

    def test_actuality_recent(self):
        score = qa.metric_actuality(self.case(last_updated="2026-08-01"), dt.date(2026, 8, 25))
        self.assertEqual(score, 1.0)

    def test_actuality_old(self):
        score = qa.metric_actuality(self.case(last_updated="2025-01-01"), dt.date(2026, 8, 25))
        self.assertEqual(score, 0.0)

    def test_unambiguity_clear(self):
        self.assertEqual(qa.metric_unambiguity(self.case()), 1.0)
        # Збіги всередині інших слів («некоректно», «швидкого») маркерами не вважаються.
        text_case = self.case(
            steps="Ввести некоректно сформований запит; відкрити сторінку швидкого входу",
            expected_result="Показано повідомлення про помилку",
        )
        self.assertEqual(qa.metric_unambiguity(text_case), 1.0)

    def test_unambiguity_vague(self):
        score = qa.metric_unambiguity(self.case(expected_result="Система працює коректно і нормально."))
        self.assertEqual(score, 0.5)

    def test_duplicate_uniqueness(self):
        a = self.case(id="TC-1")
        b = self.case(id="TC-2")
        scores = qa.uniqueness_scores([a, b])
        self.assertEqual(scores, [0.0, 0.0])

    def test_distinct_uniqueness(self):
        a = self.case(id="TC-1")
        b = self.case(
            id="TC-2",
            title="Видалення файлу",
            steps="1. Відкрити список файлів. 2. Обрати файл. 3. Натиснути Видалити.",
            expected_result="Файл відсутній у списку.",
        )
        scores = qa.uniqueness_scores([a, b])
        self.assertGreater(scores[0], 0.6)
        self.assertGreater(scores[1], 0.6)

    def test_integral_score_is_bounded(self):
        result = qa.assess_cases([self.case()], dt.date(2026, 8, 25))[0]
        self.assertGreaterEqual(result.quality_score, 0.0)
        self.assertLessEqual(result.quality_score, 1.0)

    def test_load_cases_missing_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "input.csv"
            csv_path.write_text(
                "X1,Тест,Прекон,Крок,Результат,2026-08-01,Active\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                qa.load_cases(csv_path)

    def test_load_cases_missing_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "input.csv"
            csv_path.write_text(
                "id,title,preconditions,steps,last_updated,status\n"
                "X1,Тест,Прекон,Крок,2026-08-01,Active\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "expected_result"):
                qa.load_cases(csv_path)

    def test_load_cases_no_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "input.csv"
            csv_path.write_text(
                "id,title,preconditions,steps,expected_result,last_updated,status\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                qa.load_cases(csv_path)

    def test_load_cases_generates_id_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "input.csv"
            csv_path.write_text(
                "id,title,preconditions,steps,expected_result,last_updated,status\n"
                ",Тест,Прекон,Крок,Результат,2026-08-01,Active\n",
                encoding="utf-8",
            )
            cases = qa.load_cases(csv_path)
            self.assertEqual(cases[0].id, "ROW-2")

    def test_actuality_invalid_date_format(self):
        score = qa.metric_actuality(self.case(last_updated="not-a-date"), dt.date(2026, 8, 25))
        self.assertEqual(score, 0.0)

    def test_actuality_future_date_clamped(self):
        score = qa.metric_actuality(self.case(last_updated="2027-01-01"), dt.date(2026, 8, 25))
        self.assertEqual(score, 1.0)

    def test_csv_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            csv_path = tmp / "input.csv"
            csv_path.write_text(
                "id,title,preconditions,steps,expected_result,last_updated,status\n"
                "TC-1,Login,User exists,Open login and submit credentials,Home page is displayed,2026-08-01,Active\n",
                encoding="utf-8",
            )
            out = tmp / "out"
            result = qa.analyze_file(csv_path, out, dt.date(2026, 8, 25))
            self.assertEqual(len(result), 1)
            self.assertTrue((out / "results.csv").exists())
            self.assertTrue((out / "summary.txt").exists())
            self.assertTrue((out / "quality_distribution.svg").exists())

    def test_recommendation_single_vague_marker(self):
        # Один нечіткий маркер (M4 = 0,75) уже формує рекомендацію.
        one_marker = {"M1": 1.0, "M2": 1.0, "M3": 1.0, "M4": 0.75}
        self.assertIn("замінити нечіткі формулювання", qa.recommendations_for(one_marker))
        # Без маркерів (M4 = 1,0) рекомендації немає.
        clean = {"M1": 1.0, "M2": 1.0, "M3": 1.0, "M4": 1.0}
        self.assertEqual(qa.recommendations_for(clean), "суттєвих зауважень не виявлено")

    def test_duplicate_references_are_mutual(self):
        cases = [
            self.case(id="A", title="Вхід"),
            self.case(id="B", title=" вхід "),
            self.case(id="C", title="Вихід"),
        ]
        self.assertEqual(qa.duplicate_references(cases), [["B"], ["A"], []])
        # Наскрізно: id дубліката потрапляє в duplicate_of і в текст рекомендації.
        result = qa.assess_cases(cases, dt.date(2026, 8, 25))
        self.assertEqual([r.duplicate_of for r in result], ["B", "A", ""])
        self.assertIn("збіг назви з: B", result[0].recommendations)
        self.assertNotIn("збіг назви з", result[2].recommendations)

    def test_empty_title_has_no_references(self):
        cases = [self.case(id="A", title=""), self.case(id="B", title="")]
        self.assertEqual(qa.duplicate_references(cases), [[], []])
        # M2 = 0, але порівнювати немає з ким: загальне формулювання без id.
        text = qa.recommendations_for({"M1": 0.75, "M2": 0.0, "M3": 1.0, "M4": 1.0})
        self.assertIn("перевірити тест-кейс на дублювання", text)
        self.assertNotIn("збіг назви з", text)

    def test_recommendation_names_duplicate_and_truncates(self):
        metrics = {"M1": 1.0, "M2": 0.0, "M3": 1.0, "M4": 1.0}
        text = qa.recommendations_for(metrics, ["A", "B", "C", "D", "E"])
        self.assertIn("збіг назви з: A, B, C та ще 2", text)
        self.assertIn("збіг назви з: A, B)", qa.recommendations_for(metrics, ["A", "B"]))


if __name__ == "__main__":
    unittest.main()
