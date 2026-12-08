<script setup>
import { ref, watch, onUnmounted } from 'vue';
import { request, videoPath } from '../api.js';
import ModalShell from './ModalShell.vue';
const props = defineProps({ video: Object });
const emit = defineEmits(['close', 'play']);
const player = ref(null), similar = ref([]), error = ref(''), transcript = ref('');
let controller;
watch(() => props.video, async (video) => {
  controller?.abort(); controller = new AbortController(); const current = controller;
  similar.value = []; error.value = ''; transcript.value = '';
  const id = video.video_id || video.id;
  try { const data = await request(videoPath(id, 'similar') + '?k=4', { signal: current.signal }); if (!current.signal.aborted) similar.value = data; }
  catch (err) { if (!current.signal.aborted) error.value = err.message; }
  if (video.text_status && !current.signal.aborted) {
    try { const text = await request(videoPath(id, 'text'), { signal: current.signal }); if (!current.signal.aborted) transcript.value = text.combined || ''; } catch { /* Text is optional. */ }
  }
}, { immediate: true });
function loaded() { if (player.value && props.video.best_time_s) player.value.currentTime = props.video.best_time_s; }
onUnmounted(() => { controller?.abort(); player.value?.pause(); });
</script>
<template><ModalShell title="视频播放" wide @close="emit('close')">
  <div class="modal-head"><h2>{{ video.title }}</h2><button class="btn btn-ghost" @click="emit('close')">关闭</button></div>
  <video :key="video.video_id || video.id" ref="player" controls playsinline preload="metadata" :src="videoPath(video.video_id || video.id, 'stream')" @loadedmetadata="loaded"></video>
  <button v-if="video.best_time_s > 0" class="btn btn-ghost" @click="loaded">跳到最佳匹配 {{ video.best_time_s.toFixed(1) }}s</button>
  <p v-if="transcript">{{ transcript }}</p><h3>相似视频</h3><p v-if="error" class="muted">{{ error }}</p>
  <div class="similar-links"><button v-for="item in similar" :key="item.video_id" class="btn btn-ghost" @click="emit('play', item)">{{ item.title }}</button><span v-if="!error && !similar.length" class="muted">暂无相似结果</span></div>
</ModalShell></template>
