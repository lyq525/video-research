<script setup>
import { ref, onMounted, onUnmounted } from 'vue';
import { request } from '../api.js';
defineProps({ config: Object });
const stats = ref(null), health = ref(null), audit = ref([]), error = ref(''), busy = ref(false), maintenance = ref(false);
const key = ref(sessionStorage.getItem('vidscope-api-key') || ''), message = ref('');
let controller;
async function load() {
  controller?.abort(); controller = new AbortController(); const current = controller;
  busy.value = true; error.value = '';
  try { const result = await Promise.all([request('/health/ready', { allowError: true, signal: current.signal }), request('/api/system/stats', { signal: current.signal }), request('/api/system/audit?limit=15', { signal: current.signal })]); if (!current.signal.aborted) [health.value, stats.value, audit.value] = [result[0], result[1], result[2].items]; }
  catch (err) { if (!current.signal.aborted) error.value = err.message; }
  finally { if (controller === current) busy.value = false; }
}
function saveKey() { if (key.value) sessionStorage.setItem('vidscope-api-key', key.value); else sessionStorage.removeItem('vidscope-api-key'); message.value = '已更新，仅保存在当前浏览器会话'; }
async function reindex() { if (maintenance.value) return; maintenance.value = true; try { await request('/api/system/maintenance/reindex', { method: 'POST' }); message.value = '索引已重建'; await load(); } catch (err) { error.value = err.message; } finally { maintenance.value = false; } }
onMounted(load); onUnmounted(() => controller?.abort());
</script>
<template>
  <section v-if="stats?.model.query_translation" class="panel">
    <h2>中英文检索</h2>
    <p>{{ stats.model.query_translation.ready ? '中文和英文均可检索' : '英文可检索，中文翻译模型待准备' }}</p>
    <p class="muted">中文：本地 OPUS-MT 中译英 → OpenCLIP；英文：直接进入 OpenCLIP。视频特征共用同一个索引。</p>
  </section>
  <section class="page-head"><div><p class="eyebrow">系统状态</p><h1>模型、索引与运行状态</h1><p class="lede">模型权重只从本地加载。缺失时显示原因，不自动下载。</p></div><div class="card-actions"><button class="btn btn-ghost" :disabled="busy" @click="load">刷新</button><button class="btn btn-primary" :disabled="maintenance" @click="reindex">{{ maintenance ? '重建中…' : '重建索引' }}</button></div></section>
  <p v-if="error" class="notice error" role="alert">{{ error }}</p><p v-if="message" class="notice" role="status">{{ message }}</p>
  <section class="stat-grid"><article v-for="(value, name) in health?.checks || {}" :key="name" class="panel"><h2>{{ name }}</h2><p :class="value.ok ? 'healthy' : 'error'">{{ value.ok ? '正常' : '未就绪' }}</p><p class="small-path">{{ value.error || value.path || (value.videos != null ? `${value.videos} 段视频` : '') }}</p></article></section>
  <section v-if="stats" class="panel-grid"><article class="panel"><h2>编码器</h2><dl><dt>后端</dt><dd>{{ config.encoder_backend }}</dd><dt>模型</dt><dd>{{ stats.model.model || stats.model.encoder || '未加载' }}</dd><dt>维度</dt><dd>{{ config.embedding_dim }}</dd><dt>运行设备</dt><dd>{{ stats.model.device || '待加载' }}</dd><dt>采样帧数</dt><dd>{{ config.frames_per_video }}</dd></dl></article><article class="panel"><h2>索引与处理</h2><dl><dt>可检索视频</dt><dd>{{ stats.index.videos }}</dd><dt>索引版本</dt><dd class="small-path">{{ stats.index.version || '尚未建立' }}</dd><dt>最近构建</dt><dd>{{ stats.index.last_build_ms }} ms</dd><dt>跳过原因</dt><dd>{{ stats.index.last_error || '无' }}</dd></dl></article><article class="panel"><h2>写操作授权</h2><label>API Key<input v-model="key" type="password" autocomplete="off" placeholder="仅在后端配置了 Key 时填写"></label><button class="btn btn-ghost" @click="saveKey">保存到本次会话</button><p class="muted">不会加入地址栏或写入代码。</p></article><article class="panel"><h2>统计</h2><pre>{{ JSON.stringify({ jobs: stats.jobs, feedback: stats.feedback, energy: stats.energy }, null, 2) }}</pre><p class="muted">CPU 能耗代理值不包含 GPU，不能视为整机实测能耗。</p></article></section>
  <section class="panel"><h2>最近审计</h2><div class="table-wrap"><table class="table"><thead><tr><th>时间</th><th>操作</th><th>目标</th></tr></thead><tbody><tr v-for="(item, i) in audit" :key="i"><td>{{ item.created_at }}</td><td>{{ item.action }}</td><td>{{ item.target }}</td></tr><tr v-if="!audit.length"><td colspan="3">暂无记录</td></tr></tbody></table></div></section>
</template>
