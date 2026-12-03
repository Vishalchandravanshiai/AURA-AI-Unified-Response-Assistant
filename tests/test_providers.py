import unittest
import json
from io import BytesIO
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from aura.config import Settings
from aura.providers import (
    GeminiProvider,
    Message,
    OfflineProvider,
    OllamaProvider,
    ProviderError,
    ToolCall,
    create_provider,
)


class ProviderTests(unittest.TestCase):
    def test_cloud_is_disabled_by_default(self):
        with self.assertRaisesRegex(ProviderError, "Cloud access is disabled"):
            GeminiProvider(Settings())

    def test_missing_gemini_key_is_reported(self):
        settings = Settings(allow_cloud=True)
        with self.assertRaisesRegex(ProviderError, "GEMINI_API_KEY is missing"):
            GeminiProvider(settings)

    def test_offline_provider_is_explicit(self):
        provider = create_provider(Settings(provider="offline"))
        self.assertIsInstance(provider, OfflineProvider)
        self.assertIn("without an AI model", provider.reply([Message("user", "hello")]).text)

    def test_auto_mode_uses_local_provider_without_cloud_fallback(self):
        provider = create_provider(Settings(provider="auto"))
        self.assertEqual(provider.name, "Ollama (local)")

    def test_settings_reject_unknown_provider(self):
        with patch.dict("os.environ", {"AURA_PROVIDER": "unknown"}):
            with self.assertRaises(ValueError):
                Settings.load()

    def test_settings_loads_explicit_application_aliases(self):
        with patch.dict("os.environ", {"AURA_APPLICATION_ALIASES": '{"my editor":"Paint"}'}):
            self.assertEqual(Settings.load().application_aliases, {"my editor": "Paint"})

    def test_settings_rejects_invalid_application_aliases(self):
        with patch.dict("os.environ", {"AURA_APPLICATION_ALIASES": '["not","a","mapping"]'}):
            with self.assertRaisesRegex(ValueError, "must be a JSON object"):
                Settings.load()

    def test_gemini_sends_conversation_and_returns_text(self):
        settings = Settings(allow_cloud=True, gemini_api_key="test-key")
        with patch("google.genai.Client") as client_factory:
            client = client_factory.return_value
            client.models.generate_content.return_value = SimpleNamespace(text="Hello from Gemini")
            provider = GeminiProvider(settings)
            answer = provider.reply([Message("user", "hello")])
        self.assertEqual(answer.text, "Hello from Gemini")
        client.models.generate_content.assert_called_once_with(
            model=settings.gemini_model,
            contents=[{"role": "user", "parts": [{"text": "hello"}]}],
        )

    def test_gemini_tool_call_is_manual_and_result_uses_sdk_function_response(self):
        from google.genai import types

        from aura.tool_registry import ToolRegistry

        settings = Settings(allow_cloud=True, gemini_api_key="test-key")
        function_call = types.FunctionCall(
            id="call-1", name="open_application", args={"application": "notepad"}
        )
        native_content = types.Content(
            role="model", parts=[types.Part(function_call=function_call)]
        )
        tool_response = SimpleNamespace(
            text=None,
            function_calls=[function_call],
            candidates=[SimpleNamespace(content=native_content)],
        )
        final_response = SimpleNamespace(text="Notepad opened.")
        with patch("google.genai.Client") as client_factory:
            client = client_factory.return_value
            client.models.generate_content.side_effect = [tool_response, final_response]
            provider = GeminiProvider(settings)
            proposed = provider.reply(
                [Message("user", "Open Notepad")], tools=ToolRegistry().declarations
            )
            self.assertEqual(proposed.tool_calls[0].name, "open_application")
            config = client.models.generate_content.call_args.kwargs["config"]
            self.assertTrue(config.automatic_function_calling.disable)

            final = provider.continue_after_tool(
                [Message("user", "Open Notepad")],
                proposed,
                ToolCall("open_application", {"application": "notepad"}, "call-1"),
                {"success": True, "verified": True, "_image_png": b"fake-png"},
                tools=ToolRegistry().declarations,
            )

        self.assertEqual(final.text, "Notepad opened.")
        contents = client.models.generate_content.call_args.kwargs["contents"]
        self.assertEqual(contents[-2], native_content)
        response_part = contents[-1].parts[0].function_response
        self.assertEqual(response_part.response, {"success": True, "verified": True})
        self.assertEqual(response_part.parts[0].inline_data.data, b"fake-png")
        final_config = client.models.generate_content.call_args.kwargs["config"]
        self.assertEqual(final_config.tool_config.function_calling_config.mode, "NONE")
        self.assertTrue(final_config.automatic_function_calling.disable)

    def test_gemini_returns_all_function_results_in_one_followup(self):
        from google.genai import types
        from aura.tool_registry import ToolRegistry

        settings = Settings(allow_cloud=True, gemini_api_key="test-key")
        calls = [
            types.FunctionCall(id="wait-1", name="wait", args={"seconds": 0.2}),
            types.FunctionCall(id="wait-2", name="wait", args={"seconds": 0.3}),
        ]
        native_content = types.Content(
            role="model", parts=[types.Part(function_call=call) for call in calls]
        )
        proposed = SimpleNamespace(
            text=None, function_calls=calls,
            candidates=[SimpleNamespace(content=native_content)],
        )
        with patch("google.genai.Client") as client_factory:
            client = client_factory.return_value
            client.models.generate_content.side_effect = [proposed, SimpleNamespace(text="Both waits finished.")]
            provider = GeminiProvider(settings)
            turn = provider.reply([Message("user", "Wait twice")], tools=ToolRegistry().declarations)
            self.assertEqual(len(turn.tool_calls), 2)
            final = provider.continue_after_tools(
                [Message("user", "Wait twice")], turn,
                [
                    (turn.tool_calls[0], {"success": True, "waited_seconds": 0.2}),
                    (turn.tool_calls[1], {"success": True, "waited_seconds": 0.3}),
                ],
                ToolRegistry().declarations,
            )
        self.assertEqual(final.text, "Both waits finished.")
        function_content = client.models.generate_content.call_args.kwargs["contents"][-1]
        self.assertEqual(len(function_content.parts), 2)
        self.assertEqual(
            [part.function_response.name for part in function_content.parts], ["wait", "wait"]
        )

    def test_ollama_sends_chat_payload_and_returns_text(self):
        settings = Settings(provider="ollama", ollama_model="small-local")
        response = BytesIO(json.dumps({"message": {"content": "Hello locally"}}).encode())
        with patch("aura.providers.urlopen", return_value=response) as open_url:
            answer = OllamaProvider(settings).reply([Message("user", "hello")])
        self.assertEqual(answer.text, "Hello locally")
        request = open_url.call_args.args[0]
        sent = json.loads(request.data.decode())
        self.assertEqual(sent["model"], "small-local")
        self.assertEqual(sent["messages"], [{"role": "user", "content": "hello"}])

    def test_ollama_converts_tool_declarations_and_parses_native_tool_calls(self):
        from aura.tool_registry import ToolRegistry

        response = BytesIO(json.dumps({"message": {
            "role": "assistant", "content": "", "tool_calls": [{"function": {
                "name": "open_url", "arguments": {"url": "https://www.youtube.com"}
            }}]
        }}).encode())
        with patch("aura.providers.urlopen", return_value=response) as open_url:
            turn = OllamaProvider(Settings()).reply(
                [Message("user", "Open YouTube")], tools=ToolRegistry().declarations
            )
        self.assertEqual(turn.tool_calls[0], ToolCall("open_url", {"url": "https://www.youtube.com"}))
        sent = json.loads(open_url.call_args.args[0].data.decode())
        self.assertEqual(sent["tools"][0]["type"], "function")
        open_url_tool = next(item["function"] for item in sent["tools"] if item["function"]["name"] == "open_url")
        self.assertEqual(open_url_tool["parameters"]["type"], "object")
        self.assertEqual(open_url_tool["parameters"]["properties"]["url"]["type"], "string")
        self.assertNotIn("observe_screen", [item["function"]["name"] for item in sent["tools"]])
        self.assertTrue(turn.session_contents)

    def test_ollama_sends_tool_result_and_history_for_followup(self):
        first = BytesIO(json.dumps({"message": {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "open_url", "arguments": {"url": "https://example.com"}}}
        ]}}).encode())
        second = BytesIO(json.dumps({"message": {"role": "assistant", "content": "The page was opened."}}).encode())
        with patch("aura.providers.urlopen", side_effect=[first, second]) as open_url:
            provider = OllamaProvider(Settings())
            proposed = provider.reply([Message("user", "Open example")], tools=[])
            final = provider.continue_after_tool(
                [Message("user", "Open example")], proposed,
                proposed.tool_calls[0], {"success": True, "url": "https://example.com"},
                tools=[], allow_followup=False,
            )
        self.assertEqual(final.text, "The page was opened.")
        sent = json.loads(open_url.call_args_list[1].args[0].data.decode())
        self.assertEqual(sent["messages"][-1]["role"], "tool")
        self.assertIn('"success": true', sent["messages"][-1]["content"])

    def test_ollama_parses_and_returns_all_parallel_tool_calls_and_results(self):
        first = BytesIO(json.dumps({"message": {
            "role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "wait", "arguments": {"seconds": 0.2}}},
                {"function": {"name": "wait", "arguments": {"seconds": 0.3}}},
            ],
        }}).encode())
        second = BytesIO(json.dumps({"message": {"role": "assistant", "content": "Both waits finished."}}).encode())
        with patch("aura.providers.urlopen", side_effect=[first, second]) as open_url:
            provider = OllamaProvider(Settings())
            proposed = provider.reply([Message("user", "Wait twice")], tools=[])
            self.assertEqual(len(proposed.tool_calls), 2)
            final = provider.continue_after_tools(
                [Message("user", "Wait twice")], proposed,
                [
                    (proposed.tool_calls[0], {"action": "wait", "success": True, "executed": True}),
                    (proposed.tool_calls[1], {"action": "wait", "success": True, "executed": True}),
                ], tools=[], allow_followup=False,
            )
        self.assertEqual(final.text, "Both waits finished.")
        sent = json.loads(open_url.call_args_list[1].args[0].data.decode())
        tool_messages = [item for item in sent["messages"] if item["role"] == "tool"]
        assistant_calls = [item for item in sent["messages"] if item.get("tool_calls")]
        self.assertEqual(len(tool_messages), 2)
        self.assertEqual(len(assistant_calls), 1)

    def test_ollama_missing_model_has_actionable_error(self):
        error = HTTPError(
            "http://127.0.0.1:11434/api/chat",
            404,
            "Not Found",
            None,
            BytesIO(b'{"error":"model qwen3:4b not found, try pulling it first"}'),
        )
        with patch("aura.providers.urlopen", side_effect=error):
            with self.assertRaisesRegex(ProviderError, r"ollama pull qwen3:4b"):
                OllamaProvider(Settings(ollama_model="qwen3:4b")).reply([Message("user", "hello")])

    def test_ollama_unavailable_service_has_actionable_error(self):
        with patch("aura.providers.urlopen", side_effect=URLError("connection refused")):
            with self.assertRaisesRegex(ProviderError, r"Could not reach local Ollama at http://127.0.0.1:11434/api/chat"):
                OllamaProvider(Settings()).reply([Message("user", "hello")])

    def test_ollama_qwen3_limits_generation_and_hides_thinking(self):
        response = BytesIO(json.dumps({
            "message": {"content": "private reasoning\nmore reasoning</think>\nHello locally."}
        }).encode())
        with patch("aura.providers.urlopen", return_value=response) as open_url:
            answer = OllamaProvider(Settings(ollama_model="qwen3:4b")).reply(
                [Message("user", "hello")]
            )
        self.assertEqual(answer.text, "Hello locally.")
        sent = json.loads(open_url.call_args.args[0].data.decode())
        self.assertIs(sent["think"], False)
        self.assertEqual(sent["options"]["num_predict"], 512)
        self.assertEqual(sent["messages"][-1], {
            "role": "assistant", "content": "<think>\n\n</think>\n"
        })


if __name__ == "__main__":
    unittest.main()
