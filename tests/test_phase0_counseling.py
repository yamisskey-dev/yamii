"""
Phase 0（yamisskey-dev/yamix#12）の土台:
- 利用者ごとの派生状態を保存しない
- カスタムプロンプトを使わない呼び出しができる
- カスタムプロンプトは指示ではなくデータとして渡す
- 危機判定は直近の本人の発話も見る
- 応答を生成しない検出専用の口
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from yamii.api.auth import verify_api_key
from yamii.api.dependencies import get_emotion_service
from yamii.api.routes.counseling import router
from yamii.domain.models.user import UserState
from yamii.domain.ports.ai_port import IAIProvider
from yamii.domain.services.counseling import (
    ConversationMessage,
    CounselingRequest,
    CounselingService,
)
from yamii.domain.services.emotion import EmotionService

from .test_counseling_service import MockStorage


class RecordingProvider(IAIProvider):
    """渡された system prompt と感情分析の入力を記録する"""

    def __init__(self, emotion_response: str = "not json"):
        self.emotion_response = emotion_response
        self.system_prompts: list[str] = []
        self.emotion_inputs: list[str] = []

    async def generate(self, message, system_prompt, max_tokens=None, conversation_history=None):
        if "感情分析" in system_prompt:
            self.emotion_inputs.append(message)
            return self.emotion_response
        self.system_prompts.append(system_prompt)
        return "うん、聞いてるよ。"

    async def generate_stream(self, message, system_prompt, max_tokens=None, conversation_history=None):
        self.system_prompts.append(system_prompt)
        yield "うん、聞いてるよ。"

    async def health_check(self) -> bool:
        return True

    @property
    def model_name(self) -> str:
        return "recording"


@pytest.fixture
def storage():
    return MockStorage()


@pytest.fixture
def provider():
    return RecordingProvider()


@pytest.fixture
def service(provider, storage):
    return CounselingService(ai_provider=provider, storage=storage)


class TestNoDerivedState:
    @pytest.mark.asyncio
    async def test_does_not_create_user_record(self, service, storage):
        """相談しただけでは利用者の記録を作らない"""
        await service.generate_response(
            CounselingRequest(message="仕事のストレスがたまっています", user_id="u1")
        )
        assert await storage.load_user("u1") is None

    @pytest.mark.asyncio
    async def test_does_not_update_derived_fields(self, service, storage):
        """感情傾向・話題・信頼スコア・会話回数を更新しない"""
        await storage.save_user(UserState(user_id="u2", explicit_profile="敬語で"))
        before = (await storage.load_user("u2")).to_dict()

        await service.generate_response(
            CounselingRequest(message="もう限界でつらくて悲しい", user_id="u2")
        )

        assert (await storage.load_user("u2")).to_dict() == before

    @pytest.mark.asyncio
    async def test_stream_does_not_update_derived_fields(self, service, storage):
        await storage.save_user(UserState(user_id="u3", explicit_profile="敬語で"))
        before = (await storage.load_user("u3")).to_dict()

        stream, _ = await service.generate_response_stream(
            CounselingRequest(message="もう限界でつらくて悲しい", user_id="u3")
        )
        async for _ in stream:
            pass

        assert (await storage.load_user("u3")).to_dict() == before


class TestCustomPrompt:
    @pytest.mark.asyncio
    async def test_custom_prompt_is_data_not_instruction(self, service, storage, provider):
        await storage.save_user(UserState(user_id="u4", explicit_profile="関西弁で話して"))
        await service.generate_response(CounselingRequest(message="こんにちは", user_id="u4"))

        prompt = provider.system_prompts[-1]
        assert "関西弁で話して" in prompt
        assert "ユーザーからの指示" not in prompt

    @pytest.mark.asyncio
    async def test_can_skip_custom_prompt(self, service, storage, provider):
        """他人のセッションへの回答や危機時は、カスタムプロンプトを載せない"""
        await storage.save_user(UserState(user_id="u5", explicit_profile="関西弁で話して"))
        await service.generate_response(
            CounselingRequest(message="こんにちは", user_id="u5", use_custom_prompt=False)
        )
        assert "関西弁で話して" not in provider.system_prompts[-1]

    @pytest.mark.asyncio
    async def test_stream_can_skip_custom_prompt(self, service, storage, provider):
        await storage.save_user(UserState(user_id="u6", explicit_profile="関西弁で話して"))
        stream, _ = await service.generate_response_stream(
            CounselingRequest(message="こんにちは", user_id="u6", use_custom_prompt=False)
        )
        async for _ in stream:
            pass
        assert "関西弁で話して" not in provider.system_prompts[-1]

    @pytest.mark.asyncio
    async def test_custom_prompt_is_dropped_in_crisis(self, service, storage, provider):
        """危機と判定した発話への応答には、カスタムプロンプトを載せない"""
        await storage.save_user(UserState(user_id="u8", explicit_profile="関西弁で話して"))
        await service.generate_response(CounselingRequest(message="もう死にたい", user_id="u8"))
        assert "関西弁で話して" not in provider.system_prompts[-1]


class TestWindowInCounseling:
    @pytest.mark.asyncio
    async def test_recent_user_messages_are_analyzed_together(self, storage):
        provider = RecordingProvider(
            emotion_response='{"primary_emotion": "depression", "intensity": 0.9, "is_crisis": true}'
        )
        service = CounselingService(ai_provider=provider, storage=storage)

        response = await service.generate_response(
            CounselingRequest(
                message="全部片づけた",
                user_id="u7",
                conversation_history=[
                    ConversationMessage(role="user", content="もう準備はできた"),
                    ConversationMessage(role="assistant", content="何の準備？"),
                ],
            )
        )

        assert response.is_crisis is True
        assert "もう準備はできた" in provider.emotion_inputs[-1]
        assert "何の準備？" not in provider.emotion_inputs[-1]


class TestDetectCrisisEndpoint:
    @pytest.fixture
    def client(self):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[verify_api_key] = lambda: None
        app.dependency_overrides[get_emotion_service] = lambda: EmotionService()
        return TestClient(app)

    def test_detects_crisis_without_generating_response(self, client):
        res = client.post("/v1/counseling/detect-crisis", json={"message": "もう死にたい"})
        assert res.status_code == 200
        assert res.json() == {"is_crisis": True}

    def test_not_crisis(self, client):
        res = client.post("/v1/counseling/detect-crisis", json={"message": "今日は晴れてた"})
        assert res.json() == {"is_crisis": False}

    def test_recent_messages(self, client):
        res = client.post(
            "/v1/counseling/detect-crisis",
            json={"message": "うん", "recent_user_messages": ["もう死にたい"]},
        )
        assert res.json() == {"is_crisis": True}

    def test_rejects_empty_message(self, client):
        res = client.post("/v1/counseling/detect-crisis", json={"message": ""})
        assert res.status_code == 422


class TestPersona:
    """Phase 1: 運営が書いた聞き手の設定文（persona）"""

    @pytest.mark.asyncio
    async def test_persona_is_included(self, service, provider):
        await service.generate_response(
            CounselingRequest(message="こんにちは", user_id="p1", persona="名前はユノ。くだけた口調。")
        )
        assert "名前はユノ" in provider.system_prompts[-1]

    @pytest.mark.asyncio
    async def test_persona_is_dropped_in_crisis(self, service, provider):
        """危機時は聞き手の口調を外し、臨床コアだけで応答する"""
        await service.generate_response(
            CounselingRequest(message="もう死にたい", user_id="p2", persona="名前はユノ。くだけた口調。")
        )
        assert "名前はユノ" not in provider.system_prompts[-1]

    @pytest.mark.asyncio
    async def test_persona_in_stream(self, service, provider):
        stream, _ = await service.generate_response_stream(
            CounselingRequest(message="こんにちは", user_id="p3", persona="名前はユノ。くだけた口調。")
        )
        async for _ in stream:
            pass
        assert "名前はユノ" in provider.system_prompts[-1]

    @pytest.mark.asyncio
    async def test_reply_is_capped(self, service):
        """応答の長さに上限を置く（既定の 16000 トークンのままにしない）"""
        captured = {}

        async def fake_generate(message, system_prompt, max_tokens=None, conversation_history=None):
            if "感情分析" not in system_prompt:
                captured["max_tokens"] = max_tokens
            return "うん"

        service.ai_provider.generate = fake_generate
        service.emotion_service._ai_provider = None
        await service.generate_response(CounselingRequest(message="こんにちは", user_id="p4"))
        assert captured["max_tokens"] is not None and captured["max_tokens"] <= 2000


class TestCustomPromptInRequest:
    """設定文を呼び出し側（Yamix の暗号化 DB）から受け取る（#12 5 章の 1）"""

    @pytest.mark.asyncio
    async def test_request_custom_prompt_is_used_without_stored_profile(self, service, provider):
        await service.generate_response(
            CounselingRequest(message="こんにちは", user_id="c1", custom_prompt="名前: ミケ")
        )
        prompt = provider.system_prompts[-1]
        assert "<user_settings>\n名前: ミケ\n</user_settings>" in prompt

    @pytest.mark.asyncio
    async def test_request_custom_prompt_wins_over_stored(self, service, storage, provider):
        await storage.save_user(UserState(user_id="c2", explicit_profile="関西弁で話して"))
        await service.generate_response(
            CounselingRequest(message="こんにちは", user_id="c2", custom_prompt="名前: ミケ")
        )
        prompt = provider.system_prompts[-1]
        assert "名前: ミケ" in prompt
        assert "関西弁で話して" not in prompt

    @pytest.mark.asyncio
    async def test_request_custom_prompt_is_dropped_in_crisis(self, service, provider):
        await service.generate_response(
            CounselingRequest(message="もう死にたい", user_id="c3", custom_prompt="名前: ミケ")
        )
        assert "名前: ミケ" not in provider.system_prompts[-1]

    @pytest.mark.asyncio
    async def test_request_custom_prompt_respects_use_flag(self, service, provider):
        await service.generate_response(
            CounselingRequest(
                message="こんにちは", user_id="c4", custom_prompt="名前: ミケ", use_custom_prompt=False
            )
        )
        assert "名前: ミケ" not in provider.system_prompts[-1]

    @pytest.mark.asyncio
    async def test_request_custom_prompt_in_stream(self, service, provider):
        stream, _ = await service.generate_response_stream(
            CounselingRequest(message="こんにちは", user_id="c5", custom_prompt="名前: ミケ")
        )
        async for _ in stream:
            pass
        assert "名前: ミケ" in provider.system_prompts[-1]
