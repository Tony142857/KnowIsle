"""管理后台接口（§12.1）：空间管理（v0.2 子集 + v0.6 课程总览）、三级审核终审（v0.4）、
改派/直审（v0.5）、用户治理与平台配置（v0.6）、经验帖精华标记（v0.7）、审计日志（§3.2）。

所有管理操作写 audit_logs，可追溯、可回滚。
v0.8：举报处理流转与运营看板（GET /dashboard）。
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.search import escape_like
from app.community.experience import SCORE_POST_FEATURED, validate_feature_target
from app.core.library_cleanup import delete_public_course
from app.core.platform_config import config_specs, set_config
from app.identity.growth import apply_credit_change, grant_score
from app.identity.rbac import require_admin, require_builder
from app.moderation.assign import assign_reviewers
from app.moderation.workflow import direct_verdict, final_verdict
from app.storage.cache import get_redis
from app.storage.db import get_db
from app.storage.models import (
    AuditLog,
    Comment,
    Course,
    CreditLog,
    Document,
    Major,
    Notification,
    PlatformConfig,
    Post,
    QaLog,
    Report,
    Resource,
    ReviewRecord,
    ReviewTask,
    ScoreLog,
    User,
)
from app.workers.pool import get_arq_pool
from app.workers.review_timeout_worker import CO_REVIEW_NEEDED, merge_assignees

router = APIRouter(prefix="/admin", tags=["admin"])
logger = logging.getLogger(__name__)


async def _audit(db: AsyncSession, admin_id: int, action: str, detail: dict) -> None:
    db.add(AuditLog(admin_id=admin_id, action=action, detail=detail))


# ---------------------------------------------------------------------------
# 空间管理：专业名单导入（§4.1 / 模块 B6）
# ---------------------------------------------------------------------------


class MajorItem(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    code: str | None = Field(default=None, max_length=32)


class ImportMajorsRequest(BaseModel):
    items: list[MajorItem] = Field(min_length=1)


@router.post("/majors", status_code=201)
async def import_majors(
    payload: ImportMajorsRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """批量导入专业名单（幂等：按 name 去重，已存在的跳过）。"""
    existing = set(
        (await db.execute(select(Major.name))).scalars().all()
    )
    created = []
    for item in payload.items:
        if item.name in existing:
            continue
        major = Major(name=item.name, code=item.code)
        db.add(major)
        existing.add(item.name)
        created.append(item.name)
    await _audit(db, admin.id, "import_majors",
                 {"created": len(created), "skipped": len(payload.items) - len(created)})
    await db.commit()
    return {"created": len(created), "skipped": len(payload.items) - len(created),
            "names": created}


@router.get("/majors")
async def list_admin_majors(
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """管理后台专业总览：含课程空间/用户/帖子引用计数，删除前可判断影响。"""
    majors = (await db.execute(select(Major).order_by(Major.id))).scalars().all()
    ids = [major.id for major in majors]
    course_counts: dict[int, int] = {}
    user_counts: dict[int, int] = {}
    post_counts: dict[int, int] = {}
    if ids:
        course_counts = dict(
            (
                await db.execute(
                    select(Course.major_id, func.count())
                    .where(Course.major_id.in_(ids))
                    .group_by(Course.major_id)
                )
            ).all()
        )
        user_counts = dict(
            (
                await db.execute(
                    select(User.major_id, func.count())
                    .where(User.major_id.in_(ids))
                    .group_by(User.major_id)
                )
            ).all()
        )
        post_counts = dict(
            (
                await db.execute(
                    select(Post.major_id, func.count())
                    .where(Post.major_id.in_(ids))
                    .group_by(Post.major_id)
                )
            ).all()
        )
    return {
        "total": len(majors),
        "items": [
            {
                "id": major.id,
                "name": major.name,
                "code": major.code,
                "course_count": course_counts.get(major.id, 0),
                "user_count": user_counts.get(major.id, 0),
                "post_count": post_counts.get(major.id, 0),
            }
            for major in majors
        ],
    }


@router.delete("/majors/{major_id}")
async def delete_major(
    major_id: int,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """删除专业：有课程空间时拒绝；用户专业与帖子专业标记置空后保留内容，并写审计。"""
    major = await db.get(Major, major_id)
    if major is None:
        raise HTTPException(status_code=404, detail="Not Found")
    course_count = (
        await db.execute(
            select(func.count()).select_from(Course).where(Course.major_id == major.id)
        )
    ).scalar_one()
    if course_count:
        raise HTTPException(
            status_code=409,
            detail=f"该专业下还有 {course_count} 个课程空间，请先在「公共课程空间」删除课程后再删除专业",
        )
    user_count = (
        await db.execute(
            select(func.count()).select_from(User).where(User.major_id == major.id)
        )
    ).scalar_one()
    post_count = (
        await db.execute(
            select(func.count()).select_from(Post).where(Post.major_id == major.id)
        )
    ).scalar_one()
    await db.execute(update(User).where(User.major_id == major.id).values(major_id=None))
    await db.execute(update(Post).where(Post.major_id == major.id).values(major_id=None))
    await db.execute(delete(Major).where(Major.id == major.id))
    await _audit(
        db,
        admin.id,
        "major_delete",
        {
            "major_id": major.id,
            "name": major.name,
            "code": major.code,
            "users_detached": user_count,
            "posts_detached": post_count,
        },
    )
    await db.commit()
    return {
        "deleted": True,
        "major_id": major_id,
        "name": major.name,
        "users_detached": user_count,
        "posts_detached": post_count,
    }


# ---------------------------------------------------------------------------
# 空间管理：课程审批 / 停用（§4.1：学生申请审批开通）
# ---------------------------------------------------------------------------


class UpdateCourseRequest(BaseModel):
    status: str = Field(pattern="^(active|disabled)$")
    description: str | None = Field(default=None, max_length=512)


@router.patch("/courses/{course_id}")
async def update_course(
    course_id: int,
    payload: UpdateCourseRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """课程空间审批（pending → active）或停用（→ disabled），全程审计留痕。"""
    course = await db.get(Course, course_id)
    if course is None or course.scope != "public":
        raise HTTPException(status_code=404, detail="Not Found")
    old_status = course.status
    course.status = payload.status
    if payload.description is not None:
        course.description = payload.description
    await _audit(db, admin.id, "course_status",
                 {"course_id": course_id, "from": old_status, "to": payload.status})
    await db.commit()
    return {"id": course.id, "name": course.name, "status": course.status}


@router.delete("/courses/{course_id}")
async def delete_course(
    course_id: int,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """管理员彻底删除公共课程（保留社区帖子/AI 历史并解除关联，审计留痕）。"""
    result = await delete_public_course(db, course_id)
    await _audit(db, admin.id, "course_delete", result)
    await db.commit()
    try:
        await get_redis().delete(f"rank:course:{course_id}")
    except Exception:
        logger.warning("删除公共课程后清理课程榜缓存失败 course_id=%s", course_id, exc_info=True)
    return result

# ---------------------------------------------------------------------------
# 三级审核：任务总览与管理员终审（模块 B2，§12.2）
# ---------------------------------------------------------------------------


@router.get("/review/tasks")
async def list_review_tasks(
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    stage: str | None = None,
):
    """审核任务总览：默认列出协审/终审中的全部任务 + 最近 20 条已完成；
    指定 stage 时只列该阶段全部任务。"""

    async def _query(stages: list[str], limit: int | None = None):
        stmt = (
            select(ReviewTask, Resource, Course.name, User.nickname)
            .join(Resource, Resource.id == ReviewTask.resource_id)
            .join(Course, Course.id == Resource.course_id)
            .join(User, User.id == Resource.uploader_id)
            .where(ReviewTask.stage.in_(stages))
            .order_by(ReviewTask.created_at.desc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        return (await db.execute(stmt)).all()

    if stage is not None:
        rows = await _query([stage])
    else:
        rows = await _query(["co_review", "final"]) + await _query(["done"], 20)
    task_ids = [task.id for task, *_ in rows]
    record_counts: dict[int, int] = {}
    if task_ids:
        record_counts = dict(
            (
                await db.execute(
                    select(ReviewRecord.task_id, func.count())
                    .where(ReviewRecord.task_id.in_(task_ids))
                    .group_by(ReviewRecord.task_id)
                )
            ).all()
        )
    return {
        "items": [
            {
                "task_id": task.id,
                "stage": task.stage,
                "precheck_result": task.precheck_result,
                "assignee_ids": task.assignee_ids,
                "created_at": task.created_at,
                "finished_at": task.finished_at,
                "record_count": record_counts.get(task.id, 0),
                "resource": {
                    "id": resource.id,
                    "title": resource.title,
                    "review_status": resource.review_status,
                    "course_id": resource.course_id,
                    "course_name": course_name,
                    "uploader": {"id": resource.uploader_id, "nickname": nickname},
                },
            }
            for task, resource, course_name, nickname in rows
        ]
    }


class FinalVerdictRequest(BaseModel):
    task_id: int
    verdict: Literal["approve", "reject"]
    comment: str | None = Field(default=None, max_length=512)


async def _approval_side_effects(
    db: AsyncSession, task: ReviewTask, new_doc_id: int | None
) -> dict[str, bool]:
    """审核提交后的非事务副作用；每个任务独立报告，失败不影响已上架事实。"""
    queued = {"preview": False, "chapter_summaries": False}
    resource = await db.get(Resource, task.resource_id)
    new_doc = await db.get(Document, new_doc_id) if new_doc_id is not None else None
    if new_doc is not None and new_doc.file_type in ("word", "ppt") and not new_doc.preview_key:
        try:
            pool = await get_arq_pool()
            await pool.enqueue_job("convert_preview", new_doc.id)
            queued["preview"] = True
        except Exception:
            logger.exception("终审预览入队失败 task_id=%s", task.id)
    try:
        pool = await get_arq_pool()
        await pool.enqueue_job("backfill_chapter_summaries", resource.course_id)
        queued["chapter_summaries"] = True
    except Exception:
        logger.exception("终审摘要入队失败 task_id=%s", task.id)
    return queued


@router.post("/review/final")
async def final_review(
    payload: FinalVerdictRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """管理员终审：行锁防重复派生/计分，commit 后的副作用可单独恢复。"""
    task = await db.get(
        ReviewTask, payload.task_id, with_for_update=True, populate_existing=True
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Not Found")
    try:
        score_granted, new_doc_id = await final_verdict(
            db, admin, task, payload.verdict, payload.comment
        )
    except ValueError as exc:
        if str(exc) == "comment_required":
            raise HTTPException(status_code=422, detail="驳回必须填写理由") from exc
        if str(exc) == "stage":
            raise HTTPException(
                status_code=422, detail="任务阶段已变化，请刷新后重试"
            ) from exc
        raise HTTPException(status_code=404, detail="Not Found") from exc
    await _audit(db, admin.id, "final_verdict",
                 {"task_id": task.id, "resource_id": task.resource_id,
                  "verdict": payload.verdict, "comment": payload.comment})
    await db.commit()
    queued = {"preview": False, "chapter_summaries": False}
    if payload.verdict == "approve":
        queued = await _approval_side_effects(db, task, new_doc_id)
    return {
        "resource_id": task.resource_id,
        "review_status": "approved" if payload.verdict == "approve" else "rejected",
        "score_granted": score_granted,
        "queued": queued,
        "side_effect_retry_url": f"/api/admin/review/{task.id}/retry-side-effects",
    }


class ReassignRequest(BaseModel):
    task_id: int
    reviewer_ids: list[int] | None = Field(default=None, min_length=1)


@router.post("/review/reassign")
async def reassign_reviewers(
    payload: ReassignRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """管理员改派协审员（v0.5）：指定协审员，或缺省时自动补足到 2 人。

    已提交协审意见者保留；改派后协审计时重置。无可用新协审员时，
    无论是否已有部分意见，都直送管理员终审兜底（保留已提交意见者），
    避免只剩 1 名已投票协审员时任务永久停留在协审阶段。
    """
    task = await db.get(
        ReviewTask, payload.task_id, with_for_update=True, populate_existing=True
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Not Found")
    if task.stage != "co_review":
        raise HTTPException(status_code=422, detail="任务不在协审阶段，无法改派")
    resource = await db.get(Resource, task.resource_id)
    old_ids = task.assignee_ids or []
    voted_ids = list(
        (
            await db.execute(
                select(ReviewRecord.reviewer_id).where(
                    ReviewRecord.task_id == task.id,
                    ReviewRecord.stage == "co_review",
                )
            )
        ).scalars().all()
    )
    keep = [uid for uid in old_ids if uid in set(voted_ids)]
    if payload.reviewer_ids is not None:
        candidates = (
            await db.execute(select(User).where(User.id.in_(payload.reviewer_ids)))
        ).scalars().all()
        by_id = {u.id: u for u in candidates}
        invalid = [
            rid
            for rid in payload.reviewer_ids
            if (u := by_id.get(rid)) is None
            or u.role != "reviewer"
            or u.status != "active"
            or rid == resource.uploader_id
        ]
        if invalid:
            raise HTTPException(status_code=422, detail=f"协审员不合格：{invalid}")
        conflict = [rid for rid in payload.reviewer_ids if rid in set(voted_ids)]
        if conflict:
            raise HTTPException(
                status_code=422, detail=f"协审员已提交意见，不可重复指派：{conflict}"
            )
        new_ids = list(dict.fromkeys(payload.reviewer_ids))
    else:
        needed = CO_REVIEW_NEEDED - len(keep)
        new_ids = (
            # 排除全部原指派者，避免自动改派落回同一人
            await assign_reviewers(db, resource, count=needed, exclude_ids=old_ids)
            if needed > 0
            else []
        )
    escalated = False
    if not new_ids:
        # 无可用新协审员：无论是否已有部分意见，都直送管理员终审兜底，
        # 避免只剩 1 名已投票协审员时任务永久停留在 co_review（v1.4 复核修正）。
        task.stage = "final"
        escalated = True
        new_assignee_ids = keep
        task.assignee_ids = keep
        admins = (
            await db.execute(
                select(User).where(User.role == "admin", User.status == "active")
            )
        ).scalars().all()
        for a in admins:
            db.add(
                Notification(
                    user_id=a.id,
                    type="review_escalate",
                    title=f"协审无人可指派，直送终审：{resource.title}",
                    body=(
                        "管理员改派时无新的协审员可指派，请管理员终审"
                        + ("（保留已提交意见者）" if keep else "")
                    ),
                    link="/admin/review",
                )
            )
    else:
        new_assignee_ids = merge_assignees(old_ids, voted_ids, new_ids)
        task.assignee_ids = new_assignee_ids
        task.created_at = datetime.now(UTC)  # 改派后重新计时
        for uid in new_ids:
            if uid in old_ids:
                continue
            db.add(
                Notification(
                    user_id=uid,
                    type="review_assign",
                    title=f"新协审任务：{resource.title}",
                    body="管理员改派协审",
                    link="/review",
                )
            )
    await _audit(db, admin.id, "review_reassign",
                 {"task_id": task.id, "old_assignees": old_ids,
                  "new_assignees": new_assignee_ids})
    await db.commit()
    return {"task_id": task.id, "assignee_ids": new_assignee_ids, "escalated": escalated}


class DirectVerdictRequest(BaseModel):
    task_id: int
    verdict: Literal["approve", "reject"]
    comment: str | None = Field(default=None, max_length=512)


@router.post("/review/direct")
async def direct_review(
    payload: DirectVerdictRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """管理员直审：与终审共用行锁、阶段复核和可恢复副作用。"""
    task = await db.get(
        ReviewTask, payload.task_id, with_for_update=True, populate_existing=True
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Not Found")
    from_stage = task.stage
    try:
        score_granted, new_doc_id = await direct_verdict(
            db, admin, task, payload.verdict, payload.comment
        )
    except ValueError as exc:
        if str(exc) == "comment_required":
            raise HTTPException(status_code=422, detail="驳回必须填写理由") from exc
        if str(exc) == "stage":
            raise HTTPException(
                status_code=422, detail="任务阶段已变化，请刷新后重试"
            ) from exc
        if str(exc) == "precheck":
            raise HTTPException(status_code=422, detail="预检未完成，无法直审") from exc
        if str(exc) == "done":
            raise HTTPException(status_code=422, detail="任务已完结") from exc
        raise HTTPException(status_code=404, detail="Not Found") from exc
    await _audit(db, admin.id, "review_direct_verdict",
                 {"task_id": task.id, "resource_id": task.resource_id,
                  "verdict": payload.verdict, "comment": payload.comment,
                  "from_stage": from_stage})
    await db.commit()
    queued = {"preview": False, "chapter_summaries": False}
    if payload.verdict == "approve":
        queued = await _approval_side_effects(db, task, new_doc_id)
    return {
        "resource_id": task.resource_id,
        "review_status": "approved" if payload.verdict == "approve" else "rejected",
        "score_granted": score_granted,
        "queued": queued,
        "side_effect_retry_url": f"/api/admin/review/{task.id}/retry-side-effects",
    }


@router.post("/review/{task_id}/retry-side-effects")
async def retry_review_side_effects(
    task_id: int,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """恢复已完结审核的预览/摘要任务，响应始终明确审核终态。"""
    task = await db.get(ReviewTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Not Found")
    resource = await db.get(Resource, task.resource_id)
    if task.stage != "done" or resource.review_status != "approved":
        return {
            "task_id": task.id,
            "review_status": resource.review_status,
            "queued": {"preview": False, "chapter_summaries": False},
        }
    src_doc = await db.get(Document, resource.document_id)
    public_doc = (
        await db.execute(
            select(Document).where(
                Document.scope == "public", Document.storage_key == src_doc.storage_key
            )
        )
    ).scalars().first()
    preview_doc = public_doc or src_doc
    queued = {"preview": False, "chapter_summaries": False}
    failed = False
    if preview_doc.file_type in ("word", "ppt") and not preview_doc.preview_key:
        try:
            pool = await get_arq_pool()
            await pool.enqueue_job("convert_preview", preview_doc.id)
            queued["preview"] = True
        except Exception:
            failed = True
            logger.exception("审核预览恢复入队失败 task_id=%s", task.id)
    try:
        pool = await get_arq_pool()
        await pool.enqueue_job("backfill_chapter_summaries", resource.course_id)
        queued["chapter_summaries"] = True
    except Exception:
        failed = True
        logger.exception("审核摘要恢复入队失败 task_id=%s", task.id)
    body = {"task_id": task.id, "review_status": "approved", "queued": queued}
    if failed:
        body["detail"] = "部分后续任务暂时无法入队，请继续重试"
        return JSONResponse(body, status_code=503)
    return body

# ---------------------------------------------------------------------------
# 用户治理（模块 B6，v0.6）：用户列表 / 角色任命 / 信用裁决
# ---------------------------------------------------------------------------


@router.get("/users")
async def list_users(
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: str | None = None,
    page: int = 1,
    size: int = 20,
):
    """用户列表（管理后台用户治理）：学号/昵称模糊搜索 + 分页。

    真实姓名（real_name）不下发——仅认证核验用，管理员后台亦不展示（§3.1 隐私）。
    """
    page = max(page, 1)
    size = min(max(size, 1), 100)
    base = select(User)
    if q:
        # 转义 ILIKE 通配符（\ % _），防用户注入通配符造成全表扫描（v0.9 安全审计）
        like = f"%{escape_like(q)}%"
        base = base.where(
            or_(
                User.student_no.ilike(like, escape="\\"),
                User.nickname.ilike(like, escape="\\"),
            )
        )
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        await db.execute(
            base.order_by(User.id).offset((page - 1) * size).limit(size)
        )
    ).scalars().all()
    major_ids = {u.major_id for u in rows if u.major_id is not None}
    majors: dict[int, str] = {}
    if major_ids:
        majors = {
            m.id: m.name
            for m in (
                await db.execute(select(Major).where(Major.id.in_(major_ids)))
            ).scalars().all()
        }
    return {
        "total": total,
        "items": [
            {
                "id": u.id,
                "student_no": u.student_no,
                "nickname": u.nickname,
                "role": u.role,
                "level": u.level,
                "score": u.score,
                "credit": u.credit,
                "status": u.status,
                "major_name": majors.get(u.major_id),
                "created_at": u.created_at,
            }
            for u in rows
        ],
    }


class UpdateRoleRequest(BaseModel):
    role: Literal["student", "reviewer", "builder", "admin"]


@router.put("/users/{user_id}/role")
async def update_user_role(
    user_id: int,
    payload: UpdateRoleRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """角色任命（§3.2 四角色）：审计留痕 + 通知本人；不能修改自己的角色（防自降权锁死）。"""
    target = await db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Not Found")
    if target.id == admin.id:
        raise HTTPException(status_code=422, detail="不能修改自己的角色")
    old_role = target.role
    if old_role == payload.role:
        return {"id": target.id, "role": target.role, "changed": False}
    target.role = payload.role
    db.add(
        Notification(
            user_id=target.id,
            type="role_change",
            title=f"你的角色已调整为 {payload.role}",
            body=f"原角色 {old_role}，由管理员调整",
            link="/me",
        )
    )
    await _audit(db, admin.id, "role_change",
                 {"user_id": user_id, "from": old_role, "to": payload.role})
    await db.commit()
    return {"id": target.id, "role": target.role, "changed": True}


class CreditAdjustRequest(BaseModel):
    delta: int = Field(ge=-100, le=100)  # 负扣分 / 正恢复；0 由端点拒绝
    reason: str = Field(min_length=1, max_length=200)
    ref_type: str | None = Field(default=None, max_length=32)
    ref_id: int | None = None


@router.post("/users/{user_id}/credit")
async def adjust_credit(
    user_id: int,
    payload: CreditAdjustRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """信用裁决（§3.3.3）：credit_logs 留痕（裁决人+理由）+ 限幅 0~100 + 通知本人。

    v0.8 起由 apply_credit_change 自动执行阶梯处罚（<80 门控限流 / <60 禁言 /
    <40 冻结），解除同理自动。
    """
    if payload.delta == 0:
        raise HTTPException(status_code=422, detail="delta 不能为 0")
    target = await db.get(
        User, user_id, with_for_update=True, populate_existing=True
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Not Found")
    new_credit = await apply_credit_change(
        db, target, admin.id, payload.delta, payload.reason,
        ref_type=payload.ref_type, ref_id=payload.ref_id,
    )
    await _audit(db, admin.id, "credit_penalty",
                 {"user_id": user_id, "delta": payload.delta,
                  "reason": payload.reason, "credit": new_credit})
    await db.commit()
    return {"id": target.id, "credit": new_credit, "delta": payload.delta}


@router.get("/users/{user_id}/credit-logs")
async def list_credit_logs(
    user_id: int,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """指定用户信用分明细（最近 50 条，含裁决人昵称）。"""
    target = await db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Not Found")
    rows = (
        await db.execute(
            select(CreditLog, User.nickname)
            .outerjoin(User, User.id == CreditLog.admin_id)
            .where(CreditLog.user_id == user_id)
            .order_by(CreditLog.created_at.desc())
            .limit(50)
        )
    ).all()
    return {
        "items": [
            {
                "delta": log.delta,
                "reason": log.reason,
                "ref_type": log.ref_type,
                "ref_id": log.ref_id,
                "admin_nickname": nickname,
                "created_at": log.created_at,
            }
            for log, nickname in rows
        ]
    }


# ---------------------------------------------------------------------------
# 空间管理（模块 B6，v0.6）：公共课程总览（创建/审批走既有 POST /api/courses
# 与 PATCH /admin/courses/{id}）
# ---------------------------------------------------------------------------


@router.get("/courses")
async def list_admin_courses(
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status: Literal["active", "pending", "disabled"] | None = None,
    major_id: int | None = None,
    page: int = 1,
    size: int = 50,
):
    """公共课程空间总览（管理后台空间管理页）：状态/专业过滤 + 分页。"""
    page = max(page, 1)
    size = min(max(size, 1), 100)
    filters = [Course.scope == "public"]
    if status is not None:
        filters.append(Course.status == status)
    if major_id is not None:
        filters.append(Course.major_id == major_id)
    base = (
        select(Course, Major.name)
        .outerjoin(Major, Major.id == Course.major_id)
        .where(*filters)
    )
    total = (
        await db.execute(
            select(func.count()).select_from(Course).where(*filters)
        )
    ).scalar_one()
    rows = (
        await db.execute(
            base.order_by(Course.id).offset((page - 1) * size).limit(size)
        )
    ).all()
    return {
        "total": total,
        "items": [
            {
                "id": c.id,
                "name": c.name,
                "status": c.status,
                "major_id": c.major_id,
                "major_name": major_name,
                "description": c.description,
                "created_at": c.created_at,
            }
            for c, major_name in rows
        ],
    }


# ---------------------------------------------------------------------------
# 平台配置（模块 B6，v0.6）：仅 CONFIG_SPECS 注册键可调，修改写审计
# ---------------------------------------------------------------------------


@router.get("/config")
async def list_platform_config(
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """平台配置总览：生效值（DB 覆盖优先）+ .env 默认值 + 最近修改人/时间。"""
    specs = config_specs()
    rows = {
        r.key: r
        for r in (await db.execute(select(PlatformConfig))).scalars().all()
    }
    updater_ids = {r.updated_by for r in rows.values() if r.updated_by is not None}
    updaters: dict[int, str] = {}
    if updater_ids:
        updaters = {
            u.id: u.nickname
            for u in (
                await db.execute(select(User).where(User.id.in_(updater_ids)))
            ).scalars().all()
        }
    return {
        "items": [
            {
                "key": spec.key,
                "value": int(rows[spec.key].value) if spec.key in rows else spec.default,
                "default": spec.default,
                "description": spec.description,
                "overridden": spec.key in rows,
                "min_value": spec.min_value,
                "max_value": spec.max_value,
                "updated_by": (
                    updaters.get(rows[spec.key].updated_by) if spec.key in rows else None
                ),
                "updated_at": rows[spec.key].updated_at if spec.key in rows else None,
            }
            for spec in specs.values()
        ]
    }


class ConfigUpdateRequest(BaseModel):
    value: int


@router.put("/config/{key}")
async def update_platform_config(
    key: str,
    payload: ConfigUpdateRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """调整平台配置：未知键 404，越界 422；修改写 audit_logs（config_change）。"""
    try:
        old_value, new_value = await set_config(db, key, payload.value, admin.id)
    except ValueError as exc:
        if str(exc) == "unknown_key":
            raise HTTPException(status_code=404, detail="Not Found") from exc
        raise HTTPException(status_code=422, detail=f"配置值非法：{exc}") from exc
    await _audit(db, admin.id, "config_change",
                 {"key": key, "from": old_value, "to": new_value})
    await db.commit()
    return {"key": key, "value": new_value, "previous": old_value}


# ---------------------------------------------------------------------------
# 内容治理：经验帖精华标记（模块 B3，v0.7）
# ---------------------------------------------------------------------------


class FeaturePostRequest(BaseModel):
    featured: bool = True


@router.post("/posts/{post_id}/feature")
async def feature_post(
    post_id: int,
    payload: FeaturePostRequest,
    operator: Annotated[User, Depends(require_builder)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """经验帖精华标记/取消（管理员或共建者，§4.3）。

    首次标记 featured：作者 +30（post_featured，每帖仅一次——以 score_logs 留痕判定，
    取消后再标记不重复发放）+ 通知作者 + 审计；重复标记幂等（score_granted=0）；
    取消精华只回退状态不动积分。
    """
    post = await db.get(Post, post_id, with_for_update=True)  # 行锁防并发重复发放 +30
    if post is None:
        raise HTTPException(status_code=404, detail="Not Found")
    error = validate_feature_target(post.board, post.author_id, operator.id)
    if error == "wrong_board":
        raise HTTPException(status_code=422, detail="仅经验长廊帖子可标记精华")
    if error == "self":
        raise HTTPException(status_code=422, detail="不可标记自己的帖子")

    score_granted = 0
    if payload.featured:
        if post.status != "featured":
            post.status = "featured"
            # 每帖仅发放一次：以 score_logs（post_featured + ref=本帖）留痕判定
            featured_before = (
                await db.execute(
                    select(func.count(ScoreLog.id)).where(
                        ScoreLog.user_id == post.author_id,
                        ScoreLog.reason == "post_featured",
                        ScoreLog.ref_type == "post",
                        ScoreLog.ref_id == post.id,
                    )
                )
            ).scalar_one()
            if not featured_before:
                await grant_score(
                    db, post.author_id, SCORE_POST_FEATURED, "post_featured", "post", post.id
                )
                score_granted = SCORE_POST_FEATURED
                db.add(
                    Notification(
                        user_id=post.author_id,
                        type="featured",
                        title=f"你的经验帖被评为精华：{post.title}",
                        link=f"/posts/{post.id}",
                    )
                )
            await _audit(db, operator.id, "post_feature",
                         {"post_id": post.id, "from": "normal", "to": "featured"})
    else:
        if post.status == "featured":
            post.status = "normal"
            await _audit(db, operator.id, "post_feature",
                         {"post_id": post.id, "from": "featured", "to": "normal"})
    await db.commit()
    return {"post_id": post.id, "featured": post.status == "featured",
            "score_granted": score_granted}

# ---------------------------------------------------------------------------
# 举报处理（§12.1，v0.8）：列表 / 流转（open→processing→resolved/dismissed）
# ---------------------------------------------------------------------------


@router.get("/reports")
async def list_reports(
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status: Literal["open", "processing", "resolved", "dismissed"] | None = None,
    page: int = 1,
    size: int = 20,
):
    """举报列表：状态过滤 + 分页，附举报人/处理人昵称与目标摘要
    （resource/post→标题，comment→内容截断，user→昵称；目标已删除则为 null）。"""
    page = max(page, 1)
    size = min(max(size, 1), 100)
    filters = []
    if status is not None:
        filters.append(Report.status == status)
    total = (
        await db.execute(select(func.count()).select_from(Report).where(*filters))
    ).scalar_one()
    rows = (
        await db.execute(
            select(Report, User.nickname)
            .join(User, User.id == Report.reporter_id)
            .where(*filters)
            .order_by(Report.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    ).all()

    # 目标摘要按类型批量查询（避免逐条 N+1）
    by_type: dict[str, set[int]] = {}
    for report, _ in rows:
        by_type.setdefault(report.target_type, set()).add(report.target_id)
    summaries: dict[tuple[str, int], str] = {}
    target_urls: dict[tuple[str, int], str] = {}
    if ids := by_type.get("resource"):
        summaries.update(
            {
                ("resource", rid): title
                for rid, title in (
                    await db.execute(
                        select(Resource.id, Resource.title).where(Resource.id.in_(ids))
                    )
                ).all()
            }
        )
        target_urls.update({("resource", rid): f"/resources/{rid}" for rid in ids})
    if ids := by_type.get("post"):
        summaries.update(
            {
                ("post", pid): title
                for pid, title in (
                    await db.execute(select(Post.id, Post.title).where(Post.id.in_(ids)))
                ).all()
            }
        )
        target_urls.update({("post", pid): f"/posts/{pid}" for pid in ids})
    if ids := by_type.get("comment"):
        comment_rows = (
            await db.execute(
                select(Comment.id, Comment.content, Comment.post_id).where(Comment.id.in_(ids))
            )
        ).all()
        summaries.update(
            {("comment", cid): (content or "")[:80] for cid, content, _ in comment_rows}
        )
        target_urls.update(
            {
                ("comment", cid): f"/posts/{post_id}#comment-{cid}"
                for cid, _, post_id in comment_rows
            }
        )
    if ids := by_type.get("user"):
        summaries.update(
            {
                ("user", uid): nickname
                for uid, nickname in (
                    await db.execute(select(User.id, User.nickname).where(User.id.in_(ids)))
                ).all()
            }
        )
        target_urls.update({("user", uid): f"/admin?tab=users&user_id={uid}" for uid in ids})

    handler_ids = {r.handler_id for r, _ in rows if r.handler_id is not None}
    handlers: dict[int, str] = {}
    if handler_ids:
        handlers = {
            u.id: u.nickname
            for u in (
                await db.execute(select(User).where(User.id.in_(handler_ids)))
            ).scalars().all()
        }
    return {
        "total": total,
        "items": [
            {
                "id": report.id,
                "reporter": {"id": report.reporter_id, "nickname": reporter_nickname},
                "target_type": report.target_type,
                "target_id": report.target_id,
                "target_summary": summaries.get((report.target_type, report.target_id)),
                "target_url": (
                    target_urls.get((report.target_type, report.target_id))
                    if (report.target_type, report.target_id) in summaries
                    else None
                ),
                "reason": report.reason,
                "status": report.status,
                "handler": (
                    {"id": report.handler_id, "nickname": handlers[report.handler_id]}
                    if report.handler_id is not None and report.handler_id in handlers
                    else None
                ),
                "created_at": report.created_at,
            }
            for report, reporter_nickname in rows
        ],
    }


class HandleReportRequest(BaseModel):
    action: Literal["processing", "resolve", "dismiss"]
    note: str | None = Field(default=None, max_length=500)


@router.post("/reports/{report_id}/handle")
async def handle_report(
    report_id: int,
    payload: HandleReportRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """举报处理流转（v0.8）：open→processing→resolved/dismissed；终态再操作 422。

    resolve/dismiss 通知举报人（report_result，含处理结论与备注）；全程审计。
    举报不自动扣分——扣分走既有信用裁决端点（POST /admin/users/{id}/credit）。
    """
    report = await db.get(
        Report, report_id, with_for_update=True, populate_existing=True
    )
    if report is None:
        raise HTTPException(status_code=404, detail="Not Found")
    if report.status in ("resolved", "dismissed"):
        raise HTTPException(status_code=422, detail="举报已结案，不可再操作")
    if payload.action == "processing":
        if report.status != "open":
            raise HTTPException(status_code=422, detail="举报已在处理中")
        report.status = "processing"
    else:
        report.status = "resolved" if payload.action == "resolve" else "dismissed"
        verdict = (
            "认定违规，已处理" if payload.action == "resolve" else "未认定违规，举报已驳回"
        )
        body = f"处理结论：{verdict}"
        if payload.note:
            body += f"；备注：{payload.note}"
        db.add(
            Notification(
                user_id=report.reporter_id,
                type="report_result",
                title="你的举报已有处理结果",
                body=body,
            )
        )
    report.handler_id = admin.id
    await _audit(
        db, admin.id, "report_handle",
        {"report_id": report.id, "action": payload.action, "note": payload.note},
    )
    await db.commit()
    return {"report_id": report.id, "status": report.status}


# ---------------------------------------------------------------------------
# 运营看板（模块 A5，v0.8）：全站核心指标聚合（func.count / date_trunc 现算）
# ---------------------------------------------------------------------------


@router.get("/dashboard")
async def admin_dashboard(
    admin: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """运营看板：用户/内容/AI 指标 + 近 7 天趋势（qa_logs / posts / documents）。

    active_today = 今日 qa_logs.user_id ∪ posts.author_id ∪ comments.author_id 去重；
    trend 按 date_trunc('day') 分组（DB 会话时区，默认 UTC）。
    """
    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    users_total = (await db.execute(select(func.count()).select_from(User))).scalar_one()
    new_today = (
        await db.execute(
            select(func.count()).select_from(User).where(User.created_at >= today_start)
        )
    ).scalar_one()
    active_union = (
        select(QaLog.user_id.label("uid"))
        .where(QaLog.created_at >= today_start)
        .union(
            select(Post.author_id.label("uid")).where(Post.created_at >= today_start),
            select(Comment.author_id.label("uid")).where(Comment.created_at >= today_start),
        )
        .subquery()
    )
    active_today = (
        await db.execute(select(func.count()).select_from(active_union))
    ).scalar_one()

    resources_total = (
        await db.execute(select(func.count()).select_from(Resource))
    ).scalar_one()
    resources_pending = (
        await db.execute(
            select(func.count())
            .select_from(Resource)
            .where(Resource.review_status.in_(["pending", "co_reviewing"]))
        )
    ).scalar_one()
    posts_total = (await db.execute(select(func.count()).select_from(Post))).scalar_one()
    posts_by_board = dict(
        (
            await db.execute(select(Post.board, func.count()).group_by(Post.board))
        ).all()
    )
    comments_total = (
        await db.execute(select(func.count()).select_from(Comment))
    ).scalar_one()
    reports_open = (
        await db.execute(
            select(func.count()).select_from(Report).where(Report.status == "open")
        )
    ).scalar_one()

    qa_total = (await db.execute(select(func.count()).select_from(QaLog))).scalar_one()
    qa_today = (
        await db.execute(
            select(func.count()).select_from(QaLog).where(QaLog.created_at >= today_start)
        )
    ).scalar_one()
    tokens_today = int(
        (
            await db.execute(
                select(func.coalesce(func.sum(QaLog.token_usage), 0)).where(
                    QaLog.created_at >= today_start
                )
            )
        ).scalar_one()
    )
    avg_latency = (
        await db.execute(
            select(func.avg(QaLog.latency_ms)).where(QaLog.created_at >= today_start)
        )
    ).scalar_one()

    days = [(today_start - timedelta(days=i)).date() for i in range(6, -1, -1)]
    trend_start = today_start - timedelta(days=6)

    async def _daily(model) -> list[int]:
        """近 7 天（含今天）每日新增数，缺日补 0。"""
        day_col = func.date_trunc("day", model.created_at)
        counts = {
            day_trunc.date(): n
            for day_trunc, n in (
                await db.execute(
                    select(day_col.label("d"), func.count())
                    .where(model.created_at >= trend_start)
                    .group_by(day_col)
                )
            ).all()
        }
        return [counts.get(day, 0) for day in days]

    return {
        "users": {
            "total": users_total,
            "new_today": new_today,
            "active_today": active_today,
        },
        "content": {
            "resources_total": resources_total,
            "resources_pending": resources_pending,
            "posts_total": posts_total,
            "posts_by_board": posts_by_board,
            "comments_total": comments_total,
            "reports_open": reports_open,
        },
        "ai": {
            "qa_total": qa_total,
            "qa_today": qa_today,
            "tokens_today": tokens_today,
            "avg_latency_ms_today": int(round(avg_latency)) if avg_latency is not None else 0,
        },
        "trend": {
            "days": [day.strftime("%m-%d") for day in days],
            "qa": await _daily(QaLog),
            "posts": await _daily(Post),
            "uploads": await _daily(Document),
        },
    }
