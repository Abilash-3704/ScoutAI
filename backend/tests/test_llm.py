import pytest

from scout.llm import AnthropicLlmClient, LlmError, LlmNotConfigured, build_llm


class _Block:
    def __init__(self, text):
        self.type = "text"
        self.text = text


class _Message:
    def __init__(self, text):
        self.content = [_Block(text)]


class _StubAnthropic:
    """Stands in for anthropic.AsyncAnthropic; records the request."""

    def __init__(self, text=None, error=None):
        self.calls = []
        self._text, self._error = text, error
        self.messages = self

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        return _Message(self._text)


async def test_adapter_returns_the_json_object_from_the_models_text():
    stub = _StubAnthropic('```json\n{"location": ["Germany"]}\n```')
    llm = AnthropicLlmClient(stub)

    result = await llm.complete_json("parse this", {}, model="claude-haiku-5-5")

    assert result == {"location": ["Germany"]}
    assert stub.calls[0]["model"] == "claude-haiku-5-5"
    assert stub.calls[0]["messages"] == [{"role": "user", "content": "parse this"}]


async def test_adapter_rejects_non_json_answers():
    llm = AnthropicLlmClient(_StubAnthropic("Sorry, I cannot help"))
    with pytest.raises(LlmError):
        await llm.complete_json("p", {}, model="m")


async def test_adapter_wraps_sdk_failures():
    llm = AnthropicLlmClient(_StubAnthropic(error=RuntimeError("boom")))
    with pytest.raises(LlmError):
        await llm.complete_json("p", {}, model="m")


async def test_without_an_api_key_the_llm_says_how_to_configure_it():
    llm = build_llm(None)
    with pytest.raises(LlmNotConfigured, match="ANTHROPIC_API_KEY"):
        await llm.complete_json("p", {})


def test_with_an_api_key_the_real_adapter_is_used():
    assert isinstance(build_llm("sk-ant-test"), AnthropicLlmClient)
