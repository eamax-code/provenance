"""AV-11 (DX-14): the endpoint list in site/llms.txt and the whole of site/llms-full.txt, generated
from the route table and its OpenAPI summaries, so no live endpoint goes missing from them.

site/llms.txt keeps its written guidance; only the block between the markers and the MCP
"- Tools:" line are generated. scripts/gen_llms.py writes both files; the test fails when either
differs from what the routes give (run the script and commit). Routes behind a flag that is off
(NONPROFITS_ENABLED) are not mounted, so they are not listed.
"""

from __future__ import annotations

import re
from typing import Any

BEGIN = "<!-- BEGIN generated endpoints: scripts/gen_llms.py -->"
END = "<!-- END generated endpoints -->"
TOOLS_PREFIX = "- Tools: "
TOOLS_TAIL = ". Each result keeps source_url and accession_number; cite them."
FULL_HEADER = """# Provenance Filings API: every endpoint, with its parameters

> Generated from the route table (scripts/gen_llms.py). The guide is /llms.txt; the schema is
> /openapi.json. All /v1 endpoints need header `X-API-Key` (or `X-API-Key: demo` for the
> read-only demo). Missing data is null, never 0. No market data, no advice.
"""


def _gets(spec: dict) -> list[tuple[str, dict]]:
    return sorted((path, item["get"]) for path, item in spec["paths"].items()
                  if path.startswith("/v1/") and "get" in item)  # fmt: skip


# internal ticket codes (AV-5, Q-05, P-01b, S-02, NP-4 ...), never forms such as S-1 or F-1
_TICKET = r"(?:AV|DX|NP|UXA|SEC|Q|P|E|D|N|H|L)-\d+[a-z]?|S-0\d[a-z]?"
_ONLY_TICKETS = re.compile(rf"\s*\((?:{_TICKET})(?:\s*[,;/]\s*(?:{_TICKET}))*\)")
_LEADING_TICKET = re.compile(rf"\((?:{_TICKET})(?:\s*[,;/]\s*(?:{_TICKET}))*\s*[;,:]\s*")


def _one_line(text: str | None) -> str:
    """One line, without internal ticket codes ("(AV-5)" goes; "(AV-8; docs/x.md)" keeps the
    path)."""
    text = _ONLY_TICKETS.sub("", text or "")
    text = _LEADING_TICKET.sub("(", text)
    text = re.sub(rf"^\s*(?:{_TICKET})(?:\s*:\s*|\s+(?=\())", "", text)  # "E-4: the ..."
    return re.sub(r"\s+", " ", text).strip()


def block(spec: dict) -> str:
    """Every GET /v1 path with its summary, one line each."""
    lines = [BEGIN, "## Every GET endpoint (generated from the routes)"]
    lines += [f"- GET {path}  {_one_line(op.get('summary'))}" for path, op in _gets(spec)]
    lines.append(END)
    return "\n".join(lines)


def tools_line(tools: dict[str, dict[str, Any]]) -> str:
    names = [name + (" (as_of)" if "as_of" in t["schema"].get("properties", {}) else "")
             for name, t in tools.items()]  # fmt: skip
    return TOOLS_PREFIX + ", ".join(names) + TOOLS_TAIL


def _schema(spec: dict, s: dict) -> dict:
    while "$ref" in s:
        s = spec["components"]["schemas"][s["$ref"].rsplit("/", 1)[-1]]
    options = [x for x in s.get("anyOf", []) if x.get("type") != "null"]
    return _schema(spec, options[0]) if options and "type" not in s else s


def _param(spec: dict, p: dict) -> str:
    s = _schema(spec, p.get("schema") or {})
    bits = [s.get("type") or "string"]
    if s.get("enum"):
        bits.append("one of " + "|".join(str(v) for v in s["enum"]))
    if s.get("pattern"):
        bits.append(f"pattern {s['pattern']}")
    for key, word in (("minimum", "min"), ("maximum", "max"), ("maxLength", "max length")):
        if key in s:
            bits.append(f"{word} {s[key]}")
    default = (p.get("schema") or {}).get("default", s.get("default"))
    if default is not None:
        bits.append(f"default {default}")
    req = "required" if p.get("required") else "optional"
    desc = _one_line(p.get("description") or s.get("description"))
    return f"- `{p['name']}` ({p['in']}, {req}; {', '.join(bits)})" + (f": {desc}" if desc else "")


def full(spec: dict) -> str:
    out = [FULL_HEADER]
    for path, op in _gets(spec):
        out.append(f"## GET {path}\n")
        out.append(_one_line(op.get("summary")))
        desc = _one_line(op.get("description"))
        if desc and desc != _one_line(op.get("summary")):
            out.append("\n" + desc)
        params = [p for p in op.get("parameters") or [] if p.get("in") in ("path", "query")]
        if params:
            out.append("\nParameters:")
            out += [_param(spec, p) for p in params]
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def render_llms(current: str, spec: dict, tools: dict[str, dict[str, Any]]) -> str:
    """site/llms.txt with its generated block and tools line replaced (the block is added at the
    end the first time)."""
    text = current
    if BEGIN in text and END in text:
        head, rest = text.split(BEGIN, 1)
        text = head + block(spec) + rest.split(END, 1)[1]
    else:
        text = text.rstrip() + "\n\n" + block(spec) + "\n"
    lines = [tools_line(tools) if x.startswith(TOOLS_PREFIX) else x for x in text.splitlines()]
    return "\n".join(lines) + "\n"


def without_chat(text: str) -> str:
    """llms.txt or llms-full.txt as served while chat is off (P7): every line naming /v1/chat,
    and every "## " section headed by one, left out."""
    out, skipping = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            skipping = "/v1/chat" in line
        if not skipping and "/v1/chat" not in line:
            out.append(line)
    return "\n".join(out) + "\n"
