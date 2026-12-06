<template>
  <section class="page reconcile-page" data-testid="reconcile-view">
    <header class="page-head">
      <div>
        <h2>库容核对一致性</h2>
        <p class="page-desc">
          对齐水库运行记录的库容确认与水资源公报采纳记录：重开拟稿即可区分「已采用库容」与「仍在校核库容」，
          并联系到对应运行确认；完成编制只消费一份生效凭证，回执留痕实际采用值、时段与补核范围。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="reconcile-refresh" type="button" :disabled="loading" @click="refreshAll">
          {{ loading ? '加载中…' : '刷新核对数据' }}
        </button>
        <button class="btn ghost" data-testid="reconcile-reset" type="button" :disabled="busy !== ''" @click="resetDemo">
          重置100→102演示
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in overview?.stats ?? fallbackStats" :key="item.label" class="stat-card" data-testid="reconcile-stat">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p v-if="pageError" class="error-text" role="alert" data-testid="reconcile-error">{{ pageError }}</p>
    <p v-if="actionMessage" :class="['action-flash', actionMessage.ok ? 'ok' : 'bad']" role="status" data-testid="scenario-message">
      {{ actionMessage.text }}
    </p>

    <!-- 100→102 情景引导：按任务叙述的五步闭环 -->
    <section v-if="liveCaseId" class="rc-card guided" data-testid="scenario-panel">
      <div class="rc-card-head">
        <h3>情景核对闭环：同一时段先取 100 万m³，复核更正为 102 万m³</h3>
        <span class="rc-hint">案例 {{ liveCaseId }} · 青岚水库 · {{ scenarioPeriodLabel }}</span>
      </div>
      <ol class="stepper" data-testid="scenario-stepper">
        <li v-for="step in scenarioSteps" :key="step.key" :class="['step', step.done ? 'done' : '']" :data-testid="`step-${step.key}`">
          <span class="step-dot">{{ step.done ? '✓' : step.no }}</span>
          <div class="step-body">
            <strong>{{ step.title }}</strong>
            <small>{{ step.detail }}</small>
          </div>
        </li>
      </ol>

      <div class="guided-actions">
        <div class="guided-block" data-testid="scenario-submit-block">
          <h4>① 打开取 100 的拟稿后，运行侧提交 102 更正</h4>
          <div class="inline-form">
            <label>
              <span>更正后库容（万m³）</span>
              <input v-model="correctionForm.toValue" data-testid="correction-to-value" inputmode="decimal" />
            </label>
            <label class="grow">
              <span>复核结果 / 更正原因</span>
              <input v-model="correctionForm.reason" data-testid="correction-reason" placeholder="库容曲线复核：确认库容更正为102万m³" />
            </label>
            <button class="btn primary" data-testid="scenario-submit-correction" type="button"
                    :disabled="busy === 'submit-correction'" @click="doSubmitCorrection">
              {{ busy === 'submit-correction' ? '提交中…' : '运行侧提交102更正' }}
            </button>
          </div>
          <p v-if="latestCorrection" class="inline-state" data-testid="correction-state">
            更正单 <strong>{{ latestCorrection.correction_id }}</strong>：
            {{ formatNum(latestCorrection.from_value) }}→{{ formatNum(latestCorrection.to_value) }} 万m³，
            状态 <span :class="['tag', correctionTagClass(latestCorrection.status)]">{{ latestCorrection.status_label }}</span>
            ；派生后续核对 {{ latestCorrection.check_task_id }}
          </p>
        </div>

        <div class="guided-block" data-testid="scenario-confirm-block">
          <h4>② 同时办两端确认</h4>
          <div class="button-row">
            <button class="btn" data-testid="scenario-confirm-operation" type="button"
                    :disabled="!latestCorrection || busy !== '' || !!latestCorrection.operation_confirmation.at"
                    @click="doConfirm('operation')">
              运行端确认（102复核成立）
            </button>
            <button class="btn" data-testid="scenario-confirm-bulletin" type="button"
                    :disabled="!latestCorrection || busy !== '' || !!latestCorrection.bulletin_confirmation.at"
                    @click="doConfirm('bulletin')">
              公报端确认（保留100依据·转后续核对）
            </button>
            <button class="btn primary" data-testid="scenario-confirm-both" type="button"
                    :disabled="!latestCorrection || busy !== ''" @click="doConfirm('both')">
              {{ busy === 'confirm-both' ? '办理中…' : '同时办两端确认' }}
            </button>
          </div>
          <div v-if="latestCorrection" class="confirm-grid">
            <div :class="['confirm-item', latestCorrection.operation_confirmation.at ? 'confirmed' : '']" data-testid="operation-confirmation">
              <span class="confirm-end">运行端</span>
              <template v-if="latestCorrection.operation_confirmation.at">
                <strong>{{ latestCorrection.operation_confirmation.by }} · {{ latestCorrection.operation_confirmation.at }}</strong>
                <small>{{ latestCorrection.operation_confirmation.remark }}</small>
              </template>
              <small v-else>待运行记录经办人确认</small>
            </div>
            <div :class="['confirm-item', latestCorrection.bulletin_confirmation.at ? 'confirmed' : '']" data-testid="bulletin-confirmation">
              <span class="confirm-end">公报端</span>
              <template v-if="latestCorrection.bulletin_confirmation.at">
                <strong>{{ latestCorrection.bulletin_confirmation.by }} · {{ latestCorrection.bulletin_confirmation.at }}</strong>
                <small>{{ latestCorrection.bulletin_confirmation.remark }}</small>
              </template>
              <small v-else>待公报编辑确认拟稿处置</small>
            </div>
          </div>
        </div>

        <div class="guided-block" data-testid="scenario-complete-block">
          <h4>③ 完成编制：消费库容校核凭证并出具回执</h4>
          <div class="button-row">
            <button class="btn primary" data-testid="scenario-complete" type="button"
                    :disabled="busy === 'complete' || scenarioCompleted" @click="doComplete()">
              {{ busy === 'complete' ? '编制完成中…' : scenarioCompleted ? '本轮编制已完成（回执唯一）' : '完成编制并消费100凭证' }}
            </button>
            <button class="btn" data-testid="scenario-requery-receipt" type="button"
                    :disabled="busy === 'requery' || !detail?.bulletin" @click="doRequery">
              {{ busy === 'requery' ? '重查中…' : '重查公报编制回执' }}
            </button>
            <RouterLink class="btn" :to="`/water_resource`">前往水资源公报模块</RouterLink>
          </div>
        </div>
      </div>
    </section>

    <div class="rc-layout">
      <!-- 案例列表 -->
      <aside class="rc-case-list" data-testid="case-list">
        <h3>核对案例</h3>
        <button v-for="item in cases" :key="item.case_id" type="button"
                :class="['case-item', selectedId === item.case_id ? 'active' : '']"
                :data-testid="`case-item-${item.case_id}`" @click="selectCase(item.case_id)">
          <span class="case-title">{{ item.title }}</span>
          <span class="case-meta">{{ item.reservoir_name }} · {{ item.period_label || item.period }}</span>
          <span class="case-tags">
            <span :class="['tag', item.issued ? 'tag-issued' : 'tag-drafting']">{{ item.state_label }}</span>
            <span class="tag tag-neutral">采用 {{ item.locked_text }}</span>
            <span v-if="item.open_task_count" class="tag tag-warn">待核 {{ item.open_task_count }}</span>
          </span>
        </button>
      </aside>

      <!-- 案例详情 -->
      <main class="rc-detail" v-if="detail" data-testid="case-detail">
        <div class="rc-card">
          <div class="rc-card-head">
            <div>
              <h3 data-testid="detail-title">{{ detail.title }}</h3>
              <p class="rc-sub">
                公报 #{{ detail.bulletin_id }}（{{ detail.bulletin_year }}·{{ detail.bulletin_scope }}，
                当前状态：{{ detail.bulletin?.status ?? '—' }}）
                ｜ 运行记录 #{{ detail.reservoir_oper_id }}（{{ detail.reservoir_name }}）
                <RouterLink class="link-inline" :to="`/reservoir_oper`">打开水库运行模块 →</RouterLink>
                <RouterLink class="link-inline" :to="`/water_resource`">打开公报模块 →</RouterLink>
              </p>
            </div>
            <span :class="['tag', detail.issued ? 'tag-issued' : 'tag-drafting']" data-testid="detail-state">{{ detail.state_label }}</span>
          </div>

          <!-- 已采用 vs 仍在校核 对照 -->
          <h4 class="section-title">库容采用与校核对照（重开拟稿视图）</h4>
          <div class="table-scroll">
            <table class="data-table" data-testid="capacity-lines">
              <thead>
                <tr>
                  <th>时段</th><th>库容值</th><th>核对状态</th><th>校核凭证 / 核对单</th>
                  <th>对应运行确认</th><th>运行记录原值</th><th>回链</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="line in detail.capacity_lines" :key="line.line_key"
                    :data-testid="`capacity-line-${line.kind}`" :data-state="line.state">
                  <td>{{ line.period_label || line.period }}</td>
                  <td><strong>{{ line.value_text }}</strong></td>
                  <td><span :class="['tag', lineTagClass(line.state)]">{{ line.state_label }}</span></td>
                  <td class="mono">
                    <span v-if="line.voucher_id">{{ line.voucher_id }}<small v-if="line.voucher_state">（{{ line.voucher_state === 'consumed' ? '已消费' : '生效' }}）</small></span>
                    <span v-else-if="line.correction_id">{{ line.correction_id }}<small v-if="line.task_id"> / {{ line.task_id }}</small></span>
                    <span v-else-if="line.task_id">{{ line.task_id }}</span>
                    <span v-else>—</span>
                  </td>
                  <td>
                    <template v-if="line.confirmation?.by">
                      {{ line.confirmation.by }}<br /><small class="text-muted">{{ line.confirmation.at }}</small>
                    </template>
                    <span v-else class="text-muted">待运行确认</span>
                  </td>
                  <td>{{ line.operation_original_text ?? '—' }}</td>
                  <td>
                    <RouterLink v-if="line.operation_link" class="link"
                                :to="`/${line.operation_link.module}`"
                                :data-testid="`line-link-${line.operation_id}`">
                      运行记录#{{ line.operation_id }}
                    </RouterLink>
                    <span v-else>—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <!-- 更正单 -->
        <div v-if="detail.corrections.length" class="rc-card" data-testid="corrections-card">
          <div class="rc-card-head"><h4>库容更正单与两端确认</h4></div>
          <article v-for="corr in detail.corrections" :key="corr.correction_id" class="correction-card"
                   :data-testid="`correction-card-${corr.correction_id}`">
            <div class="correction-head">
              <strong class="mono">{{ corr.correction_id }}</strong>
              <span :class="['tag', correctionTagClass(corr.status)]">{{ corr.status_label }}</span>
              <span class="correction-values">{{ formatNum(corr.from_value) }} → {{ formatNum(corr.to_value) }} {{ corr.unit }}</span>
            </div>
            <p class="correction-reason">{{ corr.reason }}</p>
            <div class="confirm-grid">
              <div :class="['confirm-item', corr.operation_confirmation.at ? 'confirmed' : '']">
                <span class="confirm-end">运行端 · {{ corr.submitted_by }}</span>
                <template v-if="corr.operation_confirmation.at">
                  <strong>{{ corr.operation_confirmation.by }} · {{ corr.operation_confirmation.at }}</strong>
                  <small>{{ corr.operation_confirmation.remark }}</small>
                </template>
                <small v-else>尚未确认</small>
              </div>
              <div :class="['confirm-item', corr.bulletin_confirmation.at ? 'confirmed' : '']">
                <span class="confirm-end">公报端</span>
                <template v-if="corr.bulletin_confirmation.at">
                  <strong>{{ corr.bulletin_confirmation.by }} · {{ corr.bulletin_confirmation.at }}</strong>
                  <small>{{ corr.bulletin_confirmation.remark }}</small>
                </template>
                <small v-else>尚未确认</small>
              </div>
            </div>
          </article>
        </div>

        <!-- 编制回执 -->
        <div class="rc-card" data-testid="receipts-card">
          <div class="rc-card-head">
            <h4>公报编制回执</h4>
            <button v-if="detail.state === 'drafting'" class="btn primary" type="button"
                    data-testid="detail-complete" :disabled="busy === 'detail-complete'" @click="doComplete(selectedId)">
              {{ busy === 'detail-complete' ? '处理中…' : '完成编制并消费凭证' }}
            </button>
          </div>
          <div v-if="queriedReceipt" class="receipt-hero" data-testid="queried-receipt">
            <div class="receipt-hero-head">
              <span class="receipt-id mono">{{ queriedReceipt.receipt_id }}</span>
              <span class="tag tag-ok">重查于 {{ receiptQueryAt }}</span>
            </div>
            <p class="receipt-message">{{ queriedReceipt.message }}</p>
            <ReceiptBody :receipt="queriedReceipt" />
          </div>
          <article v-for="receipt in detail.receipts" :key="receipt.receipt_id" class="receipt-card"
                   :data-testid="`receipt-card-${receipt.receipt_id}`">
            <div class="receipt-hero-head">
              <span class="receipt-id mono">{{ receipt.receipt_id }}</span>
              <span :class="['tag', receipt.issued ? 'tag-issued' : 'tag-ok']">{{ receipt.issued ? '公报已签发' : '编制完成回执' }}</span>
              <small class="text-muted">{{ receipt.created_at }} · {{ receipt.created_by }}</small>
            </div>
            <p class="receipt-message">{{ receipt.message }}</p>
            <ReceiptBody :receipt="receipt" />
          </article>
          <p v-if="!detail.receipts.length && !queriedReceipt" class="empty-state">
            该拟稿尚未完成编制；完成编制并消费库容校核凭证后，回执将在此展示实际采用值、时段与仍须补核范围。
          </p>
        </div>

        <!-- 本案例核对任务 -->
        <div class="rc-card" data-testid="case-tasks-card">
          <div class="rc-card-head"><h4>后续核对任务（本案例）</h4></div>
          <div class="table-scroll">
            <table class="data-table" data-testid="case-check-tasks">
              <thead>
                <tr><th>任务号</th><th>类型</th><th>时段</th><th>待核值</th><th>状态</th><th>经办人</th><th>办理</th></tr>
              </thead>
              <tbody>
                <tr v-for="task in detail.check_tasks" :key="task.task_id" :data-testid="`task-row-${task.task_id}`">
                  <td class="mono">{{ task.task_id }}</td>
                  <td>{{ task.kind_label }}</td>
                  <td>{{ task.period_label || task.period }}</td>
                  <td>{{ formatNum(task.value) }} {{ task.unit }}</td>
                  <td><span :class="['tag', task.status === 'handled' ? 'tag-ok' : 'tag-warn']">{{ task.status_label }}</span></td>
                  <td>{{ task.assignee }}</td>
                  <td>
                    <button v-if="task.status === 'pending'" class="link" type="button"
                            :data-testid="`handle-task-${task.task_id}`" @click="openHandle(task)">
                      {{ task.action_label || '办理核对' }}
                    </button>
                    <span v-else class="text-muted">已办结</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <!-- 审计时间线 -->
        <div class="rc-card" data-testid="events-card">
          <div class="rc-card-head"><h4>核对留痕时间线</h4></div>
          <ol class="event-timeline">
            <li v-for="event in detail.events" :key="event.event_id" :data-testid="`event-${event.event_id}`">
              <span class="event-at">{{ event.at }}</span>
              <span class="event-actor">{{ event.actor }}</span>
              <span class="event-label">{{ event.label }}</span>
            </li>
          </ol>
        </div>
      </main>
    </div>

    <!-- 全局核对任务台账 -->
    <section class="rc-card" data-testid="task-ledger">
      <div class="rc-card-head">
        <h3>核对任务台账（全部案例）</h3>
        <div class="ledger-filters">
          <button v-for="f in taskFilters" :key="f.value" type="button"
                  :class="['btn', taskFilter === f.value ? 'primary' : '']"
                  :data-testid="`task-filter-${f.value || 'all'}`" @click="setTaskFilter(f.value)">
            {{ f.label }}
          </button>
        </div>
      </div>
      <div class="table-scroll">
        <table class="data-table" data-testid="all-check-tasks">
          <thead>
            <tr><th>任务号</th><th>类型</th><th>水库 / 时段</th><th>待核值</th><th>状态</th><th>来源</th><th>办理</th></tr>
          </thead>
          <tbody>
            <tr v-for="task in filteredTasks" :key="task.task_id" :data-testid="`ledger-row-${task.task_id}`">
              <td class="mono">{{ task.task_id }}</td>
              <td>{{ task.kind_label }}</td>
              <td>{{ task.reservoir_name }} · {{ task.period_label || task.period }}</td>
              <td>{{ formatNum(task.value) }} {{ task.unit }}</td>
              <td><span :class="['tag', task.status === 'handled' ? 'tag-ok' : 'tag-warn']">{{ task.status_label }}</span></td>
              <td>{{ task.source || '—' }}</td>
              <td>
                <button v-if="task.status === 'pending'" class="link" type="button"
                        :data-testid="`ledger-handle-${task.task_id}`" @click="openHandle(task)">办理核对</button>
                <span v-else class="text-muted">{{ task.handle_result?.handler }} 已办结</span>
              </td>
            </tr>
            <tr v-if="!filteredTasks.length"><td colspan="7" class="empty-state">当前筛选下没有核对任务</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 已签发公报追溯 -->
    <section class="rc-card" data-testid="issued-trace">
      <div class="rc-card-head"><h3>已签发公报库容及运行记录原值追溯</h3></div>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>公报</th><th>范围/年份</th><th>水库时段</th><th>公报采纳库容</th><th>运行记录原值</th><th>回执凭证</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in issuedCases" :key="item.case_id" :data-testid="`issued-row-${item.bulletin_id}`">
              <td>#{{ item.bulletin_id }} {{ item.bulletin_editor }} 编制</td>
              <td>{{ item.bulletin_scope }} · {{ item.bulletin_year }}</td>
              <td>{{ item.reservoir_name }} · {{ item.period_label || item.period }}</td>
              <td><strong>{{ item.locked_text }}</strong></td>
              <td>{{ item.locked_text }}（运行记录 #{{ item.reservoir_oper_id }} 原值快照）</td>
              <td class="mono">{{ item.receipt_id }}</td>
              <td><button class="link" type="button" :data-testid="`view-issued-${item.case_id}`" @click="selectCase(item.case_id)">查看追溯链</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 办理核对任务弹窗 -->
    <div v-if="showHandle && handleTarget" class="modal-backdrop" data-testid="handle-modal">
      <form class="modal" @submit.prevent="submitHandle">
        <h3>办理核对任务 {{ handleTarget.task_id }}</h3>
        <p class="rc-sub">{{ handleTarget.title }}</p>
        <label class="create-field">
          <span>核对结论</span>
          <textarea v-model="handleForm.conclusion" rows="3" data-testid="handle-conclusion"
                    placeholder="例如：库容曲线复核无误，确认值纳入下一轮公报编制"></textarea>
        </label>
        <label class="create-field">
          <span>确认库容（{{ handleTarget.unit }}，留空取待核值）</span>
          <input v-model="handleForm.confirmedValue" data-testid="handle-value" inputmode="decimal" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showHandle = false">取消</button>
          <button class="btn primary" data-testid="submit-handle" type="submit" :disabled="busy === 'handle'">
            {{ busy === 'handle' ? '提交中…' : '办结并形成下一轮凭证' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, h, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { reconcileApi, type CheckTask, type Receipt, type ReconcileCaseDetail, type ReconcileCaseSummary, type OverviewPayload } from '@/api/reconcile'

// 回执明细的轻量子组件（同文件内定义，避免新增文件）。
const ReceiptBody = {
  props: { receipt: { type: Object as () => Receipt, required: true } },
  setup(props: { receipt: Receipt }) {
    return () =>
      h('div', { class: 'receipt-body' }, [
        h('dl', { class: 'receipt-fields' }, [
          h('div', { class: 'receipt-field' }, [h('dt', '实际采用值'), h('dd', { 'data-testid': 'receipt-adopted-value' }, `${props.receipt.adopted_text}（数值 ${props.receipt.adopted_value}）`)]),
          h('div', { class: 'receipt-field' }, [h('dt', '该时段'), h('dd', `${props.receipt.period_label || props.receipt.period}（${props.receipt.period}）`)]),
          h('div', { class: 'receipt-field' }, [h('dt', '消费凭证（仅一份）'), h('dd', { 'data-testid': 'receipt-vouchers' }, props.receipt.consumed_vouchers.map((v) => `${v.voucher_id} V${v.version}=${v.value_text}`).join('；'))]),
          h('div', { class: 'receipt-field' }, [h('dt', '所据运行记录原值'), h('dd', `${props.receipt.operation_basis.original_text ?? '—'}（运行记录 #${props.receipt.operation_basis.operation_id}，${props.receipt.operation_basis.recorder ?? ''}）`)]),
        ]),
        h('div', { class: 'receipt-scope', 'data-testid': 'receipt-remaining-scope' }, [
          h('strong', `仍须补核范围（${props.receipt.remaining_scope.length} 项）：`),
          props.receipt.remaining_scope.length
            ? h('ul', { class: 'scope-list' }, props.receipt.remaining_scope.map((s) =>
                h('li', { key: s.task_id, 'data-testid': `scope-${s.task_id}` }, [
                  h('span', { class: 'mono' }, s.task_id),
                  `｜${s.title}｜待核 ${s.value ?? '—'}${s.unit}｜${s.reason}`,
                ])))
            : h('span', '无（本轮时段核对范围已全部闭合）'),
        ]),
        props.receipt.remark ? h('p', { class: 'receipt-remark' }, `编制备注：${props.receipt.remark}`) : null,
      ])
  },
}

const route = useRoute()
const router = useRouter()

const overview = ref<OverviewPayload | null>(null)
const cases = ref<ReconcileCaseSummary[]>([])
const detail = ref<ReconcileCaseDetail | null>(null)
const allTasks = ref<CheckTask[]>([])
const selectedId = ref<string>('')
const loading = ref(false)
const pageError = ref('')
const busy = ref('')
const actionMessage = ref<{ ok: boolean; text: string } | null>(null)

const correctionForm = ref({ toValue: '102', reason: '' })
const showHandle = ref(false)
const handleTarget = ref<CheckTask | null>(null)
const handleForm = ref({ conclusion: '', confirmedValue: '' })
const queriedReceipt = ref<Receipt | null>(null)
const receiptQueryAt = ref('')
const taskFilter = ref<string>('pending')

const fallbackStats = [
  { label: '核对案例', value: 0 },
  { label: '编制回执', value: 0 },
  { label: '生效未消费凭证', value: 0 },
  { label: '待办后续核对', value: 0 },
  { label: '更正单', value: 0 },
]

const taskFilters = [
  { value: 'pending', label: '待办理' },
  { value: 'handled', label: '已办结' },
  { value: '', label: '全部' },
]

const liveCaseId = computed(() => String(overview.value?.scenario?.live_case_id ?? 'RC-QLAN-20261120'))
const scenarioPeriodLabel = computed(() => overview.value?.scenario?.period ?? '2026-11-20 08:00')
const latestCorrection = computed(() => {
  const list = detail.value?.corrections ?? []
  return list.length ? list[list.length - 1] : null
})
const scenarioCompleted = computed(() => {
  if (!detail.value) return false
  return detail.value.state === 'completed' || detail.value.state === 'issued'
    || detail.value.receipts.some((r) => r.case_id === liveCaseId.value)
})
const scenarioSteps = computed(() => [
  { no: 1, key: 'reopen', title: '重新打开取100的拟稿', detail: '区分100已采用与102/101仍在校核，联系运行确认', done: !!detail.value && selectedId.value === liveCaseId.value },
  { no: 2, key: 'submit_correction', title: '运行侧提交102更正', detail: '生成更正单与可办理后续核对任务', done: (detail.value?.corrections.length ?? 0) > 0 },
  { no: 3, key: 'confirm_both', title: '同时办两端确认', detail: '运行端确认更正、公报端确认保留100转后续', done: latestCorrection.value?.status === 'both_confirmed' },
  { no: 4, key: 'complete', title: '完成编制消费凭证', detail: '仅消费100的V1凭证一份，生成回执', done: scenarioCompleted.value },
  { no: 5, key: 'requery', title: '重查回执与台账', detail: '仅一份库容实际采用；旧稿依据与下一笔核对可查', done: queriedReceipt.value !== null },
])

const issuedCases = computed(() => cases.value.filter((item) => item.issued))
const filteredTasks = computed(() => {
  if (!taskFilter.value) return allTasks.value
  return allTasks.value.filter((task) => task.status === taskFilter.value)
})

function formatNum(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—'
  const num = typeof value === 'number' ? value : Number(String(value).replace(/[^\d.\-]/g, ''))
  return Number.isFinite(num) ? String(num) : String(value)
}

function lineTagClass(state: string): string {
  if (state === 'adopted_consumed') return 'tag-ok'
  if (state === 'adopted_locked') return 'tag-adopted'
  if (state === 'verified_handled') return 'tag-info'
  return 'tag-warn'
}

function correctionTagClass(status: string): string {
  if (status === 'both_confirmed') return 'tag-ok'
  if (status.startsWith('operation') || status.startsWith('bulletin')) return 'tag-info'
  return 'tag-warn'
}

function flash(text: string, ok = true) {
  actionMessage.value = { ok, text }
}

async function loadOverviewAndCases() {
  const [overviewPayload, caseList, taskList] = await Promise.all([
    reconcileApi.overview(),
    reconcileApi.listCases(),
    reconcileApi.listTasks(),
  ])
  overview.value = overviewPayload
  cases.value = caseList
  allTasks.value = taskList
}

async function loadDetail(id: string) {
  detail.value = await reconcileApi.getCase(id)
}

async function refreshAll() {
  loading.value = true
  pageError.value = ''
  try {
    await loadOverviewAndCases()
    if (!selectedId.value && cases.value.length) {
      selectedId.value = String(route.query.case ?? liveCaseId.value)
    }
    if (!cases.value.some((item) => item.case_id === selectedId.value) && cases.value.length) {
      selectedId.value = cases.value[0].case_id
    }
    await loadDetail(selectedId.value)
  } catch (error) {
    pageError.value = error instanceof Error ? error.message : '核对数据加载失败'
  } finally {
    loading.value = false
  }
}

async function selectCase(id: string) {
  if (id === selectedId.value) return
  selectedId.value = id
  queriedReceipt.value = null
  router.replace({ path: '/reconcile', query: { case: id } })
  try {
    await loadDetail(id)
  } catch (error) {
    pageError.value = error instanceof Error ? error.message : '案例详情加载失败'
  }
}

async function refreshAfterAction() {
  await Promise.all([loadOverviewAndCases(), loadDetail(selectedId.value)])
}

async function runAction(key: string, action: () => Promise<{ message?: string }>, successText?: string) {
  busy.value = key
  actionMessage.value = null
  try {
    const result = await action()
    flash(result.message || successText || '操作完成', true)
    await refreshAfterAction()
    return result
  } catch (error) {
    flash(error instanceof Error ? error.message : '操作失败', false)
    return null
  } finally {
    busy.value = ''
  }
}

async function doSubmitCorrection() {
  const target = selectedId.value === liveCaseId.value ? liveCaseId.value : selectedId.value
  const reason = correctionForm.value.reason.trim() || detail.value?.inbound_review?.result || '运行复核确认库容更正'
  await runAction('submit-correction', () =>
    reconcileApi.submitCorrection(target, { to_value: correctionForm.value.toValue.trim() || '102', reason, handler: '林调度' }),
  )
}

async function doConfirm(side: 'operation' | 'bulletin' | 'both') {
  const corr = latestCorrection.value
  if (!corr) {
    flash('请先由运行侧提交 102 更正单', false)
    return
  }
  await runAction(`confirm-${side}`, () => reconcileApi.confirm(corr.correction_id, side))
}

async function doComplete(caseId?: string) {
  const target = caseId ?? liveCaseId.value
  const result = await runAction('complete', () => reconcileApi.complete(target, '核对一致性工作台完成编制'))
  if (result && detail.value) {
    const receipt = detail.value.receipts.find((r) => r.case_id === target)
    if (receipt) queriedReceipt.value = receipt
  }
}

async function doRequery() {
  if (!detail.value) return
  await runAction('requery', async () => {
    const receipt = await reconcileApi.receiptByBulletin(detail.value!.bulletin_id)
    queriedReceipt.value = receipt
    receiptQueryAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
    return { message: `已重查公报 #${detail.value!.bulletin_id} 回执 ${receipt.receipt_id}：实际采用 ${receipt.adopted_text}，消费凭证 ${receipt.consumed_voucher_count} 份` }
  })
}

function openHandle(task: CheckTask) {
  handleTarget.value = task
  handleForm.value = { conclusion: '', confirmedValue: task.status === 'pending' ? String(task.value ?? '') : '' }
  showHandle.value = true
}

async function submitHandle() {
  const task = handleTarget.value
  if (!task) return
  busy.value = 'handle'
  try {
    const result = await reconcileApi.handleTask(task.task_id, {
      conclusion: handleForm.value.conclusion.trim() || undefined,
      confirmed_value: handleForm.value.confirmedValue.trim() || undefined,
      handler: task.assignee,
    })
    showHandle.value = false
    flash(String((result as { message?: string }).message ?? '核对任务已办结'), true)
    await refreshAfterAction()
  } catch (error) {
    flash(error instanceof Error ? error.message : '办理失败', false)
  } finally {
    busy.value = ''
  }
}

function setTaskFilter(value: string) {
  taskFilter.value = value
}

async function resetDemo() {
  if (!window.confirm('确认重置库容核对演示场景？当前产生的更正、两端确认、回执与任务办理结果将恢复为初始的 100→102 状态。')) {
    return
  }
  busy.value = 'reset'
  try {
    await reconcileApi.resetDemo()
    queriedReceipt.value = null
    correctionForm.value = { toValue: '102', reason: '' }
    selectedId.value = liveCaseId.value
    router.replace({ path: '/reconcile', query: { case: liveCaseId.value } })
    await refreshAll()
    flash('演示场景已重置：青岚水库 100 拟稿、102 复核更正待提交', true)
  } catch (error) {
    pageError.value = error instanceof Error ? error.message : '重置失败'
  } finally {
    busy.value = ''
  }
}

onMounted(refreshAll)
</script>

<style scoped>
.reconcile-page h2 { margin: 0; }
.rc-hint { color: var(--muted); font-size: 12px; }
.action-flash { padding: 8px 12px; border-radius: 8px; font-size: 13px; margin: 8px 0; border: 1px solid; }
.action-flash.ok { background: #e6f4ea; border-color: #b7dfc1; color: #137333; }
.action-flash.bad { background: #fce8e6; border-color: #f3c2bd; color: #c5221f; }

.rc-card { background: #fff; border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; margin-bottom: 16px; }
.rc-card-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 10px; flex-wrap: wrap; }
.rc-card-head h3, .rc-card-head h4 { margin: 0; font-size: 15px; }
.rc-sub { margin: 4px 0 0; color: var(--muted); font-size: 12px; }
.link-inline { color: var(--brand); text-decoration: none; margin-left: 8px; font-size: 12px; }
.section-title { font-size: 13px; margin: 12px 0 8px; color: #344e40; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
.text-muted { color: var(--muted); }

.tag { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; white-space: nowrap; }
.tag-ok { background: #e6f4ea; color: #137333; }
.tag-adopted { background: #e8f0fe; color: #1967d2; }
.tag-warn { background: #fef7e0; color: #b06000; }
.tag-info { background: #eef2ff; color: #3730a3; }
.tag-issued { background: #e6f4ea; color: #0b5d34; border: 1px solid #b7dfc1; }
.tag-drafting { background: #fff4e5; color: #9a5b00; border: 1px solid #f0d3a8; }
.tag-neutral { background: #f1f5f9; color: #475569; }

.guided { border-color: #c7d7f5; box-shadow: 0 6px 24px rgba(31, 111, 235, 0.08); }
.stepper { list-style: none; margin: 8px 0 14px; padding: 0; display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; }
.step { display: flex; gap: 8px; align-items: flex-start; background: #f8fafc; border: 1px solid var(--border); border-radius: 10px; padding: 8px; }
.step.done { background: #f0f7ff; border-color: #b9d4fb; }
.step-dot { flex: none; width: 22px; height: 22px; border-radius: 50%; background: #cbd5e1; color: #fff; display: grid; place-items: center; font-size: 12px; font-weight: 700; }
.step.done .step-dot { background: #1f6feb; }
.step-body strong { display: block; font-size: 12.5px; line-height: 1.35; }
.step-body small { display: block; color: var(--muted); font-size: 11px; line-height: 1.4; margin-top: 2px; }

.guided-actions { display: grid; grid-template-columns: 1fr; gap: 12px; }
.guided-block { border-top: 1px dashed var(--border); padding-top: 10px; }
.guided-block h4 { margin: 0 0 8px; font-size: 13.5px; }
.inline-form { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap; }
.inline-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.inline-form label.grow { flex: 1; min-width: 220px; }
.inline-form input { border: 1px solid var(--border); border-radius: 6px; padding: 7px 9px; font-size: 13px; min-width: 130px; }
.inline-state { font-size: 12.5px; margin: 8px 0 0; color: #334155; }
.button-row { display: flex; gap: 8px; flex-wrap: wrap; }

.confirm-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 10px; }
.confirm-item { border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; background: #f8fafc; display: flex; flex-direction: column; gap: 3px; }
.confirm-item.confirmed { background: #f0f9f2; border-color: #b7dfc1; }
.confirm-end { font-size: 12px; color: var(--muted); }
.confirm-item strong { font-size: 12.5px; }
.confirm-item small { font-size: 11.5px; color: #475569; line-height: 1.45; }

.rc-layout { display: grid; grid-template-columns: 300px minmax(0, 1fr); gap: 16px; align-items: start; }
.rc-case-list { background: #fff; border: 1px solid var(--border); border-radius: 12px; padding: 12px; position: sticky; top: 12px; }
.rc-case-list h3 { margin: 0 0 10px; font-size: 14px; }
.case-item { display: block; width: 100%; text-align: left; border: 1px solid var(--border); background: #fff; border-radius: 10px; padding: 10px; margin-bottom: 8px; cursor: pointer; }
.case-item:hover { border-color: #9cc0f7; }
.case-item.active { border-color: var(--brand); box-shadow: 0 0 0 2px rgba(31, 111, 235, 0.15); }
.case-title { display: block; font-size: 13px; font-weight: 600; line-height: 1.4; }
.case-meta { display: block; font-size: 12px; color: var(--muted); margin: 4px 0 6px; }
.case-tags { display: flex; flex-wrap: wrap; gap: 4px; }
.case-tags .tag { font-size: 11px; padding: 1px 7px; }
.rc-detail { min-width: 0; }

.correction-card { border: 1px solid #f0d3a8; background: #fffdf7; border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; }
.correction-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.correction-values { font-weight: 700; color: #9a5b00; font-size: 14px; }
.correction-reason { font-size: 12.5px; color: #475569; margin: 6px 0 0; }

.receipt-card, .receipt-hero { border: 1px solid #b7dfc1; background: #f6fef8; border-radius: 10px; padding: 12px; margin-bottom: 10px; }
.receipt-hero { border-width: 2px; box-shadow: 0 4px 16px rgba(19, 115, 51, 0.08); }
.receipt-hero-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.receipt-id { font-weight: 700; color: #0b5d34; }
.receipt-message { font-size: 13px; margin: 8px 0; color: #14532d; }
.receipt-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 16px; margin: 0; }
.receipt-field dt { font-size: 11.5px; color: var(--muted); }
.receipt-field dd { margin: 2px 0 0; font-size: 13px; font-weight: 600; }
.receipt-scope { margin-top: 10px; font-size: 12.5px; border-top: 1px dashed #b7dfc1; padding-top: 8px; }
.scope-list { margin: 6px 0 0; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; }
.scope-list li { line-height: 1.5; }
.receipt-remark { font-size: 12px; color: var(--muted); margin: 8px 0 0; }

.event-timeline { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.event-timeline li { display: grid; grid-template-columns: 132px 80px 1fr; gap: 8px; font-size: 12.5px; padding: 6px 8px; border-bottom: 1px solid #f0f2f5; }
.event-at { color: var(--muted); font-family: ui-monospace, monospace; }
.event-actor { color: #334155; font-weight: 600; }
.event-label { color: #1f2937; line-height: 1.5; }

.ledger-filters { display: flex; gap: 6px; flex-wrap: wrap; }
.ledger-filters .btn { padding: 4px 12px; font-size: 12.5px; }
.modal textarea { width: 100%; box-sizing: border-box; border: 1px solid var(--border); border-radius: 6px; padding: 8px; font: inherit; resize: vertical; }

@media (max-width: 1100px) {
  .stepper { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .rc-layout { grid-template-columns: 1fr; }
  .rc-case-list { position: static; }
  .receipt-fields { grid-template-columns: 1fr; }
}
</style>
