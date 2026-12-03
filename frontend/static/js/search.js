/* 语义检索页：查询、结果渲染、可解释依据、反馈与播放。 */
(() => {
  "use strict";
  const V = window.VidScope;

  const form = document.getElementById("search-form");
  const input = document.getElementById("q");
  const grid = document.getElementById("result-grid");
  const stateEmpty = document.getElementById("state-empty");
  const head = document.getElementById("results-head");
  const title = document.getElementById("results-title");
  const sub = document.getElementById("results-sub");
  const badges = document.getElementById("result-badges");
  const conceptRow = document.getElementById("query-concepts");
  const modeSelect = document.getElementById("mode");
  const kSelect = document.getElementById("k");
  const alphaInput = document.getElementById("alpha");
  const alphaValue = document.getElementById("alpha-value");
  const playerDialog = document.getElementById("player-dialog");
  const player = document.getElementById("player");
  const playerTitle = document.getElementById("player-title");
  const playerConcepts = document.getElementById("player-concepts");
  const jumpBest = document.getElementById("jump-best");
  const playerExplain = document.getElementById("player-explain");
  const playerSimilar = document.getElementById("player-similar");

  let lastQuery = "";
  let similarHits = [];
  let similarToken = 0;
  let latestData = null;
  let bestSeek = 0;

  function skeleton(count = 8) {
    grid.innerHTML = Array.from({ length: count }, () => `
      <div class="skeleton">
        <div class="sk-thumb"></div>
        <div class="sk-line"></div>
        <div class="sk-line short"></div>
      </div>`).join("");
  }

  async function runSearch(query, pushState = true) {
    const q = (query || "").trim();
    if (!q) { input.focus(); return; }
    lastQuery = q;
    stateEmpty.hidden = true;
    head.hidden = false;
    title.textContent = `“${q}” 的检索结果`;
    sub.textContent = "正在检索…";
    badges.innerHTML = "";
    conceptRow.hidden = true;
    conceptRow.innerHTML = "";
    skeleton();
    document.getElementById("search-btn").disabled = true;

    const params = new URLSearchParams({ q, k: kSelect.value, mode: modeSelect.value });
    if (modeSelect.value === "two_stage") params.set("alpha", alphaInput.value);

    try {
      const data = await V.api(`/api/search?${params.toString()}`);
      latestData = data;
      render(data);
      if (pushState) {
        const url = new URL(window.location.href);
        url.searchParams.set("q", q);
        history.replaceState(null, "", url);
      }
    } catch (error) {
      grid.innerHTML = "";
      head.hidden = false;
      title.textContent = "检索失败";
      sub.textContent = error.message;
      if (error.status === 503) {
        sub.insertAdjacentHTML("afterend", '<p class="muted">首次使用请先导入视频，并在“系统”页确认本地模型已训练完成。</p>');
      }
      V.toast(error.message, "error");
    } finally {
      document.getElementById("search-btn").disabled = false;
    }
  }

  function render(data) {
    grid.innerHTML = "";
    const count = data.results.length;
    sub.textContent = count
      ? `${count} 个结果 · ${data.took_ms.toFixed(1)} ms · 候选 ${data.total_candidates} 段`
      : `没有找到匹配结果 · ${data.took_ms.toFixed(1)} ms`;
    const modeLabel = data.mode === "single" ? "单阶段" : `两阶段 · α=${data.alpha}`;
    badges.innerHTML = `
      <span class="badge">${modeLabel}</span>
      <span class="badge">索引 ${V.escapeHtml(data.index_version || "—")}</span>
      ${data.cached ? '<span class="badge badge-ok">缓存命中</span>' : ""}`;

    if (data.query_concepts.length) {
      conceptRow.hidden = false;
      conceptRow.innerHTML = `<span class="muted">查询理解：</span> ` +
        data.query_concepts.map((item) => V.chip(item.concept, item.score, "chip-accent")).join(" ");
    }

    if (data.notes && data.notes.length) {
      sub.textContent += " · " + data.notes.join("；");
    }

    if (!count) {
      grid.innerHTML = `
        <div class="state" style="grid-column:1/-1">
          <p>没有找到足够相关的结果。</p>
          <p class="muted">试试更具体的描述，或把“排序方式”切换为单阶段。</p>
        </div>`;
      return;
    }

    const top = Math.max(...data.results.map((item) => item.score), 0.0001);
    grid.innerHTML = data.results.map((hit, index) => card(hit, index, top)).join("");
    grid.querySelectorAll(".card").forEach((node) => {
      const id = node.dataset.id;
      const hit = data.results.find((item) => item.video_id === id);
      node.querySelector(".card-play").addEventListener("click", () => openPlayer(hit));
      node.querySelectorAll("[data-feedback]").forEach((button) => {
        button.addEventListener("click", () => sendFeedback(hit, button));
      });
    });
  }

  function card(hit, index, top) {
    const manual = (hit.manual_tags || []).slice(0, 3).map((id) => V.chip(id, null, "chip-accent")).join("");
    const textBadge = hit.text_score > 0.2 ? '<span class="chip chip-muted">标题匹配</span>' : "";
    const matched = manual || (hit.matched_concepts.length ? hit.matched_concepts : hit.concepts)
      .slice(0, 3).map((item) => V.chip(item.concept, null)).join("");
    const width = Math.max(6, Math.min(100, (hit.score / top) * 100));
    return `
      <article class="card" data-id="${V.escapeHtml(hit.video_id)}">
        <div class="card-thumb">
          <img src="${hit.thumb_url}" alt="${V.escapeHtml(hit.title)} 缩略图" loading="lazy">
          <span class="rank">${index + 1}</span>
          <span class="duration">${V.formatDuration(hit.duration_s)}</span>
          <button class="card-play" type="button" aria-label="播放 ${V.escapeHtml(hit.title)}"><span>▶</span></button>
        </div>
        <div class="card-body">
          <h3 class="card-title" title="${V.escapeHtml(hit.title)}">${V.escapeHtml(hit.title)}</h3>
          <div class="card-why">${manual ? '<span class="manual-badge">人工</span>' : ""}${textBadge}${matched || '<span class="chip chip-muted">语义相似</span>'}</div>
          <div class="card-score">
            <div class="score-bar"><i style="width:${width}%"></i></div>
            <span class="score-value">${hit.score.toFixed(3)}</span>
          </div>
          <div class="card-actions">
            <button class="btn btn-ghost" data-feedback="relevant" type="button" aria-pressed="false">相关</button>
            <button class="btn btn-ghost" data-feedback="irrelevant" type="button" aria-pressed="false">不相关</button>
          </div>
        </div>
      </article>`;
  }

  async function sendFeedback(hit, button) {
    const label = button.dataset.feedback;
    button.setAttribute("aria-pressed", "true");
    button.closest(".card").querySelectorAll("[data-feedback]").forEach((other) => {
      if (other !== button) other.setAttribute("aria-pressed", "false");
    });
    try {
      await V.api("/api/feedback", {
        method: "POST",
        body: JSON.stringify({ query: lastQuery, video_id: hit.video_id, label, rank: 0 }),
      });
      V.toast("反馈已记录，相同查询的排序会随之调整", "success");
    } catch (error) {
      V.toast(error.message, "error");
    }
  }

  function openPlayer(hit) {
    if (!hit) return;
    bestSeek = hit.best_time_s || 0;
    player.src = hit.stream_url;
    playerTitle.textContent = hit.title;
    playerConcepts.innerHTML = (hit.concepts || []).map((item) => V.chip(item.concept, item.score)).join("");
    playerExplain.innerHTML = V.renderExplain(hit);
    jumpBest.hidden = !(bestSeek > 0.2);
    jumpBest.textContent = `跳到最佳匹配 ${bestSeek.toFixed(1)}s`;
    if (!playerDialog.open) playerDialog.showModal();
    player.play().catch(() => {});

    const token = ++similarToken;
    playerSimilar.innerHTML = '<p class="muted">加载中…</p>';
    V.loadSimilar(hit.video_id).then((hits) => {
      if (token !== similarToken) return;
      similarHits = hits;
      playerSimilar.innerHTML = V.similarHtml(hits);
      playerSimilar.querySelectorAll("[data-index]").forEach((button) => {
        button.addEventListener("click", () => {
          const next = similarHits[Number(button.dataset.index)];
          if (next) openPlayer(next);
        });
      });
    });
  }

  function initExamples() {
    V.api("/api/system/examples").then((data) => {
      const box = document.getElementById("example-chips");
      const items = data.groups.flatMap((group) => group.items).slice(0, 6);
      box.innerHTML = items.map((item) => `
        <button type="button" class="chip" data-query="${V.escapeHtml(item.zh)}">
          ${V.escapeHtml(item.zh)}<span class="chip-score">${V.escapeHtml(item.en)}</span>
        </button>`).join("");
      box.querySelectorAll("[data-query]").forEach((button) => {
        button.addEventListener("click", () => {
          input.value = button.dataset.query;
          runSearch(button.dataset.query);
        });
      });
    }).catch(() => {});
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    runSearch(input.value);
  });
  alphaInput.addEventListener("input", () => { alphaValue.textContent = Number(alphaInput.value).toFixed(2); });
  document.addEventListener("keydown", (event) => {
    if (event.key === "/" && document.activeElement !== input) {
      event.preventDefault();
      input.focus();
    }
    if (event.key === "Escape" && playerDialog.open) playerDialog.close();
  });
  jumpBest.addEventListener("click", () => {
    if (player) { player.currentTime = Math.max(0, bestSeek - 0.3); player.play().catch(() => {}); }
  });
  playerDialog.addEventListener("close", () => { player.pause(); player.removeAttribute("src"); player.load(); });

  document.addEventListener("DOMContentLoaded", () => {
    initExamples();
    const initial = new URLSearchParams(window.location.search).get("q");
    if (initial) { input.value = initial; runSearch(initial, false); }
    input.focus();
  });
})();