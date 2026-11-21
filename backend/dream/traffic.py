"""Lossless HTTP capture helpers; previews never replace the original bytes."""
from __future__ import annotations

import base64
import hashlib
import re
from urllib.parse import urlsplit, parse_qsl

from .scope import canonical_host

INLINE_BYTES = 256 * 1024
PREVIEW_BYTES = 8192
READ_BYTES = 8192
INDEX_BYTES = 4 * 1024 * 1024


def search_host(value: str) -> tuple[str, int | None]:
    """Exact hostname and optional port, including IDNA and bracketed IPv6."""
    if not isinstance(value, str) or not value.strip() or len(value) > 2000:
        raise ValueError('host must be a hostname, host:port, or HTTP(S) URL')
    value = value.strip()
    try:
        parsed = urlsplit(value if '://' in value else '//' + value)
        if parsed.scheme and parsed.scheme not in ('http', 'https'):
            raise ValueError()
        if parsed.username is not None or parsed.password is not None or not parsed.hostname:
            raise ValueError()
        port = parsed.port
        if port is not None and not 1 <= port <= 65535:
            raise ValueError()
        return canonical_host(parsed.hostname), port
    except ValueError:
        raise ValueError('invalid traffic host or port') from None


def url_host(value: str) -> tuple[str, int | None]:
    try:
        parsed = urlsplit(value)
        return canonical_host(parsed.hostname or ''), parsed.port or (443 if parsed.scheme == 'https' else 80)
    except ValueError:
        return '', None


def body_capture(body: bytes, content_type: str = '') -> tuple[dict, str, str]:
    """Metadata, safe UTF-8 preview and searchable text for an immutable body."""
    binary = (content_type.lower().startswith(('image/', 'audio/', 'video/', 'font/'))
              or any(t in content_type.lower() for t in ('octet-stream', 'pdf', 'zip', 'gzip', 'wasm'))
              or b'\x00' in body[:8192])
    if not binary:
        try:
            body.decode('utf-8')
        except UnicodeDecodeError:
            binary = True
    spilled = binary or len(body) > INLINE_BYTES
    preview = ('[binary body; download the original bytes to inspect this file]' if binary else
               body[:PREVIEW_BYTES if spilled else INLINE_BYTES].decode('utf-8', errors='ignore'))
    capture = {'sha256': hashlib.sha256(body).hexdigest(), 'bytes': len(body),
               'binary': binary, 'preview_only': spilled, 'encoding': 'base64' if binary else 'utf-8'}
    index = '' if binary else body[:INDEX_BYTES].decode('utf-8', errors='ignore')
    return capture, preview, index


def headers_list(message: dict) -> list[list[str]]:
    pairs = message.get('header_pairs')
    if isinstance(pairs, list):
        return [[str(k), str(v)] for k, v in pairs]
    return [[str(k), str(v)] for k, v in (message.get('headers') or {}).items()]


def content_type(message: dict) -> str:
    return next((v for k, v in headers_list(message) if k.lower() == 'content-type'), '')


def captured_message(message: dict, raw: bytes) -> tuple[dict, str]:
    capture, preview, index = body_capture(raw, content_type(message))
    return {**message, 'body': preview, 'capture': capture}, index


def raw_head(flow: dict, side: str) -> bytes:
    message = flow.get(side) or {}
    if side == 'request':
        parsed = urlsplit(flow['url'])
        target = (parsed.path or '/') + (('?' + parsed.query) if parsed.query else '')
        first = f"{flow['method']} {target} {message.get('http_version', 'HTTP/1.1')}"
    else:
        first = f"{message.get('http_version', 'HTTP/1.1')} {flow['status'] or 0} {message.get('reason', '')}".rstrip()
    # Captures may contain hostile header values; this is a downloaded artifact only.
    pairs = headers_list(message)
    if message.get('body_representation') == 'decoded':
        pairs = [[k,v] for k,v in pairs if k.lower() not in ('content-encoding','content-length','transfer-encoding')]
        pairs.append(['Content-Length', str(message.get('capture',{}).get('bytes',0))])
    return (first + '\r\n' + ''.join(f'{k}: {v}\r\n' for k, v in pairs) + '\r\n').encode('utf-8')


def har_entry(flow: dict, request_body: bytes, response_body: bytes) -> dict:
    request, response = flow.get('request') or {}, flow.get('response') or {}
    binary = body_capture(response_body, content_type(response))[0]['binary']
    req_binary = body_capture(request_body, content_type(request))[0]['binary']
    content = {'size': len(response_body), 'mimeType': content_type(response),
               'text': base64.b64encode(response_body).decode() if binary else response_body.decode('utf-8')}
    if binary:
        content['encoding'] = 'base64'
    req = {'method': flow['method'], 'url': flow['url'], 'httpVersion': request.get('http_version', 'HTTP/1.1'),
           'headers': [{'name': k, 'value': v} for k, v in headers_list(request)],
           'queryString': [{'name': k, 'value': v} for k,v in parse_qsl(urlsplit(flow['url']).query,keep_blank_values=True)],
           'cookies': [], 'headersSize': -1, 'bodySize': len(request_body)}
    if request_body:
        req['postData'] = {'mimeType': content_type(request),
                           'text': base64.b64encode(request_body).decode() if req_binary else request_body.decode('utf-8')}
        if req_binary:
            req['postData']['_encoding'] = 'base64'
    timestamp = flow['created_at']
    return {'startedDateTime': timestamp.isoformat() if hasattr(timestamp,'isoformat') else str(timestamp),
            'time': 0, 'request': req,
            'response': {'status': flow['status'] or 0, 'statusText': response.get('reason', ''),
                         'httpVersion': response.get('http_version', 'HTTP/1.1'),
                         'headers': [{'name': k, 'value': v} for k, v in headers_list(response)],
                         'cookies': [], 'content': content, 'redirectURL': '', 'headersSize': -1,
                         'bodySize': len(response_body)},
            'cache': {}, 'timings': {'send': 0, 'wait': 0, 'receive': 0},
            '_dream': {'task_id': str(flow['exploration_id']), 'evidence_id': str(flow['id'])}}


def validate_range(side: str, offset: int, length: int) -> None:
    if side not in ('request', 'response'):
        raise ValueError('side must be request or response')
    if type(offset) is not int or not 0 <= offset <= 2147483646:
        raise ValueError('offset must be a nonnegative byte offset')
    if type(length) is not int or not 1 <= length <= READ_BYTES:
        raise ValueError('length must be 1..8192 bytes')


def range_result(data: bytes, total: int, offset: int) -> dict:
    # Base64 is exact even when a page splits a multibyte character.
    return {'offset': offset, 'bytes': len(data), 'total': total, 'base64': base64.b64encode(data).decode(),
            'text': data.decode('utf-8', errors='replace'),
            'next_offset': offset + len(data) if offset + len(data) < total else None}


def traffic_filter(task_id=None, *, host='', q='', body_contains='', contains='', method=None,
                   status=None, node_id=None, resp_min=None, resp_max=None) -> tuple[str, list]:
    """Parameterized SQL shared by UI, agent lookup, export and host summaries."""
    args, terms = [], []
    def add(value):
        args.append(value)
        return f'${len(args)}'
    def literal(value):
        return '%' + value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
    if task_id is not None:
        terms.append('exploration_id=' + add(task_id))
    for text in (q, body_contains, contains):
        if not isinstance(text, str) or len(text) > 2000:
            raise ValueError('traffic query must be at most 2000 characters')
    if host:
        hostname, port = search_host(host)
        terms.append('host=' + add(hostname))
        if port is not None:
            terms.append('port=' + add(port))
    if method:
        if not isinstance(method, str) or not re.fullmatch(r'[A-Za-z]{1,32}', method):
            raise ValueError('invalid HTTP method')
        terms.append('upper(method)=' + add(method.upper()))
    if status not in (None, ''):
        token = str(status).lower()
        if re.fullmatch('[1-5]xx', token):
            terms.append('status>=' + add(int(token[0]) * 100) + ' AND status<' + add((int(token[0]) + 1) * 100))
        elif re.fullmatch('[1-5][0-9]{2}', token):
            terms.append('status=' + add(int(token)))
        else:
            raise ValueError('status must be a code 100..599 or class such as 4xx')
    if node_id is not None:
        from .storage.base import validate_id
        terms.append('node_id=' + add(validate_id(node_id, 'node_id')))
    for value, operator in ((resp_min, '>='), (resp_max, '<=')):
        if value is not None:
            if type(value) is not int or not 0 <= value <= 9223372036854775807:
                raise ValueError('response size must be a nonnegative bigint')
            terms.append("COALESCE(response_bytes,octet_length(response->>'body'),0)" + operator + add(value))
    if resp_min is not None and resp_max is not None and resp_min > resp_max:
        raise ValueError('minimum response size exceeds maximum')
    searchable = "COALESCE(search_text,COALESCE(request::text,'')||' '||COALESCE(response::text,''))"
    if q:
        value = add(literal(q))
        terms.append(f"(COALESCE(url,'') ILIKE {value} OR {searchable} ILIKE {value})")
    if contains:
        terms.append("COALESCE(url,'') ILIKE " + add(literal(contains)))
    if body_contains:
        terms.append(searchable + ' ILIKE ' + add(literal(body_contains)))
    return ' AND '.join(terms) or 'true', args
