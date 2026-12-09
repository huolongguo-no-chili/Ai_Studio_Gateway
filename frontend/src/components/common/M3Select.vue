<script setup lang="ts" generic="T extends string | number">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'

// Gemini / Material 3 风格自绘下拉框：替代原生 <select>，避免不同浏览器内核下箭头叠加与变形
const props = withDefaults(
  defineProps<{
    modelValue: T
    options: Array<{ value: T; label: string }>
    ariaLabel?: string
    size?: 'sm' | 'md'
    block?: boolean
  }>(),
  {
    ariaLabel: '',
    size: 'md',
    block: false,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: T]
  change: [value: T]
}>()

const open = ref(false)
const activeIdx = ref(-1)
const triggerEl = ref<HTMLButtonElement | null>(null)
const menuEl = ref<HTMLElement | null>(null)
const menuStyle = ref<Record<string, string>>({})

const selectedIdx = computed(() => props.options.findIndex((o) => o.value === props.modelValue))
const selectedLabel = computed(() => props.options[selectedIdx.value]?.label ?? '')

function placeMenu(): void {
  const el = triggerEl.value
  if (!el) return
  const r = el.getBoundingClientRect()
  const maxH = 300
  const spaceBelow = window.innerHeight - r.bottom - 12
  const spaceAbove = r.top - 12
  const openUp = spaceBelow < Math.min(maxH, 180) && spaceAbove > spaceBelow
  const height = Math.max(120, Math.min(maxH, openUp ? spaceAbove : spaceBelow))
  const width = Math.max(r.width, 160)
  const left = Math.min(r.left, window.innerWidth - width - 8)
  menuStyle.value = {
    left: `${Math.max(8, left)}px`,
    minWidth: `${width}px`,
    maxHeight: `${height}px`,
    ...(openUp ? { bottom: `${window.innerHeight - r.top + 6}px` } : { top: `${r.bottom + 6}px` }),
  }
}

async function openMenu(): Promise<void> {
  if (open.value) return
  open.value = true
  activeIdx.value = selectedIdx.value >= 0 ? selectedIdx.value : 0
  placeMenu()
  window.addEventListener('scroll', closeMenu, true)
  window.addEventListener('resize', closeMenu)
  document.addEventListener('mousedown', onDocDown)
  await nextTick()
  scrollActiveIntoView()
}

function closeMenu(): void {
  if (!open.value) return
  open.value = false
  window.removeEventListener('scroll', closeMenu, true)
  window.removeEventListener('resize', closeMenu)
  document.removeEventListener('mousedown', onDocDown)
}

function onDocDown(e: MouseEvent): void {
  const t = e.target as Node
  if (triggerEl.value?.contains(t) || menuEl.value?.contains(t)) return
  closeMenu()
}

function choose(idx: number): void {
  const opt = props.options[idx]
  if (!opt) return
  closeMenu()
  triggerEl.value?.focus()
  if (opt.value === props.modelValue) return
  emit('update:modelValue', opt.value)
  emit('change', opt.value)
}

function scrollActiveIntoView(): void {
  const item = menuEl.value?.querySelector<HTMLElement>(`[data-idx="${activeIdx.value}"]`)
  item?.scrollIntoView({ block: 'nearest' })
}

function onKeydown(e: KeyboardEvent): void {
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault()
    if (!open.value) {
      void openMenu()
      return
    }
    const n = props.options.length
    activeIdx.value = (activeIdx.value + (e.key === 'ArrowDown' ? 1 : -1) + n) % n
    scrollActiveIntoView()
  } else if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault()
    if (open.value) choose(activeIdx.value)
    else void openMenu()
  } else if (e.key === 'Escape' || e.key === 'Tab') {
    closeMenu()
  }
}

function toggle(): void {
  if (open.value) closeMenu()
  else void openMenu()
}

onBeforeUnmount(closeMenu)
</script>

<template>
  <div class="m3-dropdown" :class="[`size-${size}`, { block, open }]">
    <button
      ref="triggerEl"
      type="button"
      class="dd-trigger"
      role="combobox"
      aria-haspopup="listbox"
      :aria-expanded="open"
      :aria-label="ariaLabel || undefined"
      :title="selectedLabel"
      @click="toggle"
      @keydown="onKeydown"
    >
      <span class="dd-label">{{ selectedLabel }}</span>
      <svg class="dd-chevron" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <polyline points="6 9 12 15 18 9" />
      </svg>
    </button>

    <Teleport to="body">
      <div
        v-if="open"
        ref="menuEl"
        class="m3-dropdown-menu"
        role="listbox"
        :style="menuStyle"
      >
        <div
          v-for="(opt, idx) in options"
          :key="String(opt.value)"
          class="dd-option"
          role="option"
          :data-idx="idx"
          :aria-selected="idx === selectedIdx"
          :class="{ selected: idx === selectedIdx, active: idx === activeIdx }"
          @mouseenter="activeIdx = idx"
          @mousedown.prevent
          @click="choose(idx)"
        >
          <span class="dd-option-label">{{ opt.label }}</span>
          <svg v-if="idx === selectedIdx" class="dd-check" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <polyline points="20 6 9 17 4 12" />
          </svg>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.m3-dropdown {
  position: relative;
  display: inline-flex;
  min-width: 0;
}

.m3-dropdown.block {
  display: flex;
  width: 100%;
}

.dd-trigger {
  display: inline-flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  min-width: 0;
  height: 40px;
  padding: 0 10px 0 14px;
  border-radius: 12px;
  border: 1px solid var(--border-strong);
  background: var(--bg-page);
  color: var(--text-main);
  font-size: 13.5px;
  font-weight: 500;
  text-align: left;
  transition: border-color 0.14s ease, box-shadow 0.14s ease, background-color 0.14s ease;
}

.size-sm .dd-trigger {
  height: 34px;
  padding: 0 9px 0 13px;
  border-radius: var(--radius-pill);
  font-size: 13px;
}

.dd-trigger:hover {
  background: var(--bg-subtle);
  border-color: #c2d7f8;
}

.dd-trigger:focus-visible,
.open .dd-trigger {
  outline: none;
  border-color: var(--primary);
  box-shadow: 0 0 0 3px var(--primary-soft-bg);
}

.dd-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dd-chevron {
  flex-shrink: 0;
  color: var(--text-muted);
  transition: transform 0.16s ease;
}

.open .dd-chevron {
  transform: rotate(180deg);
  color: var(--primary);
}
</style>

<style>
/* 浮层 Teleport 至 body，需全局样式 */
.m3-dropdown-menu {
  position: fixed;
  z-index: 2000;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 6px;
  border-radius: 16px;
  background: #ffffff;
  border: 1px solid var(--border-soft);
  box-shadow: 0 12px 32px rgba(15, 23, 42, 0.14), 0 0 0 1px rgba(15, 23, 42, 0.03);
  animation: m3DropdownIn 0.12s ease-out;
}

@keyframes m3DropdownIn {
  from { opacity: 0; transform: translateY(-4px); }
  to { opacity: 1; transform: translateY(0); }
}

.m3-dropdown-menu .dd-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 36px;
  padding: 0 12px;
  border-radius: 10px;
  font-size: 13.5px;
  color: var(--text-main);
  cursor: pointer;
  white-space: nowrap;
}

.m3-dropdown-menu .dd-option.active {
  background: var(--bg-panel);
}

.m3-dropdown-menu .dd-option.selected {
  color: var(--primary);
  font-weight: 500;
}

.m3-dropdown-menu .dd-option.selected.active,
.m3-dropdown-menu .dd-option.selected {
  background: var(--primary-soft-bg);
}

.m3-dropdown-menu .dd-option-label {
  overflow: hidden;
  text-overflow: ellipsis;
}

.m3-dropdown-menu .dd-check {
  flex-shrink: 0;
  color: var(--primary);
}
</style>
