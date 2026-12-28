# 里程碑拆解与依赖图 · #16885

## 依赖图（Mermaid）

```mermaid
graph TD
  M1["M1 环境与表结构骨架<br/>check_env.py + validate_structure.py"]
  M2["M2 用户、关注关系与通知扇出<br/>pytest -k 'constants or init_db or guards or create_user or follow or unfollow'"]
  M3["M3 帖子发布、编辑窗口修订与可见性分级<br/>pytest -k 'create_post or can_view or get_post or edit_window or edit_post'"]
  M4["M4 软删除级联、评论树深度与回复通知<br/>pytest -k 'delete_post or comment'"]
  M5["M5 互动切换、游标信息流、通知已读与统计<br/>pytest -k 'react or feed or notifications or profile_stats or isolation_file or end_to_end or mark_read'"]
  M6["M6 判分测试、变异、审计与文档<br/>sh scripts/run.sh"]
  M1 --> M2
  M2 --> M3
  M2 --> M4
  M3 --> M4
  M3 --> M5
  M4 --> M5
  M3 --> M6
  M5 --> M6
```

## 里程碑与检查点

| 里程碑 | 依赖 | 检查点 | 检查命令 | 估算（分钟） |
|---|---|---|---|---|
| M1 环境与表结构骨架 | — | Python ≥ 3.12、SQLite ≥ 3.35、关键文件齐全；`validate_structure.py` 通过；`init_db` 幂等建 7 表 + 5 索引且列序一致 | `python3 environment/check_env.py && python3 scripts/validate_structure.py` | 90 |
| M2 用户、关注关系与通知扇出 | M1 | 常量与 15 异常层次；`bool`/`NaN`/`Inf`/空串守卫；`create_user` 重复 `DuplicateHandle`；`follow` 自关注/幂等/500 上限/`FOLLOW` 通知；`unfollow` 返回值 | `python3 -m pytest tests/test_outputs.py -k 'constants or init_db or guards or create_user or follow or unfollow' -q` | 90 |
| M3 帖子发布、编辑窗口修订与可见性分级 | M2 | `visibility`/`body` 校验；`NEW_POST` 扇出（PRIVATE 不扇出、按 `follower_id` 升序）；`can_view` 三级矩阵；900 等号边界与超窗 `EditWindowExpired`；`post_revisions` 与 `edit_count` 一致 | `python3 -m pytest tests/test_outputs.py -k 'create_post or can_view or get_post or edit_window or edit_post' -q` | 90 |
| M4 软删除级联、评论树深度与回复通知 | M2, M3 | `delete_post` 级联计数（含残留互动）且二次全 0、失败 SAVEPOINT 回滚；评论深度 0..2 允许、3 `MaxDepthExceeded`；父评论同帖/未删校验；`COMMENT`/`REPLY` 通知不重复、不通知本人 | `python3 -m pytest tests/test_outputs.py -k 'delete_post or comment' -q` | 120 |
| M5 互动切换、游标信息流、通知已读与统计 | M3, M4 | `ADDED`/`REMOVED`/`CHANGED` 三态与仅 `ADDED` 通知；键集游标 `"ts\|post_id"` 排他分页无重复无遗漏、tie-break `post_id DESC`、cursor NaN 拒绝、limit bool 拒绝；通知按 `id ASC` 与用户隔离；`mark_read` 行数；`profile_stats` 未删口径 | `python3 -m pytest tests/test_outputs.py -k 'react or feed or notifications or profile_stats or isolation_file or end_to_end or mark_read' -q` | 120 |
| M6 判分测试、变异、审计与文档 | M3, M5 | 空提交失败、参考解全量通过、全部变异被杀、ruff/mypy 0、模型试做与反作弊审计 completed/passed、遥测 6/6 | `sh scripts/run.sh` | 150 |

依赖边（8 条）：M1→M2, M2→M3, M2→M4, M3→M4, M3→M5, M4→M5, M3→M6, M5→M6（与 `milestones.json` 的 `edges` 一致）。

## 遥测记录

`scripts/run_milestones.py` 按拓扑序回放每个里程碑的检查命令，并写出 `docs/run-telemetry.jsonl`；
每行包含 `milestone_id, timestamp, started_at, finished_at, wait_ms, tokens_in, tokens_out, agent_turns`
（另附 `check`, `exit_code`, `duration_ms`, `mode`）。回放为确定性 shell / pytest 工作，不调用 LLM，
因此 token 与 turn 计数为 0；`wait_ms` 记录检查前的外部等待（回放无等待，为 0）；
`started_at` / `finished_at` / `timestamp` 为真实 UTC 时间戳，`duration_ms` 为实测耗时。
