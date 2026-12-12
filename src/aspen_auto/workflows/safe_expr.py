"""Pure AST-based mathematical expression evaluator (zero eval(), immune to CWE-95 sandbox escape)."""
from __future__ import annotations

import ast
import math
import operator
from typing import Any, Callable

_MAX_EXPR_LEN = 512
_MAX_AST_NODES = 64
_MAX_EXPONENT = 100.0


def _safe_pow(base: float, exp: float) -> float:
    if abs(exp) > _MAX_EXPONENT:
        raise ValueError(f"Exponent {exp} exceeds safety limit (+/-{_MAX_EXPONENT}).")
    if abs(base) > 1e6 and abs(exp) > 20.0:
        raise ValueError("Power operands exceed safety limit (potential overflow).")
    val = float(math.pow(base, exp))
    if not math.isfinite(val):
        raise ValueError("Power evaluation resulted in non-finite value.")
    return val


_BIN_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: _safe_pow,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCS: dict[str, Callable[..., float]] = {
    "abs": abs,
    "min": min,
    "max": max,
    "pow": _safe_pow,
    "round": round,
    "sqrt": math.sqrt,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
}


def safe_eval_math_expr(expr: str, variables: dict[str, Any]) -> float:
    """Safely evaluate an arithmetic objective expression using an explicit AST whitelist."""
    cleaned = expr.strip()
    if len(cleaned) > _MAX_EXPR_LEN:
        raise ValueError(f"Objective expression exceeds maximum length ({_MAX_EXPR_LEN} chars).")
    tree = ast.parse(cleaned, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > _MAX_AST_NODES:
        raise ValueError(f"Objective expression exceeds maximum AST complexity ({_MAX_AST_NODES} nodes).")

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return float(node.value)
            raise ValueError(f"Disallowed literal type in objective expression: {type(node.value).__name__}")
        if isinstance(node, ast.Name):
            if node.id in variables:
                return variables[node.id]
            raise ValueError(f"Unknown variable '{node.id}' in objective expression.")
        if isinstance(node, ast.BinOp):
            op_fn = _BIN_OPS.get(type(node.op))
            if op_fn is None:
                raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}")
            return float(op_fn(float(_eval(node.left)), float(_eval(node.right))))
        if isinstance(node, ast.UnaryOp):
            op_fn = _UNARY_OPS.get(type(node.op))
            if op_fn is None:
                raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
            return float(op_fn(float(_eval(node.operand))))
        if isinstance(node, ast.Subscript):
            seq = _eval(node.value)
            idx_val = int(_eval(node.slice))
            if not isinstance(seq, (list, tuple)):
                raise ValueError("Subscript is only allowed on numeric vectors like x[0].")
            return float(seq[idx_val])
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
                raise ValueError("Only whitelisted math functions are allowed in objective expressions.")
            if node.keywords:
                raise ValueError("Keyword arguments are not allowed in objective expressions.")
            args = [float(_eval(a)) for a in node.args]
            return float(_SAFE_FUNCS[node.func.id](*args))
        raise ValueError(f"Disallowed syntax node in objective expression: {type(node).__name__}")

    return float(_eval(tree))
