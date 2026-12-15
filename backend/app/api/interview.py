"""Interview API routes — wired to Prep / Live / Post agents.

Supports two modes:
  - Text mode:  REST endpoints for text-based mock interviews
  - Voice mode: WebSocket + audio endpoints for real voice interviews
"""

import asyncio
import secrets
import sqlite3
from pathlib import Path

from starlette.requests import HTTPConnection
from starlette.websockets import WebSocketState
from fastapi import Request, Response

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect

from app.agent.evidence import review_records
from app.agent.strategy import configure
from app.agent.prep.agent import PrepAgent
from app.agent.live.agent import LiveAgent
from app.agent.post.agent import PostAgent
from app.models.interview import (
    InterviewContext,
    InterviewDifficulty,
    InterviewerStyle,
    InterviewStatus,
    RoleEnum,
)
from app.core.config import settings
from app.api.learning import identify
from app.services.learning import learning_store, topic_key
from app.services.session_store import SessionStore, TTL_SECONDS
from app.services.interview_flow import InterviewFlow, MessageRequest, SessionError
from app.services.livekit.worker import synthesise_reply, transcribe_answer
from app.services.resume_parser import parse_resume
from app.services.personalization import build_plan
from app.services.question_bank import catalogue, resolve_role
from app.services.training import practice_item, topics

router = APIRouter()

MAX_RESUME_BYTES = 5 * 1024 * 1024
ALLOWED_RESUME_EXTENSIONS = {".pdf", ".docx", ".txt"}


# ── Agent singletons ─────────────────────────────────────
_prep_agent = PrepAgent()
_live_agent = LiveAgent()
_post_agent = PostAgent()

sessions = SessionStore(settings.session_db_path)


@router.get("/options")
async def interview_options():
    return {"styles_enabled": settings.m11_styles}


@router.get("/questions")
async def list_questions():
    """Public metadata only. Review material is visible after practice."""
    index = topics()
    return [
        {"id": item.id, "role": item.role, "text": item.text, "phase": item.phase,
         "skill": item.skill, "difficulty": item.difficulty, "url": item.url,
         "topic": index[item.id].topic}
        for item in catalogue().values()
    ]


@router.post("/create")
async def create_interview(
    request: Request,
    response: Response,
    position: str = Form("", max_length=120),
    job_description: str = Form("", max_length=3000),
    difficulty: InterviewDifficulty = Form(InterviewDifficulty.STANDARD),
    interviewer_style: InterviewerStyle = Form(InterviewerStyle.PROFESSIONAL),
    duration_minutes: int = Form(25, ge=10, le=60),
    resume: UploadFile | None = File(None),
    focus_question_id: str = Form("", max_length=80),
    training_variant_id: str = Form("", max_length=80),
):
    """Create a new interview session. Upload a resume (PDF/DOCX/TXT) for personalised questions.

    position is optional — when a resume is provided, the LLM infers the target role.
    """
    import logging
    _log = logging.getLogger(__name__)

    resume_text: str | None = None
    resume_data: dict | None = None  # Structured resume output (v2)

    uid = await asyncio.to_thread(identify, request)
    if request.headers.get("x-learner-id", uid) != uid:
        raise SessionError("登录状态已变更，请刷新页面后再开始练习", 401)
    replay = None
    if focus_question_id.startswith("retry:"):
        if not uid:
            raise SessionError("请先登录以重练个人错题", 401)
        position, replay = await asyncio.to_thread(learning_store().replay, uid, focus_question_id)
    if training_variant_id:
        if not uid:
            raise SessionError("请登录后选择个人变式题", 401)
        if focus_question_id or not training_variant_id.startswith("variant:"):
            raise SessionError("请在完整模拟中选择一道变式题", 400)
        plan = await asyncio.to_thread(learning_store().training, uid)
        if not any(a["variant_id"] == training_variant_id for a in plan["areas"]):
            raise SessionError("变式题已更新，请从今日训练重新选择", 409)
    selected = practice_item(focus_question_id) if focus_question_id else None
    if focus_question_id and not selected and not replay:
        raise HTTPException(400, "题目不存在，请刷新题库")
    if selected or replay:
        if resume or job_description.strip():
            raise HTTPException(400, "单题练习不需要简历或岗位描述")
        duration_minutes = 10
    if selected:
        position = selected.role
        difficulty = {2: InterviewDifficulty.WARMUP, 3: InterviewDifficulty.STANDARD,
                      4: InterviewDifficulty.CHALLENGE}[selected.difficulty]
    if resume and resume.filename:
        safe_filename = Path(resume.filename).name
        extension = Path(safe_filename).suffix.lower()
        if len(safe_filename) > 255 or extension not in ALLOWED_RESUME_EXTENSIONS:
            raise HTTPException(400, "仅支持 PDF、DOCX、TXT 简历文件")

        # Read one byte past the limit so oversized uploads are rejected before parsing.
        content = await resume.read(MAX_RESUME_BYTES + 1)
        if len(content) > MAX_RESUME_BYTES:
            raise HTTPException(413, "简历文件不能超过 5 MB")
        if not content:
            raise HTTPException(400, "简历文件为空，请重新选择")

        try:
            resume_data = await parse_resume(content, safe_filename)
            resume_text = resume_data["text"]
            _log.info(
                f"Parsed resume: {resume_data['metadata']['char_count']} chars, "
                f"{resume_data['metadata']['paragraph_count']} paragraphs, "
                f"{resume_data['metadata']['table_count']} tables, "
                f"{len(resume_data['blocks'])} blocks (ordered), "
                f"quality={'OK' if not resume_data['quality']['suspicious'] else 'SUSPICIOUS: ' + str(resume_data['quality']['issues'])}"
            )
            if resume_data["text_truncated"]:
                _log.warning(f"Resume text truncated from {resume_data['metadata']['char_count']} to {len(resume_text)} chars")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except ImportError as exc:
            raise HTTPException(500, "简历解析组件不可用，请联系管理员") from exc
        except Exception as exc:
            _log.warning("Resume parse failed (%s)", type(exc).__name__)
            raise HTTPException(400, "无法读取简历，请重新导出或使用 UTF-8 纯文本") from exc

    if not resume_text and not focus_question_id:
        raise HTTPException(400, "请上传简历文件（PDF/DOCX/TXT），AI 将根据你的背景生成个性化面试")

    position = position.strip()
    ctx = await _prep_agent.run(
        position=position,
        resume_text=resume_text,
        job_description=job_description.strip(),
        difficulty=difficulty,
        duration_minutes=duration_minutes,
    )
    ctx.focus_question_id = focus_question_id
    ctx.learner_id = uid
    if uid and not focus_question_id:
        ctx.recent_bank_ids = await asyncio.to_thread(learning_store().recent_bank_ids, uid)
    if settings.m13_enabled and not focus_question_id:
        history = await asyncio.to_thread(learning_store().skills, uid, resolve_role(ctx)) if uid else []
        ctx.interview_plan = build_plan(ctx, resume_text or "", job_description, history)
    configure(ctx, settings)
    ctx.followups_enabled = settings.m11_followups and not focus_question_id
    ctx.clarification_mode = settings.m11_clarification if ctx.followups_enabled else "off"
    if settings.m11_styles and not focus_question_id:
        ctx.interviewer_style = interviewer_style
    if training_variant_id:
        variant = practice_item(training_variant_id)
        if not variant or resolve_role(ctx) != variant.role:
            raise SessionError("岗位与变式题不匹配，请重新选择或取消变式题", 400)
        ctx.training_variant_id = training_variant_id
    if replay:
        ctx.replay_text = replay.question_text
        ctx.replay_phase = replay.phase
    if resume_data and resume_data["text_truncated"]:
        ctx.resume_warnings.append("简历超过 12000 字，已截取前 12000 字。")
    if resume_data and resume_data["quality"]["suspicious"]:
        ctx.resume_warnings.append("简历中可用文字偏少或排版较碎，请确认项目经历是否完整。")
    token = secrets.token_urlsafe(32)
    await asyncio.to_thread(sessions.create, ctx, token)
    response.set_cookie(
        "interview_owner", token, path=f"/api/interview/{ctx.session_id}",
        httponly=True, secure=settings.secure_cookies or request.url.scheme == "https", samesite="strict", max_age=TTL_SECONDS,
    )
    return public_state(ctx)


def public_state(ctx: InterviewContext, since: int | None = None) -> dict:
    """Explicit public contract. Internal evaluations and prompt context stay server-side."""
    # A client with the preceding snapshot can append just this submitted turn.
    delta = not ctx.scorecard and since is not None and since + 1 == ctx.revision == ctx.last_answer_revision
    visible = ctx.model_copy(update={
        "transcript": ctx.transcript[ctx.last_answer_offset:], "answer_records": ctx.answer_records[-1:],
    }) if delta else ctx
    result = {
        "account_practice": bool(ctx.learner_id),
        "delta": delta,
        **visible.model_dump(mode="json", include={
            "session_id", "focus_question_id", "status", "resume_warnings", "target_position", "difficulty", "duration_minutes",
            "current_phase", "current_question_id", "transcript", "answered_questions",
            "total_questions", "elapsed_seconds", "interviewer_style", "scorecard", "revision",
        }),
        "answer_records": review_records(ctx) if ctx.scorecard else [
            row.model_dump(mode="json", include={"question_id", "question_text", "phase", "candidate_answer",
                                                "root_question_id", "parent_question_id", "follow_up_index"})
            for row in visible.answer_records
        ],
        "progress": _live_agent.get_progress(ctx),
    }
    if ctx.scorecard and ctx.learner_id:
        for item in result["answer_records"]:
            item["practice_id"] = topic_key(item, ctx.scorecard.role)
    return result


def flow(session_id: str, connection: HTTPConnection) -> InterviewFlow:
    return InterviewFlow(sessions, _live_agent, _post_agent, session_id,
                         connection.cookies.get("interview_owner", ""), lambda: identify(connection))


@router.get("/{session_id}")
async def get_interview(session_id: str, request: Request):
    return public_state(await flow(session_id, request).read())


@router.post("/{session_id}/start")
async def start_interview(session_id: str, request: Request):
    return public_state(await flow(session_id, request).start())


@router.post("/{session_id}/send")
async def send_message(session_id: str, payload: MessageRequest, request: Request):
    return public_state(await flow(session_id, request).submit(payload), payload.revision)


@router.post("/{session_id}/pause")
async def pause_interview(session_id: str, request: Request):
    return public_state(await flow(session_id, request).set_paused(True))


@router.post("/{session_id}/resume")
async def resume_interview(session_id: str, request: Request):
    return public_state(await flow(session_id, request).set_paused(False))


@router.get("/{session_id}/progress")
async def get_progress(session_id: str, request: Request):
    return _live_agent.get_progress(await flow(session_id, request).read())


@router.get("/{session_id}/skills")
async def get_skills(session_id: str, request: Request):
    ctx = await flow(session_id, request).read()
    state = ctx.adaptive_state
    progress = _live_agent.get_progress(ctx)
    return {**progress, "phase": ctx.current_phase, "turns_on_topic": state.turns_on_topic if state else 0}


@router.post("/{session_id}/finish")
async def finish_interview(session_id: str, request: Request):
    ctx = await flow(session_id, request).finish()
    result = public_state(ctx)
    if ctx.learner_id:
        try:
            archive = learning_store()
            result["archive_status"] = await asyncio.to_thread(archive.archive, ctx)
            if result["archive_status"] == "saved":
                saved = await asyncio.to_thread(archive.report, ctx.learner_id, ctx.session_id)
                result["answer_records"] = saved["answer_records"]
        except sqlite3.Error:
            # The completed temporary report stays readable and /finish is safe to retry.
            result["archive_status"] = "pending"
    return result


async def voice_state(ctx: InterviewContext, since: int | None = None) -> dict:
    turn = next(t for t in reversed(ctx.transcript) if t.role == RoleEnum.INTERVIEWER)
    audio = await synthesise_reply(turn.content) if ctx.status != InterviewStatus.PAUSED else ""
    return {**public_state(ctx, since), "text": turn.content, "phase": ctx.current_phase,
            "audio_base64": audio, "is_done": ctx.status == InterviewStatus.POST}


@router.post("/{session_id}/voice/start")
async def voice_start(session_id: str, request: Request):
    return await voice_state(await flow(session_id, request).start())


@router.post("/{session_id}/voice/send")
async def voice_send(session_id: str, payload: MessageRequest, request: Request):
    return await voice_state(await flow(session_id, request).submit(payload), payload.revision)


@router.websocket("/{session_id}/voice/ws")
async def voice_websocket(ws: WebSocket, session_id: str):
    """A binary message contains one complete 16 kHz mono PCM answer."""
    await ws.accept()
    try:
        session = flow(session_id, ws)
        ctx = await session.start()
        await ws.send_json({"type": "interviewer", **await voice_state(ctx)})
        while True:
            packet = await ws.receive()
            if packet["type"] == "websocket.disconnect":
                return
            try:
                current = await session.read()
                if current.status != InterviewStatus.LIVE:
                    raise HTTPException(409, "面试已暂停或结束")
                if packet.get("bytes") is not None:
                    text = await transcribe_answer(packet["bytes"])
                else:
                    text = packet["text"]
                if packet.get("bytes") is None and text.lstrip().startswith("{"):
                    payload = MessageRequest.model_validate_json(text)
                else:
                    payload = MessageRequest(content=text, question_id=ctx.current_question_id,
                                             revision=current.revision)
                ctx = await session.submit(payload)
            except ValueError:
                await ws.send_json({"type": "error", "message": "未能识别有效回答，请重试或使用文字"})
                continue
            await ws.send_json({"type": "interviewer", **await voice_state(ctx)})
            if ctx.status == InterviewStatus.POST:
                await ws.send_json({"type": "done"})
                break
    except SessionError as exc:
        await ws.send_json({"type": "error", "message": str(exc)})
    except WebSocketDisconnect:
        return
    except HTTPException as exc:
        await ws.send_json({"type": "error", "message": exc.detail})
    finally:
        if ws.client_state == WebSocketState.CONNECTED:
            await ws.close()
