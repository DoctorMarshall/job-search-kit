import json
import os
import sys
import unittest
from unittest.mock import Mock, patch


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["JOBKIT_SETTINGS"] = os.path.join(ROOT, "personal.example", "jobkit_settings.py")

import digest.jobs as jobs


class OpenRouterGradingTests(unittest.TestCase):
    def setUp(self):
        jobs.S.LLM_PROVIDER = "openrouter"
        jobs.S.OPENROUTER_MODEL = "anthropic/claude-haiku-4.5"

    def tearDown(self):
        os.environ.pop("OPENROUTER_API_KEY", None)
        os.environ.pop("LLM_PROVIDER", None)
        os.environ.pop("OPENROUTER_MODEL", None)
        jobs.S.LLM_PROVIDER = "claude"

    @staticmethod
    def _response(content):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({
                    "choices": [{"message": {"content": content}}],
                }).encode("utf-8")

        return Response()

    @patch("urllib.request.urlopen")
    def test_openrouter_updates_valid_grades(self, urlopen):
        os.environ["OPENROUTER_API_KEY"] = "test-key"
        urlopen.return_value = self._response(
            '{"i":0,"g":"A","why":"strong backend match"}'
        )
        jobs_list = [{"title": "Backend Engineer", "company": "Example", "where": "Remote",
                      "mode": "remote", "salary": "", "tags": "python", "grade": "C", "why": ""}]

        self.assertTrue(jobs.ai_grade(jobs_list))
        self.assertEqual(jobs_list[0]["grade"], "A")
        self.assertEqual(jobs_list[0]["why"], "strong backend match")

        request = urlopen.call_args.args[0]
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(body["model"], "anthropic/claude-haiku-4.5")
        self.assertEqual(request.headers["Authorization"], "Bearer test-key")

    @patch("urllib.request.urlopen")
    def test_missing_key_preserves_rule_grade(self, urlopen):
        jobs_list = [{"title": "Backend Engineer", "company": "Example", "where": "Remote",
                      "mode": "remote", "salary": "", "tags": "python", "grade": "B", "why": "rule match"}]

        self.assertFalse(jobs.ai_grade(jobs_list))
        self.assertEqual(jobs_list[0]["grade"], "B")
        self.assertEqual(jobs_list[0]["why"], "rule match")
        urlopen.assert_not_called()

    @patch("urllib.request.urlopen")
    def test_environment_model_overrides_setting(self, urlopen):
        os.environ["LLM_PROVIDER"] = "openrouter"
        os.environ["OPENROUTER_API_KEY"] = "test-key"
        os.environ["OPENROUTER_MODEL"] = "openai/gpt-4o-mini"
        urlopen.return_value = self._response(
            '{"i":0,"g":"A","why":"strong backend match"}'
        )
        jobs_list = [{"title": "Backend Engineer", "company": "Example", "where": "Remote",
                      "mode": "remote", "salary": "", "tags": "python", "grade": "C", "why": ""}]

        self.assertTrue(jobs.ai_grade(jobs_list))
        body = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
        self.assertEqual(body["model"], "openai/gpt-4o-mini")

    @patch("urllib.request.urlopen")
    def test_malformed_response_preserves_rule_grade(self, urlopen):
        os.environ["OPENROUTER_API_KEY"] = "test-key"
        urlopen.return_value = self._response("not JSON")
        jobs_list = [{"title": "Backend Engineer", "company": "Example", "where": "Remote",
                      "mode": "remote", "salary": "", "tags": "python", "grade": "B", "why": "rule match"}]

        self.assertFalse(jobs.ai_grade(jobs_list))
        self.assertEqual(jobs_list[0]["grade"], "B")
        self.assertEqual(jobs_list[0]["why"], "rule match")

    @patch("digest.jobs.subprocess.run")
    @patch("urllib.request.urlopen")
    def test_claude_provider_keeps_cli_path(self, urlopen, run):
        jobs.S.LLM_PROVIDER = "claude"
        run.return_value = Mock(
            returncode=0,
            stdout='{"i":0,"g":"A","why":"strong backend match"}',
        )
        jobs_list = [{"title": "Backend Engineer", "company": "Example", "where": "Remote",
                      "mode": "remote", "salary": "", "tags": "python", "grade": "C", "why": ""}]

        self.assertTrue(jobs.ai_grade(jobs_list))
        self.assertEqual(jobs_list[0]["grade"], "A")
        urlopen.assert_not_called()
        self.assertEqual(run.call_args.args[0][:4], ["claude", "-p", "--model", "haiku"])

    @patch("digest.jobs.subprocess.run")
    @patch("urllib.request.urlopen")
    def test_claude_nonzero_exit_still_parses_stdout(self, urlopen, run):
        jobs.S.LLM_PROVIDER = "claude"
        run.return_value = Mock(
            returncode=1,
            stdout='{"i":0,"g":"A","why":"strong backend match"}',
        )
        jobs_list = [{"title": "Backend Engineer", "company": "Example", "where": "Remote",
                      "mode": "remote", "salary": "", "tags": "python", "grade": "C", "why": ""}]

        self.assertFalse(jobs.ai_grade(jobs_list))
        self.assertEqual(jobs_list[0]["grade"], "A")
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
