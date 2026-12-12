"""Run the data steps of a povcalc native Stata do-file on a pandas frame.

The do-files ``generate_stata_do`` writes import and merge the public-use
CSVs, then build every unit, resource and threshold with a small part of
Stata: ``gen``, ``replace``, ``assert``, ``bysort ...: egen ... = total()``
and ``bysort ...: gen ... = _N``, with ``cond``, ``floor``, ``round``,
``min`` and ``max``. Tests start from a frame that
already holds the merged columns, run those steps, and compare the variables
the do-file builds with the engine's arrays.

Missing values follow Stata where the do-files can meet them: arithmetic on
a missing value is missing, ``total()`` skips it, and a comparison with a
missing value treats it as larger than every number.
"""

from __future__ import annotations

import ast
import re

import numpy as np
import pandas as pd

# The do-files build their units from section 4 on; sections 1-3 import and
# merge the CSVs into the columns a test frame already has.
_START = "* 4. Related-family reconstruction"
# Commands that read files, report results or test for variables the frame
# has: none of them builds a unit, resource or threshold.
_SKIP = (
    "capture ",
    "if _rc ",
    "quietly ",
    "display ",
    "summarize ",
    "version ",
    "clear",
    "set ",
)
_INTEGER_TYPES = {"byte", "int", "long"}

_GEN = re.compile(r"^gen (byte|int|long|float|double) (\w+)\s*=\s*(.+)$")
_REPLACE = re.compile(r"^replace (\w+)\s*=\s*(.+)$")
_ASSERT = re.compile(r"^assert (.+)$")
_COUNT = re.compile(
    r"^bysort (\w+): gen (byte|int|long|float|double) (\w+)\s*=\s*_N$"
)
_EGEN = re.compile(
    r"^bysort (\w+): egen (byte|int|long|float|double) (\w+)\s*=\s*total\((.+)\)$"
)


def _split_if(text: str) -> tuple[str, str | None]:
    """Split ``expr if cond`` at the ``if`` outside parentheses."""
    depth = 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and text.startswith(" if ", i):
            return text[:i].strip(), text[i + 4 :].strip()
    return text.strip(), None


def _to_python(expr: str) -> str:
    expr = re.sub(r"!(?!=)", " not ", expr)
    expr = expr.replace("&", " and ").replace("^", "**")
    # A lone "." is Stata's missing value.
    return re.sub(r"(?<![\w.])\.(?![\w.])", "MISSING", expr).strip()


def _round(x):
    # Stata rounds halves away from zero.
    return np.sign(x) * np.floor(np.abs(x) + 0.5)


def _stata_min(*args):
    out = args[0]
    for a in args[1:]:
        out = np.fmin(out, a)
    return out


def _stata_max(*args):
    out = args[0]
    for a in args[1:]:
        out = np.fmax(out, a)
    return out


def _cond(test, if_true, if_false):
    test = np.asarray(test, dtype=np.float64)
    # Stata's cond() takes the true branch for any nonzero value, missing too.
    return np.where(np.isnan(test) | (test != 0), if_true, if_false)


_FUNCS = {
    "cond": _cond,
    "floor": np.floor,
    "round": _round,
    "min": _stata_min,
    "max": _stata_max,
}


def _compare(op, left, right):
    left = np.asarray(left, dtype=np.float64)
    right = np.asarray(right, dtype=np.float64)
    # Missing sorts above every number.
    left = np.where(np.isnan(left), np.inf, left)
    right = np.where(np.isnan(right), np.inf, right)
    if isinstance(op, ast.Eq):
        return left == right
    if isinstance(op, ast.NotEq):
        return left != right
    if isinstance(op, ast.Lt):
        return left < right
    if isinstance(op, ast.LtE):
        return left <= right
    if isinstance(op, ast.Gt):
        return left > right
    if isinstance(op, ast.GtE):
        return left >= right
    raise ValueError(f"unsupported comparison {op}")


def _eval(node, env):
    if isinstance(node, ast.Expression):
        return _eval(node.body, env)
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id == "MISSING":
            return np.nan
        return env[node.id]
    if isinstance(node, ast.UnaryOp):
        value = _eval(node.operand, env)
        if isinstance(node.op, ast.USub):
            return -np.asarray(value, dtype=np.float64)
        if isinstance(node.op, ast.Not):
            return np.asarray(value, dtype=np.float64) == 0
        raise ValueError(f"unsupported unary {node.op}")
    if isinstance(node, ast.BinOp):
        left = np.asarray(_eval(node.left, env), dtype=np.float64)
        right = np.asarray(_eval(node.right, env), dtype=np.float64)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow):
            return left**right
        raise ValueError(f"unsupported operator {node.op}")
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        values = [
            np.asarray(_eval(v, env), dtype=np.float64) != 0
            for v in node.values
        ]
        return np.logical_and.reduce(values)
    if isinstance(node, ast.Compare):
        result = None
        left = _eval(node.left, env)
        for op, comparator in zip(node.ops, node.comparators):
            right = _eval(comparator, env)
            step = _compare(op, left, right)
            result = step if result is None else result & step
            left = right
        return result
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return _FUNCS[node.func.id](*[_eval(a, env) for a in node.args])
    raise ValueError(f"unsupported expression {ast.dump(node)}")


def _value(expr: str, env, n: int) -> np.ndarray:
    tree = ast.parse(_to_python(expr), mode="eval")
    out = np.asarray(_eval(tree, env), dtype=np.float64)
    return np.broadcast_to(out, (n,)).copy()


def _store(value: np.ndarray, kind: str) -> np.ndarray:
    if kind in _INTEGER_TYPES:
        return np.where(np.isnan(value), np.nan, np.trunc(value))
    return value


def data_steps(do_file: str) -> list[str]:
    """The do-file's commands from section 4 on, with continuations joined."""
    body = do_file.split(_START, 1)[1].split("\n", 1)[1]
    joined = re.sub(r"\s*///\s*\n\s*", " ", body)
    return [
        line.strip()
        for line in joined.splitlines()
        if line.strip()
        and not line.lstrip().startswith("*")
        and not line.strip().startswith(_SKIP)
    ]


def run_data_steps(do_file: str, frame: pd.DataFrame) -> pd.DataFrame:
    """Run the do-file's data steps on ``frame``; return the frame they build.

    Raises AssertionError when one of the do-file's own ``assert`` lines
    fails, and ValueError for a command outside the supported part of Stata.
    """
    df = frame.copy()
    n = len(df)
    env = {
        c: df[c].to_numpy(dtype=np.float64)
        for c in df.columns
        if _numeric(df[c])
    }
    for line in data_steps(do_file):
        if m := _COUNT.match(line):
            group, kind, name = m.groups()
            sizes = pd.Series(env[group]).groupby(env[group]).transform("size")
            env[name] = _store(sizes.to_numpy(dtype=np.float64), kind)
        elif m := _EGEN.match(line):
            group, kind, name, expr = m.groups()
            values = pd.Series(_value(expr, env, n))
            env[name] = _store(
                values.groupby(env[group])
                .transform(lambda s: s.sum(min_count=0))
                .to_numpy(),
                kind,
            )
        elif m := _GEN.match(line):
            # A test frame may already hold a variable the do-file builds
            # from the CSVs; the do-file's own version replaces it.
            kind, name, rest = m.groups()
            expr, cond = _split_if(rest)
            value = _value(expr, env, n)
            if cond is not None:
                value = np.where(_value(cond, env, n) != 0, value, np.nan)
            env[name] = _store(value, kind)
        elif m := _REPLACE.match(line):
            name, rest = m.groups()
            expr, cond = _split_if(rest)
            value = _value(expr, env, n)
            keep = (
                np.ones(n, dtype=bool)
                if cond is None
                else _value(cond, env, n) != 0
            )
            env[name] = np.where(keep, value, env[name])
        elif m := _ASSERT.match(line):
            expr, cond = _split_if(m.group(1))
            where = (
                np.ones(n, dtype=bool)
                if cond is None
                else _value(cond, env, n) != 0
            )
            ok = _value(expr, env, n) != 0
            if not ok[where].all():
                raise AssertionError(f"do-file assert failed: {line}")
        else:
            raise ValueError(f"unsupported Stata command: {line}")
    return pd.DataFrame(env, index=df.index)


def _numeric(series: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(
        series
    )
