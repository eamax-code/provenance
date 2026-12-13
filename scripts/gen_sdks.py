"""DX-5: the typed Python and TypeScript clients, generated from the OpenAPI document.

    python scripts/gen_sdks.py           # writes both
    python scripts/gen_sdks.py --check   # exits 1 if either is stale (tests/unit/test_sdks.py)

Writes clients/python/src/provenance_client/generated.py (TypedDicts for every schema an
operation uses, and an Operations mixin with one method per operation, named by its operationId)
and clients/typescript/src/index.ts (interfaces and a fetch-based ProvenanceClient). No generator
package: the document is typed (DX-4), so a small translation is enough and adds no dependency.

The clients are JSON clients. The SSE feed (/v1/events/stream) is left to the hand-written
Client.stream(), header parameters are not exposed, and the format parameter is left out (CSV is
on the export routes, which return text). The API key always goes in the X-API-Key header.
"""

from __future__ import annotations

import argparse
import json
import keyword
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY_OUT = ROOT / "clients" / "python" / "src" / "provenance_client" / "generated.py"
TS_OUT = ROOT / "clients" / "typescript" / "src" / "index.ts"
METHODS = ("get", "post", "put", "patch", "delete")
SKIP_CONTENT = ("text/event-stream",)  # Client.stream() covers the feed
SKIP_PARAMS = {"format"}


def spec() -> dict:
    sys.path.insert(0, str(ROOT))
    from app.core.config import Settings
    from app.main import create_app

    return create_app(Settings(database_url="sqlite://")).openapi()


# ---- the document -----------------------------------------------------------------------------


def operations(doc: dict) -> list[dict]:
    out = []
    for path, item in doc["paths"].items():
        for method, op in item.items():
            if method not in METHODS:
                continue
            ok = sorted(c for c in op.get("responses", {}) if c.startswith("2"))
            content = op["responses"][ok[0]].get("content", {}) if ok else {}
            if any(c in content for c in SKIP_CONTENT):
                continue
            other = [c for c in content if c != "application/json"]
            if "application/json" in content and (content["application/json"].get("schema")
                                                  or not other):  # fmt: skip
                kind, schema = "json", content["application/json"].get("schema")
            elif content:  # CSV or iCalendar: text
                kind, schema = "text", None
            else:
                kind, schema = "none", None
            body = op.get("requestBody", {}).get("content", {}).get("application/json", {})
            params = [p for p in op.get("parameters", [])
                      if p["in"] in ("path", "query") and p["name"] not in SKIP_PARAMS]  # fmt: skip
            out.append({"id": op["operationId"], "method": method.upper(), "path": path,
                        "summary": (op.get("summary") or "").strip(), "params": params,
                        "body": body.get("schema"),
                        "body_required": op.get("requestBody", {}).get("required", False),
                        "kind": kind, "schema": schema})  # fmt: skip
    return sorted(out, key=lambda o: o["id"])


def used_schemas(doc: dict, ops: list[dict]) -> list[str]:
    """Every component schema an operation reaches, in name order."""
    comps = doc["components"]["schemas"]
    seen: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            ref = node.get("$ref")
            if ref:
                name = ref.rsplit("/", 1)[-1]
                if name not in seen:
                    seen.add(name)
                    walk(comps[name])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for o in ops:
        walk(o["schema"])
        walk(o["body"])
        walk(o["params"])
    return sorted(seen)


def type_name(name: str) -> str:
    out = re.sub(r"[^0-9A-Za-z_]", "_", name)
    return out if not out[0].isdigit() else f"_{out}"


# ---- Python -----------------------------------------------------------------------------------


def py_type(s: dict | None, param: bool = False) -> str:
    if not s:
        return "Any"
    if "$ref" in s:
        return type_name(s["$ref"].rsplit("/", 1)[-1])
    for key in ("anyOf", "oneOf"):
        if key in s:
            parts = list(dict.fromkeys(py_type(m, param) for m in s[key]))
            return " | ".join(parts)
    if "allOf" in s and len(s["allOf"]) == 1:
        return py_type(s["allOf"][0], param)
    if "enum" in s:
        return "Literal[" + ", ".join(json.dumps(v) for v in s["enum"]) + "]"
    if "const" in s:
        return f"Literal[{json.dumps(s['const'])}]"
    t = s.get("type")
    if t == "null":
        return "None"
    if t == "string":
        return "str | date" if param and s.get("format") in ("date", "date-time") else "str"
    if t == "integer":
        return "int"
    if t == "number":
        return "float"
    if t == "boolean":
        return "bool"
    if t == "array":
        inner = py_type(s.get("items"), param)
        return f"list[{inner}]" if not param else f"list[{inner}] | str"
    if t == "object":
        extra = s.get("additionalProperties")
        return f"dict[str, {py_type(extra) if isinstance(extra, dict) else 'Any'}]"
    return "Any"


def py_ident(name: str) -> str:
    out = re.sub(r"[^0-9A-Za-z_]", "_", name)
    return out + "_" if keyword.iskeyword(out) or out in ("self", "body") else out


def py_doc(text: str, indent: str) -> str:
    text = text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
    return f'{indent}"""{text}"""\n'


def py_typeddict(name: str, s: dict) -> str:
    props = s.get("properties") or {}
    tn = type_name(name)
    if not props:
        return f"{tn} = dict[str, Any]\n"
    simple = all(k.isidentifier() and not keyword.iskeyword(k) for k in props)
    if simple:
        lines = [f"class {tn}(TypedDict, total=False):"]
        if s.get("description"):
            lines.append(py_doc(" ".join(s["description"].split()), "    ").rstrip("\n"))
        lines += [f"    {k}: {py_type(v)}" for k, v in props.items()]
        return "\n".join(lines) + "\n"
    fields = ", ".join(f"{json.dumps(k)}: {json.dumps(py_type(v))}" for k, v in props.items())
    return f"{tn} = TypedDict({json.dumps(tn)}, {{{fields}}}, total=False)\n"


def py_method(o: dict) -> str:
    path_params = [p for p in o["params"] if p["in"] == "path"]
    order = re.findall(r"{(\w+)}", o["path"])
    path_params.sort(key=lambda p: order.index(p["name"]) if p["name"] in order else 99)
    query = [p for p in o["params"] if p["in"] == "query"]
    args = ["self"] + [f"{py_ident(p['name'])}: {py_type(p.get('schema'), True)}"
                       for p in path_params]  # fmt: skip
    kw = []
    if o["body"] is not None:
        bt = py_type(o["body"])
        kw.append(f"body: {bt}" if o["body_required"] else f"body: {bt} | None = None")
    for p in sorted(query, key=lambda p: not p.get("required")):
        t = py_type(p.get("schema"), True)
        opt = t if t.endswith("| None") else f"{t} | None"
        kw.append(f"{py_ident(p['name'])}: {t}" if p.get("required")
                  else f"{py_ident(p['name'])}: {opt} = None")  # fmt: skip
    if kw:
        args += ["*"] + kw
    ret = {"json": py_type(o["schema"]) if o["schema"] else "Any", "text": "str",
           "none": "None"}[o["kind"]]  # fmt: skip
    path = o["path"]
    for p in path_params:
        path = path.replace("{" + p["name"] + "}", "{_seg(" + py_ident(p["name"]) + ")}")
    q = ", ".join(f"{json.dumps(p['name'])}: {py_ident(p['name'])}" for p in query)
    lit = f'f"{path}"' if path_params else f'"{path}"'
    call = f'self._call("{o["method"]}", {lit}, {{{q}}}'
    call += ", body)" if o["body"] is not None else ")"
    sig = f"    def {py_ident(o['id'])}({', '.join(args)}) -> {ret}:\n"
    if len(sig) > 100:
        inner = "".join(f"        {a},\n" for a in args)
        sig = f"    def {py_ident(o['id'])}(\n{inner}    ) -> {ret}:\n"
    doc = f"{o['summary']}\n\n        {o['method']} {o['path']}" if o["summary"] else (
        f"{o['method']} {o['path']}")  # fmt: skip
    return sig + py_doc(doc, "        ") + f"        return {call}\n"


def python(doc: dict) -> str:
    ops = operations(doc)
    comps = doc["components"]["schemas"]
    version = doc["info"]["version"]
    head = f'''"""Generated by scripts/gen_sdks.py from the OpenAPI document (API {version}).
Do not edit: run the script. One TypedDict per response and request schema, and Operations: one
method per API operation, named by its operationId (the Client inherits them)."""

# ruff: noqa
# fmt: off
from __future__ import annotations

from datetime import date
from typing import Any, Literal, TypedDict
from urllib.parse import quote

API_VERSION = "{version}"


def _seg(value: object) -> str:
    return quote(str(value), safe="")


'''
    types = "\n\n".join(py_typeddict(n, comps[n]) for n in used_schemas(doc, ops))
    methods = "\n".join(py_method(o) for o in ops)
    cls = ('\n\nclass Operations:\n    """Every API operation (generated). The Client supplies '
           '_call."""\n\n    def _call(self, method: str, path: str, params: dict[str, Any], '
           'body: Any = None) -> Any:\n        raise NotImplementedError\n\n')  # fmt: skip
    return head + types + cls + methods


# ---- TypeScript -------------------------------------------------------------------------------


def ts_type(s: dict | None) -> str:
    if not s:
        return "unknown"
    if "$ref" in s:
        return type_name(s["$ref"].rsplit("/", 1)[-1])
    for key in ("anyOf", "oneOf"):
        if key in s:
            return " | ".join(dict.fromkeys(ts_type(m) for m in s[key]))
    if "allOf" in s and len(s["allOf"]) == 1:
        return ts_type(s["allOf"][0])
    if "enum" in s:
        return " | ".join(json.dumps(v) for v in s["enum"])
    if "const" in s:
        return json.dumps(s["const"])
    t = s.get("type")
    if t == "null":
        return "null"
    if t == "string":
        return "string"
    if t in ("integer", "number"):
        return "number"
    if t == "boolean":
        return "boolean"
    if t == "array":
        inner = ts_type(s.get("items"))
        return f"Array<{inner}>"
    if t == "object":
        extra = s.get("additionalProperties")
        return f"Record<string, {ts_type(extra) if isinstance(extra, dict) else 'unknown'}>"
    return "unknown"


def ts_key(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z_$][\w$]*", k) else json.dumps(k)


def ts_comment(text: str, indent: str) -> str:
    return f"{indent}/** {' '.join(text.split()).replace('*/', '* /')} */\n"


def ts_interface(name: str, s: dict) -> str:
    props = s.get("properties") or {}
    tn = type_name(name)
    if not props:
        return f"export type {tn} = Record<string, unknown>;\n"
    req = set(s.get("required") or [])
    lines = ts_comment(s["description"], "") if s.get("description") else ""
    lines += f"export interface {tn} {{\n"
    for k, v in props.items():
        lines += f"  {ts_key(k)}{'' if k in req else '?'}: {ts_type(v)};\n"
    return lines + "}\n"


def camel(name: str) -> str:
    head, *rest = re.split(r"[^0-9A-Za-z]+", name)
    return head + "".join(w[:1].upper() + w[1:] for w in rest)


def ts_method(o: dict) -> str:
    path_params = [p for p in o["params"] if p["in"] == "path"]
    order = re.findall(r"{(\w+)}", o["path"])
    path_params.sort(key=lambda p: order.index(p["name"]) if p["name"] in order else 99)
    query = [p for p in o["params"] if p["in"] == "query"]
    args = [f"{camel(p['name'])}: {ts_type(p.get('schema'))}" for p in path_params]
    if o["body"] is not None:
        args.append(f"body: {ts_type(o['body'])}" if o["body_required"]
                    else f"body?: {ts_type(o['body'])}")  # fmt: skip
    if query:
        fields = "; ".join(f"{ts_key(p['name'])}{'' if p.get('required') else '?'}: "
                           f"{ts_type(p.get('schema'))}" for p in query)  # fmt: skip
        opt = "" if any(p.get("required") for p in query) else " = {}"
        args.append(f"query: {{ {fields} }}{opt}")
    ret = {"json": ts_type(o["schema"]) if o["schema"] else "unknown", "text": "string",
           "none": "void"}[o["kind"]]  # fmt: skip
    path = o["path"]
    for p in path_params:
        path = path.replace("{" + p["name"] + "}", "${seg(" + camel(p["name"]) + ")}")
    call = (f'this.request("{o["method"]}", `{path}`, {"query" if query else "undefined"}, '
            f'{"body" if o["body"] is not None else "undefined"}, "{o["kind"]}")')  # fmt: skip
    doc = ts_comment(f"{o['summary']} ({o['method']} {o['path']})", "  ")
    return (f"{doc}  {camel(o['id'])}({', '.join(args)}): Promise<{ret}> {{\n"
            f"    return {call} as Promise<{ret}>;\n  }}\n")  # fmt: skip


TS_CORE = '''export class ProvenanceError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  readonly retryAfter?: number;

  constructor(status: number, code: string, message: string, requestId?: string,
              retryAfter?: number) {
    super(`${status} ${code}: ${message}`);
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.retryAfter = retryAfter;
  }
}

export interface ClientOptions {
  /** Sent in the X-API-Key header, never in a URL. Defaults to "demo". */
  apiKey?: string;
  baseUrl?: string;
  /** Retries of 429 (and of 5xx on GET), honouring Retry-After. Default 2. */
  maxRetries?: number;
  fetch?: typeof fetch;
}

function seg(value: unknown): string {
  return encodeURIComponent(String(value));
}

function queryString(query?: Record<string, unknown>): string {
  if (!query) return "";
  const out = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v === undefined || v === null || v === "") continue;
    out.set(k, Array.isArray(v) ? v.join(",") : String(v));
  }
  const s = out.toString();
  return s ? `?${s}` : "";
}

export class ProvenanceClient {
  readonly apiKey: string;
  readonly baseUrl: string;
  readonly maxRetries: number;
  private readonly fetcher: typeof fetch;

  constructor(options: ClientOptions = {}) {
    this.apiKey = options.apiKey ?? "demo";
    this.baseUrl = (options.baseUrl ?? "http://127.0.0.1:8000").replace(/\\/+$/, "");
    this.maxRetries = options.maxRetries ?? 2;
    this.fetcher = options.fetch ?? globalThis.fetch.bind(globalThis);
  }

  async request(method: string, path: string, query?: Record<string, unknown>, body?: unknown,
                kind: string = "json"): Promise<unknown> {
    const url = this.baseUrl + path + queryString(query);
    for (let attempt = 0; ; attempt++) {
      const headers: Record<string, string> = {
        "X-API-Key": this.apiKey,
        "Accept": kind === "json" ? "application/json" : "*/*",
        "User-Agent": `provenance-client-ts/${VERSION}`,
      };
      if (body !== undefined) headers["Content-Type"] = "application/json";
      const r = await this.fetcher(url, {
        method, headers, body: body === undefined ? undefined : JSON.stringify(body),
      });
      if (r.ok) {
        if (kind === "none" || r.status === 204) return undefined;
        return kind === "json" ? r.json() : r.text();
      }
      let payload: any = {};
      try { payload = await r.json(); } catch { payload = {}; }
      const err = payload?.error ?? {};
      const after = Number(r.headers.get("Retry-After") ?? err.retry_after);
      const retryAfter = Number.isFinite(after) ? after : undefined;
      const retry = r.status === 429 || (method === "GET" && r.status >= 500);
      if (retry && attempt < this.maxRetries) {
        const wait = retryAfter ?? 2 ** (attempt + 1);
        if (wait <= 60) {
          await new Promise((done) => setTimeout(done, wait * 1000));
          continue;
        }
      }
      throw new ProvenanceError(r.status, err.code ?? "http_error", err.message ?? r.statusText,
                                err.request_id ?? r.headers.get("X-Request-ID") ?? undefined,
                                retryAfter);
    }
  }

'''


def typescript(doc: dict) -> str:
    ops = operations(doc)
    comps = doc["components"]["schemas"]
    head = (f"// Generated by scripts/gen_sdks.py from the OpenAPI document (API "
            f"{doc['info']['version']}).\n// Do not edit: run the script. Interfaces for every "
            "response and request schema, and\n// ProvenanceClient: one method per API "
            "operation (its operationId in camelCase).\n/* eslint-disable */\n\n"
            f'export const VERSION = "{doc["info"]["version"]}";\n\n')  # fmt: skip
    types = "\n".join(ts_interface(n, comps[n]) for n in used_schemas(doc, ops))
    methods = "\n".join(ts_method(o) for o in ops)
    return head + types + "\n" + TS_CORE + methods + "}\n"


def build() -> tuple[str, str]:
    doc = spec()
    return python(doc), typescript(doc)


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _generated import Writer, add_args  # the guard: no write over uncommitted work

    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    add_args(ap)
    args = ap.parse_args()
    py, ts = build()
    stale = [p for p, text in ((PY_OUT, py), (TS_OUT, ts))
             if not p.exists() or p.read_text() != text]  # fmt: skip
    if args.check:
        for p in stale:
            print(f"stale: {p.relative_to(ROOT)} (run scripts/gen_sdks.py)")
        return 1 if stale else 0
    for p in Writer.from_args(ROOT, args).write_all({PY_OUT: py, TS_OUT: ts}):
        print(f"wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
