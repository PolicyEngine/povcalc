"""Run the data steps of a povcalc native Stata do-file on a pandas frame.

The do-files ``generate_stata_do`` writes import and merge the public-use
CSVs, then build every unit, resource and threshold with a small part of
Stata: ``gen``, ``replace``, ``assert``, ``bysort ...: egen ... = total()``
and ``bysort ...: gen ... = _N``, with ``cond``, ``floor``, ``round``,
``min`` and ``max``. Tests start from the loader's merged frame, run the
steps from section 4 on, and compare the variables the do-file builds with
the engine's arrays.

The interpreter sees only the columns the do-file imports: the person CSV's
columns, which the caller passes, plus the family and household columns
sections 1-3 keep and rename. Missing values follow Stata where the do-files
can meet them: arithmetic on a missing value is missing, division by zero is
missing, ``total()`` skips missing values, a missing ``bysort`` key forms its
own group, and a comparison with a missing value treats it as larger than
every number. Without ``asdouble``, ``import delimited`` stores decimal
columns as floats, so the interpreter rounds them to single precision.

Anything outside that part of Stata raises ValueError rather than being
guessed at: an unknown command, ``gen`` of a variable that exists, storage
that would truncate, ``!`` that is not ``!(...)``, chained comparisons or
powers, and ``round()`` of a negative half.
"""

from __future__ import annotations

import ast
import re

import numpy as np
import pandas as pd

_START = "* 4. Related-family reconstruction"
# Lines that only print results; they change no variable.
_OUTPUT = (
    re.compile(r"^quietly summarize \w+ \[aw=\w+\]( if .+)?$"),
    re.compile(r'^display ".*$'),
)
_INTEGER_RANGES = {
    "byte": (-127, 100),
    "int": (-32767, 32740),
    "long": (-2_147_483_647, 2_147_483_620),
}

_GEN = re.compile(r"^gen (byte|int|long|float|double) (\w+)\s*=\s*(.+)$")
_REPLACE = re.compile(r"^replace (\w+)\s*=\s*(.+)$")
_ASSERT = re.compile(r"^assert (.+)$")
_COUNT = re.compile(
    r"^bysort (\w+): gen (byte|int|long|float|double) (\w+)\s*=\s*_N$"
)
_EGEN = re.compile(
    r"^bysort (\w+): egen (byte|int|long|float|double) (\w+)\s*=\s*total\((.+)\)$"
)
_CONFIRM = re.compile(r"^capture confirm variable (\w+)$")
_IF_RC = re.compile(r"^if _rc (.+)$")
_KEEP = re.compile(r"^keep ([A-Z0-9_ ]+)$")
_RENAME_LIST = re.compile(r"^rename \(([\w ]+)\)\s+\(([\w ]+)\)$")
_RENAME = re.compile(r"^rename (\w+) (\w+)$")
_GEN_NAME = re.compile(r"^gen (?:byte|int|long|float|double) (\w+)\s*=")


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
    if re.search(r"!(?![=(])", expr):
        raise ValueError(f"only !(...) is modeled: {expr}")
    # Stata's ! binds tighter than any operator, as a function call does.
    expr = re.sub(r"!(?=\()", "_not", expr)
    expr = expr.replace("&", " and ").replace("|", " or ").replace("^", "**")
    # A lone "." is Stata's missing value.
    return re.sub(r"(?<![\w.])\.(?![\w.])", "MISSING", expr).strip()


def _round(x):
    x = np.asarray(x, dtype=np.float64)
    if ((x < 0) & (x - np.floor(x) == 0.5)).any():
        raise ValueError("round() of a negative half is not modeled")
    return np.floor(x + 0.5)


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


def _not(value):
    value = np.asarray(value, dtype=np.float64)
    # !missing is 0, as missing is nonzero.
    return (value == 0).astype(np.float64)


_FUNCS = {
    "cond": _cond,
    "floor": np.floor,
    "round": _round,
    "min": _stata_min,
    "max": _stata_max,
    "_not": _not,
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
        if node.id not in env:
            raise ValueError(f"variable {node.id} not found")
        return env[node.id]
    if isinstance(node, ast.UnaryOp):
        value = _eval(node.operand, env)
        if isinstance(node.op, ast.USub):
            return -np.asarray(value, dtype=np.float64)
        raise ValueError(f"unsupported unary {node.op}")
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Pow) and any(
            isinstance(side, ast.BinOp) and isinstance(side.op, ast.Pow)
            for side in (node.left, node.right)
        ):
            raise ValueError("chained powers are not modeled")
        left = np.asarray(_eval(node.left, env), dtype=np.float64)
        right = np.asarray(_eval(node.right, env), dtype=np.float64)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            with np.errstate(divide="ignore", invalid="ignore"):
                return np.where(right == 0, np.nan, left / right)
        if isinstance(node.op, ast.Pow):
            if np.isnan(left).any() or np.isnan(right).any():
                raise ValueError("powers of missing values are not modeled")
            return left**right
        raise ValueError(f"unsupported operator {node.op}")
    if isinstance(node, ast.BoolOp):
        values = [
            np.asarray(_eval(v, env), dtype=np.float64) != 0
            for v in node.values
        ]
        if isinstance(node.op, ast.And):
            return np.logical_and.reduce(values)
        return np.logical_or.reduce(values)
    if isinstance(node, ast.Compare):
        if len(node.ops) != 1:
            raise ValueError("chained comparisons are not modeled")
        return _compare(
            node.ops[0],
            _eval(node.left, env),
            _eval(node.comparators[0], env),
        )
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return _FUNCS[node.func.id](*[_eval(a, env) for a in node.args])
    raise ValueError(f"unsupported expression {ast.dump(node)}")


def _value(expr: str, env, n: int) -> np.ndarray:
    tree = ast.parse(_to_python(expr), mode="eval")
    out = np.asarray(_eval(tree, env), dtype=np.float64)
    return np.broadcast_to(out, (n,)).copy()


def _store(value: np.ndarray, kind: str, name: str) -> np.ndarray:
    if kind == "float":
        return value.astype(np.float32).astype(np.float64)
    if kind in _INTEGER_RANGES:
        lo, hi = _INTEGER_RANGES[kind]
        present = value[~np.isnan(value)]
        if (present != np.trunc(present)).any():
            raise ValueError(f"{kind} {name} would get a non-integer value")
        if ((present < lo) | (present > hi)).any():
            raise ValueError(f"{kind} {name} would get a value out of range")
    return value


def _logical_lines(text: str) -> list[str]:
    joined = re.sub(r"\s*///\s*\n\s*", " ", text)
    return [
        line.strip()
        for line in joined.splitlines()
        if line.strip() and not line.lstrip().startswith("*")
    ]


def imported_columns(do_file: str, person_columns) -> set[str]:
    """The variables sections 1-3 leave in memory: the person CSV's columns
    and the family and household columns the do-file keeps or builds."""
    available = set(person_columns)
    for line in _logical_lines(do_file.split(_START, 1)[0]):
        if m := _KEEP.match(line):
            available.update(m.group(1).split())
        elif m := _RENAME_LIST.match(line):
            available.update(m.group(2).split())
        elif m := _RENAME.match(line):
            available.add(m.group(2))
        elif m := _GEN_NAME.match(line):
            available.add(m.group(1))
    return available


def data_steps(do_file: str) -> list[str]:
    """The do-file's commands from section 4 on, with continuations joined."""
    return _logical_lines(do_file.split(_START, 1)[1].split("\n", 1)[1])


def run_data_steps(
    do_file: str, frame: pd.DataFrame, person_columns
) -> pd.DataFrame:
    """Run the do-file's data steps on ``frame``; return the frame they build.

    ``person_columns`` names the columns of the person CSV the frame came
    from. Raises AssertionError when one of the do-file's own ``assert``
    lines fails, and ValueError for anything outside the modeled part of
    Stata.
    """
    df = frame.copy()
    n = len(df)
    available = imported_columns(do_file, person_columns)
    person_import = re.search(
        r'^import delimited using "pppub\d+\.csv", (.+)$', do_file, re.M
    )
    as_double = person_import is not None and "asdouble" in (
        person_import.group(1).split()
    )
    env = {}
    for c in df.columns:
        if c not in available or not _numeric(df[c]):
            continue
        values = df[c].to_numpy(dtype=np.float64)
        present = values[~np.isnan(values)]
        if not as_double and (present != np.trunc(present)).any():
            values = values.astype(np.float32).astype(np.float64)
        env[c] = values
    rc = None
    for line in data_steps(do_file):
        if m := _CONFIRM.match(line):
            rc = 0 if m.group(1) in env else 111
            continue
        if m := _IF_RC.match(line):
            if rc is None:
                raise ValueError(f"if _rc without capture: {line}")
            line, rc = (m.group(1) if rc else None), None
            if line is None:
                continue
        if any(p.match(line) for p in _OUTPUT):
            continue
        if m := _COUNT.match(line):
            group, kind, name = m.groups()
            _check_new(name, env)
            sizes = (
                pd.Series(env[group])
                .groupby(env[group], dropna=False)
                .transform("size")
            )
            env[name] = _store(sizes.to_numpy(dtype=np.float64), kind, name)
        elif m := _EGEN.match(line):
            group, kind, name, expr = m.groups()
            _check_new(name, env)
            values = pd.Series(_value(expr, env, n))
            env[name] = _store(
                # sum() skips missing values and gives 0 for an all-missing
                # group, as Stata's total() does.
                values.groupby(env[group], dropna=False)
                .transform("sum")
                .to_numpy(),
                kind,
                name,
            )
        elif m := _GEN.match(line):
            kind, name, rest = m.groups()
            _check_new(name, env)
            expr, cond = _split_if(rest)
            value = _value(expr, env, n)
            if cond is not None:
                value = np.where(_value(cond, env, n) != 0, value, np.nan)
            env[name] = _store(value, kind, name)
        elif m := _REPLACE.match(line):
            name, rest = m.groups()
            if name not in env:
                raise ValueError(f"replace of undefined {name}: {line}")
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


def _check_new(name: str, env) -> None:
    if name in env:
        raise ValueError(f"gen of existing variable {name} (Stata r(110))")


def _numeric(series: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(
        series
    )
