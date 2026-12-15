"""Session commands shared by REST and WebSocket. Transport-independent state transitions."""
import asyncio
from collections.abc import Callable
from datetime import datetime
from hashlib import sha256
import json

from pydantic import BaseModel, Field, field_validator

from app.agent.live.agent import LiveAgent
from app.agent.post.agent import PostAgent
from app.models.interview import EvalAction, InterviewContext, InterviewStatus, QuestionLink, RoleEnum, Turn
from app.services.session_store import SessionStore


class SessionError(Exception):
    def __init__(self, detail: str, status: int = 409):
        super().__init__(detail)
        self.status = status


class MessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    question_id: str | None = Field(None, min_length=1, max_length=64)
    revision: int | None = Field(None, ge=0)
    submission_id: str | None = Field(None, min_length=1, max_length=128)

    @field_validator("content")
    @classmethod
    def strip_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("回答不能为空")
        return value.strip()


class InterviewFlow:
    def __init__(self, store: SessionStore, live: LiveAgent, post: PostAgent, sid: str, owner: str,
                 identify: Callable[[], str] | None = None):
        self.identify = identify
        self.store, self.live, self.post = store, live, post
        self.sid, self.owner = sid, owner
        self.lock = store.lock_for(sid)

    async def read(self, *, writing: bool = False) -> InterviewContext:
        # A read cannot commit the deadline over a response that arrived in time.
        ctx = await asyncio.to_thread(self.store.load, self.sid, self.owner)
        if ctx is None:
            raise SessionError("会话不存在或已过期", 404)
        if ctx.learner_id and (not self.identify or await asyncio.to_thread(self.identify) != ctx.learner_id):
            raise SessionError("请使用开始练习时的账号重新登录", 401)
        self.live.sync_clock(ctx, finalize=writing or not self.lock.locked())
        return ctx

    async def _save(self, ctx: InterviewContext):
        if not await asyncio.to_thread(self.store.save, ctx):
            raise SessionError("会话已更新，请同步后重试")

    async def start(self) -> InterviewContext:
        async with self.lock:
            ctx = await self.read(writing=True)
            if ctx.status == InterviewStatus.PREP:
                ctx.transcript.append(await self.live.on_start(ctx))
                await self._save(ctx)
            if ctx.status != InterviewStatus.LIVE:
                raise SessionError("当前会话无法开始面试")
            return ctx

    async def submit(self, payload: MessageRequest) -> InterviewContext:
        # Bind older clients without a question ID to the question seen at arrival.
        expected = payload.question_id or (await self.read()).current_question_id
        key = payload.submission_id
        fingerprint = sha256(json.dumps([payload.question_id, payload.content]).encode()).hexdigest()
        async with self.lock:
            ctx = await self.read(writing=True)
            if key and key in ctx.submissions:
                if ctx.submissions[key] != fingerprint:
                    raise SessionError("同一提交编号不能用于其他回答")
                return ctx
            if payload.revision is not None and ctx.revision != payload.revision:
                raise SessionError("会话已更新，请同步后重试")
            if ctx.status != InterviewStatus.LIVE or not expected or ctx.current_question_id != expected:
                raise SessionError("当前问题已变更或面试已暂停、结束")
            ctx.last_answer_offset = len(ctx.transcript)
            ctx.last_answer_revision = ctx.revision + 1
            ctx.transcript.append(Turn(role=RoleEnum.CANDIDATE, content=payload.content,
                                       phase=ctx.current_phase, question_id=expected))
            reply = await self.live.on_candidate_message(ctx, payload.content)
            if not self.live.sync_clock(ctx):
                ctx.transcript.append(reply)
            elif ctx.decisions:
                # Deadline during generation: the candidate never received this question.
                decision = ctx.decisions[-1]
                decision.remaining += int(bool(ctx.pending.follow_up_index))
                decision.action, decision.reason, decision.objective = EvalAction.END, "deadline", ""
                ctx.pending = QuestionLink()
                ctx.current_question_id = ctx.current_bank_id = ctx.current_source_url = ""
                ctx.current_question_index = max(0, ctx.current_question_index - 1)
            if key:
                ctx.submissions[key] = fingerprint
            if not await asyncio.to_thread(self.store.save, ctx):
                latest = await self.read(writing=True)
                if key and latest.submissions.get(key) == fingerprint:
                    return latest
                raise SessionError("当前问题已更新，请同步面试进度")
            return ctx

    async def set_paused(self, paused: bool) -> InterviewContext:
        async with self.lock:
            ctx = await self.read(writing=True)
            if paused and ctx.status == InterviewStatus.LIVE:
                self.live.pause(ctx)
            elif not paused and ctx.status == InterviewStatus.PAUSED:
                ctx.transcript.append(self.live.resume(ctx))
            else:
                raise SessionError("当前会话状态已变化，请同步后重试")
            await self._save(ctx)
            return ctx

    async def finish(self) -> InterviewContext:
        async with self.lock:
            ctx = await self.read(writing=True)
            if ctx.scorecard:
                return ctx
            if ctx.status not in (InterviewStatus.LIVE, InterviewStatus.PAUSED, InterviewStatus.POST):
                raise SessionError("面试尚未开始")
            if not ctx.answer_records:
                raise SessionError("尚无有效回答，请先回答一道问题或退出本次练习")
            if ctx.status != InterviewStatus.POST:
                ctx.status = InterviewStatus.POST
                ctx.total_questions = ctx.answered_questions
                await self._save(ctx)
            await self.post.run(ctx)
            ctx.completed_at = datetime.now()
            await self._save(ctx)
            return ctx
