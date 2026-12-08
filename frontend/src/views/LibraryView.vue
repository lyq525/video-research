<script setup>
import { ref, watch, onMounted, onUnmounted } from 'vue';
import VideoCard from '../components/VideoCard.vue';
import ModalShell from '../components/ModalShell.vue';
import { request, queryString, videoPath } from '../api.js';
const props = defineProps({ revision: Number, config: Object });
defineEmits(['play','upload']);
const items = ref([]), total = ref(0), page = ref(1), query = ref(''), status = ref(''), jobs = ref([]);
const error = ref(''), busy = ref(false), actionBusy = ref(false), deleting = ref(null), tagsVideo = ref(null), selectedTags = ref([]), concepts = ref([]);
let timer, stopped = false, controller, loadId = 0;
async function load() {
  const id = ++loadId;
  controller?.abort(); controller = new AbortController(); const current = controller;
  busy.value = true; error.value = '';
  try {
    const [videos, taskData] = await Promise.all([request('/api/videos?' + queryString({ page: page.value, page_size: 12, q: query.value.trim(), status: status.value }), { signal: current.signal }), request('/api/jobs?limit=20', { signal: current.signal })]);
    if (stopped || id !== loadId) return;
    items.value = videos.items; total.value = videos.total; jobs.value = taskData.items.filter(job => ['QUEUED','RUNNING'].includes(job.status));
    const lastPage = Math.max(1, Math.ceil(total.value / 12));
    if (page.value > lastPage) { page.value = lastPage; await load(); }
  } catch (err) { if (!current.signal.aborted && !stopped) error.value = err.message; }
  finally { if (id === loadId) busy.value = false; }
}
async function poll() { await load(); if (!stopped) timer = setTimeout(poll, 5000); }
function filter() { page.value = 1; load(); }
async function action(path, method = 'POST', body) {
  if (actionBusy.value) return;
  actionBusy.value = true;
  try { await request(path, { method, body }); deleting.value = null; tagsVideo.value = null; await load(); }
  catch (err) { error.value = err.message; }
  finally { actionBusy.value = false; }
}
function editTags(video) { tagsVideo.value = video; selectedTags.value = [...video.manual_tags]; }
watch(() => props.revision, load);
onMounted(async () => { poll(); try { concepts.value = await request('/api/system/concepts'); } catch { /* Optional legacy tag editor. */ } });
onUnmounted(() => { stopped = true; clearTimeout(timer); controller?.abort(); });
</script>
<template>
  <section class="page-head"><div><p class="eyebrow">视频库</p><h1>管理本地视频</h1><p class="lede">查看处理进度，管理已上传的视频与特征。</p></div><button class="btn btn-primary" @click="$emit('upload')">导入视频</button></section>
  <form class="toolbar" @submit.prevent="filter"><label class="search-mini"><span class="visually-hidden">按标题筛选</span><input v-model="query" type="search" placeholder="按标题筛选" maxlength="80"></label><select v-model="status" aria-label="处理状态" @change="filter"><option value="">全部状态</option><option v-for="s in ['READY','PROCESSING','QUEUED','FAILED']" :key="s">{{ s }}</option></select><button class="btn btn-ghost">筛选</button><span class="muted">共 {{ total }} 段</span></form>
  <p v-if="error" class="notice error" role="alert">{{ error }}</p><div v-if="jobs.length" class="panel"><h2>正在处理</h2><div v-for="job in jobs" :key="job.id" class="job-row"><span>{{ job.video_id || job.kind }} · {{ job.status }}</span><progress :value="job.progress" max="1"></progress><button class="btn btn-ghost btn-sm" :disabled="actionBusy" @click="action('/api/jobs/' + encodeURIComponent(job.id) + '/cancel')">取消</button></div></div>
  <div class="grid" :aria-busy="busy"><VideoCard v-for="video in items" :key="video.id" :video="video" @play="$emit('play', $event)"><div class="card-actions"><button v-if="video.status === 'FAILED'" class="btn btn-ghost btn-sm" :disabled="actionBusy" @click="action(videoPath(video.id,'retry'))">重试处理</button><button v-if="concepts.length" class="btn btn-ghost btn-sm" @click="editTags(video)">人工标签</button><button v-if="config.encoder_backend === 'local'" class="btn btn-ghost btn-sm" :disabled="actionBusy" @click="action(videoPath(video.id,'enrich'))">提取文字</button><button class="btn btn-ghost btn-sm danger" @click="deleting = video">删除</button></div></VideoCard></div>
  <div v-if="!items.length && !busy" class="state"><p>{{ total ? '当前页没有视频。' : '暂无视频，请先导入。' }}</p></div><div class="pagination"><button class="btn btn-ghost" :disabled="page <= 1 || busy" @click="page--; load()">上一页</button><span>{{ page }} / {{ Math.max(1, Math.ceil(total / 12)) }}</span><button class="btn btn-ghost" :disabled="page * 12 >= total || busy" @click="page++; load()">下一页</button></div>
  <ModalShell v-if="deleting" title="确认删除" :busy="actionBusy" @close="deleting = null"><h2>删除视频？</h2><p>将删除「{{ deleting.title }}」及其特征、缩略图。</p><div class="card-actions"><button class="btn btn-ghost" :disabled="actionBusy" @click="deleting = null">保留</button><button class="btn btn-primary" :disabled="actionBusy" @click="action(videoPath(deleting.id), 'DELETE')">确认删除</button></div></ModalShell>
  <ModalShell v-if="tagsVideo" title="编辑标签" :busy="actionBusy" @close="tagsVideo = null"><h2>人工标签 · {{ tagsVideo.title }}</h2><div class="tag-options"><label v-for="concept in concepts" :key="concept.id"><input v-model="selectedTags" type="checkbox" :value="concept.id">{{ concept.label_zh }} / {{ concept.id }}</label></div><p>已选 {{ selectedTags.length }} / 12</p><div class="card-actions"><button class="btn btn-ghost" @click="tagsVideo = null">取消</button><button class="btn btn-primary" :disabled="selectedTags.length > 12 || actionBusy" @click="action(videoPath(tagsVideo.id, 'tags'), 'PUT', { concepts: selectedTags })">保存</button></div></ModalShell>
</template>
