import contextlib
import io
import json
import unittest
from unittest.mock import MagicMock, mock_open, patch

from graphdb_pipeline import ollama_client


class EnsureOllamaReadyTests(unittest.TestCase):
    def test_model_listing_recovers_from_a_read_timeout(self):
        response = io.BytesIO(b'{"models":[{"name":"gemma4-e4b-draft:latest"}]}')
        with patch.object(ollama_client.urllib.request, "urlopen", side_effect=[TimeoutError("timed out"), response]), \
             patch.object(ollama_client.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ollama_client._ollama_model_names("http://localhost:11434"), {"gemma4-e4b-draft:latest"})

    def test_model_listing_stops_retrying_and_reports_the_server_log(self):
        with patch.object(ollama_client.urllib.request, "urlopen", side_effect=TimeoutError("timed out")) as urlopen, \
             patch.object(ollama_client.time, "sleep"), \
             patch.object(ollama_client, "_tail_ollama_log", return_value="server log line"), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, r"(?s)/api/tags.*after 3 attempts.*server log line"):
                ollama_client._ollama_model_names("http://localhost:11434")
        self.assertEqual(urlopen.call_count, 3)

    def test_server_only_preflight_does_not_request_model_tags(self):
        with patch.object(ollama_client, "_ollama_up", return_value=True), \
             patch.object(ollama_client.urllib.request, "urlopen", return_value=io.BytesIO(b'{"version":"test"}')), \
             patch.object(ollama_client, "_ollama_model_names") as list_models, \
             contextlib.redirect_stdout(io.StringIO()):
            ollama_client.ensure_ollama_ready("http://localhost:11434", [], True)
        list_models.assert_not_called()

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

    def test_qwen_preflight_uses_non_thinking_request(self):
        model = "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M"

        def reply(request, *, timeout):
            payload = json.loads(request.data)
            options = payload["options"]
            if payload.get("think") is False and options["num_ctx"] >= 4096 and options["num_predict"] >= 128:
                return io.BytesIO(b'{"message":{"content":"OK"},"done_reason":"stop"}')
            return io.BytesIO(b'{"message":{"content":""},"done_reason":"length"}')

        with patch.object(ollama_client.urllib.request, "urlopen", side_effect=reply):
            ollama_client._check_chat_response("http://127.0.0.1:11434", model)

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
