"""Pure stdlib AST analyzer for Python cyclomatic, cognitive, and structural metrics."""

from __future__ import annotations

import ast
import io
import tokenize

from complexity_models import FileMetrics, FunctionMetric, TypeMetric


_CC_SINGLE_NODES = (
    ast.If,
    ast.IfExp,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
)

_EXEMPT_CLASS_BASES = frozenset(
    {
        "Protocol",
        "TypedDict",
        "NamedTuple",
        "Enum",
        "IntEnum",
        "StrEnum",
        "Flag",
        "IntFlag",
        "Exception",
        "BaseException",
    }
)


def _is_wildcard_case(case: ast.match_case) -> bool:
    if case.guard is not None:
        return False
    pattern = case.pattern
    return isinstance(pattern, ast.MatchAs) and pattern.pattern is None and pattern.name is None


def _cc_increment(node: ast.AST) -> int:
    if isinstance(node, _CC_SINGLE_NODES):
        return 1
    if isinstance(node, ast.BoolOp):
        return max(len(node.values) - 1, 0)
    if isinstance(node, ast.comprehension):
        return 1 + len(node.ifs)
    if isinstance(node, ast.match_case):
        return 0 if _is_wildcard_case(node) else 1
    return 0


def _compute_cyclomatic(func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    score = 1
    stack: list[ast.AST] = list(func_node.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        score += _cc_increment(node)
        stack.extend(ast.iter_child_nodes(node))
    return score


def _is_elif_branch(node: ast.If) -> bool:
    return len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If)


def _count_bool_transitions(node: ast.BoolOp) -> int:
    transitions = 1
    for value in node.values:
        if isinstance(value, ast.BoolOp):
            transitions += _count_bool_transitions_nested(value, type(node.op))
    return transitions


def _count_bool_transitions_nested(node: ast.BoolOp, parent_op: type[ast.boolop]) -> int:
    score = 0 if type(node.op) is parent_op else 1
    for value in node.values:
        if isinstance(value, ast.BoolOp):
            score += _count_bool_transitions_nested(value, type(node.op))
    return score


def _is_direct_recursion(node: ast.Call, func_name: str) -> bool:
    return isinstance(node.func, ast.Name) and node.func.id == func_name


class _CognitiveCounter:
    def __init__(self, func_name: str) -> None:
        self.func_name = func_name
        self.score = 0

    def visit_block(self, stmts: list[ast.stmt], nesting: int) -> None:
        for stmt in stmts:
            self.visit_node(stmt, nesting)

    def _visit_if(self, node: ast.If, nesting: int, *, is_elif: bool = False) -> None:
        self.score += 1 if is_elif else 1 + nesting
        self.visit_node(node.test, nesting)
        self.visit_block(node.body, nesting + 1)
        if _is_elif_branch(node):
            next_if = node.orelse[0]
            assert isinstance(next_if, ast.If)
            self._visit_if(next_if, nesting, is_elif=True)
        elif node.orelse:
            self.score += 1
            self.visit_block(node.orelse, nesting + 1)

    def _visit_loop(self, node: ast.For | ast.AsyncFor | ast.While, nesting: int) -> None:
        self.score += 1 + nesting
        self.visit_block(node.body, nesting + 1)
        if node.orelse:
            self.score += 1
            self.visit_block(node.orelse, nesting + 1)

    def _visit_try(self, node: ast.Try | ast.TryStar, nesting: int) -> None:
        self.visit_block(node.body, nesting)
        for handler in node.handlers:
            self.score += 1 + nesting
            self.visit_block(handler.body, nesting + 1)
        if node.orelse:
            self.score += 1
            self.visit_block(node.orelse, nesting + 1)
        self.visit_block(node.finalbody, nesting)

    def visit_node(self, node: ast.AST, nesting: int) -> None:
        if isinstance(node, ast.If):
            self._visit_if(node, nesting)
            return
        if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            self._visit_loop(node, nesting)
            return
        if isinstance(node, (ast.Try, ast.TryStar)):
            self._visit_try(node, nesting)
            return
        self._visit_expression_or_nested(node, nesting)

    def _visit_children(self, node: ast.AST, nesting: int) -> None:
        for child in ast.iter_child_nodes(node):
            self.visit_node(child, nesting)

    def _visit_expression_or_nested(self, node: ast.AST, nesting: int) -> None:
        if isinstance(node, (ast.IfExp, ast.Match)):
            self.score += 1 + nesting
            self._visit_children(node, nesting + 1)
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            self._visit_children(node, nesting + 1)
            return
        if isinstance(node, ast.BoolOp):
            self.score += _count_bool_transitions(node)
            return
        if isinstance(node, ast.Call) and _is_direct_recursion(node, self.func_name):
            self.score += 1
        self._visit_children(node, nesting)


def _compute_cognitive(func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    counter = _CognitiveCounter(func_node.name)
    counter.visit_block(func_node.body, 0)
    return counter.score


def _base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _has_dataclass_decorator(cls: ast.ClassDef) -> bool:
    for deco in cls.decorator_list:
        target = deco.func if isinstance(deco, ast.Call) else deco
        if _base_name(target) == "dataclass":
            return True
    return False


def _is_dunder(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")


def _is_small_dataclass(
    cls: ast.ClassDef,
    methods: list[ast.FunctionDef | ast.AsyncFunctionDef],
    wmc: int,
) -> bool:
    if not _has_dataclass_decorator(cls) or wmc > 4:
        return False
    return sum(1 for m in methods if not _is_dunder(m.name)) <= 1


def _is_substantive_class(
    cls: ast.ClassDef,
    methods: list[ast.FunctionDef | ast.AsyncFunctionDef],
    wmc: int,
) -> bool:
    bases = {_base_name(base) for base in cls.bases}
    if "TestCase" in bases:
        return False
    if bases & _EXEMPT_CLASS_BASES and wmc <= 3:
        return False
    return not _is_small_dataclass(cls, methods, wmc)


def _collect_top_level_types(tree: ast.Module) -> tuple[TypeMetric, ...]:
    types: list[TypeMetric] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        methods = [
            stmt
            for stmt in node.body
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        wmc = sum(_compute_cyclomatic(m) for m in methods)
        types.append(
            TypeMetric(
                name=node.name,
                line=node.lineno,
                wmc=wmc,
                method_count=len(methods),
                substantive=_is_substantive_class(node, methods, wmc),
            )
        )
    return tuple(types)


def _collect_functions(
    node: ast.AST,
    prefix: tuple[str, ...],
    out: list[FunctionMetric],
) -> None:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef):
            _collect_functions(child, (*prefix, child.name), out)
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qual_name = ".".join((*prefix, child.name))
            out.append(
                FunctionMetric(
                    name=qual_name,
                    line=child.lineno,
                    cyclomatic=_compute_cyclomatic(child),
                    cognitive=_compute_cognitive(child),
                )
            )
            _collect_functions(child, (*prefix, child.name), out)
        else:
            _collect_functions(child, prefix, out)


def _is_logical_line_token(tok: tokenize.TokenInfo) -> bool:
    return tok.type == tokenize.NEWLINE or (
        tok.type == tokenize.OP and tok.string == ";"
    )


def _count_physical_code_lines(source: str) -> int:
    return sum(
        1
        for line in source.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )


def count_python_code_lines(source: str) -> int:
    """Count logical statements using tokenize, falling back to physical NLOC."""
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        return sum(1 for tok in tokens if _is_logical_line_token(tok))
    except (tokenize.TokenError, IndentationError):
        return _count_physical_code_lines(source)


def analyze_python_source(source: str) -> FileMetrics | None:
    """Parse Python source and return function, type, and file-level metrics."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    metrics: list[FunctionMetric] = []
    _collect_functions(tree, (), metrics)
    branch_points = sum(m.cyclomatic - 1 for m in metrics)
    total_cc = 1 + branch_points if metrics else 0
    return FileMetrics(
        functions=tuple(metrics),
        total_cyclomatic=total_cc,
        types=_collect_top_level_types(tree),
        code_lines=count_python_code_lines(source),
    )
