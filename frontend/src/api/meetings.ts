import { del, get, post, type RequestOptions } from './client'
import type { MeetingCreateInput, MeetingDetail, MeetingListItem, Paged } from '../types'

export interface MeetingQuery {
  keyword?: string
  status?: string
  page?: number
  page_size?: number
  include_failed?: boolean
}

/** 首页四格统计：一次聚合查询，不用为了算总数翻完整个会议库 */
export interface MeetingStats {
  meetings: number
  items: number
  minutes: number
  people: number
}

/** GET /api/v1/meetings/stats */
export function fetchMeetingStats(options?: RequestOptions): Promise<MeetingStats> {
  return get<MeetingStats>('/v1/meetings/stats', options)
}

/** GET /api/v1/meetings */
export function fetchMeetings(
  query: MeetingQuery = {},
  options?: RequestOptions,
): Promise<Paged<MeetingListItem>> {
  const params = new URLSearchParams()
  if (query.keyword) params.set('keyword', query.keyword)
  if (query.status) params.set('status', query.status)
  if (query.include_failed) params.set('include_failed', 'true')
  params.set('page', String(query.page ?? 1))
  params.set('page_size', String(query.page_size ?? 20))
  return get<Paged<MeetingListItem>>(`/v1/meetings?${params.toString()}`, options)
}

/** GET /api/v1/meetings/{id} */
export function fetchMeeting(id: string, options?: RequestOptions): Promise<MeetingDetail> {
  return get<MeetingDetail>(`/v1/meetings/${encodeURIComponent(id)}`, options)
}

/** POST /api/v1/meetings —— 手动录入一场会议 */
export function createMeeting(payload: MeetingCreateInput): Promise<MeetingDetail> {
  return post<MeetingDetail>('/v1/meetings', payload)
}

/** DELETE /api/v1/meetings/{id} —— 软删除，`title` 必须与会议标题完全一致（防误删） */
export function deleteMeeting(
  id: string,
  title: string,
): Promise<{ id: string; title: string; deleted: boolean }> {
  return del(`/v1/meetings/${encodeURIComponent(id)}`, { title })
}

/** POST /api/v1/meetings/{id}/restore —— 恢复误删的会议 */
export function restoreMeeting(id: string): Promise<MeetingDetail> {
  return post<MeetingDetail>(`/v1/meetings/${encodeURIComponent(id)}/restore`)
}
