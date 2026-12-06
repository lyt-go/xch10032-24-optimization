<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <RouterLink v-if="hasReconcile" class="btn" data-testid="open-reconcile-workbench" to="/reconcile">
          库容核对一致性工作台
        </RouterLink>
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th v-if="hasReconcile">核对一致性</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td v-if="hasReconcile" class="reconcile-cell">
            <RouterLink
              v-if="reconcileCell(row)"
              class="reconcile-link"
              :to="reconcileCell(row)!.to"
              :data-testid="reconcileCell(row)!.testid"
            >
              <span :class="['reconcile-tag', reconcileCell(row)!.cls]">{{ reconcileCell(row)!.label }}</span>
            </RouterLink>
            <span v-else class="reconcile-none">—</span>
          </td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2 + (hasReconcile ? 1 : 0)" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import { reconcileApi, type CheckTask, type ReconcileCaseSummary } from '@/api/reconcile'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// 库容核对一致性：仅水库运行 / 水资源公报两个模块挂载跨模块核对状态列。
const hasReconcile = computed(
  () => props.moduleKey === 'reservoir_oper' || props.moduleKey === 'water_resource',
)
const reconcileCases = ref<ReconcileCaseSummary[]>([])
const reconcileTasks = ref<CheckTask[]>([])

type ReconcileCell = { to: string; label: string; cls: string; testid: string } | null

function formatCellNumber(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—'
  const num = typeof value === 'number' ? value : Number(String(value).replace(/[^\d.\-]/g, ''))
  return Number.isFinite(num) ? String(num) : String(value)
}

function reconcileLabel(c: ReconcileCaseSummary): string {
  const parts = [c.state === 'drafting' ? `拟稿采用 ${c.locked_text}` : `已实际采用 ${c.locked_text}`]
  if (c.latest_correction) parts.push(`更正→${formatCellNumber(c.latest_correction.to_value)}`)
  if (c.open_task_count > 0) parts.push(`待核${c.open_task_count}`)
  return parts.join(' · ')
}

function reconcileTagClass(c: ReconcileCaseSummary): string {
  if (c.state === 'issued' || c.state === 'completed') return 'rt-ok'
  if (c.latest_correction || c.open_task_count > 0) return 'rt-warn'
  return 'rt-lock'
}

function reconcileCell(row: EntryRow): ReconcileCell {
  const rowId = Number(row.id)
  if (props.moduleKey === 'water_resource') {
    const c = reconcileCases.value.find((item) => item.bulletin_id === rowId)
    if (!c) return null
    return {
      to: `/reconcile?case=${encodeURIComponent(c.case_id)}`,
      label: reconcileLabel(c),
      cls: reconcileTagClass(c),
      testid: `reconcile-link-${row.id}`,
    }
  }
  if (props.moduleKey === 'reservoir_oper') {
    const c = reconcileCases.value.find((item) => item.reservoir_oper_id === rowId)
    if (c) {
      return {
        to: `/reconcile?case=${encodeURIComponent(c.case_id)}`,
        label: reconcileLabel(c),
        cls: reconcileTagClass(c),
        testid: `reconcile-link-${row.id}`,
      }
    }
    const task = reconcileTasks.value.find(
      (t) => t.reservoir_oper_id === rowId && t.status === 'pending',
    )
    if (task) {
      return {
        to: `/reconcile?case=${encodeURIComponent(task.case_id)}`,
        label: `仍在校核 ${formatCellNumber(task.value)}${task.unit}`,
        cls: 'rt-warn',
        testid: `reconcile-task-link-${row.id}`,
      }
    }
  }
  return null
}

async function loadReconcile() {
  if (!hasReconcile.value) return
  try {
    const [caseList, taskList] = await Promise.all([
      reconcileApi.listCases(),
      reconcileApi.listTasks(),
    ])
    reconcileCases.value = caseList
    reconcileTasks.value = taskList
  } catch {
    // 核对视图不可用时不影响通用工作台本身。
    reconcileCases.value = []
    reconcileTasks.value = []
  }
}
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
    await loadReconcile()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(() => {
  void reload()
  void loadReconcile()
})
</script>

<style scoped>
.reconcile-cell { min-width: 12em; }
.reconcile-link { text-decoration: none; display: inline-block; }
.reconcile-tag { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; white-space: nowrap; }
.reconcile-tag.rt-ok { background: #e6f4ea; color: #137333; }
.reconcile-tag.rt-warn { background: #fef7e0; color: #b06000; }
.reconcile-tag.rt-lock { background: #e8f0fe; color: #1967d2; }
.reconcile-none { color: #94a3b8; }
</style>
