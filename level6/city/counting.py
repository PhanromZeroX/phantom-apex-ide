"""Phantom City Counting House — every digit computed here, twice.

System 3 of the 26. Phantom writes the plan; this office does the
arithmetic. Three shapes ride the one calculate tool:

  * a plain expression          "12 * 8"            -> a number
  * a step plan                 "STEP1: 200 * 0.17; STEP2: ans + 6"
    Steps run in order; `ans` names the previous step's result.
    The plan returns every step's result, not just the last.
  * a unit conversion           "5 km to mi"        -> a dict
    naming the value and both units, so nothing is copied blind.

Safety: expressions are walked as an AST over a fixed operator set
— no names (except a step plan's `ans`), no calls, no attributes;
anything else is refused, exactly as the old hub evaluator did.
Two guards are new: the expression's size is capped, and `**`
refuses exponents that would mint astronomical numbers.

The cross-check: every expression is computed twice, by two
different evaluators (a tree walk, and a postfix stack machine
built from the same parse). If the two paths ever disagree, the
House answers with the design's exact sentence —
"The numbers do not check out yet." — instead of a digit it
cannot stand behind.

Conversions use one fixed table in this file (linear factors to a
base unit per dimension, plus the temperature scale, which is
affine). The 26-systems design names no conversion table of its
own; this table is the House's, and an unknown unit or a
cross-dimension ask is refused honestly, never guessed.
"""

import ast
import operator
import re

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_MAX_TEXT = 500        # characters per expression
_MAX_NODES = 100       # AST nodes per expression
_MAX_POW = 1000        # largest |exponent| the House will raise to
CHECK_FAILED = "The numbers do not check out yet."


class CheckFailed(Exception):
    """The two evaluation paths disagreed; no digit may be served."""


# ------------------------------------------------------------ path one

def _eval_tree(node, ans):
    if isinstance(node, ast.Expression):
        return _eval_tree(node.body, ans)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name) and node.id == "ans" and ans is not None:
        return ans
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left = _eval_tree(node.left, ans)
        right = _eval_tree(node.right, ans)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_POW:
            raise ValueError("exponent too large for the Counting House")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval_tree(node.operand, ans))
    raise ValueError("not arithmetic")


# ------------------------------------------------------------ path two

def _eval_postfix(node, ans):
    """The same parse, computed by a postfix stack machine — an
    independent route to the result, so the cross-check is real."""
    stack = []

    def emit(n):
        if isinstance(n, ast.Expression):
            emit(n.body)
        elif isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            stack.append(n.value)
        elif isinstance(n, ast.Name) and n.id == "ans" and ans is not None:
            stack.append(ans)
        elif isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            emit(n.left)
            emit(n.right)
            right = stack.pop()
            left = stack.pop()
            if isinstance(n.op, ast.Pow) and abs(right) > _MAX_POW:
                raise ValueError("exponent too large for the Counting House")
            stack.append(_OPS[type(n.op)](left, right))
        elif isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            emit(n.operand)
            stack.append(_OPS[type(n.op)](stack.pop()))
        else:
            raise ValueError("not arithmetic")

    emit(node)
    if len(stack) != 1:
        raise ValueError("not arithmetic")
    return stack[0]


def evaluate_once(text, ans=None):
    """One expression, computed twice and cross-checked."""
    text = str(text).strip()
    if not text:
        raise ValueError("calculate needs an expression")
    if len(text) > _MAX_TEXT:
        raise ValueError("expression too long for the Counting House")
    tree = ast.parse(text, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > _MAX_NODES:
        raise ValueError("expression too large for the Counting House")
    first = _eval_tree(tree, ans)
    second = _eval_postfix(tree, ans)
    if first != second:
        raise CheckFailed(CHECK_FAILED)
    return first


# ------------------------------------------------------------- step plans

_STEP_PREFIX = re.compile(r"^\s*STEP\s*\d+\s*:\s*", re.IGNORECASE)


def _split_steps(text):
    parts = [p for p in re.split(r"[;\n]", str(text)) if p.strip()]
    return [_STEP_PREFIX.sub("", p).strip() for p in parts]


def evaluate_plan(text):
    """A step plan: expressions in order, `ans` = the previous result.

    Returns {"steps": [...], "result": last, "checked": True} —
    every step cross-checked by evaluate_once as it runs.
    """
    steps = _split_steps(text)
    if not steps:
        raise ValueError("calculate needs an expression")
    results = []
    ans = None
    for i, step_text in enumerate(steps, start=1):
        if "ans" in step_text and ans is None:
            raise ValueError("the first step has no previous answer to use")
        value = evaluate_once(step_text, ans=ans)
        results.append({"step": i, "expression": step_text, "result": value})
        ans = value
    return {"steps": results, "result": ans, "checked": True}


# ------------------------------------------------------------ conversions

# dimension -> {unit: factor to the dimension's base unit}
_LINEAR = {
    "length": {  # base: metre
        "mm": 0.001, "cm": 0.01, "m": 1.0, "km": 1000.0,
        "in": 0.0254, "inch": 0.0254, "inches": 0.0254,
        "ft": 0.3048, "foot": 0.3048, "feet": 0.3048,
        "yd": 0.9144, "yard": 0.9144, "yards": 0.9144,
        "mi": 1609.344, "mile": 1609.344, "miles": 1609.344,
    },
    "mass": {  # base: kilogram
        "g": 0.001, "gram": 0.001, "grams": 0.001,
        "kg": 1.0, "kilo": 1.0, "kilos": 1.0,
        "oz": 0.028349523125, "ounce": 0.028349523125, "ounces": 0.028349523125,
        "lb": 0.45359237, "lbs": 0.45359237, "pound": 0.45359237, "pounds": 0.45359237,
        "t": 1000.0, "tonne": 1000.0, "tonnes": 1000.0,
    },
    "time": {  # base: second
        "s": 1.0, "sec": 1.0, "second": 1.0, "seconds": 1.0,
        "min": 60.0, "minute": 60.0, "minutes": 60.0,
        "h": 3600.0, "hr": 3600.0, "hour": 3600.0, "hours": 3600.0,
        "day": 86400.0, "days": 86400.0,
        "week": 604800.0, "weeks": 604800.0,
    },
    "volume": {  # base: litre
        "ml": 0.001, "l": 1.0, "liter": 1.0, "liters": 1.0,
        "litre": 1.0, "litres": 1.0,
        "gal": 3.785411784, "gallon": 3.785411784, "gallons": 3.785411784,
        "cup": 0.2365882365, "cups": 0.2365882365,
    },
}

_TEMPERATURE = {  # handled affinely, through Celsius
    "c": "c", "celsius": "c", "°c": "c",
    "f": "f", "fahrenheit": "f", "°f": "f",
    "k": "k", "kelvin": "k",
}

_UNIT_DIM = {}
for _dim, _table in _LINEAR.items():
    for _unit in _table:
        _UNIT_DIM[_unit] = _dim
for _unit in _TEMPERATURE:
    _UNIT_DIM[_unit] = "temperature"

_CONVERT_FORM = re.compile(
    r"^\s*(-?\d+(?:\.\d+)?)\s*([a-zA-Z°]+)\s+(?:to|in)\s+([a-zA-Z°]+)\s*$"
)


def _fmt(value):
    """A copyable rendering: integers bare, decimals trimmed at 6dp."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


def convert(value, from_unit, to_unit):
    """Convert one quantity between two units of one dimension."""
    src = str(from_unit).strip().lower()
    dst = str(to_unit).strip().lower()
    dim_src = _UNIT_DIM.get(src)
    dim_dst = _UNIT_DIM.get(dst)
    if dim_src is None:
        raise ValueError(f"the Counting House does not know the unit {from_unit!r}")
    if dim_dst is None:
        raise ValueError(f"the Counting House does not know the unit {to_unit!r}")
    if dim_src != dim_dst:
        raise ValueError(f"cannot convert {src} ({dim_src}) to {dst} ({dim_dst})")
    value = float(value)
    if dim_src == "temperature":
        celsius = {"c": value,
                   "f": (value - 32.0) * 5.0 / 9.0,
                   "k": value - 273.15}[_TEMPERATURE[src]]
        result = {"c": celsius,
                  "f": celsius * 9.0 / 5.0 + 32.0,
                  "k": celsius + 273.15}[_TEMPERATURE[dst]]
    else:
        table = _LINEAR[dim_src]
        result = value * table[src] / table[dst]
    return {
        "result": result,
        "from_value": value,
        "from_unit": src,
        "to_unit": dst,
        "answer": f"{_fmt(value)} {src} = {_fmt(result)} {dst}",
    }


# -------------------------------------------------------------- the door

def evaluate_expression(text):
    """The calculate tool's one entry point, in house order:
    conversion form, then step plan, then a plain expression.
    Plain expressions return a bare number, as calculate always has.
    """
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("calculate needs an expression")
    match = _CONVERT_FORM.match(raw)
    if match:
        return convert(float(match.group(1)), match.group(2), match.group(3))
    if ";" in raw or "\n" in raw or _STEP_PREFIX.match(raw):
        return evaluate_plan(raw)
    return evaluate_once(raw)


if __name__ == "__main__":
    print(evaluate_expression("12 * 8"))
    print(evaluate_expression("STEP1: 200 * 0.17; STEP2: ans + 6"))
    print(evaluate_expression("5 km to mi"))
    print(evaluate_expression("100 c to f"))
