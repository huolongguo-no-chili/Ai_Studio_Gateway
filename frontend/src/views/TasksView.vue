<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  cancelInferenceTask,
  deleteInferenceTask,
  fetchTasksPage,
} from '@/api/tasks'
import M3Select from '@/components/common/M3Select.vue'
import { MODEL_ORDER, MODEL_SPECS } from '@/specs/models'
import { useConnectionStore } from '@/stores/connection'
import { useWorkspaceStore } from '@/stores/workspace'
import type { ModelId, TaskMode, TaskRecord, TaskStatus } from '@/types/gateway'

const conn = useConnectionStore()
const ws = useWorkspaceStore()

const filterModel = ref<ModelId | ''>('')
const filterStatus = ref<TaskStatus | ''>('')
const filterMode = ref<TaskMode | ''>('')
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const tasks = ref<TaskRecord[]>([])
const loading = ref(false)
let timer: number | null = null
let requestVersion = 0
let fetching = false

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))

const modelFilterOptions: Array<{ value: ModelId | ''; label: string }> = [
  { value: '', label: '全部模型' },
  ...MODEL_ORDER.map((id) => ({ value: id, label: MODEL_SPECS[id].shortName })),
]
const modeFilterOptions: Array<{ value: TaskMode | ''; label: string }> = [
  { value: '', label: '全部模式' },
  { value: 'async', label: '异步' },
  { value: 'sync', label: '同步' },
]
const pageSizeOptions = [
  { value: 20, label: '每页 20 条' },
  { value: 50, label: '每页 50 条' },
  { value: 100, label: '每页 100 条' },
]

async function loadPage(silent = false): Promise<void> {
  const version = ++requestVersion
  fetching = true
  if (!silent) loading.value = true
  try {
    const resp = await fetchTasksPage({
      model: filterModel.value,
      status: filterStatus.value,
      mode: filterMode.value,
      page: page.value,
      page_size: pageSize.value,
    })
    if (version !== requestVersion) return
    tasks.value = resp.tasks
    total.value = resp.total
  } catch (err) {
    if (!silent && version === requestVersion) {
      conn.notify(err instanceof Error ? err.message : '读取任务列表失败', 'err')
    }
  } finally {
    if (version === requestVersion) {
      fetching = false
      loading.value = false
    }
  }
}

function applyFilter(): void {
  page.value = 1
  void loadPage(false)
}

function goPage(nextPage: number): void {
  const clamped = Math.max(1, Math.min(totalPages.value, nextPage))
  if (clamped === page.value) return
  page.value = clamped
  void loadPage(false)
}

async function handleStop(tid: string): Promise<void> {
  try {
    await cancelInferenceTask(tid)
    conn.notify('已发送停止任务请求', 'warn')
    await loadPage(true)
  } catch (err) {
    conn.notify(err instanceof Error ? err.message : '停止任务失败', 'err')
  }
}

async function handleDelete(t: TaskRecord): Promise<void> {
  try {
    await deleteInferenceTask(t.task_id, true)
    ws.clearDeletedTaskReference(t.task_id)
    conn.notify('已从数据库删除该任务记录', 'ok')
    if (tasks.value.length === 1 && page.value > 1) {
      page.value -= 1
    }
    await loadPage(true)
  } catch (err) {
    conn.notify(err instanceof Error ? err.message : '删除任务失败', 'err')
  }
}

function summarizeTask(t: TaskRecord): string {
  const s = t.params_summary || {}
  const parts: string[] = []
  for (const [k, v] of Object.entries(s)) {
    if (v === undefined || v === null || v === '') continue
    parts.push(`${k}: ${String(v).slice(0, 38)}`)
    if (parts.length >= 3) break
  }
  return parts.join(' · ') || t.endpoint || '-'
}

function formatTime(ts: number): string {
  return new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false })
}

const statusLabels: Record<string, string> = {
  queued: '排队中',
  running: '运行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

onMounted(() => {
  void loadPage(false)
  timer = window.setInterval(() => {
    if (!fetching && tasks.value.some((t) => t.status === 'queued' || t.status === 'running')) {
      void loadPage(true)
    }
  }, 2000)
})

onBeforeUnmount(() => {
  if (timer !== null) window.clearInterval(timer)
})
</script>

<template>
  <div class="tasks-page">
    <div class="tasks-inner">
      <!-- 简洁宽敞 Gemini 风格页头（无重复统计与长副文） -->
      <header class="tasks-head">
        <h1 class="gemini-title">任务队列</h1>

        <div class="filter-bar">
          <div class="status-seg">
            <button
              v-for="[val, lbl] in [
                ['', '全部'],
                ['running', '运行中'],
                ['queued', '排队中'],
                ['succeeded', '已完成'],
                ['failed', '失败'],
              ] as Array<[TaskStatus | '', string]>"
              :key="val"
              type="button"
              class="seg-btn"
              :class="{ active: filterStatus === val }"
              @click="filterStatus = val; applyFilter()"
            >
              {{ lbl }}
            </button>
          </div>

          <M3Select
            v-model="filterModel"
            :options="modelFilterOptions"
            size="sm"
            aria-label="按模型筛选"
            class="filter-sel"
            @change="applyFilter"
          />

          <M3Select
            v-model="filterMode"
            :options="modeFilterOptions"
            size="sm"
            aria-label="按模式筛选"
            class="filter-sel mode-sel"
            @change="applyFilter"
          />

          <button type="button" class="btn-pill soft" :disabled="loading" @click="loadPage(false)">
            {{ loading ? '刷新中...' : '刷新列表' }}
          </button>
        </div>
      </header>

      <!-- 独立内滚表格卡片主体 -->
      <div class="table-viewport">
        <table class="tasks-table" data-testid="tasks-table">
          <thead>
            <tr>
              <th>任务 ID</th>
              <th>模型</th>
              <th>模式</th>
              <th>状态</th>
              <th>参数摘要</th>
              <th>产物</th>
              <th>耗时</th>
              <th>创建时间</th>
              <th class="col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!tasks.length && !loading">
              <td colspan="9" class="empty-cell">
                暂无推理任务记录
              </td>
            </tr>

            <tr v-for="t in tasks" :key="t.task_id">
              <td>
                <button
                  type="button"
                  class="tid-link"
                  @click="ws.openTaskDetail(t.task_id)"
                >
                  {{ t.task_id.slice(0, 10) }}
                </button>
              </td>
              <td>
                <div class="model-cell">
                  <img
                    v-if="MODEL_SPECS[t.model]"
                    :src="MODEL_SPECS[t.model].logo"
                    :alt="t.model"
                    class="mini-logo"
                  />
                  <span>{{ MODEL_SPECS[t.model]?.shortName || t.model }}</span>
                </div>
              </td>
              <td>
                <span class="mode-tag" :class="{ sync: t.mode === 'sync' }">
                  {{ t.mode === 'sync' ? '同步' : '异步' }}
                </span>
              </td>
              <td>
                <span class="status-badge" :class="t.status">
                  {{ statusLabels[t.status] || t.status }}
                  <template v-if="t.status === 'running' && typeof t.progress?.progress_pct === 'number'">
                    {{ Math.round(t.progress.progress_pct) }}%
                  </template>
                </span>
              </td>
              <td class="summary-cell" :title="summarizeTask(t)">
                {{ summarizeTask(t) }}
              </td>
              <td>
                <span v-if="!t.has_ephemeral_media" class="media-tag ok">已归档</span>
                <span v-else-if="t.media_available" class="media-tag ready">可下载</span>
                <span v-else class="media-tag expired">已释放</span>
              </td>
              <td class="mono-cell">{{ t.elapsed_sec !== null && t.elapsed_sec !== undefined ? `${t.elapsed_sec}s` : '-' }}</td>
              <td class="mono-cell">{{ formatTime(t.created_at) }}</td>
              <td class="col-actions">
                <div class="row-btns">
                  <button
                    type="button"
                    class="row-btn primary"
                    data-testid="open-task-detail-btn"
                    @click="ws.openTaskDetail(t.task_id)"
                  >
                    详情
                  </button>
                  <button
                    v-if="t.status === 'queued' || t.status === 'running'"
                    type="button"
                    class="row-btn warn"
                    @click="handleStop(t.task_id)"
                  >
                    停止
                  </button>
                  <button
                    v-else
                    type="button"
                    class="row-btn danger"
                    @click="handleDelete(t)"
                  >
                    删除
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 底部标准分页栏（纯中文胶囊，零箭头按钮） -->
      <footer class="pagination-bar" data-testid="tasks-pagination">
        <div class="page-info">
          共 <strong>{{ total }}</strong> 条持久化任务 · 第 <strong>{{ page }}</strong> / {{ totalPages }} 页
        </div>

        <div class="page-controls">
          <M3Select
            v-model="pageSize"
            :options="pageSizeOptions"
            size="sm"
            aria-label="每页条数"
            class="size-sel"
            @change="applyFilter"
          />

          <button
            type="button"
            class="btn-pill"
            :disabled="page <= 1"
            @click="goPage(1)"
          >
            首页
          </button>
          <button
            type="button"
            class="btn-pill"
            :disabled="page <= 1"
            @click="goPage(page - 1)"
          >
            上一页
          </button>
          <button
            type="button"
            class="btn-pill"
            :disabled="page >= totalPages"
            @click="goPage(page + 1)"
          >
            下一页
          </button>
          <button
            type="button"
            class="btn-pill"
            :disabled="page >= totalPages"
            @click="goPage(totalPages)"
          >
            末页
          </button>
        </div>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.tasks-page {
  height: 100%;
  min-height: 0;
  overflow: hidden;
  background: var(--bg-page);
  padding: 26px 36px 20px;
}

.tasks-inner {
  max-width: 1120px;
  height: 100%;
  min-height: 0;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.tasks-head {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.filter-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.status-seg {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  max-width: 100%;
  overflow-x: auto;
  scrollbar-width: none;
  border-radius: var(--radius-pill);
  background: var(--bg-panel);
}

.seg-btn {
  flex-shrink: 0;
  white-space: nowrap;
  height: 28px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-secondary);
  transition: background-color 0.14s ease, color 0.14s ease, box-shadow 0.14s ease;
}

.seg-btn:hover:not(.active) {
  color: var(--text-main);
}

.seg-btn.active {
  background: var(--bg-page);
  color: var(--primary);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08);
}

.filter-sel {
  width: 128px;
}

.mode-sel {
  width: 108px;
}

.table-viewport {
  flex: 0 1 auto;
  min-height: 0;
  overflow: auto;
  overscroll-behavior: contain;
  background: var(--bg-page);
  border: 1px solid var(--border-soft);
  border-radius: var(--radius-lg);
}

.tasks-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.tasks-table th {
  position: sticky;
  top: 0;
  z-index: 2;
  background: var(--bg-subtle);
  border-bottom: 1px solid var(--border-soft);
  padding: 12px 14px;
  text-align: left;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-muted);
  white-space: nowrap;
}

.tasks-table td {
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-soft);
  vertical-align: middle;
}

.tasks-table tbody tr:last-child td {
  border-bottom: none;
}

.tasks-table tbody tr:hover {
  background: var(--bg-subtle);
}

.tid-link {
  padding: 3px 7px;
  margin-left: -7px;
  border-radius: 7px;
  color: var(--primary);
  font-family: var(--font-mono);
  font-size: 12.5px;
  font-weight: 500;
  transition: background-color 0.14s ease;
}

.tid-link:hover {
  background: var(--primary-soft-bg);
}

.model-cell {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-weight: 500;
  white-space: nowrap;
}

.mini-logo {
  width: 20px;
  height: 20px;
  object-fit: contain;
}

.mode-tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  background: var(--bg-panel);
  color: var(--text-muted);
  font-size: 11.5px;
  font-weight: 500;
}

.mode-tag.sync {
  background: var(--primary-soft-bg);
  color: var(--primary);
}

.summary-cell {
  max-width: 260px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-secondary);
}

.media-tag {
  display: inline-block;
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  font-size: 11.5px;
  font-weight: 500;
  white-space: nowrap;
}

.media-tag.ok {
  background: var(--bg-panel);
  color: var(--text-secondary);
}

.media-tag.ready {
  background: var(--ok-bg);
  color: var(--ok);
}

.media-tag.expired {
  background: var(--warn-bg);
  color: var(--warn);
}

.mono-cell {
  font-family: var(--font-sans);
  font-variant-numeric: tabular-nums;
  font-size: 12.5px;
  color: var(--text-muted);
  white-space: nowrap;
}

.col-actions {
  text-align: right;
  white-space: nowrap;
}

.row-btns {
  display: inline-flex;
  gap: 6px;
}

.row-btn {
  height: 28px;
  padding: 0 11px;
  border-radius: var(--radius-pill);
  font-size: 12px;
  font-weight: 500;
  border: 1px solid var(--border-strong);
  background: var(--bg-page);
  color: var(--text-secondary);
  transition: background-color 0.14s ease, border-color 0.14s ease, color 0.14s ease;
}

.row-btn.primary {
  color: var(--primary);
  border-color: #bdd6fb;
  background: var(--primary-soft-bg);
}

.row-btn.primary:hover {
  background: var(--primary-soft);
}

.row-btn.warn {
  color: var(--warn);
  border-color: var(--warn-border);
  background: var(--warn-bg);
}

.row-btn.danger {
  color: var(--danger);
  border-color: var(--danger-border);
}

.row-btn.danger:hover {
  background: var(--danger-bg);
}

.empty-cell {
  padding: 64px 20px !important;
  text-align: center;
  font-size: 14px;
  color: var(--text-muted);
}

.pagination-bar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding-top: 2px;
}

.page-info {
  font-size: 13px;
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
}

.page-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.size-sel {
  width: 124px;
}

@media (max-width: 760px) {
  .tasks-page {
    padding: 18px 16px 14px;
  }
}
</style>
