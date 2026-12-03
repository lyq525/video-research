#!/usr/bin/env python3
"""检索质量、延迟与能耗评测（实验 A / B / C）。

输出：
    experiments/results/eval.json     原始指标
    experiments/results/eval.md       报告用表格
    experiments/figures/*.png         图表

指标口径与课程方案一致：
- Recall@K：Top-K 中找回的相关视频比例（每个概念 3 段视频）；
- Hit@1 / MRR / mAP@10；
- 延迟区分首次检索与缓存命中，并单独统计 CPU 时间作为能耗代理。
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.container import build_container  # noqa: E402
from backend.services.metadata import encode_title  # noqa: E402
from backend.services.retrieval import CPU_WATTS  # noqa: E402

RESULTS = ROOT / "experiments" / "results"
FIGURES = ROOT / "experiments" / "figures"
ALPHAS = [0.15, 0.3, 0.45, 0.55, 0.65, 0.8, 0.9]


def load_queries() -> list[dict]:
    payload = json.loads((ROOT / "experiments" / "queries.json").read_text(encoding="utf-8"))
    return payload["queries"]


def evaluate_config(
    container,
    queries,
    labels,
    *,
    mode: str,
    alpha: float,
    candidate_k: int | None = None,
    text_weight: float | None = None,
    clip_weight: float | None = None,
):
    settings = container.settings
    retrieval = container.retrieval
    overrides = {}
    if candidate_k is not None:
        overrides["candidate_k"] = candidate_k
    if text_weight is not None:
        overrides["text_signal_weight"] = text_weight
    if clip_weight is not None:
        overrides["clip_signal_weight"] = clip_weight
    if overrides:
        from backend.services.retrieval import RetrievalService

        retrieval = RetrievalService(
            settings.with_overrides(**overrides),
            container.videos, container.feedback, container.index, container.provider, container.lexicon,
            container.clip_signal,
        )
    per_query = []
    for item in queries:
        relevant = {vid for vid, label in labels.items() if label in item["relevant"]}
        if not relevant:
            continue
        calls = []
        cpu_calls = []
        hit_ids: list[str] = []
        for _ in range(3):
            cpu_start = time.process_time()
            outcome = retrieval.search(
                item["query"], k=10, mode=mode, alpha=alpha if mode == "two_stage" else 1.0, use_cache=False
            )
            cpu_calls.append(time.process_time() - cpu_start)
            calls.append(outcome.took_ms)
            hit_ids = [hit.video_id for hit in outcome.hits]
        rec = recall_at(hit_ids, relevant, 10)
        per_query.append(
            {
                "query": item["query"],
                "lang": item["lang"],
                "relevant": sorted(relevant),
                "hits": hit_ids,
                "hit@1": 1.0 if hit_ids and hit_ids[0] in relevant else 0.0,
                "hit@5": 1.0 if set(hit_ids[:5]) & relevant else 0.0,
                "recall@1": recall_at(hit_ids, relevant, 1),
                "recall@5": recall_at(hit_ids, relevant, 5),
                "recall@10": rec,
                "mrr": mrr(hit_ids, relevant),
                "ap@10": average_precision(hit_ids, relevant, 10),
                "latency_ms": statistics.median(calls),
                "p95_latency_ms": quantile(calls, 0.95),
                "cpu_ms": statistics.median(cpu_calls) * 1000,
            }
        )
    summary = aggregate(per_query)
    summary.update(
        {
            "mode": mode,
            "alpha": round(alpha, 3),
            "candidate_k": candidate_k if candidate_k is not None else settings.candidate_k,
            "text_weight": text_weight if text_weight is not None else settings.text_signal_weight,
            "clip_weight": clip_weight if clip_weight is not None else settings.clip_signal_weight,
            "queries": len(per_query),
            "energy_joules_per_query": round(summary["cpu_ms"] / 1000 * CPU_WATTS, 5),
        }
    )
    return summary, per_query


def recall_at(ranked: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    return len(set(ranked[:k]) & relevant) / len(relevant)


def mrr(ranked: list[str], relevant: set[str]) -> float:
    for index, vid in enumerate(ranked, start=1):
        if vid in relevant:
            return 1.0 / index
    return 0.0


def average_precision(ranked: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    hits = 0
    score = 0.0
    for index, vid in enumerate(ranked[:k], start=1):
        if vid in relevant:
            hits += 1
            score += hits / index
    return score / min(len(relevant), k)


def quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, int(np.ceil(q * len(ordered))) - 1))
    return ordered[index]


def aggregate(rows: list[dict]) -> dict:
    keys = ["hit@1", "hit@5", "recall@1", "recall@5", "recall@10", "mrr", "ap@10", "latency_ms", "p95_latency_ms", "cpu_ms"]
    out = {}
    for key in keys:
        values = [row[key] for row in rows if key in row]
        if values:
            out[key] = round(float(np.mean(values)), 4)
    return out


def vectorization_experiment(container) -> dict:
    bundle = container.index.get_bundle()
    if bundle is None or bundle.size == 0:
        return {}
    query = np.random.default_rng(7).random(bundle.dim).astype(np.float32)
    query /= np.linalg.norm(query)
    matrix = bundle.video_vecs

    start = time.perf_counter()
    for _ in range(500):
        _ = matrix @ query
    vectorized = (time.perf_counter() - start) / 500

    start = time.perf_counter()
    for _ in range(50):
        _ = [float(np.dot(matrix[i], query)) for i in range(matrix.shape[0])]
    looped = (time.perf_counter() - start) / 50
    return {
        "videos": bundle.size,
        "dim": bundle.dim,
        "numpy_matrix_ms": round(vectorized * 1000, 4),
        "python_loop_ms": round(looped * 1000, 4),
        "speedup_x": round(looped / max(vectorized, 1e-9), 2),
        "faiss_available": _faiss_available(),
    }


def _faiss_available() -> bool:
    try:
        import faiss  # noqa: F401

        return True
    except Exception:
        return False


def heldout_cross_validation(
    queries: list[dict],
    settings,
    *,
    folds: int = 5,
    text_weight: float = 0.2,
    clip_weight: float = 0.8,
) -> dict:
    """严格留出评估：训练与测试视频不重叠。

    返回三个变体：纯视觉 / 视觉+标题 / 视觉+标题+CLIP。
    """
    from backend.encoder.trainer import (
        concept_targets, fit_pca, fit_ridge, softmax_rows, video_embedding,
    )
    from backend.encoder.text import Lexicon
    from backend.repository.db import Database
    from backend.repository.videos import VideoRepository

    lexicon = Lexicon(settings.lexicon_path)
    concept_ids = lexicon.concept_ids
    videos = VideoRepository(Database(settings.db_path)).all_ready()
    items = []
    for video in videos:
        path = settings.features_dir / f"{video.id}.npz"
        if not video.label or not path.exists():
            continue
        with np.load(path, allow_pickle=False) as data:
            items.append(
                (video.id, video.label, np.asarray(data["frames"], dtype=np.float32), video.title)
            )
    if len(items) < 10:
        return {"skipped": "not enough labeled videos"}

    clip_map: dict[str, np.ndarray] = {}
    clip_path = settings.data_dir / "clip" / "index.npz"
    if clip_path.exists():
        with np.load(clip_path, allow_pickle=False) as data:
            for video_id, vector in zip(data["video_ids"].tolist(), data["video_vecs"]):
                clip_map[str(video_id)] = np.asarray(vector, dtype=np.float32)
    clip_available = bool(clip_map)
    clip_matrix = np.stack(
        [clip_map.get(item[0], np.zeros((512,), dtype=np.float32)) for item in items]
    ).astype(np.float32)

    encoder = build_container(settings).provider.require()
    query_vectors = [(q, encoder.encode_query(q["query"]).vector) for q in queries]

    rng = np.random.default_rng(20260101)
    split = np.array_split(rng.permutation(len(items)), folds)
    variants = {
        "visual": (0.0, 0.0),
        "title": (text_weight, 0.0),
        "deployed": (text_weight, clip_weight),
    }
    per_variant: dict[str, list[dict]] = {name: [] for name in variants}
    for fold_index, test_index in enumerate(split):
        train_idx = [i for i in range(len(items)) if i not in set(int(x) for x in test_index)]
        test_idx = [int(x) for x in test_index]
        train = [items[i] for i in train_idx]
        test = [items[i] for i in test_idx]
        frames = np.concatenate([item[2] for item in train], axis=0)
        mean, components = fit_pca(frames, 128)
        X_train = np.stack([video_embedding(item[2], mean, components) for item in train]).astype(np.float32)
        Y_train = np.stack([concept_targets(lexicon, concept_ids, item[1]) for item in train]).astype(np.float32)
        W = fit_ridge(X_train, Y_train, 1.0)
        X_test = np.stack([video_embedding(item[2], mean, components) for item in test]).astype(np.float32)
        V = softmax_rows(X_test @ W, 0.12)
        T = np.stack([encode_title(encoder, item[3], len(concept_ids)) for item in test]).astype(np.float32)
        if clip_available:
            Wc = fit_ridge(clip_matrix[train_idx], Y_train, 1.0)
            Vc = softmax_rows(clip_matrix[test_idx] @ Wc, 0.12)
        else:
            Vc = np.zeros_like(V)
        labels = [item[1] for item in test]
        for item, qvec in query_vectors:
            relevant = {i for i, label in enumerate(labels) if label in item["relevant"]}
            if not relevant:
                continue
            for name, (wt, wc) in variants.items():
                scores = V @ qvec + wt * (T @ qvec) + wc * (Vc @ qvec)
                ranked = list(np.argsort(-scores))
                first = next((i + 1 for i, idx in enumerate(ranked) if idx in relevant), 999)
                per_variant[name].append(
                    {
                        "fold": fold_index,
                        "query": item["query"],
                        "hit@1": 1.0 if ranked[0] in relevant else 0.0,
                        "recall@5": len(set(ranked[:5]) & relevant) / len(relevant),
                        "mrr": 1.0 / first if first < 999 else 0.0,
                        "ap@10": average_precision([str(i) for i in ranked], {str(i) for i in relevant}, 10),
                    }
                )
    output = {}
    for name, rows in per_variant.items():
        summary = aggregate(rows)
        summary["queries"] = len(rows)
        summary["folds"] = folds
        summary["videos"] = len(items)
        summary["text_weight"] = text_weight
        summary["clip_weight"] = clip_weight if name == "deployed" else 0.0
        summary["note"] = "5 折交叉，训练/测试视频不重叠；此指标用于衡量对未见过视频的泛化能力"
        output[name] = summary
    return output


def ingest_stats(container) -> dict:
    batch = RESULTS / "ingest.json"
    if batch.exists():
        payload = json.loads(batch.read_text(encoding="utf-8"))
        return {
            "completed_jobs": payload.get("videos", 0),
            "mean_ms": payload.get("mean_ms", 0),
            "p95_ms": payload.get("p95_ms", 0),
            "jobs": payload.get("videos", 0),
            "source": "batch-import",
        }
    jobs = container.jobs_repo.list(limit=500)
    durations = [
        job.result.get("elapsed_ms") for job in jobs if job.status.value == "DONE" and job.result.get("elapsed_ms")
    ]
    return {
        "completed_jobs": len(durations),
        "mean_ms": round(float(np.mean(durations)), 1) if durations else 0,
        "p95_ms": round(quantile(durations, 0.95), 1) if durations else 0,
        "jobs": len(jobs),
    }


def write_report(payload: dict, per_query_best: list[dict]) -> None:
    lines = ["# 检索评测报告", "", "> 由 `scripts/evaluate.py` 自动生成。", ""]
    lines += ["## 1. 检索质量（实验 A）", "", "| 配置 | Hit@1 | Hit@5 | Recall@5 | mAP@10 | MRR | 延迟 P50 (ms) | 延迟 P95 (ms) | CPU (ms) | 能耗 (J/次) |", "|---|---|---|---|---|---|---|---|---|---|"]
    for config in payload["configs"]:
        lines.append(
            f"| {config['label']} | {config['hit@1']:.3f} | {config['hit@5']:.3f} | {config['recall@5']:.3f} | "
            f"{config['ap@10']:.3f} | {config['mrr']:.3f} | {config['latency_ms']:.2f} | {config['p95_latency_ms']:.2f} | "
            f"{config['cpu_ms']:.2f} | {config['energy_joules_per_query']:.3f} |"
        )
    lines += ["", "## 1b. 留出评估（5 折交叉，训练/测试视频不重叠）", "", "| 配置 | Hit@1 | Recall@5 | mAP@10 | MRR |", "|---|---|---|---|---|"]
    variants = payload.get("heldout_variants", {})
    for key, label in (("visual", "纯视觉"), ("title", "视觉 + 标题"), ("deployed", "视觉 + 标题 + CLIP")):
        held = variants.get(key, {})
        if held and "hit@1" in held:
            lines.append(
                f"| {label} | {held['hit@1']:.3f} | {held['recall@5']:.3f} | {held['ap@10']:.3f} | {held['mrr']:.3f} |"
            )
    lines += [
        "",
        "> 注：第 1 节为部署模型在已见语料上的表现，只能视为上界；第 1b 节才是对未见视频的泛化估计。",
        "> 标题信号使用视频标题（不读标签）；Mixkit 的标题较具描述性，因此这里的收益是元数据质量较好时的上界。",
        "> CLIP 使用图像塔 + 在每折训练集上拟合的线性概念投影；不读取测试视频标签。",
    ]
    lines += ["", "## 2. 融合系数 α 的影响", "", "| α | Hit@1 | Recall@5 | mAP@10 | 延迟 P50 (ms) |", "|---|---|---|---|---|"]
    for row in payload["alpha_sweep"]:
        lines.append(
            f"| {row['alpha']:.2f} | {row['hit@1']:.3f} | {row['recall@5']:.3f} | {row['ap@10']:.3f} | {row['latency_ms']:.2f} |"
        )
    lines += ["", "## 3. 候选集大小的能耗/质量权衡（实验 D）", "", "| 候选数 | Hit@1 | Recall@5 | 延迟 P50 (ms) | CPU (ms) | 能耗 (J/次) |", "|---|---|---|---|---|---|"]
    for row in payload["candidate_sweep"]:
        lines.append(
            f"| {row['candidate_k']} | {row['hit@1']:.3f} | {row['recall@5']:.3f} | {row['latency_ms']:.2f} | "
            f"{row['cpu_ms']:.2f} | {row['energy_joules_per_query']:.3f} |"
        )
    lines += ["", "## 4. 向量化与视频处理（实验 B / C）", "", f"- NumPy 矩阵内积：{payload['vectorization'].get('numpy_matrix_ms')} ms / 次（{payload['vectorization'].get('videos')} 段视频）", f"- Python 逐条循环：{payload['vectorization'].get('python_loop_ms')} ms / 次，加速比 {payload['vectorization'].get('speedup_x')}×", f"- FAISS 是否安装：{payload['vectorization'].get('faiss_available')}", f"- 离线入库（抽帧+特征+索引）平均 {payload['ingest']['mean_ms']} ms/段，P95 {payload['ingest']['p95_ms']} ms", "", "## 5. 说明", "", "- 语料为 Mixkit 免费素材，共 " + str(payload["corpus"]["videos"]) + " 段，" + str(payload["corpus"]["concepts"]) + " 个概念；每个概念 3–6 段。", "- 评测查询为手写中英文描述，相关视频按标签判定。", "- 延迟为进程内计时，不含网络与浏览器渲染。",
        f"- 标题信号权重：{payload.get('text_weight', 0)}；设为 0 即退化为纯视觉检索。",
        "- 标题信号在索引构建时预计算，查询只增加一次 N×C 矩阵乘。",
        f"- CLIP 信号权重：{payload.get('clip_weight', 0)}；投影离线训练，查询只增加一次 N×C 内积。",
        ""]
    (RESULTS / "eval.md").write_text("\n".join(lines), encoding="utf-8")

    details = ["# 最佳配置逐查询结果", "", "| 查询 | Hit@1 | Recall@10 | 首个相关排名 | Top-3 |", "|---|---|---|---|---|"]
    for row in per_query_best:
        first = next((i + 1 for i, vid in enumerate(row["hits"]) if vid in row["relevant"]), "—")
        details.append(f"| {row['query']} | {row['hit@1']:.0f} | {row['recall@10']:.2f} | {first} | {', '.join(row['hits'][:3])} |")
    (RESULTS / "eval_details.md").write_text("\n".join(details), encoding="utf-8")


def make_figures(payload: dict) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    FIGURES.mkdir(parents=True, exist_ok=True)
    configs = payload["configs"]
    labels = [c.get("short", c["label"]) for c in configs]
    metrics = ["hit@1", "recall@5", "ap@10", "mrr"]
    values = {m: [c[m] for c in configs] for m in metrics}
    fig, ax = plt.subplots(figsize=(7.2, 4.0), dpi=160)
    width = 0.18
    for offset, metric in enumerate(metrics):
        ax.bar(np.arange(len(labels)) + offset * width, values[metric], width, label=metric)
    ax.set_xticks(np.arange(len(labels)) + width * 1.5)
    ax.set_xticklabels(labels, rotation=15, ha="right")
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("score")
    ax.set_title("Visual-only vs hybrid (title signal) retrieval")
    ax.legend(frameon=False, ncol=4, fontsize=8)
    fig.tight_layout()
    fig.savefig(FIGURES / "quality_by_mode.png")
    plt.close(fig)

    sweep = payload["alpha_sweep"]
    fig, ax1 = plt.subplots(figsize=(7.2, 4.0), dpi=160)
    ax1.plot([r["alpha"] for r in sweep], [r["hit@1"] for r in sweep], marker="o", label="Hit@1")
    ax1.plot([r["alpha"] for r in sweep], [r["recall@5"] for r in sweep], marker="s", label="Recall@5")
    ax1.set_xlabel("alpha (coarse weight)")
    ax1.set_ylabel("quality")
    ax1.set_ylim(0, 1.05)
    ax2 = ax1.twinx()
    ax2.plot([r["alpha"] for r in sweep], [r["latency_ms"] for r in sweep], color="#94a3b8", linestyle="--", marker="^", label="latency")
    ax2.set_ylabel("latency (ms)")
    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, frameon=False, fontsize=8, loc="lower right")
    ax1.set_title("Fusion weight alpha: quality vs latency")
    fig.tight_layout()
    fig.savefig(FIGURES / "alpha_sweep.png")
    plt.close(fig)

    candidates = payload["candidate_sweep"]
    fig, ax1 = plt.subplots(figsize=(7.2, 4.0), dpi=160)
    ax1.plot([r["candidate_k"] for r in candidates], [r["recall@5"] for r in candidates], marker="o", label="Recall@5")
    ax1.set_xlabel("candidate_k")
    ax1.set_ylabel("Recall@5")
    ax2 = ax1.twinx()
    ax2.plot([r["candidate_k"] for r in candidates], [r["cpu_ms"] for r in candidates], color="#f97316", marker="s", label="CPU ms")
    ax2.set_ylabel("CPU ms / query")
    ax1.set_title("Energy/latency trade-off of frame reranking")
    fig.tight_layout()
    fig.savefig(FIGURES / "candidate_sweep.png")
    plt.close(fig)


def main() -> int:
    RESULTS.mkdir(parents=True, exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)
    container = build_container(Settings.from_env())
    container.index.ensure_loaded()
    if container.provider.get() is None:
        print("model missing: run scripts/train_model.py first")
        return 1
    labels = {video.id: video.label for video in container.videos.all_ready() if video.label}
    queries = load_queries()
    print(f"queries={len(queries)} videos={len(labels)}")

    configs, per_query_map = [], {}
    best = None
    alpha_sweep = []
    for alpha in ALPHAS:
        summary, rows = evaluate_config(container, queries, labels, mode="two_stage", alpha=alpha)
        alpha_sweep.append({**summary})
        if best is None or summary["recall@5"] > best[0]["recall@5"]:
            best = (summary, rows)
    best_summary, best_rows = best
    best_summary["label"] = f"视觉+标题+CLIP 两阶段 α={best_summary['alpha']}"
    best_summary["short"] = "deployed"
    per_query_map["two_stage"] = best_rows

    visual_summary, _ = evaluate_config(
        container, queries, labels, mode="two_stage", alpha=best_summary["alpha"], text_weight=0.0, clip_weight=0.0
    )
    visual_summary["label"] = f"纯视觉 两阶段 α={visual_summary['alpha']}"
    visual_summary["short"] = "visual"

    title_summary, _ = evaluate_config(
        container, queries, labels, mode="two_stage", alpha=best_summary["alpha"], clip_weight=0.0
    )
    title_summary["label"] = f"视觉+标题 两阶段 α={title_summary['alpha']}"
    title_summary["short"] = "title"

    single_summary, single_rows = evaluate_config(container, queries, labels, mode="single", alpha=1.0)
    single_summary["label"] = "单阶段（含 CLIP）"
    single_summary["short"] = "single"

    configs = [visual_summary, title_summary, best_summary, single_summary]

    candidate_sweep = []
    for candidate in [5, 10, 20, 40]:
        if candidate > max(5, len(labels)):
            continue
        summary, _ = evaluate_config(
            container, queries, labels, mode="two_stage", alpha=best_summary["alpha"], candidate_k=candidate
        )
        candidate_sweep.append(summary)

    print("running held-out cross validation ...")
    settings = container.settings
    heldout_variants = heldout_cross_validation(
        queries,
        settings,
        text_weight=settings.text_signal_weight,
        clip_weight=settings.clip_signal_weight,
    )
    heldout = heldout_variants.get("deployed", {})
    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "corpus": {"videos": len(labels), "concepts": len({v for v in labels.values()})},
        "text_weight": settings.text_signal_weight,
        "clip_weight": settings.clip_signal_weight,
        "heldout": heldout,
        "heldout_variants": heldout_variants,
        "configs": configs,
        "alpha_sweep": alpha_sweep,
        "candidate_sweep": candidate_sweep,
        "vectorization": vectorization_experiment(container),
        "ingest": ingest_stats(container),
        "energy_assumption_watts": CPU_WATTS,
    }
    (RESULTS / "eval.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(payload, best_rows)
    make_figures(payload)
    print(json.dumps({k: v for k, v in payload.items() if k not in {"configs", "alpha_sweep", "candidate_sweep"}}, ensure_ascii=False, indent=2))
    for row in configs:
        print(row["label"], {k: row[k] for k in ("hit@1", "recall@5", "ap@10", "latency_ms", "cpu_ms")})
    return 0


if __name__ == "__main__":
    sys.exit(main())