/* 系统页：把质量属性变成可观测指标。 */
(() => {
  "use strict";
  const V = window.VidScope;

  async function load() {
    try {
      const [health, stats, jobs, audit, concepts] = await Promise.all([
        V.api("/api/system/health"),
        V.api("/api/system/stats"),
        V.api("/api/jobs?limit=8"),
        V.api("/api/system/audit?limit=8"),
        V.api("/api/system/concepts"),
      ]);
      renderHealth(health, stats);
      renderPerf(stats);
      renderEnergy(stats);
      renderIndex(stats);
      renderSecurity(stats);
      renderConcepts(concepts);
      renderJobs(jobs.items);
      renderAudit(audit.items);
    } catch (error) {
      V.toast(error.message, "error");
    }
  }

  function card(label, value, note, tone = "") {
    return `<article class="stat-card ${tone}">
      <div class="stat-label">${label}</div>
      <div class="stat-value">${value}</div>
      <div class="stat-note">${note}</div>
    </article>`;
  }

  function renderHealth(health, stats) {
    const box = document.getElementById("health-cards");
    const tone = health.ready ? "stat-ok" : (health.status === "down" ? "stat-down" : "stat-warn");
    const label = health.ready ? "正常" : (health.status === "down" ? "异常" : "降级");
    const queue = stats.jobs || {};
    const depth = (queue.QUEUED || 0) + (queue.RUNNING || 0);
    box.innerHTML = [
      card("整体状态", label, `运行 ${health.uptime_s.toFixed(0)} 秒`, tone),
      card("可检索视频", String(stats.index.videos || 0), `索引 ${stats.index.version || "未构建"}`),
      card("语义模型", stats.model.ready === false ? "未就绪" : "已加载", stats.model.version ? `训练于 ${V.formatTime(stats.model.trained_at)}` : (stats.model.error || "本地双编码器")),
      card("任务队列", String(depth), `进行中 ${queue.RUNNING || 0} · 排队 ${queue.QUEUED || 0}`),
    ].join("");
  }

  function row(key, value) {
    return `<div class="metric-row"><span class="k">${key}</span><span class="v">${value}</span></div>`;
  }

  function renderPerf(stats) {
    const latency = stats.metrics.histograms.search_latency_seconds;
    const cache = stats.metrics.counters.search_cache_hits || 0;
    const total = stats.metrics.counters.search_total || 0;
    const hitRate = total ? (cache / total) * 100 : 0;
    document.getElementById("perf-rows").innerHTML = [
      row("检索 P50", latency && latency.count ? `${(latency.p50 * 1000).toFixed(1)} ms` : "—"),
      row("检索 P95", latency && latency.count ? `${(latency.p95 * 1000).toFixed(1)} ms` : "—"),
      row("检索次数", String(total)),
      row("查询缓存命中率", `${hitRate.toFixed(1)}%`),
      row("已索引视频", String(stats.index.videos || 0)),
    ].join("");
  }

  function renderEnergy(stats) {
    const energy = stats.energy || {};
    document.getElementById("energy-rows").innerHTML = [
      row("累计检索 CPU 时间", `${(energy.cpu_seconds || 0).toFixed(2)} s`),
      row("估算能耗", `${(energy.estimated_joules || 0).toFixed(2)} J`),
      row("上次索引构建", `${(energy.index_build_ms || 0).toFixed(1)} ms`),
      row("模型体积", V.formatBytes(energy.model_bytes || 0)),
      row("每视频抽帧", String(energy.frames_per_video || "—")),
    ].join("");
  }

  function renderIndex(stats) {
    const index = stats.index || {};
    document.getElementById("index-rows").innerHTML = [
      row("索引版本", V.escapeHtml(index.version || "—")),
      row("向量维度", String(index.dim || "—")),
      row("已索引视频", String(index.videos || 0)),
      row("检索后端", (index.backends || []).join(", ") || "—"),
      row("模型概念数", String(stats.model.concepts || "—")),
      row("训练样本", String(stats.model.n_videos || "—")),
      row("标题信号权重", String(stats.config?.text_signal_weight ?? "—")),
      row("人工标签权重", String(stats.config?.manual_tag_weight ?? "—")),
      row("CLIP 信号权重", String(stats.config?.clip_signal_weight ?? "—")),
    ].join("");
  }

  function renderSecurity(stats) {
    const config = stats.config || {};
    document.getElementById("security-rows").innerHTML = [
      row("写操作鉴权", config.api_key_enabled ? "已启用（X-API-Key）" : "未启用（本机演示）"),
      row("上传大小上限", `${config.max_upload_mb || 200} MB`),
      row("检索限流", `${config.rate_search_per_min || 120} 次/分钟/IP`),
      row("上传限流", `${config.rate_upload_per_min || 10} 次/分钟/IP`),
      row("安全响应头", "CSP / nosniff / DENY"),
      row("隔离区", "失败文件自动隔离"),
    ].join("");
  }

  function renderConcepts(concepts) {
    const box = document.getElementById("concept-cloud");
    box.innerHTML = concepts
      .filter((item) => (item.parents || []).length === 0 || item.aliases.length > 0)
      .map((item) => `<span class="chip" title="${V.escapeHtml(item.description || "")}">
        <strong style="color:${item.color}">${V.escapeHtml(item.label_zh)}</strong></span>`)
      .join("");
  }

  function renderJobs(items) {
    const body = document.querySelector("#job-table tbody");
    body.innerHTML = items.length ? items.map((job) => `
      <tr>
        <td>${V.escapeHtml(job.id)}</td>
        <td>${V.escapeHtml(job.video_id || "—")}</td>
        <td>${V.jobLabel(job.status)}</td>
        <td>${Math.round(job.progress * 100)}%</td>
        <td>${job.attempts}/${job.max_attempts}</td>
        <td>${V.formatTime(job.updated_at)}</td>
      </tr>`).join("") : '<tr><td colspan="6" class="muted">暂无任务</td></tr>';
  }

  function renderAudit(items) {
    const body = document.querySelector("#audit-table tbody");
    body.innerHTML = items.length ? items.map((row) => `
      <tr>
        <td>${V.formatTime(row.ts)}</td>
        <td>${V.escapeHtml(row.actor)}</td>
        <td>${V.escapeHtml(row.action)}</td>
        <td>${V.escapeHtml(row.target)}</td>
        <td class="wrap">${V.escapeHtml(row.detail)}</td>
      </tr>`).join("") : '<tr><td colspan="5" class="muted">暂无审计记录</td></tr>';
  }

  document.getElementById("refresh").addEventListener("click", () => { load().then(() => V.toast("已刷新")); });
  document.getElementById("reindex").addEventListener("click", async () => {
    try {
      const result = await V.api("/api/system/maintenance/reindex", { method: "POST" });
      V.toast(`索引已重建：${result.videos} 段视频`, "success");
      load();
    } catch (error) {
      V.toast(error.message + (error.status === 401 ? "（请在请求头提供 X-API-Key）" : ""), "error");
    }
  });

  document.addEventListener("DOMContentLoaded", () => {
    load();
    setInterval(load, 6000);
  });
})();