"""个人知识库删除与章节上限测试（v1.6 优化）。"""

import io

import pytest
from fastapi import HTTPException
from pptx import Presentation

from app.api import admin as admin_api
from app.api import documents as documents_api
from app.api import library as library_api
from app.core import library_cleanup
from app.core.parser import parse_by_file_type
from app.core.parser.base import ParsedBlock
from app.core.structure import tree_builder
from app.storage.models import Course, Document, Semester

from .fakestack import (
    FakeObjectStore,
    FakeResult,
    FakeSession,
    FakeVectorStore,
    http_client,
    make_course,
    make_doc,
    make_resource,
    make_user,
    recording_async,
)

USER = make_user(1)


def _make_pptx_bytes() -> bytes:
    prs = Presentation()
    first = prs.slides.add_slide(prs.slide_layouts[1])
    first.placeholders[0].text = "进程与线程"
    first.placeholders[1].text = "进程是资源分配的基本单位。"
    second = prs.slides.add_slide(prs.slide_layouts[1])
    second.placeholders[0].text = "调度算法"
    second.placeholders[1].text = "先来先服务、短作业优先。"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def test_ppt_document_is_one_chapter_with_slides_as_sections():
    blocks = parse_by_file_type("ppt", _make_pptx_bytes(), "07_用户界面设计.pptx")
    assert blocks[0].title == "07_用户界面设计"
    assert blocks[0].level == 1 and blocks[0].content == ""
    assert [b.title for b in blocks[1:]] == ["进程与线程", "调度算法"]
    assert all(b.level == 2 for b in blocks[1:])


async def test_tree_builder_caps_chapters_per_course():
    existing = [
        ParsedBlock(title=f"旧章{i}", content="", level=1) for i in range(9)
    ]
    # 先构建 9 个已有章节（通过 build_tree 需要模拟查询结果）
    assert len(existing) == 9
    chapters = [
        type("C", (), {"id": i, "title": f"旧章{i}", "parent_id": None, "order_idx": i})()
        for i in range(9)
    ]
    session = FakeSession(results=[FakeResult(rows=chapters)])
    blocks = [ParsedBlock(title=f"新章{i}", content="", level=1) for i in range(3)]
    mapping = await tree_builder.build_tree(session, blocks, 5)
    assert len(session.added) == 1
    assert mapping[0] is not None
    assert mapping[1] is None and mapping[2] is None


def test_review_outline_rejects_more_than_10_chapters():
    with http_client(FakeSession(), make_user(1, role="student")) as client:
        resp = client.post(
            "/api/review/outline",
            json={"course_id": 5, "chapter_ids": list(range(1, 12))},
        )
    assert resp.status_code == 422


async def test_delete_personal_document_cleans_chunks_vectors_and_objects(monkeypatch):
    doc = make_doc(11, owner_id=1)
    chunk_rows = [("per_d11_00001", "per_d11_00001", None)]
    session = FakeSession(
        gets={(Document, 11): doc},
        results=[
            FakeResult(rows=[]),
            FakeResult(rows=chunk_rows),
            FakeResult(rows=[]),
            FakeResult(),
            FakeResult(),
        ],
    )
    store = FakeVectorStore()
    objects = FakeObjectStore()
    bm25_calls = []
    monkeypatch.setattr(library_cleanup, "get_vector_store", lambda: store)
    monkeypatch.setattr(library_cleanup, "object_store", objects)
    monkeypatch.setattr(library_cleanup, "invalidate_bm25", recording_async(bm25_calls))

    result = await library_cleanup.delete_personal_document(session, USER, 11)

    assert result["deleted"] is True and result["chunks"] == 1
    assert store.deletes == [("chunks_personal", ["per_d11_00001"])]
    assert objects.delete_calls == ["k/11"]
    assert bm25_calls == [(5, "personal", 1)]
    assert session.commits == 1


async def test_delete_personal_document_blocks_when_submission_in_review():
    doc = make_doc(11, owner_id=1)
    session = FakeSession(
        gets={(Document, 11): doc},
        results=[FakeResult(rows=[make_resource(review_status="pending")])],
    )
    with pytest.raises(HTTPException) as exc:
        await library_cleanup.delete_personal_document(session, USER, 11)
    assert exc.value.status_code == 409
    assert "审核中" in exc.value.detail


async def test_delete_personal_document_keeps_public_copy_for_approved_resource(monkeypatch):
    doc = make_doc(11, owner_id=1)
    public_doc = make_doc(12, owner_id=1, scope="public", storage_key=doc.storage_key)
    resource = make_resource(resource_id=21, document_id=11, review_status="approved")
    session = FakeSession(
        gets={(Document, 11): doc},
        results=[
            FakeResult(rows=[resource]),
            FakeResult(rows=[public_doc]),
            FakeResult(rows=[]),
            FakeResult(rows=["k/11"]),
            FakeResult(),
        ],
    )
    objects = FakeObjectStore()
    monkeypatch.setattr(library_cleanup, "object_store", objects)
    monkeypatch.setattr(library_cleanup, "invalidate_bm25", recording_async([]))

    result = await library_cleanup.delete_personal_document(session, USER, 11)

    assert resource.document_id == 12
    assert result["detached_public_resources"] == [21]
    assert objects.delete_calls == []
    assert session.commits == 1


async def test_delete_personal_document_other_owner_404():
    doc = make_doc(11, owner_id=2)
    session = FakeSession(gets={(Document, 11): doc})
    with pytest.raises(HTTPException) as exc:
        await library_cleanup.delete_personal_document(session, USER, 11)
    assert exc.value.status_code == 404


@pytest.mark.parametrize("role", ["student", "reviewer", "builder", "admin"])
async def test_any_role_can_delete_own_empty_personal_course(role, monkeypatch):
    course = make_course(5, scope="personal", owner_id=1)
    session = FakeSession(
        gets={(Course, 5): course},
        results=[FakeResult(rows=[]), FakeResult(rows=[]), FakeResult(), FakeResult(), FakeResult()],
    )
    monkeypatch.setattr(library_cleanup, "invalidate_bm25", recording_async([]))

    result = await library_cleanup.delete_personal_course(session, make_user(1, role=role), 5)

    assert result["deleted"] is True
    assert result["documents"] == 0
    assert session.commits == 1


async def test_delete_personal_course_other_owner_404():
    course = make_course(5, scope="personal", owner_id=2)
    session = FakeSession(gets={(Course, 5): course})
    with pytest.raises(HTTPException) as exc:
        await library_cleanup.delete_personal_course(session, USER, 5)
    assert exc.value.status_code == 404


async def test_delete_personal_semester_keeps_courses(monkeypatch):
    semester = type("S", (), {"id": 7, "owner_id": 1, "name": "2026 秋"})()
    session = FakeSession(
        gets={(Semester, 7): semester},
        results=[FakeResult(rowcount=2), FakeResult()],
    )
    result = await library_cleanup.delete_personal_semester(session, USER, 7)
    assert result == {"deleted": True, "semester_id": 7, "moved_courses": 2}


async def test_delete_all_personal_library_clears_courses_docs_chapters_and_vectors(monkeypatch):
    course = make_course(5, scope="personal", owner_id=1)
    semester = type("S", (), {"id": 7, "owner_id": 1, "name": "2026 秋"})()
    doc = make_doc(11, owner_id=1, course_id=5)
    chapter = type(
        "C", (), {"id": 21, "course_id": 5, "parent_id": None, "summary_vector_id": None}
    )()
    chunk_rows = [("per_d11_00001", "per_d11_00001", 21)]
    session = FakeSession(
        results=[
            FakeResult(rows=[course]),
            FakeResult(rows=[semester]),
            FakeResult(rows=[doc]),
            FakeResult(rows=[]),
            FakeResult(rows=chunk_rows),
            FakeResult(rows=[]),
            FakeResult(rows=[chapter]),
            FakeResult(),
            FakeResult(),
            FakeResult(),
            FakeResult(),
            FakeResult(),
            FakeResult(),
            FakeResult(),
            FakeResult(),
        ],
    )
    store = FakeVectorStore()
    objects = FakeObjectStore()
    bm25_calls = []
    monkeypatch.setattr(library_cleanup, "get_vector_store", lambda: store)
    monkeypatch.setattr(library_cleanup, "object_store", objects)
    monkeypatch.setattr(library_cleanup, "invalidate_bm25", recording_async(bm25_calls))

    result = await library_cleanup.delete_all_personal_library(session, USER)

    assert result["deleted"] is True
    assert result["courses"] == 1 and result["semesters"] == 1
    assert result["documents"] == 1 and result["chapters"] == 1 and result["chunks"] == 1
    assert store.deletes == [("chunks_personal", ["per_d11_00001"])]
    assert objects.delete_calls == ["k/11"]
    assert bm25_calls == [(5, "personal", 1)]
    assert session.commits == 1


async def test_delete_all_personal_library_empty(monkeypatch):
    session = FakeSession(
        results=[FakeResult(rows=[]), FakeResult(rows=[])]
    )
    result = await library_cleanup.delete_all_personal_library(session, USER)
    assert result == {
        "deleted": True,
        "courses": 0,
        "semesters": 0,
        "documents": 0,
        "chapters": 0,
        "chunks": 0,
        "detached_public_resources": [],
        "removed_submissions": 0,
    }
    assert session.commits == 1


def test_delete_routes_are_available_to_all_roles(monkeypatch):
    async def fake_document(db, user, document_id):
        return {"deleted": True, "document_id": document_id, "role": user.role}

    async def fake_course(db, user, course_id):
        return {"deleted": True, "course_id": course_id, "role": user.role}

    async def fake_semester(db, user, semester_id):
        return {"deleted": True, "semester_id": semester_id, "role": user.role}

    async def fake_clear(db, user):
        return {"deleted": True, "role": user.role}

    monkeypatch.setattr(documents_api, "delete_personal_document", fake_document)
    monkeypatch.setattr(library_api, "delete_personal_course", fake_course)
    monkeypatch.setattr(library_api, "delete_personal_semester", fake_semester)
    monkeypatch.setattr(library_api, "delete_all_personal_library", fake_clear)

    with http_client(FakeSession(), make_user(2, role="reviewer")) as client:
        assert client.delete("/api/documents/11").status_code == 200
        assert client.delete("/api/library/courses/5").status_code == 200
        assert client.delete("/api/library/semesters/7").status_code == 200
        assert client.delete("/api/library").status_code == 200
        assert client.delete("/api/library/").status_code == 200


async def test_delete_public_course_detaches_posts_and_qa_logs(monkeypatch):
    course = make_course(1, name="数据结构", scope="public")
    doc = make_doc(11, owner_id=2, scope="public", course_id=1, storage_key="k/11")
    resource = make_resource(resource_id=21, document_id=11, review_status="approved", course_id=1)
    chapter = type(
        "C", (), {"id": 31, "course_id": 1, "parent_id": None, "summary_vector_id": "ch_31"}
    )()
    chunk_rows = [("pub_d11_00001", "pub_d11_00001", 31)]
    session = FakeSession(
        gets={(Course, 1): course},
        results=[
            FakeResult(rows=[doc]),
            FakeResult(rows=[resource]),
            FakeResult(rows=[chapter]),
            FakeResult(rows=chunk_rows),
            FakeResult(rows=[]),
            FakeResult(rowcount=2),
            FakeResult(rowcount=0),
            FakeResult(rowcount=3),
            FakeResult(rows=[]),
            FakeResult(),
            FakeResult(),
            FakeResult(),
            FakeResult(),
            FakeResult(),
            FakeResult(),
            FakeResult(),
            FakeResult(),
            FakeResult(rowcount=1),
            FakeResult(),
        ],
    )
    store = FakeVectorStore()
    objects = FakeObjectStore()
    bm25_calls = []
    monkeypatch.setattr(library_cleanup, "get_vector_store", lambda: store)
    monkeypatch.setattr(library_cleanup, "object_store", objects)
    monkeypatch.setattr(library_cleanup, "invalidate_bm25", recording_async(bm25_calls))

    result = await library_cleanup.delete_public_course(session, 1)

    assert result["deleted"] is True and result["course_name"] == "数据结构"
    assert result["documents"] == 1 and result["resources"] == 1
    assert result["chapters"] == 1 and result["chunks"] == 1
    assert result["posts_detached"] == 2 and result["qa_logs_detached"] == 3
    assert result["follows_removed"] == 1
    assert store.deletes == [
        ("chunks_public", ["pub_d11_00001"]),
        ("chapter_summaries", ["ch_31"]),
    ]
    assert objects.delete_calls == ["k/11"]
    assert bm25_calls == [(1, "public", None)]
    assert session.commits == 1


def test_admin_delete_public_course_route(monkeypatch):
    async def fake_delete(db, course_id):
        return {"deleted": True, "course_id": course_id, "course_name": "测试课"}

    class FakeRedis:
        async def delete(self, key):
            return 1

    monkeypatch.setattr(admin_api, "delete_public_course", fake_delete)
    monkeypatch.setattr(admin_api, "get_redis", lambda: FakeRedis())

    with http_client(FakeSession(), make_user(1, role="admin")) as client:
        resp = client.delete("/api/admin/courses/5")
        assert resp.status_code == 200
        assert resp.json()["course_id"] == 5

    with http_client(FakeSession(), make_user(1, role="student")) as client:
        assert client.delete("/api/admin/courses/5").status_code == 404
