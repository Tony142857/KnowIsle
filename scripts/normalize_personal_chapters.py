"""按当前规则重建个人知识库章节（用于历史数据章节过多 / PPT 一页一章）。

默认仅挑出章节数超过上限的个人课程；也可用 --course-id 指定课程。
用法：
  docker compose -f deploy/docker-compose.yml exec app \
    python scripts/normalize_personal_chapters.py --yes
  docker compose -f deploy/docker-compose.yml exec app \
    python scripts/normalize_personal_chapters.py --course-id 4 --yes
"""

import argparse
import asyncio
import logging

from sqlalchemy import delete, func, select, update

from app.core.retrieval.coarse import COLLECTION_SUMMARIES
from app.core.retrieval.fine import invalidate_bm25
from app.core.structure.tree_builder import MAX_CHAPTERS_PER_COURSE
from app.storage.db import SessionLocal
from app.storage.models import Chapter, Chunk, Course, Document
from app.storage.vector_store import COLLECTION_PERSONAL, get_vector_store
from app.workers.pool import get_arq_pool

logger = logging.getLogger(__name__)


async def _target_courses(course_ids: list[int] | None) -> list[dict]:
    async with SessionLocal() as db:
        statement = select(Course).where(Course.scope == "personal")
        if course_ids:
            statement = statement.where(Course.id.in_(course_ids))
        courses = (await db.execute(statement.order_by(Course.id))).scalars().all()
        targets = []
        for course in courses:
            chapter_count = (
                await db.execute(
                    select(func.count())
                    .select_from(Chapter)
                    .where(Chapter.course_id == course.id)
                )
            ).scalar_one()
            if course_ids or chapter_count > MAX_CHAPTERS_PER_COURSE:
                targets.append(
                    {"id": course.id, "name": course.name, "owner_id": course.owner_id,
                     "chapters": chapter_count}
                )
        return targets


async def normalize_course(course_id: int) -> dict:
    async with SessionLocal() as db:
        course = await db.get(Course, course_id)
        if course is None or course.scope != "personal":
            raise SystemExit(f"课程 {course_id} 不存在或不是个人库课程")
        documents = list(
            (await db.execute(select(Document).where(Document.course_id == course.id))).scalars().all()
        )
        chapters = list(
            (await db.execute(select(Chapter).where(Chapter.course_id == course.id))).scalars().all()
        )
        chunk_rows = (
            await db.execute(
                select(Chunk.chunk_id, Chunk.embedding_id).where(Chunk.course_id == course.id)
            )
        ).all()
        chunk_ids = [embedding_id or chunk_id for chunk_id, embedding_id in chunk_rows]
        summary_ids = [
            chapter.summary_vector_id for chapter in chapters if chapter.summary_vector_id
        ]
        if chunk_rows:
            await db.execute(delete(Chunk).where(Chunk.course_id == course.id))
        if chapters:
            await db.execute(
                update(Chapter).where(Chapter.course_id == course.id).values(parent_id=None)
            )
            await db.execute(delete(Chapter).where(Chapter.course_id == course.id))
        for doc in documents:
            doc.status = "parsing"
            doc.parse_error = None
        await db.commit()

        if chunk_ids or summary_ids:
            try:
                store = get_vector_store()
                if chunk_ids:
                    collection = await store.get_or_create_collection(COLLECTION_PERSONAL)
                    await store.delete(collection, chunk_ids)
                if summary_ids:
                    collection = await store.get_or_create_collection(COLLECTION_SUMMARIES)
                    await store.delete(collection, summary_ids)
            except Exception:
                logger.warning("清理旧向量失败，继续重建（旧向量可能残留）", exc_info=True)
                print(f"警告：课程 {course_id} 旧向量清理失败，继续重建")
        await invalidate_bm25(course.id, "personal", course.owner_id)
        pool = await get_arq_pool()
        for doc in documents:
            await pool.enqueue_job("parse_document", doc.id)
        return {
            "course_id": course.id,
            "name": course.name,
            "documents": len(documents),
            "chapters_removed": len(chapters),
            "chunks_removed": len(chunk_rows),
        }


async def run(course_ids: list[int] | None, yes: bool) -> None:
    targets = await _target_courses(course_ids)
    if not targets:
        print("没有需要整理的个人课程")
        return
    print("待整理课程：")
    for item in targets:
        print(
            f"  #{item['id']} {item['name']}（当前章节 {item['chapters']} 个，"
            f"上限 {MAX_CHAPTERS_PER_COURSE} 个）"
        )
    if not yes:
        print("未指定 --yes，仅检查不执行")
        return
    for item in targets:
        result = await normalize_course(item["id"])
        print(
            f"课程 #{result['course_id']} {result['name']} 已重建："
            f"删除章节 {result['chapters_removed']}，旧切块 {result['chunks_removed']}，"
            f"已重新入队解析 {result['documents']} 份资料"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="按当前规则重建个人知识库章节")
    parser.add_argument("--course-id", type=int, action="append", help="指定个人课程 ID，可重复")
    parser.add_argument("--yes", action="store_true", help="确认执行重建")
    args = parser.parse_args()
    asyncio.run(run(args.course_id, args.yes))


if __name__ == "__main__":
    main()
