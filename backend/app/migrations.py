"""Schema 演进（幂等）。

PostgreSQL 是 3.0 的主库：
- pgvector 存字幕片段向量，HNSW 索引做近似最近邻，取代 SQLite 全表暴力扫描
- pg_trgm 做中文三元组模糊匹配，取代对中文无效的 FTS5 默认分词

SQLite 分支仅用于历史库回滚，不再新增能力。
"""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.database import Base, settings
from app.tables import CONTENT_CHUNKS, content_chunks_ddl, content_chunks_history_ddl

logger = logging.getLogger(__name__)


def _safe_dim() -> int:
    dim = int(settings.embedding_dim)
    if dim <= 0 or dim > 8192:
        raise ValueError(f"embedding_dim 非法: {dim}")
    return dim


def _claim_legacy_ownership(conn) -> None:
    """把多用户改造之前的数据归给 owner，并保证系统里有管理员。

    3.0 之前的表要么没有 user_id（watch_history），要么有但一直是 NULL。
    如果不做归属，改成按 user_id 过滤后 owner 自己的历史数据会全部消失。

    owner 的选取顺序：
    1. ADMIN_USERNAMES 白名单里第一个真实存在的账号
    2. 最早创建的非占位账号（username != 'local'）
    3. 最早创建的任何账号
    """
    rows = conn.execute(text("SELECT id, username, role FROM users ORDER BY id")).fetchall()
    if not rows:
        return

    admins = {name.strip().lower() for name in (settings.admin_usernames or "").split(",") if name.strip()}
    owner_id = None
    for row in rows:
        if row[1] and row[1].lower() in admins:
            owner_id = row[0]
            break
    if owner_id is None:
        for row in rows:
            if row[1] != "local":
                owner_id = row[0]
                break
    if owner_id is None:
        owner_id = rows[0][0]

    # 保证至少有一个管理员，否则升级后管理端没人能进
    has_admin = conn.execute(text("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1")).first()
    if not has_admin:
        conn.execute(
            text("UPDATE users SET role = 'admin' WHERE id = :uid"), {"uid": owner_id}
        )
        logger.info("已将用户 id=%s 提升为管理员", owner_id)

    # 历史数据归属：这些表都要按 user_id 过滤，不能再把 NULL 当公共数据。
    for table, column in (
        ("watch_events", "user_id"),
        ("watch_history", "user_id"),
        ("learning_goals", "user_id"),
        ("learning_paths", "user_id"),
        ("agent_runs", "user_id"),
        ("chat_sessions", "user_id"),
        ("memory_items", "user_id"),
    ):
        try:
            result = conn.execute(
                text(f"UPDATE {table} SET {column} = :uid WHERE {column} IS NULL"),
                {"uid": owner_id},
            )
            if result.rowcount:
                logger.info("归属历史数据 %s.%s: %s 行 -> 用户 %s", table, column, result.rowcount, owner_id)
        except Exception as exc:
            logger.debug("归属 %s 失败（表或列可能不存在）: %s", table, exc)

    # 归属完成后收紧约束。只处理业务上必须有 owner 的表：
    # notes 的 shared 笔记必须允许 NULL，chat_sessions/memory_items 暂不收紧，
    # 避免把历史空值直接变成升级失败。
    for table in ("learning_goals", "learning_paths", "agent_runs"):
        try:
            conn.execute(text(f"ALTER TABLE {table} ALTER COLUMN user_id SET NOT NULL"))
        except Exception as exc:
            logger.warning("设置 %s.user_id NOT NULL 失败（可能仍有空归属）: %s", table, exc)


def _ensure_note_surface(conn) -> None:
    """notes 表补 surface（sticky / md）。create_all 不会给旧表加列。"""
    conn.execute(
        text(
            "ALTER TABLE IF EXISTS notes ADD COLUMN IF NOT EXISTS "
            "surface VARCHAR(20) NOT NULL DEFAULT 'md'"
        )
    )
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_notes_surface ON notes (surface)"))


def _ensure_memory_governance(conn) -> None:
    """记忆治理字段。

    create_all 只建缺失的表，不会给已存在的 memory_items 加列。
    旧库升级后如果没有 status，召回过滤会直接报列不存在，所以这里必须
    显式补列；默认 confirmed 是为了让升级前已经生效的记忆继续可用，
    新自动提取的条目由代码显式写 pending。
    """
    conn.execute(
        text(
            "ALTER TABLE IF EXISTS memory_items ADD COLUMN IF NOT EXISTS "
            "status VARCHAR(16) NOT NULL DEFAULT 'confirmed'"
        )
    )
    conn.execute(
        text(
            "ALTER TABLE IF EXISTS memory_items ADD COLUMN IF NOT EXISTS "
            "source_session_id VARCHAR(64)"
        )
    )
    conn.execute(
        text(
            "ALTER TABLE IF EXISTS memory_items ADD COLUMN IF NOT EXISTS "
            "source_message_id VARCHAR(64)"
        )
    )
    conn.execute(
        text(
            "ALTER TABLE IF EXISTS memory_items ADD COLUMN IF NOT EXISTS "
            "reviewed_at TIMESTAMP"
        )
    )
    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_memory_items_user_status "
            "ON memory_items (user_id, status)"
        )
    )


def _ensure_interview_generation_cache(conn) -> None:
    """面试出题缓存/版本字段（create_all 不会给旧表加列；Lite 也走这里）。"""
    for statement in (
        "ALTER TABLE IF EXISTS interview_plan_jobs ADD COLUMN IF NOT EXISTS input_hash VARCHAR(64)",
        "ALTER TABLE IF EXISTS interview_plan_jobs ADD COLUMN IF NOT EXISTS prompt_version VARCHAR(48)",
        "ALTER TABLE IF EXISTS interview_plan_jobs ADD COLUMN IF NOT EXISTS result_version VARCHAR(24)",
        "ALTER TABLE IF EXISTS interview_plan_jobs ADD COLUMN IF NOT EXISTS cache_hit BOOLEAN NOT NULL DEFAULT false",
        "ALTER TABLE IF EXISTS interview_plan_jobs ADD COLUMN IF NOT EXISTS reused_from_job_id VARCHAR(64)",
    ):
        conn.execute(text(statement))
    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_system_event_logs_category_created "
            "ON system_event_logs (category, created_at)"
        )
    )
    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_system_event_logs_entity "
            "ON system_event_logs (entity_type, entity_id, created_at)"
        )
    )
    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_system_event_logs_user_created "
            "ON system_event_logs (user_id, created_at)"
        )
    )


def upgrade_postgres_lite(engine) -> None:
    """P2 Lite 的 PostgreSQL 自举：只用普通 OLTP 表，不装 pgvector。

    Lite 跑在共享 2G PG 的独立 database（db_p2）上，和 P1/P3/P4 共用实例。
    这里刻意不做三件事：
    1. 不执行 CREATE EXTENSION vector / pg_trgm；
    2. 不创建 content_chunks / content_chunks_history；
    3. 不跑需要 DDL 锁的向量表迁移。
    业务表本身由 Base.metadata.create_all 建，视频表保留但为空，方便同一套
    ORM 模型在 future 版本兼容；没有向量列，也就没有 HNSW 索引常驻内存。
    """
    from app import models  # noqa: F401  确保 metadata 已注册

    with engine.begin() as conn:
        # 只做一次轻量锁超时保护，避免共享实例上被别的项目长事务拖住。
        conn.execute(text("SET LOCAL lock_timeout = '20s'"))

    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '20s'"))
        _ensure_note_surface(conn)
        _ensure_memory_governance(conn)
        _ensure_interview_generation_cache(conn)
    logger.info("P2 Lite PostgreSQL schema 就绪（无 pgvector / 无 content_chunks）")


def upgrade_postgres(engine) -> None:
    """建扩展、建表、建索引。可重复执行。"""
    from app import models  # noqa: F401  确保 metadata 已注册

    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))

    Base.metadata.create_all(bind=engine)

    # create_all 只补缺失的表，不会给已存在的表加列。
    # 多用户字段必须显式 ALTER，否则 upgrade 到新版后隔离条件会直接报列不存在。
    with engine.begin() as conn:
        # ---- users：角色 / 令牌版本 / 启停 ----
        for statement in (
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR(20) NOT NULL DEFAULT 'member'",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT true",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP",
        ):
            conn.execute(text(statement))

        # ---- notes：前端功能面 ----
        _ensure_note_surface(conn)
        # ---- memory_items：确认状态 / 来源 / 复核时间 ----
        _ensure_memory_governance(conn)
        # ---- interview_plan_jobs：出题缓存/版本字段 + system_event_logs 索引 ----
        _ensure_interview_generation_cache(conn)

        conn.execute(
            text("ALTER TABLE watch_history ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)")
        )
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_watch_history_user ON watch_history (user_id, watched_at DESC)")
        )
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_watch_events_user_time ON watch_events (user_id, occurred_at DESC)")
        )
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_chat_sessions_user ON chat_sessions (user_id, updated_at DESC)")
        )

        # 大表让 autovacuum 更积极地更新统计信息。
        # 实测踩过：subtitle_segments 有 359 万行，但 last_analyze 一直是 NULL，
        # n_live_tup 显示 0 —— 规划器以为这是张空表，会选错连接方式。
        # 默认阈值是 0.1 × 行数，批量导入 359 万行要再改 36 万次才触发一次分析。
        # 修完手动 ANALYZE 只花 274ms，说明成本极低，没必要省。
        for table, analyze_scale in (
            ("subtitle_segments", 0.02),
            (CONTENT_CHUNKS.name, 0.02),
            ("videos", 0.05),
        ):
            try:
                conn.execute(
                    text(
                        f"ALTER TABLE {table} SET ("
                        f"autovacuum_analyze_scale_factor = {analyze_scale}, "
                        f"autovacuum_analyze_threshold = 1000, "
                        f"autovacuum_vacuum_scale_factor = {analyze_scale * 2})"
                    )
                )
            except Exception as exc:
                logger.debug("设置 %s 的 autovacuum 参数失败（表可能尚不存在）: %s", table, exc)

        _claim_legacy_ownership(conn)

    dim = _safe_dim()
    with engine.begin() as conn:
        # DDL 要拿表的排他锁，而 ALTER TABLE 会排在任何长事务后面。
        # 不给超时的话，只要有人攥着 videos 的读事务（比如缩略图线程
        # 把 ffmpeg 夹在 SELECT 和 commit 之间），这里就会无限等待 ——
        # 后端卡在「初始化 schema」，healthcheck 一直失败，整站 502。
        # 实际发生过：等了 12 分钟，只能人工 kill 会话。
        #
        # 20 秒足够跨过正常的短事务；超时直接报错，比无声卡死好诊断。
        conn.execute(text("SET LOCAL lock_timeout = '20s'"))
        # content_chunks 的 DDL 在 app/tables.py 定义，
        # 建表脚本 scripts/build_content_chunks.py 也用同一份。
        #
        # 之前它只在那个脚本里建：新部署（没跑过脚本）一上来检索就查不存在的表，
        # 报错还会被 lexical 的 except 吞成「降级为纯语义检索」。
        for statement in content_chunks_ddl(dim):
            conn.execute(text(statement))

        # 旧库的 content_chunks 没有 vector_version；带默认值加列在 PG 11+
        # 是元数据操作，不会重写 6 万行。存量统一视为 1.0.0 legacy。
        conn.execute(
            text(
                "ALTER TABLE content_chunks ADD COLUMN IF NOT EXISTS "
                "vector_version TEXT NOT NULL DEFAULT '1.0.0'"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_content_chunks_vector_version "
                "ON content_chunks (vector_version)"
            )
        )
        for statement in content_chunks_history_ddl(dim):
            conn.execute(text(statement))

        # 中文模糊检索：pg_trgm 的 GIN 索引支持 ILIKE '%词%' 走索引
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_subtitle_segments_text_trgm
                ON subtitle_segments USING gin (text gin_trgm_ops)
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_videos_title_trgm
                ON videos USING gin (title gin_trgm_ops)
                """
            )
        )

        # 语义块索引标记（见 models.Video.chunk_indexed_at 的注释）
        conn.execute(
            text("ALTER TABLE videos ADD COLUMN IF NOT EXISTS chunk_indexed_at TIMESTAMP")
        )

        # 缩略图失败计数（见 models.Video.thumbnail_attempts 的注释）
        # PG 11+ 带默认值加列是瞬时操作，不会重写表
        conn.execute(
            text(
                "ALTER TABLE videos ADD COLUMN IF NOT EXISTS "
                "thumbnail_attempts INTEGER NOT NULL DEFAULT 0"
            )
        )
        conn.execute(
            text("ALTER TABLE videos ADD COLUMN IF NOT EXISTS thumbnail_failed_at TIMESTAMP")
        )

        # 只补总结标记：旧库没有这列，worker 启动时补上。
        conn.execute(
            text(
                "ALTER TABLE ai_jobs ADD COLUMN IF NOT EXISTS "
                "summary_only BOOLEAN NOT NULL DEFAULT false"
            )
        )

        # 业务查询索引
        # 注意：ix_videos_favorite 已由 Alembic 迁移删除，这里不要再补建。
        # 它和 ix_videos_is_favorite 功能重叠，且 pg_stat 显示从未被扫描。
        for statement in (
            "CREATE INDEX IF NOT EXISTS ix_videos_category_sort ON videos (category_id, sort_key)",
            "CREATE INDEX IF NOT EXISTS ix_watch_history_video_watched ON watch_history (video_id, watched_at DESC)",
            "CREATE INDEX IF NOT EXISTS ix_subtitle_segments_video_index ON subtitle_segments (video_id, segment_index)",
            "CREATE INDEX IF NOT EXISTS ix_ai_jobs_status_created ON ai_jobs (status, created_at DESC)",
        ):
            try:
                conn.execute(text(statement))
            except Exception:
                logger.debug("索引已存在或创建失败: %s", statement)

    logger.info("PostgreSQL schema 就绪（pgvector dim=%s）", dim)


def upgrade_sqlite_legacy(engine) -> None:
    """历史 SQLite 库的兼容迁移，仅在回滚场景使用。

    保留原有 PRAGMA 与手写 ALTER 逻辑，保证旧库仍能启动。
    """
    if not settings.database_url.startswith("sqlite"):
        return

    with engine.begin() as connection:
        video_columns = {
            row[1] for row in connection.exec_driver_sql("PRAGMA table_info(videos)").fetchall()
        }
        for column_name, column_sql in (
            ("sort_key", "TEXT"),
            ("is_favorite", "BOOLEAN DEFAULT 0"),
            ("favorited_at", "DATETIME"),
        ):
            if column_name not in video_columns:
                connection.exec_driver_sql(f"ALTER TABLE videos ADD COLUMN {column_name} {column_sql}")

        for statement in (
            "CREATE INDEX IF NOT EXISTS ix_videos_category_sort ON videos(category_id, sort_key)",
            "CREATE INDEX IF NOT EXISTS ix_watch_history_video_watched ON watch_history(video_id, watched_at)",
            "CREATE INDEX IF NOT EXISTS ix_subtitle_segments_video_index ON subtitle_segments(video_id, segment_index)",
            "CREATE INDEX IF NOT EXISTS ix_ai_jobs_status_created ON ai_jobs(status, created_at)",
        ):
            connection.exec_driver_sql(statement)

        connection.exec_driver_sql(
            """
            CREATE TABLE IF NOT EXISTS user_video_favorites (
                user_id INTEGER NOT NULL,
                video_id INTEGER NOT NULL,
                favorited_at DATETIME NOT NULL,
                PRIMARY KEY (user_id, video_id)
            )
            """
        )
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_user_video_favorites_video "
            "ON user_video_favorites (video_id)"
        )
        connection.exec_driver_sql(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at DATETIME
            )
            """
        )

        memory_columns = {
            row[1] for row in connection.exec_driver_sql("PRAGMA table_info(memory_items)").fetchall()
        }
        for column_name, column_sql in (
            ("status", "TEXT NOT NULL DEFAULT 'confirmed'"),
            ("source_session_id", "TEXT"),
            ("source_message_id", "TEXT"),
            ("reviewed_at", "DATETIME"),
        ):
            if memory_columns and column_name not in memory_columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE memory_items ADD COLUMN {column_name} {column_sql}"
                )
        if memory_columns:
            connection.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_memory_items_user_status "
                "ON memory_items (user_id, status)"
            )

        ai_job_columns = {
            row[1] for row in connection.exec_driver_sql("PRAGMA table_info(ai_jobs)").fetchall()
        }
        for column_name, column_sql in (
            ("cpu_threads", "INTEGER"),
            ("compute_type", "TEXT"),
            ("beam_size", "INTEGER"),
            ("best_of", "INTEGER"),
            ("temperature", "FLOAT"),
            ("vad_filter", "BOOLEAN"),
            ("device_type", "TEXT"),
            ("subtitle_correction_enabled", "BOOLEAN"),
            ("subtitle_correction_scope", "TEXT"),
            ("subtitle_correction_prompt", "TEXT"),
            ("whisper_engine", "TEXT"),
            ("summary_only", "BOOLEAN NOT NULL DEFAULT 0"),
        ):
            if column_name not in ai_job_columns:
                connection.exec_driver_sql(f"ALTER TABLE ai_jobs ADD COLUMN {column_name} {column_sql}")

        # FTS5 保留：SQLite 回滚场景下旧检索仍可用
        try:
            connection.exec_driver_sql(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS subtitle_segments_fts
                USING fts5(text, content='subtitle_segments', content_rowid='id')
                """
            )
            connection.exec_driver_sql(
                """
                CREATE TRIGGER IF NOT EXISTS subtitle_segments_ai AFTER INSERT ON subtitle_segments BEGIN
                    INSERT INTO subtitle_segments_fts(rowid, text) VALUES (new.id, new.text);
                END
                """
            )
            connection.exec_driver_sql(
                """
                CREATE TRIGGER IF NOT EXISTS subtitle_segments_ad AFTER DELETE ON subtitle_segments BEGIN
                    INSERT INTO subtitle_segments_fts(subtitle_segments_fts, rowid, text)
                    VALUES ('delete', old.id, old.text);
                END
                """
            )
            connection.exec_driver_sql(
                """
                CREATE TRIGGER IF NOT EXISTS subtitle_segments_au AFTER UPDATE ON subtitle_segments BEGIN
                    INSERT INTO subtitle_segments_fts(subtitle_segments_fts, rowid, text)
                    VALUES ('delete', old.id, old.text);
                    INSERT INTO subtitle_segments_fts(rowid, text) VALUES (new.id, new.text);
                END
                """
            )
        except Exception:
            logger.warning("SQLite FTS5 不可用，模糊检索退回 LIKE")

        # 复合唯一索引：同名分类可存在于不同父级下
        try:
            for idx in connection.exec_driver_sql("PRAGMA index_list(categories)").fetchall():
                if idx[2]:
                    info = connection.exec_driver_sql(f"PRAGMA index_info({idx[1]})").fetchall()
                    if [row[2] for row in info] == ["name"]:
                        connection.exec_driver_sql(f"DROP INDEX IF EXISTS {idx[1]}")
            connection.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS uix_category_name_parent ON categories(name, parent_id)"
            )
        except Exception:
            logger.debug("categories 唯一索引调整跳过")

    logger.info("SQLite legacy schema 就绪")


def embedding_stats(engine) -> dict:
    """语义块向量覆盖率，供 /ready 使用。

    原来统计的是 segment_embeddings（碎片表），那张表已删除 ——
    它的 38% 覆盖率不代表检索坏了，只代表旧路径没人回填。
    """
    if not settings.is_postgres:
        return {"chunks": 0, "embedded": 0, "coverage": 0.0}

    with engine.connect() as conn:
        row = conn.execute(
            text(f"SELECT count(*), count(embedding) FROM {CONTENT_CHUNKS.name}")
        ).first()
    total = int(row[0] or 0) if row else 0
    embedded = int(row[1] or 0) if row else 0
    return {
        "chunks": total,
        "embedded": embedded,
        "coverage": round(embedded / total, 4) if total else 0.0,
    }
