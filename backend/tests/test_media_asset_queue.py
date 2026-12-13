"""缩略图 / 雪碧图统一队列治理测试。

不跑真实 ffmpeg、不碰生产库：
- SpriteWorker 的数据库访问、文件存在性判断、生成函数全部 monkeypatch；
- 路由层用 TestClient + dependency_overrides 替换管理员依赖，队列门面用假对象，
  只校验契约（路径、请求体、状态码、返回结构）。
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.auth import require_admin
from app.main import app
from app.services import media_asset_queue as mq
from app.services import sprite as sprite_mod
from app.services.media_asset_queue import (
    MediaAssetQueue,
    SpriteWorker,
    SPRITE_MAX_ATTEMPTS,
)


# ── 假数据库 / 假线程池 ──────────────────────────────────────────────


class _FakeQuery:
    def __init__(self, rows=None, count_value=0):
        self._rows = rows or []
        self._count_value = count_value

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def limit(self, value):
        return self

    def in_(self, value):
        return self

    def all(self):
        return self._rows

    def first(self):
        if not self._rows:
            return None
        row = self._rows[0]
        if isinstance(row, tuple):
            return SimpleNamespace(filepath=row[1])
        return row

    def count(self):
        return self._count_value

    def update(self, *args, **kwargs):
        return 1


class _FakeSession:
    """按调用顺序返回预置查询结果的会话桩。"""

    def __init__(self, rows=None, count_values=None):
        self._rows = rows or []
        self._count_values = count_values or []
        self._calls = 0

    def query(self, *cols):
        if self._count_values:
            idx = min(self._calls, len(self._count_values) - 1)
            count_value = self._count_values[idx]
        else:
            count_value = 0
        self._calls += 1
        return _FakeQuery(rows=self._rows, count_value=count_value)

    def close(self):
        pass

    def commit(self):
        pass


class _FakePool:
    """不真正起线程：只记录投递，便于确定性地验证去重。"""

    def __init__(self):
        self.calls: list[tuple] = []

    def submit(self, fn, *args):
        self.calls.append(args)

    def shutdown(self, wait=False):
        pass


def _make_worker(rows=None, existing_sprites=None, generate_result=None):
    worker = SpriteWorker()
    worker._pool = _FakePool()
    session = _FakeSession(rows=rows or [])
    patches = [
        patch.object(mq, "SessionLocal", lambda: session),
        patch.object(
            mq, "has_sprite", lambda vid: vid in (existing_sprites or set())
        ),
        patch.object(mq, "generate_sprite", lambda path, vid: generate_result),
        patch.object(mq, "resolve_media_path", lambda path: path),
        # 隔离真实雪碧图目录：避免把库里已有素材误判成本进程已生成。
        patch.object(sprite_mod, "SPRITE_FOLDER", Path(tempfile.mkdtemp())),
    ]
    for p in patches:
        p.start()
    return worker, patches


# ── SpriteWorker：去重 / 失败计数 / 暂停 / retry ─────────────────────


def test_sprite_submit_dedup():
    worker, patches = _make_worker()
    try:
        assert worker.submit([1, 2]) == 2
        # 1 还在 inflight，重复投递被忽略；3 是新的
        assert worker.submit([1, 3]) == 1
        assert sorted(v for call in worker._pool.calls for v in call) == [1, 2, 3]
    finally:
        for p in patches:
            p.stop()


def test_sprite_failure_counting_and_permanent():
    rows = [(1, "/videos/1.mp4")]
    worker, patches = _make_worker(rows=rows, generate_result=None)
    try:
        worker.submit([1])
        # 同步跑一次任务体，避免依赖线程池调度时机
        worker._run_one(1)
        assert worker._fail_counts[1] == 1
        assert worker._failed == 1
        assert worker._last_errors[1]

        # 跑到上限后计入 failed_permanent
        for _ in range(SPRITE_MAX_ATTEMPTS - 1):
            worker._run_one(1)
        permanent = sum(
            1 for n in worker._fail_counts.values() if n >= SPRITE_MAX_ATTEMPTS
        )
        assert permanent == 1

        status = worker.status(missing=3, failed_permanent=permanent)
        assert status["failed_permanent"] == 1
        assert status["missing"] == 3
        assert set(status) == {
            "queued", "inflight", "succeeded", "failed", "missing",
            "failed_permanent", "paused", "last_scan_at", "last_error",
        }
    finally:
        for p in patches:
            p.stop()


def test_sprite_success_clears_failure_state():
    rows = [(1, "/videos/1.mp4")]
    worker, patches = _make_worker(rows=rows, generate_result={"version": 2})
    try:
        worker._run_one(1)
        assert worker._fail_counts == {}
        assert worker._generated == {1}
        assert worker._succeeded == 1
    finally:
        for p in patches:
            p.stop()


def test_sprite_pause_blocks_auto_scan_resume_unblocks():
    rows = [(1, "/videos/1.mp4"), (2, "/videos/2.mp4")]
    worker, patches = _make_worker(rows=rows)
    try:
        worker.pause()
        assert worker.is_paused()
        # 暂停期间自动扫描不投递、不刷新扫描时间
        assert worker.submit_missing() == 0
        assert worker._last_scan_at is None

        worker.resume()
        assert not worker.is_paused()
        assert worker.submit_missing() == 2
    finally:
        for p in patches:
            p.stop()


def test_sprite_retry_failed_resets_and_requeues():
    worker, patches = _make_worker()
    try:
        worker._fail_counts[7] = 3
        worker._last_errors[7] = "boom"
        queued = worker.retry_failed()
        assert queued == 1
        assert worker._fail_counts == {}
        assert worker._last_errors == {}
        assert worker._pool.calls == [(7,)]
    finally:
        for p in patches:
            p.stop()


# ── 门面：真实 count 查询口径 ────────────────────────────────────────


def test_queue_status_uses_real_counts():
    session = _FakeSession(count_values=[10, 2, 40])  # 缩略图缺失 / 超上限 / 视频总数
    with tempfile.TemporaryDirectory() as tmp, patch.object(
        mq, "SessionLocal", lambda: session
    ), patch.object(sprite_mod, "SPRITE_FOLDER", Path(tmp)):
        queue = MediaAssetQueue()
        status = queue.status()

    assert status["thumbnails"]["missing"] == 10
    assert status["thumbnails"]["failed_permanent"] == 2
    # 雪碧图待生成 = 总数 − 已有；新 worker 内存集合为空，差集取 40
    assert status["sprites"]["missing"] == 40
    for section in ("thumbnails", "sprites"):
        assert set(status[section]) == {
            "queued", "inflight", "succeeded", "failed", "missing",
            "failed_permanent", "paused", "last_scan_at", "last_error",
        }


# ── 路由层：冻结契约 ─────────────────────────────────────────────────


class _FakeQueue:
    def __init__(self):
        self.calls: list[tuple] = []

    def status(self):
        return {
            "thumbnails": {"queued": 0, "inflight": 0, "succeeded": 0, "failed": 0,
                           "missing": 10, "failed_permanent": 2, "paused": False,
                           "last_scan_at": None, "last_error": None},
            "sprites": {"queued": 0, "inflight": 0, "succeeded": 0, "failed": 0,
                        "missing": 40, "failed_permanent": 1, "paused": False,
                        "last_scan_at": None, "last_error": None},
        }

    def pause(self, kind):
        self.calls.append(("pause", kind))

    def resume(self, kind):
        self.calls.append(("resume", kind))

    def retry(self, kind, limit=None):
        self.calls.append(("retry", kind, limit))
        return 3


def _admin_client():
    client = TestClient(app)
    app.dependency_overrides[require_admin] = lambda: SimpleNamespace(
        id=1, username="admin", role="admin"
    )
    return client


def test_retry_thumbnails_picks_abandoned_and_resets():
    """缩略图 retry：只挑超上限的视频，清零计数后直投（不经过暂停闸门）。"""
    session = _FakeSession(rows=[(7,)])
    submitted: list[list[int]] = []
    thumb = SimpleNamespace(submit=lambda ids: submitted.append(list(ids)) or len(ids))
    with patch.object(mq, "SessionLocal", lambda: session):
        queue = MediaAssetQueue()
        queue._thumb = thumb
        queued = queue._retry_thumbnails(None)
    assert queued == 1
    assert submitted == [[7]]


def test_route_status_contract():
    fake = _FakeQueue()
    client = _admin_client()
    try:
        with patch.object(mq, "get_media_asset_queue", lambda: fake):
            resp = client.get("/api/admin/media-assets/status")
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) == {"thumbnails", "sprites"}
        assert body["thumbnails"]["missing"] == 10
        assert body["sprites"]["failed_permanent"] == 1
    finally:
        app.dependency_overrides.pop(require_admin, None)


def test_route_pause_resume_retry_contract():
    fake = _FakeQueue()
    client = _admin_client()
    try:
        with patch.object(mq, "get_media_asset_queue", lambda: fake):
            resp = client.post("/api/admin/media-assets/pause", json={"kind": "all"})
            assert resp.status_code == 200
            assert resp.json()["ok"] is True
            assert "status" in resp.json()

            resp = client.post("/api/admin/media-assets/resume", json={"kind": "sprites"})
            assert resp.status_code == 200

            resp = client.post(
                "/api/admin/media-assets/retry", json={"kind": "thumbnails", "limit": 10}
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["ok"] is True
            assert body["queued"] == 3
            assert "status" in body
        assert ("pause", "all") in fake.calls
        assert ("resume", "sprites") in fake.calls
        assert ("retry", "thumbnails", 10) in fake.calls
    finally:
        app.dependency_overrides.pop(require_admin, None)


def test_route_rejects_invalid_kind():
    fake = _FakeQueue()
    client = _admin_client()
    try:
        with patch.object(mq, "get_media_asset_queue", lambda: fake):
            resp = client.post("/api/admin/media-assets/pause", json={"kind": "video"})
        assert resp.status_code == 400
        assert fake.calls == []
    finally:
        app.dependency_overrides.pop(require_admin, None)


def test_route_rejects_invalid_limit():
    fake = _FakeQueue()
    client = _admin_client()
    try:
        with patch.object(mq, "get_media_asset_queue", lambda: fake):
            resp = client.post("/api/admin/media-assets/retry", json={"kind": "all", "limit": 0})
        assert resp.status_code == 400
    finally:
        app.dependency_overrides.pop(require_admin, None)
