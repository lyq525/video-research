"""Render a saved experiment summary, keeping simulation labels visible.

Optional matplotlib must already be installed. No model, API or downloads.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path


def render(summary_path, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    data = json.loads(Path(summary_path).read_text(encoding="utf-8"))
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()): raise FileExistsError("Choose an empty chart directory")
    synthetic = data.get("synthetic", False)
    kind = data["experiment"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.8), layout="constrained")
    if kind == "retrieval":
        groups = data["modes"]; names = list(groups)
        for i, metric in enumerate(("recall_at_1", "recall_at_5")):
            axes[0].bar([j + (i - .5) * .35 for j in range(len(names))],
                        [groups[name][metric] for name in names], width=.35, label=metric)
        axes[0].set_xticks(range(len(names)), names); axes[0].set_ylim(0, 1.05)
        axes[0].set_ylabel("Fraction of human positive IDs retrieved" if not synthetic else "Fixture relevance fraction")
        axes[0].legend()
        latency = {name: groups[name]["latency"] for name in names}
    elif kind == "index":
        latency = data["results"]; names = list(latency)
        memory = data.get("peak_memory", {})
        if memory:
            axes[0].bar(names, [memory[name]["process_peak_bytes"] / 1024 ** 2 for name in names])
            axes[0].set_xticks(range(len(names)), names, rotation=25, ha="right")
            axes[0].set_ylabel("Fresh process peak resident memory (MiB)")
            axes[0].set_title("Includes runtime, preparation, index and query", fontsize=10)
        else:
            axes[0].axis("off")
            axes[0].text(.04, .8, "Exact Top-K on random vectors\nFAISS available: " + str(data["faiss_available"]) +
                         "\nRaw vector bytes are in raw.csv.\nPeak process memory is not measured.\nNo semantic accuracy claim.", va="top", wrap=True)
    elif kind == "queue-latency":
        names = list(data["results"])
        axes[0].bar(names, [data["results"][name]["response_ms"]["p50_ms"] for name in names])
        axes[0].set_ylabel("Direct call / queue.submit P50 (ms)")
        axes[0].set_title("Response excludes HTTP and uploads")
        latency = {name: data["results"][name]["total_ms"] for name in names}
    else:
        plt.close(fig); raise ValueError("Unknown experiment")
    for i, metric in enumerate(("p50_ms", "p95_ms")):
        axes[1].bar([j + (i - .5) * .35 for j in range(len(names))], [latency[name][metric] for name in names], width=.35, label=metric)
    axes[1].set_xticks(range(len(names)), names, rotation=25, ha="right")
    axes[1].set_ylabel("Milliseconds"); axes[1].legend()
    fig.suptitle(("SYNTHETIC - logic/performance only - " if synthetic else "Human relevance evaluation - ") + kind)
    fig.savefig(output / "comparison.svg")
    fig.savefig(output / "comparison.png", dpi=180)
    plt.close(fig)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    print(render(args.summary, args.output))
