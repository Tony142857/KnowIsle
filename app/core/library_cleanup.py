"""个人知识库删除清理（资料 / 课程 / 学期 / 清空）与管理员公共课程删除。

数据级权限：仅本人可删除（越权统一 404，不暴露存在性）。

- 删除资料：
  - 投稿处于审核中（pending/co_reviewing）时禁止删除（409）；
  - 已上架公共库的资料：把 Resource.document_id 指向终审派生的 public 副本后，
    继续删除个人库原件（公共库副本与上架资源保留）；
  - 已驳回投稿：级联删除驳回资源、审核任务与意见、资源评分/收藏/投票；
  - 同步清理 chunks、不再被任何资料占用的空章节、Chroma 向量、
    未被其他文档引用的 S3 对象，并失效 BM25 缓存。
- 删除课程：对课程内全部资料执行上述清理，再删除章节、课程问答记录、课程关注与课程本身。
- 删除学期：仅解除课程分组（semester_id=NULL），课程本身保留。
- 管理员删除公共课程（delete_public_course）：删除课程、章节、公共文档/资源/向量索引；
  保留社区帖子并解除课程/章节关联，保留 AI 问答历史并解除课程关联，不追回已发放贡献分。
"""

import logging

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.retrieval.coarse import COLLECTION_SUMMARIES
from app.core.retrieval.fine import invalidate_bm25
from app.storage import object_store
from app.storage.models import (
    Chapter,
    Chunk,
    Course,
    Document,
    Favorite,
    Follow,
    Post,
    QaLog,
    Resource,
    ResourceRating,
    ReviewRecord,
    ReviewTask,
    Semester,
    User,
    Vote,
)
from app.storage.vector_store import COLLECTION_PERSONAL, COLLECTION_PUBLIC, get_vector_store

logger = logging.getLogger(__name__)


async def _find_public_copy(db: AsyncSession, doc: Document) -> Document | None:
    """终审派生 public 副本（storage_key 复用原件，凭此定位）。"""
    return (
        await db.execute(
            select(Document).where(
                Document.scope == "public", Document.storage_key == doc.storage_key
            )
        )
    ).scalars().first()


async def _release_resources(
    db: AsyncSession,
    docs_by_id: dict[int, Document],
    resources: list[Resource],
    *,
    withdraw_pending: bool = False,
) -> tuple[list[int], list[int]]:
    """处理待删除资料关联的公共库投稿，返回 (待删除的未上架资源 ids, 已改指公共副本的资源 ids)。

    withdraw_pending=False：审核中的投稿直接 409 阻止删除；
    withdraw_pending=True（清空个人知识库）：撤回审核中的投稿并随资料一并清理。
    """
    rejected: list[int] = []
    detached: list[int] = []
    for resource in resources:
        doc = docs_by_id.get(resource.document_id)
        file_label = doc.file_name if doc is not None else resource.title
        if resource.review_status in ("pending", "co_reviewing") and not withdraw_pending:
            raise HTTPException(
                status_code=409,
                detail=f"资料「{file_label}」正在公共库投稿审核中，暂不能删除",
            )
        if resource.review_status == "approved":
            if doc is None:
                raise HTTPException(status_code=409, detail="已上架资料缺少个人库原件，暂不能删除")
            public_doc = await _find_public_copy(db, doc)
            if public_doc is None:
                raise HTTPException(
                    status_code=409,
                    detail=f"资料「{file_label}」已上架公共库但缺少公共副本，暂不能删除",
                )
            # 预览产物可能是在上架之后才生成在个人原件上的，删除前移交给公共副本
            if doc.preview_key and not public_doc.preview_key:
                public_doc.preview_key = doc.preview_key
            resource.document_id = public_doc.id
            detached.append(resource.id)
        else:  # rejected / 撤回审核中的投稿
            rejected.append(resource.id)
    if detached or rejected:
        await db.flush()
    return rejected, detached


async def _delete_resource_rows(db: AsyncSession, resource_ids: list[int]) -> None:
    """删除资源行及其审核记录、任务、评分、收藏与投票（满足外键顺序）。"""
    if not resource_ids:
        return
    task_ids = list(
        (
            await db.execute(select(ReviewTask.id).where(ReviewTask.resource_id.in_(resource_ids)))
        ).scalars().all()
    )
    if task_ids:
        await db.execute(delete(ReviewRecord).where(ReviewRecord.task_id.in_(task_ids)))
        await db.execute(delete(ReviewTask).where(ReviewTask.id.in_(task_ids)))
    await db.execute(delete(ResourceRating).where(ResourceRating.resource_id.in_(resource_ids)))
    await db.execute(
        delete(Favorite).where(
            Favorite.target_type == "resource", Favorite.target_id.in_(resource_ids)
        )
    )
    await db.execute(
        delete(Vote).where(Vote.target_type == "resource", Vote.target_id.in_(resource_ids))
    )
    await db.execute(delete(Resource).where(Resource.id.in_(resource_ids)))


async def _chunk_rows(db: AsyncSession, doc_ids: list[int]) -> list:
    if not doc_ids:
        return []
    return (
        await db.execute(
            select(Chunk.chunk_id, Chunk.embedding_id, Chunk.chapter_id).where(
                Chunk.document_id.in_(doc_ids)
            )
        )
    ).all()


async def _shared_keys(db: AsyncSession, docs: list[Document]) -> tuple[set[str], set[str]]:
    """返回仍被其他文档引用的 storage_key / preview_key（公共副本、克隆副本共享对象）。"""
    doc_ids = [doc.id for doc in docs]
    if not doc_ids:
        return set(), set()
    storage_keys = {doc.storage_key for doc in docs if doc.storage_key}
    shared_storage: set[str] = set()
    if storage_keys:
        shared_storage = set(
            (
                await db.execute(
                    select(Document.storage_key).where(
                        Document.storage_key.in_(storage_keys),
                        Document.id.notin_(doc_ids),
                    )
                )
            ).scalars().all()
        )
    preview_keys = {doc.preview_key for doc in docs if doc.preview_key}
    shared_preview: set[str] = set()
    if preview_keys:
        shared_preview = set(
            (
                await db.execute(
                    select(Document.preview_key).where(
                        Document.preview_key.in_(preview_keys),
                        Document.id.notin_(doc_ids),
                    )
                )
            ).scalars().all()
        )
    return shared_storage, shared_preview


async def _prune_empty_chapters(
    db: AsyncSession, course_id: int, seed_ids: set[int]
) -> tuple[list[int], list[str]]:
    """清理受影响章节中已无 chunks 且无子章节的空章节（向上回溯父章节）。"""
    if not seed_ids:
        return [], []
    chapters = (
        await db.execute(select(Chapter).where(Chapter.course_id == course_id))
    ).scalars().all()
    by_id = {chapter.id: chapter for chapter in chapters}
    if not by_id:
        return [], []
    used = set(
        (
            await db.execute(
                select(Chunk.chapter_id)
                .where(Chunk.course_id == course_id, Chunk.chapter_id.is_not(None))
                .distinct()
            )
        ).scalars().all()
    )
    candidates = set(seed_ids) & set(by_id)
    stack = list(candidates)
    while stack:
        chapter = by_id.get(stack.pop())
        if chapter is None:
            continue
        parent_id = chapter.parent_id
        if parent_id in by_id and parent_id not in candidates:
            candidates.add(parent_id)
            stack.append(parent_id)
    children: dict[int | None, list[int]] = {}
    for chapter in by_id.values():
        children.setdefault(chapter.parent_id, []).append(chapter.id)
    removed: list[int] = []
    summary_ids: list[str] = []
    while True:
        removable = [
            cid
            for cid in candidates
            if cid in by_id
            and cid not in used
            and all(child not in by_id for child in children.get(cid, []))
        ]
        if not removable:
            break
        for cid in removable:
            chapter = by_id.pop(cid)
            candidates.discard(cid)
            if chapter.summary_vector_id:
                summary_ids.append(chapter.summary_vector_id)
            removed.append(cid)
    if removed:
        await db.execute(update(Chapter).where(Chapter.id.in_(removed)).values(parent_id=None))
        await db.execute(delete(Chapter).where(Chapter.id.in_(removed)))
    return removed, summary_ids


async def _cleanup_index_and_storage(
    *,
    chunk_ids: list[str],
    summary_ids: list[str],
    object_keys: list[str],
    course_ids: list[int],
    owner_id: int | None,
    scope: str = "personal",
) -> None:
    """提交后的外部清理：向量库、对象存储与 BM25 缓存失效；失败只记日志不阻断删除结果。"""
    if chunk_ids or summary_ids:
        try:
            store = get_vector_store()
            if chunk_ids:
                collection_name = COLLECTION_PERSONAL if scope == "personal" else COLLECTION_PUBLIC
                collection = await store.get_or_create_collection(collection_name)
                await store.delete(collection, chunk_ids)
            if summary_ids:
                collection = await store.get_or_create_collection(COLLECTION_SUMMARIES)
                await store.delete(collection, summary_ids)
        except Exception:
            logger.warning("删除资料后清理向量失败（不影响已完成的数据库删除）", exc_info=True)
    for key in object_keys:
        try:
            await object_store.delete_object(key)
        except Exception:
            logger.warning("删除资料后清理对象存储失败 key=%s", key, exc_info=True)
    for course_id in course_ids:
        try:
            await invalidate_bm25(course_id, scope, owner_id)
        except Exception:
            logger.warning("删除资料后失效 BM25 缓存失败 course_id=%s", course_id, exc_info=True)


def _vector_ids(chunk_rows: list) -> list[str]:
    return [row[1] or row[0] for row in chunk_rows]


async def delete_personal_document(
    db: AsyncSession, user: User, document_id: int
) -> dict:
    """删除本人个人库资料，返回删除摘要。"""
    doc = await db.get(Document, document_id)
    if doc is None or doc.scope != "personal" or doc.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Not Found")
    resources = list(
        (
            await db.execute(select(Resource).where(Resource.document_id == doc.id))
        ).scalars().all()
    )
    rejected, detached = await _release_resources(db, {doc.id: doc}, resources)
    chunk_rows = await _chunk_rows(db, [doc.id])
    shared_storage, shared_preview = await _shared_keys(db, [doc])
    affected_chapters = {row[2] for row in chunk_rows if row[2] is not None}
    await _delete_resource_rows(db, rejected)
    if chunk_rows:
        await db.execute(delete(Chunk).where(Chunk.document_id == doc.id))
    removed_chapters, summary_ids = await _prune_empty_chapters(
        db, doc.course_id, affected_chapters
    )
    await db.execute(delete(Document).where(Document.id == doc.id))
    await db.commit()

    object_keys = []
    if doc.storage_key and doc.storage_key not in shared_storage:
        object_keys.append(doc.storage_key)
    if doc.preview_key and doc.preview_key not in shared_preview:
        object_keys.append(doc.preview_key)
    await _cleanup_index_and_storage(
        chunk_ids=_vector_ids(chunk_rows),
        summary_ids=summary_ids,
        object_keys=object_keys,
        course_ids=[doc.course_id],
        owner_id=doc.owner_id,
    )
    return {
        "deleted": True,
        "document_id": document_id,
        "chunks": len(chunk_rows),
        "detached_public_resources": detached,
        "removed_rejected_submissions": len(rejected),
        "removed_chapters": len(removed_chapters),
    }


async def delete_personal_course(
    db: AsyncSession, user: User, course_id: int
) -> dict:
    """删除本人个人库课程（级联资料、章节、问答记录与关注），返回删除摘要。"""
    course = await db.get(Course, course_id)
    if course is None or course.scope != "personal" or course.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Not Found")
    documents = list(
        (
            await db.execute(select(Document).where(Document.course_id == course.id))
        ).scalars().all()
    )
    doc_ids = [doc.id for doc in documents]
    resources: list[Resource] = []
    if doc_ids:
        resources = list(
            (
                await db.execute(select(Resource).where(Resource.document_id.in_(doc_ids)))
            ).scalars().all()
        )
    rejected, detached = await _release_resources(
        db, {doc.id: doc for doc in documents}, resources
    )
    chunk_rows = await _chunk_rows(db, doc_ids)
    shared_storage, shared_preview = await _shared_keys(db, documents)
    chapters = list(
        (
            await db.execute(select(Chapter).where(Chapter.course_id == course.id))
        ).scalars().all()
    )
    summary_ids = [chapter.summary_vector_id for chapter in chapters if chapter.summary_vector_id]

    await _delete_resource_rows(db, rejected)
    if doc_ids:
        await db.execute(delete(Chunk).where(Chunk.document_id.in_(doc_ids)))
        await db.execute(delete(Document).where(Document.id.in_(doc_ids)))
    if chapters:
        await db.execute(
            update(Chapter).where(Chapter.course_id == course.id).values(parent_id=None)
        )
        await db.execute(delete(Chapter).where(Chapter.course_id == course.id))
    await db.execute(delete(QaLog).where(QaLog.course_id == course.id))
    await db.execute(
        delete(Follow).where(Follow.target_type == "course", Follow.target_id == course.id)
    )
    await db.execute(delete(Course).where(Course.id == course.id))
    await db.commit()

    object_keys: list[str] = []
    for doc in documents:
        if doc.storage_key and doc.storage_key not in shared_storage:
            object_keys.append(doc.storage_key)
        if doc.preview_key and doc.preview_key not in shared_preview:
            object_keys.append(doc.preview_key)
    await _cleanup_index_and_storage(
        chunk_ids=_vector_ids(chunk_rows),
        summary_ids=summary_ids,
        object_keys=object_keys,
        course_ids=[course.id],
        owner_id=course.owner_id or user.id,
    )
    return {
        "deleted": True,
        "course_id": course_id,
        "documents": len(documents),
        "chapters": len(chapters),
        "chunks": len(chunk_rows),
        "detached_public_resources": detached,
        "removed_rejected_submissions": len(rejected),
    }


async def delete_personal_semester(
    db: AsyncSession, user: User, semester_id: int
) -> dict:
    """删除本人学期：课程解除分组（保留课程），返回删除摘要。"""
    semester = await db.get(Semester, semester_id)
    if semester is None or semester.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Not Found")
    result = await db.execute(
        update(Course)
        .where(
            Course.semester_id == semester.id,
            Course.scope == "personal",
            Course.owner_id == user.id,
        )
        .values(semester_id=None)
    )
    moved = result.rowcount if result.rowcount is not None else 0
    await db.execute(delete(Semester).where(Semester.id == semester.id))
    await db.commit()
    return {"deleted": True, "semester_id": semester_id, "moved_courses": moved}


async def delete_all_personal_library(db: AsyncSession, user: User) -> dict:
    """清空当前用户的整个个人知识库：全部学期、课程、资料、章节、切块、向量与个人问答记录。

    仅限个人知识库：公共课程、公共库资源与其他用户的数据不受影响。
    已上架公共库的资料保留公共副本（Resource 改指 public 文档）；审核中的投稿会被撤回。
    """
    courses = list(
        (
            await db.execute(
                select(Course).where(Course.scope == "personal", Course.owner_id == user.id)
            )
        ).scalars().all()
    )
    semesters = list(
        (
            await db.execute(select(Semester).where(Semester.owner_id == user.id))
        ).scalars().all()
    )
    course_ids = [course.id for course in courses]
    documents: list[Document] = []
    if course_ids:
        documents = list(
            (
                await db.execute(select(Document).where(Document.course_id.in_(course_ids)))
            ).scalars().all()
        )
    doc_ids = [doc.id for doc in documents]
    resources: list[Resource] = []
    if doc_ids:
        resources = list(
            (
                await db.execute(select(Resource).where(Resource.document_id.in_(doc_ids)))
            ).scalars().all()
        )
    rejected, detached = await _release_resources(
        db, {doc.id: doc for doc in documents}, resources, withdraw_pending=True
    )
    chunk_rows = await _chunk_rows(db, doc_ids)
    shared_storage, shared_preview = await _shared_keys(db, documents)
    chapters: list[Chapter] = []
    if course_ids:
        chapters = list(
            (
                await db.execute(select(Chapter).where(Chapter.course_id.in_(course_ids)))
            ).scalars().all()
        )
    chapter_ids = [chapter.id for chapter in chapters]
    summary_ids = [chapter.summary_vector_id for chapter in chapters if chapter.summary_vector_id]

    await _delete_resource_rows(db, rejected)
    if doc_ids:
        await db.execute(delete(Chunk).where(Chunk.document_id.in_(doc_ids)))
        await db.execute(delete(Document).where(Document.id.in_(doc_ids)))
    if chapter_ids:
        await db.execute(
            update(Chapter).where(Chapter.id.in_(chapter_ids)).values(parent_id=None)
        )
        await db.execute(delete(Chapter).where(Chapter.id.in_(chapter_ids)))
    if course_ids:
        await db.execute(delete(QaLog).where(QaLog.course_id.in_(course_ids)))
        await db.execute(
            delete(Follow).where(
                Follow.target_type == "course", Follow.target_id.in_(course_ids)
            )
        )
        await db.execute(delete(Course).where(Course.id.in_(course_ids)))
    if semesters:
        await db.execute(
            delete(Semester).where(Semester.id.in_([semester.id for semester in semesters]))
        )
    await db.commit()

    object_keys: list[str] = []
    for doc in documents:
        if doc.storage_key and doc.storage_key not in shared_storage:
            object_keys.append(doc.storage_key)
        if doc.preview_key and doc.preview_key not in shared_preview:
            object_keys.append(doc.preview_key)
    await _cleanup_index_and_storage(
        chunk_ids=_vector_ids(chunk_rows),
        summary_ids=summary_ids,
        object_keys=object_keys,
        course_ids=course_ids,
        owner_id=user.id,
    )
    return {
        "deleted": True,
        "courses": len(courses),
        "semesters": len(semesters),
        "documents": len(documents),
        "chapters": len(chapters),
        "chunks": len(chunk_rows),
        "detached_public_resources": detached,
        "removed_submissions": len(rejected),
    }


async def delete_public_course(db: AsyncSession, course_id: int) -> dict:
    """管理员彻底删除公共课程（保留社区内容）。

    - 删除：课程、章节、公共文档、切块、向量/摘要索引、课程下全部资源与审核任务/意见、课程关注；
    - 保留并解除关联：课程下帖子（course_id/chapter_id 置空）、AI 问答日志（course_id 置空）；
    - 不追回已发放贡献分，不影响任何用户的个人知识库，也不删除被个人库/克隆共享的 S3 对象。
    """
    course = await db.get(Course, course_id)
    if course is None or course.scope != "public":
        raise HTTPException(status_code=404, detail="Not Found")
    documents = list(
        (
            await db.execute(select(Document).where(Document.course_id == course.id))
        ).scalars().all()
    )
    resources = list(
        (
            await db.execute(select(Resource).where(Resource.course_id == course.id))
        ).scalars().all()
    )
    chapters = list(
        (
            await db.execute(select(Chapter).where(Chapter.course_id == course.id))
        ).scalars().all()
    )
    chunk_rows = (
        await db.execute(
            select(Chunk.chunk_id, Chunk.embedding_id, Chunk.chapter_id).where(
                Chunk.course_id == course.id
            )
        )
    ).all()
    shared_storage, shared_preview = await _shared_keys(db, documents)
    chapter_ids = [chapter.id for chapter in chapters]
    summary_ids = [chapter.summary_vector_id for chapter in chapters if chapter.summary_vector_id]
    resource_ids = [resource.id for resource in resources]

    # 社区帖子保留：仅解除与本课程的关联（含章节关联）；AI 问答历史同样保留并解除课程关联。
    posts_detached = (
        await db.execute(
            update(Post)
            .where(Post.course_id == course.id)
            .values(course_id=None, chapter_id=None)
        )
    ).rowcount or 0
    if chapter_ids:
        await db.execute(
            update(Post).where(Post.chapter_id.in_(chapter_ids)).values(chapter_id=None)
        )
    qa_logs_detached = (
        await db.execute(
            update(QaLog).where(QaLog.course_id == course.id).values(course_id=None)
        )
    ).rowcount or 0

    await _delete_resource_rows(db, resource_ids)
    if chunk_rows:
        await db.execute(delete(Chunk).where(Chunk.course_id == course.id))
    await db.execute(delete(Document).where(Document.course_id == course.id))
    if chapter_ids:
        await db.execute(
            update(Chapter).where(Chapter.id.in_(chapter_ids)).values(parent_id=None)
        )
        await db.execute(delete(Chapter).where(Chapter.id.in_(chapter_ids)))
    follows_removed = (
        await db.execute(
            delete(Follow).where(
                Follow.target_type == "course", Follow.target_id == course.id
            )
        )
    ).rowcount or 0
    await db.execute(delete(Course).where(Course.id == course.id))
    await db.commit()

    object_keys: list[str] = []
    for doc in documents:
        if doc.storage_key and doc.storage_key not in shared_storage:
            object_keys.append(doc.storage_key)
        if doc.preview_key and doc.preview_key not in shared_preview:
            object_keys.append(doc.preview_key)
    await _cleanup_index_and_storage(
        chunk_ids=_vector_ids(chunk_rows),
        summary_ids=summary_ids,
        object_keys=object_keys,
        course_ids=[course.id],
        owner_id=None,
        scope="public",
    )
    return {
        "deleted": True,
        "course_id": course.id,
        "course_name": course.name,
        "documents": len(documents),
        "chapters": len(chapters),
        "chunks": len(chunk_rows),
        "resources": len(resources),
        "posts_detached": posts_detached,
        "qa_logs_detached": qa_logs_detached,
        "follows_removed": follows_removed,
    }
