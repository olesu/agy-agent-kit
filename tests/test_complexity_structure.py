"""Focused unit tests for structural hygiene checks in complexity-guard."""

from __future__ import annotations

import io
from pathlib import Path
import unittest

import cli_runner
import complexity_evaluator as evaluator
import complexity_models as models
import python_complexity as py_cc
import swift_complexity as sw_cc
import swift_structure as sw_struct


def _type_map(metrics: models.FileMetrics | None) -> dict[str, models.TypeMetric]:
    assert metrics is not None
    return {ty.name: ty for ty in metrics.types}


def _file_metrics(
    *,
    types: tuple[models.TypeMetric, ...] = (),
    total_cc: int = 1,
    code_lines: int = 10,
) -> models.FileMetrics:
    return models.FileMetrics(
        functions=(), total_cyclomatic=total_cc, types=types, code_lines=code_lines
    )


def _eval(
    rel_path: str,
    current: models.FileMetrics,
    baseline: models.FileMetrics | None = None,
    *,
    language: models.Language = "python",
    policy: models.ComplexityPolicy | None = None,
) -> models.FileEvaluation:
    return evaluator.evaluate_file_complexity(
        rel_path,
        current,
        baseline,
        (),
        (),
        policy or models.ComplexityPolicy(),
        language=language,
    )


class PythonStructureTests(unittest.TestCase):
    def test_dataclass_dto_is_non_substantive(self) -> None:
        src = (
            "from dataclasses import dataclass\n"
            "@dataclass(frozen=True)\n"
            "class User:\n"
            "    name: str\n"
            "    def label(self) -> str:\n"
            "        return self.name\n"
        )
        ty = _type_map(py_cc.analyze_python_source(src))["User"]
        self.assertFalse(ty.substantive)
        self.assertEqual((ty.wmc, ty.method_count), (1, 1))

    def test_behavioral_class_is_substantive_with_wmc_and_methods(self) -> None:
        src = (
            "class Router:\n"
            "    def a(self, x):\n"
            "        return 1 if x else 0\n"
            "    def b(self, items):\n"
            "        for i in items:\n"
            "            if i > 0:\n"
            "                return i\n"
            "        return 0\n"
        )
        ty = _type_map(py_cc.analyze_python_source(src))["Router"]
        self.assertTrue(ty.substantive)
        self.assertEqual((ty.wmc, ty.method_count), (5, 2))

    def test_exempt_bases_and_testcase_are_non_substantive(self) -> None:
        src = (
            "class MyErr(Exception): pass\n"
            "class Port(Protocol):\n"
            "    def go(self): ...\n"
            "class Kind(Enum): A = 1\n"
            "class MyTests(unittest.TestCase):\n"
            "    def test_one(self): pass\n"
        )
        types = _type_map(py_cc.analyze_python_source(src))
        self.assertFalse(types["MyErr"].substantive)
        self.assertFalse(types["Port"].substantive)
        self.assertFalse(types["Kind"].substantive)
        self.assertFalse(types["MyTests"].substantive)

    def test_nloc_ignores_blanks_and_comment_lines(self) -> None:
        src = "# header\n\nx = 1\n  # indented comment\ny = 2\n"
        self.assertEqual(py_cc.count_python_code_lines(src), 2)

    def test_nloc_counts_wrapped_expression_as_one_logical_line(self) -> None:
        src = "items = (\n    1,\n    2,\n    3,\n)\n"
        self.assertEqual(py_cc.count_python_code_lines(src), 1)

    def test_nloc_counts_semicolon_statements_separately(self) -> None:
        self.assertEqual(py_cc.count_python_code_lines("a = 1; b = 2\n"), 2)

    def test_total_cyclomatic_ignores_extra_straight_line_helpers(self) -> None:
        single = "def run(x):\n    return x\n"
        split = (
            "def _a(x):\n    return x\n"
            "def _b(x):\n    return x\n"
            "def run(x):\n    return _b(_a(x))\n"
        )
        m_single = py_cc.analyze_python_source(single)
        m_split = py_cc.analyze_python_source(split)
        assert m_single is not None and m_split is not None
        self.assertEqual(m_single.total_cyclomatic, 1)
        self.assertEqual(m_split.total_cyclomatic, 1)

    def test_total_cyclomatic_increases_by_one_per_branch(self) -> None:
        src = (
            "def a(x):\n    return 1 if x else 0\n"
            "def b(y):\n    return 2 if y else 0\n"
        )
        metrics = py_cc.analyze_python_source(src)
        assert metrics is not None
        self.assertEqual(metrics.total_cyclomatic, 3)

    def test_total_cyclomatic_is_zero_without_functions(self) -> None:
        metrics = py_cc.analyze_python_source("VALUE = 1\n")
        assert metrics is not None
        self.assertEqual(metrics.total_cyclomatic, 0)


class SwiftStructureTests(unittest.TestCase):
    def test_merges_same_file_extension_and_exempts_small_error_enum(self) -> None:
        src = (
            "enum ServiceError: Error {\n"
            "    case failed\n"
            "}\n"
            "struct Service {\n"
            "    func start() {}\n"
            "}\n"
            "extension Service {\n"
            "    func stop(force: Bool) {\n"
            "        if force { return }\n"
            "    }\n"
            "}\n"
        )
        branching = (models.FunctionMetric(name="Service.stop", line=8, cyclomatic=2),)
        metrics = sw_struct.build_swift_file_metrics(src, branching)
        types = _type_map(metrics)
        self.assertEqual(sum(1 for t in metrics.types if t.substantive), 1)
        self.assertFalse(types["ServiceError"].substantive)
        self.assertEqual((types["Service"].wmc, types["Service"].method_count), (3, 2))
        self.assertEqual(metrics.total_cyclomatic, 2)

    def test_counts_multiple_substantive_classes_and_actors(self) -> None:
        src = (
            "final class First { var x = 0 }\n"
            "actor Second { var y = 0 }\n"
        )
        metrics = sw_struct.build_swift_file_metrics(src, ())
        self.assertEqual(sum(1 for t in metrics.types if t.substantive), 2)

    def test_braces_in_comments_and_strings_do_not_break_depth(self) -> None:
        src = (
            'let s = "} class Fake {"\n'
            "// } actor Ghost {\n"
            "struct Real {\n"
            "    func run() {}\n"
            "}\n"
        )
        metrics = sw_struct.build_swift_file_metrics(src, ())
        self.assertEqual([t.name for t in metrics.types], ["Real"])
        self.assertEqual(metrics.types[0].method_count, 1)

    def test_real_swiftlint_wmc_combines_branching_and_straight_line(self) -> None:
        src = (
            "struct Demo {\n"
            "    func straight() -> Int { return 1 }\n"
            "    func branchy(x: Int) -> Int {\n"
            "        if x > 0 { return 1 }\n"
            "        return 0\n"
            "    }\n"
            "}\n"
        )
        metrics = sw_cc.analyze_swift_source(src, filename="Demo.swift")
        assert metrics is not None
        ty = _type_map(metrics)["Demo"]
        self.assertEqual((ty.wmc, ty.method_count), (3, 2))

    def test_empty_swift_file_has_zero_total_cyclomatic(self) -> None:
        metrics = sw_struct.build_swift_file_metrics("// empty\n", ())
        self.assertEqual(metrics.total_cyclomatic, 0)


class StructuralEvaluationTests(unittest.TestCase):
    def test_type_wmc_ratchet_blocks_horizontal_splitting(self) -> None:
        old = _file_metrics(types=(models.TypeMetric("Svc", 1, wmc=20, method_count=4, substantive=True),))
        new = _file_metrics(types=(models.TypeMetric("Svc", 1, wmc=24, method_count=6, substantive=True),))
        res = _eval("src/svc.py", new, old)
        self.assertEqual([(v.kind, v.symbol) for v in res.violations], [("ratchet", "Svc")])
        self.assertIn("type WMC", res.violations[0].message)

    def test_type_method_count_ceiling_on_new_type(self) -> None:
        new = _file_metrics(types=(models.TypeMetric("God", 1, wmc=13, method_count=13, substantive=True),))
        res = _eval("src/god.py", new)
        self.assertEqual([(v.kind, v.symbol) for v in res.violations], [("ceiling", "God")])
        self.assertIn("type method count", res.violations[0].message)

    def test_swift_allows_one_substantive_type_python_allows_two(self) -> None:
        two = _file_metrics(
            types=(
                models.TypeMetric("A", 1, wmc=1, method_count=1, substantive=True),
                models.TypeMetric("B", 10, wmc=1, method_count=1, substantive=True),
            )
        )
        sw_res = _eval("Sources/App.swift", two, language="swift")
        py_res = _eval("src/app.py", two, language="python")
        self.assertEqual([v.kind for v in sw_res.violations], ["ceiling"])
        self.assertEqual(py_res.violations, ())

    def test_legacy_multi_type_file_passes_unchanged_fails_when_growing(self) -> None:
        two = _file_metrics(
            types=(
                models.TypeMetric("A", 1, wmc=1, method_count=1, substantive=True),
                models.TypeMetric("B", 10, wmc=1, method_count=1, substantive=True),
            )
        )
        three = _file_metrics(
            types=(
                *two.types,
                models.TypeMetric("C", 20, wmc=1, method_count=1, substantive=True),
            )
        )
        self.assertEqual(_eval("Sources/Legacy.swift", two, two, language="swift").violations, ())
        grown = _eval("Sources/Legacy.swift", three, two, language="swift")
        self.assertEqual([v.kind for v in grown.violations], ["ceiling"])

    def test_file_nloc_and_total_cc_ratchet_and_policy_override(self) -> None:
        old = _file_metrics(total_cc=65, code_lines=240)
        new = _file_metrics(total_cc=68, code_lines=250)
        res = _eval("src/big.py", new, old)
        self.assertEqual([v.kind for v in res.violations], ["ratchet", "ratchet"])
        self.assertIn("code lines: 240 -> 250 (+10)", res.delta_summary)
        policy = models.load_policy(
            {"complexity_guard": {"prod_max_code_lines": 500, "prod_code_lines_ratchet_floor": 400}}
        )
        self.assertEqual(policy.prod_max_code_lines, 500)
        self.assertEqual(policy.prod_code_lines_ratchet_floor, 400)


class CliRunnerTests(unittest.TestCase):
    def test_parse_porcelain_z_paths_handles_renames_and_deletions(self) -> None:
        raw = " M src/a.py\0?? src/b.swift\0 D src/gone.py\0R  src/new.py\0src/old.py\0"
        self.assertEqual(
            cli_runner.parse_porcelain_z_paths(raw),
            ["src/a.py", "src/b.swift", "src/new.py"],
        )

    def test_run_cli_check_changed_filters_sources_and_reports_violations(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            py_file = repo / "app.py"
            py_file.write_text("x = 1\n", encoding="utf-8")
            (repo / "README.md").write_text("# hi\n", encoding="utf-8")

            def fake_git(_args: list[str], _cwd: Path) -> tuple[int, str]:
                return 0, "?? app.py\0?? README.md\0"

            seen: list[Path] = []

            def fail_check(path: Path, _root: Path) -> models.FileEvaluation:
                seen.append(path)
                v = models.Violation("ceiling", "f", 1, "too complex")
                return models.FileEvaluation("app.py", False, (v,), "file total CC: 9")

            out = io.StringIO()
            rc = cli_runner.run_cli_check_changed(
                repo, out, fail_check, git_raw_runner=fake_git
            )
            self.assertEqual((rc, seen), (1, [py_file.resolve()]))
            self.assertIn("too complex", out.getvalue())

            ok_out = io.StringIO()
            ok_rc = cli_runner.run_cli_check_changed(
                repo,
                ok_out,
                lambda _p, _r: models.FileEvaluation("app.py", False, (), "ok"),
                git_raw_runner=fake_git,
            )
            self.assertEqual((ok_rc, ok_out.getvalue()), (0, ""))


if __name__ == "__main__":
    unittest.main()
