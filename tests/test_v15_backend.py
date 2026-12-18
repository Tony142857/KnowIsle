"""v1.5 Phase 2 后端增补单元测试（零迁移增补 API + seed_demo --with-materials）。

覆盖：GET /api/chat/history、PATCH /api/users/me 扩展、GET /api/users/me/posts、
GET /api/users/me/resources、VectorStore.delete 与 seed_demo --with-materials / reset。
"""

from types import SimpleNamespace

from app.core.chunking.semantic_splitter import TARGET_MAX, split_blocks
from app.core.parser import parse_by_file_type
from app.core.retrieval.coarse import COLLECTION_SUMMARIES
from app.storage.models import Chapter, Course, Major
from app.storage.vector_store import COLLECTION_PUBLIC, VectorStore
from scripts import seed_demo

from .fakestack import (
    NOW,
    FakeEmbedding,
    FakeObjectStore,
    FakeResult,
    FakeSession,
    FakeVectorStore,
    http_client,
    make_chunk,
    make_course,
    make_doc,
    make_major,
    make_post,
    make_resource,
    make_user,
    recording_async,
)

USER = make_user(1, major_id=3, grade="2023级")


class _RecordingSession(FakeSession):
    """记录 SQL 语句字符串的 FakeSession，用于校验查询过滤条件。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.statements: list[str] = []

    async def execute(self, statement, *args, **kwargs):
        self.statements.append(str(statement))
        return await super().execute(statement, *args, **kwargs)


def _make_qa_log(log_id=10, user_id=1, course_id=5, **overrides):
    data = {
        "id": log_id,
        "user_id": user_id,
        "question": "什么是二叉树遍历？",
        "course_id": course_id,
        "search_scope": "public",
        "coarse_chapters": None,
        "top_chunks": ["pub_d11_00001", "pub_d11_00002"],
        "prompt": "prompt",
        "answer": "遍历复杂度为 O(n) [pub_d11_00001]。",
        "model_provider": "official",
        "token_usage": 320,
        "latency_ms": 980,
        "retrieval_metrics": None,
        "created_at": NOW,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _make_chapter(chapter_id=201, course_id=101, title="树与二叉树", **overrides):
    data = {
        "id": chapter_id,
        "course_id": course_id,
        "title": title,
        "parent_id": None,
        "order_idx": 1,
        "summary_vector_id": None,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


# ---------------------------------------------------------------------------
# GET /api/chat/history
# ---------------------------------------------------------------------------


def test_chat_history_requires_auth():
    with http_client(FakeSession()) as client:
        assert client.get("/api/chat/history").status_code == 401


def test_chat_history_returns_paginated_items_with_batched_citations():
    log = _make_qa_log(
        log_id=15,
        answer="参考 [pub_d11_00002] 与 [pub_d11_00001]，伪造引用 [pub_d99_99999] 应忽略。",
        top_chunks=["pub_d11_00001", "pub_d11_00002"],
    )
    chunk1 = make_chunk("pub_d11_00001", document_id=11, section="1.1", page_num=3, content="定义片段一")
    chunk2 = make_chunk("pub_d11_00002", document_id=11, section="1.2", page_num=5, content="定义片段二")
    doc = make_doc(11, scope="public", file_name="数据结构笔记.md")
    session = _RecordingSession(
        results=[
            FakeResult(scalar=1),
            FakeResult(rows=[(log, "数据结构")]),
            FakeResult(rows=[(chunk1, doc, "助教", "树与二叉树"), (chunk2, doc, "助教", "树与二叉树")]),
        ]
    )
    with http_client(session, USER) as client:
        resp = client.get("/api/chat/history?page=2&size=5")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["page"] == 2 and body["size"] == 5
    item = body["items"][0]
    assert item["id"] == 15
    assert item["course_name"] == "数据结构"
    assert item["top_chunks"] == ["pub_d11_00001", "pub_d11_00002"]
    assert [c["chunk_id"] for c in item["citations"]] == ["pub_d11_00002", "pub_d11_00001"]
    assert item["citations"][0]["file_name"] == "数据结构笔记.md"
    assert item["citations"][0]["chapter"] == "树与二叉树"
    assert item["citations"][0]["uploader"] == "助教"
    # 默认过滤 [review] 记录
    assert "qa_logs.question NOT LIKE" in session.statements[0]


def test_chat_history_skips_citation_query_when_empty_and_supports_include_review():
    log = _make_qa_log(
        log_id=18,
        question="[review] 复习大纲：数据结构",
        answer="无引用标记的总结",
        top_chunks={"legacy": True},
    )
    session = _RecordingSession(
        results=[
            FakeResult(scalar=1),
            FakeResult(rows=[(log, "数据结构")]),
        ]
    )
    with http_client(session, USER) as client:
        resp = client.get("/api/chat/history?include_review=true")
    assert resp.status_code == 200
    body = resp.json()
    assert len(session.statements) == 2  # 无引用时不触发第 3 次 Chunk 查询
    assert "NOT LIKE" not in session.statements[0]
    assert body["items"][0]["top_chunks"] == []
    assert body["items"][0]["citations"] == []


def test_chat_history_course_access_rules():
    # 不存在 / 他人个人课 / 未激活公共课 → 统一 404
    for gets in (
        {},
        {(Course, 5): make_course(5, scope="personal", owner_id=99)},
        {(Course, 5): make_course(5, scope="public", status="pending")},
        {(Course, 5): make_course(5, scope="public", status="disabled")},
    ):
        with http_client(FakeSession(gets=gets), USER) as client:
            assert client.get("/api/chat/history?course_id=5").status_code == 404

    # 本人个人课 & 公共激活课 → 200
    for course in (
        make_course(5, scope="personal", owner_id=1),
        make_course(5, scope="public", status="active"),
    ):
        session = FakeSession(
            gets={(Course, 5): course},
            results=[FakeResult(scalar=0), FakeResult(rows=[])],
        )
        with http_client(session, USER) as client:
            resp = client.get("/api/chat/history?course_id=5")
        assert resp.status_code == 200
        assert resp.json() == {"total": 0, "page": 1, "size": 20, "items": []}


# ---------------------------------------------------------------------------
# PATCH /api/users/me & GET /api/users/me/{posts,resources}
# ---------------------------------------------------------------------------


def test_update_me_updates_profile_grade_major_and_whitelisted_avatar():
    user = make_user(1, nickname="原昵称", major_id=3, grade="2023级")
    major7 = make_major(7, name="软件工程")
    session = FakeSession(
        gets={(Major, 7): major7},
        results=[FakeResult(scalar=None)],  # 昵称查重不冲突
    )
    with http_client(session, user) as client:
        resp = client.patch(
            "/api/users/me",
            json={
                "nickname": " 新昵称 ",
                "avatar_url": "/static/avatars/island-5.svg",
                "grade": " 2024级 ",
                "major_id": 7,
            },
        )
    assert resp.status_code == 200
    assert resp.json() == {
        "id": 1,
        "nickname": "新昵称",
        "avatar_url": "/static/avatars/island-5.svg",
        "grade": "2024级",
        "major": {"id": 7, "name": "软件工程"},
    }
    assert user.major_id == 7


def test_update_me_clears_optional_fields_and_preserves_unpassed_major():
    user = make_user(
        1,
        nickname="张三",
        avatar_url="/static/avatars/island-1.svg",
        major_id=3,
        grade="2023级",
    )
    major3 = make_major(3, name="计算机")
    with http_client(FakeSession(gets={(Major, 3): major3}), user) as client:
        resp = client.patch("/api/users/me", json={"avatar_url": "", "grade": "  "})
    assert resp.status_code == 200
    assert resp.json()["avatar_url"] is None
    assert resp.json()["grade"] is None
    assert resp.json()["major"] == {"id": 3, "name": "计算机"}

    with http_client(FakeSession(), user) as client:
        resp2 = client.patch("/api/users/me", json={"major_id": None})
    assert resp2.status_code == 200
    assert resp2.json()["major"] is None
    assert user.major_id is None


def test_update_me_validation_errors():
    user = make_user(1, nickname="张三")
    # 非法头像 URL（外链 / 越界编号 / 参数注入）→ 422
    for bad_avatar in (
        "https://evil.example/avatar.png",
        "/static/avatars/island-9.svg",
        "/static/avatars/island-1.svg?x=1",
        "../secret.svg",
    ):
        with http_client(FakeSession(), user) as client:
            resp = client.patch("/api/users/me", json={"avatar_url": bad_avatar})
        assert resp.status_code == 422
        assert "内置岛屿" in resp.json()["detail"]

    # 空白昵称 / 重复昵称 / 不存在专业 → 422
    with http_client(FakeSession(), user) as client:
        assert client.patch("/api/users/me", json={"nickname": "   "}).status_code == 422
        assert client.patch("/api/users/me", json={"major_id": 999}).status_code == 422
    with http_client(FakeSession(results=[FakeResult(scalar=2)]), user) as client:
        resp = client.patch("/api/users/me", json={"nickname": "已被占用"})
    assert resp.status_code == 422
    assert "已被使用" in resp.json()["detail"]


def test_get_my_posts_auth_empty_and_populated():
    with http_client(FakeSession()) as client:
        assert client.get("/api/users/me/posts").status_code == 401

    empty_session = _RecordingSession(results=[FakeResult(scalar=0), FakeResult(rows=[])])
    with http_client(empty_session, USER) as client:
        resp = client.get("/api/users/me/posts")
    assert resp.status_code == 200
    assert resp.json() == {"total": 0, "page": 1, "size": 20, "items": []}
    assert len(empty_session.statements) == 2

    p1 = make_post(11, author_id=1, board="qa", ai_first_answer="AI", accepted_comment_id=55)
    p2 = make_post(12, author_id=1, board="bounty", course_id=None, bounty_score=30, status="featured")
    session = _RecordingSession(
        results=[
            FakeResult(scalar=2),
            FakeResult(rows=[(p1, "数据结构"), (p2, None)]),
            FakeResult(rows=[(11, 3)]),
            FakeResult(rows=[(11, 5), (12, None)]),
        ]
    )
    with http_client(session, USER) as client:
        resp = client.get("/api/users/me/posts?page=1&size=10")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert body["items"][0]["course_name"] == "数据结构"
    assert body["items"][0]["comment_count"] == 3
    assert body["items"][0]["vote_score"] == 5
    assert body["items"][0]["has_accepted"] is True
    assert body["items"][0]["has_ai_answer"] is True
    assert body["items"][0]["url"] == "/posts/11"
    assert body["items"][1]["course_name"] is None
    assert body["items"][1]["vote_score"] == 0
    assert body["items"][1]["bounty_score"] == 30
    assert "posts.status !=" in session.statements[0]


def test_get_my_resources_auth_and_populated():
    with http_client(FakeSession()) as client:
        assert client.get("/api/users/me/resources").status_code == 401

    r1 = make_resource(
        21, uploader_id=1, review_status="approved", rating=4.5, rating_count=2, approved_at=NOW
    )
    r2 = make_resource(22, uploader_id=1, review_status="rejected", rating=None, rating_count=0)
    session = FakeSession(
        results=[
            FakeResult(scalar=2),
            FakeResult(rows=[(r1, "数据结构", "markdown"), (r2, "计算机网络", "pdf_textbook")]),
        ]
    )
    with http_client(session, USER) as client:
        resp = client.get("/api/users/me/resources?page=1&size=10")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert body["items"][0]["rating"] == 4.5
    assert body["items"][0]["file_type"] == "markdown"
    assert body["items"][0]["url"] == "/resources/21"
    assert body["items"][1]["review_status"] == "rejected"
    assert body["items"][1]["rating"] is None


# ---------------------------------------------------------------------------
# VectorStore.delete & seed_demo --with-materials
# ---------------------------------------------------------------------------


async def test_vector_store_delete_skips_empty_and_posts_ids(monkeypatch):
    store = VectorStore(base_url="http://chroma.test")
    calls = []

    async def fake_post(action, collection, suffix, payload, timeout):
        calls.append((action, collection, suffix, payload, timeout))
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr(store, "_post", fake_post)
    await store.delete("chunks_public", [])
    assert calls == []
    await store.delete("chunks_public", ["pub_d1_00001", "pub_d1_00002"])
    assert calls == [
        ("delete", "chunks_public", "delete", {"ids": ["pub_d1_00001", "pub_d1_00002"]}, 30)
    ]


def test_demo_materials_pure_structure_and_splitter_compatibility():
    courses_by_name = {c["name"]: c["chapters"] for c in seed_demo.DEMO_COURSES}
    users_by_no = {u["student_no"] for u in seed_demo.DEMO_USERS}
    assert len(seed_demo.DEMO_MATERIALS) == 3
    assert {m["course"] for m in seed_demo.DEMO_MATERIALS} == set(courses_by_name)

    for idx, spec in enumerate(seed_demo.DEMO_MATERIALS, start=1):
        assert spec["chapter"] in courses_by_name[spec["course"]]
        assert spec["uploader"] in users_by_no
        assert spec["storage_key"].startswith(seed_demo.DEMO_MATERIAL_PREFIX)
        assert spec["content"].startswith(f"# {spec['chapter']}\n")
        assert "$$" in spec["content"] and "$" in spec["content"]
        assert "```" in spec["content"]
        for rater_no, stars in spec["ratings"]:
            assert rater_no != spec["uploader"]
            assert 1 <= stars <= 5

        blocks = parse_by_file_type("markdown", spec["content"].encode("utf-8"))
        level1_titles = [b.title for b in blocks if b.level == 1]
        assert level1_titles == [spec["chapter"]]
        chunks = split_blocks(blocks, idx, "public", [100 + idx] * len(blocks))
        assert len(chunks) >= 2
        assert all(len(c["content"]) <= TARGET_MAX for c in chunks)

    for qa in seed_demo.DEMO_QA_LOGS:
        assert "{citation}" in qa["answer_template"]
        assert qa["student_no"] in users_by_no
        assert qa["course"] in courses_by_name


async def test_seed_materials_and_idempotent_skip(monkeypatch):
    demo_users = [
        make_user(10 + i, student_no=u["student_no"], role=u["role"])
        for i, u in enumerate(seed_demo.DEMO_USERS)
    ]
    demo_courses = [
        make_course(100 + i, name=c["name"], scope="public", status="active")
        for i, c in enumerate(seed_demo.DEMO_COURSES)
    ]
    chapters = [
        _make_chapter(200 + i, course_id=100 + i, title=m["chapter"])
        for i, m in enumerate(seed_demo.DEMO_MATERIALS)
    ]

    store = FakeVectorStore()
    obj_store = FakeObjectStore()
    embedding = FakeEmbedding()
    bm25_calls = []

    monkeypatch.setattr(seed_demo, "object_store", obj_store)
    monkeypatch.setattr(seed_demo, "get_vector_store", lambda: store)
    monkeypatch.setattr(seed_demo, "get_embedding", lambda: embedding)
    monkeypatch.setattr(seed_demo, "invalidate_document_index", recording_async(bm25_calls))

    session = FakeSession(
        gets={(Chapter, ch.id): ch for ch in chapters},
        results=[
            FakeResult(rows=demo_users),
            FakeResult(rows=demo_courses),
            # 3 materials: doc check (None) -> build_tree chapters query
            FakeResult(scalar=None),
            FakeResult(rows=[chapters[0]]),
            FakeResult(scalar=None),
            FakeResult(rows=[chapters[1]]),
            FakeResult(scalar=None),
            FakeResult(rows=[chapters[2]]),
            # 2 follows
            FakeResult(scalar=None),
            FakeResult(scalar=None),
            # 2 qa_logs
            FakeResult(scalar=None),
            FakeResult(scalar=None),
        ],
    )
    stats, warnings = await seed_demo.seed_materials(session)
    assert warnings == []
    assert stats["materials_created"] == 3
    assert stats["materials_skipped"] == 0
    assert stats["follows_created"] == 2
    assert stats["qa_created"] == 2
    assert stats["chunks"] >= 6
    assert len(obj_store.put_calls) == 3
    public_upserts = [u for u in store.upserts if u[0] == COLLECTION_PUBLIC]
    summary_upserts = [u for u in store.upserts if u[0] == COLLECTION_SUMMARIES]
    assert len(public_upserts) == 3 and len(summary_upserts) == 3
    assert all(ch.summary_vector_id == f"ch_{ch.id}" for ch in chapters)
    assert len(bm25_calls) == 3
    qa_logs = [obj for obj in session.added if obj.__class__.__name__ == "QaLog"]
    assert len(qa_logs) == 2
    for log in qa_logs:
        assert "{citation}" not in log.answer
        assert log.top_chunks and log.top_chunks[0].startswith("pub_d")

    # 二次执行全部跳过，无对象/向量写入
    store.upserts.clear()
    obj_store.put_calls.clear()
    skip_session = FakeSession(
        results=[
            FakeResult(rows=demo_users),
            FakeResult(rows=demo_courses),
            FakeResult(scalar=make_doc(1001, scope="public")),
            FakeResult(rows=["pub_d1001_00001"]),
            FakeResult(scalar=make_doc(1002, scope="public")),
            FakeResult(rows=["pub_d1002_00001"]),
            FakeResult(scalar=make_doc(1003, scope="public")),
            FakeResult(rows=["pub_d1003_00001"]),
            FakeResult(scalar=501),
            FakeResult(scalar=502),
            FakeResult(scalar=601),
            FakeResult(scalar=602),
        ]
    )
    stats2, warnings2 = await seed_demo.seed_materials(skip_session)
    assert warnings2 == []
    assert stats2["materials_created"] == 0 and stats2["materials_skipped"] == 3
    assert stats2["follows_created"] == 0 and stats2["follows_skipped"] == 2
    assert stats2["qa_created"] == 0 and stats2["qa_skipped"] == 2
    assert store.upserts == [] and obj_store.put_calls == []


async def test_reset_demo_materials_cleans_db_chroma_and_s3(monkeypatch):
    demo_users = [
        make_user(10 + i, student_no=u["student_no"])
        for i, u in enumerate(seed_demo.DEMO_USERS)
    ]
    demo_courses = [
        make_course(100 + i, name=c["name"])
        for i, c in enumerate(seed_demo.DEMO_COURSES)
    ]
    doc = make_doc(88, course_id=100, owner_id=13, scope="public", storage_key="demo-seed/ds.md")
    chapter = _make_chapter(200, course_id=100, summary_vector_id="ch_200")

    store = FakeVectorStore()
    obj_store = FakeObjectStore({"demo-seed/ds.md": b"demo"})
    bm25_calls = []

    monkeypatch.setattr(seed_demo, "get_vector_store", lambda: store)
    monkeypatch.setattr(seed_demo, "object_store", obj_store)
    monkeypatch.setattr(seed_demo, "invalidate_bm25", recording_async(bm25_calls))

    session = FakeSession(
        results=[
            FakeResult(rowcount=2),                                # delete QaLog
            FakeResult(rowcount=2),                                # delete Follow
            FakeResult(rows=[doc]),                                # select Document
            FakeResult(rows=[("pub_d88_00001", 200)]),             # select Chunk rows
            FakeResult(rows=[21]),                                 # select Resource.id
            FakeResult(rowcount=0),                                # delete Favorite
            FakeResult(rowcount=2),                                # delete ResourceRating
            FakeResult(rowcount=1),                                # delete Resource
            FakeResult(rowcount=1),                                # delete Chunk
            FakeResult(rows=[chapter]),                            # select Chapter
            FakeResult(rowcount=1),                                # delete Document
        ]
    )
    stats, warnings = await seed_demo.reset_demo_materials(session, demo_users, demo_courses)
    assert warnings == []
    assert stats == {"qa_logs": 2, "follows": 2, "resources": 1, "chunks": 1, "documents": 1}
    assert chapter.summary_vector_id is None
    assert store.deletes == [
        (COLLECTION_PUBLIC, ["pub_d88_00001"]),
        (COLLECTION_SUMMARIES, ["ch_200"]),
    ]
    assert obj_store.delete_calls == ["demo-seed/ds.md"]
    assert bm25_calls == [(100, "public", 13)]
