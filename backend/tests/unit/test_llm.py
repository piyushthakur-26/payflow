import pytest
from pydantic import BaseModel

from backend.llm.base import (
    Attachment,
    LLMError,
    LLMResponse,
    LLMUsage,
    RenderedPrompt,
    TransientLLMError,
    complete_structured,
    parse_json_object,
)
from backend.llm.cache import CachingLLM, ReplayLLM
from backend.llm.chain import FallbackLLM, MeteredLLM, UsageMeter, estimate_cost_inr
from backend.llm.fake import FakeLLM
from backend.llm.prompts import render


class Echo:
    def __init__(self, name: str, replies: list[object]) -> None:
        self.name, self.replies, self.calls = name, list(replies), 0

    @property
    def model(self) -> str:
        return f"{self.name}-model"

    async def complete(self, prompt, *, json_schema=None):
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return LLMResponse(text=str(reply), usage=LLMUsage(prompt.prompt_id, self.name, self.model, 10, 5))


class Thing(BaseModel):
    value: int


PROMPT = RenderedPrompt("p", 1, "sys", "user", attachments=(Attachment(b"%PDF-1", "application/pdf"),))


def test_parse_json_tolerates_fences_and_prose() -> None:
    assert parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_object('Sure! {"a": 2} hope that helps') == {"a": 2}


async def test_structured_output_repairs_once() -> None:
    llm = Echo("a", ["not json", '{"value": 3}'])
    thing, usages = await complete_structured(llm, PROMPT, Thing)
    assert thing.value == 3 and len(usages) == 2


async def test_structured_output_gives_up_after_repair() -> None:
    with pytest.raises(LLMError):
        await complete_structured(Echo("a", ["x", "y"]), PROMPT, Thing)


async def test_fallback_moves_on_after_a_transient_error() -> None:
    first, second = Echo("a", [TransientLLMError("busy")]), Echo("b", ['{"value": 1}'])
    response = await FallbackLLM([first, second], base_delay_s=0).complete(PROMPT)
    assert response.usage.provider == "b"


async def test_fallback_retries_the_last_provider_then_fails() -> None:
    only = Echo("a", [TransientLLMError("1"), TransientLLMError("2"), TransientLLMError("3")])
    with pytest.raises(LLMError, match="all LLM providers failed"):
        await FallbackLLM([only], retries=2, base_delay_s=0).complete(PROMPT)
    assert only.calls == 3


async def test_meter_enforces_the_token_budget() -> None:
    meter = UsageMeter(token_budget=20)
    llm = MeteredLLM(Echo("a", ["1", "2", "3"]), meter)
    await llm.complete(PROMPT)
    await llm.complete(PROMPT)
    with pytest.raises(LLMError, match="budget"):
        await llm.complete(PROMPT)


def test_cost_estimate_is_zero_for_fake() -> None:
    assert estimate_cost_inr(LLMUsage("p", "fake", "f", 1000, 1000)) == 0
    assert estimate_cost_inr(LLMUsage("p", "gemini", "g", 1_000_000, 0)) > 0


async def test_record_then_replay(tmp_path) -> None:
    live = Echo("a", ['{"value": 7}'])
    recorder = CachingLLM(live, tmp_path / "cache", record_dir=tmp_path / "rec")
    await recorder.complete(PROMPT)
    again = await recorder.complete(PROMPT)  # cache hit, no second live call
    assert live.calls == 1 and again.usage.cached
    replayed = await ReplayLLM(tmp_path / "rec").complete(PROMPT)
    assert replayed.text == '{"value": 7}'
    other = RenderedPrompt("p", 2, "sys", "user")
    with pytest.raises(LLMError, match="no recording"):
        await ReplayLLM(tmp_path / "rec").complete(other)


def test_prompts_render_and_carry_variables() -> None:
    prompt = render("extract_invoice", buyer_name="Acme", buyer_gstin="27X", text_layer="hello")
    assert "Acme" in prompt.system and "hello" in prompt.user
    assert prompt.version >= 1 and prompt.variables["buyer_name"] == "Acme"


async def test_fake_llm_unknown_file_is_low_confidence() -> None:
    response = await FakeLLM().complete(render("extract_invoice", buyer_name="A", buyer_gstin="B", text_layer="",
                                               attachments=(Attachment(b"unknown", "application/pdf"),)))  # fmt: skip
    assert '"vendor_gstin": 0.2' in response.text
