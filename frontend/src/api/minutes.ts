import { del, get, patch, post, postLong } from './client'
import type { AuditEntry, ExportResult, ItemPatch, MinuteItem, Minutes } from '../types'

/** GET /api/v1/meetings/{id}/minutes —— 纪要（结论 / 待确认 / 行动项） */
export function fetchMinutes(meetingId: string): Promise<Minutes> {
  return get<Minutes>(`/v1/meetings/${encodeURIComponent(meetingId)}/minutes`)
}

/** POST /api/v1/meetings/{id}/extract —— 调用模型生成纪要；force=false 时已有结果直接返回 */
export function extractMinutes(meetingId: string, force = true): Promise<Minutes> {
  return postLong<Minutes>(`/v1/meetings/${encodeURIComponent(meetingId)}/extract`, { force })
}

/** PATCH …/minutes/items/{itemId} —— 人工修正条目内容 / 负责人 / 截止时间 */
export function patchItem(
  meetingId: string,
  itemId: string,
  payload: ItemPatch,
): Promise<Minutes> {
  return patch<Minutes>(
    `/v1/meetings/${encodeURIComponent(meetingId)}/minutes/items/${encodeURIComponent(itemId)}`,
    payload,
  )
}

/** PATCH …/minutes/actions/{itemId} —— 勾选行动项完成态 */
export function toggleAction(
  meetingId: string,
  itemId: string,
  done: boolean,
  revisionNo?: number,
): Promise<Pick<MinuteItem, 'id' | 'done' | 'owner' | 'due'> & { task: string }> {
  return patch(`/v1/meetings/${encodeURIComponent(meetingId)}/minutes/actions/${encodeURIComponent(itemId)}`, {
    done,
    revision_no: revisionNo,
  })
}

/** GET /api/v1/meetings/{id}/export —— 返回文件名 + 全文，前端自己造 Blob 下载 */
export function exportMinutes(
  meetingId: string,
  format: 'markdown' | 'json' | 'docx' | 'xlsx',
): Promise<ExportResult> {
  return get<ExportResult>(
    `/v1/meetings/${encodeURIComponent(meetingId)}/export?format=${format}`,
  )
}

/** DELETE …/minutes/items/{itemId} —— 删除条目；带版本号做乐观锁，删除可在审计里撤销 */
export function deleteItem(
  meetingId: string,
  itemId: string,
  revisionNo?: number,
): Promise<Minutes> {
  return del<Minutes>(
    `/v1/meetings/${encodeURIComponent(meetingId)}/minutes/items/${encodeURIComponent(itemId)}`,
    revisionNo == null ? undefined : { revision_no: revisionNo },
  )
}

/** POST …/minutes/items/{itemId}/undo —— 撤销最近一次删除，条目按原编号恢复 */
export function undoDeleteItem(meetingId: string, itemId: string): Promise<Minutes> {
  return post<Minutes>(
    `/v1/meetings/${encodeURIComponent(meetingId)}/minutes/items/${encodeURIComponent(itemId)}/undo`,
  )
}

/** PATCH …/minutes/summary —— 人工改写摘要（摘要也允许写坏，但不允许为空） */
export function patchSummary(
  meetingId: string,
  summary: string,
  revisionNo?: number,
): Promise<Minutes> {
  return patch<Minutes>(`/v1/meetings/${encodeURIComponent(meetingId)}/minutes/summary`, {
    summary,
    revision_no: revisionNo,
  })
}

/** POST …/minutes/items/{itemId}/promote —— 待确认议题人工确认成已定结论 */
export function promoteIssue(
  meetingId: string,
  itemId: string,
  revisionNo?: number,
): Promise<Minutes> {
  const suffix = revisionNo == null ? '' : `?revision_no=${revisionNo}`
  return post<Minutes>(
    `/v1/meetings/${encodeURIComponent(meetingId)}/minutes/items/${encodeURIComponent(itemId)}/promote${suffix}`,
  )
}

/** GET …/audit —— 变更记录，详情页右侧展示最近若干条 */
export function fetchAudit(meetingId: string, limit = 20): Promise<AuditEntry[]> {
  return get<AuditEntry[]>(
    `/v1/meetings/${encodeURIComponent(meetingId)}/audit?limit=${limit}`,
  )
}
