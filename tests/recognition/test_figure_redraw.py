"""그림 AI 복원: 프롬프트 조립, 이미지 응답 해석, 토큰 계량, 개발자 명령. 가짜 전송이라 과금·네트워크 없음."""
import base64
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from app.api.core.settings import Settings
from app.recognition import meter
from app.recognition.llm.client import GeminiClient
from app.recognition.llm.figure_redraw import MAX_MEMO, build_prompt, load_prompt, redraw
from app.recognition.ports import LlmError
from scripts.redraw_figure import main

USAGE = {"promptTokenCount": 600, "candidatesTokenCount": 1300, "thoughtsTokenCount": 200,
         "candidatesTokensDetails": [{"modality": "IMAGE", "tokenCount": 1120}]}


def png(color="white"):
    out = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(out, "PNG")
    return out.getvalue()


def picture(data, **extra):
    return {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(data).decode()}, **extra}


def client(parts=None, finish="STOP", status=200, sent=None, body=None):
    if body is None:
        body = {"candidates": [{"finishReason": finish, "content": {"parts": parts or []}}], "usageMetadata": USAGE}

    def transport(url, headers, request, timeout):
        if sent is not None:
            sent.append((url, json.loads(request)))
        return status, {}, json.dumps(body).encode()

    return GeminiClient("k", transport=transport, sleep=lambda s: None)


class PromptTest(unittest.TestCase):
    def test_master_prompt_and_memo(self):
        self.assertIn("[색칠 영역]", load_prompt())
        self.assertEqual(build_prompt("  "), load_prompt())
        self.assertEqual(build_prompt("부채꼴 ODB가\n[하지 말 것]  색칠"),
                         load_prompt() + "\n\n선생님 메모: 부채꼴 ODB가 [하지 말 것] 색칠")
        with self.assertRaises(ValueError):
            build_prompt("a" * (MAX_MEMO + 1))


class RedrawTest(unittest.TestCase):
    def test_request_result_and_tokens(self):
        sent, result_png = [], png("black")
        parts = [picture(png(), thought=True), {"text": "done"}, picture(result_png)]
        with meter.collect() as calls:
            result = redraw(client(parts, sent=sent), "img-model", png(), "memo")
        url, request = sent[0]
        self.assertIn("img-model:generateContent", url)
        self.assertEqual(list(request), ["contents"])   # 비교 도구처럼 생성·안전 설정 없음
        self.assertTrue(request["contents"][0]["parts"][0]["text"].endswith("선생님 메모: memo"))
        self.assertEqual((result.image, result.image_count, result.image_output_tokens), (result_png, 1, 1120))
        self.assertEqual([(c["call"], c["status"], c["output_tokens"], c["image_output_tokens"], c["thinking_tokens"])
                          for c in calls], [("redraw", "ok", 1300, 1120, 200)])

    def check_failure(self, c, kind):
        with meter.collect() as calls:
            with self.assertRaises(LlmError) as cm:
                redraw(c, "m", png())
        self.assertEqual(cm.exception.kind, kind)
        self.assertEqual([x["status"] for x in calls], [kind])
        return calls[0]

    def test_failures_keep_tokens_and_do_not_retry(self):
        self.assertEqual(self.check_failure(client([{"text": "no"}]), "empty")["input_tokens"], 600)
        self.check_failure(client([picture(png(), thought=True)]), "empty")
        self.check_failure(client([picture(png())], finish="IMAGE_SAFETY"), "blocked")
        self.check_failure(client(body={"candidates": [None]}), "bad_response")
        sent = []
        self.check_failure(client(status=503, sent=sent), "server")
        self.assertEqual(len(sent), 1)


class ScriptTest(unittest.TestCase):
    def run_main(self, args, **kw):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(args, settings=Settings(), **kw)
        return code, out.getvalue()

    def test_dry_run_save_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "a.png"
            src.write_bytes(png())
            code, text = self.run_main([str(src), "--memo", "memo", "--dry-run"])
            self.assertEqual(code, 0)
            self.assertIn("선생님 메모: memo", text)
            sent = []
            code, text = self.run_main([str(src)], client=client([picture(png("black"))], sent=sent))
            self.assertEqual((code, len(sent)), (0, 1))
            self.assertIn("합계 2100", text)
            self.assertEqual((Path(d) / "a_redraw.png").read_bytes(), png("black"))
            code, _ = self.run_main([str(src)], client=client([picture(png())], sent=sent))
            self.assertEqual((code, len(sent)), (1, 1))   # 덮어쓰기 전에 멈추고 호출하지 않는다


if __name__ == "__main__":
    unittest.main()
