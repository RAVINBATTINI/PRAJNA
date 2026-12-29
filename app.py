import base64, json, logging, os, time

import requests
from dotenv import load_dotenv
from flask import Flask, Response, jsonify, request, send_file, stream_with_context

load_dotenv()
# Fallback settings. Environment variables (for example on Render) override these.
# WARNING: these are secret keys. Keep this repository PRIVATE.
for _name, _value in {
    "GEMINI_API_KEY": "AQ.Ab8RN6Isbj7bHCTZPUwungKKwT6gz-aokrVBiK6wzUqi2-WhZw",
    "XAI_API_KEY": "xai-cMB59UhSJxKXjLXBQmUf2lickKOh8MaRFu89vxAfcQPNDTahqNBXpUIAo0ynstn57PckhjnlufJQvnXq",
    "XAI_MODEL": "grok-4.7",
    "OPENROUTER_API_KEY": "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",
    "OPENROUTER_MODEL": "openrouter/free",
    "NVIDIA_API_KEY": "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",
    "NVIDIA_MODEL": "nvidia/nemotron-3-ultra-550b-a55b",
    "MISTRAL_API_KEY": "mstrl_3w1hM5P3X64FssSGFmDv3es4wXZzcAHD_2sKFuQ",
    "MISTRAL_MODEL": "mistral-small-latest",
    "SUPABASE_URL": "https://smajqwwuhebbxgzmozrf.supabase.co",
    "SUPABASE_ANON_KEY": "sb_publishable_2YDQSD2S0BFe4zYURn2vwQ_N5T6z1_l",
}.items():
    os.environ.setdefault(_name, _value)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("prajna")

TIMEOUT = (5, 60)          # connect, max silence between chunks (seconds)
MAX_SECONDS = 110          # whole reply; keep below the gunicorn timeout
HISTORY_TURNS, HISTORY_CHARS = 10, 12000

# name: (URL, key variable, model variable, default model)
OPENAI_STYLE = {
    "groq": ("https://api.groq.com/openai/v1/chat/completions",
             "GROQ_API_KEY", "GROQ_MODEL", "openai/gpt-oss-120b"),
    "openrouter": ("https://openrouter.ai/api/v1/chat/completions",
                   "OPENROUTER_API_KEY", "OPENROUTER_MODEL", None),
    "mistral": ("https://api.mistral.ai/v1/chat/completions",
                "MISTRAL_API_KEY", "MISTRAL_MODEL", None),
    "nvidia": ("https://integrate.api.nvidia.com/v1/chat/completions",
               "NVIDIA_API_KEY", "NVIDIA_MODEL", None),
    "xai": ("https://api.x.ai/v1/chat/completions",
            "XAI_API_KEY", "XAI_MODEL", None),
}
DEFAULT_ORDER = "gemini,groq,openrouter,mistral,nvidia,xai,anthropic"

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 14 * 1024 * 1024
app.config["MAX_FORM_MEMORY_SIZE"] = 2 * 1024 * 1024   # long pasted code
session = requests.Session()                           # reuses connections
_gemini = None


def sse(url, headers, body):
    """POST and yield each server-sent `data:` payload."""
    with session.post(url, headers=headers, json=body, stream=True, timeout=TIMEOUT) as r:
        r.raise_for_status()
        for line in r.iter_lines(chunk_size=None):
            if line.startswith(b"data:"):
                yield line[5:].strip().decode("utf-8")


def ask_openai_style(name, system, parts):
    url, key_var, model_var, default = OPENAI_STYLE[name]
    body = {"model": os.getenv(model_var) or default, "stream": True, "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n\n".join(p["text"] for p in parts)}]}
    for data in sse(url, {"Authorization": f"Bearer {os.getenv(key_var)}"}, body):
        if data == "[DONE]":
            return
        event = json.loads(data)
        if "error" in event:
            raise RuntimeError("provider sent an error")
        for choice in event.get("choices", [])[:1]:
            if choice.get("finish_reason") == "error":
                raise RuntimeError("provider stopped with an error")
            text = choice.get("delta", {}).get("content")
            if isinstance(text, str):
                yield text
    raise RuntimeError("stream ended early")


def ask_anthropic(system, parts):
    headers = {"x-api-key": os.getenv("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01"}
    body = {"model": os.getenv("ANTHROPIC_MODEL"), "max_tokens": 4096, "stream": True,
            "system": system, "messages": [
                {"role": "user", "content": "\n\n".join(p["text"] for p in parts)}]}
    for data in sse("https://api.anthropic.com/v1/messages", headers, body):
        event = json.loads(data)
        if event["type"] == "error":
            raise RuntimeError("provider sent an error")
        if event["type"] == "message_stop":
            return
        if event["type"] == "content_block_delta" and event["delta"]["type"] == "text_delta":
            yield event["delta"]["text"]
    raise RuntimeError("stream ended early")


def gemini_client():
    global _gemini
    if _gemini is None:
        from google import genai   # imported here so a bad install cannot stop other providers
        _gemini = genai.Client(http_options={"timeout": 60000})
    return _gemini


def ask_gemini(system, parts):
    stream = gemini_client().interactions.create(
        model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        system_instruction=system, input=parts, store=False, stream=True)
    for event in stream:
        if event.event_type == "step.delta" and event.delta.type == "text":
            yield event.delta.text
        elif event.event_type == "error":
            raise RuntimeError("provider sent an error")
        elif event.event_type == "interaction.completed":
            return
    raise RuntimeError("stream ended early")


def providers(text_only):
    """Configured providers, in the order to try them."""
    order = os.getenv("PROVIDER_ORDER") or DEFAULT_ORDER
    for name in [n.strip().lower() for n in order.split(",")]:
        if name == "gemini" and os.getenv("GEMINI_API_KEY"):
            yield name, ask_gemini
        elif not text_only:
            continue               # photos and videos go to Gemini only
        elif name == "anthropic" and os.getenv("ANTHROPIC_API_KEY") and os.getenv("ANTHROPIC_MODEL"):
            yield name, ask_anthropic
        elif name in OPENAI_STYLE:
            _, key_var, model_var, default = OPENAI_STYLE[name]
            if os.getenv(key_var) and (os.getenv(model_var) or default):
                yield name, lambda s, p, n=name: ask_openai_style(n, s, p)


def describe(error):
    """Short log text that never contains keys or prompts."""
    status = getattr(getattr(error, "response", None), "status_code", None)
    return f"{type(error).__name__} status={status or getattr(error, 'status_code', '?')}"


def start_reply(system, parts):
    """Fall back between providers until one produces its first text."""
    text_only = all(p["type"] == "text" for p in parts)
    for name, ask in providers(text_only):
        started = time.monotonic()
        try:
            chunks = ask(system, parts)
            first = next(c for c in chunks if c)
            log.info("%s first text in %.1fs", name, time.monotonic() - started)
            return name, first, chunks, started
        except Exception as error:
            log.warning("%s failed: %s", name, describe(error))
    return None


def relay(name, first, chunks, started):
    try:
        yield first
        for chunk in chunks:
            yield chunk
            if time.monotonic() - started > MAX_SECONDS:
                raise TimeoutError
    except Exception as error:
        log.warning("%s interrupted: %s", name, describe(error))
        yield "\n\n[The reply was cut off. Please try again.]"
    finally:
        chunks.close()


def read_history():
    try:
        items = json.loads(request.form.get("history", "[]"))[-HISTORY_TURNS:]
        lines = [f"{m['who']}: {m['text']}" for m in items]
    except (ValueError, TypeError, KeyError):
        return ""
    return "\n".join(lines)[-HISTORY_CHARS:]


RATE_LIMIT = int(os.getenv("RATE_LIMIT_PER_MINUTE", "20"))
_hits = {}


def limited():
    """Basic per-address brake. In memory, so it resets on restart."""
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()
    now = time.monotonic()
    if len(_hits) > 5000:
        _hits.clear()
    recent = [t for t in _hits.get(ip, []) if now - t < 60]
    _hits[ip] = recent + [now]
    return len(recent) >= RATE_LIMIT


def public_key():
    """Return the Supabase browser key, never a secret one."""
    key = os.getenv("SUPABASE_ANON_KEY", "")
    try:
        payload = key.split(".")[1]
        role = json.loads(base64.urlsafe_b64decode(payload + "=="))["role"]
    except (IndexError, ValueError, KeyError):
        role = ""
    if key.startswith("sb_secret_") or role == "service_role":
        log.error("SUPABASE_ANON_KEY holds a secret key; sign-in disabled")
        return ""
    return key


@app.after_request
def secure(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.get("/config")
def config():
    return jsonify(url=os.getenv("SUPABASE_URL", ""), key=public_key())


@app.get("/")
def home():
    return send_file("index.html")


@app.get("/manifest.json")
@app.get("/sw.js")
@app.get("/icon-192.png")
@app.get("/icon-512.png")
def pwa_file():
    return send_file(request.path.lstrip("/"))


@app.post("/chat")
def chat():
    if limited():
        return jsonify(reply="Too many messages. Wait a minute and try again."), 429
    message = request.form.get("message", "").strip()
    files = request.files.getlist("files")
    if not message and not files:
        return jsonify(reply="Type a message or attach a file."), 400

    parts = [{"type": "text",
              "text": f"Conversation so far:\n{read_history()}\n\nNew message: {message}"}]
    for f in files:
        data = f.read()
        kind = f.mimetype.split("/")[0]
        if kind in ("image", "video"):
            parts.append({"type": kind, "mime_type": f.mimetype,
                          "data": base64.b64encode(data).decode()})
        else:
            parts.append({"type": "text",
                          "text": f"File {f.filename}:\n{data.decode('utf-8', 'replace')}"})

    style = ("Give a short summary." if request.form.get("mode", "Summary") == "Summary"
             else "Explain deeply, line by line for code, and point out bugs.")
    system = ("You are PRAJNA, a friendly code explainer that also answers general questions. "
              "Use simple words and the user's language. " + style)

    reply = start_reply(system, parts)
    if reply is None:
        if any(p["type"] != "text" for p in parts):
            return jsonify(reply="Photos and videos need Gemini, which is not available right now. Try again later."), 502
        return jsonify(reply="Sorry, no AI answered. Please try again shortly."), 502
    return Response(stream_with_context(relay(*reply)), mimetype="text/plain",
                    headers={"X-Model": reply[0], "Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    app.run(port=5000)
