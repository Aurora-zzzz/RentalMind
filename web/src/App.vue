<script setup>
import { computed, onMounted, ref } from 'vue'
import { getLiveHealth, getReadyHealth, sendChat } from './lib/api'

const draft = ref('')
const busy = ref(false)
const messages = ref([])
const error = ref('')
const readiness = ref('checking')
const userId = ref(localStorage.getItem('rentalmind.user_id') || 'demo-user')
const sessionId = ref(localStorage.getItem('rentalmind.session_id') || '')
const waitingRun = ref(null)
let retry = null

function newId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID()
  const bytes = new Uint8Array(16)
  if (globalThis.crypto?.getRandomValues) globalThis.crypto.getRandomValues(bytes)
  else for (let index = 0; index < bytes.length; index++) bytes[index] = Math.floor(Math.random() * 256)
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('')
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-')
}

const readyLabel = computed(() => {
  if (readiness.value === 'ok') return 'API 与 Memory 已就绪'
  if (readiness.value === 'checking') return '正在检查连接…'
  return 'API 暂不可用'
})

async function checkHealth() {
  readiness.value = 'checking'
  try {
    await getLiveHealth()
    await getReadyHealth()
    readiness.value = 'ok'
    error.value = ''
  } catch (err) {
    readiness.value = 'offline'
    error.value = err.message
  }
}

async function submit() {
  const message = draft.value.trim()
  if (!message || busy.value) return

  sessionId.value ||= newId()
  const scope = JSON.stringify([userId.value, sessionId.value])
  const runId = waitingRun.value?.scope === scope ? waitingRun.value.id : undefined
  const sameRequest = retry?.message === message && retry.scope === scope && retry.runId === runId
  const requestId = sameRequest ? retry.requestId : newId()
  retry = { message, scope, runId, requestId }
  if (!sameRequest) messages.value.push({ role: 'user', content: message })
  draft.value = ''
  busy.value = true
  error.value = ''
  localStorage.setItem('rentalmind.user_id', userId.value)
  if (sessionId.value) localStorage.setItem('rentalmind.session_id', sessionId.value)

  try {
    const result = await sendChat({
      message,
      userId: userId.value,
      sessionId: sessionId.value,
      requestId,
      runId
    })
    retry = null
    sessionId.value = result.session_id || sessionId.value
    waitingRun.value = result.status === 'waiting_user'
      ? { id: result.run_id, scope: JSON.stringify([userId.value, sessionId.value]) }
      : null
    if (sessionId.value) localStorage.setItem('rentalmind.session_id', sessionId.value)
    messages.value.push({
      role: 'assistant',
      content: result.answer || result.error || result.waiting_reason || 'Runtime 未返回文本。',
      meta: `${result.status} · ${result.tool_calls} 次工具调用 · ${result.iterations} 轮模型调用`
    })
  } catch (err) {
    error.value = err.message
    if (!draft.value) draft.value = message
  } finally {
    busy.value = false
  }
}

function usePrompt(value) {
  draft.value = value
}

function clearConversation() {
  if (busy.value) return
  retry = null
  waitingRun.value = null
  messages.value = []
  sessionId.value = ''
  localStorage.removeItem('rentalmind.session_id')
}

onMounted(checkHealth)
</script>

<template>
  <main class="app-shell">
    <header class="topbar">
      <div>
        <span class="eyebrow">RENTALMIND RUNTIME</span>
        <h1>租房 Agent</h1>
      </div>
      <div class="connection" :class="readiness">
        <span class="dot"></span>
        <span>{{ readyLabel }}</span>
        <button class="ghost" @click="checkHealth">刷新</button>
      </div>
    </header>

    <section class="workspace">
      <section class="chat-card">
        <div class="card-header">
          <div>
            <span class="eyebrow">SINGLE RUNTIME LOOP</span>
            <h2>和 Agent 对话</h2>
          </div>
          <button class="ghost" @click="clearConversation">清空会话</button>
        </div>

        <div v-if="messages.length === 0" class="empty-state">
          <p>从一个租房问题开始。Runtime 会根据请求选择工具、读取 Memory，并生成最终回答。</p>
          <div class="prompts">
            <button @click="usePrompt('帮我比较两个房源，重点关注通勤和总成本')">房源比较</button>
            <button @click="usePrompt('这个租房合同里有哪些押金和违约风险？')">合同审查</button>
            <button @click="usePrompt('第一次看房时应该检查哪些问题？')">看房清单</button>
          </div>
        </div>

        <div v-else class="messages">
          <article v-for="(item, index) in messages" :key="index" :class="['message', item.role]">
            <span class="message-role">{{ item.role === 'user' ? '你' : 'RentalMind' }}</span>
            <p>{{ item.content }}</p>
            <small v-if="item.meta">{{ item.meta }}</small>
          </article>
        </div>

        <form class="composer" @submit.prevent="submit">
          <textarea v-model="draft" rows="4" placeholder="输入你的租房问题…" @keydown.ctrl.enter.prevent="submit"></textarea>
          <div class="composer-footer">
            <span>Ctrl + Enter 发送</span>
            <button type="submit" :disabled="busy || !draft.trim()">{{ busy ? '处理中…' : '发送' }}</button>
          </div>
        </form>
      </section>

      <aside class="side-card">
        <div class="card-header compact">
          <div>
            <span class="eyebrow">SESSION</span>
            <h2>运行上下文</h2>
          </div>
        </div>
        <label>
          <span>用户 ID</span>
          <input v-model="userId" :disabled="busy" />
        </label>
        <label>
          <span>会话 ID</span>
          <input v-model="sessionId" :disabled="busy" placeholder="首次请求自动生成" />
        </label>
        <div class="pipeline">
          <span>HTTP API</span><b>→</b><span>Runtime</span><b>→</b><span>Tools / Memory</span>
        </div>
        <p class="hint">API 文档：<a href="/api/docs" target="_blank">Swagger /docs</a></p>
        <p v-if="error" class="error">{{ error }}</p>
      </aside>
    </section>
  </main>
</template>
