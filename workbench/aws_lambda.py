"""AWS Lambda entry point: workbench.aws_lambda.handler

Turns a Lambda function URL event (payload format 2.0) into one call of the
same request handler the local server uses, so every page, rule, header and
check is the same code. Standard library only. Settings come from the
function's environment variables, the same names as `python -m workbench`.
"""
from __future__ import annotations

import base64
import io
import os
import sys
from email.message import Message

from . import web
from .__main__ import build

MAX_EVENT_BODY = web.MAX_BODY


class _LambdaHandler(web.Handler):
    """The normal handler, fed from memory instead of a socket."""

    def __init__(self, method: str, target: str, headers: Message, body: bytes, client_ip: str):
        # BaseHTTPRequestHandler.__init__ would read from a socket, so it is not called.
        self.command, self.path, self.request_version = method, target, "HTTP/1.1"
        self.requestline = f"{method} {target.split('?')[0]} HTTP/1.1"
        self.headers, self.client_address = headers, (client_ip, 0)
        self.rfile, self.wfile = io.BytesIO(body), io.BytesIO()
        self.close_connection = True


_ready = False


def _setup() -> None:
    global _ready
    if not _ready:
        wb, cfg = build(os.environ)
        _LambdaHandler.wb, _LambdaHandler.cfg = wb, cfg
        _ready = True


def _clean(value) -> str:
    # Header values from Lambda are already single lines. This makes sure of it.
    return str(value).replace("\r", " ").replace("\n", " ")


def to_response(raw: bytes) -> dict:
    """Split the handler's HTTP/1.1 bytes into the function URL response shape."""
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    headers, cookies = {}, []
    for line in lines[1:]:
        name, _, value = line.partition(":")
        name, value = name.strip(), value.strip()
        if name.lower() == "set-cookie":
            cookies.append(value)
        elif name.lower() not in ("server", "date"):
            headers[name] = value
    return {"statusCode": status, "headers": headers, "cookies": cookies,
            "body": body.decode("utf-8"), "isBase64Encoded": False}


def handle(event: dict) -> dict:
    http = (event.get("requestContext") or {}).get("http") or {}
    method = http.get("method", "")
    if method not in ("GET", "POST"):
        return {"statusCode": 405, "headers": {"Content-Type": "text/plain; charset=utf-8"},
                "body": "Method not allowed.", "isBase64Encoded": False}
    body = event.get("body") or ""
    try:
        data = base64.b64decode(body, validate=True) if event.get("isBase64Encoded") else body.encode("utf-8")
    except ValueError:
        data = b""
    if len(data) > MAX_EVENT_BODY:
        return {"statusCode": 413, "headers": {"Content-Type": "text/plain; charset=utf-8"},
                "body": "The form is too large.", "isBase64Encoded": False}
    headers = Message()
    for name, value in (event.get("headers") or {}).items():
        if name.lower() not in ("cookie", "content-length"):
            headers[_clean(name)] = _clean(value)
    if event.get("cookies"):
        headers["Cookie"] = _clean("; ".join(event["cookies"]))
    headers["Content-Length"] = str(len(data))
    path = event.get("rawPath") or "/"
    query = event.get("rawQueryString") or ""
    target = path + ("?" + query if query else "")
    h = _LambdaHandler(method, target, headers, data, _clean(http.get("sourceIp", "")))
    h.route(method)
    return to_response(h.wfile.getvalue())


def handler(event, context):  # noqa: ARG001 - Lambda's signature
    try:
        _setup()
    except (ValueError, SystemExit) as e:
        sys.stderr.write(f"settings error: {e}\n")
        return {"statusCode": 500, "headers": {"Content-Type": "text/plain; charset=utf-8"},
                "body": "The app is not configured.", "isBase64Encoded": False}
    return handle(event)
