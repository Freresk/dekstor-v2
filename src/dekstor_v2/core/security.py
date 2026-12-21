"""Safe template rendering and expression evaluation for user automations."""

from __future__ import annotations

import ast
import operator
import re
from typing import Any

_TEMPLATE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_.]*)\}")


def lookup(variables: dict[str, Any], path: str, default: Any = None) -> Any:
    current: Any = variables
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return default
    return current


def render(value: Any, variables: dict[str, Any]) -> Any:
    if isinstance(value, str):
        def replace(match: re.Match[str]) -> str:
            found = lookup(variables, match.group(1), default=match.group(0))
            return str(found)

        rendered = _TEMPLATE.sub(replace, value)
        return rendered
    if isinstance(value, list):
        return [render(item, variables) for item in value]
    if isinstance(value, dict):
        return {key: render(item, variables) for key, item in value.items()}
    return value


_ALLOWED_FUNCTIONS = {
    "len": len,
    "lower": lambda value: str(value).lower(),
    "upper": lambda value: str(value).upper(),
    "contains": lambda value, needle: str(needle).lower() in str(value).lower(),
    "startswith": lambda value, needle: str(value).lower().startswith(str(needle).lower()),
    "endswith": lambda value, needle: str(value).lower().endswith(str(needle).lower()),
    "int": int,
    "float": float,
    "str": str,
    "bool": bool,
    "abs": abs,
}

_ALLOWED_NODES = (
    ast.Expression,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.UnaryOp,
    ast.Not,
    ast.USub,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.Name,
    ast.Load,
    ast.Attribute,
    ast.Constant,
    ast.Call,
    ast.List,
    ast.Tuple,
    ast.Set,
    ast.BinOp,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Mod,
)

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
}


def safe_eval(expression: str, variables: dict[str, Any]) -> Any:
    """Evaluate a small boolean expression without exposing Python builtins."""
    expression = (expression or "").strip()
    if not expression:
        return False
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Некорректное условие: {exc.msg}") from exc

    def evaluate(node: ast.AST) -> Any:
        if not isinstance(node, _ALLOWED_NODES):
            raise ValueError(f"Недопустимая конструкция в условии: {type(node).__name__}")
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in variables:
                return variables[node.id]
            if node.id in {"true", "false"}:
                return node.id == "true"
            return None
        if isinstance(node, ast.Attribute):
            base = evaluate(node.value)
            if isinstance(base, dict):
                return base.get(node.attr)
            raise ValueError("Обращение к свойству разрешено только для объектов результата")
        if isinstance(node, ast.BoolOp):
            values = [bool(evaluate(value)) for value in node.values]
            return all(values) if isinstance(node.op, ast.And) else any(values)
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                return not bool(evaluate(node.operand))
            if isinstance(node.op, ast.USub):
                return -evaluate(node.operand)
            raise ValueError("Недопустимый унарный оператор")
        if isinstance(node, ast.Compare):
            left = evaluate(node.left)
            for op_node, comparator in zip(node.ops, node.comparators):
                right = evaluate(comparator)
                ops = {
                    ast.Eq: operator.eq,
                    ast.NotEq: operator.ne,
                    ast.Lt: operator.lt,
                    ast.LtE: operator.le,
                    ast.Gt: operator.gt,
                    ast.GtE: operator.ge,
                    ast.In: lambda a, b: a in b,
                    ast.NotIn: lambda a, b: a not in b,
                }
                operation = ops.get(type(op_node))
                if operation is None:
                    raise ValueError("Недопустимое сравнение")
                try:
                    if not operation(left, right):
                        return False
                except TypeError:
                    if not operation(str(left), str(right)):
                        return False
                left = right
            return True
        if isinstance(node, ast.BinOp):
            operation = _BIN_OPS.get(type(node.op))
            if operation is None:
                raise ValueError("Недопустимая арифметическая операция")
            return operation(evaluate(node.left), evaluate(node.right))
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return [evaluate(item) for item in node.elts]
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCTIONS:
                raise ValueError("Недопустимая функция в условии")
            if node.keywords:
                raise ValueError("Именованные аргументы в условиях не поддерживаются")
            return _ALLOWED_FUNCTIONS[node.func.id](*[evaluate(arg) for arg in node.args])
        raise ValueError("Недопустимое выражение")

    return evaluate(tree)


_COMPARISONS = {
    "eq": operator.eq,
    "==": operator.eq,
    "ne": operator.ne,
    "!=": operator.ne,
    "gt": operator.gt,
    ">": operator.gt,
    "gte": operator.ge,
    ">=": operator.ge,
    "lt": operator.lt,
    "<": operator.lt,
    "lte": operator.le,
    "<=": operator.le,
    "contains": lambda left, right: str(right).casefold() in str(left).casefold(),
    "not_contains": lambda left, right: str(right).casefold() not in str(left).casefold(),
    "starts": lambda left, right: str(left).casefold().startswith(str(right).casefold()),
    "ends": lambda left, right: str(left).casefold().endswith(str(right).casefold()),
}


def evaluate_condition(params: dict[str, Any], variables: dict[str, Any]) -> bool:
    if "expression" in params:
        return bool(safe_eval(str(params["expression"]), variables))
    if "condition" in params and not isinstance(params["condition"], bool):
        condition = params["condition"]
        if isinstance(condition, str) and not any(
            token in condition for token in ("==", "!=", ">", "<", " and ", " or ", "not ")
        ):
            return bool(lookup(variables, condition, False))
        return bool(safe_eval(str(condition), variables))
    if isinstance(params.get("condition"), bool):
        return bool(params["condition"])
    left = render(params.get("left"), variables)
    right = render(params.get("right"), variables)
    op = str(params.get("op", "eq")).lower()
    operation = _COMPARISONS.get(op)
    if operation is None:
        raise ValueError(f"Неизвестный оператор условия: {op}")
    try:
        return bool(operation(left, right))
    except TypeError:
        return bool(operation(str(left), str(right)))
