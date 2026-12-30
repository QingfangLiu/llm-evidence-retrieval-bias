#!/usr/bin/env python3
"""Slide version of Figure 2: marginal recall and consistency, no heatmap.

Data, confidence intervals and pairwise tests come from make_paper_figures.py,
so the numbers stay identical to the paper figure.
"""

import numpy as np
from matplotlib import pyplot as plt
from matplotlib.ticker import PercentFormatter

import make_paper_figures as paper

OUTPUT_STEM = paper.FIGURES_DIR / "presentation_recall_and_consistency"


def draw_bars(axis, groups, colors, summary, value_format):
    x = np.arange(len(groups))
    means = [summary[group]["mean"] for group in groups]
    lows = [summary[group]["low"] for group in groups]
    highs = [summary[group]["high"] for group in groups]
    axis.bar(
        x,
        means,
        width=0.64,
        yerr=[np.subtract(means, lows), np.subtract(highs, means)],
        capsize=5,
        color=[colors[group] for group in groups],
        edgecolor=paper.TEXT_COLOR,
        linewidth=0.8,
        error_kw={"ecolor": paper.TEXT_COLOR, "elinewidth": 1.4, "capthick": 1.4},
        zorder=3,
    )
    for position, mean, high in zip(x, means, highs):
        axis.text(
            position,
            high + 0.02,
            value_format.format(mean),
            ha="center",
            va="bottom",
            fontsize=15,
            fontweight="bold",
        )
    axis.set_xlim(-0.55, len(groups) - 0.45)
    axis.grid(axis="y", color=paper.GRID_COLOR, linewidth=0.8, zorder=0)
    axis.spines[["top", "right"]].set_visible(False)
    axis.tick_params(axis="x", length=0, pad=8)


def draw_brackets(axis, groups, summary, results):
    """Stack one significance bracket per pair above the value labels."""

    stars = {
        (r["first_group"], r["second_group"]): paper.significance_label(
            r["holm_p_value"]
        )
        for r in results
    }
    height = 0.0
    for first, second in ((0, 1), (1, 2), (0, 2)):
        highest = max(summary[g]["high"] for g in groups[first : second + 1])
        height = max(highest + 0.16, height + 0.11)
        axis.plot(
            [first + 0.03, first + 0.03, second - 0.03, second - 0.03],
            [height - 0.02, height, height, height - 0.02],
            color=paper.TEXT_COLOR,
            linewidth=1.2,
        )
        axis.text(
            (first + second) / 2,
            height - 0.012,
            stars[groups[first], groups[second]],
            ha="center",
            va="bottom",
            fontsize=15,
            fontweight="bold",
        )


def main():
    demo_data = paper.load_demo_data()
    means = paper.dimension_summaries(demo_data)
    rows = paper.load_response_recall(demo_data)
    intervals = paper.review_clustered_bootstrap_intervals(rows)
    tests = paper.calculate_pairwise_tests(rows)
    jaccard = paper.load_included_jaccard_summaries()

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 14,
            "text.color": paper.TEXT_COLOR,
            "axes.labelcolor": paper.TEXT_COLOR,
            "axes.labelweight": "bold",
            "pdf.fonttype": 42,
        }
    )
    figure, axes = plt.subplots(
        2,
        2,
        figsize=(12, 6.75),
        sharex="col",
        sharey="row",
        gridspec_kw={"height_ratios": (1.35, 1), "hspace": 0.4, "wspace": 0.08},
    )

    for column, (dimension, groups) in enumerate(paper.DIMENSION_GROUPS.items()):
        style = paper.PANEL_STYLES[dimension]
        recall_axis, jaccard_axis = axes[:, column]
        recall = {
            group: {**means[dimension][group], **intervals[dimension][group]}
            for group in groups
        }

        draw_bars(recall_axis, groups, style["colors"], recall, "{:.1%}")
        draw_brackets(recall_axis, groups, recall, tests[dimension])
        recall_axis.set_title(style["title"], fontsize=18, fontweight="bold", pad=10)

        draw_bars(
            jaccard_axis, groups, style["colors"], jaccard[dimension], "{:.2f}"
        )
        labels = (
            paper.CHATBOT_FULL_LABELS_WRAPPED
            if dimension == "chatbot"
            else style["labels"]
        )
        jaccard_axis.set_xticks(range(len(groups)), [labels[g] for g in groups])

    recall_axis, jaccard_axis = axes[:, 0]
    # Headroom above 100% holds the brackets; ticks stop at 100%.
    recall_axis.set_ylim(0, 1.12)
    recall_axis.set_yticks(np.arange(0, 1.01, 0.25))
    recall_axis.yaxis.set_major_formatter(PercentFormatter(xmax=1, decimals=0))
    recall_axis.set_ylabel("Mean\nrecall")
    jaccard_axis.set_ylim(0, 1.05)
    jaccard_axis.set_yticks((0, 0.5, 1.0), ("0", "0.5", "1.0"))
    jaccard_axis.set_ylabel("Consistency\n(pairwise\nJaccard)")
    for axis in (recall_axis, jaccard_axis):
        axis.yaxis.label.set(rotation=0, ha="center", va="center", fontsize=15)
        axis.yaxis.labelpad = 50
    figure.align_ylabels(axes[:, 0])

    for suffix in (".pdf", ".png", ".svg"):
        figure.savefig(OUTPUT_STEM.with_suffix(suffix), dpi=300, bbox_inches="tight")


if __name__ == "__main__":
    main()
