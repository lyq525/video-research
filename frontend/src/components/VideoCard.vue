<script setup>
import { videoPath } from '../api.js';
defineProps({ video: Object, rank: Number });
defineEmits(['play']);
function fallback(event) { event.target.onerror = null; event.target.src = '/static/img/placeholder.svg'; }
</script>
<template>
  <article class="video-card">
    <button class="poster-button" :aria-label="'播放 ' + video.title" @click="$emit('play', video)"><img :src="videoPath(video.video_id || video.id, 'thumb/1')" :alt="video.title" loading="lazy" @error="fallback"><span v-if="rank" class="rank-label">{{ rank }}</span><span class="duration-label">{{ Number(video.duration_s || 0).toFixed(1) }}s</span></button>
    <div class="card-content"><h3>{{ video.title }}</h3><p v-if="video.score != null" class="muted">相关分 {{ Number(video.score).toFixed(3) }}</p><p v-if="video.coarse_score != null" class="score-detail">粗排 {{ video.coarse_score.toFixed(3) }} · 精排 {{ video.fine_score.toFixed(3) }}</p><p v-if="video.status" class="muted">{{ video.status }}</p><p v-if="video.error" class="error">{{ video.error }}</p><slot /></div>
  </article>
</template>
