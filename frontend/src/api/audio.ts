import { get, patch, post, upload } from './client'
import type { AudioDetail, MeetingListItem } from '../types'

/** 上传录音 → 转写建会；返回会议与音频信息 */
export function uploadRecording(input: {
  file: Blob
  filename: string
  title: string
  heldAt: string
  participants: string[]
}): Promise<{ meeting: MeetingListItem; audio: AudioDetail }> {
  const form = new FormData()
  form.append('file', input.file, input.filename)
  form.append('title', input.title)
  form.append('held_at', input.heldAt)
  form.append('participants', input.participants.join(','))
  return upload('/v1/meetings/audio', form)
}

export function fetchAudio(meetingId: string): Promise<AudioDetail> {
  return get(`/v1/meetings/${meetingId}/audio`)
}

/** 校对只改工作副本；初始转写会保留，方便对照 */
export function patchTranscript(meetingId: string, text: string): Promise<{
  meeting_id: string
  transcript: string
  audio: AudioDetail
}> {
  return patch(`/v1/meetings/${meetingId}/transcript`, { text })
}

export function confirmTranscript(meetingId: string): Promise<{ meeting_id: string; audio: AudioDetail }> {
  return post(`/v1/meetings/${meetingId}/transcript/confirm`)
}

export function retryTranscribe(meetingId: string): Promise<{ meeting_id: string; audio: AudioDetail }> {
  return post(`/v1/meetings/${meetingId}/audio/retry`)
}
