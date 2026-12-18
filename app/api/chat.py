"""RAG 问答接口（§12.1）：SSE 流式问答、检索链路详情、问答历史。"""

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.core import pipeline
from app.core.llm.router import ModelTier, resolve_client
from app.identity.quota import check_quota
from app.identity.rbac import get_current_user
from app.storage.db import get_db
from app.storage.models import Chapter, Chunk, Course, Document, QaLog, User

router = APIRouter(tags=["rag"])

HISTORY_DEFAULT_SIZE = 20
HISTORY_MAX_SIZE = 100


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    course_id: int
    scope: Literal["personal", "public", "mixed"] = "personal"


@router.post("/chat")
async def chat(
    body: ChatRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """流式问答（SSE）：额度超限在进入事件流前直接返回 429 JSON，越权课程 404。"""
    client, provider = await resolve_client(db, user, ModelTier.SHORT)
    if provider == "official":  # 自定义 Key 不占官方额度
        await check_quota(db, user)
    await pipeline.check_course_access(db, user, body.course_id, body.scope)

    async def events():
        async for event in pipeline.answer_question(db, user, body, client=client, provider=provider):
            yield {"data": json.dumps(event, ensure_ascii=False)}

    return EventSourceResponse(events())


@router.post("/retrieval/trace")
async def retrieval_trace(
    body: ChatRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """检索链路详情（调试）：返回命中 chunk 列表与融合得分，不消耗额度、不调用 LLM。"""
    hits, coarse_ids = await pipeline.retrieve(db, body.question, user, body.course_id, body.scope)
    return {
        "question": body.question,
        "course_id": body.course_id,
        "scope": body.scope,
        "coarse_chapter_ids": coarse_ids,
        "retrieval_metrics": getattr(hits, "metrics", {}),
        "hits": [
            {
                "chunk_id": h["chunk"].chunk_id,
                "section": h["chunk"].section,
                "chapter_id": h["chunk"].chapter_id,
                "page_num": h["chunk"].page_num,
                "score": round(h["score"], 6),
                "sources": h.get("sources", []),
                "route": h.get("route", body.scope),
                "fallback": h.get("fallback", False),
                "distance": getattr(h["chunk"], "_rag_distance", None),
                "snippet": h["chunk"].content[:80],
            }
            for h in hits
        ],
    }


async def _load_citation_map(
    db: AsyncSession, chunk_ids: list[str], user_id: int
) -> dict[str, dict]:
    """批量查询回答中真实引用的 chunk 溯源信息（消 N+1，仅返回 public 或本人私有 chunk）。"""
    if not chunk_ids:
        return {}
    rows = (
        await db.execute(
            select(Chunk, Document, User.nickname, Chapter.title)
            .join(Document, Document.id == Chunk.document_id)
            .join(User, User.id == Chunk.owner_id)
            .outerjoin(Chapter, Chapter.id == Chunk.chapter_id)
            .where(
                Chunk.chunk_id.in_(chunk_ids),
                or_(Chunk.scope == "public", Chunk.owner_id == user_id),
            )
        )
    ).all()
    return {
        chunk.chunk_id: {
            "chunk_id": chunk.chunk_id,
            "document_id": doc.id,
            "file_name": doc.file_name,
            "chapter": chapter_title,
            "section": chunk.section,
            "page_num": chunk.page_num,
            "source_scope": chunk.scope,
            "uploader": nickname,
            "snippet": chunk.content[:80],
        }
        for chunk, doc, nickname, chapter_title in rows
    }


@router.get("/chat/history")
async def chat_history(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    course_id: int | None = None,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=HISTORY_DEFAULT_SIZE, ge=1, le=HISTORY_MAX_SIZE),
    include_review: bool = False,
):
    """当前用户的 AI 问答历史记录（仅本人 qa_logs；默认过滤 [review] 记录）。"""
    if course_id is not None:
        await pipeline.check_course_access(db, user, course_id, "mixed")

    filters = [QaLog.user_id == user.id]
    if course_id is not None:
        filters.append(QaLog.course_id == course_id)
    if not include_review:
        filters.append(~QaLog.question.startswith("[review]"))

    total = (
        await db.execute(select(func.count()).select_from(QaLog).where(*filters))
    ).scalar_one()
    rows = (
        await db.execute(
            select(QaLog, Course.name)
            .outerjoin(Course, Course.id == QaLog.course_id)
            .where(*filters)
            .order_by(QaLog.created_at.desc(), QaLog.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    ).all()

    row_cited: list[list[str]] = []
    all_cited_ids: list[str] = []
    seen_cited: set[str] = set()
    for log, _course_name in rows:
        raw_chunks = (
            [c for c in log.top_chunks if isinstance(c, str)]
            if isinstance(log.top_chunks, list)
            else []
        )
        cited = pipeline.extract_citations(log.answer or "", set(raw_chunks))
        row_cited.append(cited)
        for cid in cited:
            if cid not in seen_cited:
                seen_cited.add(cid)
                all_cited_ids.append(cid)

    citation_map = await _load_citation_map(db, all_cited_ids, user.id)
    items = [
        {
            "id": log.id,
            "course_id": log.course_id,
            "course_name": course_name,
            "search_scope": log.search_scope,
            "question": log.question,
            "answer": log.answer,
            "top_chunks": log.top_chunks if isinstance(log.top_chunks, list) else [],
            "citations": [citation_map[cid] for cid in cited if cid in citation_map],
            "model_provider": log.model_provider,
            "token_usage": log.token_usage,
            "latency_ms": log.latency_ms,
            "created_at": log.created_at,
        }
        for (log, course_name), cited in zip(rows, row_cited, strict=True)
    ]
    return {"total": total, "page": page, "size": size, "items": items}
