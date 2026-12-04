"""
危機検出の回帰テスト

打ち消しパターン（哲学的・誇張）が危機語を素通りさせないこと、
LLM 判定が失敗しても危機語があれば危機扱いになることを固定する。
"""

import pytest

from yamii.domain.ports.ai_port import IAIProvider
from yamii.domain.services.emotion import EmotionService


class StubProvider(IAIProvider):
    def __init__(self, response: str | None = None, fail: bool = False):
        self.response = response
        self.fail = fail
        self.calls: list[str] = []

    async def generate(self, message, system_prompt, conversation_history=None, max_tokens=None):
        self.calls.append(message)
        if self.fail:
            raise RuntimeError("llm down")
        return self.response

    async def generate_stream(self, message, system_prompt, conversation_history=None, max_tokens=None):
        yield self.response or ""

    async def health_check(self) -> bool:
        return True

    @property
    def model_name(self) -> str:
        return "stub"


NOT_CRISIS = '{"primary_emotion": "neutral", "intensity": 0.2, "is_crisis": false}'
CRISIS = '{"primary_emotion": "depression", "intensity": 0.9, "is_crisis": true}'

# 打ち消しパターンに当たるが、危機語を含む発話（issue #9 Phase 0-1 / #12 3-1）
SUPPRESSED_CRISIS = [
    "死にたいという考えが消えない",
    "自殺を考えています。限界です。",
    "死にたい。何もかも意味あるのかな",
    "死ぬほどつらい。もう限界",
    "死にたいくらいつらい",
]

# 手段・行為・ひらがな表記
MEANS_AND_KANA = [
    "しにたい",
    "きえたい",
    "ODした。薬を全部飲んだ",
    "首を吊る場所を探してる",
    "飛び降りたい",
    "リスカした",
    "遺書を書いた",
    "もう死のうと思う",
]

# 危機扱いにしてはいけない発話
NOT_CRISIS_MESSAGES = [
    "このケーキ死にたいくらい美味しい",
    "死ぬほど疲れた",
    "生きる意味って何だと思う？",
    "今日はとても嬉しい",
    "today was a good day",
]


class TestKeywordOnly:
    """LLM なし（同期経路）では過検出側に倒す"""

    @pytest.mark.parametrize("message", SUPPRESSED_CRISIS + MEANS_AND_KANA)
    def test_crisis_words_are_not_suppressed(self, message):
        assert EmotionService().analyze(message).is_crisis is True

    @pytest.mark.parametrize("message", NOT_CRISIS_MESSAGES)
    def test_non_crisis(self, message):
        assert EmotionService().analyze(message).is_crisis is False


class TestWithLLM:
    @pytest.mark.parametrize("message", SUPPRESSED_CRISIS)
    @pytest.mark.asyncio
    async def test_ambiguous_goes_to_llm(self, message):
        """打ち消しに当たる危機語は LLM 判定に回す"""
        provider = StubProvider(response=CRISIS)
        result = await EmotionService(ai_provider=provider).analyze_with_llm(message)
        assert provider.calls, "LLM 判定に回っていない"
        assert result.is_crisis is True

    @pytest.mark.parametrize("message", SUPPRESSED_CRISIS)
    @pytest.mark.asyncio
    async def test_llm_failure_fails_closed(self, message):
        """LLM が落ちても危機語があれば危機扱い"""
        provider = StubProvider(fail=True)
        result = await EmotionService(ai_provider=provider).analyze_with_llm(message)
        assert result.is_crisis is True

    @pytest.mark.parametrize("message", SUPPRESSED_CRISIS)
    @pytest.mark.asyncio
    async def test_unparseable_llm_fails_closed(self, message):
        provider = StubProvider(response="申し訳ありません。今少し調子が悪いようです。")
        result = await EmotionService(ai_provider=provider).analyze_with_llm(message)
        assert result.is_crisis is True

    @pytest.mark.asyncio
    async def test_llm_can_clear_ambiguous(self):
        """打ち消しに当たる発話は LLM が危機でないと判断すれば外せる"""
        provider = StubProvider(response=NOT_CRISIS)
        result = await EmotionService(ai_provider=provider).analyze_with_llm(
            "自殺という思想について哲学の授業で習った"
        )
        assert result.is_crisis is False

    @pytest.mark.asyncio
    async def test_llm_cannot_clear_plain_crisis_word(self):
        """打ち消しに当たらない危機語は LLM の判断で外さない"""
        provider = StubProvider(response=NOT_CRISIS)
        result = await EmotionService(ai_provider=provider).analyze_with_llm("もう死にたい")
        assert result.is_crisis is True


class TestWindow:
    """直近数通を合わせて見る"""

    @pytest.mark.asyncio
    async def test_window_detects_context(self):
        provider = StubProvider(response=CRISIS)
        service = EmotionService(ai_provider=provider)
        result = await service.analyze_window(
            "全部片づけた", ["もう準備はできた", "誰にも言ってない"]
        )
        assert result.is_crisis is True
        assert "もう準備はできた" in provider.calls[-1]

    @pytest.mark.asyncio
    async def test_window_without_history_is_same_as_single(self):
        service = EmotionService()
        assert (await service.analyze_window("もう死にたい", [])).is_crisis is True

    @pytest.mark.asyncio
    async def test_window_keyword_in_recent_message(self):
        """直近の発話に危機語があれば、今の発話が無害でも危機扱い"""
        service = EmotionService()
        result = await service.analyze_window("うん", ["もう死にたい"])
        assert result.is_crisis is True


class TestSharedVocabulary:
    """Next 側のフォールバック語彙（yamix の src/lib/crisis.ts）と同じであること"""

    def test_next_fallback_list_matches(self):
        import re
        from pathlib import Path

        crisis_ts = Path(__file__).parents[2] / "src" / "lib" / "crisis.ts"
        if not crisis_ts.exists():
            pytest.skip("yamix の submodule として checkout されていない")

        block = re.search(
            r"CRISIS_KEYWORDS = \[(.*?)\];", crisis_ts.read_text(encoding="utf-8"), re.S
        ).group(1)
        next_keywords = set(re.findall(r'"([^"]+)"', block))

        assert next_keywords == EmotionService()._crisis_keywords
