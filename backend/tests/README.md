# tests —— T1 / T2 后端测试

目前有十组用例：`test_t1_acceptance.py`（对应赛题 T1 验收的 10 项要求）、`test_dedupe_actions.py`、`test_export_format.py`、`test_item_lifecycle.py`、`test_meeting_guard_and_promote.py`、`test_summary_quality.py`、`test_t2_project_flow.py`（T2 录音确认与项目提案）、`test_llm_client.py`（坏 JSON / 截断输出 / Retry-After 重试）、`test_t1_t2_hardening.py`（漏洞审计：三态、撤销、导出转义、旧提案、时区、空音频、ASR 失败保留与重试、失败占位默认隐藏、泛化引语、项目编号冲突重试、不同会议并发整理、空事实提案丢弃）、`test_meeting_stats.py`（首页统计与列表逐页累加口径一致），合计 70 个用例。

## 文件

| 文件 | 作用 |
| --- | --- |
| `test_t1_acceptance.py` | 主验收集：结构化抽取、防脑补、溯源偏移、输入护栏、人工闭环 |
| `test_dedupe_actions.py` | 模型把一件事拆成两条时合并成一条 |
| `test_export_format.py` | 导出的负责人 / 时间要带三态标注；Word / Excel 必须是可打开的真文件 |
| `test_item_lifecycle.py` | 删除要审计可撤销、旧版本删除要拦住、留白保存要落成「未提及」 |
| `test_meeting_guard_and_promote.py` | 会议删除要标题确认且可恢复、摘要可改不可空、议题确认后编号重排 |
| `test_summary_quality.py` | 摘要里编的数字日期要删、漏掉的结论要补、多段摘要要合并、没摘要要兜底 |
| `test_t2_project_flow.py` | 录音格式 / 确认门禁、项目提案幂等、事实更新、写入前改内容 / 改归属、归属待定、冲突保留、拒绝不写入、任务不重复 |
| `test_t1_t2_hardening.py` | 人工填模糊时间必须是待确认、清空负责人要清自动备注、正文不能改空；删除后再编辑不能撤销旧快照；勾选 / 议题转结论带版本门禁；Markdown 表格转义；多分块全失败不覆盖旧纪要；旧提案在新转写确认后变 stale；非法 project_id 40404；带时区时间按本地落库；0 帧 WAV 40005；首次 ASR 失败保留会议与录音、重试覆盖工作副本；「可以」这类泛化引语不算原文依据；项目编号主键冲突时在 savepoint 内换号重试；ASR 失败占位默认隐藏、include_failed 可查回；两个不同会议的项目整理并发时都能完成；空事实提案在分析阶段丢弃 |
| `test_meeting_stats.py` | 首页四格统计必须与列表逐页累加一致（软删除、转写失败占位都不计入） |
| `cases.py` | 5 份会议原文样本（normal / suggestion / missing_owner / missing_due / no_todo），人名虚构 |
| `conftest.py` | 测试库隔离（`tests/.tmp/test.db`）＋ provider 锁 `mock` ＋ `client` / `create_meeting` / `extract` 夹具 |
| `fixtures/*.json` | 真实模型录制的响应，按原文 sha1 前 16 位命名；`{meta, result}` 两层 |
| `../scripts/record_fixtures.py` | 重新录制夹具（这一步会真实调模型，消耗 token） |

## 运行

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests -q
```

预期：`70 passed`，约 5 秒，不联网、不烧 token。

## 用例与验收点对应

| 测试 | 验收点 |
| --- | --- |
| `test_normal_meeting_extracts_all_three_lists` | 摘要/已定结论/待确认/行动项齐全；负责人、时间落到具体值；「下周三」换算正确 |
| `test_suggestions_are_not_decisions` | 「要不 / 是不是 / 可以考虑」不能升级为已定结论 |
| `test_missing_owner_is_marked_not_mentioned` | 无人认领时 owner 留空＋未提及，不从发言人里凑 |
| `test_missing_due_is_marked_not_mentioned` | 没给时间时 due 留空＋未提及，不编「下周」 |
| `test_pure_discussion_has_no_action_items` | 纯讨论不硬凑行动项 |
| `test_evidence_offsets_point_to_real_text` | `evidence.start/end` 切片等于 `quote`（前端可直接高亮） |
| `test_blank_transcript_returns_40002` | 全空白 → `40002` |
| `test_too_short_transcript_returns_40003` | < 50 字 → `40003`，不浪费模型调用 |
| `test_too_long_transcript_returns_40004` | > 10 万字 → `40004` / HTTP 413 |
| `test_edit_persists_across_restart_and_exports` | 编辑落库＋重启可读＋审计 `edit_item`＋版本冲突 `40901`＋导出 Markdown/JSON |
| `test_export_requires_extraction` | 未生成纪要就导出 → `40402`，不吐空文件 |
| `test_same_owner_similar_text_is_merged` | 同一负责人、措辞近似的行动项合并成一条 |
| `test_different_owner_or_different_work_is_kept` | 换人或本来不同的事不误合并 |
| `test_vague_due_keeps_original_and_marks_pending` | 「一会儿」导出成「一会儿（待确认）」，不丢标注 |
| `test_estimated_due_shows_computed_date` | 相对时间导出附推算日期 |
| `test_absent_owner_and_due_are_explicit` | 缺负责人 / 时间导出为「（未提及）」 |
| `test_docx_export_is_a_real_word_file` | Word 导出可被 `python-docx` 打开，标题与结论都在 |
| `test_xlsx_export_is_a_real_excel_file` | Excel 导出可被 `openpyxl` 打开，行动项在表里 |
| `test_delete_item_is_audited_and_reversible` | 删除版本 +1、条目消失、审计留快照、撤销后原样恢复 |
| `test_delete_with_stale_revision_is_blocked` | 拿旧版本号删除 → `40901`，且不会真删 |
| `test_undo_twice_or_after_regenerate_is_blocked` | 重复撤销 → `40901` |
| `test_clearing_owner_and_due_marks_absent` | 留白保存落成「未提及」并写审计 |
| `test_delete_meeting_needs_exact_title_and_is_reversible` | 标题不对 → `40001` 且会议还在；对了 → 列表隐藏、详情 404、审计留痕、恢复后回来 |
| `test_restore_active_meeting_is_conflict` | 没被删的会议去恢复 → `40901`，不是 500 |
| `test_summary_edit_is_audited_and_version_guarded` | 摘要可改、版本 +1、写审计；改空 → `40001`；旧版本号 → `40901` |
| `test_promote_issue_becomes_decision` | 议题转结论、编号换成 d 系列、原编号进审计、溯源不丢；已是结论再转 → `40001` |
| `test_factless_clause_is_removed` | 摘要里编的数字 / 日期 → 删掉那半句并告警 |
| `test_summary_missing_decision_gets_appended` | 摘要漏掉已定结论 → 自动补「另：…」 |
| `test_empty_summary_falls_back_to_items` | 模型没给摘要 → 按条目兜底，三部分齐全 |
| `test_chunk_summaries_are_merged_not_dropped` | 长会议分块摘要按顺序合并，不再只留最长一段 |
| `test_count_numbers_matching_items_are_allowed` | 「3 条结论」这类真实计数不被当成编造删掉 |
| `test_chinese_count_matches_digit_in_source` | 原文「三条」、摘要「3 条」算同一事实，不误删 |
| `test_item_counts_are_restored_after_clause_removed` | 编造句删掉后只剩结论 → 补回「待确认 N 项、行动项 K 项」 |
| `test_audio_rejects_non_wav_and_wrong_sample_rate` | mp3 / 8k WAV → `40005`，且不会留下半个会议 |
| `test_audio_requires_confirmation_before_extract` | 上传后 `draft`；未确认抽取 `40902`；短稿确认 `40003`；改稿回 `corrected`；确认后可生成；审计三条 |
| `test_m04_analyze_is_idempotent_and_capacity_update_is_traced` | m-04 分析出事实 / 任务 / 新项目；再分析 `created=0`、全部 `skipped`；接受人数提案后旧值 `superseded`、变化 `80→60`、来源 m-04；重复接受 `40901` |
| `test_unresolved_proposal_must_be_given_an_owner` | 归属不明直接接受 `40001`；指定新项目后建项目 + `project_create` |
| `test_accept_can_override_content_and_owner` | 写入前改内容后事实用人工版本、原文依据不变；改归属到 p-camp 后来源仍是 m-04 |
| `test_conflict_keeps_both_sides` | 冲突不覆盖旧值，新增 `conflict` 事实，变化记录双方说法都在 |
| `test_rejected_proposal_is_kept_but_not_written` | 拒绝后提案留 `rejected`，项目当前情况不变 |
| `test_task_accept_does_not_duplicate` | 任务只落一条，重复接受 `40901` |

## 重新录制夹具

模型或 prompt 改了以后，夹具会失效（哈希对不上 → `50201`）。步骤如下：

```powershell
cd backend
# 1) 只录指定样本，便于快速迭代
.\.venv\Scripts\python.exe scripts\record_fixtures.py normal suggestion
# 2) 全量重录
.\.venv\Scripts\python.exe scripts\record_fixtures.py
# 3) 跑测试
.\.venv\Scripts\python.exe -m pytest tests -q
```

录制脚本会临时把 provider 切到 `openai`（读完 `.env` 后覆盖），所以 `.env` 里保持 `mock` 也能录。

## 约定

- 测试只跑 mock：真实模型调用不进 `pytest`，否则用例既慢又不稳定；
- 每个样本只埋一个坑，断言能指向具体规则，失败时看得出是哪条规则破了；
- 新增规则先补样本与断言，再改实现。
