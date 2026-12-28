"""Reference solution for Harbor task #16885.

社交内容平台跨模块功能演进：帖子编辑修订、三级可见性、关注关系、评论树深度、
互动切换、通知扇出与键集游标信息流。
"""
from __future__ import annotations

import math
import sqlite3
from typing import Any

VISIBILITIES = frozenset({"PUBLIC", "FOLLOWERS", "PRIVATE"})
REACTION_KINDS = frozenset({"LIKE", "LOVE", "HAHA"})
TARGET_TYPES = frozenset({"POST", "COMMENT"})
NOTIFICATION_KINDS = frozenset({"FOLLOW", "NEW_POST", "COMMENT", "REPLY", "REACTION"})

EDIT_WINDOW_SEC = 900.0
MAX_FOLLOWING = 500
MAX_BODY_LEN = 2000
MAX_COMMENT_LEN = 500
MAX_COMMENT_DEPTH = 2
FEED_PAGE_DEFAULT = 20
FEED_PAGE_MAX = 50
CURSOR_SEPARATOR = "|"

NOTIF_FOLLOW = "FOLLOW"
NOTIF_NEW_POST = "NEW_POST"
NOTIF_COMMENT = "COMMENT"
NOTIF_REPLY = "REPLY"
NOTIF_REACTION = "REACTION"

TARGET_USER = "USER"
TARGET_POST = "POST"
TARGET_COMMENT = "COMMENT"

REACTION_ADDED = "ADDED"
REACTION_CHANGED = "CHANGED"
REACTION_REMOVED = "REMOVED"

POST_KEYS = ("post_id", "author_id", "body", "visibility", "created_at",
             "updated_at", "deleted_at", "edit_count")
NOTIFICATION_KEYS = ("id", "kind", "actor_id", "target_type", "target_id",
                     "created_at", "read_at")


class SocialError(Exception):
    """Base error for the social evolution service."""


class DuplicateHandle(SocialError):
    pass


class UnknownUser(SocialError):
    pass


class UnknownPost(SocialError):
    pass


class UnknownComment(SocialError):
    pass


class PostUnavailable(SocialError):
    pass


class Forbidden(SocialError):
    pass


class InvalidVisibility(SocialError):
    pass


class InvalidBody(SocialError):
    pass


class SelfFollow(SocialError):
    pass


class FollowLimitReached(SocialError):
    pass


class EditWindowExpired(SocialError):
    pass


class MaxDepthExceeded(SocialError):
    pass


class InvalidReactionKind(SocialError):
    pass


class DuplicatePost(SocialError):
    pass


class DuplicateComment(SocialError):
    pass


def _require_identifier(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _require_body(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        raise InvalidBody(value)
    if not (1 <= len(value) <= limit):
        raise InvalidBody(len(value))
    return value


def _require_finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _require_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    return value


def _require_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a bool")
    return value


def init_db(conn: sqlite3.Connection) -> None:
    """Create the 7 tables and 5 indexes idempotently, then commit."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users(
            user_id TEXT PRIMARY KEY,
            handle TEXT NOT NULL UNIQUE,
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS follows(
            follower_id TEXT NOT NULL,
            followee_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY (follower_id, followee_id)
        );
        CREATE TABLE IF NOT EXISTS posts(
            post_id TEXT PRIMARY KEY,
            author_id TEXT NOT NULL,
            body TEXT NOT NULL,
            visibility TEXT NOT NULL CHECK(visibility IN ('PUBLIC', 'FOLLOWERS', 'PRIVATE')),
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            deleted_at REAL,
            edit_count INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS post_revisions(
            post_id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            body TEXT NOT NULL,
            edited_at REAL NOT NULL,
            PRIMARY KEY (post_id, revision)
        );
        CREATE TABLE IF NOT EXISTS comments(
            comment_id TEXT PRIMARY KEY,
            post_id TEXT NOT NULL,
            author_id TEXT NOT NULL,
            parent_id TEXT,
            body TEXT NOT NULL,
            depth INTEGER NOT NULL DEFAULT 0 CHECK(depth >= 0),
            created_at REAL NOT NULL,
            deleted_at REAL
        );
        CREATE TABLE IF NOT EXISTS reactions(
            user_id TEXT NOT NULL,
            target_type TEXT NOT NULL CHECK(target_type IN ('POST', 'COMMENT')),
            target_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('LIKE', 'LOVE', 'HAHA')),
            created_at REAL NOT NULL,
            PRIMARY KEY (user_id, target_type, target_id)
        );
        CREATE TABLE IF NOT EXISTS notifications(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('FOLLOW', 'NEW_POST', 'COMMENT', 'REPLY', 'REACTION')),
            actor_id TEXT NOT NULL,
            target_type TEXT NOT NULL CHECK(target_type IN ('USER', 'POST', 'COMMENT')),
            target_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            read_at REAL
        );
        CREATE INDEX IF NOT EXISTS idx_posts_feed ON posts(created_at DESC, post_id DESC);
        CREATE INDEX IF NOT EXISTS idx_posts_author ON posts(author_id);
        CREATE INDEX IF NOT EXISTS idx_comments_post ON comments(post_id);
        CREATE INDEX IF NOT EXISTS idx_follows_followee ON follows(followee_id);
        CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, id);
        """
    )
    conn.commit()


def _require_user(conn: sqlite3.Connection, user_id: str) -> None:
    if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,)).fetchone() is None:
        raise UnknownUser(user_id)


def _notify(conn: sqlite3.Connection, user_id: str, kind: str, actor_id: str, target_type: str,
            target_id: str, at: float) -> None:
    if user_id == actor_id:
        return
    conn.execute(
        "INSERT INTO notifications(user_id, kind, actor_id, target_type, target_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, kind, actor_id, target_type, target_id, at),
    )


def _open_savepoint(conn: sqlite3.Connection) -> None:
    conn.execute("SAVEPOINT social_write")


def _commit_savepoint(conn: sqlite3.Connection) -> None:
    conn.execute("RELEASE SAVEPOINT social_write")
    conn.commit()


def _rollback_savepoint(conn: sqlite3.Connection) -> None:
    conn.execute("ROLLBACK TO SAVEPOINT social_write")
    conn.execute("RELEASE SAVEPOINT social_write")


def create_user(conn: sqlite3.Connection, user_id: str, handle: str, now: float = 0.0) -> str:
    user_id = _require_identifier(user_id, "user_id")
    handle = _require_identifier(handle, "handle")
    created_at = _require_finite(now, "now")
    if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,)).fetchone() is not None:
        raise DuplicateHandle(user_id)
    if conn.execute("SELECT 1 FROM users WHERE handle = ?", (handle,)).fetchone() is not None:
        raise DuplicateHandle(handle)
    conn.execute(
        "INSERT INTO users(user_id, handle, created_at) VALUES (?, ?, ?)",
        (user_id, handle, created_at),
    )
    conn.commit()
    return user_id


def follow(conn: sqlite3.Connection, follower_id: str, followee_id: str, now: float = 0.0) -> bool:
    follower_id = _require_identifier(follower_id, "follower_id")
    followee_id = _require_identifier(followee_id, "followee_id")
    at = _require_finite(now, "now")
    _require_user(conn, follower_id)
    _require_user(conn, followee_id)
    if follower_id == followee_id:
        raise SelfFollow(follower_id)
    existing = conn.execute(
        "SELECT 1 FROM follows WHERE follower_id = ? AND followee_id = ?",
        (follower_id, followee_id),
    ).fetchone()
    if existing is not None:
        return False
    count = conn.execute(
        "SELECT COUNT(*) FROM follows WHERE follower_id = ?", (follower_id,)
    ).fetchone()[0]
    if int(count) >= MAX_FOLLOWING:
        raise FollowLimitReached(follower_id)
    _open_savepoint(conn)
    try:
        conn.execute(
            "INSERT INTO follows(follower_id, followee_id, created_at) VALUES (?, ?, ?)",
            (follower_id, followee_id, at),
        )
        _notify(conn, followee_id, NOTIF_FOLLOW, follower_id, TARGET_USER, follower_id, at)
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return True


def unfollow(conn: sqlite3.Connection, follower_id: str, followee_id: str) -> bool:
    follower_id = _require_identifier(follower_id, "follower_id")
    followee_id = _require_identifier(followee_id, "followee_id")
    cur = conn.execute(
        "DELETE FROM follows WHERE follower_id = ? AND followee_id = ?",
        (follower_id, followee_id),
    )
    conn.commit()
    return cur.rowcount > 0


def _post_row(conn: sqlite3.Connection, post_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT post_id, author_id, body, visibility, created_at, updated_at, deleted_at, edit_count "
        "FROM posts WHERE post_id = ?",
        (post_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "post_id": str(row[0]),
        "author_id": str(row[1]),
        "body": str(row[2]),
        "visibility": str(row[3]),
        "created_at": float(row[4]),
        "updated_at": float(row[5]),
        "deleted_at": None if row[6] is None else float(row[6]),
        "edit_count": int(row[7]),
    }


def can_view(conn: sqlite3.Connection, viewer_id: str, post: dict[str, Any]) -> bool:
    viewer = _require_identifier(viewer_id, "viewer_id")
    if not isinstance(post, dict):
        raise ValueError("post must be a dict")
    for key in ("author_id", "visibility", "deleted_at"):
        if key not in post:
            raise ValueError(f"post is missing {key}")
    if post["deleted_at"] is not None:
        return False
    if viewer == post["author_id"]:
        return True
    if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (viewer,)).fetchone() is None:
        return False
    visibility = post["visibility"]
    if visibility == "PUBLIC":
        return True
    if visibility == "FOLLOWERS":
        row = conn.execute(
            "SELECT 1 FROM follows WHERE follower_id = ? AND followee_id = ?",
            (viewer, post["author_id"]),
        ).fetchone()
        return row is not None
    if visibility == "PRIVATE":
        return False
    return False


def create_post(conn: sqlite3.Connection, post_id: str, author_id: str, body: str,
                visibility: str, now: float = 0.0) -> dict[str, Any]:
    post_id = _require_identifier(post_id, "post_id")
    author_id = _require_identifier(author_id, "author_id")
    created_at = _require_finite(now, "now")
    _require_user(conn, author_id)
    if not isinstance(visibility, str) or visibility not in VISIBILITIES:
        raise InvalidVisibility(visibility)
    _require_body(body, MAX_BODY_LEN)
    if conn.execute("SELECT 1 FROM posts WHERE post_id = ?", (post_id,)).fetchone() is not None:
        raise DuplicatePost(post_id)
    _open_savepoint(conn)
    try:
        conn.execute(
            "INSERT INTO posts(post_id, author_id, body, visibility, created_at, updated_at, "
            "deleted_at, edit_count) VALUES (?, ?, ?, ?, ?, ?, NULL, 0)",
            (post_id, author_id, body, visibility, created_at, created_at),
        )
        if visibility in ("PUBLIC", "FOLLOWERS"):
            followers = conn.execute(
                "SELECT follower_id FROM follows WHERE followee_id = ? ORDER BY follower_id ASC",
                (author_id,),
            ).fetchall()
            for row in followers:
                _notify(conn, str(row[0]), NOTIF_NEW_POST, author_id, TARGET_POST, post_id, created_at)
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    row = _post_row(conn, post_id)
    assert row is not None
    return row


def get_post(conn: sqlite3.Connection, viewer_id: str, post_id: str) -> dict[str, Any]:
    viewer_id = _require_identifier(viewer_id, "viewer_id")
    post_id = _require_identifier(post_id, "post_id")
    post = _post_row(conn, post_id)
    if post is None:
        raise UnknownPost(post_id)
    if not can_view(conn, viewer_id, post):
        raise PostUnavailable(post_id)
    return post


def edit_post(conn: sqlite3.Connection, post_id: str, actor_id: str, new_body: str,
              now: float) -> int:
    post_id = _require_identifier(post_id, "post_id")
    actor_id = _require_identifier(actor_id, "actor_id")
    edited_at = _require_finite(now, "now")
    post = _post_row(conn, post_id)
    if post is None:
        raise UnknownPost(post_id)
    if post["deleted_at"] is not None:
        raise PostUnavailable(post_id)
    if post["author_id"] != actor_id:
        raise Forbidden(actor_id)
    _require_body(new_body, MAX_BODY_LEN)
    if edited_at - post["created_at"] > EDIT_WINDOW_SEC:
        raise EditWindowExpired(edited_at - post["created_at"])
    revision = post["edit_count"] + 1
    _open_savepoint(conn)
    try:
        conn.execute(
            "UPDATE posts SET body = ?, updated_at = ?, edit_count = ? WHERE post_id = ?",
            (new_body, edited_at, revision, post_id),
        )
        conn.execute(
            "INSERT INTO post_revisions(post_id, revision, body, edited_at) VALUES (?, ?, ?, ?)",
            (post_id, revision, new_body, edited_at),
        )
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return revision


def delete_post(conn: sqlite3.Connection, post_id: str, actor_id: str, now: float) -> dict[str, int]:
    post_id = _require_identifier(post_id, "post_id")
    actor_id = _require_identifier(actor_id, "actor_id")
    at = _require_finite(now, "now")
    post = _post_row(conn, post_id)
    if post is None:
        raise UnknownPost(post_id)
    if post["author_id"] != actor_id:
        raise Forbidden(actor_id)
    if post["deleted_at"] is not None:
        return {"post_deleted": 0, "comments_deleted": 0, "reactions_deleted": 0}
    _open_savepoint(conn)
    try:
        comment_rows = conn.execute(
            "SELECT comment_id FROM comments WHERE post_id = ? ORDER BY comment_id ASC", (post_id,)
        ).fetchall()
        comment_ids = [str(r[0]) for r in comment_rows]
        cur = conn.execute(
            "UPDATE comments SET deleted_at = ? WHERE post_id = ? AND deleted_at IS NULL",
            (at, post_id),
        )
        comments_deleted = int(cur.rowcount)
        cur = conn.execute(
            "DELETE FROM reactions WHERE target_type = 'POST' AND target_id = ?", (post_id,)
        )
        reactions_deleted = int(cur.rowcount)
        for comment_id in comment_ids:
            cur = conn.execute(
                "DELETE FROM reactions WHERE target_type = 'COMMENT' AND target_id = ?",
                (comment_id,),
            )
            reactions_deleted += int(cur.rowcount)
        conn.execute(
            "UPDATE posts SET deleted_at = ?, updated_at = ? WHERE post_id = ?",
            (at, at, post_id),
        )
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return {
        "post_deleted": 1,
        "comments_deleted": comments_deleted,
        "reactions_deleted": reactions_deleted,
    }


def comment(conn: sqlite3.Connection, comment_id: str, post_id: str, author_id: str, body: str,
            now: float, parent_id: str | None = None) -> str:
    comment_id = _require_identifier(comment_id, "comment_id")
    post_id = _require_identifier(post_id, "post_id")
    author_id = _require_identifier(author_id, "author_id")
    if parent_id is not None:
        parent_id = _require_identifier(parent_id, "parent_id")
    created_at = _require_finite(now, "now")
    _require_user(conn, author_id)
    post = _post_row(conn, post_id)
    if post is None:
        raise UnknownPost(post_id)
    if not can_view(conn, author_id, post):
        raise PostUnavailable(post_id)
    _require_body(body, MAX_COMMENT_LEN)
    depth = 0
    parent_author: str | None = None
    if parent_id is not None:
        prow = conn.execute(
            "SELECT post_id, author_id, depth, deleted_at FROM comments WHERE comment_id = ?",
            (parent_id,),
        ).fetchone()
        if prow is None or str(prow[0]) != post_id or prow[3] is not None:
            raise UnknownComment(parent_id)
        depth = int(prow[2]) + 1
        if depth > MAX_COMMENT_DEPTH:
            raise MaxDepthExceeded(depth)
        parent_author = str(prow[1])
    if conn.execute("SELECT 1 FROM comments WHERE comment_id = ?", (comment_id,)).fetchone():
        raise DuplicateComment(comment_id)
    _open_savepoint(conn)
    try:
        conn.execute(
            "INSERT INTO comments(comment_id, post_id, author_id, parent_id, body, depth, "
            "created_at, deleted_at) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
            (comment_id, post_id, author_id, parent_id, body, depth, created_at),
        )
        _notify(conn, post["author_id"], NOTIF_COMMENT, author_id, TARGET_COMMENT, comment_id, created_at)
        if parent_author is not None and parent_author != post["author_id"]:
            _notify(conn, parent_author, NOTIF_REPLY, author_id, TARGET_COMMENT, comment_id, created_at)
    except BaseException:
        _rollback_savepoint(conn)
        raise
    _commit_savepoint(conn)
    return comment_id


def react(conn: sqlite3.Connection, user_id: str, target_type: str, target_id: str, kind: str,
          now: float) -> str:
    user_id = _require_identifier(user_id, "user_id")
    target_id = _require_identifier(target_id, "target_id")
    at = _require_finite(now, "now")
    _require_user(conn, user_id)
    if not isinstance(target_type, str) or target_type not in TARGET_TYPES:
        raise ValueError(f"invalid target_type: {target_type!r}")
    if not isinstance(kind, str) or kind not in REACTION_KINDS:
        raise InvalidReactionKind(kind)
    if target_type == "POST":
        post = _post_row(conn, target_id)
        if post is None:
            raise UnknownPost(target_id)
        if not can_view(conn, user_id, post):
            raise PostUnavailable(target_id)
        author_id = post["author_id"]
    else:
        crow = conn.execute(
            "SELECT post_id, author_id, deleted_at FROM comments WHERE comment_id = ?",
            (target_id,),
        ).fetchone()
        if crow is None or crow[2] is not None:
            raise UnknownComment(target_id)
        post = _post_row(conn, str(crow[0]))
        if post is None or not can_view(conn, user_id, post):
            raise UnknownComment(target_id)
        author_id = str(crow[1])
    existing = conn.execute(
        "SELECT kind FROM reactions WHERE user_id = ? AND target_type = ? AND target_id = ?",
        (user_id, target_type, target_id),
    ).fetchone()
    if existing is None:
        _open_savepoint(conn)
        try:
            conn.execute(
                "INSERT INTO reactions(user_id, target_type, target_id, kind, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (user_id, target_type, target_id, kind, at),
            )
            _notify(conn, author_id, NOTIF_REACTION, user_id, target_type, target_id, at)
        except BaseException:
            _rollback_savepoint(conn)
            raise
        _commit_savepoint(conn)
        return REACTION_ADDED
    if str(existing[0]) == kind:
        conn.execute(
            "DELETE FROM reactions WHERE user_id = ? AND target_type = ? AND target_id = ?",
            (user_id, target_type, target_id),
        )
        conn.commit()
        return REACTION_REMOVED
    conn.execute(
        "UPDATE reactions SET kind = ?, created_at = ? "
        "WHERE user_id = ? AND target_type = ? AND target_id = ?",
        (kind, at, user_id, target_type, target_id),
    )
    conn.commit()
    return REACTION_CHANGED


def _parse_cursor(cursor: Any) -> tuple[float, str]:
    if not isinstance(cursor, str) or CURSOR_SEPARATOR not in cursor:
        raise ValueError("cursor must be 'ts|post_id'")
    ts_part, post_part = cursor.split(CURSOR_SEPARATOR, 1)
    if not post_part.strip():
        raise ValueError("cursor must be 'ts|post_id'")
    try:
        ts_value = float(ts_part)
    except ValueError as exc:
        raise ValueError("cursor timestamp must be a finite number") from exc
    if not math.isfinite(ts_value):
        raise ValueError("cursor timestamp must be a finite number")
    return ts_value, post_part


def feed(conn: sqlite3.Connection, viewer_id: str, cursor: str | None = None,
         limit: int = FEED_PAGE_DEFAULT) -> tuple[list[dict[str, Any]], str | None]:
    viewer_id = _require_identifier(viewer_id, "viewer_id")
    _require_user(conn, viewer_id)
    limit_value = _require_int(limit, "limit")
    if not (1 <= limit_value <= FEED_PAGE_MAX):
        raise ValueError(f"limit must be 1..{FEED_PAGE_MAX}")
    cursor_key = _parse_cursor(cursor) if cursor is not None else None
    rows = conn.execute(
        "SELECT post_id, author_id, body, visibility, created_at, updated_at, deleted_at, edit_count "
        "FROM posts WHERE deleted_at IS NULL AND (author_id = ? OR author_id IN "
        "(SELECT followee_id FROM follows WHERE follower_id = ?)) "
        "ORDER BY created_at DESC, post_id DESC",
        (viewer_id, viewer_id),
    ).fetchall()
    posts: list[dict[str, Any]] = []
    for row in rows:
        post = {
            "post_id": str(row[0]),
            "author_id": str(row[1]),
            "body": str(row[2]),
            "visibility": str(row[3]),
            "created_at": float(row[4]),
            "updated_at": float(row[5]),
            "deleted_at": None if row[6] is None else float(row[6]),
            "edit_count": int(row[7]),
        }
        if not can_view(conn, viewer_id, post):
            continue
        if cursor_key is not None and (post["created_at"], post["post_id"]) >= cursor_key:
            continue
        posts.append(post)
    next_cursor: str | None = None
    if len(posts) > limit_value:
        last = posts[limit_value - 1]
        next_cursor = f"{last['created_at']}{CURSOR_SEPARATOR}{last['post_id']}"
        posts = posts[:limit_value]
    return posts, next_cursor


def notifications(conn: sqlite3.Connection, user_id: str,
                  unread_only: bool = False) -> list[dict[str, Any]]:
    user_id = _require_identifier(user_id, "user_id")
    flag = _require_bool(unread_only, "unread_only")
    _require_user(conn, user_id)
    sql = (
        "SELECT id, kind, actor_id, target_type, target_id, created_at, read_at "
        "FROM notifications WHERE user_id = ?"
    )
    if flag:
        sql += " AND read_at IS NULL"
    sql += " ORDER BY id ASC"
    rows = conn.execute(sql, (user_id,)).fetchall()
    return [
        {
            "id": int(r[0]),
            "kind": str(r[1]),
            "actor_id": str(r[2]),
            "target_type": str(r[3]),
            "target_id": str(r[4]),
            "created_at": float(r[5]),
            "read_at": None if r[6] is None else float(r[6]),
        }
        for r in rows
    ]


def unread_count(conn: sqlite3.Connection, user_id: str) -> int:
    user_id = _require_identifier(user_id, "user_id")
    _require_user(conn, user_id)
    row = conn.execute(
        "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND read_at IS NULL", (user_id,)
    ).fetchone()
    return int(row[0]) if row else 0


def mark_read(conn: sqlite3.Connection, user_id: str, notification_id: int | None = None,
              now: float = 0.0) -> int:
    user_id = _require_identifier(user_id, "user_id")
    at = _require_finite(now, "now")
    target_id: int | None = None
    if notification_id is not None:
        target_id = _require_int(notification_id, "notification_id")
    _require_user(conn, user_id)
    if target_id is None:
        cur = conn.execute(
            "UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL",
            (at, user_id),
        )
    else:
        cur = conn.execute(
            "UPDATE notifications SET read_at = ? WHERE id = ? AND user_id = ? AND read_at IS NULL",
            (at, target_id, user_id),
        )
    conn.commit()
    return int(cur.rowcount)


def profile_stats(conn: sqlite3.Connection, user_id: str) -> dict[str, int]:
    user_id = _require_identifier(user_id, "user_id")
    _require_user(conn, user_id)
    posts = conn.execute(
        "SELECT COUNT(*) FROM posts WHERE author_id = ? AND deleted_at IS NULL", (user_id,)
    ).fetchone()[0]
    followers = conn.execute(
        "SELECT COUNT(*) FROM follows WHERE followee_id = ?", (user_id,)
    ).fetchone()[0]
    following = conn.execute(
        "SELECT COUNT(*) FROM follows WHERE follower_id = ?", (user_id,)
    ).fetchone()[0]
    comments = conn.execute(
        "SELECT COUNT(*) FROM comments WHERE author_id = ? AND deleted_at IS NULL", (user_id,)
    ).fetchone()[0]
    return {
        "posts": int(posts),
        "followers": int(followers),
        "following": int(following),
        "comments": int(comments),
    }
