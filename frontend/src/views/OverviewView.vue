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

const residentHeadline = computed(() => {
  const vram = health.value?.vram_models || []
  if (!vram.length) return '空闲'
  return vram.map((id) => MODEL_SPECS[id]?.shortName || id).join(' · ')
})

function cardBadge(id: ModelId): { label: string; cls: string } {
  const st = resStore.getModelStatus(id)
  if (st?.in_vram) {
    const managed = st.device_detail.includes('managed') || st.device_detail.includes('offload')
    return { label: managed ? '受管显存' : '显存就绪', cls: 'succeeded' }
  }
  if (st?.in_ram) {
    return { label: '内存常驻', cls: 'running' }
  }
  return { label: MODEL_SPECS[id].tag, cls: 'muted' }
}

function sourceNote(id: ModelId): { text: string; cls: string } | null {
  const st = resStore.getModelStatus(id)
  if (st?.local_disk_ready && (st.local_cached_gb ?? 0) > 0) {
    return { text: `${(st.local_cached_gb ?? 0).toFixed(1)} GB`, cls: 'ready' }
  }
  if (st?.drive_checked && !st.drive_ready) {
    return { text: '云盘未挂载', cls: 'unready' }
  }
  return null
}
</script>

<template>
  <div class="overview-page">
    <div class="ov-scroll">
      <div class="centered-wrap">
        <!-- Gemini 欢迎渐变标题区 -->
        <header class="hero-head">
          <div class="hero-copy">
            <h1 class="gemini-title">AI Studio 模型网关</h1>
            <p class="hero-sub">
              云盘 → 本地磁盘 → 系统内存 → GPU 显存，四级手动调度，支持多模型共存
            </p>
          </div>
          <div class="hero-actions">
            <button
              type="button"
              class="btn-pill soft"
              :disabled="resStore.scanningDrive"
              data-testid="rescan-drive-btn"
              @click="resStore.scanDrive()"
            >
              {{ resStore.scanningDrive ? '扫描中...' : '刷新状态' }}
            </button>
            <button
              type="button"
              class="btn-pill"
              :disabled="!health?.vram_models?.length || resStore.isAnyResourceOpRunning()"
              title="将全部显存模型退回系统内存保留，立刻腾空 GPU 显存"
              @click="resStore.unloadVram(null, true)"
            >
              显存退回内存
            </button>
            <button
              type="button"
              class="btn-pill"
              :disabled="!health?.ram_models?.length || resStore.isAnyResourceOpRunning()"
              title="彻底卸载全部常驻系统内存并归还操作系统"
              @click="resStore.unloadRam(null)"
            >
              清空内存
            </button>
          </div>
        </header>

        <!-- 未鉴权温和提示条 -->
        <div v-if="conn.authError" class="conn-alert">
          <span>当前网关已启用鉴权，请配置 API Key 后继续操作。</span>
          <button type="button" class="btn-pill primary" @click="conn.showAuthModal = true">
            配置 API Key
          </button>
        </div>

        <!-- 4 格雾蓝灰 #f0f4f9 大圆角无边框统计指标卡 -->
        <section class="stats-grid">
          <div class="stat-card">
            <div class="stat-label">GPU 显存 (VRAM)</div>
            <div class="stat-value">
              {{ (health?.vram_used_gb ?? 0).toFixed(1) }} / {{ (health?.vram_total_gb ?? 0).toFixed(1) }} GB
            </div>
            <div class="stat-bar">
              <div
                class="stat-bar-fill"
                :style="{ width: `${Math.min(100, health?.vram_utilization_pct ?? 0)}%` }"
              ></div>
            </div>
            <div class="stat-sub">
              {{ health?.gpu_name || '等待探测显卡' }} · 算力 {{ Math.round(health?.gpu_utilization_pct ?? 0) }}%
            </div>
          </div>

          <div class="stat-card">
            <div class="stat-label">系统内存 (RAM)</div>
            <div class="stat-value">
              {{ (health?.ram_used_gb ?? 0).toFixed(1) }} / {{ (health?.ram_total_gb ?? 0).toFixed(1) }} GB
            </div>
            <div class="stat-bar">
              <div
                class="stat-bar-fill ram"
                :style="{ width: `${Math.min(100, health?.ram_utilization_pct ?? 0)}%` }"
              ></div>
            </div>
            <div class="stat-sub">
              常驻 {{ health?.ram_models?.length ?? 0 }} 个模型 · 已用 {{ Math.round(health?.ram_utilization_pct ?? 0) }}%
            </div>
          </div>

          <div class="stat-card">
            <div class="stat-label">当前显存驻留</div>
            <div class="stat-value" :title="residentHeadline">{{ residentHeadline }}</div>
            <div class="stat-sub">
              本地盘可用 {{ (health?.disk_free_gb ?? 0).toFixed(1) }} GB
            </div>
          </div>

          <div class="stat-card">
            <div class="stat-label">任务队列</div>
            <div class="stat-value">{{ health?.total_tasks ?? 0 }}</div>
            <div class="stat-sub">
              排队 {{ health?.queue_length ?? 0 }} · 运行 {{ health?.running_tasks ?? 0 }}
            </div>
          </div>
        </section>

        <!-- 六模型居中 3 列大圆角呼吸感卡片矩阵（严格等高 + 固定三槽原位胶囊，0px 变形） -->
        <section class="models-grid" data-testid="overview-models-grid">
          <article
            v-for="{ spec, status } in cards"
            :key="spec.id"
            class="model-card"
            :data-model-id="spec.id"
          >
            <div class="card-top" role="button" tabindex="0" @click="router.push(`/models/${spec.id}`)">
              <div class="card-brand">
                <span class="logo-avatar">
                  <img :src="spec.logo" :alt="spec.shortName" class="card-logo" />
                </span>
                <div class="card-titles">
                  <h2 class="card-name">{{ spec.shortName }}</h2>
                  <div class="card-vendor">{{ spec.vendor }}</div>
                </div>
              </div>
              <span class="status-badge" :class="cardBadge(spec.id).cls">
                {{ cardBadge(spec.id).label }}
              </span>
            </div>

            <p class="card-summary">{{ spec.summary }}</p>

            <div class="card-foot">
              <div class="card-meta-row">
                <span class="meta-spec">
                  显存 ~{{ status?.vram_hint_gb ?? '-' }}G · 内存 ~{{ status?.ram_hint_gb ?? '-' }}G
                  <template v-if="sourceNote(spec.id)">
                    · <span :class="sourceNote(spec.id)?.cls">{{ sourceNote(spec.id)?.text }}</span>
                  </template>
                </span>
                <button
                  type="button"
                  class="card-open-link"
                  @click="router.push(`/models/${spec.id}`)"
                >
                  打开工作台
                </button>
              </div>

              <!-- 零偏移固定三槽资源控制胶囊组 -->
              <div class="card-controls">
                <ResourceCapsuleGroup :model-id="spec.id" />
              </div>
            </div>
          </article>
        </section>
      </div>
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
  background: var(--bg-page);
}

.ov-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 32px 40px 44px;
}

.centered-wrap {
  max-width: 1120px;
  margin: 0 auto;
}

.hero-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 26px;
}

.hero-copy {
  min-width: 0;
}

.hero-sub {
  font-size: 14.5px;
  color: var(--text-muted);
  margin: 6px 0 0;
}

.hero-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.conn-alert {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 13px 18px;
  margin-bottom: 20px;
  border-radius: var(--radius-md);
  background: var(--warn-bg);
  border: 1px solid var(--warn-border);
  color: var(--warn);
  font-size: 13.5px;
  font-weight: 500;
}

/* 老版 4 格雾蓝灰大圆角统计卡 */
.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 28px;
}

.stat-card {
  background: var(--bg-panel);
  border-radius: var(--radius-lg);
  padding: 18px 20px;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.stat-label {
  font-size: 12.5px;
  color: var(--text-muted);
  margin-bottom: 6px;
}

.stat-value {
  font-size: 20px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--text-main);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.stat-bar {
  width: 100%;
  height: 5px;
  border-radius: var(--radius-pill);
  background: #d2dce8;
  overflow: hidden;
  margin-top: 10px;
}

.stat-bar-fill {
  height: 100%;
  background: var(--primary);
  border-radius: var(--radius-pill);
  transition: width 0.25s ease;
}

.stat-bar-fill.ram {
  background: #5c7cfa;
}

.stat-sub {
  margin-top: auto;
  padding-top: 7px;
  font-size: 12.5px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 3 列等高呼吸感纯白卡片网格（严格固定几何，0px 变形） */
.models-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}

.model-card {
  height: 236px;
  background: var(--bg-page);
  border: 1px solid var(--border-soft);
  border-radius: var(--radius-lg);
  padding: 22px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 12px;
  box-shadow: var(--shadow-card);
  transition: border-color 0.18s ease, box-shadow 0.18s ease, transform 0.18s ease;
  overflow: hidden;
}

.model-card:hover {
  border-color: #c2d7f8;
  box-shadow: 0 8px 24px rgba(26, 115, 232, 0.08);
  transform: translateY(-2px);
}

.card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  cursor: pointer;
}

.card-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.logo-avatar {
  width: 44px;
  height: 44px;
  border-radius: 13px;
  background: var(--bg-panel);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.card-logo {
  width: 24px;
  height: 24px;
  object-fit: contain;
  display: block;
}

.card-titles {
  min-width: 0;
}

.card-name {
  margin: 0;
  font-size: 16px;
  font-weight: 500;
  color: var(--text-main);
  line-height: 1.3;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.card-vendor {
  font-size: 12.5px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.card-summary {
  margin: 0;
  font-size: 13.5px;
  color: var(--text-secondary);
  line-height: 1.55;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  height: 42px;
}

.card-foot {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-top: 12px;
  border-top: 1px solid var(--border-soft);
}

.card-meta-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--text-muted);
}

.meta-spec {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.meta-spec .ready {
  color: var(--ok);
}

.meta-spec .unready {
  color: var(--warn);
}

.card-open-link {
  font-size: 12.5px;
  font-weight: 500;
  color: var(--primary);
  white-space: nowrap;
  flex-shrink: 0;
  padding: 2px 8px;
  margin-right: -8px;
  border-radius: var(--radius-pill);
  transition: background-color 0.14s ease;
}

.card-open-link:hover {
  background: var(--primary-soft-bg);
}

.card-controls {
  overflow-x: auto;
  scrollbar-width: none;
  height: 30px;
  flex-shrink: 0;
}

@media (max-width: 1120px) {
  .stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .models-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 820px) {
  .ov-scroll {
    padding: 20px;
  }

  .models-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 560px) {
  .ov-scroll {
    padding: 18px 12px 28px;
  }

  .stats-grid {
    grid-template-columns: 1fr;
    gap: 10px;
  }

  .stat-card {
    padding: 14px 16px;
  }

  .model-card {
    padding: 16px;
  }

  .card-brand {
    gap: 10px;
  }

  .logo-avatar {
    width: 38px;
    height: 38px;
    border-radius: 11px;
  }

  .card-name {
    font-size: 15px;
  }

  .hero-actions .btn-pill {
    height: 32px;
    padding: 0 12px;
    font-size: 12.5px;
  }
}
</style>
