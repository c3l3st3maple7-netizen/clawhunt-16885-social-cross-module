# 可追溯性 / Provenance · #16885

| 项 | 内容 |
|---|---|
| 任务 ID | 16885 |
| 标题 | 社交内容平台跨模块功能演进：帖子编辑修订、可见性分级、关注关系、评论树深度、互动切换、通知扇出与游标信息流 |
| 类型 / 领域 | 跨模块功能演进 · 社交内容 · expert · Ultra Long Horizon（估算 18h / 72h 窗口） |
| 作者 | maple-api（原创，2026-12-25 初版；2026-12-28 对抗性 QA 加固） |
| 初版位置 | 本地 PoC `bids-20261225/16885`（归档，不改动） |
| 加固版本 | `poc-16885`（本仓库，公开 GitHub 仓库交付） |
| 构造方式 | 依据题面规格从零编写参考解、判分测试、变异体、遥测回放与审计记录；未使用任何第三方代码、题面或数据集 |
| 外部素材 | 无。所有用户、handle、帖子、评论、通知示例与时间戳均为测试内联生成的虚构夹具 |
| 真实数据 / 凭证 / 隐私 | 无（审计脚本对夹具字面量与凭证形态做静态扫描，0 命中） |
| 运行期依赖 | Python 3.12 标准库 + sqlite3（PSF License / Public Domain） |
| 判分工具依赖 | pytest、ruff、mypy、PyYAML（MIT 系许可，仅开发/判分） |
| 授权 | 见根目录 `LICENSE` 与 `docs/SOURCES.md`：允许买方用于 AI 模型训练与评测、改写加工与再分发 |
| 复现产物 | `docs/test-results.txt`（`sh scripts/run.sh` 原样输出，绝对路径已脱敏）、`docs/mutation_report.json`、`docs/run-telemetry.jsonl`、`docs/audit_record.json` |
| 提交历史 | 公开仓库 `clawhunt-16885-social-cross-module` 的 Git 提交保留每一步构造记录 |

## 对抗性 QA 加固记录（2026-12-28）

| # | 发现 | 处置 |
|---|---|---|
| 1 | 初版 `instruction.md` 仅 31 行 / 3,699 字符概述：未列 23 个公共常量取值、15 个异常类及基类、7 张表 DDL 列序与 CHECK、5 个索引、16 个函数签名与默认值、各函数判定顺序、通知触发对照表、`feed` 游标 `"ts\|post_id"` 格式与解析规则、排序/tie-break、返回 dict 键、`NEW_POST` 扇出、`can_view` 签名、等号边界与 SAVEPOINT 事务 → 仅依据题面的模型必然漏实现或口径不一致 | 重写 `instruction.md`（25,823 字符）：逐字列全上述规格与顺序；`test_instruction_documents_public_api`（89 个符号 + 32 个短语）与 `validate_structure.py` 每次 gate 复核 |
| 2 | `init_db` 用 `CREATE TABLE`（非 `IF NOT EXISTS`）：重复调用抛 `OperationalError: table already exists`；无任何索引 | 全部改 `IF NOT EXISTS`，新增 5 个索引（`idx_posts_feed` 等）；`test_init_db_idempotent_and_schema` 锁定 7 张表精确列序、CHECK 约束与 5 个索引名并验证二次调用保留数据 |
| 3 | `create_post` 对 `PRIVATE` 帖子也向全部关注者写 `NEW_POST` 通知：私密帖的存在与 `post_id` 泄露给关注者（且通知扇出顺序依赖插入顺序） | `NEW_POST` 仅对 `PUBLIC`/`FOLLOWERS` 扇出；按 `follower_id ASC` 排序插入；`test_create_post_new_post_fanout` 验证 PRIVATE 零通知、全局通知 id 顺序与取关后不再扇出 |
| 4 | `now` 未做 `bool`/`NaN`/`Inf` 校验：`now=NaN` 时 `now - created_at > 900` 恒为假——**编辑窗口被永久绕过**，且 `NaN` 时间戳入库；`now=True` 被当作 1.0 接受；`limit` 接受 `True`（`bool` 是 `int` 子类）与非整数 `2.5`（切片抛 `TypeError`） | 新增 `_require_finite`（拒 `bool`、拒 `NaN`/`Inf`）、`_require_int`（拒 `bool`）、`_require_bool`；`test_identifier_and_number_guards`、`test_feed_validation`、`test_mark_read_validation` 覆盖 `True/False/NaN/Inf/-Inf/"1.0"/None/2.5` |
| 5 | `feed` 游标解析仅 `float(ts_part)`：`"nan\|p"`、`"inf\|p"` 被接受（比较恒假/恒真，静默返回空或全量）；`"1.0\|"` 空 post_id 被接受；cursor 非 `str`（如整数）语法错误不一致 | `_parse_cursor` 要求含 `\|` 的 `str`、`\|` 后 `strip()` 非空、前缀可解析且 `math.isfinite`；违反一律 `ValueError`；`test_feed_validation` 覆盖 9 类畸形 cursor |
| 6 | 标识符完全不校验：空串/全空白 `user_id`、`handle`、`post_id`、`comment_id` 可入库；非 `str` 标识符被 `str(...)` 强转后按 Unknown 处理或写入 | `_require_identifier`（`str` 且 `strip()` 非空，不裁剪原样存储）用于全部 16 个函数；`test_identifier_and_number_guards` 逐函数覆盖 5 类非法值 |
| 7 | `body`/`new_body` 非 `str` 时 `len(body)` 抛 `TypeError`（500 泄漏）；`edit_post` 的 `InvalidBody` 与 `Forbidden`/窗口校验顺序未定义 | `_require_body` 对非 `str` 与越界统一抛 `InvalidBody`；题面写明校验顺序（作者 `Forbidden` 先于正文，正文先于窗口），`test_edit_post_invalid_body` 与 `test_create_post_validation` 锁定 |
| 8 | 多表写入无事务回滚：`delete_post`（软删评论 → 删互动 → 软删帖子）、`edit_post`（UPDATE posts + INSERT revision）、`comment`/`follow`/`create_post`/`react(ADDED)`（写行 + 写通知）中途异常时先写入的行留在未提交事务里，调用方一旦 commit 就留下半完成状态 | 全部包进 `SAVEPOINT social_write`，异常 `ROLLBACK TO SAVEPOINT` 后重抛；`test_delete_post_rollback`（`BEFORE DELETE ON reactions` ABORT）与 `test_comment_rollback_on_notify_failure`（`BEFORE INSERT ON notifications` ABORT：评论/关注/发帖全部零残留，移除触发器后同 ID 可重试） |
| 9 | `delete_post` 级联只收集未删评论 ID 来清互动：此前已软删评论上的残留 `reactions` 行不会被删除，返回计数与库内状态不一致 | 收集该帖**全部**评论 ID 清互动（`reactions_deleted` 含残留），`comments_deleted` 只计本次软删行数；`test_delete_post_cascade_counts_and_idempotent` 预置软删评论 + 残留互动，断言 `{1,3,5}` 与表内 0 行 |
| 10 | 各函数判定顺序（`UnknownPost` / `PostUnavailable` / `Forbidden` / `InvalidBody` / `EditWindowExpired`；`delete_post` 的作者判定先于已删判定、`edit_post` 的已删判定先于作者判定；`react` 的 `UnknownUser` → `target_type` → `kind` → 目标解析）未定义，实现间口径必然漂移 | `instruction.md` 逐函数写明“先到先抛”顺序；`test_delete_post_forbidden_and_unknown`、`test_edit_post_forbidden_deleted_unknown`、`test_react_validation`、`test_comment_duplicate_and_visibility` 等逐条锁定 |
| 11 | `create_user` 重复 `user_id` 时抛 `DuplicateHandle(handle)`（参数是被拒对象的新 handle 而非冲突项）；重复判定与 `now` 校验顺序未定义；`unfollow` 不校验标识符 | 重复 `user_id` 抛 `DuplicateHandle(user_id)`、重复 `handle` 抛 `DuplicateHandle(handle)`；顺序为 标识符 → `now` → 重复；`unfollow` 校验标识符但不要求用户存在；`test_create_user_and_duplicates`/`test_create_user_validation_order`/`test_unfollow_validation` |
| 12 | `notifications(unread_only=...)` 接受任意真值（`1`、`"yes"`）；`mark_read(notification_id=True)` 被当作 id=1、浮点 `1.0` 被接受；跨用户 id 与负数 id 行为未定义 | `unread_only` 必须是 `bool`；`notification_id` 为 `None` 或非 `bool` 整数；跨用户/已读/不存在/负数一律 0 行不抛异常；`test_notifications_isolation_and_mark_read`、`test_notifications_unread_only_type`、`test_mark_read_validation` |
| 13 | `can_view` 对畸形 `post` 入参（非 dict、缺键）抛 `KeyError`/`TypeError`；作者对伪造的未知 `visibility` 仍可见的语义未写明；非 `str` `viewer_id` 未拒绝 | `can_view` 校验 `viewer_id` 标识符与 `post` 必须含 `author_id`/`visibility`/`deleted_at`（否则 `ValueError`）；未知 `visibility` 对非作者返回 `False`；`test_can_view_matrix` 锁定三级矩阵、未注册 viewer、软删、未知 visibility |
| 14 | 评论深度/父评论边界未逐条锁定：跨帖父评论、已软删父评论、自引用 `parent_id == comment_id`、父评论作者即帖子作者时是否重发 `REPLY`、`COMMENT`/`REPLY` 写入顺序、评论者本人是帖子作者时不通知 | 题面写明深度 0..2、第 4 层 `MaxDepthExceeded`、父评论同帖且未删；`REPLY` 仅在 `parent_author != post_author` 且非本人时发送，顺序先 `COMMENT` 后 `REPLY`；`test_comment_validation_and_depth`、`test_comment_parent_rules`、`test_comment_notifications_and_self` |
| 15 | `react` 仅 `ADDED` 写通知、`CHANGED` 更新 `kind`/`created_at`、`REMOVED` 删行；对不可见帖子的评论抛 `UnknownComment` 而非 `PostUnavailable`；`target_type` 非法抛 `ValueError` 而非 `InvalidReactionKind` —— 均为隐式行为，无测试与文档 | 全部写入题面并加常量 `TARGET_*`/`NOTIF_*`/`REACTION_*`；`test_react_toggle_and_switch`、`test_react_validation`、`test_react_on_comment_notification`、`test_react_change_updates_created_at` 锁定 |
| 16 | 初版判分测试 17 条、变异仅 3 个、`audit_record.json` 为 `pending`、无模型试做/反作弊审计/环境清单/许可/依赖图/遥测/CI/README AC 对照 | 扩充为 **53 条测试**（14 条包级 + 39 条行为/边界/对抗）、**72 个语义变异体**全部被杀（`docs/mutation_report.json` 记录每个变异体的失败测试名）、7 项反作弊审计（`docs/anti-cheat-audit.md`）、洁净室模型试做（614 行 / 53 passed，`docs/model-trial.md`）、`environment/`、`LICENSE`、`docs/{PROVENANCE,model-trial,anti-cheat-audit,dag}.md`、`docs/run-telemetry.jsonl`、`.github/workflows/ci.yml` 全量补齐 |

## 评测维度加固（新增覆盖）

- **边界值**：`now - created_at == 900.0` 允许、`900.001` 拒绝、负差允许；`body` 空串/2000/2001 与 `" "`（不裁剪）；评论 500/501；关注恰好 500 允许、第 501 个拒绝（重复关注在上限下仍返回 `False`）；评论深度 0/1/2 允许、3 拒绝；`feed` 恰好 `limit` 条时 `next_cursor=None`；`mark_read` 已读/跨用户/负数/不存在 0 行。
- **事务 / 幂等**：`delete_post` 中途 `BEFORE DELETE` ABORT 全量回滚；`comment`/`follow`/`create_post` 通知写入 ABORT 全量回滚且移除触发器后可重试；重复 `init_db` 保留数据；二次 `delete_post` 返回全 0 且不改 `deleted_at`。
- **隔离性**：`test_isolation_file_connections` 用同一 SQLite 文件的两个连接验证提交对另一连接可见（帖子、feed、通知、已读、统计）；通知按 `user_id` 严格隔离，跨用户 `mark_read` 无效。
- **安全 / 合规**：`can_view` 对未注册 viewer 返回 `False`；`PRIVATE` 帖不入他人 feed 且不扇出 `NEW_POST`；被关注者的 `PRIVATE` 帖在 feed 中被 `can_view` 过滤；`POST` 到已删帖 `PostUnavailable`、到已级联软删评论 `UnknownComment`；全 SQL 参数化；无时钟/随机源。
