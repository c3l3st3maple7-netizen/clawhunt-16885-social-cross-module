# 模型试做记录 · #16885

- **目的**：交付前验证 `instruction.md` 足以让模型从零实现任务并通过判分（AC5）。
- **试做模型**：`claude`（任务作者同系列模型；在隔离目录 `.trial-16885/` 中仅依据 `instruction.md` 与 `starter/` 桩重新实现，不参考 `solution/` 代码）。
- **试做时间**：2026-12-28T07:20:00Z（UTC）。
- **环境**：Python 3.12.16 · sqlite3 3.46.1 · 无网络（pytest 夹具禁用 socket）。
- **输入**：`instruction.md`（25,823 字符）+ `starter/app/*`（192 字符）；估算 `tokens_in = ceil(chars/4) = 6504`。
- **产出**：`.trial-16885/app/social_evolution.py`（614 行，22,281 字符）；估算 `tokens_out = ceil(chars/4) = 5571`。
- **判分（全量）**：`HARBOR_GATE_RUN=1 HARBOR_WORKDIR=.trial-16885 python3 -m pytest tests/test_outputs.py` → **`53 passed`**（exit 0，实测耗时 0.51s（pytest 自报 0.25s））。
- **结论**：`instruction.md` 中逐字列出的 23 个常量、15 个异常及基类、7 张表 DDL 列序与 CHECK、5 个索引、校验通则、16 个公共函数签名与默认值、各函数判定顺序、通知触发对照表、游标 `"ts|post_id"` 格式与排他规则、排序/tie-break、返回 dict 键与全部等号边界足以复现全部判分行为；无需查看参考解。
- **对抗性 QA 暴露的题面缺口（已在试做前修复）**：初版题面仅 30 行概述，未列公共符号、表结构、异常基类、判定顺序、通知对照表、游标解析规则、PRIVATE 不扇出 `NEW_POST`、等号边界与 SAVEPOINT 事务——见 `docs/PROVENANCE.md`（16 项）。
- **局限**：不是第三方盲测模型；token 为字符数估算（未接真实分词器）。
