import contextlib
import io
import unittest
from unittest.mock import patch

from graphdb_pipeline import ollama_client


class EnsureOllamaReadyTests(unittest.TestCase):
    def test_reports_existing_server_and_downloaded_model(self):
        model = "hf.co/example/model:Q4_K_M"
        output = io.StringIO()

        with patch.object(ollama_client, "_ollama_up", return_value=True), \
             patch.object(ollama_client, "_ollama_model_names", return_value={model}), \
             patch.object(ollama_client, "_check_chat_response") as chat_check, \
             patch.object(ollama_client.subprocess, "run") as run, \
             contextlib.redirect_stdout(output):
            ollama_client.ensure_ollama_ready("http://127.0.0.1:11434", [model], True)

        run.assert_not_called()
        chat_check.assert_called_once_with("http://127.0.0.1:11434", model)
        self.assertIn("Ollama server status: UP", output.getvalue())
        self.assertIn("Ollama model status: DOWNLOADED", output.getvalue())

    def test_pulls_missing_model_and_verifies_it_is_available(self):
        model = "hf.co/example/model:Q4_K_M"
        output = io.StringIO()

        with patch.object(ollama_client, "_ollama_up", return_value=True), \
             patch.object(ollama_client, "_ollama_model_names", side_effect=[set(), {model}]), \
             patch.object(ollama_client, "_check_chat_response") as chat_check, \
             patch.object(ollama_client.subprocess, "run") as run, \
             contextlib.redirect_stdout(output):
            ollama_client.ensure_ollama_ready("http://127.0.0.1:11434", [model], True)

        run.assert_called_once_with(["ollama", "pull", model], check=True)
        chat_check.assert_called_once_with("http://127.0.0.1:11434", model)
        self.assertIn("pulling it now", output.getvalue())
        self.assertIn("Ollama model status: DOWNLOADED", output.getvalue())


if __name__ == "__main__":
    unittest.main()
