<template>
  <section class="page" data-module="resurvey_order">
    <header class="page-head">
      <div>
        <h2>补测单工作台</h2>
        <p class="page-desc">
          依据发掘日志的未测原因生成补测派工，登记领单、迟到交接与开工资格；
          无发现不产生任务，未填不允许自动追加成果，同一点只能有一个班取得开测资格。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" @click="reload">刷新待办</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">待办未测点</span>
        <strong class="stat-value">{{ points.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">进行中补测单</span>
        <strong class="stat-value">{{ activeOrders.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已核销补测单</span>
        <strong class="stat-value">{{ closedCount }}</strong>
      </article>
    </div>

    <h3>未测点待办（仅「未测」可生成补测单）</h3>
    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr><th>所属探方</th><th>测绘点号</th><th>缺测原因</th><th>来源日志版本</th><th>既有测绘记录</th><th>备注</th><th>操作</th></tr>
      </thead>
      <tbody>
        <tr v-for="point in points" :key="`${point.trench}-${point.point_id}`" data-testid="point-row">
          <td>{{ point.trench }}</td>
          <td>{{ point.point_id }}</td>
          <td>{{ point.reason }}</td>
          <td>第{{ point.journal_version }}版</td>
          <td>{{ point.existing_survey ? '已有独立记录，不再派工' : '无' }}</td>
          <td>{{ point.remark || '—' }}</td>
          <td class="row-actions">
            <button
              class="link" type="button" :disabled="point.existing_survey"
              :title="point.existing_survey ? '该点已有测绘记录，不再消耗作业量' : ''"
              @click="openGenerate(point)"
            >
              生成补测单
            </button>
          </td>
        </tr>
        <tr v-if="!points.length">
          <td colspan="7" class="empty-state">暂无未测点；「无发现」与「未填」不会出现在这里</td>
        </tr>
      </tbody>
    </table></div>

    <h3>补测单</h3>
    <form class="filter-bar" @submit.prevent="reloadOrders">
      <label class="filter-item">
        <span>作业状态</span>
        <select v-model="statusFilter" data-testid="filter-status">
          <option value="">全部</option>
          <option v-for="status in statuses" :key="status" :value="status">{{ status }}</option>
        </select>
      </label>
      <button class="btn" type="submit">查询</button>
    </form>
    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th>补测单编号</th><th>探方</th><th>点号</th><th>缺测原因</th><th>责任班组</th>
          <th>开测班组</th><th>作业状态</th><th>实际读数</th><th>交接凭据</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="order in orders" :key="order.id" :data-testid="`order-row-${order.id}`" :data-status="order.作业状态">
          <td>{{ order.补测单编号 }}</td>
          <td>{{ order.所属探方 }}</td>
          <td>{{ order.测绘点号 }}</td>
          <td>{{ order.缺测原因 }}（日志第{{ order.日志版本 }}版）</td>
          <td>{{ order.责任班组 || '—' }}</td>
          <td>{{ order.开测班组 || '—' }}</td>
          <td>{{ order.作业状态 }}</td>
          <td>{{ order.实际读数 || '—' }}</td>
          <td>{{ order.handover_credentials.length ? order.handover_credentials.map((c) => c.credential_id).join('、') : '—' }}</td>
          <td class="row-actions">
            <button class="link" type="button" @click="selected = order">处置 / 追溯</button>
          </td>
        </tr>
        <tr v-if="!orders.length">
          <td colspan="10" class="empty-state">暂无补测单</td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="selected" class="modal-backdrop" data-testid="order-modal">
      <div class="modal" style="max-width: 720px">
        <h3>{{ selected.补测单编号 }} · {{ selected.所属探方 }}-{{ selected.测绘点号 }}</h3>
        <p class="page-desc">
          当前状态：{{ selected.作业状态 }}｜责任班组：{{ selected.责任班组 || '—' }}｜
          开测班组：{{ selected.开测班组 || '—' }}
        </p>

        <div class="analysis-bar">
          <button class="btn" type="button" :disabled="selected.作业状态 !== '待派工'" @click="mode = 'claim'">原班领单</button>
          <button class="btn" type="button" :disabled="isClosed" @click="mode = 'handover'">登记迟到交接</button>
          <button class="btn" type="button" :disabled="isClosed" @click="mode = 'start'">申请开工</button>
          <button class="btn primary" type="button" :disabled="!canSubmit" @click="mode = 'submit'">提交成果核销</button>
        </div>

        <form v-if="mode === 'claim'" class="analysis-form" @submit.prevent="doClaim">
          <label class="create-field"><span>领单班组</span><input v-model="form.crew" required data-testid="claim-crew" /></label>
          <label class="create-field"><span>操作人</span><input v-model="form.actor" required /></label>
          <button class="btn primary" type="submit">确认领单（不开测）</button>
        </form>

        <form v-if="mode === 'handover'" class="analysis-form" @submit.prevent="doHandover">
          <label class="create-field"><span>交出班组</span><input v-model="form.fromCrew" required /></label>
          <label class="create-field"><span>接班班组</span><input v-model="form.toCrew" required /></label>
          <label class="create-field"><span>操作人</span><input v-model="form.actor" required /></label>
          <label class="create-field"><span>交接说明</span><input v-model="form.note" /></label>
          <button class="btn primary" type="submit">登记交接凭据</button>
        </form>

        <form v-if="mode === 'start'" class="analysis-form" @submit.prevent="doStart">
          <label class="create-field"><span>申请班组</span><input v-model="form.crew" required data-testid="start-crew" /></label>
          <label class="create-field"><span>操作人</span><input v-model="form.actor" required /></label>
          <button class="btn primary" type="submit">申请开工（独占裁定）</button>
        </form>

        <form v-if="mode === 'submit'" class="analysis-form" @submit.prevent="doSubmit">
          <label class="create-field"><span>作业班组（须为开测班组）</span><input v-model="form.crew" required /></label>
          <label class="create-field"><span>操作人</span><input v-model="form.actor" required /></label>
          <label class="create-field"><span>实际读数</span><input v-model="form.readings" required data-testid="submit-readings" /></label>
          <label class="create-field"><span>测绘人</span><input v-model="form.surveyor" required /></label>
          <label class="create-field"><span>测绘日期</span><input v-model="form.date" required /></label>
          <label class="create-field"><span>测图比例</span><input v-model="form.scale" /></label>
          <label class="create-field"><span>测绘成果</span><input v-model="form.result" /></label>
          <button class="btn primary" type="submit">关联补测单并核销</button>
        </form>

        <h4>交接凭据</h4>
        <ul class="timeline-log">
          <li v-for="cred in selected.handover_credentials" :key="cred.credential_id" class="timeline-row">
            <span class="timeline-label">{{ cred.credential_id }}</span>
            {{ cred.from_crew }} → {{ cred.to_crew }}（{{ cred.time }}）{{ cred.note ? '：' + cred.note : '' }}
          </li>
          <li v-if="!selected.handover_credentials.length" class="empty-state">暂无交接凭据</li>
        </ul>

        <h4>开工申请留痕</h4>
        <ul class="timeline-log">
          <li v-for="(req, idx) in selected.start_requests" :key="idx" class="timeline-row">
            <span class="timeline-label">{{ req.granted ? '已批准' : '已拒绝' }}</span>
            {{ req.crew }}（{{ req.time }}）{{ req.reason ? '：' + req.reason : '' }}
          </li>
          <li v-if="!selected.start_requests.length" class="empty-state">暂无开工申请</li>
        </ul>

        <h4>审计追溯链</h4>
        <ul class="timeline-log">
          <li v-for="(trace, idx) in selected.audit_trail" :key="idx" class="timeline-row">
            <span class="timeline-label">{{ trace.action }}</span>
            {{ trace.actor }} · {{ trace.time }} · {{ trace.detail }}
          </li>
        </ul>

        <div class="page-actions">
          <span v-if="message" class="error-text">{{ message }}</span>
          <button class="btn" type="button" @click="selected = null">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>未测点 {{ points.length }} 处｜补测单 {{ orders.length }} 张</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  claimOrder,
  generateOrder,
  listOrders,
  loadUnmeasuredPoints,
  registerHandover,
  requestStart,
  submitResult,
} from '@/api/resurvey-service'
import type { ResurveyOrder, UnmeasuredPoint } from '@/api/resurvey-service'

const statuses = ['待派工', '已领单', '待开测', '已施测', '已核销', '已作废']
const points = ref<UnmeasuredPoint[]>([])
const orders = ref<ResurveyOrder[]>([])
const statusFilter = ref('')
const selected = ref<ResurveyOrder | null>(null)
const mode = ref<'' | 'claim' | 'handover' | 'start' | 'submit'>('')
const message = ref('')
const errorMessage = ref('')
const form = ref({
  crew: '', actor: '', fromCrew: '', toCrew: '', note: '',
  readings: '', surveyor: '', date: '', scale: '1:100', result: '',
})

const activeOrders = computed(() => orders.value.filter((o) => !['已核销', '已作废'].includes(o.作业状态)))
const closedCount = computed(() => orders.value.filter((o) => o.作业状态 === '已核销').length)
const isClosed = computed(() => selected.value ? ['已核销', '已作废'].includes(selected.value.作业状态) : true)
const canSubmit = computed(() => selected.value?.作业状态 === '待开测' || selected.value?.作业状态 === '已施测')

function resetForm() {
  form.value = {
    crew: '', actor: '', fromCrew: '', toCrew: '', note: '',
    readings: '', surveyor: '', date: '', scale: '1:100', result: '',
  }
  message.value = ''
}

async function reload() {
  errorMessage.value = ''
  try {
    points.value = await loadUnmeasuredPoints()
    await reloadOrders()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '待办读取失败'
  }
}

async function reloadOrders() {
  orders.value = await listOrders(statusFilter.value || undefined)
  if (selected.value) {
    const latest = orders.value.find((o) => o.id === selected.value?.id)
    if (latest) selected.value = latest
  }
}

function openGenerate(point: UnmeasuredPoint) {
  message.value = ''
  generateOrder(point.trench, point.point_id, '工作台调度').then(async (result) => {
    message.value = result.message
    if (result.ok) await reload()
  }).catch((error: unknown) => {
    message.value = error instanceof Error ? error.message : '生成失败'
  })
}

async function run(action: () => Promise<{ ok: boolean; message: string }>) {
  message.value = ''
  try {
    const result = await action()
    message.value = result.message
    if (result.ok) {
      resetForm()
      await reload()
    }
  } catch (error) {
    message.value = error instanceof Error ? error.message : '操作失败'
  }
}

function doClaim() {
  if (!selected.value) return
  return run(() => claimOrder(selected.value!.id, form.value.crew, form.value.actor))
}
function doHandover() {
  if (!selected.value) return
  return run(() => registerHandover(
    selected.value!.id, form.value.fromCrew, form.value.toCrew, form.value.actor, form.value.note))
}
function doStart() {
  if (!selected.value) return
  return run(() => requestStart(selected.value!.id, form.value.crew, form.value.actor))
}
function doSubmit() {
  if (!selected.value) return
  return run(() => submitResult(selected.value!.id, form.value.crew, form.value.actor, form.value.readings, {
    测绘人: form.value.surveyor,
    测绘日期: form.value.date,
    测图比例: form.value.scale,
    测绘成果: form.value.result,
  }))
}

onMounted(reload)
</script>
