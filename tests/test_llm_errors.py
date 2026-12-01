from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import patch

import requests

from docuwriter.config import Settings
from docuwriter.llm_client import (
    LLMError,
    OllamaProvider,
    OpenAICompatibleProvider,
    build_document_context_with_ai,
)
from docuwriter.models import Placeholder

BATCH = [Placeholder("a", "Intro", "Describe the scope", "<here>x</here>", "paragraph")]


def _settings(provider: str) -> Settings:
    return replace(Settings.from_env(Path.cwd()), llm_provider=provider, max_retries=0)


class LLMErrorTests(unittest.TestCase):
    def test_ollama_connection_error_raises_llm_error(self) -> None:
        with patch("docuwriter.llm_client.requests.post",
                   side_effect=requests.ConnectionError("refused")):
            with self.assertRaises(LLMError) as raised:
                OllamaProvider(_settings("ollama")).complete_batch("", BATCH)
        error = raised.exception
        self.assertEqual(error.provider, "ollama")
        self.assertTrue(error.retryable)
        self.assertIn("unreachable", error.message)
        self.assertIsInstance(error.cause, requests.ConnectionError)
        self.assertIsInstance(error, RuntimeError)

    def test_document_summary_strips_here_tags(self) -> None:
        summary = build_document_context_with_ai(
            [{"text": "Architecture: <here>Describe the hosting</here>"}], "AWS EKS")
        self.assertNotIn("<here>", summary)
        self.assertIn("[to fill: Describe the hosting]", summary)

    def test_openai_timeout_raises_llm_error(self) -> None:
        with patch("docuwriter.llm_client.requests.post", side_effect=requests.Timeout("slow")):
            with self.assertRaises(LLMError) as raised:
                OpenAICompatibleProvider(_settings("openai")).complete_batch("", BATCH)
        self.assertEqual(raised.exception.provider, "openai")
        self.assertIn("did not answer", raised.exception.message)


if __name__ == "__main__":
    unittest.main()
