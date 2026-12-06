/** 库容核对一致性接口封装：案例重开、更正两端确认、编制回执、核对任务与追溯。 */
import { request } from './client'

export type CapacityLine = {
  line_key: string
  period: string
  period_label?: string
  value: number
  unit: string
  value_text: string
  kind: 'adopted' | 'correction_followup' | 'period_pending'
  state: 'adopted_locked' | 'adopted_consumed' | 'verifying' | 'verified_handled'
  state_label: string
  voucher_id?: string | null
  voucher_state?: string | null
  operation_id?: number | null
  operation_original_value?: number | null
  operation_original_text?: string | null
  confirmation?: { label: string; by?: string | null; at?: string | null; remark?: string | null } | null
  receipt_id?: string | null
  correction_id?: string
  correction_status?: string
  task_id?: string
  task_status?: string
  operation_link?: { module: string; id: number; name: string }
}

export type Voucher = {
  voucher_id: string
  case_id: string
  reservoir_oper_id: number
  reservoir_name: string
  period: string
  period_label?: string
  version: number
  value: number
  unit: string
  voucher_type: string
  confirmation_label: string
  confirmed_by: string
  confirmed_at: string
  state: 'effective' | 'consumed' | string
  state_label: string
  consumed_by_receipt: string | null
  consumed_at: string | null
  source_task_id?: string | null
  correction_id?: string | null
  note?: string
}

export type Confirmation = { by: string | null; at: string | null; remark: string | null }

export type Correction = {
  correction_id: string
  case_id: string
  reservoir_oper_id: number
  reservoir_name: string
  period: string
  period_label?: string
  from_value: number
  to_value: number
  unit: string
  reason: string
  source?: string
  status: 'submitted' | 'operation_confirmed' | 'bulletin_confirmed' | 'both_confirmed' | string
  status_label: string
  submitted_by: string
  submitted_at: string
  operation_confirmation: Confirmation
  bulletin_confirmation: Confirmation
  check_task_id: string
  follow_up_voucher_id?: string | null
}

export type CheckTask = {
  task_id: string
  kind: 'period_verification' | 'correction_followup' | string
  kind_label: string
  title: string
  case_id: string
  correction_id?: string | null
  reservoir_oper_id: number
  reservoir_name: string
  period: string
  period_label?: string
  value: number
  from_value?: number | null
  unit: string
  status: 'pending' | 'handled' | string
  status_label: string
  assignee: string
  created_at: string
  source?: string
  handle_result?: { conclusion: string; confirmed_value: number; unit: string; handler: string; handled_at: string } | null
  action_label: string
  note?: string
}

export type Receipt = {
  receipt_id: string
  kind: string
  case_id: string
  bulletin_id: number
  bulletin_year: string
  bulletin_scope: string
  reservoir_name: string
  period: string
  period_label?: string
  adopted_value: number
  unit: string
  adopted_text: string
  consumed_voucher_count: number
  consumed_vouchers: { voucher_id: string; version: number; value: number; value_text: string; confirmed_by?: string; confirmed_at?: string }[]
  operation_basis: {
    operation_id: number
    reservoir_name: string
    record_date?: string
    recorder?: string
    original_value?: number
    original_text?: string
    current_record_库容?: string
  }
  locked_basis?: Record<string, unknown>
  remaining_scope: {
    task_id: string
    title: string
    kind: string
    period: string
    period_label?: string
    value?: number
    unit: string
    reason: string
  }[]
  remark?: string
  issued: boolean
  created_at: string
  created_by: string
  message: string
}

export type ReconcileEvent = {
  event_id: string
  case_id: string
  at: string
  actor: string
  action: string
  label: string
}

export type ReconcileCaseSummary = {
  case_id: string
  title: string
  state: string
  state_label: string
  reservoir_name: string
  reservoir_oper_id: number
  period: string
  period_label?: string
  unit: string
  bulletin_id: number
  bulletin_year: string
  bulletin_scope: string
  bulletin_editor?: string
  operation_handler?: string
  locked_value: number
  locked_text: string
  locked_voucher_id: string
  receipt_id: string | null
  issued: boolean
  voucher_count: number
  open_task_count: number
  latest_correction: { correction_id: string; from_value: number; to_value: number; status: string; status_label: string } | null
}

export type ReconcileCaseDetail = ReconcileCaseSummary & {
  bulletin: Record<string, string | number | boolean> | null
  operation_record: Record<string, string | number | boolean> | null
  operation_records: Record<string, string | number | boolean>[]
  vouchers: Voucher[]
  corrections: Correction[]
  check_tasks: CheckTask[]
  receipts: Receipt[]
  events: ReconcileEvent[]
  capacity_lines: CapacityLine[]
  inbound_review?: { review_id: string; from_value: number; to_value: number; unit: string; received_at: string; received_by: string; result: string; submitted: boolean } | null
}

export type OverviewPayload = {
  ok: boolean
  stats: { label: string; value: number }[]
  scenario: Record<string, string | number>
  walkthrough: { step: number; key: string; title: string; detail: string }[]
}

export type ActionEnvelope<T> = { ok: boolean; message: string } & T

async function jsonRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const data = (await response.json().catch(() => ({}))) as Record<string, unknown>
  if (!response.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : `接口返回 ${response.status}`
    throw new Error(detail)
  }
  return data as T
}

function post(path: string, body?: Record<string, unknown>) {
  return jsonRequest<Record<string, unknown>>(path, {
    method: 'POST',
    body: JSON.stringify(body ?? {}),
  })
}

export const reconcileApi = {
  overview: () => jsonRequest<OverviewPayload>('/api/reconcile/overview'),
  listCases: async (): Promise<ReconcileCaseSummary[]> => {
    const data = await jsonRequest<{ items: ReconcileCaseSummary[] }>('/api/reconcile/cases')
    return data.items
  },
  getCase: (caseId: string) => jsonRequest<ReconcileCaseDetail>(`/api/reconcile/cases/${encodeURIComponent(caseId)}`),
  submitCorrection: (caseId: string, body: { to_value: number | string; reason?: string; handler?: string }) =>
    post(`/api/reconcile/cases/${encodeURIComponent(caseId)}/corrections`, body),
  confirm: (correctionId: string, side: 'operation' | 'bulletin' | 'both', body?: { operator?: string; remark?: string }) =>
    post(`/api/reconcile/corrections/${encodeURIComponent(correctionId)}/confirm-${side}`, body ?? {}),
  complete: (caseId: string, remark?: string) =>
    post(`/api/reconcile/cases/${encodeURIComponent(caseId)}/complete`, { remark }),
  receipts: async (): Promise<Receipt[]> => {
    const data = await jsonRequest<{ items: Receipt[] }>('/api/reconcile/receipts')
    return data.items
  },
  receiptByBulletin: async (bulletinId: number): Promise<Receipt> => {
    const data = await jsonRequest<{ receipt: Receipt }>(`/api/reconcile/bulletins/${bulletinId}/receipt`)
    return data.receipt
  },
  listTasks: async (status?: string): Promise<CheckTask[]> => {
    const query = status ? `?status=${encodeURIComponent(status)}` : ''
    const data = await jsonRequest<{ items: CheckTask[] }>(`/api/reconcile/check-tasks${query}`)
    return data.items
  },
  handleTask: (taskId: string, body: { conclusion?: string; confirmed_value?: number | string; handler?: string }) =>
    post(`/api/reconcile/check-tasks/${encodeURIComponent(taskId)}/handle`, body),
  capacityTrace: (operationId: number) =>
    jsonRequest<{ operation_record: Record<string, string | number | boolean>; operation_original_capacity: string; timeline: { at?: string; type: string; text: string; actor?: string }[] }>(
      `/api/reconcile/operation-records/${operationId}/capacity-trace`,
    ),
  resetDemo: () => post('/api/reconcile/reset-demo', {}),
}
