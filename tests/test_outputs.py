"""Grading tests for Harbor task #16885 (社交内容 · 跨模块功能演进)."""
from __future__ import annotations

import ast
import importlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

TASK_ROOT = Path(__file__).resolve().parents[1]
WORKDIR = Path(os.environ.get("HARBOR_WORKDIR", TASK_ROOT / "solution")).resolve()
if str(WORKDIR) not in sys.path:
    sys.path.insert(0, str(WORKDIR))

se: Any = importlib.import_module("app.social_evolution")

REQUIRED_FILES = (
    "task.yaml", "instruction.md", "milestones.json", "README.md", "pyproject.toml", "LICENSE",
    "starter/app/__init__.py", "starter/app/social_evolution.py",
    "solution/solve.sh", "solution/app/__init__.py", "solution/app/social_evolution.py",
    "tests/test_outputs.py", "scripts/run.sh", "scripts/validate_structure.py",
    "scripts/mutation_check.py", "scripts/run_milestones.py",
    "environment/README.md", "environment/requirements-dev.txt", "environment/check_env.py",
    "docs/SOURCES.md", "docs/PROVENANCE.md", "docs/audit_record.json", "docs/mutation_report.json",
    "docs/run-telemetry.jsonl", "docs/test-results.txt", "docs/dag.md",
    "docs/model-trial.md", "docs/anti-cheat-audit.md",
    ".github/workflows/ci.yml", ".gitignore",
)
TELEMETRY_FIELDS = ("milestone_id", "timestamp", "started_at", "finished_at",
                    "wait_ms", "tokens_in", "tokens_out", "agent_turns")
PUBLIC_SYMBOLS = (
    # constants
    "VISIBILITIES", "REACTION_KINDS", "TARGET_TYPES", "NOTIFICATION_KINDS",
    "EDIT_WINDOW_SEC", "MAX_FOLLOWING", "MAX_BODY_LEN", "MAX_COMMENT_LEN", "MAX_COMMENT_DEPTH",
    "FEED_PAGE_DEFAULT", "FEED_PAGE_MAX", "CURSOR_SEPARATOR",
    "NOTIF_FOLLOW", "NOTIF_NEW_POST", "NOTIF_COMMENT", "NOTIF_REPLY", "NOTIF_REACTION",
    "TARGET_USER", "TARGET_POST", "TARGET_COMMENT",
    "REACTION_ADDED", "REACTION_CHANGED", "REACTION_REMOVED",
    # exceptions
    "SocialError", "DuplicateHandle", "UnknownUser", "UnknownPost", "UnknownComment",
    "PostUnavailable", "Forbidden", "InvalidVisibility", "InvalidBody", "SelfFollow",
    "FollowLimitReached", "EditWindowExpired", "MaxDepthExceeded", "InvalidReactionKind",
    "DuplicatePost", "DuplicateComment",
    # functions
    "init_db", "create_user", "follow", "unfollow", "create_post", "get_post", "can_view",
    "edit_post", "delete_post", "comment", "react", "feed", "notifications", "unread_count",
    "mark_read", "profile_stats",
    # tables / indexes / columns
    "users", "follows", "posts", "post_revisions", "comments", "reactions", "notifications",
    "idx_posts_feed", "idx_posts_author", "idx_comments_post", "idx_follows_followee",
    "idx_notifications_user",
    "user_id", "handle", "created_at", "follower_id", "followee_id", "post_id", "author_id",
    "body", "visibility", "updated_at", "deleted_at", "edit_count", "revision", "edited_at",
    "comment_id", "parent_id", "depth", "target_type", "target_id", "kind", "actor_id", "read_at",
)
INSTRUCTION_PHRASES = (
    "Python 3.12", "HARBOR_WORKDIR", "SQLite", "sqlite3", "参数化", "幂等",
    "ORDER BY created_at DESC, post_id DESC", "ORDER BY id ASC", "ORDER BY follower_id ASC",
    "SAVEPOINT", "ROLLBACK TO SAVEPOINT", "CREATE TABLE IF NOT EXISTS",
    "EDIT_WINDOW_SEC", "MAX_FOLLOWING", "MAX_COMMENT_DEPTH", "FEED_PAGE_MAX",
    "NEW_POST", "FOLLOW", "COMMENT", "REPLY", "REACTION", "ADDED", "CHANGED", "REMOVED",
    "NaN", "Inf", "bool", "now - created_at == 900.0", "NEW_POST",
    "next_cursor", "read_at", "tie-break",
)
FORBIDDEN_IMPORTS = {"socket", "urllib", "http", "requests", "httpx", "ftplib", "smtplib"}
NON_DETERMINISTIC_IMPORTS = {"time", "datetime", "random", "secrets", "uuid"}
FIXTURE_LITERALS = (
    "u_alpha", "u_beta", "u_gamma", "u_delta", "u_eps", "u_zeta", "u_ghost", "u_ff",
    "hana", "minho", "sora", "tae", "yuna", "jiho",
    "fx_a", "fx_b", "fx_c", "fx_d", "fx_e", "fx_f", "fx_g", "fx_h",
    "fx_x", "fx_z", "fx_other", "p_own", "p_dup", "p_max", "p_bad", "p_empty", "p_priv", "p_pub",
    "p_fo", "p_del", "cm_a", "cm_b", "cm_c", "cm_d", "cm_r", "cm_d1", "cm_d2", "cm_d3",
    "cm_old", "cm_self", "cm_dup", "cm_max", "cm_x", "u_t000", "u_extra", "x_cm",
)
GATE_RUN = os.environ.get("HARBOR_GATE_RUN") == "1"
BOOTSTRAP = os.environ.get("HARBOR_TELEMETRY_BOOTSTRAP") == "1"
MUTATION_RUN = os.environ.get("HARBOR_MUTATION_RUN") == "1"

A = "u_alpha"
B = "u_beta"
C = "u_gamma"
D = "u_delta"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("network is disabled for this Harbor task")

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


def _fresh() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    se.init_db(conn)
    se.create_user(conn, A, "hana", 0.0)
    se.create_user(conn, B, "minho", 0.0)
    se.create_user(conn, C, "sora", 0.0)
    se.create_user(conn, D, "tae", 0.0)
    return conn


def _note_rows(conn: sqlite3.Connection, user_id: str) -> list[tuple[str, str, str, str]]:
    return [(n["kind"], n["actor_id"], n["target_type"], n["target_id"])
            for n in se.notifications(conn, user_id)]


def _count(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


# -- package-level checks (AC1 / AC3 / AC4 / AC5 / AC6) ----------------------
def test_task_yaml_and_layout() -> None:
    meta = yaml.safe_load((TASK_ROOT / "task.yaml").read_text(encoding="utf-8"))
    assert meta["format"] == "harbor"
    assert str(meta["id"]) == "16885"
    for rel in REQUIRED_FILES:
        if (GATE_RUN or BOOTSTRAP) and rel in ("docs/test-results.txt", "docs/mutation_report.json",
                                               "docs/run-telemetry.jsonl"):
            continue
        assert (TASK_ROOT / rel).exists(), rel
    assert (os.stat(TASK_ROOT / "scripts" / "run.sh").st_mode & 0o777) == 0o755
    assert os.access(TASK_ROOT / "solution" / "solve.sh", os.X_OK)
    assert len((TASK_ROOT / "instruction.md").read_text(encoding="utf-8")) >= 300
    assert (TASK_ROOT / "environment" / "README.md").read_text(encoding="utf-8").strip()


def test_milestones_dag() -> None:
    ms = json.loads((TASK_ROOT / "milestones.json").read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in ms["milestones"]}
    assert len(nodes) >= 5
    assert {"M1", "M6"} <= set(nodes)
    for node in nodes.values():
        assert node["checkpoint"] and node["check"]
        assert all(dep in nodes for dep in node["depends_on"])
    derived_edges = {(dep, k) for k, v in nodes.items() for dep in v["depends_on"]}
    explicit_edges = {(e["from"], e["to"]) for e in ms["edges"]}
    assert explicit_edges == derived_edges, "edges must match depends_on"
    indeg = {k: len(v["depends_on"]) for k, v in nodes.items()}
    children: dict[str, list[str]] = {k: [] for k in nodes}
    for k, v in nodes.items():
        for dep in v["depends_on"]:
            children[dep].append(k)
    stack = [k for k, d in indeg.items() if d == 0]
    visited = 0
    while stack:
        cur = stack.pop()
        visited += 1
        for nxt in children[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                stack.append(nxt)
    assert visited == len(nodes)
    fields = " ".join(ms["telemetry"]["fields"]).lower()
    for need in ("milestone_id", "timestamp", "started_at", "finished_at", "wait_ms", "token"):
        assert need in fields, need
    assert ms["telemetry"]["log_path"] == "docs/run-telemetry.jsonl"


def test_telemetry_records() -> None:
    if MUTATION_RUN:
        return
    ms = json.loads((TASK_ROOT / "milestones.json").read_text(encoding="utf-8"))
    telemetry_path = TASK_ROOT / "docs" / "run-telemetry.jsonl"
    if (GATE_RUN or BOOTSTRAP) and not telemetry_path.exists():
        return
    lines = [json.loads(line) for line in telemetry_path.read_text(encoding="utf-8").splitlines()
             if line.strip()]
    ids = {m["id"] for m in ms["milestones"]}
    if not GATE_RUN and not BOOTSTRAP:
        assert len(lines) == len(ids)
        assert {row["milestone_id"] for row in lines} == ids
    for row in lines:
        for field in TELEMETRY_FIELDS:
            assert field in row, field
        for field in ("tokens_in", "tokens_out", "agent_turns"):
            assert isinstance(row[field], int) and row[field] >= 0
        assert isinstance(row["wait_ms"], int) and row["wait_ms"] >= 0
        assert datetime.fromisoformat(str(row["started_at"]).replace("Z", "+00:00"))
        assert datetime.fromisoformat(str(row["finished_at"]).replace("Z", "+00:00"))
        assert datetime.fromisoformat(str(row["timestamp"]).replace("Z", "+00:00"))
        assert isinstance(row.get("exit_code"), int)


def test_mutation_report() -> None:
    if MUTATION_RUN:
        return
    report = json.loads((TASK_ROOT / "docs" / "mutation_report.json").read_text(encoding="utf-8"))
    assert report["task_id"] == "16885"
    assert report["mutants"] >= 18
    assert report["killed"] == report["mutants"] and report["kill_rate"] == 1.0
    assert all(r["status"] == "killed" for r in report["results"])
    assert len({r["label"] for r in report["results"]}) == report["mutants"]
    assert all(r.get("description") and r.get("module") for r in report["results"])
    assert all(r.get("failed_tests") for r in report["results"])
    assert report.get("python", "").startswith("3.12")


def test_audit_record_schema() -> None:
    audit = json.loads((TASK_ROOT / "docs" / "audit_record.json").read_text(encoding="utf-8"))
    assert audit["task_id"] == "16885"
    trial = audit["model_trial"]
    assert trial["status"] == "completed"
    assert trial["result"] == "passed"
    assert trial["run_at"]
    assert trial["duration_sec"] > 0
    assert trial["tokens_in"] > 0 and trial["tokens_out"] > 0
    assert "passed" in trial["pytest"]
    assert trial.get("notes")
    anti = audit["anti_cheat"]
    assert anti["status"] == "passed"
    assert len(anti["checks"]) >= 5
    assert all(c["result"] == "pass" and c["method"] for c in anti["checks"])


def test_sources_license() -> None:
    text = (TASK_ROOT / "docs" / "SOURCES.md").read_text(encoding="utf-8")
    for kw in ("原创", "AI 训练", "授权", "许可", "不含任何真实生产数据"):
        assert kw in text, kw
    lic = (TASK_ROOT / "LICENSE").read_text(encoding="utf-8")
    for kw in ("AI", "training", "evaluation", "modify", "redistribute"):
        assert kw.lower() in lic.lower(), kw
    prov = (TASK_ROOT / "docs" / "PROVENANCE.md").read_text(encoding="utf-8")
    assert "16885" in prov and "原创" in prov


def test_instruction_documents_public_api() -> None:
    text = (TASK_ROOT / "instruction.md").read_text(encoding="utf-8")
    assert len(text) >= 8000
    for sym in PUBLIC_SYMBOLS:
        assert sym in text, sym
    for phrase in INSTRUCTION_PHRASES:
        assert phrase in text, phrase


def test_environment_manifest() -> None:
    readme = (TASK_ROOT / "environment" / "README.md").read_text(encoding="utf-8")
    req = (TASK_ROOT / "environment" / "requirements-dev.txt").read_text(encoding="utf-8")
    for kw in ("3.12", "无网络", "no network"):
        assert kw in readme, kw
    for pkg in ("pytest", "ruff", "mypy", "PyYAML"):
        assert pkg.lower() in req.lower(), pkg
    ci = (TASK_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/run.sh" in ci and "3.12" in ci and "run_milestones.py" in ci


def test_environment_self_check() -> None:
    proc = subprocess.run([sys.executable, "environment/check_env.py"], cwd=TASK_ROOT,
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["ok"] is True
    assert info["python"].startswith("3.12")


def test_readme_documents_delivery() -> None:
    readme = (TASK_ROOT / "README.md").read_text(encoding="utf-8")
    assert "16885" in readme
    for n in range(1, 7):
        assert f"| {n} |" in readme, f"AC row {n} missing"
    assert "ALL GATES PASSED" in readme


def test_no_network_dependencies() -> None:
    modules = [p for p in (WORKDIR / "app").glob("*.py") if p.name != "__init__.py"]
    assert len(modules) >= 1
    for mod in modules:
        imports = _imports(mod)
        assert not imports & FORBIDDEN_IMPORTS, mod.name
        assert not imports & NON_DETERMINISTIC_IMPORTS, mod.name
        text = mod.read_text(encoding="utf-8")
        assert "tests" not in text, mod.name
        assert "HARBOR_WORKDIR" not in text, mod.name


def test_starter_is_stub() -> None:
    stub = (TASK_ROOT / "starter" / "app" / "social_evolution.py").read_text(encoding="utf-8")
    assert "NotImplementedError" in stub and len(stub) < 300
    for sym in ("def init_db", "def create_post", "def feed", "class SocialError", "class Forbidden"):
        assert sym not in stub


def test_test_results_artifact() -> None:
    if GATE_RUN or BOOTSTRAP or MUTATION_RUN:
        return
    text = (TASK_ROOT / "docs" / "test-results.txt").read_text(encoding="utf-8")
    assert "ALL GATES PASSED" in text
    assert "passed" in text
    assert "/workspace" not in text and "bounty-work" not in text
    assert "FAIL:" not in text


def test_reference_module_safety() -> None:
    path = TASK_ROOT / "solution" / "app" / "social_evolution.py"
    text = path.read_text(encoding="utf-8")
    for literal in FIXTURE_LITERALS:
        assert literal not in text, literal
    for marker in ("ghp_", "github_pat_", "AKIA", "-----BEGIN", "PRIVATE KEY"):
        assert marker not in text, marker
    assert "isinstance(value, bool)" in text
    assert "math.isfinite" in text
    assert "ROLLBACK TO SAVEPOINT" in text
    assert "CREATE TABLE IF NOT EXISTS" in text
    assert "?" in text
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "execute" and node.args
                and isinstance(node.args[0], ast.JoinedStr)):
            raise AssertionError("solution interpolates an f-string into SQL")


# -- constants, exceptions, schema -------------------------------------------
def test_public_constants_and_exception_hierarchy() -> None:
    assert set(se.VISIBILITIES) == {"PUBLIC", "FOLLOWERS", "PRIVATE"}
    assert set(se.REACTION_KINDS) == {"LIKE", "LOVE", "HAHA"}
    assert set(se.TARGET_TYPES) == {"POST", "COMMENT"}
    assert set(se.NOTIFICATION_KINDS) == {"FOLLOW", "NEW_POST", "COMMENT", "REPLY", "REACTION"}
    assert se.EDIT_WINDOW_SEC == 900.0
    assert se.MAX_FOLLOWING == 500
    assert se.MAX_BODY_LEN == 2000
    assert se.MAX_COMMENT_LEN == 500
    assert se.MAX_COMMENT_DEPTH == 2
    assert se.FEED_PAGE_DEFAULT == 20
    assert se.FEED_PAGE_MAX == 50
    assert se.CURSOR_SEPARATOR == "|"
    assert se.NOTIF_FOLLOW == "FOLLOW" and se.NOTIF_NEW_POST == "NEW_POST"
    assert se.NOTIF_COMMENT == "COMMENT" and se.NOTIF_REPLY == "REPLY"
    assert se.NOTIF_REACTION == "REACTION"
    assert se.TARGET_USER == "USER" and se.TARGET_POST == "POST" and se.TARGET_COMMENT == "COMMENT"
    assert se.REACTION_ADDED == "ADDED" and se.REACTION_CHANGED == "CHANGED"
    assert se.REACTION_REMOVED == "REMOVED"
    assert issubclass(se.SocialError, Exception)
    for exc in (se.DuplicateHandle, se.UnknownUser, se.UnknownPost, se.UnknownComment,
                se.PostUnavailable, se.Forbidden, se.InvalidVisibility, se.InvalidBody,
                se.SelfFollow, se.FollowLimitReached, se.EditWindowExpired, se.MaxDepthExceeded,
                se.InvalidReactionKind, se.DuplicatePost, se.DuplicateComment):
        assert issubclass(exc, se.SocialError)


def test_init_db_idempotent_and_schema() -> None:
    conn = sqlite3.connect(":memory:")
    se.init_db(conn)
    se.create_user(conn, A, "hana", 0.0)
    se.init_db(conn)
    tables = {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"users", "follows", "posts", "post_revisions", "comments", "reactions",
            "notifications"} <= tables
    expected_columns = {
        "users": ["user_id", "handle", "created_at"],
        "follows": ["follower_id", "followee_id", "created_at"],
        "posts": ["post_id", "author_id", "body", "visibility", "created_at", "updated_at",
                  "deleted_at", "edit_count"],
        "post_revisions": ["post_id", "revision", "body", "edited_at"],
        "comments": ["comment_id", "post_id", "author_id", "parent_id", "body", "depth",
                     "created_at", "deleted_at"],
        "reactions": ["user_id", "target_type", "target_id", "kind", "created_at"],
        "notifications": ["id", "user_id", "kind", "actor_id", "target_type", "target_id",
                          "created_at", "read_at"],
    }
    for table, cols in expected_columns.items():
        got = [str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        assert got == cols, table
    indexes = {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert {"idx_posts_feed", "idx_posts_author", "idx_comments_post", "idx_follows_followee",
            "idx_notifications_user"} <= indexes
    assert conn.execute("SELECT handle FROM users WHERE user_id = ?", (A,)).fetchone()[0] == "hana"
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO posts(post_id, author_id, body, visibility, created_at, updated_at) "
            "VALUES ('bad_row', ?, 'x', 'SECRET', 1.0, 1.0)", (A,)
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO reactions(user_id, target_type, target_id, kind, created_at) "
            "VALUES (?, 'POST', 'fx_a', 'ANGRY', 1.0)", (A,)
        )


def test_identifier_and_number_guards() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "hello", "PUBLIC", 10.0)
    for bad in ("", "   ", "\t", None, 5):
        with pytest.raises(ValueError):
            se.create_user(conn, bad, "new_handle")
        with pytest.raises(ValueError):
            se.create_user(conn, "u_new", bad)
        with pytest.raises(ValueError):
            se.follow(conn, bad, A, 1.0)
        with pytest.raises(ValueError):
            se.unfollow(conn, A, bad)
        with pytest.raises(ValueError):
            se.create_post(conn, bad, A, "x", "PUBLIC", 1.0)
        with pytest.raises(ValueError):
            se.create_post(conn, "fx_new", bad, "x", "PUBLIC", 1.0)
        with pytest.raises(ValueError):
            se.get_post(conn, bad, "fx_a")
        with pytest.raises(ValueError):
            se.get_post(conn, A, bad)
        with pytest.raises(ValueError):
            se.edit_post(conn, bad, A, "x", 11.0)
        with pytest.raises(ValueError):
            se.delete_post(conn, "fx_a", bad, 11.0)
        with pytest.raises(ValueError):
            se.comment(conn, bad, "fx_a", A, "x", 11.0)
        if bad is not None:
            with pytest.raises(ValueError):
                se.comment(conn, "cm_x", "fx_a", A, "x", 11.0, parent_id=bad)
        with pytest.raises(ValueError):
            se.react(conn, A, "POST", bad, "LIKE", 11.0)
        with pytest.raises(ValueError):
            se.feed(conn, bad)
        with pytest.raises(ValueError):
            se.notifications(conn, bad)
        with pytest.raises(ValueError):
            se.unread_count(conn, bad)
        with pytest.raises(ValueError):
            se.profile_stats(conn, bad)
        with pytest.raises(ValueError):
            se.can_view(conn, bad, se.get_post(conn, A, "fx_a"))
    for bad_now in (True, False, float("nan"), float("inf"), float("-inf"), "1.0", None):
        with pytest.raises(ValueError):
            se.create_user(conn, "u_new", "h_new", bad_now)
        with pytest.raises(ValueError):
            se.follow(conn, B, A, bad_now)
        with pytest.raises(ValueError):
            se.create_post(conn, "fx_new", A, "x", "PUBLIC", bad_now)
        with pytest.raises(ValueError):
            se.edit_post(conn, "fx_a", A, "x", bad_now)
        with pytest.raises(ValueError):
            se.delete_post(conn, "fx_a", A, bad_now)
        with pytest.raises(ValueError):
            se.comment(conn, "cm_x", "fx_a", A, "x", bad_now)
        with pytest.raises(ValueError):
            se.react(conn, B, "POST", "fx_a", "LIKE", bad_now)
        with pytest.raises(ValueError):
            se.mark_read(conn, A, None, bad_now)
    post = se.get_post(conn, A, "fx_a")
    with pytest.raises(ValueError):
        se.can_view(conn, A, "not-a-dict")
    with pytest.raises(ValueError):
        se.can_view(conn, A, {"author_id": A, "visibility": "PUBLIC"})
    assert _count(conn, "posts") == 1
    assert _count(conn, "comments") == 0
    assert _count(conn, "reactions") == 0
    assert post["edit_count"] == 0


def test_create_user_and_duplicates() -> None:
    conn = _fresh()
    assert se.create_user(conn, "u_eps", "yuna", 12.5) == "u_eps"
    row = conn.execute("SELECT handle, created_at FROM users WHERE user_id = 'u_eps'").fetchone()
    assert str(row[0]) == "yuna" and float(row[1]) == 12.5
    with pytest.raises(se.DuplicateHandle):
        se.create_user(conn, A, "another_handle", 1.0)
    with pytest.raises(se.DuplicateHandle):
        se.create_user(conn, "u_new", "hana", 1.0)
    assert _count(conn, "users") == 5
    assert se.create_user(conn, "u_zeta", " spaced ", 0) == "u_zeta"
    stored = conn.execute("SELECT handle FROM users WHERE user_id = 'u_zeta'").fetchone()[0]
    assert stored == " spaced "


def test_create_user_validation_order() -> None:
    conn = _fresh()
    with pytest.raises(ValueError):
        se.create_user(conn, "", "", 1.0)
    with pytest.raises(ValueError):
        se.create_user(conn, A, "other", float("nan"))
    with pytest.raises(se.DuplicateHandle):
        se.create_user(conn, A, "other", 1.0)
    with pytest.raises(se.DuplicateHandle):
        se.create_user(conn, "u_new", "hana", 1.0)
    assert _count(conn, "users") == 4


# -- users / follows ---------------------------------------------------------
def test_follow_success_notify_and_unfollow() -> None:
    conn = _fresh()
    assert se.follow(conn, B, A, 2.0) is True
    row = conn.execute(
        "SELECT created_at FROM follows WHERE follower_id = ? AND followee_id = ?", (B, A)
    ).fetchone()
    assert float(row[0]) == 2.0
    notes = se.notifications(conn, A)
    assert [(n["kind"], n["actor_id"], n["target_type"], n["target_id"], n["created_at"], n["read_at"])
            for n in notes] == [("FOLLOW", B, "USER", B, 2.0, None)]
    assert se.notifications(conn, B) == []
    assert se.follow(conn, B, A, 3.0) is False
    assert len(se.notifications(conn, A)) == 1
    assert se.unfollow(conn, B, A) is True
    assert se.unfollow(conn, B, A) is False
    assert se.follow(conn, B, A, 4.0) is True
    assert _note_rows(conn, A) == [("FOLLOW", B, "USER", B), ("FOLLOW", B, "USER", B)]


def test_follow_error_order() -> None:
    conn = _fresh()
    with pytest.raises(se.UnknownUser):
        se.follow(conn, "u_ghost", A, 1.0)
    with pytest.raises(se.UnknownUser):
        se.follow(conn, A, "u_ghost", 1.0)
    with pytest.raises(se.UnknownUser):
        se.follow(conn, "u_ghost", "u_ghost", 1.0)
    with pytest.raises(se.SelfFollow):
        se.follow(conn, A, A, 1.0)
    with pytest.raises(se.SelfFollow):
        se.follow(conn, D, D, 1.0)
    assert _count(conn, "follows") == 0
    assert _count(conn, "notifications") == 0


def test_follow_limit_boundary() -> None:
    conn = sqlite3.connect(":memory:")
    se.init_db(conn)
    se.create_user(conn, "u_ff", "fan", 0.0)
    for i in range(se.MAX_FOLLOWING):
        uid = f"u_t{i:03d}"
        se.create_user(conn, uid, f"handle{i:03d}", 0.0)
        assert se.follow(conn, "u_ff", uid, float(i)) is True
    se.create_user(conn, "u_extra", "extra_handle", 0.0)
    # duplicate follow returns False even at the limit
    assert se.follow(conn, "u_ff", "u_t000", 900.0) is False
    with pytest.raises(se.FollowLimitReached):
        se.follow(conn, "u_ff", "u_extra", 901.0)
    assert _count(conn, "follows") == se.MAX_FOLLOWING
    assert se.unfollow(conn, "u_ff", "u_t000") is True
    assert se.follow(conn, "u_ff", "u_extra", 902.0) is True
    assert _count(conn, "follows") == se.MAX_FOLLOWING
    # another user is unaffected by u_ff's limit
    se.create_user(conn, "u_other", "other_handle", 0.0)
    assert se.follow(conn, "u_other", "u_extra", 903.0) is True


def test_unfollow_validation() -> None:
    conn = _fresh()
    with pytest.raises(ValueError):
        se.unfollow(conn, "", A)
    with pytest.raises(ValueError):
        se.unfollow(conn, A, None)
    assert se.unfollow(conn, "u_ghost", A) is False
    assert se.unfollow(conn, A, A) is False


# -- posts -------------------------------------------------------------------
def test_create_post_validation() -> None:
    conn = _fresh()
    with pytest.raises(se.UnknownUser):
        se.create_post(conn, "fx_a", "u_ghost", "x", "PUBLIC", 10.0)
    for bad_vis in ("SECRET", "public", "", 123, None, ["PUBLIC"]):
        with pytest.raises(se.InvalidVisibility):
            se.create_post(conn, "fx_a", A, "x", bad_vis, 10.0)
    with pytest.raises(se.InvalidBody):
        se.create_post(conn, "fx_a", A, "", "PUBLIC", 10.0)
    with pytest.raises(se.InvalidBody):
        se.create_post(conn, "fx_a", A, "x" * 2001, "PUBLIC", 10.0)
    for bad_body in (123, None, ["x"], b"bytes"):
        with pytest.raises(se.InvalidBody):
            se.create_post(conn, "fx_a", A, bad_body, "PUBLIC", 10.0)
    assert _count(conn, "posts") == 0
    created = se.create_post(conn, "fx_a", A, "x" * 2000, "PUBLIC", 10.0)
    assert set(created) == {"post_id", "author_id", "body", "visibility", "created_at",
                            "updated_at", "deleted_at", "edit_count"}
    assert created == {"post_id": "fx_a", "author_id": A, "body": "x" * 2000,
                       "visibility": "PUBLIC", "created_at": 10.0, "updated_at": 10.0,
                       "deleted_at": None, "edit_count": 0}
    assert se.create_post(conn, "p_own", A, " ", "PRIVATE", 11)["created_at"] == 11.0
    with pytest.raises(se.DuplicatePost):
        se.create_post(conn, "fx_a", A, "dup", "PUBLIC", 12.0)
    assert _count(conn, "posts") == 2


def test_create_post_new_post_fanout() -> None:
    conn = _fresh()
    se.follow(conn, C, A, 1.0)
    se.follow(conn, B, A, 2.0)
    se.follow(conn, D, A, 3.0)
    conn.execute("DELETE FROM notifications")
    conn.commit()
    se.create_post(conn, "fx_a", A, "public post", "PUBLIC", 100.0)
    rows = conn.execute("SELECT user_id, kind, actor_id, target_type, target_id, created_at "
                        "FROM notifications ORDER BY id ASC").fetchall()
    assert [(str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]), float(r[5])) for r in rows] == [
        (B, "NEW_POST", A, "POST", "fx_a", 100.0),
        (D, "NEW_POST", A, "POST", "fx_a", 100.0),
        (C, "NEW_POST", A, "POST", "fx_a", 100.0),
    ]
    assert se.notifications(conn, A) == []
    assert _note_rows(conn, B) == [("NEW_POST", A, "POST", "fx_a")]
    se.create_post(conn, "fx_c", A, "followers post", "FOLLOWERS", 101.0)
    assert _note_rows(conn, B) == [("NEW_POST", A, "POST", "fx_a"),
                                   ("NEW_POST", A, "POST", "fx_c")]
    before = _count(conn, "notifications")
    se.create_post(conn, "fx_b", A, "private post", "PRIVATE", 102.0)
    assert _count(conn, "notifications") == before
    assert _note_rows(conn, B) == [("NEW_POST", A, "POST", "fx_a"),
                                   ("NEW_POST", A, "POST", "fx_c")]
    # a follower who unfollowed receives nothing for later posts
    se.unfollow(conn, D, A)
    se.create_post(conn, "fx_e", A, "later", "PUBLIC", 103.0)
    assert _note_rows(conn, D) == [("NEW_POST", A, "POST", "fx_a"),
                                   ("NEW_POST", A, "POST", "fx_c")]


def test_can_view_matrix() -> None:
    conn = _fresh()
    se.follow(conn, B, A, 1.0)
    se.create_post(conn, "p_pub", A, "public", "PUBLIC", 10.0)
    se.create_post(conn, "p_fo", A, "followers", "FOLLOWERS", 20.0)
    se.create_post(conn, "p_priv", A, "private", "PRIVATE", 30.0)
    pub = se.get_post(conn, A, "p_pub")
    fo = se.get_post(conn, A, "p_fo")
    priv = se.get_post(conn, A, "p_priv")
    assert se.can_view(conn, A, pub) and se.can_view(conn, A, fo) and se.can_view(conn, A, priv)
    assert se.can_view(conn, B, pub) and se.can_view(conn, B, fo) and not se.can_view(conn, B, priv)
    assert se.can_view(conn, C, pub) and not se.can_view(conn, C, fo) and not se.can_view(conn, C, priv)
    assert not se.can_view(conn, "u_ghost", pub)
    assert not se.can_view(conn, "u_ghost", fo)
    assert not se.can_view(conn, "u_ghost", priv)
    assert se.get_post(conn, B, "p_fo")["body"] == "followers"
    with pytest.raises(se.PostUnavailable):
        se.get_post(conn, C, "p_fo")
    with pytest.raises(se.PostUnavailable):
        se.get_post(conn, B, "p_priv")
    assert not se.can_view(conn, C, {**pub, "visibility": "SECRET"})
    deleted_view = {**pub, "deleted_at": 99.0}
    assert not se.can_view(conn, A, deleted_view)
    se.delete_post(conn, "p_pub", A, 100.0)
    assert conn.execute("SELECT deleted_at FROM posts WHERE post_id = 'p_pub'").fetchone()[0] == 100.0
    assert not se.can_view(conn, A, {**pub, "deleted_at": 100.0})
    with pytest.raises(se.PostUnavailable):
        se.get_post(conn, A, "p_pub")
    with pytest.raises(se.PostUnavailable):
        se.get_post(conn, B, "p_pub")
    with pytest.raises(se.PostUnavailable):
        se.get_post(conn, C, "p_pub")


def test_get_post_errors() -> None:
    conn = _fresh()
    with pytest.raises(se.UnknownPost):
        se.get_post(conn, A, "fx_missing")
    se.create_post(conn, "p_priv", A, "private", "PRIVATE", 30.0)
    for viewer in (B, C, "u_ghost"):
        with pytest.raises(se.PostUnavailable):
            se.get_post(conn, viewer, "p_priv")
    assert se.get_post(conn, A, "p_priv")["visibility"] == "PRIVATE"
    with pytest.raises(ValueError):
        se.get_post(conn, A, "")
    with pytest.raises(ValueError):
        se.get_post(conn, A, None)


def test_edit_window_boundaries() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "v0", "PUBLIC", 1000.0)
    with pytest.raises(se.Forbidden):
        se.edit_post(conn, "fx_a", B, "hack", 1100.0)
    assert se.edit_post(conn, "fx_a", A, "v1", 1900.0) == 1
    with pytest.raises(se.EditWindowExpired):
        se.edit_post(conn, "fx_a", A, "v2", 1900.001)
    assert se.get_post(conn, A, "fx_a")["body"] == "v1"
    se.create_post(conn, "fx_b", A, "w0", "PUBLIC", 5000.0)
    assert se.edit_post(conn, "fx_b", A, "w1", 4999.0) == 1
    assert se.edit_post(conn, "fx_b", A, "w2", 5900.0) == 2
    with pytest.raises(se.EditWindowExpired):
        se.edit_post(conn, "fx_b", A, "w3", 5900.01)
    assert se.edit_post(conn, "fx_b", A, "w4", 5900.0) == 3
    assert se.edit_post(conn, "fx_a", A, "v3", 1900.0) == 2
    with pytest.raises(se.UnknownPost):
        se.edit_post(conn, "fx_missing", A, "x", 1000.0)


def test_edit_post_forbidden_deleted_unknown() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "v0", "PUBLIC", 1000.0)
    with pytest.raises(se.Forbidden):
        se.edit_post(conn, "fx_a", B, "x", 1001.0)
    with pytest.raises(se.Forbidden):
        se.edit_post(conn, "fx_a", "u_ghost", "x", 1001.0)
    with pytest.raises(se.UnknownPost):
        se.edit_post(conn, "fx_missing", A, "x", 1001.0)
    se.delete_post(conn, "fx_a", A, 1002.0)
    with pytest.raises(se.PostUnavailable):
        se.edit_post(conn, "fx_a", A, "x", 1003.0)
    with pytest.raises(se.PostUnavailable):
        se.edit_post(conn, "fx_a", B, "x", 1003.0)
    assert se.edit_post.__name__ == "edit_post"


def test_edit_post_invalid_body() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "v0", "PUBLIC", 1000.0)
    for bad in ("", "x" * 2001, 123, None):
        with pytest.raises(se.InvalidBody):
            se.edit_post(conn, "fx_a", A, bad, 1100.0)
    with pytest.raises(se.InvalidBody):
        se.edit_post(conn, "fx_a", A, "", 1900.01)
    with pytest.raises(se.Forbidden):
        se.edit_post(conn, "fx_a", B, "", 1100.0)
    post = se.get_post(conn, A, "fx_a")
    assert post["body"] == "v0" and post["edit_count"] == 0
    assert _count(conn, "post_revisions") == 0
    assert _count(conn, "notifications") == 0


def test_edit_post_two_edits_revisions_rows() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "v0", "PUBLIC", 1000.0)
    assert se.edit_post(conn, "fx_a", A, "v1", 1500.0) == 1
    assert se.edit_post(conn, "fx_a", A, "v2", 1900.0) == 2
    rows = conn.execute(
        "SELECT revision, body, edited_at FROM post_revisions WHERE post_id = 'fx_a' "
        "ORDER BY revision ASC"
    ).fetchall()
    assert [(int(r[0]), str(r[1]), float(r[2])) for r in rows] == [(1, "v1", 1500.0), (2, "v2", 1900.0)]
    post = se.get_post(conn, A, "fx_a")
    assert post["body"] == "v2" and post["edit_count"] == 2
    assert post["created_at"] == 1000.0 and post["updated_at"] == 1900.0
    assert _count(conn, "notifications") == 0


# -- delete + comments -------------------------------------------------------
def test_delete_post_cascade_counts_and_idempotent() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "hello", "PUBLIC", 10.0)
    se.comment(conn, "cm_r", "fx_a", B, "nice", 20.0)
    se.comment(conn, "cm_d1", "fx_a", C, "reply", 30.0, parent_id="cm_r")
    se.comment(conn, "cm_d2", "fx_a", B, "reply2", 31.0, parent_id="cm_d1")
    se.react(conn, B, "POST", "fx_a", "LIKE", 40.0)
    se.react(conn, C, "POST", "fx_a", "LOVE", 41.0)
    se.react(conn, B, "COMMENT", "cm_r", "HAHA", 42.0)
    se.react(conn, C, "COMMENT", "cm_d2", "LIKE", 43.0)
    # pre-existing soft-deleted comment with a leftover reaction
    conn.execute(
        "INSERT INTO comments(comment_id, post_id, author_id, parent_id, body, depth, "
        "created_at, deleted_at) VALUES ('cm_old', 'fx_a', ?, NULL, 'old', 0, 1.0, 5.0)", (D,)
    )
    conn.execute(
        "INSERT INTO reactions(user_id, target_type, target_id, kind, created_at) "
        "VALUES (?, 'COMMENT', 'cm_old', 'LIKE', 6.0)", (D,)
    )
    conn.commit()
    with pytest.raises(se.Forbidden):
        se.delete_post(conn, "fx_a", B, 50.0)
    res = se.delete_post(conn, "fx_a", A, 50.0)
    assert res == {"post_deleted": 1, "comments_deleted": 3, "reactions_deleted": 5}
    assert se.delete_post(conn, "fx_a", A, 60.0) == {
        "post_deleted": 0, "comments_deleted": 0, "reactions_deleted": 0,
    }
    assert _count(conn, "reactions") == 0
    assert conn.execute("SELECT deleted_at FROM posts WHERE post_id = 'fx_a'").fetchone()[0] == 50.0
    assert conn.execute("SELECT updated_at FROM posts WHERE post_id = 'fx_a'").fetchone()[0] == 50.0
    del_rows = conn.execute("SELECT comment_id, deleted_at FROM comments WHERE post_id = 'fx_a'").fetchall()
    deleted_at = dict(del_rows)
    assert deleted_at["cm_r"] == 50.0 and deleted_at["cm_d1"] == 50.0 and deleted_at["cm_d2"] == 50.0
    assert deleted_at["cm_old"] == 5.0
    with pytest.raises(se.PostUnavailable):
        se.get_post(conn, A, "fx_a")
    with pytest.raises(se.PostUnavailable):
        se.comment(conn, "cm_x", "fx_a", A, "after delete", 70.0)
    with pytest.raises(se.PostUnavailable):
        se.react(conn, A, "POST", "fx_a", "LIKE", 71.0)
    with pytest.raises(se.UnknownComment):
        se.react(conn, A, "COMMENT", "cm_r", "LIKE", 72.0)


def test_delete_post_forbidden_and_unknown() -> None:
    conn = _fresh()
    with pytest.raises(se.UnknownPost):
        se.delete_post(conn, "fx_missing", A, 1.0)
    with pytest.raises(se.UnknownPost):
        se.delete_post(conn, "fx_missing", "u_ghost", 1.0)
    se.create_post(conn, "fx_a", A, "hello", "PUBLIC", 10.0)
    with pytest.raises(se.Forbidden):
        se.delete_post(conn, "fx_a", B, 20.0)
    with pytest.raises(se.Forbidden):
        se.delete_post(conn, "fx_a", "u_ghost", 20.0)
    assert se.delete_post(conn, "fx_a", A, 30.0)["post_deleted"] == 1
    with pytest.raises(se.Forbidden):
        se.delete_post(conn, "fx_a", B, 40.0)
    assert conn.execute("SELECT deleted_at FROM posts WHERE post_id = 'fx_a'").fetchone()[0] == 30.0


def test_delete_post_rollback() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "hello", "PUBLIC", 10.0)
    se.comment(conn, "cm_a", "fx_a", B, "nice", 20.0)
    se.react(conn, B, "POST", "fx_a", "LIKE", 40.0)
    conn.execute("CREATE TRIGGER t_block_react_del BEFORE DELETE ON reactions "
                 "BEGIN SELECT RAISE(ABORT, 'blocked'); END")
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        se.delete_post(conn, "fx_a", A, 50.0)
    assert conn.execute("SELECT deleted_at FROM posts WHERE post_id = 'fx_a'").fetchone()[0] is None
    assert conn.execute("SELECT deleted_at FROM comments WHERE comment_id = 'cm_a'").fetchone()[0] is None
    assert _count(conn, "reactions") == 1
    conn.execute("DROP TRIGGER t_block_react_del")
    conn.commit()
    assert se.delete_post(conn, "fx_a", A, 60.0) == {
        "post_deleted": 1, "comments_deleted": 1, "reactions_deleted": 1,
    }


def test_comment_validation_and_depth() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "root", "PUBLIC", 10.0)
    assert se.comment(conn, "cm_r", "fx_a", B, "root comment", 20.0) == "cm_r"
    assert se.comment(conn, "cm_d1", "fx_a", C, "depth 1", 21.0, parent_id="cm_r") == "cm_d1"
    assert se.comment(conn, "cm_d2", "fx_a", B, "depth 2", 22.0, parent_id="cm_d1") == "cm_d2"
    with pytest.raises(se.MaxDepthExceeded):
        se.comment(conn, "cm_d3", "fx_a", C, "depth 3", 23.0, parent_id="cm_d2")
    for bad in ("", "x" * 501, 123, None):
        with pytest.raises(se.InvalidBody):
            se.comment(conn, "cm_x", "fx_a", B, bad, 24.0)
    assert se.comment(conn, "cm_max", "fx_a", D, "x" * 500, 25.0) == "cm_max"
    with pytest.raises(se.UnknownUser):
        se.comment(conn, "cm_x", "fx_a", "u_ghost", "x", 26.0)
    with pytest.raises(se.UnknownPost):
        se.comment(conn, "cm_x", "fx_missing", B, "x", 26.0)
    rows = conn.execute(
        "SELECT comment_id, parent_id, depth, body FROM comments WHERE post_id = 'fx_a'"
    ).fetchall()
    got = {str(r[0]): (r[1], int(r[2])) for r in rows}
    assert got["cm_r"] == (None, 0)
    assert got["cm_d1"] == ("cm_r", 1)
    assert got["cm_d2"] == ("cm_d1", 2)
    assert got["cm_max"] == (None, 0)
    assert "cm_d3" not in got and "cm_x" not in got
    assert len(rows) == 4


def test_comment_parent_rules() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "root", "PUBLIC", 10.0)
    se.create_post(conn, "fx_b", A, "other", "PUBLIC", 11.0)
    se.comment(conn, "cm_a", "fx_a", B, "on a", 20.0)
    se.comment(conn, "cm_b", "fx_b", B, "on b", 21.0)
    with pytest.raises(se.UnknownComment):
        se.comment(conn, "cm_x", "fx_a", B, "x", 22.0, parent_id="nope")
    with pytest.raises(se.UnknownComment):
        se.comment(conn, "cm_x", "fx_a", B, "x", 22.0, parent_id="cm_b")
    with pytest.raises(se.UnknownComment):
        se.comment(conn, "cm_self", "fx_a", B, "x", 22.0, parent_id="cm_self")
    conn.execute("UPDATE comments SET deleted_at = 1.0 WHERE comment_id = 'cm_a'")
    conn.commit()
    with pytest.raises(se.UnknownComment):
        se.comment(conn, "cm_x", "fx_a", B, "x", 23.0, parent_id="cm_a")
    assert _count(conn, "comments") == 2


def test_comment_notifications_and_self() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "root", "PUBLIC", 10.0)
    se.comment(conn, "cm_a", "fx_a", B, "first", 20.0)
    assert _note_rows(conn, A) == [("COMMENT", B, "COMMENT", "cm_a")]
    assert se.notifications(conn, B) == []
    se.comment(conn, "cm_b", "fx_a", C, "reply", 30.0, parent_id="cm_a")
    assert _note_rows(conn, B) == [("REPLY", C, "COMMENT", "cm_b")]
    assert _note_rows(conn, A) == [("COMMENT", B, "COMMENT", "cm_a"),
                                   ("COMMENT", C, "COMMENT", "cm_b")]
    assert se.notifications(conn, C) == []
    # post author replies to B's comment: B gets REPLY, A gets nothing for own reply
    se.comment(conn, "cm_c", "fx_a", A, "author reply", 40.0, parent_id="cm_a")
    assert _note_rows(conn, B) == [("REPLY", C, "COMMENT", "cm_b"),
                                   ("REPLY", A, "COMMENT", "cm_c")]
    assert _note_rows(conn, A) == [("COMMENT", B, "COMMENT", "cm_a"),
                                   ("COMMENT", C, "COMMENT", "cm_b")]
    # reply to the post author's own comment: only COMMENT to A (no duplicate REPLY)
    se.comment(conn, "cm_d", "fx_a", B, "reply to author", 50.0, parent_id="cm_c")
    assert _note_rows(conn, A) == [("COMMENT", B, "COMMENT", "cm_a"),
                                   ("COMMENT", C, "COMMENT", "cm_b"),
                                   ("COMMENT", B, "COMMENT", "cm_d")]
    # self comment and self reply produce no notifications
    se.comment(conn, "cm_self", "fx_a", A, "self comment", 60.0)
    se.comment(conn, "cm_x", "fx_a", A, "self reply", 61.0, parent_id="cm_self")
    assert len(se.notifications(conn, A)) == 3
    # ordering: COMMENT before REPLY within one reply operation
    se.comment(conn, "cm_e", "fx_a", D, "dual", 70.0, parent_id="cm_a")
    assert _note_rows(conn, A)[-1] == ("COMMENT", D, "COMMENT", "cm_e")
    assert _note_rows(conn, B)[-1] == ("REPLY", D, "COMMENT", "cm_e")
    ids = [n["id"] for n in se.notifications(conn, A)]
    assert ids == sorted(ids)
    b_ids = [n["id"] for n in se.notifications(conn, B)]
    assert all(i > 0 for i in b_ids) and b_ids == sorted(b_ids)


def test_comment_duplicate_and_visibility() -> None:
    conn = _fresh()
    se.create_post(conn, "p_priv", A, "secret", "PRIVATE", 10.0)
    se.create_post(conn, "fx_a", A, "public", "PUBLIC", 11.0)
    se.comment(conn, "cm_a", "fx_a", B, "ok", 20.0)
    with pytest.raises(se.DuplicateComment):
        se.comment(conn, "cm_a", "fx_a", C, "dup", 21.0)
    assert _count(conn, "comments") == 1
    assert len(se.notifications(conn, A)) == 1
    with pytest.raises(se.PostUnavailable):
        se.comment(conn, "cm_x", "p_priv", B, "nope", 22.0)
    with pytest.raises(se.UnknownPost):
        se.comment(conn, "cm_x", "fx_missing", B, "nope", 22.0)
    se.delete_post(conn, "fx_a", A, 30.0)
    with pytest.raises(se.PostUnavailable):
        se.comment(conn, "cm_x", "fx_a", B, "after delete", 31.0)
    assert _count(conn, "comments") == 1


def test_comment_rollback_on_notify_failure() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "root", "PUBLIC", 10.0)
    conn.execute("CREATE TRIGGER t_block_notify BEFORE INSERT ON notifications "
                 "BEGIN SELECT RAISE(ABORT, 'blocked'); END")
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        se.comment(conn, "cm_a", "fx_a", B, "x", 20.0)
    assert _count(conn, "comments") == 0
    with pytest.raises(sqlite3.IntegrityError):
        se.follow(conn, B, A, 21.0)
    assert _count(conn, "follows") == 0
    conn.execute("INSERT INTO follows(follower_id, followee_id, created_at) VALUES (?, ?, 21.5)", (B, A))
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        se.create_post(conn, "fx_b", A, "y", "PUBLIC", 22.0)
    assert _count(conn, "posts") == 1
    conn.execute("DROP TRIGGER t_block_notify")
    conn.commit()
    assert se.comment(conn, "cm_a", "fx_a", B, "x", 23.0) == "cm_a"
    assert _count(conn, "comments") == 1


# -- reactions ---------------------------------------------------------------
def test_react_toggle_and_switch() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "root", "PUBLIC", 10.0)
    se.comment(conn, "cm_a", "fx_a", A, "c", 11.0)
    assert se.react(conn, B, "POST", "fx_a", "LIKE", 20.0) == "ADDED"
    row = conn.execute("SELECT kind, created_at FROM reactions WHERE user_id = ? AND "
                       "target_type = 'POST' AND target_id = 'fx_a'", (B,)).fetchone()
    assert (str(row[0]), float(row[1])) == ("LIKE", 20.0)
    assert se.react(conn, B, "POST", "fx_a", "LIKE", 21.0) == "REMOVED"
    assert _count(conn, "reactions") == 0
    assert se.react(conn, B, "POST", "fx_a", "LIKE", 22.0) == "ADDED"
    assert se.react(conn, B, "POST", "fx_a", "LOVE", 23.0) == "CHANGED"
    kind = conn.execute(
        "SELECT kind FROM reactions WHERE user_id = ? AND target_type = 'POST' AND target_id = 'fx_a'",
        (B,),
    ).fetchone()[0]
    assert kind == "LOVE"
    assert se.react(conn, B, "POST", "fx_a", "HAHA", 24.0) == "CHANGED"
    assert se.react(conn, B, "COMMENT", "cm_a", "HAHA", 25.0) == "ADDED"
    notes = se.notifications(conn, A)
    assert [(n["kind"], n["actor_id"], n["target_type"], n["target_id"]) for n in notes] == [
        ("REACTION", B, "POST", "fx_a"),
        ("REACTION", B, "POST", "fx_a"),
        ("REACTION", B, "COMMENT", "cm_a"),
    ]
    assert se.react(conn, A, "POST", "fx_a", "LIKE", 26.0) == "ADDED"
    assert len(se.notifications(conn, A)) == 3
    assert _count(conn, "reactions") == 3


def test_react_validation() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "root", "PUBLIC", 10.0)
    se.create_post(conn, "p_priv", A, "secret", "PRIVATE", 11.0)
    se.create_post(conn, "p_fo", A, "followers", "FOLLOWERS", 12.0)
    se.follow(conn, B, A, 1.0)
    se.comment(conn, "cm_a", "fx_a", A, "c", 13.0)
    se.comment(conn, "cm_b", "p_fo", B, "follower comment", 14.0)
    for bad_kind in ("ANGRY", "like", "", 123, None):
        with pytest.raises(se.InvalidReactionKind):
            se.react(conn, B, "POST", "fx_a", bad_kind, 20.0)
    for bad_type in ("USER", "user", "", 123, None):
        with pytest.raises(ValueError):
            se.react(conn, B, bad_type, "fx_a", "LIKE", 20.0)
    with pytest.raises(se.UnknownUser):
        se.react(conn, "u_ghost", "POST", "fx_a", "LIKE", 20.0)
    with pytest.raises(se.UnknownUser):
        se.react(conn, "u_ghost", "USER", "x", "ANGRY", 20.0)
    with pytest.raises(se.InvalidReactionKind):
        se.react(conn, B, "POST", "fx_missing", "ANGRY", 20.0)
    with pytest.raises(se.UnknownPost):
        se.react(conn, B, "POST", "fx_missing", "LIKE", 20.0)
    with pytest.raises(se.UnknownComment):
        se.react(conn, B, "COMMENT", "cm_missing", "LIKE", 20.0)
    with pytest.raises(se.PostUnavailable):
        se.react(conn, B, "POST", "p_priv", "LIKE", 20.0)
    with pytest.raises(se.UnknownComment):
        se.react(conn, C, "COMMENT", "cm_b", "LIKE", 20.0)
    se.delete_post(conn, "fx_a", A, 30.0)
    with pytest.raises(se.PostUnavailable):
        se.react(conn, A, "POST", "fx_a", "LIKE", 31.0)
    with pytest.raises(se.UnknownComment):
        se.react(conn, A, "COMMENT", "cm_a", "LIKE", 31.0)
    assert _count(conn, "reactions") == 0


def test_react_on_comment_notification() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "root", "PUBLIC", 10.0)
    se.comment(conn, "cm_a", "fx_a", B, "comment", 20.0)
    assert se.react(conn, C, "COMMENT", "cm_a", "LIKE", 30.0) == "ADDED"
    assert _note_rows(conn, B) == [("REACTION", C, "COMMENT", "cm_a")]
    assert _note_rows(conn, A) == [("COMMENT", B, "COMMENT", "cm_a")]
    assert se.react(conn, C, "COMMENT", "cm_a", "LOVE", 31.0) == "CHANGED"
    assert _note_rows(conn, B) == [("REACTION", C, "COMMENT", "cm_a")]
    assert se.react(conn, C, "COMMENT", "cm_a", "LOVE", 32.0) == "REMOVED"
    assert _note_rows(conn, B) == [("REACTION", C, "COMMENT", "cm_a")]
    assert se.react(conn, B, "COMMENT", "cm_a", "HAHA", 33.0) == "ADDED"
    assert _note_rows(conn, B) == [("REACTION", C, "COMMENT", "cm_a")]


def test_react_change_updates_created_at() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "root", "PUBLIC", 10.0)
    assert se.react(conn, B, "POST", "fx_a", "LIKE", 11.0) == "ADDED"
    assert se.react(conn, B, "POST", "fx_a", "LOVE", 22.0) == "CHANGED"
    row = conn.execute("SELECT kind, created_at FROM reactions WHERE user_id = ? AND "
                       "target_type = 'POST' AND target_id = 'fx_a'", (B,)).fetchone()
    assert (str(row[0]), float(row[1])) == ("LOVE", 22.0)
    assert se.react(conn, B, "POST", "fx_a", "LOVE", 33.0) == "REMOVED"
    assert _count(conn, "reactions") == 0


# -- feed --------------------------------------------------------------------
def test_feed_cursor_pagination_and_tiebreak() -> None:
    conn = _fresh()
    se.follow(conn, B, A, 1.0)
    se.create_post(conn, "fx_a", A, "one", "PUBLIC", 100.0)
    se.create_post(conn, "fx_b", A, "secret", "PRIVATE", 200.0)
    se.create_post(conn, "fx_c", A, "three", "FOLLOWERS", 300.0)
    se.create_post(conn, "fx_d", B, "mine", "PRIVATE", 350.0)
    se.create_post(conn, "fx_e", A, "five", "PUBLIC", 400.0)
    se.create_post(conn, "fx_f", A, "six", "PUBLIC", 500.0)
    se.create_post(conn, "fx_g", A, "seven", "PUBLIC", 500.0)
    se.create_post(conn, "fx_h", A, "eight", "PUBLIC", 500.0)
    se.create_post(conn, "fx_x", C, "stranger", "PUBLIC", 600.0)
    se.create_post(conn, "fx_z", A, "nine", "PUBLIC", 700.0)
    seen: list[str] = []
    cursor: str | None = None
    cursors: list[str | None] = []
    steps = 0
    while True:
        items, cursor = se.feed(conn, B, cursor=cursor, limit=3)
        seen.extend(it["post_id"] for it in items)
        cursors.append(cursor)
        steps += 1
        if cursor is None or steps > 10:
            break
    assert cursor is None, "pagination did not terminate"
    assert seen == ["fx_z", "fx_h", "fx_g", "fx_f", "fx_e", "fx_d", "fx_c", "fx_a"]
    assert cursors == ["500.0|fx_g", "350.0|fx_d", None]
    assert len(set(seen)) == len(seen)
    rest, nxt = se.feed(conn, B, cursor="500.0|fx_g", limit=20)
    assert [p["post_id"] for p in rest] == ["fx_f", "fx_e", "fx_d", "fx_c", "fx_a"]
    assert nxt is None
    page = rest[0]
    assert set(page) == {"post_id", "author_id", "body", "visibility", "created_at",
                         "updated_at", "deleted_at", "edit_count"}
    # own PRIVATE post is visible to its author only
    own, _ = se.feed(conn, B, limit=50)
    assert "fx_d" in [p["post_id"] for p in own]
    other, _ = se.feed(conn, C, limit=50)
    assert [p["post_id"] for p in other] == ["fx_x"]


def test_feed_validation() -> None:
    conn = _fresh()
    se.follow(conn, B, A, 1.0)
    se.create_post(conn, "fx_a", A, "one", "PUBLIC", 100.0)
    for bad_limit in (0, 51, -1, True, False, 2.5, "5", None):
        with pytest.raises(ValueError):
            se.feed(conn, B, limit=bad_limit)
    for bad_cursor in ("bad", "nan|fx_a", "inf|fx_a", "-inf|fx_a", "1.0|", "|fx_a",
                       "abc|fx_a", 123, ["100.0", "fx_a"]):
        with pytest.raises(ValueError):
            se.feed(conn, B, cursor=bad_cursor)
    with pytest.raises(se.UnknownUser):
        se.feed(conn, "u_ghost")
    with pytest.raises(se.UnknownUser):
        se.feed(conn, "u_ghost", limit=0)
    with pytest.raises(se.UnknownUser):
        se.feed(conn, "u_ghost", cursor="bad")
    with pytest.raises(ValueError):
        se.feed(conn, "", limit=5)
    items, nxt = se.feed(conn, B, limit=50)
    assert [i["post_id"] for i in items] == ["fx_a"] and nxt is None


def test_feed_limit_exact_and_next_cursor() -> None:
    conn = _fresh()
    se.follow(conn, B, A, 1.0)
    assert se.feed(conn, B) == ([], None)
    se.create_post(conn, "fx_a", A, "one", "PUBLIC", 100.0)
    se.create_post(conn, "fx_b", A, "two", "PUBLIC", 200.0)
    items, nxt = se.feed(conn, B, limit=2)
    assert [i["post_id"] for i in items] == ["fx_b", "fx_a"] and nxt is None
    items, nxt = se.feed(conn, B, limit=1)
    assert [i["post_id"] for i in items] == ["fx_b"] and nxt == "200.0|fx_b"
    items, nxt = se.feed(conn, B, cursor=nxt, limit=1)
    assert [i["post_id"] for i in items] == ["fx_a"] and nxt is None
    # cursor newer than every post returns the newest page
    items, nxt = se.feed(conn, B, cursor="999|zzz", limit=1)
    assert [i["post_id"] for i in items] == ["fx_b"]
    # cursor older than every post returns nothing
    assert se.feed(conn, B, cursor="0|zzz", limit=5) == ([], None)
    # limit defaults to FEED_PAGE_DEFAULT
    assert se.feed.__defaults__[-1] == se.FEED_PAGE_DEFAULT


def test_feed_after_unfollow_and_delete() -> None:
    conn = _fresh()
    se.follow(conn, B, A, 1.0)
    se.create_post(conn, "fx_a", A, "one", "PUBLIC", 100.0)
    se.create_post(conn, "p_own", B, "mine", "PUBLIC", 200.0)
    items, _ = se.feed(conn, B, limit=10)
    assert [i["post_id"] for i in items] == ["p_own", "fx_a"]
    se.unfollow(conn, B, A)
    items, _ = se.feed(conn, B, limit=10)
    assert [i["post_id"] for i in items] == ["p_own"]
    se.follow(conn, B, A, 2.0)
    se.delete_post(conn, "fx_a", A, 300.0)
    items, _ = se.feed(conn, B, limit=10)
    assert [i["post_id"] for i in items] == ["p_own"]
    se.create_post(conn, "fx_e", A, "after", "FOLLOWERS", 400.0)
    items, _ = se.feed(conn, B, limit=10)
    assert [i["post_id"] for i in items] == ["fx_e", "p_own"]


# -- notifications, stats, isolation, end to end -----------------------------
def test_notifications_isolation_and_mark_read() -> None:
    conn = _fresh()
    se.create_post(conn, "fx_a", A, "root", "PUBLIC", 10.0)
    se.follow(conn, B, A, 11.0)
    se.comment(conn, "cm_a", "fx_a", B, "first", 20.0)
    se.comment(conn, "cm_b", "fx_a", C, "reply", 30.0, parent_id="cm_a")
    se.comment(conn, "cm_c", "fx_a", A, "own", 31.0)
    assert [(n["kind"], n["actor_id"]) for n in se.notifications(conn, A)] == [
        ("FOLLOW", B), ("COMMENT", B), ("COMMENT", C),
    ]
    assert [(n["kind"], n["actor_id"]) for n in se.notifications(conn, B)] == [("REPLY", C)]
    assert se.notifications(conn, C) == []
    assert se.unread_count(conn, A) == 3
    assert se.unread_count(conn, B) == 1
    assert se.unread_count(conn, C) == 0
    notes_a = se.notifications(conn, A)
    assert all(n["read_at"] is None for n in notes_a)
    assert all(set(n) == {"id", "kind", "actor_id", "target_type", "target_id", "created_at",
                          "read_at"} for n in notes_a)
    first = notes_a[0]["id"]
    first_b = se.notifications(conn, B)[0]["id"]
    assert se.mark_read(conn, A, first, 40.0) == 1
    assert se.notifications(conn, A)[0]["read_at"] == 40.0
    assert se.unread_count(conn, A) == 2
    assert se.mark_read(conn, A, first, 41.0) == 0
    assert se.mark_read(conn, A, first_b, 41.0) == 0
    assert se.unread_count(conn, B) == 1
    assert se.mark_read(conn, B, first_b, 42.0) == 1
    assert se.unread_count(conn, B) == 0
    assert se.mark_read(conn, A, None, 43.0) == 2
    assert se.unread_count(conn, A) == 0
    assert se.notifications(conn, A, unread_only=True) == []
    assert [n["read_at"] for n in se.notifications(conn, A)] == [40.0, 43.0, 43.0]
    assert se.mark_read(conn, A, None, 44.0) == 0
    assert se.mark_read(conn, A, 999999, 45.0) == 0
    assert se.mark_read(conn, A, -5, 46.0) == 0
    ids = [n["id"] for n in se.notifications(conn, A)]
    assert ids == sorted(ids)


def test_notifications_unread_only_type() -> None:
    conn = _fresh()
    se.follow(conn, B, A, 1.0)
    for bad in (1, 0, "yes", None, []):
        with pytest.raises(ValueError):
            se.notifications(conn, A, unread_only=bad)
    with pytest.raises(ValueError):
        se.notifications(conn, "u_ghost", unread_only=1)
    with pytest.raises(se.UnknownUser):
        se.notifications(conn, "u_ghost")
    assert len(se.notifications(conn, A, unread_only=True)) == 1
    assert se.notifications(conn, A, unread_only=False)[0]["kind"] == "FOLLOW"


def test_mark_read_validation() -> None:
    conn = _fresh()
    with pytest.raises(ValueError):
        se.mark_read(conn, "", None, 1.0)
    for bad_id in (True, False, "1", 1.0, [1]):
        with pytest.raises(ValueError):
            se.mark_read(conn, A, bad_id, 1.0)
    with pytest.raises(ValueError):
        se.mark_read(conn, A, None, float("nan"))
    with pytest.raises(ValueError):
        se.mark_read(conn, "u_ghost", True, 1.0)
    with pytest.raises(se.UnknownUser):
        se.mark_read(conn, "u_ghost", None, 1.0)
    assert se.mark_read(conn, A, 1) == 0
    assert se.mark_read.__defaults__ == (None, 0.0)


def test_profile_stats() -> None:
    conn = _fresh()
    se.follow(conn, B, A, 1.0)
    se.follow(conn, C, A, 2.0)
    se.follow(conn, A, B, 3.0)
    se.create_post(conn, "fx_a", A, "one", "PUBLIC", 10.0)
    se.create_post(conn, "fx_b", A, "two", "PUBLIC", 20.0)
    se.comment(conn, "cm_a", "fx_a", A, "c", 30.0)
    se.comment(conn, "cm_b", "fx_a", B, "c2", 31.0)
    se.comment(conn, "cm_c", "fx_b", C, "c3", 32.0)
    assert se.profile_stats(conn, A) == {"posts": 2, "followers": 2, "following": 1, "comments": 1}
    se.delete_post(conn, "fx_b", A, 40.0)
    assert se.profile_stats(conn, A) == {"posts": 1, "followers": 2, "following": 1, "comments": 1}
    assert se.profile_stats(conn, C) == {"posts": 0, "followers": 0, "following": 1, "comments": 0}
    assert se.profile_stats(conn, B) == {"posts": 0, "followers": 1, "following": 1, "comments": 1}
    with pytest.raises(se.UnknownUser):
        se.profile_stats(conn, "u_ghost")
    with pytest.raises(ValueError):
        se.profile_stats(conn, "")


def test_isolation_file_connections(tmp_path: Path) -> None:
    db = tmp_path / "social.sqlite3"
    conn1 = sqlite3.connect(db)
    se.init_db(conn1)
    se.create_user(conn1, A, "hana", 0.0)
    se.create_user(conn1, B, "minho", 0.0)
    se.follow(conn1, B, A, 1.0)
    se.create_post(conn1, "fx_a", A, "hello", "PUBLIC", 10.0)
    se.comment(conn1, "cm_a", "fx_a", B, "nice", 20.0)
    se.react(conn1, B, "POST", "fx_a", "LIKE", 30.0)
    conn2 = sqlite3.connect(db)
    assert se.get_post(conn2, B, "fx_a")["body"] == "hello"
    items, nxt = se.feed(conn2, B, limit=10)
    assert [i["post_id"] for i in items] == ["fx_a"] and nxt is None
    assert se.unread_count(conn2, A) == 3
    assert se.mark_read(conn2, A, None, 40.0) == 3
    assert se.unread_count(conn1, A) == 0
    assert se.profile_stats(conn2, A) == {"posts": 1, "followers": 1, "following": 0, "comments": 0}
    conn1.close()
    conn2.close()


def test_end_to_end_cross_module() -> None:
    conn = _fresh()
    se.follow(conn, B, A, 1.0)
    se.follow(conn, C, A, 2.0)
    se.create_post(conn, "fx_a", A, "hello world", "PUBLIC", 100.0)
    se.create_post(conn, "p_priv", A, "secret", "PRIVATE", 101.0)
    assert se.edit_post(conn, "fx_a", A, "hello edited", 500.0) == 1
    assert se.edit_post(conn, "fx_a", A, "hello final", 1000.0) == 2
    with pytest.raises(se.EditWindowExpired):
        se.edit_post(conn, "fx_a", A, "late", 1000.001)
    se.comment(conn, "cm_a", "fx_a", B, "top", 1100.0)
    se.comment(conn, "cm_b", "fx_a", C, "reply", 1200.0, parent_id="cm_a")
    se.comment(conn, "cm_c", "fx_a", B, "reply2", 1300.0, parent_id="cm_b")
    with pytest.raises(se.MaxDepthExceeded):
        se.comment(conn, "cm_d", "fx_a", C, "too deep", 1400.0, parent_id="cm_c")
    assert se.react(conn, C, "POST", "fx_a", "LOVE", 1500.0) == "ADDED"
    assert se.react(conn, B, "COMMENT", "cm_a", "HAHA", 1501.0) == "ADDED"
    assert se.react(conn, C, "POST", "fx_a", "LOVE", 1502.0) == "REMOVED"
    items, _ = se.feed(conn, B, limit=20)
    assert [i["post_id"] for i in items] == ["fx_a"]
    assert items[0]["body"] == "hello final" and items[0]["edit_count"] == 2
    assert se.profile_stats(conn, A) == {"posts": 2, "followers": 2, "following": 0, "comments": 0}
    assert se.unread_count(conn, A) >= 4
    res = se.delete_post(conn, "fx_a", A, 2000.0)
    assert res == {"post_deleted": 1, "comments_deleted": 3, "reactions_deleted": 1}
    items, _ = se.feed(conn, B, limit=20)
    assert items == []
    assert se.profile_stats(conn, A) == {"posts": 1, "followers": 2, "following": 0, "comments": 0}
    assert se.profile_stats(conn, B) == {"posts": 0, "followers": 0, "following": 1, "comments": 0}
    assert se.unread_count(conn, B) == 2  # NEW_POST + REPLY from C
