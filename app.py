import base64, json, os
import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_file
from google import genai

load_dotenv()                      # reads your key from .env
gemini = genai.Client() if os.getenv("GEMINI_API_KEY") else None
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GROQ_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 14 * 1024 * 1024   # uploads up to about 14 MB

def ask_groq(system, parts):
    response = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {GROQ_KEY}"},
        json={"model": GROQ_MODEL, "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": "\n\n".join(p["text"] for p in parts)}]},
        timeout=60,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]

@app.get("/")
def home():
    return send_file("index.html")

@app.post("/chat")
def chat():
    message = request.form.get("message", "")
    mode = request.form.get("mode", "Summary")
    history = json.loads(request.form.get("history", "[]"))[-10:]

    past = "\n".join(f"{m['who']}: {m['text']}" for m in history)
    parts = [{"type": "text", "text": f"Conversation so far:\n{past}\n\nNew message: {message}"}]

    for f in request.files.getlist("files"):
        data = f.read()
        kind = f.mimetype.split("/")[0]
        if kind in ("image", "video"):
            parts.append({"type": kind, "mime_type": f.mimetype,
                          "data": base64.b64encode(data).decode()})
        else:  # code and text files
            parts.append({"type": "text", "text": f"File {f.filename}:\n{data.decode('utf-8', 'replace')}"})

    style = ("Give a short summary." if mode == "Summary"
             else "Explain deeply, line by line for code, and point out bugs.")
    system = ("You are PRAJNA, a friendly code explainer that also answers general questions. "
              "Use simple words and the user's language. " + style)

    if gemini:
        try:
            result = gemini.interactions.create(
                model=MODEL, system_instruction=system, input=parts, store=False)
            return jsonify(reply=result.output_text)
        except Exception as error:
            print("Gemini error:", error)

    # Backup: Groq (this model reads text only)
    if any(p["type"] != "text" for p in parts):
        return jsonify(reply="Photos and videos need Gemini, which is not available right now. Try again later."), 502
    if GROQ_KEY:
        try:
            return jsonify(reply=ask_groq(system, parts))
        except Exception as error:
            print("Groq error:", error)
    return jsonify(reply="Sorry, no AI answered. Check the terminal for the reason."), 502

if __name__ == "__main__":
    app.run(port=5000)
