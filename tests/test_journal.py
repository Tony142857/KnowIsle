"""暖色手册的主要页面保留原路由及邮箱认证。"""
from .fakestack import FakeResult, FakeSession, http_client, make_course, make_user


def test_journal_home_and_appearance():
    session = FakeSession(results=[
        FakeResult(scalar=1), FakeResult(scalar=3), FakeResult(scalar=4),
        FakeResult(rows=[(make_course(7, name="数据结构"), "计算机科学", 5, 3)]),
    ])
    with http_client(session, make_user(2, nickname="林知夏")) as client:
        page = client.get("/")
    assert page.status_code == 200
    for marker in ("林知夏的学习手册", "/courses/7", "/static/journal/books.svg",
                   "个人知识库", 'id="appearance-form"', "紧凑间距", "跟随系统",
                   "/library/chat?course_id=7", "/api/feed", "社区热帖"):
        assert marker in page.text
    assert page.text.count('name="tone"') == 5
    assert 'name="layout"' not in page.text


def test_login_keeps_email_steps():
    with http_client(FakeSession(), None) as client:
        page = client.get("/login")
    assert page.status_code == 200
    for marker in ("login-sheet", "login-student-no", "login-email", "login-code",
                   "login-real-name", "login-nickname", "loginForm()", "发送验证码"):
        assert marker in page.text
    assert 'type="password"' not in page.text
