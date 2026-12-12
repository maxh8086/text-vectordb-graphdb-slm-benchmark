import contextlib
import io
import json
import unittest
from unittest.mock import MagicMock, mock_open, patch

from graphdb_pipeline import ollama_client


class EnsureOllamaReadyTests(unittest.TestCase):
    def test_custom_hf_chat_smoke_request_omits_think_option(self):
        model = "hf.co/maxh8086/gemma-4-E4B-it-GGUF:Q4_K_M"
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'{"message":{"content":"OK"}}'

        with patch.object(ollama_client.urllib.request, "urlopen", return_value=response) as urlopen:
            ollama_client._check_chat_response("http://127.0.0.1:11434", model)

        request = urlopen.call_args.args[0]
        payload = json.loads(request.data)
        self.assertNotIn("think", payload)
        self.assertEqual(payload["model"], model)

    def test_reports_existing_server_and_downloaded_model(self):
        model = "hf.co/example/model:Q4_K_M"
        output = io.StringIO()

        with patch.object(ollama_client, "_ollama_up", return_value=True), \
             patch.object(ollama_client.urllib.request, "urlopen", mock_open(read_data='{"version":"test"}')), \
             patch.object(ollama_client, "_ollama_model_names", return_value={model}), \
             patch.object(ollama_client, "_check_chat_response") as chat_check, \
             patch.object(ollama_client.subprocess, "run") as run, \
             contextlib.redirect_stdout(output):
            ollama_client.ensure_ollama_ready("http://127.0.0.1:11434", [model], True)

        run.assert_not_called()
        chat_check.assert_called_once_with("http://127.0.0.1:11434", model)
        self.assertIn("Ollama server status: UP", output.getvalue())
        self.assertIn("Ollama model status: DOWNLOADED", output.getvalue())

    def test_starts_server_with_memory_saving_environment(self):
        model = "hf.co/example/model:Q4_K_M"

        with patch.object(ollama_client, "_ollama_up", side_effect=[False, True]), \
             patch.object(ollama_client.urllib.request, "urlopen", mock_open(read_data='{"version":"test"}')), \
             patch("builtins.open", mock_open()) as open_log, \
             patch.object(ollama_client.shutil, "which", return_value="/usr/bin/ollama"), \
             patch.object(ollama_client.subprocess, "Popen") as popen, \
             patch.object(ollama_client, "_ollama_model_names", return_value={model}), \
             patch.object(ollama_client, "_check_chat_response"), \
             contextlib.redirect_stdout(io.StringIO()):
            ollama_client.ensure_ollama_ready("http://127.0.0.1:11434", [model], True)

        open_log.assert_called_once()
        self.assertEqual(popen.call_args.kwargs["stderr"], ollama_client.subprocess.STDOUT)
        server_env = popen.call_args.kwargs["env"]
        self.assertNotIn("OLLAMA_KV_CACHE_TYPE", ollama_client.OLLAMA_SERVER_ENV)
        self.assertEqual(server_env["OLLAMA_CONTEXT_LENGTH"], "32768")

    def test_pulls_missing_model_and_verifies_it_is_available(self):
        model = "hf.co/example/model:Q4_K_M"
        output = io.StringIO()

        with patch.object(ollama_client, "_ollama_up", return_value=True), \
             patch.object(ollama_client.urllib.request, "urlopen", mock_open(read_data='{"version":"test"}')), \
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
