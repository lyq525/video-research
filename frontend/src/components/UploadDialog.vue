<script setup>
import { ref } from 'vue';
import { request } from '../api.js';
import ModalShell from './ModalShell.vue';
const emit = defineEmits(['close', 'uploaded']);
const files = ref([]), busy = ref(false), error = ref(''), messages = ref([]);
async function upload() {
  if (!files.value.length || busy.value) return;
  busy.value = true; error.value = ''; messages.value = [];
  try {
    for (const file of files.value) {
      const form = new FormData(); form.append('file', file);
      const result = await request('/api/videos', { method: 'POST', body: form });
      messages.value.push(`${file.name}：${result.deduplicated ? '已存在' : '已提交后台处理'} (${result.video_id})`);
      emit('uploaded');
    }
  } catch (err) { error.value = err.message; }
  finally { busy.value = false; }
}
</script>
<template><ModalShell title="导入视频" :busy="busy" @close="emit('close')">
  <div class="modal-head"><h2>导入视频</h2><button class="btn btn-ghost" :disabled="busy" @click="emit('close')">关闭</button></div>
  <p class="muted">上传后由后台抽帧、计算特征并加入索引。在视频库查看处理进度。</p>
  <label class="dropzone">选择本地视频<input type="file" multiple accept=".mp4,.mov,.mkv,.webm,.avi,.m4v" :disabled="busy" @change="files = Array.from($event.target.files)"></label>
  <p v-if="error" class="notice error" role="alert">{{ error }}</p><ul aria-live="polite"><li v-for="message in messages" :key="message">{{ message }}</li></ul>
  <button class="btn btn-primary" :disabled="busy || !files.length" @click="upload">{{ busy ? '上传中…' : `上传 ${files.length || ''} 个视频` }}</button>
</ModalShell></template>
