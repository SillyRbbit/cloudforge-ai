"""A loopback-only client for Ollama's generation stream."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import http.client
from ipaddress import ip_address
import json
import socket
from threading import Event, Timer
from time import monotonic
from urllib.parse import urlsplit

MAX_FRAME_BYTES = 64 * 1024
MAX_FRAMES = 1024
MAX_INVENTORY_BYTES = 1024 * 1024


@dataclass(frozen=True)
class Endpoint:
    host: str
    port: int

    @property
    def url(self):
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}"


class RequestFailure(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def loopback_endpoint(url):
    try:
        if any(char.isspace() or ord(char) < 32 for char in url) or "?" in url or "#" in url:
            raise ValueError()
        parts = urlsplit(url)
        if (parts.scheme != "http" or not parts.hostname or parts.username is not None
                or parts.path not in ("", "/") or "%" in parts.hostname):
            raise ValueError()
        address = ip_address(parts.hostname)
        port = parts.port if parts.port is not None else 80
        host = f"[{parts.hostname}]" if address.version == 6 else parts.hostname
        if not address.is_loopback or port == 0 or parts.netloc.lower() not in (host, f"{host}:{port}"):
            raise ValueError()
    except ValueError:
        raise ValueError("Use an HTTP URL with a numeric loopback address and an optional port.") from None
    return Endpoint(str(address), port)


@contextmanager
def open_response(endpoint, method, path, payload, deadline):
    # Use a direct socket. http.client does not consult proxy environment variables or follow redirects.
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise RequestFailure("timeout", "The request deadline elapsed.")
    expired = Event()
    with closing(http.client.HTTPConnection(endpoint.host, endpoint.port, timeout=remaining)) as connection:
        watchdog = None
        try:
            connection.connect()
            sock = connection.sock

            def expire():
                expired.set()
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            # Enforce the whole-request limit even if a server trickles bytes within socket timeouts.
            watchdog = Timer(max(0, deadline - monotonic()), expire)
            watchdog.start()
            headers = {"Connection": "close"}
            body = None
            if payload is not None:
                body = json.dumps(payload).encode("utf-8")
                headers["Content-Type"] = "application/json"
            connection.request(method, path, body=body, headers=headers)
            with connection.getresponse() as response:
                if 300 <= response.status < 400:
                    raise RequestFailure("redirect", "The local server returned a redirect.")
                if response.status != 200:
                    raise RequestFailure("http_error", f"The local server returned HTTP {response.status}.")
                yield response
                if expired.is_set() or monotonic() >= deadline:
                    raise RequestFailure("timeout", "The request deadline elapsed.")
        except (RequestFailure, OSError, http.client.HTTPException) as exc:
            if expired.is_set() or monotonic() >= deadline or isinstance(exc, TimeoutError):
                raise RequestFailure("timeout", "The request deadline elapsed.") from None
            if isinstance(exc, RequestFailure):
                raise
            raise RequestFailure("connection_error", "The local HTTP request could not be completed.") from None
        finally:
            if watchdog is not None:
                watchdog.cancel()
                watchdog.join()


def validate_model_name(model):
    name, _, tag = model.casefold().rpartition(":")
    if (not model.strip() or model != model.strip() or any(char.isspace() for char in model)
            or tag == "cloud" or tag.endswith("-cloud") or name.endswith("-cloud")
            or "://" in model):
        raise ValueError("Use an exact installed local model name. Cloud model names are excluded.")


def require_installed_model(endpoint, model, timeout):
    validate_model_name(model)
    with open_response(endpoint, "GET", "/api/tags", None, monotonic() + timeout) as response:
        raw = response.read(MAX_INVENTORY_BYTES + 1)
    try:
        if len(raw) > MAX_INVENTORY_BYTES:
            raise ValueError()
        inventory = json.loads(raw)
        rows = inventory["models"]
        if not isinstance(rows, list):
            raise ValueError()
    except (KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("The local model inventory is invalid or exceeds the size limit.") from None
    entries = [row for row in rows if isinstance(row, dict) and model in (row.get("name"), row.get("model"))]
    if not entries:
        raise ValueError("The exact model name was not found in the local Ollama inventory.")
    if any(row.get("remote_host") or row.get("remote_model") for row in entries):
        raise ValueError("The selected inventory entry points to remote inference.")


def frames(response):
    for _ in range(MAX_FRAMES):
        try:
            line = response.readline(MAX_FRAME_BYTES + 1)
        except http.client.IncompleteRead:
            raise RequestFailure("incomplete_stream", "The HTTP stream was truncated.") from None
        if len(line) > MAX_FRAME_BYTES:
            raise RequestFailure("malformed_stream", "A response frame exceeded the size limit.")
        if not line or not line.endswith(b"\n"):
            raise RequestFailure("incomplete_stream", "The stream closed before a final frame.")
        if not line.strip():
            continue
        try:
            frame = json.loads(line)
        except (ValueError, RecursionError):
            raise RequestFailure("malformed_stream", "A response frame was not valid JSON.") from None
        if isinstance(frame, dict) and "error" in frame:
            raise RequestFailure("stream_error", "The runtime signaled an error in the stream.")
        if (not isinstance(frame, dict) or type(frame.get("done")) is not bool
                or not isinstance(frame.get("response"), str)):
            raise RequestFailure("malformed_stream", "A response frame needs text and a boolean done field.")
        yield frame
        if frame["done"]:
            return
    raise RequestFailure("incomplete_stream", "No final frame arrived within the frame limit.")


def generate(endpoint, model, prompt, options, timeout):
    started = monotonic()
    first = None
    tokens = None
    status, error = "success", None
    payload = {"model": model, "prompt": prompt["text"], "stream": True, "options": options}
    try:
        with open_response(endpoint, "POST", "/api/generate", payload, started + timeout) as response:
            for frame in frames(response):
                if first is None and frame["response"]:
                    first = monotonic()
                if frame["done"]:
                    count = frame.get("eval_count")
                    if type(count) is int and count >= 0:
                        tokens = count
                    if first is None:
                        raise RequestFailure("empty_response", "The stream finished without generated text.")
            finished = monotonic()
    except RequestFailure as exc:
        finished = monotonic()
        status, error = exc.status, str(exc)
    return {
        "prompt_id": prompt["id"],
        "status": status,
        "first_text_ms": round((first - started) * 1000, 3) if first is not None else None,
        "elapsed_ms": round((finished - started) * 1000, 3),
        "generated_tokens": tokens if status == "success" else None,
        "error": error,
    }
