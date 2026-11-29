"""호출 계량: 실패·재시도 호출도 한 줄씩 남는지, 가짜 전송으로 실제 어댑터를 통과시켜 확인한다. DB·네트워크 없음."""
import io
import json
import unittest

from PIL import Image

from app.recognition import meter
from app.recognition.llm.client import GeminiClient
from app.recognition.llm.read import ReadParseError, read_crop
from app.recognition.llm.recognizer import ReadEmptyError, RealRecognizer
from app.recognition.ports import LlmError, LlmLimits
from app.recognition.segmenter import detect_segments

USAGE = {"promptTokenCount": 100, "candidatesTokenCount": 20, "thoughtsTokenCount": 3}
LIMITS = LlmLimits(retries=1)


def reply(text=None, finish="STOP"):
    parts = [] if text is None else [{"text": text}]
    body = {"candidates": [{"finishReason": finish, "content": {"parts": parts}}], "usageMetadata": USAGE}
    return 200, {}, json.dumps(body).encode()


def client(*steps):
    queue = list(steps)

    def transport(url, headers, body, timeout):
        step = queue.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    return GeminiClient("k", transport=transport, sleep=lambda s: None)


def png():
    out = io.BytesIO()
    Image.new("RGB", (60, 40), "white").save(out, "PNG")
    return out.getvalue()


def brief(calls):
    return [(c["call"], c["status"], c["input_tokens"]) for c in calls]


GOOD = json.dumps({"stem": [{"inlines": [{"t": "text", "v": "x"}]}], "choices": None})
EMPTY = json.dumps({"stem": [], "choices": None})


class ClientMeterTest(unittest.TestCase):
    def run_one(self, c, error=None):
        with meter.collect() as calls:
            if error:
                with self.assertRaises(error):
                    c.generate("m", None, "p", None, LIMITS)
            else:
                c.generate("m", None, "p", None, LIMITS)
        return calls

    def test_ok(self):
        calls = self.run_one(client(reply("{}")))
        self.assertEqual(brief(calls), [("other", "ok", 100)])
        self.assertEqual((calls[0]["output_tokens"], calls[0]["thinking_tokens"], calls[0]["model"]), (20, 3, "m"))

    def test_blocked_and_empty_keep_tokens(self):
        self.assertEqual(brief(self.run_one(client(reply(None, "SAFETY")), LlmError)), [("other", "blocked", 100)])
        self.assertEqual(brief(self.run_one(client(reply(None)), LlmError)), [("other", "empty", 100)])

    def test_recitation_retry_is_two_rows(self):
        calls = self.run_one(client(reply(None, "RECITATION"), reply("{}")))
        self.assertEqual(brief(calls), [("other", "blocked", 100), ("other", "ok", 100)])

    def test_http_retries_are_one_row_and_failures_have_no_tokens(self):
        busy = (429, {}, b"")
        self.assertEqual(brief(self.run_one(client(busy, busy), LlmError)), [("other", "rate_limit", 0)])
        self.assertEqual(brief(self.run_one(client(busy, reply("{}")))), [("other", "ok", 100)])
        self.assertEqual(brief(self.run_one(client(LlmError("timeout")), LlmError)), [("other", "timeout", 0)])
        self.assertEqual(brief(self.run_one(client(ConnectionResetError()), ConnectionResetError)),
                         [("other", "error", 0)])

    def test_outside_collect_does_nothing(self):
        client(reply("{}")).generate("m", None, "p", None, LIMITS)
        meter.mark_unusable()
        with meter.collect() as calls:
            pass
        self.assertEqual(calls, [])


class PipelineMeterTest(unittest.TestCase):
    def test_parse_failure_is_unusable(self):
        with meter.collect() as calls:
            with self.assertRaises(ReadParseError):
                read_crop(client(reply("not json")), "m", png())
        self.assertEqual(brief(calls), [("read", "unusable", 100)])

    def test_recognizer_retry_keeps_first_call(self):
        with meter.collect() as calls:
            RealRecognizer(client(reply("not json"), reply(GOOD)), "m").read(png())
        self.assertEqual(brief(calls), [("read", "unusable", 100), ("read", "ok", 100)])

    def test_empty_result_survives_exception(self):
        with meter.collect() as calls:
            with self.assertRaises(ReadEmptyError):
                RealRecognizer(client(reply(EMPTY)), "m").read(png())
        self.assertEqual(brief(calls), [("read", "unusable", 100)])

    def test_model_fallback_records_both_models(self):
        recognizer = RealRecognizer(client(reply(None, "SAFETY"), reply(GOOD)), "low", "high")
        with meter.collect() as calls:
            recognizer.read(png())
        self.assertEqual([(c["model"], c["status"]) for c in calls], [("low", "blocked"), ("high", "ok")])

    def test_bad_segment_output_keeps_tokens(self):
        with meter.collect() as calls:
            out = detect_segments(client(reply("not json")), "m", png())
        self.assertEqual(out.fallback_reason, "bad_output")
        self.assertEqual(brief(calls), [("segment", "unusable", 100)])


if __name__ == "__main__":
    unittest.main()
