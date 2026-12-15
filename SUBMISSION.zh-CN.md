# 交付说明

## 运行方式

需要 Python 3.10+（已使用 3.12 验证）和 `uv`。

```bash
uv venv --python 3.12
uv pip install -e '.[dev]'

export KEEPSTACK_AI_ENABLED=false
export KEEPSTACK_OCR_ENABLED=false

uv run --no-sync python -m keepstack seed
uv run --no-sync python -m keepstack
```

打开 http://localhost:8000，使用 `admin` / `admin` 登录。Seed 命令会生成 24 个素材和 3 个集合。在素材网格上方的筛选面板中，可以选择集合、填写以逗号分隔的包含/排除标签、调整创建时间排序、翻页以及导出 CSV。

## 验证方式与结果

```bash
uv run --no-sync python -m pytest -q
```

实测结果：**25 passed，2 skipped**。跳过的是可选本地视觉模型和 OCR 运行环境测试。现有 FastAPI 生命周期和测试客户端弃用警告不影响功能。

测试使用独立的临时目录生成素材数据，不需要提交数据库或上传文件。新增测试覆盖：

- 关键词、集合、素材类型、包含全部标签、排除任意标签的组合筛选，以及完整标签匹配、重复标签和包含/排除冲突。
- 相同创建时间下，升序和降序的多页结果稳定性。
- 列表与导出顺序一致性、登录鉴权、非法分页参数、空 CSV，以及中文、逗号、引号和换行。
- 修改标题、描述和标签后的查询与导出结果。

另外使用真实无头 Edge 浏览器完成了端到端检查：登录成功，加载 3 个集合，使用 `include_tag=civic&exclude_tag=poster` 筛选出 2 条 Seed 素材，并导出相同的 2 条记录。

## 实现说明

- 未新增依赖，保留 SQLite/FTS5、FastAPI 和原生 JavaScript 技术栈。
- 列表和 CSV 导出共用同一套 SQL 查询构造函数。标签按规范化后的完整名称匹配，使用 `EXISTS` 子查询，避免重复标签导致结果行重复。
- 只返回 `active` 素材。创建时间排序使用素材 ID 作为第二排序键，保证跨页顺序稳定。每页 12 条，非法分页参数返回 HTTP 422。
- 修改筛选或排序后回到第一页；快速切换条件时忽略过期请求。页面提供加载、空结果、请求失败和 CSV 下载失败提示。
- CSV 接口为 `GET /api/assets/export`，使用与列表相同的筛选和 `sort` 参数，但不分页，并沿用现有 Bearer Token 登录鉴权。
- CSV 字段为 `uuid,title,description,filename,media_type,tags,created_at`。多个标签按字母顺序排列，使用 `|` 连接。文件采用带 BOM 的 UTF-8 编码、标准 CSV 转义和 CRLF 换行，零结果时仍包含表头。

## 主要取舍、限制及未完成项

- 标签筛选使用 `EXISTS` / `NOT EXISTS` 子查询，避免重复行并正确处理包含/排除冲突。
- 前端每页 12 条；API 支持 1–100。
- CSV 中多个标签用 `|` 连接，标签名含 `|` 时会有歧义。
- Facet 计数为全部 active 素材的全局统计，非当前筛选结果数。
- 语义搜索入口已隐藏，仅交付关键词搜索。
- 列表与导出一致性以数据不变为前提，未实现跨请求快照。
- 未完成项：无。
