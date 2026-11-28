"""OpenAPI 3 / Swagger 2 documents -> API operations (path, method, params, auth).

Pure parsing; the scanner fetches the document through the scoped fetch. The document is target
data, so every field is type-checked and the output is capped.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
MAX_OPERATIONS = 500
# swagger-ui-express (Juice Shop) embeds the spec in swagger-ui-init.js: `"swaggerDoc": {...},`
_EMBEDDED = re.compile(r'"swaggerDoc"\s*:\s*')


def candidate_urls(doc_url: str) -> list[str]:
    """Where a discovered API-doc URL usually keeps its machine-readable spec."""
    base = doc_url.rstrip("/")
    return [doc_url, base + "/swagger.json", base + "/openapi.json", base + "/swagger-ui-init.js"]


def load_document(body) -> dict | None:
    """A spec dict from a JSON body or an embedded swaggerDoc; None when it is not a spec."""
    text = str(body or "")
    doc = None
    try:
        doc = json.loads(text)
    except ValueError:
        match = _EMBEDDED.search(text)
        if match:
            try:
                doc, _ = json.JSONDecoder().raw_decode(text, match.end())
            except ValueError:
                doc = None
    if isinstance(doc, dict) and isinstance(doc.get("paths"), dict) and ("openapi" in doc or "swagger" in doc):
        return doc
    return None


def _base_path(doc: dict) -> str:
    """Path prefix from servers[0] (OAS3) or basePath (Swagger 2). A server on another origin keeps
    only its path: operations are always rebased onto the target, never followed off-origin."""
    if isinstance(doc.get("basePath"), str):
        return doc["basePath"].rstrip("/")
    servers = doc.get("servers")
    if isinstance(servers, list) and servers and isinstance(servers[0], dict):
        url = servers[0].get("url")
        if isinstance(url, str) and not re.search(r"\{\w+\}", url):
            return urlsplit(url).path.rstrip("/") if "://" in url else url.rstrip("/")
    return ""


def _resolve(doc: dict, node, depth: int = 0):
    """Follow a local "$ref" (#/components/..., #/definitions/...); remote refs are never fetched."""
    while isinstance(node, dict) and isinstance(node.get("$ref"), str) and depth < 8:
        ref = node["$ref"]
        if not ref.startswith("#/"):
            return None
        node = doc
        for part in ref[2:].split("/"):
            node = node.get(part.replace("~1", "/").replace("~0", "~")) if isinstance(node, dict) else None
        depth += 1
    return node


def _param_names(doc: dict, *groups) -> set[str]:
    names = set()
    for group in groups:
        for p in group if isinstance(group, list) else []:
            p = _resolve(doc, p)
            if isinstance(p, dict) and isinstance(p.get("name"), str) and p.get("in") != "header":
                if p.get("in") == "body":  # Swagger 2 body param: list the schema's properties
                    names |= _schema_props(doc, p.get("schema"))
                else:
                    names.add(p["name"])
    return names


def _schema_props(doc: dict, schema, depth: int = 0) -> set[str]:
    schema = _resolve(doc, schema)
    if not isinstance(schema, dict) or depth > 3:
        return set()
    props = schema.get("properties")
    names = {k for k in props if isinstance(k, str)} if isinstance(props, dict) else set()
    for part in schema.get("allOf") or [] if isinstance(schema.get("allOf"), list) else []:
        names |= _schema_props(doc, part, depth + 1)
    return names


def _body_names(doc: dict, op: dict) -> set[str]:
    body = _resolve(doc, op.get("requestBody"))
    content = body.get("content") if isinstance(body, dict) else None
    names = set()
    for media in content.values() if isinstance(content, dict) else []:
        if isinstance(media, dict):
            names |= _schema_props(doc, media.get("schema"))
    return names


def operations(doc: dict) -> list[dict]:
    """[{path, method, params, auth_required}] — auth_required True when security applies, else None
    (an operation without declared security is not proof that it is public)."""
    prefix = _base_path(doc)
    global_security = bool(doc.get("security"))
    out = []
    for raw_path, item in doc["paths"].items():
        if not isinstance(raw_path, str) or not raw_path.startswith("/") or not isinstance(item, dict):
            continue
        for method in METHODS:
            op = item.get(method)
            if not isinstance(op, dict):
                continue
            security = op["security"] if "security" in op else global_security
            out.append({"path": prefix + raw_path, "method": method.upper(),
                        "params": sorted(_param_names(doc, item.get("parameters"), op.get("parameters"))
                                         | _body_names(doc, op)),
                        "auth_required": True if security else None})
            if len(out) >= MAX_OPERATIONS:
                return out
    return out
