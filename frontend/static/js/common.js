/* 公共工具：API 封装、概念词典、提示、上传与健康状态。无第三方依赖。 */
(() => {
  "use strict";

  const concepts = new Map();
  let conceptsLoaded = false;

  async function api(path, options = {}) {
    const headers = { Accept: "application/json", ...(options.headers || {}) };
    if (options.body && !(options.body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
    }
    const response = await fetch(path, { ...options, headers });
    const type = response.headers.get("content-type") || "";
    const data = type.includes("application/json") ? await response.json() : await response.text();
    if (!response.ok) {
      const message = (data && data.error && data.error.message) || `请求失败（${response.status}）`;
      const error = new Error(message);
      error.status = response.status;
      error.detail = data;
      throw error;
    }
    return data;
  }

  async function loadConcepts() {
    if (conceptsLoaded) return concepts;
    try {
      const items = await api("/api/system/concepts");
      items.forEach((item) => concepts.set(item.id, item));
      conceptsLoaded = true;
    } catch (error) {
      console.warn("概念词典加载失败", error);
    }
    return concepts;
  }

  function conceptInfo(id) {
    return concepts.get(id) || { id, label_zh: id, label_en: id, color: "#64748b" };
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function chip(id, score, extraClass = "") {
    const info = conceptInfo(id);
    const pct = typeof score === "number" ? `<span class="chip-score">${(score * 100).toFixed(0)}%</span>` : "";
    return `<span class="chip ${extraClass}" title="${escapeHtml(info.description || info.label_en)}">
      <strong>${escapeHtml(info.label_zh)}</strong>${pct}</span>`;
  }

  function formatDuration(seconds) {
    const total = Math.max(0, Math.round(Number(seconds) || 0));
    const m = Math.floor(total / 60);
    const s = total % 60;
    return m > 0 ? `${m}:${String(s).padStart(2, "0")}` : `${s}s`;
  }

  function formatBytes(bytes) {
    const value = Number(bytes) || 0;
    if (value < 1024) return `${value} B`;
    if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
    if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`;
    return `${(value / 1024 / 1024 / 1024).toFixed(2)} GB`;
  }

  function formatTime(iso) {
    if (!iso) return "—";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return iso;
    return date.toLocaleString("zh-CN", { hour12: false, month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  }

  let toastTimer = null;
  function toast(message, kind = "") {
    const node = document.getElementById("toast");
    if (!node) return;
    node.textContent = message;
    node.className = `toast show ${kind ? "toast-" + kind : ""}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { node.className = "toast"; }, 3600);
  }

  // ------------------------------------------------------------- 解释与相似
  const SIGNAL_LABELS = {
    coarse: "视觉粗排",
    fine: "帧级精排",
    title: "标题匹配",
    manual: "人工标签",
    clip: "CLIP 语义",
  };

  function renderExplain(hit) {
    if (!hit) return "";
    const reasons = (hit.reasons || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("");
    const signals = (hit.signals || [])
      .filter((item) => item.name !== "final" && item.value > 0.001)
      .map((item) => {
        const label = SIGNAL_LABELS[item.name] || item.name;
        const width = Math.max(2, Math.min(100, item.value * 100));
        return `<div class="signal-row">
          <span>${escapeHtml(label)}</span>
          <div class="signal-bar"><i style="width:${width}%"></i></div>
          <em>${item.value.toFixed(2)}</em>
        </div>`;
      })
      .join("");
    if (!reasons && !signals) return "";
    return `<div class="explain-grid">
      <div class="explain-reasons"><strong>为什么是它</strong><ul>${reasons || "<li>语义相似</li>"}</ul></div>
      <div class="explain-signals"><strong>分数来源</strong>${signals}</div>
    </div>`;
  }

  async function loadSimilar(videoId, k = 6) {
    try {
      return await api(`/api/videos/${encodeURIComponent(videoId)}/similar?k=${k}`);
    } catch (error) {
      return [];
    }
  }

  function similarHtml(hits) {
    if (!hits || !hits.length) return '<p class="muted">没有找到相似视频</p>';
    return hits.map((hit, index) => `
      <button class="similar-item" type="button" data-index="${index}" title="${escapeHtml(hit.title)}">
        <img src="${hit.thumb_url}" alt="${escapeHtml(hit.title)}" loading="lazy">
        <span>${escapeHtml(hit.title)}</span>
        <em>相似 #${index + 1}</em>
      </button>`).join("");
  }

  // ------------------------------------------------------------- 健康状态
  async function refreshHealth() {
    const pill = document.getElementById("health-pill");
    if (!pill) return;
    try {
      const health = await api("/api/system/health");
      const text = pill.querySelector(".pill-text");
      pill.classList.remove("pill-ok", "pill-warn", "pill-down", "pill-muted");
      if (health.ready) {
        pill.classList.add("pill-ok");
        if (text) text.textContent = "系统就绪";
      } else if (health.status === "down") {
        pill.classList.add("pill-down");
        if (text) text.textContent = "服务异常";
      } else {
        pill.classList.add("pill-warn");
        if (text) text.textContent = "待训练 / 降级";
      }
      pill.title = JSON.stringify(health.checks, null, 2).slice(0, 1200);
      return health;
    } catch (error) {
      pill.classList.remove("pill-ok", "pill-warn");
      pill.classList.add("pill-down");
      const text = pill.querySelector(".pill-text");
      if (text) text.textContent = "连接失败";
      return null;
    }
  }

  // ------------------------------------------------------------- 上传
  function initUpload() {
    const dialog = document.getElementById("upload-dialog");
    const dropzone = document.getElementById("dropzone");
    const input = document.getElementById("file-input");
    const jobsBox = document.getElementById("upload-jobs");
    if (!dialog || !dropzone || !input) return;

    document.querySelectorAll("#open-upload, #open-upload-2").forEach((button) => {
      button.addEventListener("click", () => dialog.showModal());
    });

    ["dragenter", "dragover"].forEach((name) => {
      dropzone.addEventListener(name, (event) => {
        event.preventDefault();
        dropzone.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach((name) => {
      dropzone.addEventListener(name, (event) => {
        event.preventDefault();
        dropzone.classList.remove("dragover");
      });
    });
    dropzone.addEventListener("drop", (event) => {
      const files = Array.from(event.dataTransfer.files || []);
      if (files.length) uploadFiles(files, jobsBox);
    });
    input.addEventListener("change", () => {
      const files = Array.from(input.files || []);
      if (files.length) uploadFiles(files, jobsBox);
      input.value = "";
    });
  }

  async function uploadFiles(files, jobsBox) {
    for (const file of files) {
      if (file.size > 200 * 1024 * 1024) {
        toast(`${file.name} 超过 200MB 上限`, "error");
        continue;
      }
      const item = document.createElement("li");
      item.className = "job-item";
      item.innerHTML = `
        <div class="job-item-top">
          <span class="job-name">${escapeHtml(file.name)}</span>
          <span class="job-status">上传中…</span>
        </div>
        <div class="progress"><i style="width:2%"></i></div>`;
      jobsBox.prepend(item);

      const form = new FormData();
      form.append("file", file);
      try {
        const result = await api("/api/videos", { method: "POST", body: form });
        const status = item.querySelector(".job-status");
        if (result.deduplicated) {
          if (status) status.textContent = "已存在，复用";
          item.querySelector(".progress i").style.width = "100%";
          toast("视频已存在，已复用原索引", "success");
        } else {
          if (status) status.textContent = "排队中";
          pollJob(result.job_id, item);
        }
      } catch (error) {
        const status = item.querySelector(".job-status");
        if (status) status.textContent = "失败";
        item.insertAdjacentHTML("beforeend", `<div class="job-error">${escapeHtml(error.message)}</div>`);
        toast(error.message, "error");
      }
    }
  }

  async function pollJob(jobId, item) {
    let stopped = false;
    const tick = async () => {
      if (stopped) return;
      try {
        const job = await api(`/api/jobs/${jobId}`);
        const status = item.querySelector(".job-status");
        const bar = item.querySelector(".progress i");
        if (status) status.textContent = jobLabel(job.status);
        if (bar) bar.style.width = `${Math.round((job.progress || 0) * 100)}%`;
        if (job.status === "DONE") {
          stopped = true;
          if (status) status.textContent = "完成";
          document.dispatchEvent(new CustomEvent("videos:changed"));
          toast("视频已入库，可以检索了", "success");
          return;
        }
        if (job.status === "FAILED") {
          stopped = true;
          item.insertAdjacentHTML("beforeend", `<div class="job-error">${escapeHtml(job.error || "处理失败")}</div>`);
          return;
        }
        if (job.status === "CANCELLED") { stopped = true; return; }
        setTimeout(tick, 900);
      } catch (error) {
        stopped = true;
      }
    };
    tick();
  }

  function jobLabel(status) {
    return { QUEUED: "排队中", RUNNING: "处理中", DONE: "完成", FAILED: "失败", CANCELLED: "已取消" }[status] || status;
  }

  document.addEventListener("DOMContentLoaded", () => {
    initUpload();
    refreshHealth();
    setInterval(refreshHealth, 20000);
    loadConcepts();
  });

  window.VidScope = {
    api, loadConcepts, conceptInfo, escapeHtml, chip, formatDuration, formatBytes, formatTime,
    toast, refreshHealth, jobLabel, renderExplain, loadSimilar, similarHtml,
  };
})();