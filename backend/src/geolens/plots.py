"""Картинки для геолога и для проверки модели (matplotlib подключается внутри функций).

Карты рисуются по столбцам x, y (метры, сетка 1 км): ячейки собираются в растр, пустые остаются прозрачными.
Карта вероятностей для ИЗВЕСТНЫХ месторождений должна строиться по out-of-fold оценке (их модель не видела);
оценка итоговой модели на её собственных месторождениях завышена, такая карта подписывается отдельно.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .woe import TARGET


def _plt():
    import matplotlib

    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt

    return plt


def to_raster(data: pd.DataFrame, values, step=None):
    """Собирает столбцы x, y и значения в двумерный массив. Возвращает (массив, extent для imshow)."""
    x, y = data["x"].to_numpy(dtype=float), data["y"].to_numpy(dtype=float)
    if step is None:
        ux = np.unique(x)
        step = float(np.min(np.diff(ux))) if len(ux) > 1 else 1000.0
    col = np.rint((x - x.min()) / step).astype(int)
    row = np.rint((y.max() - y) / step).astype(int)
    grid = np.full((row.max() + 1, col.max() + 1), np.nan)
    grid[row, col] = np.asarray(values, dtype=float)
    extent = (x.min() - step / 2, x.max() + step / 2, y.min() - step / 2, y.max() + step / 2)
    return grid, extent


def plot_map(data, values, title, deposits=None, label="", cmap="YlOrRd", log=False, ax=None, vmin=None, vmax=None,
             top_mask=None, annotate=True):
    """Карта значения по ячейкам с месторождениями поверх. deposits - таблица (x, y[, deposit_name]); top_mask - булев
    массив «в верхних X%» для контура."""
    from matplotlib.colors import LogNorm

    plt = _plt()
    created = ax is None
    if created:
        fig, ax = plt.subplots(figsize=(8, 7))
    grid, extent = to_raster(data, values)
    norm = LogNorm(vmin=vmin, vmax=vmax) if log else None
    im = ax.imshow(grid, extent=extent, cmap=cmap, norm=norm, vmin=None if log else vmin, vmax=None if log else vmax,
                   interpolation="nearest", origin="upper")
    ax.figure.colorbar(im, ax=ax, shrink=0.8, label=label)
    if top_mask is not None:
        tg, _ = to_raster(data, np.asarray(top_mask, dtype=float))
        ax.contour(np.linspace(extent[0], extent[1], tg.shape[1]), np.linspace(extent[3], extent[2], tg.shape[0]),
                   np.nan_to_num(tg), levels=[0.5], colors="k", linewidths=0.6)
    if deposits is not None and len(deposits):
        ax.scatter(deposits["x"], deposits["y"], s=70, facecolors="none", edgecolors="tab:blue", linewidths=1.8,
                   label="известные месторождения", zorder=5)
        if annotate and "deposit_name" in deposits:
            for _, r in deposits.iterrows():
                name = str(r.get("deposit_name", "")).replace(" deposit", "").replace(" Au", "")
                ax.annotate(name, (r["x"], r["y"]), xytext=(4, 4), textcoords="offset points", fontsize=7, color="tab:blue")
        ax.legend(loc="lower right", fontsize=8)
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("x, м (UTM)")
    ax.set_ylabel("y, м (UTM)")
    ax.set_aspect("equal")
    if created:
        ax.figure.tight_layout()
    return ax.figure


def plot_success_curves(curves: dict, title="Кривая успеха (out-of-fold)"):
    """curves: имя -> таблица success_curve(oof) (используется строка fold_id == "all")."""
    plt = _plt()
    fig, ax = plt.subplots(figsize=(6.5, 5))
    ax.plot([0, 1], [0, 1], "k--", lw=1, label="случайно")
    for name, curve in curves.items():
        total = curve[curve["fold_id"].eq("all")].sort_values("area_fraction")
        ax.step(total["area_fraction"], total["recall_expected"], where="post", label=name)
    ax.set_xlim(0, 0.3)
    ax.set_ylim(0, 1)
    ax.set_xlabel("доля площади (сверху по оценке)")
    ax.set_ylabel("доля найденных известных месторождений")
    ax.set_title(title, fontsize=10)
    ax.legend(fontsize=8)
    fig.tight_layout()
    return fig


def plot_calibration(table: pd.DataFrame, title="Калибровка: ожидалось и наблюдалось (по полосам процентиля)"):
    plt = _plt()
    fig, ax = plt.subplots(figsize=(7, 4))
    pos = np.arange(len(table))
    ax.bar(pos - 0.2, table["expected"], 0.4, label="ожидалось (сумма p)")
    ax.bar(pos + 0.2, table["observed"], 0.4, label="наблюдалось")
    ax.set_xticks(pos)
    ax.set_xticklabels(table["band"], rotation=30, ha="right", fontsize=8)
    ax.set_ylabel("число месторождений")
    ax.set_title(title, fontsize=10)
    ax.legend(fontsize=8)
    fig.tight_layout()
    return fig


def plot_shape_functions(shapes: dict, ncols=3, title="Форма влияния признаков (лог-шансы)"):
    """shapes: признак -> таблица shape_function (value, effect). Числовые - линия, категориальные - столбцы."""
    plt = _plt()
    n = len(shapes)
    nrows = int(np.ceil(n / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(4.2 * ncols, 3 * nrows), squeeze=False)
    for ax, (name, s) in zip(axes.ravel(), shapes.items()):
        if s["value"].dtype == object:
            ax.barh(s["value"], s["effect"])
            ax.tick_params(axis="y", labelsize=7)
        else:
            ax.plot(s["value"], s["effect"])
        ax.axhline(0, color="gray", lw=0.6)
        ax.set_title(name, fontsize=9)
    for ax in axes.ravel()[n:]:
        ax.axis("off")
    fig.suptitle(title, fontsize=10)
    fig.tight_layout()
    return fig


def plot_contributions(contrib: pd.Series, title):
    """Вклады признаков одной ячейки (столбцы; base_value не рисуется)."""
    plt = _plt()
    c = contrib.drop(labels=["base_value"], errors="ignore").sort_values()
    fig, ax = plt.subplots(figsize=(6, 3.5))
    ax.barh(c.index, c.values, color=np.where(c.values >= 0, "tab:red", "tab:blue"))
    ax.set_title(title, fontsize=10)
    fig.tight_layout()
    return fig
