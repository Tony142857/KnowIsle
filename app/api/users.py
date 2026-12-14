"""用户接口（§12.1）：当前用户、公开主页、AI 额度与自定义 Key。

隐私要求（§3.1 / §17.3）：学籍信息（真实姓名）仅用于认证核验，不对外暴露；
学号仅本人可见；公开主页只展示昵称 / 头像 / 等级 / 贡献分。
"""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.llm.urlguard import validate_base_url
from app.core.platform_config import get_config
from app.identity.growth import grant_score
from app.identity.llm_keys import delete_user_key, get_user_key, upsert_user_key
from app.identity.quota import ensure_quota
from app.identity.rbac import get_current_user
from app.storage.db import get_db
from app.storage.models import Comment, Course, Document, Major, Post, Resource, ScoreLog, User, Vote

router = APIRouter(prefix="/users", tags=["users"])

LIST_DEFAULT_SIZE = 20
LIST_MAX_SIZE = 100
_AVATAR_WHITELIST_RE = re.compile(r"^/static/avatars/island-[1-8]\.svg$")


def _major_brief(major: Major | None) -> dict | None:
    return {"id": major.id, "name": major.name} if major else None


@router.get("/me")
async def get_me(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """当前用户信息（含学号；真实姓名不下发，前端无需也不应展示）。

    v0.8：补充 status / muted_until，供个人中心展示信用处罚状态。
    """
    major = await db.get(Major, user.major_id) if user.major_id else None
    return {
        "id": user.id,
        "student_no": user.student_no,
        "nickname": user.nickname,
        "avatar_url": user.avatar_url,
        "role": user.role,
        "score": user.score,
        "level": user.level,
        "credit": user.credit,
        "status": user.status,
        "muted_until": user.muted_until.isoformat() if user.muted_until else None,
        "grade": user.grade,
        "major": _major_brief(major),
    }


class UpdateMeRequest(BaseModel):
    nickname: str | None = Field(default=None, min_length=2, max_length=32)
    avatar_url: str | None = Field(default=None, max_length=512)
    grade: str | None = Field(default=None, max_length=32)
    major_id: int | None = None


@router.patch("/me")
async def update_me(
    payload: UpdateMeRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """修改昵称 / 预设头像 / 年级 / 专业；头像仅允许空值或内置群岛 SVG 白名单。"""
    if payload.nickname is not None:
        nickname = payload.nickname.strip()
        if len(nickname) < 2:
            raise HTTPException(status_code=422, detail="昵称长度需在 2~32 个字符之间")
        if nickname != user.nickname:
            taken = (
                await db.execute(select(User.id).where(User.nickname == nickname))
            ).scalar_one_or_none()
            if taken is not None:
                raise HTTPException(status_code=422, detail="昵称已被使用")
            user.nickname = nickname

    if "avatar_url" in payload.model_fields_set:
        if payload.avatar_url is None or not payload.avatar_url.strip():
            user.avatar_url = None
        else:
            avatar = payload.avatar_url.strip()
            if _AVATAR_WHITELIST_RE.fullmatch(avatar) is None:
                raise HTTPException(status_code=422, detail="仅支持内置岛屿预设头像")
            user.avatar_url = avatar

    if "grade" in payload.model_fields_set:
        if payload.grade is None or not payload.grade.strip():
            user.grade = None
        else:
            user.grade = payload.grade.strip()

    major: Major | None = None
    major_loaded = False
    if "major_id" in payload.model_fields_set:
        if payload.major_id is None:
            user.major_id = None
            major_loaded = True
        else:
            major = await db.get(Major, payload.major_id)
            if major is None:
                raise HTTPException(status_code=422, detail="专业不存在")
            user.major_id = major.id
            major_loaded = True

    await db.commit()
    if not major_loaded and user.major_id:
        major = await db.get(Major, user.major_id)
    return {
        "id": user.id,
        "nickname": user.nickname,
        "avatar_url": user.avatar_url,
        "grade": user.grade,
        "major": _major_brief(major),
    }


@router.get("/{user_id}/profile")
async def get_profile(user_id: int, db: Annotated[AsyncSession, Depends(get_db)]):
    """用户公开主页：仅昵称 / 头像 / 等级 / 贡献分 / 专业（§3.3.4 画像授权后续迭代）。"""
    user = await db.get(User, user_id)
    if user is None or user.status == "frozen":
        raise HTTPException(status_code=404, detail="Not Found")
    major = await db.get(Major, user.major_id) if user.major_id else None
    return {
        "id": user.id,
        "nickname": user.nickname,
        "avatar_url": user.avatar_url,
        "role": user.role,
        "level": user.level,
        "score": user.score,
        "major": _major_brief(major),
    }

# ---------------------------------------------------------------------------
# AI 额度与自定义 LLM Key（§10.1，v0.5）
# ---------------------------------------------------------------------------


@router.get("/me/quota")
async def get_my_quota(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """当日 AI 额度查询：免费剩余 + 兑换余额 + 兑换汇率 + 是否已配置自定义 Key。"""
    quota = await ensure_quota(db, user)
    custom_key = await get_user_key(db, user.id) is not None
    return {
        "date": quota.date.isoformat(),
        "used": quota.used,
        "daily_limit": quota.daily_limit,
        "remaining_free": max(quota.daily_limit - quota.used, 0),
        "bonus_balance": quota.bonus_balance,
        "exchange_rate": await get_config(db, "ai_quota_exchange_rate"),
        "custom_key": custom_key,
    }


class QuotaExchangeRequest(BaseModel):
    count: int = Field(ge=1, le=100)  # 兑换次数


@router.post("/me/quota/exchange")
async def exchange_quota(
    payload: QuotaExchangeRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """贡献分兑换 AI 额度：exchange_rate 分 = 1 次（平台配置可调），扣分明细与额度入账同一事务。"""
    cost = await get_config(db, "ai_quota_exchange_rate") * payload.count
    # 行锁串行化并发兑换的「读-判-写」（镜像 posts.py 悬赏托管写法）：
    # user 已被 get_current_user 加载进身份映射，必须 populate_existing=True
    # 强制发出 SELECT ... FOR UPDATE，否则命中缓存、行锁不生效
    locked_user = await db.get(User, user.id, with_for_update=True, populate_existing=True)
    if locked_user.score < cost:
        raise HTTPException(status_code=422, detail="贡献分不足")
    quota = await ensure_quota(db, locked_user)
    await grant_score(db, locked_user.id, -cost, "quota_exchange", "ai_quota", quota.id)
    quota.bonus_balance += payload.count
    await db.commit()
    return {"score": locked_user.score, "bonus_balance": quota.bonus_balance, "spent": cost}


@router.get("/me/llm-key")
async def get_my_llm_key(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """查询自定义 Key 配置状态（api_key 永不回显，仅返回 base_url 与模型名）。"""
    key = await get_user_key(db, user.id)
    if key is None:
        return {"configured": False}
    return {
        "configured": True,
        "base_url": key.base_url,
        "model_short": key.model_short,
        "model_medium": key.model_medium,
        "model_long": key.model_long,
        "updated_at": key.updated_at,
    }


class LlmKeyRequest(BaseModel):
    base_url: str = Field(min_length=1, max_length=512)
    api_key: str = Field(min_length=1, max_length=512)
    model_short: str | None = Field(default=None, max_length=128)
    model_medium: str | None = Field(default=None, max_length=128)
    model_long: str | None = Field(default=None, max_length=128)


@router.put("/me/llm-key")
async def put_my_llm_key(
    payload: LlmKeyRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """配置 / 覆盖自定义 Key（每用户一条，upsert；api_key 加密入库）。

    base_url 走 SSRF 校验（v0.9）：仅允许公网 HTTPS 端点，防内网探测/元数据窃取。
    """
    base_url = payload.base_url.strip()
    if error := await validate_base_url(base_url):
        raise HTTPException(status_code=422, detail=error)
    api_key = payload.api_key.strip()
    if not api_key:
        raise HTTPException(status_code=422, detail="api_key 不能为空")
    await upsert_user_key(
        db,
        user.id,
        base_url,
        api_key,
        model_short=payload.model_short,
        model_medium=payload.model_medium,
        model_long=payload.model_long,
    )
    await db.commit()
    return {"configured": True}


@router.delete("/me/llm-key", status_code=204)
async def delete_my_llm_key(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """删除自定义 Key（幂等：无记录也返回 204）。"""
    await delete_user_key(db, user.id)
    await db.commit()


@router.get("/me/score-logs")
async def get_my_score_logs(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1),
    size: int = Query(default=LIST_DEFAULT_SIZE, ge=1, le=LIST_MAX_SIZE),
):
    """本人贡献分明细（个人中心成长看板，按时间倒序分页）。"""
    stmt = select(ScoreLog).where(ScoreLog.user_id == user.id)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await db.execute(
            stmt.order_by(ScoreLog.created_at.desc()).offset((page - 1) * size).limit(size)
        )
    ).scalars().all()
    return {
        "total": total,
        "items": [
            {
                "delta": r.delta,
                "reason": r.reason,
                "ref_type": r.ref_type,
                "ref_id": r.ref_id,
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }


@router.get("/me/posts")
async def get_my_posts(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1),
    size: int = Query(default=LIST_DEFAULT_SIZE, ge=1, le=LIST_MAX_SIZE),
):
    """本人发布的帖子列表（排除已删除，按时间倒序分页，批量聚合评论数与投票分）。"""
    filters = [Post.author_id == user.id, Post.status != "deleted"]
    total = (
        await db.execute(select(func.count()).select_from(Post).where(*filters))
    ).scalar_one()
    rows = (
        await db.execute(
            select(Post, Course.name)
            .outerjoin(Course, Course.id == Post.course_id)
            .where(*filters)
            .order_by(Post.created_at.desc(), Post.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    ).all()
    post_ids = [post.id for post, _course_name in rows]
    comment_counts: dict[int, int] = {}
    vote_scores: dict[int, int] = {}
    if post_ids:
        comment_counts = dict(
            (
                await db.execute(
                    select(Comment.post_id, func.count())
                    .where(Comment.post_id.in_(post_ids))
                    .group_by(Comment.post_id)
                )
            ).all()
        )
        vote_scores = dict(
            (
                await db.execute(
                    select(Vote.target_id, func.sum(Vote.value))
                    .where(Vote.target_type == "post", Vote.target_id.in_(post_ids))
                    .group_by(Vote.target_id)
                )
            ).all()
        )
    return {
        "total": total,
        "page": page,
        "size": size,
        "items": [
            {
                "id": post.id,
                "board": post.board,
                "title": post.title,
                "course_id": post.course_id,
                "course_name": course_name,
                "tags": post.tags or [],
                "status": post.status,
                "view_count": post.view_count,
                "comment_count": comment_counts.get(post.id, 0),
                "vote_score": vote_scores.get(post.id, 0) or 0,
                "bounty_score": post.bounty_score,
                "has_accepted": post.accepted_comment_id is not None,
                "has_ai_answer": post.ai_first_answer is not None,
                "created_at": post.created_at,
                "url": f"/posts/{post.id}",
            }
            for post, course_name in rows
        ],
    }


@router.get("/me/resources")
async def get_my_resources(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1),
    size: int = Query(default=LIST_DEFAULT_SIZE, ge=1, le=LIST_MAX_SIZE),
):
    """本人投稿的公共资源列表（含全部审核状态，按时间倒序分页）。"""
    total = (
        await db.execute(
            select(func.count()).select_from(Resource).where(Resource.uploader_id == user.id)
        )
    ).scalar_one()
    rows = (
        await db.execute(
            select(Resource, Course.name, Document.file_type)
            .join(Course, Course.id == Resource.course_id)
            .join(Document, Document.id == Resource.document_id)
            .where(Resource.uploader_id == user.id)
            .order_by(Resource.created_at.desc(), Resource.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    ).all()
    return {
        "total": total,
        "page": page,
        "size": size,
        "items": [
            {
                "id": resource.id,
                "document_id": resource.document_id,
                "title": resource.title,
                "description": resource.description,
                "course_id": resource.course_id,
                "course_name": course_name,
                "chapter_id": resource.chapter_id,
                "file_type": file_type,
                "review_status": resource.review_status,
                "rating": float(resource.rating) if resource.rating is not None else None,
                "rating_count": resource.rating_count,
                "download_count": resource.download_count,
                "fav_count": resource.fav_count,
                "download_cost": resource.download_cost,
                "approved_at": resource.approved_at,
                "created_at": resource.created_at,
                "url": f"/resources/{resource.id}",
            }
            for resource, course_name, file_type in rows
        ],
    }
