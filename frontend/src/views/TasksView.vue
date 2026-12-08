<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  cancelInferenceTask,
  deleteInferenceTask,
  fetchTasksPage,
} from '@/api/tasks'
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
    <!-- 固定 60px 筛选顶栏 -->
    <header class="tasks-topbar">
      <div class="topbar-left">
        <h1 class="page-title">任务队列与历史审计账本</h1>
        <span class="db-pill">PostgreSQL 持久化 · 共 {{ total }} 条</span>
      </div>

      <div class="filter-bar">
        <select v-model="filterModel" class="m3-select filter-sel" @change="applyFilter">
          <option value="">全部模型 (6)</option>
          <option v-for="id in MODEL_ORDER" :key="id" :value="id">
            {{ MODEL_SPECS[id].shortName }}
          </option>
        </select>

        <select v-model="filterStatus" class="m3-select filter-sel" @change="applyFilter">
          <option value="">全部状态</option>
          <option value="running">运行中</option>
          <option value="queued">排队中</option>
          <option value="succeeded">已完成</option>
          <option value="failed">执行失败</option>
          <option value="cancelled">已取消</option>
        </select>

        <select v-model="filterMode" class="m3-select filter-sel" @change="applyFilter">
          <option value="">全部模式</option>
          <option value="async">异步队列 (async)</option>
          <option value="sync">同步调用 (sync)</option>
        </select>

        <button type="button" class="btn-pill" :disabled="loading" @click="loadPage(false)">
          {{ loading ? '刷新中...' : '刷新列表' }}
        </button>
      </div>
    </header>

    <!-- 独立内滚表格主体 -->
    <div class="table-viewport">
      <table class="tasks-table" data-testid="tasks-table">
        <thead>
          <tr>
            <th>任务 ID</th>
            <th>所属模型</th>
            <th>模式</th>
            <th>状态</th>
            <th>核心参数摘要</th>
            <th>产物持久化状态</th>
            <th>耗时</th>
            <th>创建时间</th>
            <th class="col-actions">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!tasks.length && !loading">
            <td colspan="9" class="empty-cell">
              暂无符合筛选条件的推理任务记录。发起任意同步或异步模型推理后将自动持久化至此。
            </td>
          </tr>

          <tr v-for="t in tasks" :key="t.task_id">
            <td>
              <code class="tid-chip">{{ t.task_id.slice(0, 10) }}</code>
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
              <span class="mode-tag">{{ t.mode === 'sync' ? '同步' : '异步' }}</span>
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
              <span v-if="!t.has_ephemeral_media" class="media-tag ok">结构化入库</span>
              <span v-else-if="t.media_available" class="media-tag ready">临时媒体可下载</span>
              <span v-else class="media-tag expired">会话已释放</span>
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

    <!-- 底部固定 48px 标准分页栏（纯中文胶囊，零箭头按钮） -->
    <footer class="pagination-bar" data-testid="tasks-pagination">
      <div class="page-info">
        共 <strong>{{ total }}</strong> 条持久化任务 · 第 <strong>{{ page }}</strong> / {{ totalPages }} 页
      </div>

      <div class="page-controls">
        <select
          v-model.number="pageSize"
          class="m3-select size-sel"
          @change="applyFilter"
        >
          <option :value="20">每页 20 条</option>
          <option :value="50">每页 50 条</option>
          <option :value="100">每页 100 条</option>
        </select>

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
</template>

<style scoped>
.tasks-page {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  overflow: hidden;
}

.tasks-topbar {
  height: var(--header-height);
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 20px;
  background: var(--bg-surface);
  border-bottom: 1px solid var(--border-light);
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.page-title {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  white-space: nowrap;
}

.db-pill {
  padding: 2px 10px;
  border-radius: var(--radius-pill);
  background: var(--ok-bg);
  color: var(--ok);
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
}

.filter-bar {
  display: flex;
  align-items: center;
  gap: 8px;
}

.filter-sel {
  width: auto;
  min-width: 132px;
  height: 34px;
  padding: 0 10px;
}

.table-viewport {
  flex: 1;
  min-height: 0;
  overflow: auto;
  overscroll-behavior: contain;
  margin: 14px 20px;
  background: var(--bg-surface);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-card);
}

.tasks-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}

.tasks-table th {
  position: sticky;
  top: 0;
  z-index: 2;
  background: var(--bg-subtle);
  border-bottom: 1px solid var(--border-light);
  padding: 11px 12px;
  text-align: left;
  font-weight: 700;
  color: var(--text-secondary);
  white-space: nowrap;
}

.tasks-table td {
  padding: 10px 12px;
  border-bottom: 1px solid #eef2f8;
  vertical-align: middle;
}

.tasks-table tbody tr:hover {
  background: #f8fbff;
}

.tid-chip {
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--bg-tint);
  font-family: var(--font-mono);
  font-size: 11.5px;
}

.model-cell {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-weight: 600;
  white-space: nowrap;
}

.mini-logo {
  width: 18px;
  height: 18px;
  object-fit: contain;
}

.mode-tag {
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  font-size: 11px;
  font-weight: 600;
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
  padding: 2px 8px;
  border-radius: var(--radius-pill);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.media-tag.ok {
  background: var(--bg-tint);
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
  font-family: var(--font-mono);
  font-size: 11.5px;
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
  height: 26px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  font-size: 11.5px;
  font-weight: 600;
  border: 1px solid var(--border-light);
  background: var(--bg-surface);
}

.row-btn.primary {
  color: var(--primary);
  border-color: #bdd4fb;
  background: var(--primary-soft-bg);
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
  padding: 48px 20px !important;
  text-align: center;
  color: var(--text-muted);
}

.pagination-bar {
  height: 52px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 20px;
  background: var(--bg-surface);
  border-top: 1px solid var(--border-light);
}

.page-info {
  font-size: 12.5px;
  color: var(--text-secondary);
}

.page-controls {
  display: flex;
  align-items: center;
  gap: 6px;
}

.size-sel {
  width: auto;
  height: 32px;
  padding: 0 8px;
}
</style>
