import { request } from './client'

/** 未测点看板条目（含缺测原因、来源日志版本与既有测绘记录标记）。 */
export type UnmeasuredPoint = {
  journal_id: number
  trench: string
  point_id: string
  reason: string
  remark: string
  journal_version: number
  existing_survey: boolean
}

/** 补测单领域记录。 */
export type ResurveyOrder = {
  id: number
  补测单编号: string
  所属探方: string
  测绘点号: string
  缺测原因: string
  来源日志: string
  日志版本: number
  责任班组: string
  开测班组: string
  作业状态: string
  测绘记录: string
  实际读数: string
  生成时间: string
  核销时间: string
  备注说明: string
  claim_history: { crew: string; actor: string; time: string }[]
  handover_credentials: {
    credential_id: string
    from_crew: string
    to_crew: string
    actor: string
    note: string
    time: string
  }[]
  start_requests: { crew: string; actor: string; time: string; granted: boolean; reason: string }[]
  audit_trail: { time: string; actor: string; action: string; detail: string }[]
}

type ActionResult = { ok: boolean; message: string; entry?: ResurveyOrder }

async function post(path: string, payload: Record<string, unknown>): Promise<ActionResult> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(payload) })
  return await response.json()
}

export async function loadUnmeasuredPoints(): Promise<UnmeasuredPoint[]> {
  const response = await request('/api/resurvey/unmeasured-points')
  const body = await response.json()
  return body.items as UnmeasuredPoint[]
}

export async function listOrders(status?: string): Promise<ResurveyOrder[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  const response = await request(`/api/resurvey/orders${query}`)
  const body = await response.json()
  return body.items as ResurveyOrder[]
}

export const generateOrder = (trench: string, pointId: string, actor: string) =>
  post('/api/resurvey/orders/generate', { trench, point_id: pointId, actor })

export const claimOrder = (id: number, crew: string, actor: string) =>
  post(`/api/resurvey/orders/${id}/claim`, { crew, actor })

export const registerHandover = (
  id: number, fromCrew: string, toCrew: string, actor: string, note: string,
) => post(`/api/resurvey/orders/${id}/handover`, {
  from_crew: fromCrew, to_crew: toCrew, actor, note,
})

export const requestStart = (id: number, crew: string, actor: string) =>
  post(`/api/resurvey/orders/${id}/start`, { crew, actor })

export const submitResult = (
  id: number, crew: string, actor: string, readings: string, surveyValues: Record<string, string>,
) => post(`/api/resurvey/orders/${id}/submit`, {
  crew, actor, readings, survey_values: surveyValues,
})
