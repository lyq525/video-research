<script setup>
import { computed, ref, onMounted, onUnmounted } from 'vue';
import SearchView from './views/SearchView.vue';
import LibraryView from './views/LibraryView.vue';
import SystemView from './views/SystemView.vue';
import UploadDialog from './components/UploadDialog.vue';
import PlayerModal from './components/PlayerModal.vue';
import { request } from './api.js';

const route = () => ({ '/library': 'library', '/system': 'system' }[location.pathname] || 'search');
const page = ref(route()), upload = ref(false), playing = ref(null), revision = ref(0);
const config = ref({ alpha: 0.4, candidates: 20, top_k: 5, encoder_backend: 'openclip' });
const ready = ref(null), connectionError = ref('');
const readinessLabel = computed(() => connectionError.value ? '连接失败' : !ready.value ? '检查服务中' : ready.value.ready ? '检索就绪' : ready.value.checks?.model?.ok && !ready.value.checks?.index?.videos ? '等待导入视频' : '服务待准备');
const readinessHint = computed(() => ready.value?.checks?.model?.error || (ready.value?.checks?.model?.ok ? (!ready.value.checks?.index?.videos ? '模型已就绪，请导入视频建立索引' : '视频索引需要检查或重建') : '请准备本地模型权重和运行依赖'));
let stopped = false, timer;
function navigate(target) { history.pushState({}, '', target === 'search' ? '/' : '/' + target); page.value = target; }
function popstate() { page.value = route(); }
async function refreshHealth() {
  try {
    const [health, stats] = await Promise.all([request('/health/ready', { allowError: true }), request('/api/system/stats')]);
    if (stopped) return;
    ready.value = health; config.value = { ...config.value, ...stats.config }; connectionError.value = '';
  } catch (error) { if (!stopped) connectionError.value = error.message; }
  finally { if (!stopped) timer = setTimeout(refreshHealth, 12000); }
}
function imported() { revision.value++; if (page.value !== 'library') navigate('library'); }
onMounted(() => { addEventListener('popstate', popstate); refreshHealth(); });
onUnmounted(() => { stopped = true; clearTimeout(timer); removeEventListener('popstate', popstate); });
</script>

<template>
  <a class="skip-link" href="#main">跳到主要内容</a>
  <header class="topbar"><div class="topbar-inner">
    <a class="brand" href="/" @click.prevent="navigate('search')"><img src="/static/img/logo.svg" width="32" height="32" alt=""><span class="brand-name">视界 <b>VidScope</b></span></a>
    <nav class="nav" aria-label="主导航"><a v-for="item in [['search','语义检索'],['library','视频库'],['system','系统状态']]" :key="item[0]" :href="item[0] === 'search' ? '/' : '/' + item[0]" :class="{ active: page === item[0] }" :aria-current="page === item[0] ? 'page' : undefined" @click.prevent="navigate(item[0])">{{ item[1] }}</a></nav>
    <div class="topbar-actions"><span class="pill" :class="ready?.ready ? 'pill-success' : 'pill-muted'">{{ readinessLabel }}</span><button class="btn btn-primary" @click="upload = true">导入视频</button></div>
  </div></header>
  <main id="main" class="main">
    <p v-if="connectionError" class="notice error" role="alert">{{ connectionError }}</p>
    <p v-else-if="ready && !ready.ready" class="notice" role="status">{{ readinessHint }}。<a href="/system" @click.prevent="navigate('system')">查看具体状态</a></p>
    <SearchView v-if="page === 'search'" :config="config" @play="playing = $event" />
    <LibraryView v-else-if="page === 'library'" :revision="revision" :config="config" @play="playing = $event" @upload="upload = true" />
    <SystemView v-else :config="config" />
  </main>
  <footer class="footer"><div class="footer-inner"><span>VidScope · Vue 3</span><span>本地特征预计算 · {{ config.encoder_backend === 'openclip' ? (config.query_language === 'zh,en' ? 'OpenCLIP / 中英文检索' : 'OpenCLIP / 英文可用，中文需准备翻译模型') : 'Legacy 概念模型' }}</span><a href="/api/docs" target="_blank" rel="noopener">API 文档</a></div></footer>
  <UploadDialog v-if="upload" @close="upload = false" @uploaded="imported" />
  <PlayerModal v-if="playing" :video="playing" @close="playing = null" @play="playing = $event" />
</template>
