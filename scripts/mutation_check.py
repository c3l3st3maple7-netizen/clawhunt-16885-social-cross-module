#!/usr/bin/env python3
"""Mutation testing for #16885: apply semantic mutants to the reference module and require every one killed.

Each mutant is a single exact substring replacement in app/social_evolution.py. The mutant is run
against the grading tests in a temporary copy (HARBOR_MUTATION_RUN=1 skips report-artifact checks so
only behavioural tests can kill it). Results go to docs/mutation_report.json with the failing test
names recorded for every killed mutant.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE = "app/social_evolution.py"
FAILED_RE = re.compile(r"FAILED\s+tests/test_outputs\.py::(\w+)")

MUTANTS: list[tuple[str, str, str, str]] = [
    (
        "edit_window_inclusive",
        "now - created_at == 900 is rejected as expired",
        'if edited_at - post["created_at"] > EDIT_WINDOW_SEC:',
        'if edited_at - post["created_at"] >= EDIT_WINDOW_SEC:',
    ),
    (
        "edit_expired_not_raised",
        "EditWindowExpired is never raised",
        "raise EditWindowExpired(edited_at - post[\"created_at\"])",
        "pass",
    ),
    (
        "edit_window_constant_short",
        "EDIT_WINDOW_SEC lowered from 900 to 899 seconds",
        "EDIT_WINDOW_SEC = 900.0",
        "EDIT_WINDOW_SEC = 899.0",
    ),
    (
        "edit_revision_not_incremented",
        "edit_post does not increment edit_count",
        'revision = post["edit_count"] + 1',
        'revision = post["edit_count"]',
    ),
    (
        "edit_revision_stores_old_body",
        "post_revisions stores the pre-edit body instead of new_body",
        "(post_id, revision, new_body, edited_at),",
        '(post_id, revision, post["body"], edited_at),',
    ),
    (
        "edit_updated_at_not_updated",
        "edit_post leaves updated_at unchanged",
        "(new_body, edited_at, revision, post_id),",
        '(new_body, post["updated_at"], revision, post_id),',
    ),
    (
        "edit_forbidden_removed",
        "edit_post no longer enforces author-only editing",
        'if post["author_id"] != actor_id:\n        raise Forbidden(actor_id)\n'
        "    _require_body(new_body, MAX_BODY_LEN)",
        'if False:\n        raise Forbidden(actor_id)\n    _require_body(new_body, MAX_BODY_LEN)',
    ),
    (
        "edit_deleted_check_removed",
        "edit_post allows editing a soft-deleted post",
        'if post["deleted_at"] is not None:\n        raise PostUnavailable(post_id)\n'
        '    if post["author_id"] != actor_id:\n        raise Forbidden(actor_id)\n'
        "    _require_body(new_body, MAX_BODY_LEN)",
        'if False:\n        raise PostUnavailable(post_id)\n'
        '    if post["author_id"] != actor_id:\n        raise Forbidden(actor_id)\n'
        "    _require_body(new_body, MAX_BODY_LEN)",
    ),
    (
        "body_max_off_by_one",
        "MAX_BODY_LEN raised from 2000 to 2001",
        "MAX_BODY_LEN = 2000",
        "MAX_BODY_LEN = 2001",
    ),
    (
        "private_visible_to_all",
        "PRIVATE posts are visible to every registered user",
        'if visibility == "PRIVATE":\n        return False',
        'if visibility == "PRIVATE":\n        return True',
    ),
    (
        "followers_visible_to_all",
        "FOLLOWERS posts are visible without a follow edge",
        "return row is not None",
        "return True",
    ),
    (
        "public_hidden",
        "PUBLIC posts are hidden from non-authors",
        'if visibility == "PUBLIC":\n        return True',
        'if visibility == "PUBLIC":\n        return False',
    ),
    (
        "deleted_post_viewable",
        "can_view returns True for a soft-deleted post dict",
        'if post["deleted_at"] is not None:\n        return False',
        'if post["deleted_at"] is not None:\n        return True',
    ),
    (
        "follow_self_allowed",
        "follow allows self-follow",
        "if follower_id == followee_id:\n        raise SelfFollow(follower_id)",
        "if False:\n        raise SelfFollow(follower_id)",
    ),
    (
        "follow_limit_inclusive",
        "follow allows MAX_FOLLOWING + 1 followings",
        "if int(count) >= MAX_FOLLOWING:",
        "if int(count) > MAX_FOLLOWING:",
    ),
    (
        "follow_limit_not_raised",
        "FollowLimitReached is never raised",
        "raise FollowLimitReached(follower_id)",
        "pass",
    ),
    (
        "follow_limit_constant",
        "MAX_FOLLOWING lowered from 500 to 499",
        "MAX_FOLLOWING = 500",
        "MAX_FOLLOWING = 499",
    ),
    (
        "follow_duplicate_returns_true",
        "duplicate follow returns True instead of False",
        "if existing is not None:\n        return False",
        "if existing is not None:\n        return True",
    ),
    (
        "follow_notify_target_wrong",
        "FOLLOW notification target_id is the followee instead of the follower",
        "_notify(conn, followee_id, NOTIF_FOLLOW, follower_id, TARGET_USER, follower_id, at)",
        "_notify(conn, followee_id, NOTIF_FOLLOW, follower_id, TARGET_USER, followee_id, at)",
    ),
    (
        "unfollow_always_false",
        "unfollow always returns False",
        "return cur.rowcount > 0",
        "return False",
    ),
    (
        "fanout_private_leak",
        "PRIVATE posts fan out NEW_POST notifications to followers",
        'if visibility in ("PUBLIC", "FOLLOWERS"):',
        'if visibility in ("PUBLIC", "FOLLOWERS", "PRIVATE"):',
    ),
    (
        "fanout_removed",
        "create_post never notifies followers",
        "for row in followers:",
        "for row in []:",
    ),
    (
        "fanout_order_desc",
        "NEW_POST fan-out is ordered by follower_id DESC",
        "ORDER BY follower_id ASC",
        "ORDER BY follower_id DESC",
    ),
    (
        "duplicate_post_allowed",
        "DuplicatePost is never raised",
        "raise DuplicatePost(post_id)",
        "pass",
    ),
    (
        "create_post_visibility_unchecked",
        "create_post accepts any visibility string",
        "if not isinstance(visibility, str) or visibility not in VISIBILITIES:\n"
        "        raise InvalidVisibility(visibility)",
        "if False:\n        raise InvalidVisibility(visibility)",
    ),
    (
        "create_post_body_off_by_one",
        "create_post accepts a 2001-char body",
        "_require_body(body, MAX_BODY_LEN)",
        "_require_body(body, MAX_BODY_LEN + 1)",
    ),
    (
        "duplicate_user_allowed",
        "duplicate user_id no longer raises DuplicateHandle",
        "raise DuplicateHandle(user_id)",
        "pass",
    ),
    (
        "duplicate_handle_allowed",
        "duplicate handle no longer raises DuplicateHandle",
        "raise DuplicateHandle(handle)",
        "pass",
    ),
    (
        "identifier_blank_guard_removed",
        "empty / whitespace-only identifiers are accepted",
        'if not isinstance(value, str) or not value.strip():\n'
        '        raise ValueError(f"{name} must be a non-empty string")',
        'if not isinstance(value, str):\n'
        '        raise ValueError(f"{name} must be a non-empty string")',
    ),
    (
        "comment_depth_inclusive",
        "depth == MAX_COMMENT_DEPTH is rejected (MAX_COMMENT_DEPTH - 1 rejected)",
        "if depth > MAX_COMMENT_DEPTH:",
        "if depth >= MAX_COMMENT_DEPTH:",
    ),
    (
        "comment_depth_not_raised",
        "MaxDepthExceeded is never raised",
        "raise MaxDepthExceeded(depth)",
        "pass",
    ),
    (
        "comment_depth_constant",
        "MAX_COMMENT_DEPTH raised from 2 to 3",
        "MAX_COMMENT_DEPTH = 2",
        "MAX_COMMENT_DEPTH = 3",
    ),
    (
        "comment_parent_rules_loose",
        "parent comment may belong to another post or be soft-deleted",
        "if prow is None or str(prow[0]) != post_id or prow[3] is not None:",
        "if prow is None:",
    ),
    (
        "comment_parent_deleted_allowed",
        "a soft-deleted parent comment is accepted",
        "or prow[3] is not None:",
        "or False:",
    ),
    (
        "comment_root_depth_wrong",
        "root comments are stored with depth 1",
        "depth = 0\n    parent_author: str | None = None",
        "depth = 1\n    parent_author: str | None = None",
    ),
    (
        "comment_body_max_off",
        "MAX_COMMENT_LEN raised from 500 to 501",
        "MAX_COMMENT_LEN = 500",
        "MAX_COMMENT_LEN = 501",
    ),
    (
        "duplicate_comment_allowed",
        "DuplicateComment is never raised",
        "raise DuplicateComment(comment_id)",
        "pass",
    ),
    (
        "comment_notify_author_skipped",
        "post author is not notified of new comments",
        '_notify(conn, post["author_id"], NOTIF_COMMENT, author_id, TARGET_COMMENT, '
        "comment_id, created_at)",
        "pass",
    ),
    (
        "comment_notify_reply_skipped",
        "parent comment author is not notified of replies",
        "_notify(conn, parent_author, NOTIF_REPLY, author_id, TARGET_COMMENT, comment_id, created_at)",
        "pass",
    ),
    (
        "comment_reply_duplicate_when_same_author",
        "REPLY is also sent when the parent comment author is the post author",
        'if parent_author is not None and parent_author != post["author_id"]:',
        "if parent_author is not None:",
    ),
    (
        "self_notify_allowed",
        "notifications are sent to the actor themselves",
        "if user_id == actor_id:\n        return",
        "if False:\n        return",
    ),
    (
        "react_kind_unchecked",
        "react accepts an unknown reaction kind",
        "if not isinstance(kind, str) or kind not in REACTION_KINDS:\n"
        "        raise InvalidReactionKind(kind)",
        "if False:\n        raise InvalidReactionKind(kind)",
    ),
    (
        "react_type_valueerror_removed",
        "react no longer rejects an invalid target_type with ValueError",
        "if not isinstance(target_type, str) or target_type not in TARGET_TYPES:\n"
        '        raise ValueError(f"invalid target_type: {target_type!r}")',
        "if False:\n"
        '        raise ValueError(f"invalid target_type: {target_type!r}")',
    ),
    (
        "react_remove_returns_changed",
        "REMOVED branch returns CHANGED",
        "return REACTION_REMOVED",
        "return REACTION_CHANGED",
    ),
    (
        "react_added_returns_changed",
        "ADDED branch returns CHANGED",
        "return REACTION_ADDED",
        "return REACTION_CHANGED",
    ),
    (
        "react_changed_stale_kind",
        "CHANGED branch does not update the stored reaction kind",
        "(kind, at, user_id, target_type, target_id),",
        "(str(existing[0]), at, user_id, target_type, target_id),",
    ),
    (
        "react_same_kind_not_removed",
        "same-kind react does not remove the reaction (never REMOVED)",
        "if str(existing[0]) == kind:",
        "if False:",
    ),
    (
        "react_post_unavailable_removed",
        "react accepts reactions on posts the user cannot view",
        "if not can_view(conn, user_id, post):\n            raise PostUnavailable(target_id)",
        "if False:\n            raise PostUnavailable(target_id)",
    ),
    (
        "feed_order_asc",
        "feed sorts ascending instead of created_at DESC, post_id DESC",
        '"ORDER BY created_at DESC, post_id DESC",',
        '"ORDER BY created_at ASC, post_id ASC",',
    ),
    (
        "feed_cursor_inclusive",
        "feed cursor includes the cursor item itself (>= skipped only when >)",
        'if cursor_key is not None and (post["created_at"], post["post_id"]) >= cursor_key:',
        'if cursor_key is not None and (post["created_at"], post["post_id"]) > cursor_key:',
    ),
    (
        "feed_cursor_ignored",
        "feed ignores the cursor and always returns the first page",
        'if cursor_key is not None and (post["created_at"], post["post_id"]) >= cursor_key:\n'
        "            continue",
        "if False:\n            continue",
    ),
    (
        "feed_limit_too_high",
        "feed accepts limit up to FEED_PAGE_MAX + 10",
        "if not (1 <= limit_value <= FEED_PAGE_MAX):",
        "if not (1 <= limit_value <= FEED_PAGE_MAX + 10):",
    ),
    (
        "int_bool_guard_removed",
        "_require_int accepts bool as integer",
        "if isinstance(value, bool) or not isinstance(value, int):",
        "if not isinstance(value, int):",
    ),
    (
        "finite_bool_guard_removed",
        "_require_finite accepts bool timestamps",
        "if isinstance(value, bool) or not isinstance(value, (int, float)):",
        "if not isinstance(value, (int, float)):",
    ),
    (
        "finite_nan_guard_removed",
        "_require_finite accepts NaN / Inf",
        'if not math.isfinite(number):\n        raise ValueError(f"{name} must be a finite number")',
        'if False:\n        raise ValueError(f"{name} must be a finite number")',
    ),
    (
        "cursor_nan_guard_removed",
        "cursor parser accepts nan / inf timestamps",
        'if not math.isfinite(ts_value):\n'
        '        raise ValueError("cursor timestamp must be a finite number")',
        'if False:\n        raise ValueError("cursor timestamp must be a finite number")',
    ),
    (
        "feed_next_cursor_when_exact",
        "feed emits next_cursor even when the page exactly fills the result",
        "if len(posts) > limit_value:",
        "if len(posts) >= limit_value:",
    ),
    (
        "feed_can_view_filter_removed",
        "feed stops filtering posts through can_view (private posts leak)",
        "if not can_view(conn, viewer_id, post):\n            continue",
        "if False:\n            continue",
    ),
    (
        "notifications_order_desc",
        "notifications are returned in id DESC order",
        'sql += " ORDER BY id ASC"',
        'sql += " ORDER BY id DESC"',
    ),
    (
        "notifications_unread_filter_ignored",
        "unread_only is ignored and read notifications are returned",
        'if flag:\n        sql += " AND read_at IS NULL"',
        'if False:\n        sql += " AND read_at IS NULL"',
    ),
    (
        "notifications_flag_coerced",
        "unread_only accepts non-bool truthy values",
        'flag = _require_bool(unread_only, "unread_only")',
        "flag = bool(unread_only)",
    ),
    (
        "mark_read_all_ignores_read",
        "mark_read(all) re-marks already-read notifications",
        '"UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL"',
        '"UPDATE notifications SET read_at = ? WHERE user_id = ?"',
    ),
    (
        "mark_read_single_ignores_owner",
        "mark_read(id) can mark another user's notification",
        '"UPDATE notifications SET read_at = ? WHERE id = ? AND user_id = ? AND read_at IS NULL"',
        '"UPDATE notifications SET read_at = ? WHERE id = ? AND read_at IS NULL"',
    ),
    (
        "profile_counts_deleted_posts",
        "profile_stats counts soft-deleted posts",
        '"SELECT COUNT(*) FROM posts WHERE author_id = ? AND deleted_at IS NULL", (user_id,)',
        '"SELECT COUNT(*) FROM posts WHERE author_id = ?", (user_id,)',
    ),
    (
        "profile_counts_deleted_comments",
        "profile_stats counts soft-deleted comments",
        '"SELECT COUNT(*) FROM comments WHERE author_id = ? AND deleted_at IS NULL", (user_id,)',
        '"SELECT COUNT(*) FROM comments WHERE author_id = ?", (user_id,)',
    ),
    (
        "delete_comments_not_soft_deleted",
        "delete_post counts comments but leaves their deleted_at NULL",
        '"UPDATE comments SET deleted_at = ? WHERE post_id = ? AND deleted_at IS NULL",\n'
        "            (at, post_id),",
        '"UPDATE comments SET deleted_at = deleted_at WHERE post_id = ? AND deleted_at IS NULL",\n'
        "            (post_id),",
    ),
    (
        "delete_post_reactions_removed",
        "delete_post does not delete reactions on the post itself",
        '"DELETE FROM reactions WHERE target_type = \'POST\' AND target_id = ?", (post_id,)',
        '"DELETE FROM reactions WHERE target_type = \'NONE\' AND target_id = ?", (post_id,)',
    ),
    (
        "delete_comment_reactions_removed",
        "delete_post does not delete reactions on the post's comments",
        '"DELETE FROM reactions WHERE target_type = \'COMMENT\' AND target_id = ?",\n'
        "                (comment_id,),",
        '"DELETE FROM reactions WHERE target_type = \'NONE\' AND target_id = ?",\n'
        "                (comment_id,),",
    ),
    (
        "delete_second_call_wrong",
        "second delete_post call reports post_deleted=1",
        'if post["deleted_at"] is not None:\n'
        '        return {"post_deleted": 0, "comments_deleted": 0, "reactions_deleted": 0}',
        'if False:\n'
        '        return {"post_deleted": 0, "comments_deleted": 0, "reactions_deleted": 0}',
    ),
    (
        "delete_forbidden_removed",
        "delete_post no longer enforces author-only deletion",
        'if post["author_id"] != actor_id:\n        raise Forbidden(actor_id)\n'
        '    if post["deleted_at"] is not None:\n        return {"post_deleted": 0',
        'if False:\n        raise Forbidden(actor_id)\n'
        '    if post["deleted_at"] is not None:\n        return {"post_deleted": 0',
    ),
    (
        "savepoint_rollback_removed",
        "_rollback_savepoint releases without rolling back",
        'conn.execute("ROLLBACK TO SAVEPOINT social_write")\n'
        '    conn.execute("RELEASE SAVEPOINT social_write")',
        'conn.execute("RELEASE SAVEPOINT social_write")',
    ),
    (
        "init_db_not_idempotent",
        "init_db uses CREATE TABLE without IF NOT EXISTS",
        "CREATE TABLE IF NOT EXISTS users(",
        "CREATE TABLE users(",
    ),
]


def main() -> int:
    workdir = Path(sys.argv[1]).resolve()
    source = (workdir / MODULE).read_text(encoding="utf-8")
    killed = 0
    results = []
    for label, description, old, new in MUTANTS:
        count = source.count(old)
        if count != 1:
            results.append({
                "label": label, "description": description, "module": MODULE,
                "status": "invalid", "reason": f"anchor matched {count} times", "failed_tests": [],
            })
            continue
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "work"
            shutil.copytree(workdir, copy)
            (copy / MODULE).write_text(source.replace(old, new, 1), encoding="utf-8")
            env = dict(os.environ)
            env["HARBOR_WORKDIR"] = str(copy)
            env["HARBOR_MUTATION_RUN"] = "1"
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            try:
                proc = subprocess.run(
                    [sys.executable, "-m", "pytest", "tests/test_outputs.py", "-q", "-p", "no:cacheprovider",
                     "--tb=no"],
                    cwd=TASK_ROOT, env=env, capture_output=True, text=True, timeout=90,
                )
                is_killed = proc.returncode != 0
                failed = list(dict.fromkeys(FAILED_RE.findall(proc.stdout + "\n" + proc.stderr)))[:12]
                returncode = proc.returncode
                tail = (proc.stdout + proc.stderr)[-600:]
            except subprocess.TimeoutExpired:
                is_killed = True
                failed = ["__timeout__"]
                returncode = -9
                tail = "pytest timed out after 90s"
            killed += int(is_killed)
            row: dict[str, object] = {
                "label": label, "description": description, "module": MODULE,
                "status": "killed" if is_killed else "survived",
                "returncode": returncode, "failed_tests": failed,
            }
            if not is_killed:
                row["output_tail"] = tail
            results.append(row)
    total = len(MUTANTS)
    invalid = [r["label"] for r in results if r["status"] == "invalid"]
    report = {
        "task_id": "16885",
        "python": platform.python_version(),
        "mutants": total,
        "killed": killed,
        "invalid": invalid,
        "kill_rate": round(killed / total, 3) if total else 0.0,
        "results": results,
    }
    out = TASK_ROOT / "docs" / "mutation_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"task_id": "16885", "python": report["python"], "mutants": total,
                      "killed": killed, "kill_rate": report["kill_rate"], "invalid": invalid},
                     ensure_ascii=False))
    return 0 if (killed == total and not invalid) else 1


if __name__ == "__main__":
    sys.exit(main())
