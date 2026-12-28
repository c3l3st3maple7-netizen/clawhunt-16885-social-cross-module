# Harbor 任务环境 · #16885 社交内容平台跨模块功能演进：帖子编辑修订、可见性分级、关注关系、评论树深度、互动切换、通知扇出与游标信息流

- 类型：跨模块功能演进 · 领域：社交内容 · 难度：expert · 超长程（Ultra Long Horizon，估算 18h / 72h 窗口）
- 运行时：Python 3.12.16 + SQLite（标准库 `sqlite3` 单文件），**无网络、无第三方运行期依赖**
- 入口：`sh scripts/run.sh`（版本 → 结构校验 → 空提交必失败 → 参考解注入 → 变异测试 → 参考解 pytest -v → ruff → mypy）

## 目录（1:1 文件清单）

| 路径 | 说明 |
|---|---|
| `task.yaml` | Harbor 任务定义（id=16885、expert、harbor、grading 开关） |
| `instruction.md` | 完整任务说明（背景、逐字 23 常量/15 异常/7 表 DDL/5 索引、校验通则、16 个公共函数签名与判定顺序、通知触发对照表、游标与格式约定、边界与判分） |
| `milestones.json` | 6 个里程碑拆解、`depends_on` + 显式 `edges`（8 条）、每里程碑检查点/检查命令、遥测字段与 `log_path` |
| `docs/dag.md` | 依赖图（Mermaid）+ 里程碑检查点表 + 遥测说明 |
| `environment/README.md` | 运行时/网络/依赖说明与复现步骤 |
| `environment/requirements-dev.txt` | 仅判分工具：`pytest>=8`、`ruff>=0.5`、`mypy>=1.10`、`PyYAML>=6.0` |
| `environment/check_env.py` | 运行时自检（Python ≥ 3.12、sqlite ≥ 3.35、关键文件与判分工具齐全） |
| `starter/app/{__init__,social_evolution}.py` | 空提交骨架（192 字节 `NotImplementedError` 桩） |
| `solution/solve.sh` + `solution/app/{__init__,social_evolution}.py` | 参考解注入脚本与完整参考实现 |
| `tests/test_outputs.py` | 判分测试（53 条：14 条包级检查 + 39 条行为/边界/对抗性用例，含禁网夹具） |
| `scripts/run.sh` | 一键 gates（`100755`），结果写入 `docs/test-results.txt`（已脱敏绝对路径） |
| `scripts/validate_structure.py` | 结构/DAG/遥测/审计/许可/变异/确定性/参数化 SQL/输入守卫/SAVEPOINT/幂等 DDL 静态校验 |
| `scripts/mutation_check.py` | 变异测试：全部语义变异体被杀 → `docs/mutation_report.json` |
| `scripts/run_milestones.py` | 按拓扑序回放里程碑检查并写 `docs/run-telemetry.jsonl` |
| `docs/SOURCES.md` / `docs/PROVENANCE.md` / `LICENSE` | 来源与授权说明、可追溯与对抗性 QA 加固记录、授权全文 |
| `docs/audit_record.json` / `docs/model-trial.md` / `docs/anti-cheat-audit.md` | 模型试做（completed/passed）与反作弊审计（7 项 pass） |
| `docs/test-results.txt` / `docs/mutation_report.json` / `docs/run-telemetry.jsonl` | 实测产物（每次 gate 重新生成） |
| `.github/workflows/ci.yml` | GitHub Actions：Python 3.12 上跑 `check_env.py` + `sh scripts/run.sh` + 遥测回放 |
| `.gitignore` | 排除缓存、venv、试做目录、临时 DB |

## 复现（干净环境）

```sh
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -r environment/requirements-dev.txt
python environment/check_env.py
sh scripts/run.sh
python3 scripts/run_milestones.py
```

退出码 0 且最后一行输出 `ALL GATES PASSED` 表示环境可稳定复现（`docs/test-results.txt` 保存已脱敏原样输出）。

## 实测结果（Python 3.12.16，见 `docs/test-results.txt`）

- 结构校验：`ok: true`（6 milestones / 8 dag_edges / acyclic / telemetry_rows 6 / mutants 72）
- 空提交：退出码非 0 — `39 failed, 14 passed`（starter 桩 39 条行为用例全部报错）
- 参考解：`53 passed in 0.25s`
- 变异测试：**72/72 killed，kill_rate 1.0**
- `ruff`：`All checks passed!` · `mypy`：`Success: no issues found in 2 source files`
- 模型试做（洁净室，仅依据 `instruction.md` + `starter/`）：`53 passed`（614 行，tokens 估算 in 6504 / out 5571，见 `docs/audit_record.json`）

## 验收标准（AC）1:1 对照

| # | 验收标准 | 交付物 / 机制 | 测试 / 证据 |
|---|---|---|---|
| 1 | 一个 Harbor 任务环境「社交内容·跨模块功能演进」：任务说明、环境、参考解、判分测试齐全，环境可稳定复现 | `task.yaml`、`instruction.md`、`environment/`、`solution/`、`tests/`、`scripts/run.sh`（100755） | `test_task_yaml_and_layout`、`test_environment_manifest`、`test_environment_self_check`、`test_instruction_documents_public_api`；`sh scripts/run.sh` 退出 0 |
| 2 | 参考解通过判分，空提交不通过 | `solution/solve.sh` 注入参考实现；starter 为 `NotImplementedError` 桩 | `scripts/run.sh` 第 2/7 步（空提交 39 failed, 14 passed，exit 1）与第 5/7 步（参考解 53 passed） |
| 3 | 测试经变异测试验证并附结果 | `scripts/mutation_check.py` 72 个语义变异体 → `docs/mutation_report.json`（含每个变异体失败用例） | `test_mutation_report`（mutants 72, killed 72, kill_rate 1.0） |
| 4 | 附里程碑拆解、依赖图、各里程碑检查点 | `milestones.json`（6 里程碑 + 8 条显式 `edges`）、`docs/dag.md`（Mermaid）、`docs/run-telemetry.jsonl`（6 行 8 字段） | `test_milestones_dag`、`test_telemetry_records`、`scripts/run_milestones.py` 6/6 exit 0 |
| 5 | 交付前完成一次模型试做与反作弊审计并附记录 | `docs/audit_record.json`、`docs/model-trial.md`、`docs/anti-cheat-audit.md` | `test_audit_record_schema`（completed/passed、tokens、7 项检查全 pass） |
| 6 | 附来源与授权说明 | `docs/SOURCES.md`、`docs/PROVENANCE.md`、`LICENSE` | `test_sources_license`（原创/AI 训练/授权/许可/不含任何真实生产数据；LICENSE 含 AI training/evaluation/modify/redistribute） |

## 任务实现摘要（参考解 · `app/social_evolution.py`）

- 表：`users`、`follows`、`posts`、`post_revisions`、`comments`、`reactions`、`notifications`（`init_db` 幂等 `CREATE TABLE/INDEX IF NOT EXISTS`；5 个索引；全部 SQL 参数化）。
- 校验：`_require_identifier`（非空 `str`、不裁剪）、`_require_body`（`str` + 闭区间长度 → `InvalidBody`）、`_require_finite`（拒 `bool`、拒 `NaN`/`Inf`）、`_require_int`（拒 `bool`）、`_require_bool`。
- 关注：`follow` 自关注 `SelfFollow`、重复幂等 `False`（先于上限）、`MAX_FOLLOWING=500` → `FollowLimitReached`、`FOLLOW` 通知；`unfollow` 返回行数布尔。
- 帖子：`create_post` `InvalidVisibility`/`InvalidBody`/`DuplicatePost`，`PUBLIC`/`FOLLOWERS` 按 `follower_id ASC` 扇出 `NEW_POST`（`PRIVATE` 不扇出）；`can_view` 三级矩阵 + 软删；`edit_post` 作者 `Forbidden`、软删 `PostUnavailable`、`now - created_at > 900` 超窗（等号允许）、`post_revisions` 与 `edit_count` 同步。
- 删除：`delete_post` 作者 `Forbidden`，SAVEPOINT 内软删评论、清空帖子与评论互动（含此前已软删评论的残留互动）、置 `deleted_at/updated_at`，返回 3 键计数，二次调用全 0。
- 评论：深度 0..2、第 4 层 `MaxDepthExceeded`；父评论同帖且未删；`COMMENT`（帖子作者）+ `REPLY`（父评论作者且 ≠ 帖子作者）；不通知本人。
- 互动：`react` `ADDED`/`REMOVED`/`CHANGED` 三态；仅 `ADDED` 写 `REACTION` 通知；`InvalidReactionKind`/`ValueError(target_type)`/`UnknownPost`/`UnknownComment`/`PostUnavailable`。
- 信息流：`feed` 键集游标 `"<created_at>|<post_id>"` 排他分页，`ORDER BY created_at DESC, post_id DESC`，`next_cursor` 仅当总数 > limit；`limit` 1..50 非 bool；cursor NaN/Inf/空 pid 拒绝。
- 通知/统计：`notifications` `ORDER BY id ASC` + 用户隔离 + `unread_only` bool 严格；`mark_read` 行数（别家 id/已读/负数 0 行）；`profile_stats` 未删口径。
- 事务：多表写入包在 `SAVEPOINT social_write`，异常 `ROLLBACK TO SAVEPOINT` 后重抛（触发器 ABORT 用例验证零残留）。

## 已知范围与限制

- 本任务为离线环境（SQLite 单文件、无网络），不含真实消息队列、缓存或分布式锁；并发写竞争未纳入考核。
- 仅提供 Python 3.12 目标环境（CI 与本地均为 3.12.x）。
- `feed` 的键集分页在内存中过滤 `can_view` 后切片，面向本题规模（数百帖）；不考核大数据量索引优化。
- 时间戳以调用方传入的 `now` 为准，不校验单调递增；调用方须保证时间来源可信。
- 模型试做由任务作者同系列模型在隔离目录完成，非第三方盲测；token 数为字符数估算。
