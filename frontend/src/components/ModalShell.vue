<script setup>
import { ref, onMounted, onUnmounted } from 'vue';
const props = defineProps({ title: String, wide: Boolean, busy: Boolean });
const emit = defineEmits(['close']);
const dialog = ref(null);
function close() { if (!props.busy) emit('close'); }
function outside(event) { if (event.target === dialog.value) close(); }
onMounted(() => dialog.value.showModal());
onUnmounted(() => { if (dialog.value?.open) dialog.value.close(); });
</script>
<template><dialog ref="dialog" class="modal-shell" :class="{ 'shell-wide': wide }" :aria-label="title" @cancel.prevent="close" @click="outside"><section class="modal" :class="{ 'modal-wide': wide }"><slot /></section></dialog></template>
