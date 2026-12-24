"""Offline parser regression tests; standard library only, no CDP import."""
import ast
from pathlib import Path
import re
import unicodedata
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "engine.py"
SOURCE_BYTES = SOURCE.read_bytes()
tree = ast.parse(SOURCE_BYTES, filename=str(SOURCE))
engine = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "MuseEngine")
parser = next(n for n in engine.body if isinstance(n, ast.FunctionDef) and n.name == "_parse_quota")
# Compile the actual method unchanged. Avoid importing browser dependencies or
# constructing an engine, which could otherwise create profile directories.
subset = ast.Module(body=[ast.ClassDef(name="MuseEngine", bases=[], keywords=[],
                                     body=[parser], decorator_list=[])], type_ignores=[])
namespace = {"re": re, "unicodedata": unicodedata}
exec(compile(ast.fix_missing_locations(subset), str(SOURCE), "exec"), namespace)
parse = namespace["MuseEngine"]._parse_quota


class QuotaLocalizationTests(unittest.TestCase):
    def fields(self, text, **expected):
        result = parse(text)
        for key, value in expected.items():
            self.assertEqual(result.get(key), value, (key, result))
        return result

    def test_traditional_example(self):
        text = ("\u8a2d\u5b9a\n\u4e00\u822c\nMeta \u5e33\u6236\n\u7528\u91cf\n\u514d\u8cbb\u8a08\u5283\n"
                "\u6bcf\u661f\u671f\u4e0a\u9650\u6703\u65bc 10\u670830\u65e5\u91cd\u8a2d\n\u5df2\u7528 7%\n\u984d\u5916\u7684\u7b26\u5143\n\u6c38\u4e0d\u904e\u671f\n"
                "\u5df2\u4f7f\u7528 0%\uff08\u5269\u9918 20\u00a0\u5104\u500b\u6191\u8b49\uff09\n\u5347\u7d1a\n\u8a9e\u8a00\n\u5916\u89c0")
        result = self.fields(text, found=True, plan="\u514d\u8cbb\u8a08\u5283",
                             weekly_reset="10\u670830\u65e5", weekly_used_pct=7,
                             extra_used_pct=0, extra_expires="never",
                             extra_left="\u5269\u9918 20 \u5104\u500b\u6191\u8b49")
        self.assertNotIn("Meta \u5e33\u6236", result["raw"])
        self.assertNotIn("\u8a9e\u8a00", result["raw"])

    def test_original_english(self):
        self.fields("Settings\nGeneral\nUsage\nFree plan\nWeekly limit resets on Sep 30\n"
                    "1% used\nAdditional tokens\nNever expires\n0% used (2B tokens left)\nLanguage",
                    found=True, plan="Free plan", weekly_reset="Sep 30",
                    weekly_used_pct=1, extra_used_pct=0, extra_expires="never",
                    extra_left="2B tokens left")

    def test_simplified_example(self):
        self.fields("\u8bbe\u7f6e\n\u7528\u91cf\n\u514d\u8d39\u8ba1\u5212\n\u6bcf\u5468\u4e0a\u9650\u5c06\u4e8e 10\u670822\u65e5\u91cd\u7f6e\n\u5df2\u4f7f\u7528 12.5%\n"
                    "\u989d\u5916\u4ee4\u724c\n\u6c38\u4e0d\u8fc7\u671f\n\u5df2\u4f7f\u7528 0%\uff08\u5269\u4f59 20 \u4ebf\u4ee4\u724c\uff09\n\u8bed\u8a00",
                    found=True, plan="\u514d\u8d39\u8ba1\u5212", weekly_reset="10\u670822\u65e5",
                    weekly_used_pct=12.5, extra_used_pct=0, extra_expires="never",
                    extra_left="\u5269\u4f59 20 \u4ebf\u4ee4\u724c")

    def test_zero_is_success_and_integer(self):
        for text in ["0% used", "\u5df2\u7528 0%", "\u5df2\u4f7f\u7528 0%", "\u5df2\u7528 \uff10\uff05"]:
            with self.subTest(text=text):
                result = self.fields(text, found=True, weekly_used_pct=0)
                self.assertIs(type(result["weekly_used_pct"]), int)

    def test_decimal_percentages(self):
        for text in ["12.75% used", "\u5df2\u7528 12.75%", "\u5df2\u4f7f\u7528 \uff11\uff12\uff0e\uff17\uff15\uff05"]:
            with self.subTest(text=text):
                self.fields(text, found=True, weekly_used_pct=12.75)

    def test_plan_only_is_not_success(self):
        for plan in ["Free plan", "\u514d\u8cbb\u8a08\u5283", "\u514d\u8d39\u8ba1\u5212", "\u514d\u8cbb\u65b9\u6848"]:
            with self.subTest(plan=plan):
                result = self.fields(plan, found=False, plan=plan)
                self.assertNotIn("weekly_used_pct", result)

    def test_extra_only_is_not_weekly_usage(self):
        for text in ["Usage\nFree plan\nAdditional tokens\nNever expires\n0% used (2B tokens left)",
                     "\u7528\u91cf\n\u514d\u8cbb\u8a08\u5283\n\u984d\u5916\u7684\u7b26\u5143\n\u6c38\u4e0d\u904e\u671f\n\u5df2\u4f7f\u7528 0%\uff08\u5269\u9918 20 \u5104\u500b\u6191\u8b49\uff09",
                     "\u7528\u91cf\n\u514d\u8d39\u8ba1\u5212\n\u989d\u5916\u4ee4\u724c\n\u6c38\u4e0d\u8fc7\u671f\n\u5df2\u4f7f\u7528 20%\uff08\u5269\u4f59 10 \u4ebf\u4ee4\u724c\uff09",
                     "Usage\nExtra tokens\n7.5% used (10 tokens left)"]:
            with self.subTest(text=text):
                result = self.fields(text, found=False)
                self.assertNotIn("weekly_used_pct", result)
                self.assertIn("extra_used_pct", result)

    def test_unrelated_and_empty_text(self):
        for text in ["", None, "Settings\nGeneral", "Upgrade\n100% discount"]:
            with self.subTest(text=text):
                self.fields(text, found=False)

    def test_profile_and_language_are_excluded(self):
        result = self.fields("Profile\n99% used\nUsage\nFree plan\n0% used\nLanguage\n88% used",
                             found=True, weekly_used_pct=0)
        self.assertNotIn("99%", result["raw"])
        self.assertNotIn("88%", result["raw"])

    def test_percentage_upper_bound(self):
        self.fields("101% used", found=False)
        self.fields("100% used", found=True, weekly_used_pct=100)


if __name__ == "__main__":
    unittest.main(verbosity=2)
