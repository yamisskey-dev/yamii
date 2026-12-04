"""
API Schemas
Pydanticモデル定義
Zero-Knowledge アーキテクチャ対応版
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

# === カウンセリング ===


class ConversationMessage(BaseModel):
    """会話履歴の1メッセージ"""

    role: str = Field(..., description="user または assistant")
    content: str = Field(..., max_length=5000, description="メッセージ内容")


class CounselingRequest(BaseModel):
    """カウンセリングリクエスト"""

    message: str = Field(..., min_length=1, max_length=10000, description="相談メッセージ")
    user_id: str = Field(..., min_length=1, description="ユーザーID")
    user_name: str | None = Field(None, description="表示名")
    session_id: str | None = Field(None, description="セッションID")
    # セッション内文脈保持: クライアントが管理する会話履歴（最大10件推奨）
    conversation_history: list[ConversationMessage] | None = Field(
        None,
        description="セッション内の会話履歴（クライアント管理、最大10件推奨）",
        max_length=20,
    )
    # 会話メモリ: 履歴ウィンドウから溢れた過去の相談内容の要約（クライアント管理）
    context_summary: str | None = Field(
        None, max_length=4000, description="過去の相談内容のローリング要約"
    )
    use_custom_prompt: bool = Field(
        True,
        description="False のときカスタムプロンプトを使わない（他人のセッションへの回答、モデレーション、危機時）",
    )
    custom_prompt: str | None = Field(
        None,
        max_length=2000,
        description="利用者が書いた設定文。渡されたら保存済みのカスタムプロンプトより優先する",
    )
    persona: str | None = Field(
        None, max_length=2000, description="運営が書いた聞き手の設定文（名前・人柄・口調）"
    )
    closing_turn: bool = Field(
        False, description="今日最後の返事（問いかけで終わらせず区切る）"
    )


class DetectCrisisRequest(BaseModel):
    """危機検出リクエスト（応答は生成しない）"""

    message: str = Field(..., min_length=1, max_length=10000)
    recent_user_messages: list[str] = Field(
        default_factory=list, max_length=10, description="直近の本人の発話（古い順）"
    )


class DetectCrisisResponse(BaseModel):
    """危機検出レスポンス"""

    is_crisis: bool


class EmotionAnalysisResponse(BaseModel):
    """感情分析結果"""

    primary_emotion: str
    intensity: float
    stability: float
    is_crisis: bool
    all_emotions: dict[str, float]
    confidence: float


class CounselingResponse(BaseModel):
    """カウンセリングレスポンス"""

    response: str
    session_id: str
    timestamp: datetime
    emotion_analysis: EmotionAnalysisResponse
    advice_type: str
    follow_up_questions: list[str]
    is_crisis: bool
    # 危機対応情報を含む整形済みレスポンス
    formatted_response: str | None = Field(
        None, description="プラットフォーム表示用整形済みレスポンス"
    )
    crisis_resources: list[str] | None = Field(None, description="危機対応リソース")


# === ユーザー ===


class UserProfileRequest(BaseModel):
    """ユーザープロファイル設定リクエスト"""

    explicit_profile: str | None = Field(None, max_length=3000)
    display_name: str | None = Field(None, max_length=100)


# === システム ===


class HealthResponse(BaseModel):
    """ヘルスチェックレスポンス"""

    status: str
    timestamp: datetime
    version: str
    components: dict[str, bool]


class SummarizeTitleRequest(BaseModel):
    """タイトル生成リクエスト"""

    message: str = Field(..., min_length=1, max_length=10000, description="タイトルを生成する元メッセージ")


class SummarizeTitleResponse(BaseModel):
    """タイトル生成レスポンス"""

    title: str = Field(..., description="生成されたタイトル")


class SummarizeContextRequest(BaseModel):
    """会話コンテキスト要約リクエスト"""

    previous_summary: str | None = Field(
        None, max_length=4000, description="これまでの要約（あれば統合して更新）"
    )
    messages: list[ConversationMessage] = Field(
        ..., min_length=1, max_length=40, description="要約対象の会話メッセージ"
    )


class SummarizeDayRequest(BaseModel):
    """今日のまとめリクエスト"""

    messages: list[ConversationMessage] = Field(
        ..., min_length=1, max_length=100, description="今日の会話（危機と判定された発話は除いて渡す）"
    )
    persona: str | None = Field(
        None, max_length=2000, description="運営が書いた聞き手の設定文（口調に使う）"
    )


class SummarizeContextResponse(BaseModel):
    """会話コンテキスト要約レスポンス"""

    summary: str = Field(..., description="更新された要約")


class APIInfoResponse(BaseModel):
    """API情報レスポンス"""

    service: str
    version: str
    description: str
    features: list[str]
