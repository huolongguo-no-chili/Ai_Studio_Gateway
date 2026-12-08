<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import ResourceCapsuleGroup from '@/components/common/ResourceCapsuleGroup.vue'
import { MODEL_ORDER, MODEL_SPECS } from '@/specs/models'
import { useConnectionStore } from '@/stores/connection'
import { useResourcesStore } from '@/stores/resources'
import type { ModelId } from '@/types/gateway'

const router = useRouter()
const conn = useConnectionStore()
const resStore = useResourcesStore()

const health = computed(() => resStore.health)

const cards = computed(() =>
  MODEL_ORDER.map((id) => ({
    spec: MODEL_SPECS[id],
    status: resStore.getModelStatus(id),
  })),
)

function residencyBadge(id: ModelId): { label: string; cls: string } {
  const st = resStore.getModelStatus(id)
  if (st?.in_vram) {
    const managed = st.device_detail.includes('managed') || st.device_detail.includes('offload')
    return { label: managed ? '显存受管就绪' : 'GPU 显存驻留', cls: 'succeeded' }
  }
  if (st?.in_ram) {
    return { label: '系统内存常驻', cls: 'running' }
  }
  if (st?.local_disk_ready) {
    return { label: '本地 SSD 已落盘', cls: 'ok' }
  }
  return { label: '待拉取磁盘', cls: 'muted' }
}
</script>

<template>
  <div class="overview-page">
    <!-- 顶栏固定 60px：硬件概览与全局操作（原位状态，绝不挤压卡片） -->
    <header class="ov-topbar">
      <div class="ov-title-group">
        <h1 class="ov-title">AI Studio Gateway · 多模型调度总览</h1>
        <span v-if="health" class="gpu-pill">
          {{ health.gpu_name || 'CPU 模式' }}
        </span>
      </div>

      <div class="ov-actions">
        <button
          type="button"
          class="btn-pill"
          :disabled="resStore.scanningDrive"
          data-testid="rescan-drive-btn"
          @click="resStore.scanDrive()"
        >
          {{ resStore.scanningDrive ? '扫描云盘中...' : '重新扫描云盘' }}
        </button>

        <button
          type="button"
          class="btn-pill"
          :disabled="!health?.vram_models?.length || resStore.isAnyResourceOpRunning()"
          @click="resStore.unloadVram(null, true)"
        >
          显存全退回内存
        </button>

        <button
          type="button"
          class="btn-pill danger-outline"
          :disabled="!health?.ram_models?.length || resStore.isAnyResourceOpRunning()"
          @click="resStore.unloadRam(null)"
        >
          释放全部内存
        </button>
      </div>
    </header>

    <!-- 独立内滚主体 -->
    <div class="ov-scroll">
      <!-- 未连接提示条 -->
      <div v-if="conn.authError" class="conn-alert">
        <span>当前网关已启用 API Key 鉴权，请配置凭证后开始调度。</span>
        <button type="button" class="btn-pill primary" @click="conn.showAuthModal = true">
          填写 API Key
        </button>
      </div>

      <!-- 实时硬件三联仪表板 -->
      <section class="telemetry-grid">
        <div class="tele-card">
          <div class="tele-head">
            <span>GPU 显存 (VRAM)</span>
            <strong>
              {{ (health?.vram_used_gb ?? 0).toFixed(1) }} / {{ (health?.vram_total_gb ?? 0).toFixed(1) }} GB
            </strong>
          </div>
          <div class="meter-track">
            <div
              class="meter-fill vram"
              :style="{ width: `${Math.min(100, health?.vram_utilization_pct ?? 0)}%` }"
            ></div>
          </div>
          <div class="tele-foot">
            <span>驻留模型：{{ health?.vram_models?.length ? health.vram_models.join(', ') : '无' }}</span>
            <span>算力 {{ Math.round(health?.gpu_utilization_pct ?? 0) }}%</span>
          </div>
        </div>

        <div class="tele-card">
          <div class="tele-head">
            <span>系统内存 (CPU RAM)</span>
            <strong>
              {{ (health?.ram_used_gb ?? 0).toFixed(1) }} / {{ (health?.ram_total_gb ?? 0).toFixed(1) }} GB
            </strong>
          </div>
          <div class="meter-track">
            <div
              class="meter-fill ram"
              :style="{ width: `${Math.min(100, health?.ram_utilization_pct ?? 0)}%` }"
            ></div>
          </div>
          <div class="tele-foot">
            <span>常驻模型：{{ health?.ram_models?.length ? health.ram_models.join(', ') : '无' }}</span>
            <span>占比 {{ Math.round(health?.ram_utilization_pct ?? 0) }}%</span>
          </div>
        </div>

        <div class="tele-card">
          <div class="tele-head">
            <span>本地高速 SSD 与任务队列</span>
            <strong>
              可用 {{ (health?.disk_free_gb ?? 0).toFixed(1) }} GB
            </strong>
          </div>
          <div class="meter-track">
            <div
              class="meter-fill disk"
              :style="{ width: `${Math.min(100, health?.disk_utilization_pct ?? 0)}%` }"
            ></div>
          </div>
          <div class="tele-foot">
            <span>PostgreSQL 累计任务：{{ health?.total_tasks ?? 0 }} 条</span>
            <span>运行中 {{ health?.running_tasks ?? 0 }} · 排队 {{ health?.queue_length ?? 0 }}</span>
          </div>
        </div>
      </section>

      <!-- 六模型严格等高零位移卡片矩阵 -->
      <section class="models-grid" data-testid="overview-models-grid">
        <article
          v-for="{ spec, status } in cards"
          :key="spec.id"
          class="model-card"
          :data-model-id="spec.id"
        >
          <div class="card-top">
            <div class="card-brand">
              <img :src="spec.logo" :alt="spec.shortName" class="card-logo" />
              <div class="card-titles">
                <div class="card-name-line">
                  <h2 class="card-name">{{ spec.shortName }}</h2>
                  <span class="card-tag">{{ spec.tag }}</span>
                </div>
                <div class="card-vendor">{{ spec.vendor }} · {{ spec.repo }}</div>
              </div>
            </div>
            <span class="status-badge" :class="residencyBadge(spec.id).cls">
              {{ residencyBadge(spec.id).label }}
            </span>
          </div>

          <p class="card-summary">{{ spec.summary }}</p>

          <div class="card-hints">
            <span class="hint-chip">显存参考 ~{{ status?.vram_hint_gb ?? '-' }} GB</span>
            <span class="hint-chip">内存参考 ~{{ status?.ram_hint_gb ?? '-' }} GB</span>
            <span class="hint-chip">
              {{
                !status?.drive_checked
                  ? '云盘待校验'
                  : status.drive_ready
                    ? '云盘源完整'
                    : '云盘缺权重'
              }}
            </span>
          </div>

          <!-- 零偏移固定三槽资源控制胶囊组 -->
          <div class="card-controls">
            <ResourceCapsuleGroup :model-id="spec.id" />
          </div>

          <div class="card-footer">
            <code class="card-endpoint">{{ spec.endpoint }}</code>
            <button
              type="button"
              class="btn-pill soft"
              @click="router.push(`/models/${spec.id}`)"
            >
              进入工作台
            </button>
          </div>
        </article>
      </section>
    </div>
  </div>
</template>

<style scoped>
.overview-page {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  overflow: hidden;
}

.ov-topbar {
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

.ov-title-group {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.ov-title {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  white-space: nowrap;
}

.gpu-pill {
  padding: 2px 10px;
  border-radius: var(--radius-pill);
  background: var(--primary-soft-bg);
  color: var(--primary);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.ov-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.ov-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 18px 20px 28px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.conn-alert {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border-radius: var(--radius-md);
  background: var(--warn-bg);
  border: 1px solid var(--warn-border);
  color: var(--warn);
  font-weight: 600;
}

.telemetry-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

@media (max-width: 980px) {
  .telemetry-grid {
    grid-template-columns: 1fr;
  }
}

.tele-card {
  background: var(--bg-surface);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
  padding: 14px 16px;
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tele-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  color: var(--text-secondary);
}

.meter-track {
  height: 7px;
  border-radius: 999px;
  background: var(--bg-tint);
  overflow: hidden;
}

.meter-fill {
  height: 100%;
  border-radius: 999px;
  transition: width 0.25s ease;
}

.meter-fill.vram {
  background: var(--primary);
}

.meter-fill.ram {
  background: #00897b;
}

.meter-fill.disk {
  background: #5e35b1;
}

.tele-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11.5px;
  color: var(--text-muted);
}

.tele-foot span:first-child {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 严格固定几何模型卡片：等高、禁止内部变形 */
.models-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(348px, 100%), 1fr));
  gap: 14px;
}

.model-card {
  height: 232px;
  background: var(--bg-surface);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
  padding: 15px 16px;
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  overflow: hidden;
}

.card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.card-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.card-logo {
  width: 32px;
  height: 32px;
  object-fit: contain;
  flex-shrink: 0;
}

.card-titles {
  min-width: 0;
}

.card-name-line {
  display: flex;
  align-items: center;
  gap: 6px;
}

.card-name {
  margin: 0;
  font-size: 14.5px;
  font-weight: 700;
  white-space: nowrap;
}

.card-tag {
  padding: 1px 7px;
  border-radius: var(--radius-pill);
  background: var(--bg-tint);
  color: var(--text-secondary);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.card-vendor {
  font-size: 11.5px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.card-summary {
  margin: 0;
  font-size: 12.5px;
  color: var(--text-secondary);
  line-height: 1.45;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  height: 36px;
}

.card-hints {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow: hidden;
}

.hint-chip {
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
}

.card-controls {
  overflow-x: auto;
  scrollbar-width: none;
  height: 30px;
  flex-shrink: 0;
}

.card-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 4px;
}

.card-endpoint {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
