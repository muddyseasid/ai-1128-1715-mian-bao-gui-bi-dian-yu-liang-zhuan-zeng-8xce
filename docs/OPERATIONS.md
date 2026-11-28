# 签发和排查

1. `GET /api/inbox` 确认隔离原因，`GET /api/model/backcheck` 检查历史表现。
2. `GET /api/plan` 获取待签发计划。在候补和留置中抽查单据去向，核对 `opening = used + remaining + reserved`。
3. 按预览内容原样提交 `budget` 和 `document`，把读到的登记 `version` 填入 `expected_version`。`operator` 填当班签发人。重新提交同一份计划返回原版本和 `replay=true`，使用旧台账请求签发另一份计划返回 409。
4. `GET /api/releases/版本号` 读取实际落库结果。生成 CSV 可用 `docker compose exec -T app python -m breadshare.cli plan --export /tmp/plan.csv`。导出包含签发范围外的候补和留置行。
5. `GET /api/settlements?budget=额度` 核对转赠增量结算单：`counts.offset` 是两边抵消数，`booked` 是本次入账的增量与亏空，`pending` 是缺回执的待核差额，`certified` 表示没有待核项。要用更早或更晚的回执截止时点，追加 `cutoff`（ISO 时间，必须带时区偏移）。命令行等价命令为 `docker compose exec -T app python -m breadshare.cli settle --budget 17 --summary`（可加 `--cutoff 2026-09-28T00:00:00+00:00`）。
6. 结算单同样按 `document` 和 `expected_version` 签发：`POST /api/settlements`，`document` 与 `budget`、`cutoff` 必须与预览一致。同一份单重提返回原版本和 `replay=true`；台账已有新版本时返回 409。晚到回执不改已签结算，需按新截止时点重算并另签一版。`GET /api/settlements/版本号/summary` 回读入账件数和待核差额，`GET /api/settlements/history` 列出结算签发历史。
7. `docker compose down` 停止服务。卷 `register` 保留签发版本，本地服务监听环回地址，适合演练和评测。
