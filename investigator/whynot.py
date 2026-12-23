"""Why-not witness for one missing event (negative provenance, scoped to known SQL shapes).

Given an event id that reached a contract's upstream but not its downstream, check every admissible
way the event could have been accounted for, and evaluate the downstream model's own steps on that
one row:

- admissible paths: removed by a declared filter, written to a declared rejection model, or present
  downstream. If any holds, the event is not missing and there is nothing to explain.
- model steps: the model SQL from the failing run's commit is split into its inner joins and its
  top-level WHERE conjuncts. Each join is checked as a key lookup for this row, each conjunct is
  evaluated on this row. A step that evaluates false is an observed failure.

Only simple SELECT ... FROM <rel> [alias] [JOIN <rel> alias ON ...]* [WHERE a AND b ...] models are
understood. Anything else, or a step that can't be evaluated alone, is reported as missing evidence,
never as an assumed failure. Python stages (ingest) get presence checks only; their reproduction is
the sandboxed replay.
"""
from __future__ import annotations

import re

SAFE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


def _strip_comment(line: str) -> str:
    """Drop a -- comment, but not a -- inside a quoted string."""
    inq = False
    for i, ch in enumerate(line):
        if ch == "'":
            inq = not inq
        elif not inq and line.startswith("--", i):
            return line[:i]
    return line


def render(sql: str, batch_date: str) -> str:
    sql = re.sub(r"\{\{\s*config\(.*?\)\s*\}\}", "", sql, flags=re.S)
    sql = re.sub(r"\{\{\s*ref\(\s*['\"](\w+)['\"]\s*\)\s*\}\}", r"main.\1", sql)
    sql = re.sub(r"\{\{\s*source\(\s*['\"](\w+)['\"]\s*,\s*['\"](\w+)['\"]\s*\)\s*\}\}", r"\1.\2", sql)
    sql = re.sub(r"\{\{\s*var\(\s*['\"]batch_date['\"]\s*\)\s*\}\}", batch_date, sql)
    sql = "\n".join(_strip_comment(l) for l in sql.splitlines())
    return re.sub(r"\s+", " ", sql).strip()


def _split_top(text: str, sep: str) -> list[str]:
    """Split on a keyword at parenthesis depth 0 (case-insensitive)."""
    parts, depth, buf, i, low = [], 0, "", 0, text.lower()
    k = f" {sep} "
    while i < len(text):
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "'":
            j = text.find("'", i + 1)
            j = len(text) - 1 if j < 0 else j
            buf += text[i:j + 1]
            i = j + 1
            continue
        if depth == 0 and low.startswith(k, i):
            parts.append(buf.strip())
            buf, i = "", i + len(k)
            continue
        buf += ch
        i += 1
    parts.append(buf.strip())
    return [p for p in parts if p]


# conjuncts the witness won't evaluate alone: their meaning depends on precedence or on other rows
_UNSAFE = re.compile(r"(?i)(\bor\b|\bbetween\b|\bselect\b|\bcase\b|\bexists\b|\bover\s*\(|\{\{|\{%)")


def _unquoted(text: str) -> str:
    return re.sub(r"'[^']*'", "''", text)


def parse(sql: str) -> dict | None:
    """Return {from, alias, joins: [(kind, rel, alias, on)], where: [conjuncts]} or None.

    Supported grammar only: SELECT <list> FROM <relation> [alias] [[INNER] JOIN <relation> <alias> ON
    <condition>]* [WHERE <c1> AND <c2> ...], where no condition contains OR, BETWEEN, CASE, a subquery,
    EXISTS or a window. Anything else returns None (missing evidence), never a simplified reading."""
    m = re.match(r"(?is)^select\s+.+?\s+from\s+([\w.]+)(?:\s+(?:as\s+)?(?!join\b|where\b|left\b|inner\b)(\w+))?(.*)$", sql)
    if not m or re.search(r"(?i)\b(union|intersect|except|group\s+by|having|qualify|window|limit|order\s+by|"
                          r"distinct|left|right|full|cross|natural|using|lateral|pivot|unpivot)\b", _unquoted(m.group(3))):
        return None
    if "," in _unquoted(re.split(r"(?i)\s(?:inner\s+)?join\s|\swhere\s", " " + m.group(3) + " ")[0]):
        return None  # comma join
    rest = m.group(3)
    where = []
    wm = re.search(r"(?i)\swhere\s", " " + rest)
    if wm:
        where = _split_top(rest[wm.end() - 1:], "and")
        rest = rest[:wm.start()]
        if any(_UNSAFE.search(_unquoted(c)) for c in where):
            return None
    joins = []
    covered = 0
    for jm in re.finditer(r"(?is)\s*(?:inner\s+)?join\s+([\w.]+)\s+(?:as\s+)?(\w+)\s+on\s+(.+?)(?=\s+(?:inner\s+)?join\s|$)", rest):
        if _UNSAFE.search(_unquoted(jm.group(3))):
            return None
        joins.append(("inner", jm.group(1), jm.group(2), jm.group(3).strip()))
        covered += len(jm.group(0))
    if rest.strip() and covered < len(rest.rstrip()):
        return None  # text between FROM and WHERE that isn't a supported join
    return {"from": m.group(1), "alias": m.group(2) or m.group(1).split(".")[-1], "explicit_alias": bool(m.group(2)),
            "joins": joins, "where": where, "sql": sql}


def scoped(parsed: dict, row_sql: str) -> str:
    """The model's own query with its FROM relation replaced by one upstream row (same alias)."""
    sql = parsed["sql"]
    m = re.search(r"(?i)\sfrom\s+" + re.escape(parsed["from"]) + r"\b", sql)
    if not m:
        return ""
    repl = f" from {row_sql}" + ("" if parsed["explicit_alias"] else f" {parsed['alias']}")
    return sql[:m.start()] + repl + sql[m.end():]
