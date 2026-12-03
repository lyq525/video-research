/* 视频库：状态、概念、任务进度与维护操作。 */
(() => {
  "use strict";
  const V = window.VidScope;
  const grid = document.getElementById("library-grid");
  const empty = document.getElementById("library-empty");
  const count = document.getElementById("library-count");
  const qInput = document.getElementById("library-q");
  const statusFilter = document.getElementById("status-filter");
  const activeJobs = document.getElementById("active-jobs");
  const jobList = document.getElementById("job-list");
  const dialog = document.getElementById("library-player");
  const video = document.getElementById("library-video");
  const dialogTitle = document.getElementById("library-player-title");
  const dialogConcepts = document.getElementById("library-player-concepts");
  const tagDialog = document.getElementById("tag-dialog");
  const tagPicker = document.getElementById("tag-picker");
  const tagFilter = document.getElementById("tag-filter");
  const tagCurrent = document.getElementById("tag-current");
  const tagSave = document.getElementById("tag-save");
  const librarySimilar = document.getElementById("library-similar");
  const libraryTranscript = document.getElementById("library-transcript");

  let pollTimer = null;
  let similarHits = [];
  let similarToken = 0;
  let tagVideoId = null;
  let tagConcepts = [];

  async function load() {
    const params = new URLSearchParams({ page: "1", page_size: "60" });
    if (qInput.value.trim()) params.set("q", qInput.value.trim());
    if (statusFilter.value) params.set("status", statusFilter.value);
    try {
      const data = await V.api(`/api/videos?${params.toString()}`);
      render(data);
      await loadJobs();
    } catch (error) {
      V.toast(error.message, "error");
    }
  }

  function render(data) {
    count.textContent = `共 ${data.total} 段视频`;
    empty.hidden = data.total !== 0;
    grid.innerHTML = data.items.map(card).join("");
    grid.querySelectorAll("[data-play]").forEach((button) => {
      button.addEventListener("click", () => play(button.dataset.play, button.dataset.title, button.dataset.stream));
    });
    grid.querySelectorAll("[data-tags]").forEach((button) => {
      button.addEventListener("click", () => openTagDialog(button.dataset.tags));
    });
    grid.querySelectorAll("[data-enrich]").forEach((button) => {
      button.addEventListener("click", () => enrich(button.dataset.enrich));
    });
    grid.querySelectorAll("[data-retry]").forEach((button) => {
      button.addEventListener("click", () => retry(button.dataset.retry));
    });
    grid.querySelectorAll("[data-delete]").forEach((button) => {
      button.addEventListener("click", () => remove(button.dataset.delete, button.dataset.title));
    });
  }

  function card(item) {
    const manual = (item.manual_tags || []).slice(0, 3).map((c) => V.chip(c, null, "chip-accent")).join("");
    const concepts = item.concepts.slice(0, 3).map((c) => V.chip(c.concept, null)).join("");
    const tags = manual ? `<span class="manual-badge">人工</span>${manual}` : concepts;
    const ready = item.status === "READY";
    const textChip = ["ok", "partial", "processing", "failed"].includes(item.text_status)
      ? `<span class="chip chip-muted">${textStatusText(item.text_status)}</span>` : "";
    const thumb = ready
      ? `<img src="${item.thumb_url}" alt="${V.escapeHtml(item.title)}" loading="lazy"
             onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'thumb-fallback',textContent:'无缩略图'}))">`
      : `<div class="thumb-fallback">${statusText(item.status)}</div>`;
    return `
      <article class="card">
        <div class="card-thumb">
          ${thumb}
          <span class="card-status"><span class="status status-${item.status.toLowerCase()}">${statusText(item.status)}</span></span>
          <span class="duration">${V.formatDuration(item.duration_s)}</span>
        </div>
        <div class="card-body">
          <h3 class="card-title" title="${V.escapeHtml(item.title)}">${V.escapeHtml(item.title)}</h3>
          <div class="card-why">${tags || '<span class="chip chip-muted">尚未标注概念</span>'}${textChip}</div>
          ${item.error ? `<div class="job-error">${V.escapeHtml(item.error)}</div>` : ""}
          <div class="card-actions">
            ${ready ? `<button class="btn btn-ghost" data-play="${item.id}" data-title="${V.escapeHtml(item.title)}" data-stream="${item.stream_url}" type="button">播放</button>` : ""}
            ${ready ? `<button class="btn btn-ghost" data-tags="${item.id}" type="button">标签</button>` : ""}
            ${ready ? `<button class="btn btn-ghost" data-enrich="${item.id}" type="button">文本</button>` : ""}
            ${(item.status === "FAILED") ? `<button class="btn btn-ghost" data-retry="${item.id}" type="button">重试</button>` : ""}
            <button class="btn btn-ghost btn-danger" data-delete="${item.id}" data-title="${V.escapeHtml(item.title)}" type="button">删除</button>
          </div>
        </div>
      </article>`;
  }

  function textStatusText(status) {
    return { ok: "文本已提取", partial: "文本部分提取", processing: "文本处理中", failed: "文本失败", unavailable: "无文本" }[status] || status;
  }

  async function enrich(videoId) {
    try {
      await V.api(`/api/videos/${videoId}/enrich`, { method: "POST" });
      V.toast("已排队提取文本（OCR/ASR）", "success");
      setTimeout(load, 1200);
    } catch (error) { V.toast(error.message, "error"); }
  }

  function renderTranscript(payload) {
    const body = [payload.asr?.text, payload.ocr?.text].filter(Boolean).join(" · ");
    if (!body) return "";
    return `<strong>文本提取</strong><p>${V.escapeHtml(body.slice(0, 500))}</p>`;
  }

  function statusText(status) {
    return { READY: "可检索", PROCESSING: "处理中", QUEUED: "排队中", FAILED: "失败", QUARANTINED: "已隔离", DELETED: "已删除" }[status] || status;
  }

  async function loadJobs() {
    try {
      const data = await V.api("/api/jobs?limit=12");
      const active = data.items.filter((job) => job.status === "QUEUED" || job.status === "RUNNING");
      activeJobs.hidden = active.length === 0;
      jobList.innerHTML = active.map((job) => `
        <li class="job-item">
          <div class="job-item-top">
            <span class="job-name">${V.escapeHtml(job.video_id || job.id)}</span>
            <span class="job-status">${V.jobLabel(job.status)} · ${Math.round(job.progress * 100)}%</span>
          </div>
          <div class="progress"><i style="width:${Math.round(job.progress * 100)}%"></i></div>
        </li>`).join("");
      if (active.length) schedulePoll();
    } catch (_) { /* 忽略轮询错误 */ }
  }

  function schedulePoll() {
    clearTimeout(pollTimer);
    pollTimer = setTimeout(async () => {
      await load();
    }, 1500);
  }

  async function retry(videoId) {
    try {
      await V.api(`/api/videos/${videoId}/retry`, { method: "POST" });
      V.toast("已重新排队处理", "success");
      load();
    } catch (error) { V.toast(error.message, "error"); }
  }

  async function remove(videoId, title) {
    if (!window.confirm(`确定删除《${title}》？文件、特征与索引都会被移除。`)) return;
    try {
      await V.api(`/api/videos/${videoId}`, { method: "DELETE" });
      V.toast("已删除", "success");
      load();
    } catch (error) { V.toast(error.message, "error"); }
  }

  function selectedTags() {
    return new Set([...tagPicker.querySelectorAll("input:checked")].map((input) => input.value));
  }

  function renderTagPicker(selected, keyword = "") {
    const needle = keyword.trim().toLowerCase();
    const rows = tagConcepts.filter((item) => {
      if (!needle) return true;
      return item.label_zh.includes(needle)
        || item.label_en.toLowerCase().includes(needle)
        || (item.aliases || []).some((alias) => alias.toLowerCase().includes(needle));
    });
    tagPicker.innerHTML = rows.length
      ? rows.map((item) => `
        <label class="tag-option">
          <input type="checkbox" value="${item.id}" ${selected.has(item.id) ? "checked" : ""}>
          <span>${V.escapeHtml(item.label_zh)}<em>${V.escapeHtml(item.label_en)}</em></span>
        </label>`).join("")
      : '<p class="muted">没有匹配的概念</p>';
  }

  async function openTagDialog(videoId) {
    tagVideoId = videoId;
    try {
      const [video, concepts] = await Promise.all([V.api(`/api/videos/${videoId}`), V.loadConcepts()]);
      tagConcepts = [...concepts.values()].sort((a, b) => a.label_zh.localeCompare(b.label_zh, "zh"));
      const auto = (video.concepts || []).slice(0, 3)
        .map((c) => V.conceptInfo(c.concept).label_zh).join(" / ");
      tagCurrent.textContent = auto ? `自动标签：${auto}` : "暂无自动标签";
      tagFilter.value = "";
      renderTagPicker(new Set(video.manual_tags || []));
      tagDialog.showModal();
    } catch (error) {
      V.toast(error.message, "error");
    }
  }

  tagFilter.addEventListener("input", () => {
    const selected = selectedTags();
    renderTagPicker(selected, tagFilter.value);
  });

  tagSave.addEventListener("click", async () => {
    if (!tagVideoId) return;
    const tags = [...selectedTags()];
    tagSave.disabled = true;
    try {
      await V.api(`/api/videos/${tagVideoId}/tags`, {
        method: "PUT",
        body: JSON.stringify({ concepts: tags }),
      });
      V.toast(tags.length ? `已保存 ${tags.length} 个人工标签` : "已清除人工标签", "success");
      tagDialog.close();
      load();
    } catch (error) {
      V.toast(error.message, "error");
    } finally {
      tagSave.disabled = false;
    }
  });

  function play(id, title, stream) {
    dialogTitle.textContent = title;
    video.src = stream;
    dialogConcepts.innerHTML = "";
    if (!dialog.open) dialog.showModal();
    video.play().catch(() => {});
    libraryTranscript.hidden = true;
    libraryTranscript.innerHTML = "";
    V.api(`/api/videos/${id}/text`).then((payload) => {
      const html = renderTranscript(payload);
      libraryTranscript.innerHTML = html || '<p class="muted">未识别到语音或画面文字</p>';
      libraryTranscript.hidden = false;
    }).catch(() => { libraryTranscript.hidden = true; });

    const token = ++similarToken;
    librarySimilar.innerHTML = '<p class="muted">加载中…</p>';
    V.loadSimilar(id).then((hits) => {
      if (token !== similarToken) return;
      similarHits = hits;
      librarySimilar.innerHTML = V.similarHtml(hits);
      librarySimilar.querySelectorAll("[data-index]").forEach((button) => {
        button.addEventListener("click", () => {
          const next = similarHits[Number(button.dataset.index)];
          if (next) play(next.video_id, next.title, next.stream_url);
        });
      });
    });
  }

  dialog.addEventListener("close", () => { video.pause(); video.removeAttribute("src"); video.load(); });

  let debounce = null;
  qInput.addEventListener("input", () => {
    clearTimeout(debounce);
    debounce = setTimeout(load, 240);
  });
  statusFilter.addEventListener("change", load);
  document.addEventListener("videos:changed", load);

  document.addEventListener("DOMContentLoaded", () => {
    load();
    setInterval(() => {
      if (!activeJobs.hidden) load();
    }, 4000);
  });
})();