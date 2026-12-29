import io, json, os, unittest
from unittest.mock import patch
import requests
import app as prajna


class Fake:
    def __init__(self, lines, status=200): self.lines, self.status_code = lines, status
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def raise_for_status(self):
        if self.status_code >= 400: raise requests.HTTPError(response=self)
    def iter_lines(self, chunk_size=None): return iter(self.lines)


def ok(text):
    return Fake([b"data: " + json.dumps({"choices": [{"delta": {"content": text}}]}).encode(), b"data: [DONE]"])


@patch.dict(os.environ, {"GROQ_API_KEY": "x", "MISTRAL_API_KEY": "y", "MISTRAL_MODEL": "m"}, clear=True)
class ChatTests(unittest.TestCase):
    def post(self, **data): return prajna.app.test_client().post("/chat", data=data)

    def setUp(self): prajna._hits.clear()

    def test_rate_limit_and_secret_key(self):
        os.environ["SUPABASE_ANON_KEY"] = "sb_secret_abc"
        self.assertEqual(prajna.app.test_client().get("/config").get_json()["key"], "")
        codes = [self.post().status_code for _ in range(prajna.RATE_LIMIT + 1)]
        self.assertEqual(codes[-1], 429)

    def test_home(self):
        self.assertEqual(prajna.app.test_client().get("/").status_code, 200)

    def test_stream_and_fallback_on_rate_limit(self):
        with patch.object(prajna.session, "post", side_effect=[Fake([], 429), ok("héllo")]) as p:
            self.assertEqual(self.post(message="hi").get_data(as_text=True), "héllo")
            self.assertIn("mistral", p.call_args.args[0])

    def test_all_fail(self):
        with patch.object(prajna.session, "post", side_effect=requests.Timeout):
            self.assertEqual(self.post(message="hi").status_code, 502)

    def test_cut_off(self):
        partial = Fake([b'data: {"choices":[{"delta":{"content":"a"}}]}'])
        with patch.object(prajna.session, "post", return_value=partial):
            self.assertIn("cut off", self.post(message="hi").get_data(as_text=True))

    def test_bad_input(self):
        self.assertEqual(self.post().status_code, 400)
        with patch.object(prajna.session, "post", return_value=ok("a")):
            self.assertEqual(self.post(message="hi", history="{bad").status_code, 200)

    def test_image_needs_gemini(self):
        r = self.post(files=(io.BytesIO(b"x"), "a.png"))
        self.assertEqual(r.status_code, 502)

    def test_anthropic(self):
        os.environ.update(PROVIDER_ORDER="anthropic", ANTHROPIC_API_KEY="z", ANTHROPIC_MODEL="c")
        lines = [b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"yo"}}',
                 b'data: {"type":"message_stop"}']
        with patch.object(prajna.session, "post", return_value=Fake(lines)):
            self.assertEqual(self.post(message="hi").get_data(as_text=True), "yo")


if __name__ == "__main__":
    unittest.main()
