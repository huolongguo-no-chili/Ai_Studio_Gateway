<script setup lang="ts">
import { ref, watch } from 'vue'
import { useConnectionStore } from '@/stores/connection'
import { useResourcesStore } from '@/stores/resources'
import { useWorkspaceStore } from '@/stores/workspace'

const conn = useConnectionStore()
const resStore = useResourcesStore()
const ws = useWorkspaceStore()

const draftKey = ref(conn.apiKey)
const draftBase = ref(conn.baseUrl)

watch(
  () => conn.showAuthModal,
  (open) => {
    if (open) {
      draftKey.value = conn.apiKey
      draftBase.value = conn.baseUrl
    }
  },
)

async function submit(): Promise<void> {
  if (!conn.saveConnection(draftKey.value, draftBase.value)) return
  await resStore.refreshAll(true)
  await ws.recoverActiveTasks()
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="conn.showAuthModal"
      class="auth-backdrop"
      @click.self="conn.showAuthModal = false"
    >
      <div class="auth-dialog" role="dialog" aria-modal="true">
        <h3>连接与密钥</h3>
        <p class="auth-desc">
          支持同源或远端网关地址，密钥仅保存在当前浏览器。
        </p>

        <label class="auth-field">
          <span>API Key</span>
          <input
            v-model="draftKey"
            type="password"
            class="m3-input"
            placeholder="粘贴 API_KEY（留空清除）"
            @keydown.enter.prevent="submit"
          />
        </label>

        <label class="auth-field">
          <span>网关地址</span>
          <input
            v-model="draftBase"
            type="text"
            class="m3-input"
            placeholder="同源留空，或填 https://..."
            @keydown.enter.prevent="submit"
          />
        </label>

        <div class="auth-actions">
          <button type="button" class="btn-pill" @click="conn.showAuthModal = false">
            取消
          </button>
          <button type="button" class="btn-pill primary" @click="submit">
            保存连接
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.auth-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1100;
  background: rgba(15, 23, 42, 0.44);
  backdrop-filter: blur(5px);
  -webkit-backdrop-filter: blur(5px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
}

.auth-dialog {
  width: min(460px, 100%);
  background: var(--bg-page);
  border: 1px solid var(--border-soft);
  border-radius: 26px;
  padding: 24px 26px;
  box-shadow: var(--shadow-modal);
  display: flex;
  flex-direction: column;
  gap: 15px;
}

.auth-dialog h3 {
  margin: 0;
  font-size: 17px;
  font-weight: 500;
  letter-spacing: -0.01em;
}

.auth-desc {
  margin: 0;
  font-size: 13px;
  color: var(--text-muted);
  line-height: 1.55;
}

.auth-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-main);
}

.auth-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 6px;
}
</style>
