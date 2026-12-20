"""专业管理测试：后台专业总览、单个新增、删除约束与关联解除。"""

from types import SimpleNamespace

from app.storage.models import AuditLog, Major

from .fakestack import FakeResult, FakeSession, http_client, make_user

ADMIN = make_user(1, role="admin")


def _major(major_id: int = 3, name: str = "软件工程", code: str = "080902") -> SimpleNamespace:
    return SimpleNamespace(id=major_id, name=name, code=code)


def test_admin_list_majors_with_reference_counts():
    session = FakeSession(
        results=[
            FakeResult(rows=[_major(1, "计算机科学与技术", "080901"), _major(3)]),
            FakeResult(rows=[(1, 1)]),
            FakeResult(rows=[(1, 4)]),
            FakeResult(rows=[(1, 5), (3, 2)]),
        ]
    )
    with http_client(session, ADMIN) as client:
        resp = client.get("/api/admin/majors")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 2
        assert body["items"][0] == {
            "id": 1, "name": "计算机科学与技术", "code": "080901",
            "course_count": 1, "user_count": 4, "post_count": 5,
        }
        assert body["items"][1]["post_count"] == 2
        assert body["items"][1]["course_count"] == 0


def test_admin_can_create_single_major_via_import_endpoint():
    session = FakeSession(results=[FakeResult(rows=[])])
    with http_client(session, ADMIN) as client:
        resp = client.post(
            "/api/admin/majors", json={"items": [{"name": "智能建造", "code": "081008"}]}
        )
    assert resp.status_code == 201
    body = resp.json()
    assert body["created"] == 1 and body["skipped"] == 0
    assert body["names"] == ["智能建造"]
    majors = [o for o in session.added if isinstance(o, Major)]
    assert [(m.name, m.code) for m in majors] == [("智能建造", "081008")]
    audit = next(o for o in session.added if isinstance(o, AuditLog))
    assert audit.action == "import_majors"


def test_delete_major_blocked_when_courses_exist():
    session = FakeSession(gets={(Major, 3): _major()}, results=[FakeResult(scalar=1)])
    with http_client(session, ADMIN) as client:
        resp = client.delete("/api/admin/majors/3")
    assert resp.status_code == 409
    assert "还有 1 个课程空间" in resp.json()["detail"]
    assert not [o for o in session.added if isinstance(o, AuditLog)]


def test_delete_major_detaches_users_and_posts_and_audits():
    session = FakeSession(
        gets={(Major, 3): _major()},
        results=[
            FakeResult(scalar=0),   # 课程空间数
            FakeResult(scalar=4),   # 用户数
            FakeResult(scalar=2),   # 帖子数
            FakeResult(rowcount=4), # 用户专业置空
            FakeResult(rowcount=2), # 帖子专业置空
            FakeResult(rowcount=1), # 删除专业
        ],
    )
    with http_client(session, ADMIN) as client:
        resp = client.delete("/api/admin/majors/3")
    assert resp.status_code == 200
    assert resp.json() == {
        "deleted": True, "major_id": 3, "name": "软件工程",
        "users_detached": 4, "posts_detached": 2,
    }
    audit = next(o for o in session.added if isinstance(o, AuditLog))
    assert audit.action == "major_delete"
    assert audit.detail["major_id"] == 3 and audit.detail["users_detached"] == 4
    assert session.commits == 1


def test_delete_major_requires_admin_and_existing_major():
    with http_client(FakeSession(), make_user(2, role="student")) as client:
        assert client.delete("/api/admin/majors/3").status_code == 404
    with http_client(FakeSession(), ADMIN) as client:
        assert client.delete("/api/admin/majors/999").status_code == 404
