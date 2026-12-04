"""
カウンセリングエンドポイント
"""

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from ...core.logging import get_logger
from ...domain.services.counseling import (
    ConversationMessage as DomainConversationMessage,
)
from ...domain.services.counseling import (
    CounselingRequest as DomainRequest,
)
from ...domain.services.counseling import (
    CounselingService,
)
from ...domain.services.emotion import EmotionService
from ..auth import verify_api_key
from ..dependencies import get_counseling_service, get_emotion_service
from ..schemas import (
    CounselingRequest,
    CounselingResponse,
    DetectCrisisRequest,
    DetectCrisisResponse,
    EmotionAnalysisResponse,
)

logger = get_logger(__name__)

router = APIRouter(
    prefix="/v1/counseling",
    tags=["counseling"],
    dependencies=[Depends(verify_api_key)],
)

# 危機対応リソース（日本）- ユーザーから要求された場合にのみ使用
CRISIS_RESOURCES = [
    "いのちの電話: 0570-783-556",
    "よりそいホットライン: 0120-279-338",
    "こころの健康相談統一ダイヤル: 0570-064-556",
]


@router.post("/detect-crisis", response_model=DetectCrisisResponse)
async def detect_crisis(
    request: DetectCrisisRequest,
    emotion_service: EmotionService = Depends(get_emotion_service),
) -> DetectCrisisResponse:
    """
    危機検出だけを行う（応答は生成しない）

    人間同士のやりとりなど、AI 応答を伴わない発話の判定に使う。
    """
    analysis = await emotion_service.analyze_window(
        request.message, request.recent_user_messages
    )
    return DetectCrisisResponse(is_crisis=analysis.is_crisis)


@router.post("", response_model=CounselingResponse)
async def counseling(
    request: CounselingRequest,
    service: CounselingService = Depends(get_counseling_service),
) -> CounselingResponse:
    """
    カウンセリングメインエンドポイント

    メッセージを受け取り、感情分析・アドバイス生成を行う。
    """
    try:
        # 会話履歴をドメインモデルに変換
        conversation_history = None
        if request.conversation_history:
            conversation_history = [
                DomainConversationMessage(role=msg.role, content=msg.content)
                for msg in request.conversation_history
            ]

        # ドメインリクエストに変換
        domain_request = DomainRequest(
            message=request.message,
            user_id=request.user_id,
            session_id=request.session_id,
            user_name=request.user_name,
            conversation_history=conversation_history,
            context_summary=request.context_summary,
            use_custom_prompt=request.use_custom_prompt,
            custom_prompt=request.custom_prompt,
            persona=request.persona,
            closing_turn=request.closing_turn,
        )

        # カウンセリング実行
        result = await service.generate_response(domain_request)

        # レスポンス整形（危機対応でもリソースを強制表示しない - 傾聴重視）
        # crisis_resources はクライアントが必要に応じて使用可能
        formatted_response = result.response
        crisis_resources: list[str] | None = CRISIS_RESOURCES if result.is_crisis else None

        # APIレスポンスに変換
        return CounselingResponse(
            response=result.response,
            session_id=result.session_id,
            timestamp=result.timestamp,
            emotion_analysis=EmotionAnalysisResponse(
                primary_emotion=result.emotion_analysis.primary_emotion.value,
                intensity=result.emotion_analysis.intensity,
                stability=result.emotion_analysis.stability,
                is_crisis=result.emotion_analysis.is_crisis,
                all_emotions=result.emotion_analysis.all_emotions,
                confidence=result.emotion_analysis.confidence,
            ),
            advice_type=result.advice_type,
            follow_up_questions=result.follow_up_questions,
            is_crisis=result.is_crisis,
            formatted_response=formatted_response,
            crisis_resources=crisis_resources,
        )

    except ValueError as e:
        logger.warning(f"Counseling validation error: {e}")
        raise HTTPException(
            status_code=400,
            detail={
                "message": "うまく受け取れませんでした。もう一度お試しください。",
                "error": "validation_error",
                "suggestion": "メッセージが空でないか確認してください。",
            },
        )
    except Exception as e:
        logger.error(f"Counseling error: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail={
                "message": "申し訳ありません。一時的な問題が発生しました。",
                "error": "internal_error",
                "suggestion": "しばらく待ってからもう一度お試しください。問題が続く場合は、直接相談窓口へのご連絡もご検討ください。",
                "resources": CRISIS_RESOURCES,
            },
        )


@router.post("/stream")
async def counseling_stream(
    request: CounselingRequest,
    service: CounselingService = Depends(get_counseling_service),
) -> StreamingResponse:
    """
    カウンセリングストリーミングエンドポイント

    SSE形式でAI応答をチャンクごとに返す。
    感情分析等のメタデータはストリーム完了時に送信。
    """
    try:
        conversation_history = None
        if request.conversation_history:
            conversation_history = [
                DomainConversationMessage(role=msg.role, content=msg.content)
                for msg in request.conversation_history
            ]

        domain_request = DomainRequest(
            message=request.message,
            user_id=request.user_id,
            session_id=request.session_id,
            user_name=request.user_name,
            conversation_history=conversation_history,
            context_summary=request.context_summary,
            use_custom_prompt=request.use_custom_prompt,
            custom_prompt=request.custom_prompt,
            persona=request.persona,
            closing_turn=request.closing_turn,
        )

        stream, context = await service.generate_response_stream(domain_request)

        async def event_generator():
            try:
                async for chunk in stream:
                    yield f"data: {json.dumps({'chunk': chunk}, ensure_ascii=False)}\n\n"

                # メタデータを最終イベントとして送信
                crisis_resources = CRISIS_RESOURCES if context.is_crisis else None
                done_data = {
                    "done": True,
                    "session_id": context.session_id,
                    "timestamp": datetime.now().isoformat(),
                    "emotion_analysis": {
                        "primary_emotion": context.emotion_analysis.primary_emotion.value,
                        "intensity": context.emotion_analysis.intensity,
                        "stability": context.emotion_analysis.stability,
                        "is_crisis": context.emotion_analysis.is_crisis,
                        "all_emotions": context.emotion_analysis.all_emotions,
                        "confidence": context.emotion_analysis.confidence,
                    },
                    "advice_type": context.advice_type,
                    "follow_up_questions": context.follow_up_questions,
                    "is_crisis": context.is_crisis,
                    "crisis_resources": crisis_resources,
                }
                yield f"data: {json.dumps(done_data, ensure_ascii=False)}\n\n"
            except Exception as e:
                logger.error(f"Stream error: {e}", exc_info=True)
                error_data = {"error": "stream_error"}
                yield f"data: {json.dumps(error_data, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    except ValueError as e:
        logger.warning(f"Stream validation error: {e}")
        raise HTTPException(
            status_code=400,
            detail={"message": "うまく受け取れませんでした。", "error": "validation_error"},
        )
    except Exception as e:
        logger.error(f"Stream setup error: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail={"message": "申し訳ありません。一時的な問題が発生しました。", "error": "internal_error"},
        )
