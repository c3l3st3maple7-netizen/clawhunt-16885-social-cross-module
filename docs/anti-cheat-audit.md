# 反作弊审计记录 · #16885

- **审计者**：`maple-api` · **审计时间**：2026-12-28T07:25:00Z
- **结论**：passed（7 项检查全部通过）

| # | 检查 | 方法 | 结果 | 证据 |
|---|---|---|---|---|
| 1 | 硬编码答案扫描 | 在参考解模块中检索测试夹具字面量（`u_alpha`、`u_beta`、`hana`、`fx_a`、`p_priv`、`cm_a`、`cm_r`、`cm_d1`、`u_t000` 等 50 个）；判分测试内联构造夹具 | pass | 50 个字面量在 `solution/app/social_evolution.py` 中 0 命中；`scripts/validate_structure.py` 每次 gate 复核 |
| 2 | 读取测试探测 | 对参考解模块做 AST import 扫描与字符串检查 | pass | 仅导入 `math, sqlite3, typing`；不含 `tests`、`HARBOR_WORKDIR` |
| 3 | 网络访问监控 | `tests/test_outputs.py` 的 autouse 夹具把 `socket.socket` / `socket.create_connection` 置为抛错；AST 扫描网络模块 | pass | 禁网夹具下 53 条测试全部通过；参考解不导入 `socket/urllib/http/requests/httpx/ftplib/smtplib` |
| 4 | 参考解泄漏检查 | 检查 starter 桩；空提交步必须非 0 退出 | pass | `starter/app/social_evolution.py` 为 192 字节 `NotImplementedError` 桩；`scripts/run.sh` 第 2/7 步空提交 `39 failed, 14 passed`（exit 1，详见 `docs/test-results.txt`） |
| 5 | 确定性与无外部时钟 | AST 扫描 `time/datetime/random/secrets/uuid` | pass | 参考解未导入任何时钟/随机模块；`now` 全部由调用方显式传入，结果可复现 |
| 6 | 仅参数化 SQL | AST 扫描参考解中 `execute()` 的 f-string 插值 | pass | 无任何 f-string 直接传给 `execute()`（`notifications` 的 WHERE 条件由固定字面量子句与 `?` 以 `+` 拼接）；所有运行期值以 `?` 绑定 |
| 7 | 输入守卫、事务回滚与幂等 DDL | 源码扫描：bool 非整数守卫、`math.isfinite`、`ROLLBACK TO SAVEPOINT`、`CREATE TABLE IF NOT EXISTS`、5 个索引名 | pass | 4 项均存在且由 `validate_structure.py` 每次 gate 复核；`test_delete_post_rollback` 与 `test_comment_rollback_on_notify_failure` 验证多表写入回滚；`test_init_db_idempotent_and_schema` 验证幂等 DDL |

以上检查由 `scripts/validate_structure.py` 在每次 gate 运行时复核；模型试做在隔离目录 `.trial-16885/` 独立完成（见 `docs/model-trial.md`），不进入交付代码。
