<script setup>
import { ref, watch, onUnmounted } from 'vue';
import VideoCard from '../components/VideoCard.vue';
import { request, queryString } from '../api.js';
const props = defineProps({ config: Object });
defineEmits(['play']);
const query = ref(''), mode = ref('two_stage'), k = ref(5), candidates = ref(20), alpha = ref(0.4);
const busy = ref(false), error = ref(''), outcome = ref(null), feedback = ref(''), comparison = ref(null);
let controller;
watch([() => props.config.alpha, () => props.config.candidates], ([a, c]) => { alpha.value = a ?? 0.4; candidates.value = c ?? 20; }, { immediate: true });
async function search(compare = false) {
  if (!query.value.trim()) return;
  controller?.abort(); controller = new AbortController(); const current = controller;
  busy.value = true; error.value = ''; feedback.value = ''; outcome.value = null; comparison.value = null;
  try {
    const parameters = { q: query.value.trim(), k: k.value, candidate_k: candidates.value, alpha: alpha.value, pure: true };
    const fetchMode = value => request('/api/search?' + queryString({ ...parameters, mode: value }), { signal: current.signal });
    if (compare) {
      const [single, two] = await Promise.all([fetchMode('single'), fetchMode('two_stage')]);
      if (!current.signal.aborted) comparison.value = [single, two];
    } else {
      const data = await fetchMode(mode.value);
      if (!current.signal.aborted) outcome.value = data;
    }
  } catch (err) { if (!current.signal.aborted) error.value = err.message; }
  finally { if (controller === current) busy.value = false; }
}
function compareSearch(event) { if (event.currentTarget.form.reportValidity()) search(true); }
async function rate(hit, label, rank) {
  try { const result = await request('/api/feedback', { method: 'POST', body: { query: outcome.value.query, video_id: hit.video_id, label, rank } }); feedback.value = result.message || '反馈已保存'; }
  catch (err) { feedback.value = err.message; }
}
onUnmounted(() => controller?.abort());
</script>
<template>
  <section class="hero">
    <p class="eyebrow">OpenCLIP · 本地语义检索</p><h1>用一句话，找到那段画面</h1>
    <p class="lede">输入中文或英文描述，找到相关视频与匹配画面。中文会在本机译成英文后检索。</p>
    <form class="searchbar" @submit.prevent="search()">
      <label for="query" class="visually-hidden">中文或英文视频描述</label>
      <div class="search-input-wrap"><input id="query" v-model="query" type="search" maxlength="200" placeholder="例如：猫在舔毛 / a cat grooming itself" required><button class="btn btn-primary" :disabled="busy || !query.trim()">{{ busy ? '检索中…' : '搜索视频' }}</button></div>
      <div class="controls-row">
        <label>检索方式<select v-model="mode"><option value="two_stage">两阶段：粗排 + 帧级精排</option><option value="single">单阶段：视频级</option></select></label>
        <label>Top-K<input v-model.number="k" type="number" min="1" max="48" required></label>
        <label>候选数<input v-model.number="candidates" type="number" min="1" max="100000" required></label>
        <label>粗排权重 {{ alpha.toFixed(2) }}<input v-model.number="alpha" type="range" min="0" max="1" step="0.05" :disabled="mode === 'single'"></label>
      </div>
      <button class="btn btn-ghost compare-button" type="button" :disabled="busy || !query.trim()" @click="compareSearch">并排比较两种检索</button>
    </form>
    <div class="chips"><button v-for="sample in ['猫在舔毛','夜晚的城市车流','咖啡师制作拿铁','a person shooting a basketball','sunset over a lake']" :key="sample" class="btn btn-ghost btn-sm" @click="query = sample; search()">{{ sample }}</button></div>
  </section>
  <p v-if="error" class="notice error" role="alert">{{ error }}</p><p v-if="feedback" class="notice" role="status">{{ feedback }}</p>
  <section v-if="comparison" aria-live="polite">
    <h2>同一描述 · 两种排序</h2><p class="muted">{{ comparison[0].query }} · 页面耗时仅供参考，不作为正式实验结果。相关分不是识别正确率。</p>
    <p v-if="comparison[0].retrieval_query && comparison[0].retrieval_query !== comparison[0].query.trim()" class="notice">实际检索描述：{{ comparison[0].retrieval_query }}</p>
    <div class="comparison-columns">
      <section v-for="result in comparison" :key="result.mode" class="comparison-column">
        <h3>{{ result.mode === 'single' ? '单阶段：视频级' : '两阶段：帧级精排' }}</h3>
        <p class="muted">{{ result.took_ms }} ms · {{ result.total_candidates }} 个候选{{ result.cached ? ' · 缓存命中' : '' }}</p>
        <p v-if="!result.results.length" class="state">没有匹配结果</p>
        <VideoCard v-for="(hit, index) in result.results" :key="hit.video_id" :video="hit" :rank="index + 1" @play="$emit('play', $event)" />
      </section>
    </div>
  </section>
  <section v-else aria-live="polite" :aria-busy="busy">
    <div v-if="outcome" class="results-head"><div><h2>检索结果 · {{ outcome.results.length }} 条</h2><p class="muted">{{ outcome.mode === 'single' ? '单阶段' : '两阶段' }} · {{ outcome.took_ms }} ms · {{ outcome.total_candidates }} 个候选{{ outcome.cached ? ' · 缓存命中' : '' }}</p></div></div>
    <p v-if="outcome?.retrieval_query && outcome.retrieval_query !== outcome.query.trim()" class="notice">实际检索描述：{{ outcome.retrieval_query }}</p>
    <p v-if="outcome" class="muted">{{ outcome.notes.join('；') }}</p><p v-if="outcome" class="score-detail">相关分用于排序，不是识别正确率。</p>
    <div class="grid"><VideoCard v-for="(hit, index) in outcome?.results || []" :key="hit.video_id" :video="hit" :rank="index + 1" @play="$emit('play', $event)"><div class="card-actions"><button class="btn btn-ghost btn-sm" @click="rate(hit, 'relevant', index + 1)">相关</button><button class="btn btn-ghost btn-sm" @click="rate(hit, 'irrelevant', index + 1)">不相关</button></div></VideoCard></div>
    <div v-if="!busy && !error && (!outcome || !outcome.results.length)" class="state"><p>{{ outcome ? '没有匹配结果，请调整描述或检查视频索引。' : '输入描述开始搜索，也可以选择上面的示例。' }}</p></div>
  </section>
</template>
