import { get, post, postLong } from './client'
import type {
  AnalyzeResult,
  MeetingBundle,
  ProjectDetail,
  ProjectProposal,
  ProjectSummary,
  ProposalDecision,
} from '../types'

export function fetchProjects(): Promise<ProjectSummary[]> {
  return get('/v1/projects')
}

 export function fetchProject(projectId: string): Promise<ProjectDetail> {
  return get(`/v1/projects/${projectId}`)
}

export function fetchMeetingBundle(meetingId: string): Promise<MeetingBundle> {
  return get(`/v1/meetings/${meetingId}/projects`)
}

export function analyzeMeeting(meetingId: string): Promise<AnalyzeResult> {
  return postLong(`/v1/meetings/${meetingId}/project-proposals`)
}

export function acceptProposal(
  proposalId: number,
  decision: ProposalDecision = {},
): Promise<{ proposal: ProjectProposal; project?: ProjectDetail; written: boolean | string }> {
  return post(`/v1/project-proposals/${proposalId}/accept`, decision)
}

export function rejectProposal(proposalId: number): Promise<{ proposal: ProjectProposal; written: false }> {
  return post(`/v1/project-proposals/${proposalId}/reject`)
}
