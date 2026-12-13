"""缩略图 / 雪碧图统一后台任务治理。

## 为什么有这一层

`thumbnail_worker` 已经是进程内线程池 worker，但缺「暂停/继续」和统一的
待生成 / 失败 / 超上限统计；雪碧图原来只有请求时按需生成，外加 main 里一个
慢节奏的后台循环，没有队列、去重、失败计数和可观测性。

这一层把两类素材收敛到同一个管理入口（前端契约见 admin 路由
`/api/admin/media-assets/*`）：

- **缩略图**：包装现有 `ThumbnailWorker`。失败计数沿用 videos 表既有字段
  （`thumbnail_attempts` / `thumbnail_failed_at`），不重复造一套。
- **雪碧图**：videos 表没有对应列，按约束**不做数据库迁移**，失败次数和
  最近错误原因只记在进程内存里；重启后由下一轮自动扫描重新发现缺失项，
  雪碧图本身幂等，重生成没有副作用。

## 计数口径

`missing`（待生成）和 `failed_permanent`（已放弃 / 超上限）必须是查库算出来
的真实 count，不能靠队列长度估算。缩略图走带 WHERE 条件的 `count(*)`；
雪碧图没有 DB 列，用「视频总数 − 已有雪碧图元数据文件数」算差集（目录列举
是 O(文件数)，不是全表扫对象）。
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import or_

from app.database import SessionLocal
from app.models import Video
from sqlalchemy.orm import Session
from app.services import sprite
from app.services.sprite import generate_sprite, has_sprite
from app.services.thumbnail_worker import (
    MAX_THUMBNAIL_ATTEMPTS,
    get_thumbnail_worker,
)
from app.utils.files import resolve_media_path

logger = logging.getLogger(__name__)

# ── 雪碧图 worker 节奏参数 ──────────────────────────────────────────────
# 雪碧图要抽多帧再拼图，比单帧缩略图重得多，并发和每轮上限都压低一档，
# 避免后台任务把磁盘/CPU 打满影响在线播放。
SPRITE_WORKERS = 2
SPRITE_AUTO_SCAN_INTERVAL_SECONDS = 300
SPRITE_MAX_BATCH_PER_SCAN = 50
SPRITE_MAX_INFLIGHT = 100
# 与缩略图对齐：同一个视频最多自动重试 3 次，超上限转人工 retry。
SPRITE_MAX_ATTEMPTS = 3

# retry 接口一次最多重新排队多少个，防止误操作一把全量重跑 ffmpeg。
DEFAULT_RETRY_LIMIT = 500


class SpriteWorker:
    """与 ThumbnailWorker 同构的雪碧图后台 worker。

    进程内单例由 `MediaAssetQueue` 持有；测试里可以直接 new 一个干净实例。
    """

    def __init__(self, workers: int = SPRITE_WORKERS) -> None:
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="sprite")
        self._lock = threading.Lock()
        # 排队 / 在跑的 video_id，用于跨投递去重。
        self._inflight: set[int] = set()
        # 内存失败计数：video_id -> 累计失败次数；videos 表无对应列，不做迁移。
        self._fail_counts: dict[int, int] = {}
        # 内存最近失败原因，便于管理端定位坏文件。
        self._last_errors: dict[int, str] = {}
        # 本进程已知「已有雪碧图」的 video_id 集合。启动时从雪碧图目录列举一次，
        # 之后成功生成的实时补进来。
        self._generated: set[int] = set()
        self._generated_loaded = False

        self._queued = 0
        self._succeeded = 0
        self._failed = 0
        self._last_scan_at: float | None = None
        self._last_error: str | None = None

        self._paused = threading.Event()
        self._stop = threading.Event()
        self._scanner: threading.Thread | None = None

    # ── 对外接口 ──────────────────────────────────────────────────

    def submit(self, video_ids: list[int]) -> int:
        """投递一批 video_id，返回真正新入队的数量（去重后）。"""
        if not video_ids:
            return 0

        with self._lock:
            room = SPRITE_MAX_INFLIGHT - len(self._inflight)
            if room <= 0:
                return 0
            fresh = [vid for vid in video_ids[:room] if vid not in self._inflight]
            self._inflight.update(fresh)
            self._queued += len(fresh)

        for vid in fresh:
            self._pool.submit(self._run_one, vid)
        return len(fresh)

    def submit_missing(self, limit: int = SPRITE_MAX_BATCH_PER_SCAN) -> int:
        """扫库，把缺雪碧图的视频投进队列。返回新入队数量。"""
        # 暂停期间不扫库、不投递；显式 retry 走 submit()，可以绕过这个闸门。
        if self._paused.is_set():
            return 0

        self._ensure_generated_loaded()
        db = SessionLocal()
        try:
            # has_sprite 是文件系统判断，SQL 表达不了：先按 duration 非空捞一批
            # 候选（投影两列、带 LIMIT），再在 Python 里做文件存在性过滤。
            rows = (
                db.query(Video.id, Video.filepath)
                .filter(Video.duration.isnot(None))
                .order_by(Video.sort_key, Video.id)
                .limit(max(limit * 40, 200))
                .all()
            )
            candidates: list[int] = []
            for vid, _filepath in rows:
                if len(candidates) >= limit:
                    break
                if vid in self._inflight or vid in self._generated:
                    continue
                if has_sprite(vid):
                    continue
                candidates.append(vid)
            self._last_scan_at = time.time()
        except Exception as exc:  # noqa: BLE001 - 扫描失败不该拖垮调用方
            self._last_error = f"扫描失败: {exc}"
            logger.exception("扫描缺失雪碧图失败")
            return 0
        finally:
            db.close()

        return self.submit(candidates)

    def retry_failed(self, limit: int | None = None) -> int:
        """把记录在内存里失败过的视频清零计数并重新排队。返回新入队数量。"""
        with self._lock:
            candidates = [vid for vid in self._fail_counts if vid not in self._inflight]
            if limit is not None:
                candidates = candidates[:limit]
            for vid in candidates:
                self._fail_counts.pop(vid, None)
                self._last_errors.pop(vid, None)
        return self.submit(candidates)

    def pause(self) -> None:
        """暂停自动补齐：之后的自动扫描不再投递新任务，在途任务继续跑完。"""
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    def is_paused(self) -> bool:
        return self._paused.is_set()

    def start_auto_scan(self) -> None:
        """启动后台扫描线程：启动稍候先扫一次，之后按固定间隔巡检。"""
        if self._scanner is not None:
            return

        def _loop() -> None:
            # 启动先等一下，别和 uvicorn 启动流程抢数据库连接。
            if self._stop.wait(10):
                return
            while not self._stop.is_set():
                if not self._paused.is_set():
                    try:
                        self.submit_missing()
                    except Exception:  # noqa: BLE001
                        logger.exception("雪碧图自动补齐扫描失败")
                # 用 wait 而不是 sleep：shutdown / resume 都能更快响应。
                if self._stop.wait(SPRITE_AUTO_SCAN_INTERVAL_SECONDS):
                    return

        self._scanner = threading.Thread(target=_loop, name="sprite-scanner", daemon=True)
        self._scanner.start()

    def shutdown(self, wait: bool = False) -> None:
        self._stop.set()
        self._pool.shutdown(wait=wait)

    def status(self, missing: int, failed_permanent: int) -> dict:
        """组装对外状态。missing / failed_permanent 由 facade 查库后传入。"""
        with self._lock:
            return {
                "queued": self._queued,
                "inflight": len(self._inflight),
                "succeeded": self._succeeded,
                "failed": self._failed,
                "missing": missing,
                "failed_permanent": failed_permanent,
                "paused": self._paused.is_set(),
                "last_scan_at": self._last_scan_at,
                "last_error": self._last_error,
            }

    def generated_count(self) -> int:
        self._ensure_generated_loaded()
        return len(self._generated)

    # ── 内部 ──────────────────────────────────────────────────

    def _ensure_generated_loaded(self) -> None:
        if self._generated_loaded:
            return
        self._generated_loaded = True
        try:
            for meta_path in sprite.SPRITE_FOLDER.glob("*.json"):
                try:
                    self._generated.add(int(meta_path.stem))
                except ValueError:
                    continue
        except OSError:
            logger.warning("列举雪碧图目录失败", exc_info=True)

    def _record_failure(self, video_id: int, reason: str) -> None:
        reason = (reason or "未知错误")[:300]
        with self._lock:
            self._fail_counts[video_id] = self._fail_counts.get(video_id, 0) + 1
            self._last_errors[video_id] = reason
            self._failed += 1
            self._last_error = f"video_id={video_id}: {reason[:200]}"

    def _run_one(self, video_id: int) -> None:
        """生成单个雪碧图。事务不跨越 ffmpeg，口径与缩略图 worker 一致：

            短事务读 filepath → 关连接 → 跑 ffmpeg → 内存记账
        """
        try:
            db = SessionLocal()
            try:
                row = db.query(Video.filepath).filter(Video.id == video_id).first()
                if row is None:
                    return
                # 排队期间可能已经被别的通道生成好了，不重复跑。
                if has_sprite(video_id):
                    return
                filepath = row.filepath
            finally:
                db.close()

            path = str(resolve_media_path(filepath))
            meta = generate_sprite(path, video_id)
            if not meta:
                self._record_failure(
                    video_id, "雪碧图生成返回空（ffmpeg 失败、时长无法识别或超时）"
                )
                return

            with self._lock:
                self._generated.add(video_id)
                self._fail_counts.pop(video_id, None)
                self._last_errors.pop(video_id, None)
                self._succeeded += 1
        except Exception as exc:  # noqa: BLE001
            self._record_failure(video_id, str(exc))
        finally:
            with self._lock:
                self._inflight.discard(video_id)


# ── 统一门面 ──────────────────────────────────────────────────────────


class MediaAssetQueue:
    """缩略图 / 雪碧图队列的统一管理入口。"""

    def __init__(self) -> None:
        self._thumb = get_thumbnail_worker()
        self._sprite = SpriteWorker()

    # ── 查库计数（真实 count，不在 Python 里捞全表对象） ──

    @staticmethod
    def _count_thumb_missing(db: Session) -> int:
        return int(
            db.query(Video.id)
            .filter(or_(Video.thumbnail.is_(None), Video.thumbnail == ""))
            .count()
        )

    @staticmethod
    def _count_thumb_failed_permanent(db: Session) -> int:
        return int(
            db.query(Video.id)
            .filter(or_(Video.thumbnail.is_(None), Video.thumbnail == ""))
            .filter(Video.thumbnail_attempts >= MAX_THUMBNAIL_ATTEMPTS)
            .count()
        )

    @staticmethod
    def _count_sprite_candidates(db: Session) -> int:
        # 雪碧图候选池与 submit_missing 对齐：只算 duration 非空的视频，
        # 避免把无法抽帧的条目也算进待生成，造成 missing 虚高。
        return int(
            db.query(Video.id).filter(Video.duration.isnot(None)).count()
        )

    def status(self) -> dict:
        db = SessionLocal()
        try:
            thumb_missing = self._count_thumb_missing(db)
            thumb_failed_permanent = self._count_thumb_failed_permanent(db)
            sprite_candidates = self._count_sprite_candidates(db)
        finally:
            db.close()

        thumb_status = self._thumb.status()
        thumb_status.update(
            {
                "missing": thumb_missing,
                "failed_permanent": thumb_failed_permanent,
                "paused": self._thumb.is_paused(),
            }
        )

        # 雪碧图没有 DB 列：待生成 = 可抽帧候选数 − 已有雪碧图元数据文件数。
        sprite_missing = max(0, sprite_candidates - self._sprite.generated_count())
        sprite_failed_permanent = sum(
            1 for n in self._sprite._fail_counts.values() if n >= SPRITE_MAX_ATTEMPTS
        )
        sprite_status = self._sprite.status(
            missing=sprite_missing, failed_permanent=sprite_failed_permanent
        )
        return {"thumbnails": thumb_status, "sprites": sprite_status}

    def pause(self, kind: str) -> None:
        if kind in ("thumbnails", "all"):
            self._thumb.pause()
        if kind in ("sprites", "all"):
            self._sprite.pause()

    def resume(self, kind: str) -> None:
        if kind in ("thumbnails", "all"):
            self._thumb.resume()
        if kind in ("sprites", "all"):
            self._sprite.resume()

    def retry(self, kind: str, limit: int | None = None) -> int:
        """重新排队失败 / 超上限的素材，返回实际新入队数量。"""
        queued = 0
        if kind in ("thumbnails", "all"):
            queued += self._retry_thumbnails(limit)
        if kind in ("sprites", "all"):
            queued += self._sprite.retry_failed(limit)
        return queued

    def _retry_thumbnails(self, limit: int | None) -> int:
        cap = limit or DEFAULT_RETRY_LIMIT
        db = SessionLocal()
        try:
            rows = (
                db.query(Video.id)
                .filter(or_(Video.thumbnail.is_(None), Video.thumbnail == ""))
                .filter(Video.thumbnail_attempts >= MAX_THUMBNAIL_ATTEMPTS)
                .limit(cap)
                .all()
            )
            ids = [row[0] for row in rows]
            if ids:
                # 清零失败计数：否则重新投递后下一轮扫描又会被上限挡掉。
                db.query(Video).filter(Video.id.in_(ids)).update(
                    {"thumbnail_attempts": 0, "thumbnail_failed_at": None},
                    synchronize_session=False,
                )
                db.commit()
        finally:
            db.close()
        return self._thumb.submit(ids)

    def start_auto_scan(self) -> None:
        """供 lifespan 调用：雪碧图后台扫描线程随服务启动。"""
        self._sprite.start_auto_scan()


_queue: MediaAssetQueue | None = None
_queue_lock = threading.Lock()


def get_media_asset_queue() -> MediaAssetQueue:
    """取进程级单例。第一次调用时创建。"""
    global _queue
    if _queue is None:
        with _queue_lock:
            if _queue is None:
                _queue = MediaAssetQueue()
    return _queue
