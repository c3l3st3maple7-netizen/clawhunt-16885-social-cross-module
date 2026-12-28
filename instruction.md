# 任务：社交内容平台跨模块功能演进：帖子编辑修订、可见性分级、关注关系、评论树深度、互动切换、通知扇出与游标信息流

## 背景

一个社交内容产品从发帖起步，陆续长出关注、评论、点赞、通知和信息流：帖子能编辑但历史版本没留、删帖后评论和点赞还挂在外面、私密帖在信息流里泄露、评论能无限嵌套、重复点赞会报错、通知发错人、信息流分页一刷新就重复或漏条。团队需要把这些跨模块联动做成可复现、可判分的演进环境。

交付物是一个 **Harbor 任务环境**（`task.yaml`、`instruction.md`、`milestones.json`、`environment/`、`starter/`、`solution/`、`tests/`、`scripts/`、`docs/`、`.github/workflows/ci.yml`），其中判分对象是提交目录 `$HARBOR_WORKDIR` 下的 `app/social_evolution.py`。

## 环境约定

- Python 3.12；运行期仅使用标准库（`math`、`sqlite3`、`typing`），无网络访问，无第三方 SDK。判分/开发工具 `pytest`、`ruff`、`mypy`、`PyYAML` 只在开发与判分阶段使用。
- 数据库为 SQLite（`sqlite3` 模块，传 `sqlite3.Connection`），全部 SQL 必须使用 `?` 占位符**参数化**，禁止把运行期值拼进 SQL 字符串。
- 时间戳统一为 Unix 秒（`float`），时区无关；所有时间由调用方以 `now` 参数传入，实现不得读取系统时钟或随机源（禁止 `import time/datetime/random/secrets/uuid`）。
- 运行期配置只读环境变量；代码内不得出现任何真实凭证、真实个人数据或生产数据。
- 所有公开函数与异常位于模块 `app.social_evolution`（测试以 `importlib.import_module("app.social_evolution")` 导入）。`starter/` 中的同名模块为 `NotImplementedError` 桩，空提交必须判分失败。

## 公开常量（逐字一致）

| 常量 | 值 | 含义 |
|---|---|---|
| `VISIBILITIES` | `frozenset({"PUBLIC", "FOLLOWERS", "PRIVATE"})` | 合法可见性 |
| `REACTION_KINDS` | `frozenset({"LIKE", "LOVE", "HAHA"})` | 合法互动类型 |
| `TARGET_TYPES` | `frozenset({"POST", "COMMENT"})` | 合法互动目标类型 |
| `NOTIFICATION_KINDS` | `frozenset({"FOLLOW", "NEW_POST", "COMMENT", "REPLY", "REACTION"})` | 通知 `kind` 全集 |
| `EDIT_WINDOW_SEC` | `900.0` | 帖子编辑窗口（秒，含等号） |
| `MAX_FOLLOWING` | `500` | 单个用户的最大关注数 |
| `MAX_BODY_LEN` | `2000` | 帖子正文最大长度（Python `str` 字符数） |
| `MAX_COMMENT_LEN` | `500` | 评论正文最大长度 |
| `MAX_COMMENT_DEPTH` | `2` | 评论最大深度（根评论深度 0） |
| `FEED_PAGE_DEFAULT` | `20` | `feed` 的 `limit` 默认值 |
| `FEED_PAGE_MAX` | `50` | `feed` 的 `limit` 上限 |
| `CURSOR_SEPARATOR` | `"|"` | 游标分隔符 |
| `NOTIF_FOLLOW` | `"FOLLOW"` | 通知 `kind`：被关注 |
| `NOTIF_NEW_POST` | `"NEW_POST"` | 通知 `kind`：关注者新帖 |
| `NOTIF_COMMENT` | `"COMMENT"` | 通知 `kind`：帖子收到评论 |
| `NOTIF_REPLY` | `"REPLY"` | 通知 `kind`：父评论收到回复 |
| `NOTIF_REACTION` | `"REACTION"` | 通知 `kind`：收到互动 |
| `TARGET_USER` | `"USER"` | 通知 `target_type`：目标为用户的关注 |
| `TARGET_POST` | `"POST"` | 通知 `target_type`：目标为帖子 |
| `TARGET_COMMENT` | `"COMMENT"` | 通知 `target_type`：目标为评论 |
| `REACTION_ADDED` | `"ADDED"` | `react` 返回：首次添加 |
| `REACTION_CHANGED` | `"CHANGED"` | `react` 返回：切换类型 |
| `REACTION_REMOVED` | `"REMOVED"` | `react` 返回：再次同类型移除 |

## 异常层次（逐字一致）

- `SocialError(Exception)`：全部业务异常的基类。
- 15 个直接继承 `SocialError` 的异常：`DuplicateHandle`、`UnknownUser`、`UnknownPost`、`UnknownComment`、`PostUnavailable`、`Forbidden`、`InvalidVisibility`、`InvalidBody`、`SelfFollow`、`FollowLimitReached`、`EditWindowExpired`、`MaxDepthExceeded`、`InvalidReactionKind`、`DuplicatePost`、`DuplicateComment`。
- 异常均以被拒对象/数值（或被拒的 `len(body)` / `depth` / 时间差）作为参数构造，不要求额外属性。
- 类型/范围类参数错误（非字符串 ID、空串/全空白 ID、`bool` 冒充数值/整数、`NaN`/`Inf`、非整数 `limit`/`notification_id`、非 `bool` 的 `unread_only`、畸形 cursor、未知 `target_type`）使用 Python 内置 `ValueError`。
- 数据库约束失败（如调用方绕过 API 直接写库产生的冲突）透传 `sqlite3.IntegrityError`；但 `create_user` 的重复 `user_id`/`handle` 在校验后显式抛 `DuplicateHandle`，`create_post`/`comment` 的重复 ID 显式抛 `DuplicatePost`/`DuplicateComment`。

## 校验通则

- **标识符字符串**（`user_id`、`handle`、`post_id`、`comment_id`、`actor_id`、`follower_id`、`followee_id`、`viewer_id`、`target_id`、`parent_id`、`author_id`）：必须是 `str` 且 `value.strip() != ""`（全空白等同空串拒绝）。前后空白**不裁剪**、按原样存储与比较。违反时抛 `ValueError`（若函数另有说明则按其说明）。
- **正文文本**（`body`、`new_body`）：必须是 `str`，否则抛 `InvalidBody(被拒值)`；长度按 Python `len()` 字符数计，越出闭区间抛 `InvalidBody(len(value))`；空白不裁剪，仅检查长度区间。
- **`now`（以及 cursor 时间戳）**：必须是 `int` 或 `float`、不是 `bool`、且 `math.isfinite(v)` 为真（拒绝 `NaN`、`Inf`、`-Inf`），转换为 `float` 使用。违反时抛 `ValueError`。`now` 不要求单调递增或非负。
- **整数**（`limit`、`notification_id`）：`isinstance(value, bool)` 一律不算整数（`True`/`False` 必须被拒绝）；必须是 `int`（`float`、`str`、`None` 拒绝）。违反时抛 `ValueError`。
- **布尔开关**（`unread_only`）：必须是 `bool`（`1`/`0`、`"true"` 拒绝）。违反时抛 `ValueError`。
- **游标 cursor**：见 `feed`。

## 数据库表结构（7 张表、5 个索引，列序逐字一致）

`init_db(conn)` 用 `CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS` 建下列对象并 `commit()`：**幂等**——重复调用不报错且保留既有数据。表结构必须包含以下列（顺序与名字一致）：

```sql
CREATE TABLE users(
    user_id TEXT PRIMARY KEY,
    handle TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL
);
CREATE TABLE follows(
    follower_id TEXT NOT NULL,
    followee_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (follower_id, followee_id)
);
CREATE TABLE posts(
    post_id TEXT PRIMARY KEY,
    author_id TEXT NOT NULL,
    body TEXT NOT NULL,
    visibility TEXT NOT NULL CHECK(visibility IN ('PUBLIC', 'FOLLOWERS', 'PRIVATE')),
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    deleted_at REAL,
    edit_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE post_revisions(
    post_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    body TEXT NOT NULL,
    edited_at REAL NOT NULL,
    PRIMARY KEY (post_id, revision)
);
CREATE TABLE comments(
    comment_id TEXT PRIMARY KEY,
    post_id TEXT NOT NULL,
    author_id TEXT NOT NULL,
    parent_id TEXT,
    body TEXT NOT NULL,
    depth INTEGER NOT NULL DEFAULT 0 CHECK(depth >= 0),
    created_at REAL NOT NULL,
    deleted_at REAL
);
CREATE TABLE reactions(
    user_id TEXT NOT NULL,
    target_type TEXT NOT NULL CHECK(target_type IN ('POST', 'COMMENT')),
    target_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('LIKE', 'LOVE', 'HAHA')),
    created_at REAL NOT NULL,
    PRIMARY KEY (user_id, target_type, target_id)
);
CREATE TABLE notifications(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('FOLLOW', 'NEW_POST', 'COMMENT', 'REPLY', 'REACTION')),
    actor_id TEXT NOT NULL,
    target_type TEXT NOT NULL CHECK(target_type IN ('USER', 'POST', 'COMMENT')),
    target_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    read_at REAL
);
```

索引（名字与列一致，顺序均为升序，`idx_posts_feed` 为降序）：

- `idx_posts_feed ON posts(created_at DESC, post_id DESC)`
- `idx_posts_author ON posts(author_id)`
- `idx_comments_post ON comments(post_id)`
- `idx_follows_followee ON follows(followee_id)`
- `idx_notifications_user ON notifications(user_id, id)`

## 事务与原子性

- 单表写入（`create_user`、`unfollow`、`mark_read`）直接执行并 `commit()`。
- **多表写入**（`follow`、`create_post`、`edit_post`、`delete_post`、`comment`、`react` 的 ADDED 分支）必须包在一个 SQLite `SAVEPOINT` 内：全部语句成功后 `RELEASE SAVEPOINT` 并 `commit()`；任一句失败（例如调用方安装的 `BEFORE INSERT ... RAISE(ABORT, ...)` 触发器）必须 `ROLLBACK TO SAVEPOINT` 后重抛，使本次操作的全部写入（含通知、修订、级联的评论/互动）一并撤销、既有数据完好。
- `react` 的 REMOVED（`DELETE`）与 CHANGED（`UPDATE`）分支单表执行后 `commit()`，不写通知。

## 公共函数（签名、默认值、行为与边界）

### `init_db(conn: sqlite3.Connection) -> None`

建 7 张表与 5 个索引并 `commit()`（见上）；可重复调用且保留既有数据。

### `create_user(conn, user_id: str, handle: str, now: float = 0.0) -> str`

校验顺序：`user_id` 标识符（`ValueError`）→ `handle` 标识符（`ValueError`）→ `now` 有限数值（`ValueError`）→ `user_id` 已存在抛 `DuplicateHandle(user_id)` → `handle` 已存在抛 `DuplicateHandle(handle)` → 插入 `users(user_id, handle, created_at=now)` 并 `commit()`，返回 `user_id`。

### `follow(conn, follower_id: str, followee_id: str, now: float = 0.0) -> bool`

校验顺序（先到先抛）：
1. `follower_id`、`followee_id` 标识符（`ValueError`）；`now` 有限数值（`ValueError`）。
2. `follower_id` 不存在 → `UnknownUser(follower_id)`；`followee_id` 不存在 → `UnknownUser(followee_id)`。
3. `follower_id == followee_id` → `SelfFollow(follower_id)`。
4. 已存在 `(follower_id, followee_id)` 关注行 → 直接返回 `False`（不写库、不发通知；**重复关注判定先于上限判定**）。
5. `follows` 中 `follower_id` 的行数 `>= MAX_FOLLOWING(500)` → `FollowLimitReached(follower_id)`（已关注 500 人时第 501 个新关注被拒，恰好 500 个允许）。
6. SAVEPOINT 内插入 `follows(follower_id, followee_id, created_at=now)`，并给被关注者写 1 条通知：`user_id=followee_id, kind=FOLLOW, actor_id=follower_id, target_type=USER, target_id=follower_id, created_at=now`；`commit()`，返回 `True`。

### `unfollow(conn, follower_id: str, followee_id: str) -> bool`

校验 `follower_id`、`followee_id` 标识符（`ValueError`）；**不**检查用户是否存在。删除该关注行并 `commit()`：删除成功返回 `True`，不存在返回 `False`。不发通知。

### `create_post(conn, post_id: str, author_id: str, body: str, visibility: str, now: float = 0.0) -> dict`

校验顺序：
1. `post_id`、`author_id` 标识符（`ValueError`）；`now` 有限数值（`ValueError`）。
2. `author_id` 不存在 → `UnknownUser(author_id)`。
3. `visibility` 不是 `str` 或不在 `VISIBILITIES`（大小写敏感）→ `InvalidVisibility(visibility)`。
4. `body` 非 `str` 或 `len(body)` 不在 `1..MAX_BODY_LEN(2000)` → `InvalidBody`（长度越界时参数为 `len(body)`）。
5. `post_id` 已存在 → `DuplicatePost(post_id)`。
6. SAVEPOINT 内插入 `posts`（`created_at=now, updated_at=now, deleted_at=NULL, edit_count=0`）；若 `visibility in ("PUBLIC", "FOLLOWERS")`，向作者的全部关注者（`SELECT follower_id FROM follows WHERE followee_id = ? ORDER BY follower_id ASC`）按 `follower_id` 升序各写 1 条通知：`kind=NEW_POST, actor_id=author_id, target_type=POST, target_id=post_id, created_at=now`。`visibility == "PRIVATE"` **不**产生任何 `NEW_POST` 通知。`commit()`。
7. 返回帖子 dict（8 键，见“格式约定”）。

### `get_post(conn, viewer_id: str, post_id: str) -> dict`

校验 `viewer_id`、`post_id` 标识符（`ValueError`）；`post_id` 不存在 → `UnknownPost(post_id)`；`can_view` 为假（不可见或已软删除）→ `PostUnavailable(post_id)`；否则返回帖子 dict（8 键）。

### `can_view(conn, viewer_id: str, post: dict) -> bool`

- `viewer_id` 必须是标识符（`ValueError`）；`post` 必须是 `dict` 且含 `author_id`、`visibility`、`deleted_at` 三个键（否则 `ValueError`），通常取自 `get_post`/`_post_row` 的返回。
- 判定顺序：`post["deleted_at"] is not None` → `False`；`viewer_id == post["author_id"]` → `True`（作者恒可见自己的未删帖，含 PRIVATE）；`viewer_id` 不在 `users` 表 → `False`；`visibility == "PUBLIC"` → `True`；`visibility == "FOLLOWERS"` → 当且仅当 `follows` 中存在 `(viewer_id, author_id)`；`visibility == "PRIVATE"` → `False`；其他未知 `visibility` 值 → `False`。本函数不抛业务异常。

### `edit_post(conn, post_id: str, actor_id: str, new_body: str, now: float) -> int`

校验顺序：
1. `post_id`、`actor_id` 标识符（`ValueError`）；`now` 有限数值（`ValueError`）。`actor_id` 不要求是已注册用户（非作者即 `Forbidden`）。
2. `post_id` 不存在 → `UnknownPost(post_id)`。
3. 已软删除 → `PostUnavailable(post_id)`（**删除判定先于作者判定**，非作者编辑已删帖同样得到 `PostUnavailable`）。
4. `actor_id != author_id` → `Forbidden(actor_id)`。
5. `new_body` 非 `str` 或 `len(new_body)` 不在 `1..MAX_BODY_LEN(2000)` → `InvalidBody`。
6. `now - created_at > EDIT_WINDOW_SEC(900.0)` → `EditWindowExpired(now - created_at)`；**等号允许**（`now - created_at == 900.0` 可编辑）；`now < created_at`（负差）不拒绝。
7. SAVEPOINT 内：`revision = edit_count + 1`；`UPDATE posts SET body=new_body, updated_at=now, edit_count=revision`；插入 `post_revisions(post_id, revision, new_body, edited_at=now)`；`commit()`。返回新修订号 `revision`（`int`，从 1 开始单调递增）。编辑**不**产生通知。

### `delete_post(conn, post_id: str, actor_id: str, now: float) -> dict`

校验顺序：
1. `post_id`、`actor_id` 标识符（`ValueError`）；`now` 有限数值（`ValueError`）。
2. `post_id` 不存在 → `UnknownPost(post_id)`。
3. `actor_id != author_id` → `Forbidden(actor_id)`（**作者判定先于已删判定**：非作者删已删帖也得到 `Forbidden`）。
4. 已软删除（`deleted_at is not None`）→ 直接返回 `{"post_deleted": 0, "comments_deleted": 0, "reactions_deleted": 0}`（不改 `deleted_at`，不重复计数）。
5. SAVEPOINT 内级联：
   - 取该帖全部评论 ID（`SELECT comment_id FROM comments WHERE post_id = ? ORDER BY comment_id ASC`，含已软删者）；
   - `UPDATE comments SET deleted_at = now WHERE post_id = ? AND deleted_at IS NULL`，`comments_deleted = 本次更新行数`；
   - 删除该帖全部互动（`target_type='POST' AND target_id=post_id`），再逐条删除上述评论的全部互动（`target_type='COMMENT' AND target_id=评论ID`），`reactions_deleted = 合计删除行数`（帖子互动 + 评论互动，含评论本身此前已软删时的残留互动）；
   - `UPDATE posts SET deleted_at = now, updated_at = now WHERE post_id = ?`；
   - `commit()`。
6. 返回 `{"post_deleted": 1, "comments_deleted": int, "reactions_deleted": int}`。
7. 删除后：`get_post` 对任何人抛 `PostUnavailable`；`comment` 抛 `PostUnavailable`；`react(POST)` 抛 `PostUnavailable`；`react(COMMENT)` 对已级联软删的评论抛 `UnknownComment`。

### `comment(conn, comment_id: str, post_id: str, author_id: str, body: str, now: float, parent_id: str | None = None) -> str`

校验顺序（先到先抛）：
1. `comment_id`、`post_id`、`author_id` 标识符（`ValueError`）；`parent_id` 非 `None` 时必须是标识符（`ValueError`）；`now` 有限数值（`ValueError`）。
2. `author_id` 不存在 → `UnknownUser(author_id)`。
3. `post_id` 不存在 → `UnknownPost(post_id)`；作者不可见该帖（`can_view` 为假，含已删）→ `PostUnavailable(post_id)`。
4. `body` 非 `str` 或 `len(body)` 不在 `1..MAX_COMMENT_LEN(500)` → `InvalidBody`。
5. 父评论（仅当 `parent_id is not None`）：父评论不存在、或 `parent.post_id != post_id`（跨帖父评论）、或父评论已软删除 → `UnknownComment(parent_id)`；否则 `depth = parent.depth + 1`，若 `depth > MAX_COMMENT_DEPTH(2)` → `MaxDepthExceeded(depth)`（根评论 `depth=0`；根→1→2 允许，第 4 层 depth=3 拒绝）。未给 `parent_id` 时 `depth=0`。
6. `comment_id` 已存在 → `DuplicateComment(comment_id)`（即使 `parent_id is None`）。
7. SAVEPOINT 内：插入 `comments(comment_id, post_id, author_id, parent_id, body, depth, created_at=now, deleted_at=NULL)`；通知帖子作者 `kind=COMMENT, actor_id=author_id, target_type=COMMENT, target_id=comment_id, created_at=now`（若评论者即帖子作者则不发）；若为回复（`parent_id` 非 `None`）且 `parent_author != post_author`，再通知父评论作者 `kind=REPLY, actor_id=author_id, target_type=COMMENT, target_id=comment_id, created_at=now`（若回复者即父评论作者则不发；若父评论作者即帖子作者则只发 1 条 `COMMENT`，不重复发 `REPLY`）。写入顺序固定为先 `COMMENT` 后 `REPLY`。`commit()`，返回 `comment_id`。

### `react(conn, user_id: str, target_type: str, target_id: str, kind: str, now: float) -> str`

校验顺序（先到先抛）：
1. `user_id`、`target_id` 标识符（`ValueError`）；`now` 有限数值（`ValueError`）。
2. `user_id` 不存在 → `UnknownUser(user_id)`。
3. `target_type` 不是 `str` 或不在 `TARGET_TYPES` → `ValueError`（不是 `InvalidReactionKind`）。
4. `kind` 不是 `str` 或不在 `REACTION_KINDS` → `InvalidReactionKind(kind)`。
5. 解析目标（确定被通知的 `author_id`）：
   - `target_type == "POST"`：帖子不存在 → `UnknownPost(target_id)`；`can_view` 为假（含已删）→ `PostUnavailable(target_id)`；`author_id = post.author_id`。
   - `target_type == "COMMENT"`：评论不存在或已软删除 → `UnknownComment(target_id)`；评论所属帖子不存在或 `can_view` 为假 → `UnknownComment(target_id)`；`author_id = comment.author_id`。
6. 查 `reactions` 主键 `(user_id, target_type, target_id)`：
   - 不存在：SAVEPOINT 内插入 `reactions(user_id, target_type, target_id, kind, created_at=now)`，并给目标作者写 1 条通知 `kind=REACTION, actor_id=user_id, target_type=target_type, target_id=target_id, created_at=now`（若互动者即目标作者则不发）；`commit()`，返回 `"ADDED"`。
   - 已存在且 `kind` 相同：删除该行并 `commit()`，返回 `"REMOVED"`（不写通知）。
   - 已存在且 `kind` 不同：`UPDATE reactions SET kind=kind, created_at=now` 并 `commit()`，返回 `"CHANGED"`（**不**再次写通知）。
   每个用户对每个目标最多 1 条互动（主键保证），互动不因 `REMOVED` 留下历史。

### `feed(conn, viewer_id: str, cursor: str | None = None, limit: int = 20) -> tuple[list[dict], str | None]`

校验顺序：`viewer_id` 标识符（`ValueError`）→ `viewer_id` 不存在 → `UnknownUser(viewer_id)` → `limit` 必须是非 `bool` 整数且 `1 <= limit <= 50`（否则 `ValueError`）→ `cursor` 非 `None` 时解析（`ValueError`）。

- **可见集合**：`posts.deleted_at IS NULL` 且（`author_id == viewer_id` 或 `author_id IN (SELECT followee_id FROM follows WHERE follower_id = viewer_id)`），再经 `can_view(viewer_id, post)` 过滤（自己 PRIVATE 帖可见并进入自己的信息流；被关注者的 PRIVATE 帖被过滤；被关注者的 FOLLOWERS 帖因 viewer 关注作者而可见）。
- **排序**：`ORDER BY created_at DESC, post_id DESC`（`created_at` 相同时按 `post_id` 字典序降序 tie-break）。
- **游标格式**：`"<created_at>|<post_id>"`，`created_at` 以 Python `f"{ts}"`（即 `str(float)`）输出，`post_id` 为原样字符串；以**第一个** `|` 分割（`post_id` 自身可含 `|`）。解析规则：`cursor` 必须是含 `|` 的 `str`；`|` 后的 `post_id` 部分 `strip()` 后非空；`|` 前部分必须能被 `float()` 解析且为有限数（拒绝 `"nan|p"`、`"inf|p"`、`"bad"`、`"1.0|"`）。违反任一 → `ValueError`。
- **键集分页**：游标是排他的上界——只保留 `(created_at, post_id) < (cursor_ts, cursor_post_id)` 的帖子（按上述 DESC 序即“排在游标之后”）；游标之前的（更新的）帖不返回。
- **返回**：`(items, next_cursor)`。从过滤结果按序取前 `limit` 条；若过滤后总数 `> limit`，`next_cursor = f"{第 limit 条的 created_at}|{第 limit 条的 post_id}"`，否则 `None`（总数恰等于 `limit` 时 `None`）。`items` 每项为帖子 dict（8 键）。循环以 `next_cursor` 翻页得到无重复、无遗漏的完整列表。

### `notifications(conn, user_id: str, unread_only: bool = False) -> list[dict]`

校验顺序：`user_id` 标识符（`ValueError`）→ `unread_only` 必须是 `bool`（`ValueError`）→ 用户不存在 → `UnknownUser(user_id)`。返回该用户的全部通知（`unread_only=True` 时仅 `read_at IS NULL`），**`ORDER BY id ASC`**；每项 7 键（见“格式约定”）。通知按 `user_id` 严格隔离。

### `unread_count(conn, user_id: str) -> int`

`user_id` 标识符 → `UnknownUser` → 返回该用户 `read_at IS NULL` 的通知条数（`int`）。

### `mark_read(conn, user_id: str, notification_id: int | None = None, now: float = 0.0) -> int`

校验顺序：`user_id` 标识符（`ValueError`）→ `now` 有限数值（`ValueError`）→ `notification_id` 为 `None` 或非 `bool` 整数（否则 `ValueError`）→ 用户不存在 → `UnknownUser(user_id)`。
- `notification_id is None`：把该用户全部未读通知的 `read_at` 置为 `now`；
- 指定 `notification_id`：仅当该通知存在、属于该用户且未读时把 `read_at` 置为 `now`（别家用户的通知 id、已读通知、不存在的 id、负数 id 一律 0 行，不抛异常）。
`commit()`，返回本次更新行数（`int`；0 表示没有未读可标）。

### `profile_stats(conn, user_id: str) -> dict[str, int]`

`user_id` 标识符 → `UnknownUser` → 返回 4 键 dict：`{"posts": 未删帖数, "followers": 被关注数, "following": 关注数, "comments": 该用户未删评论数}`（帖子被软删后其下评论也被软删，因此不计入评论作者 `comments`）。

## 通知与格式约定

- **通知行**：`notifications(id 自增, user_id 收件人, kind, actor_id 触发者, target_type, target_id, created_at=now, read_at NULL)`。**永远不通知本人**（`user_id == actor_id` 时跳过）。
- **触发对照表**：

| 事件 | 收件人 | kind | actor_id | target_type | target_id |
|---|---|---|---|---|---|
| `follow` 成功 | 被关注者 | `FOLLOW` | follower_id | `USER` | follower_id |
| `create_post`（PUBLIC/FOLLOWERS） | 作者每个关注者（按 follower_id 升序各 1 条） | `NEW_POST` | author_id | `POST` | post_id |
| `comment`（评论或回复） | 帖子作者（非本人） | `COMMENT` | author_id | `COMMENT` | comment_id |
| `comment` 回复且父评论作者 ≠ 帖子作者 | 父评论作者（非本人） | `REPLY` | author_id | `COMMENT` | comment_id |
| `react` 首次 `ADDED` | 目标作者（非本人） | `REACTION` | user_id | 同 `target_type` | target_id |

- **帖子 dict（8 键）**：`{"post_id": str, "author_id": str, "body": str, "visibility": str, "created_at": float, "updated_at": float, "deleted_at": float | None, "edit_count": int}`；新建时 `updated_at == created_at`、`deleted_at is None`、`edit_count == 0`；每次编辑 `body` 与 `updated_at` 更新为最新、`edit_count` 加 1；`delete_post` 把 `deleted_at` 与 `updated_at` 都置为 `now`。
- **通知 dict（7 键）**：`{"id": int, "kind": str, "actor_id": str, "target_type": str, "target_id": str, "created_at": float, "read_at": float | None}`。
- **`delete_post` 返回 dict（3 键）**：`{"post_deleted": int, "comments_deleted": int, "reactions_deleted": int}`。
- **`profile_stats` 返回 dict（4 键）**：`{"posts": int, "followers": int, "following": int, "comments": int}`。
- **`feed` 返回**：`(list[post dict], next_cursor: str | None)`。

## 判分

```sh
HARBOR_WORKDIR=<submission> python3 -m pytest tests/test_outputs.py -v
```

判分包含：结构检查（`task.yaml` / 里程碑 DAG 与显式 `edges` / 遥测 8 字段 / 审计记录 / 来源与许可）、`instruction.md` 公共符号文档覆盖、参考解全量通过、空提交必须失败、变异测试 ≥ 18 个全部被杀、`ruff` 与 `mypy` 0 错误、反作弊审计（夹具字面量 0 命中、禁网夹具、无时钟/随机、无 f-string SQL、`bool`/`NaN` 守卫、SAVEPOINT 回滚、`CREATE TABLE IF NOT EXISTS`）。

## 交付物

- `app/social_evolution.py`：参考解，实现上述全部常量、15 个异常、7 张表、5 个索引与 16 个公共函数
- `starter/app/social_evolution.py`：空提交骨架（`NotImplementedError` 桩）
- `tests/test_outputs.py`：判分测试
- `scripts/run.sh`：一键复现 gates（结构 → 空提交必败 → 注入参考解 → 变异测试 → pytest -v → ruff → mypy）
- `milestones.json` + `docs/dag.md`：6 个里程碑、依赖边、检查点与遥测字段
- `docs/`：`SOURCES.md`、`PROVENANCE.md`、`audit_record.json`、`model-trial.md`、`anti-cheat-audit.md`、`test-results.txt`、`mutation_report.json`、`run-telemetry.jsonl`
- `environment/`、`LICENSE`、`README.md`、`.github/workflows/ci.yml`
