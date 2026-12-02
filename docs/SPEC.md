# 纺机夹纬器替换检索接口约定

## 查询

请求使用 JSON 对象。`request_id` 在同一读者下唯一，完全相同的重试读取已签发回执。`subject` 关联同一次业务，`text` 是原始查询。`district`、`category` 可限制地区与机型，`needle_gap` 描述请求规格。`amount` 与 `limit` 为正整数。`from_request` 关联本读者同一业务的前序回执。

`at` 是 UTC Unix 秒，可省略。目录、词典和观测取当时版本。历史请求仍需通过现在的授权和禁令。目录条目、关闭令和有效期均使用 `[opens, closes)`。

## 目录与限制

一个目录条目由 `identifier`、`title`、`detail`、`source`、`district`、`category`、`tags`、`audience`、`opens`、`closes`、`capacity`、`needle_gap`、`quality`、`fallback`、`flags` 和 `partner` 给出。`sequence` 为来源端单调游标，`upsert` 替换条目，`withdraw` 保留游标并移出当前目录。`fallback` 的单位为 mm，在没有可用观测时使用。磨损公差、直替原件和通用件按规则校核。

`POST /api/admin/stage` 使用 `draft, expected_generation, changes` 准备增量，`publish` 使用 `draft, effective_at` 签发，`restore` 使用 `target_generation, expected_generation, effective_at` 恢复旧内容并保留当前游标。相同编号和版本的相同操作可重试，提交到旧世代会得到 409。`restrictions` 用 `rules` 全量替换现行限制，包含 `kind, selector, subject, opens, closes, reason`。授权的 `subject` 为 `principal:role`，角色须出现在条目 `audience`。

## 对版与车间作用域

新名册与车间叫法表分开到达。`POST /api/admin/reconcile` 用 `records` 登记对版，每条含 `scope, catalog_generation, lexicon_generation`，`scope` 为车间（与查询 `district` 一致）或 `*` 表示全厂通用。系统按对版当时的叫法表世代计算该作用域规则指纹 `terms_digest`，客户端无需提供。同一作用域在一次提交中只能出现一条；新提交按作用域合并，覆盖同作用域旧记录，其他车间的对版继续保留。

补件单在 `at` 时刻只放行「该作用域（或全厂 `*`）已对版、且当前叫法指纹与对版时一致」的最高名册世代；叫法在该作用域变化后旧对版失效，未重新对版前退回上一对版名册，没有任何可用对版时返回 409 `unreconciled_edition`。目录恢复（restore）后，已 `withdraw` 的料号在最新快照中保持撤架，不会因回滚重新入围，来源游标仍单调。

回执 `binding` 增加 `catalog_scope`、`lexicon_scope`，并在 `query_editions` 记录 `catalog`、`lexicon`、`reconciliation`、`restrictions`、`observations` 各流当时世代。`live_editions` 中名册、叫法表与对版按车间作用域计算指纹：只改动其他车间的名册、叫法或对版，本车间原单重试仍回读原回执且不新增单据；本作用域内容变化才返回 409 `edition_changed`。停用令按生效时刻读版，停用生效后新发或重试的单子不再带出该批料号，回读先做资格复核并返回 `eligibility_changed`。

## 检索与在线特征

主通道采用BM25 倒排，只统计可见且通过准入的目录。第二候选来源为 `part_tokens`。系统以 `weight / (rrf_floor + rank)` 合并两个通道，原始分数不跨通道直接比较。名次和平分按标识稳定打破。

`observations` 用 `rows` 追加 `gap_mm`，包含 `identifier, field, sampled, received, schema, unit, value, origin`。`lexicon` 用 `entries` 提交 `source, target, priority, scope`。两者均带 `expected_generation` 与 `effective_at`。第 2 版使用 mm，第 1 版的 寸 按 `legacy_factor` 转换。采样与交付两时刻都不晚于查询时才可用，并受 `feature_ttl` 约束。按采样时间及来源稳定选择最近快照。

## 签发与反馈

`part_numbers` 是最终列表，`selection` 是给织造厂机修领班的业务摘要。`rejected` 给出过滤原因汇总，未授权条目不参与候选统计。`binding` 记录目录、词典、对版、限制和观测版本及车间作用域。上游换版后，仅当变化命中本单作用域时旧回执才返回 `edition_changed`，客户端以新请求编号重新查询；停用令导致的资格变化返回 `eligibility_changed`。反馈字段为 `request_id, action_id, kind, item_id, note`，同一 `action_id` 可安全重试。
