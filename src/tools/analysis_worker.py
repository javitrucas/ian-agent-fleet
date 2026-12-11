"""Isolated child process for Natalia (Analista de datos).

Run as ``python -I -m src.tools.analysis_worker`` with a JSON job on stdin; it writes a single JSON
document on stdout. The parent (:mod:`src.tools.data_analysis`) applies rlimits, a wall-clock timeout
and a scrubbed environment. Inside, before running anything requested by the model, this worker:

1. imports the scientific stack and warms matplotlib fonts (so nothing needs the filesystem later),
2. loads the requested datasets into memory,
3. disables networking (socket factory + DNS raise),
4. on Linux as root: drops to ``nobody`` (the parent keeps the app tree at mode 0700),

and only then executes either a built-in analysis (trusted code) or validated user code
(see :func:`src.tools.data_analysis.validate_user_code`).
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import sys
import traceback
import warnings
from typing import Any, Callable

MAX_FIGURES = 6
MAX_STDOUT_CHARS = 12_000
MAX_TABLE_ROWS = 25

# Reference palette (dataviz skill): categorical slots in fixed order, light + dark steps.
PALETTE = {
    "dark": {
        "surface": "#191919",
        "text": "#efefef",
        "text2": "#9c9c9c",
        "grid": "#333333",
        "series": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
        "neutral": "#4a4a4a",
    },
    "light": {
        "surface": "#ffffff",
        "text": "#191919",
        "text2": "#666666",
        "grid": "#e6e6e6",
        "series": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
        "neutral": "#d0d0d0",
    },
}


# --------------------------------------------------------------------------------------------
# Environment hardening
# --------------------------------------------------------------------------------------------
def _disable_network() -> None:
    import socket

    def _blocked(*_a: Any, **_k: Any) -> Any:
        raise OSError("Red desactivada en el entorno de análisis.")

    class _NoSocket(socket.socket):  # type: ignore[misc]
        def __init__(self, *a: Any, **k: Any) -> None:  # noqa: D401
            raise OSError("Red desactivada en el entorno de análisis.")

    socket.socket = _NoSocket  # type: ignore[misc,assignment]
    socket.create_connection = _blocked  # type: ignore[assignment]
    socket.getaddrinfo = _blocked  # type: ignore[assignment]
    socket.gethostbyname = _blocked  # type: ignore[assignment]
    socket.socketpair = _blocked  # type: ignore[assignment]


def _drop_privileges(protected: list[str]) -> bool:
    """Become `nobody` (Linux + root only). Returns True if privileges were dropped.

    The parent makes the app tree (``/app``: .env, database, vault, credentials) mode 0700, so once we
    are `nobody` none of it is reachable, while the Python stdlib/site-packages stay readable (lazy
    imports and matplotlib fonts keep working). Refuses to continue if a protected path is still open.
    """
    if not sys.platform.startswith("linux") or os.geteuid() != 0:
        return False
    import stat

    for path in protected:
        try:
            mode = os.stat(path).st_mode
        except OSError:
            continue
        if stat.S_IMODE(mode) & 0o007:
            raise PermissionError(f"Ruta protegida accesible para otros usuarios: {path}")
    os.chdir("/")
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)
    return True


# --------------------------------------------------------------------------------------------
# Plot theme
# --------------------------------------------------------------------------------------------
def _setup_matplotlib(theme: str) -> dict[str, Any]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from cycler import cycler

    pal = PALETTE.get(theme, PALETTE["dark"])
    plt.rcParams.update(
        {
            "figure.facecolor": pal["surface"],
            "axes.facecolor": pal["surface"],
            "savefig.facecolor": pal["surface"],
            "axes.edgecolor": pal["grid"],
            "axes.labelcolor": pal["text2"],
            "axes.titlecolor": pal["text"],
            "axes.titlesize": 12,
            "axes.titleweight": "bold",
            "axes.titlelocation": "left",
            "axes.labelsize": 10,
            "axes.grid": True,
            "axes.axisbelow": True,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.prop_cycle": cycler(color=pal["series"]),
            "grid.color": pal["grid"],
            "grid.linewidth": 0.6,
            "xtick.color": pal["text2"],
            "ytick.color": pal["text2"],
            "xtick.labelsize": 9,
            "ytick.labelsize": 9,
            "text.color": pal["text"],
            "legend.frameon": False,
            "legend.fontsize": 9,
            "legend.labelcolor": pal["text"],
            "lines.linewidth": 2.0,
            "lines.markersize": 6,
            "patch.edgecolor": pal["surface"],
            "patch.linewidth": 1.0,
            "font.family": "DejaVu Sans",
            "figure.dpi": 110,
            "figure.figsize": (7.2, 4.4),
            "image.cmap": "viridis",
        }
    )
    return pal


def _diverging_cmap(pal: dict[str, Any]) -> Any:
    from matplotlib.colors import LinearSegmentedColormap

    return LinearSegmentedColormap.from_list("ian_div", [pal["series"][0], pal["neutral"], pal["series"][7]])


def _sequential_cmap(pal: dict[str, Any]) -> Any:
    from matplotlib.colors import LinearSegmentedColormap

    return LinearSegmentedColormap.from_list("ian_seq", [pal["surface"], pal["series"][0]])


def _warm_fonts() -> None:
    """Render text in every weight/style + mathtext so font files are opened before chroot."""
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(2, 1))
    ax.set_title("Título ñ áéíóú €", fontweight="bold")
    ax.text(0.1, 0.5, "normal 0123", fontsize=9)
    ax.text(0.1, 0.3, "italic", style="italic")
    ax.text(0.1, 0.1, r"$\alpha^2 + \sum x_i$ μσ²", fontsize=8)
    ax.text(0.5, 0.1, "mono", family="DejaVu Sans Mono")
    ax.legend(["leyenda"], loc="upper right")
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)


def _preimport() -> dict[str, Any]:
    """Import everything code may need *before* the jail (lazy imports would fail afterwards)."""
    import numpy as np
    import pandas as pd
    import seaborn as sns
    import scipy
    from scipy import cluster, interpolate, optimize, signal, spatial, stats  # noqa: F401
    import scipy.cluster.hierarchy  # noqa: F401
    import sklearn
    from sklearn import (  # noqa: F401
        cluster as sk_cluster,
        decomposition,
        ensemble,
        feature_selection,
        impute,
        inspection,
        linear_model,
        manifold,
        metrics,
        mixture,
        model_selection,
        neighbors,
        pipeline,
        preprocessing,
        tree,
    )
    import matplotlib.pyplot as plt
    import matplotlib.dates  # noqa: F401
    import matplotlib.ticker  # noqa: F401
    import matplotlib.patches  # noqa: F401
    import matplotlib.colors  # noqa: F401
    import statistics  # noqa: F401
    import collections  # noqa: F401
    import itertools  # noqa: F401
    import datetime  # noqa: F401
    import re  # noqa: F401
    import calendar  # noqa: F401
    import random  # noqa: F401

    # Touch lazily-loaded parts of pandas/numpy used by common operations.
    df = pd.DataFrame({"a": [1.0, 2.0, 3.0], "b": ["x", "y", "x"], "d": pd.date_range("2024-01-01", periods=3)})
    df.describe(include="all")
    df.groupby("b")["a"].agg(["mean", "std"])
    df.set_index("d")["a"].resample("D").mean().rolling(2).mean()
    df["d"].dt.day_name()
    df.corr(numeric_only=True)
    df["a"].corr(df["a"], method="spearman")
    df["a"].corr(df["a"], method="kendall")
    pd.to_datetime(["2024-01-01"], utc=True).tz_convert("Europe/Madrid")
    np.linalg.svd(np.eye(2))
    sns.color_palette()
    # Warm sklearn/threadpoolctl/BLAS paths that probe the filesystem on first use.
    from sklearn.cluster import KMeans
    from sklearn.decomposition import PCA
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.linear_model import LinearRegression
    from sklearn.metrics import silhouette_score

    X = np.random.default_rng(0).normal(size=(30, 3))
    labels = KMeans(n_clusters=2, n_init=2, random_state=0).fit_predict(X)
    silhouette_score(X, labels)
    PCA(n_components=2).fit(X)
    RandomForestRegressor(n_estimators=3, n_jobs=1, random_state=0).fit(X, X[:, 0])
    LinearRegression().fit(X, X[:, 0])
    stats.shapiro(X[:, 0])
    return {"np": np, "pd": pd, "plt": plt, "sns": sns, "stats": stats, "scipy": scipy, "sklearn": sklearn}


# --------------------------------------------------------------------------------------------
# JSON helpers
# --------------------------------------------------------------------------------------------
def _clean(value: Any, depth: int = 0) -> Any:
    """Make results JSON-safe and compact (numpy/pandas → python, round floats, cap sizes)."""
    import numpy as np
    import pandas as pd

    if depth > 6:
        return str(value)[:200]
    if value is None or isinstance(value, (bool, str)):
        return value if not isinstance(value, str) else value[:4000]
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        f = float(value)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, 4) if abs(f) < 1e6 else round(f, 1)
    if isinstance(value, (pd.Timestamp, np.datetime64)):
        return str(pd.Timestamp(value))
    if isinstance(value, pd.DataFrame):
        df = value.head(MAX_TABLE_ROWS)
        return {
            "columns": [str(c) for c in df.columns],
            "index": [str(i) for i in df.index],
            "rows": [[_clean(v, depth + 1) for v in row] for row in df.itertuples(index=False)],
            "total_rows": int(len(value)),
        }
    if isinstance(value, pd.Series):
        s = value.head(MAX_TABLE_ROWS * 2)
        return {str(k): _clean(v, depth + 1) for k, v in s.items()}
    if isinstance(value, np.ndarray):
        return _clean(value.tolist()[: MAX_TABLE_ROWS * 4], depth + 1)
    if isinstance(value, dict):
        return {str(k): _clean(v, depth + 1) for k, v in list(value.items())[:200]}
    if isinstance(value, (list, tuple, set)):
        return [_clean(v, depth + 1) for v in list(value)[:200]]
    return str(value)[:500]


# --------------------------------------------------------------------------------------------
# Figure capture
# --------------------------------------------------------------------------------------------
class FigureSink:
    def __init__(self, plt: Any) -> None:
        self.plt = plt
        self.items: list[dict[str, str]] = []
        self._seen: set[int] = set()

    def capture(self, fig: Any = None, title: str = "") -> None:
        fig = fig or self.plt.gcf()
        if id(fig) in self._seen or len(self.items) >= MAX_FIGURES:
            self.plt.close(fig)
            return
        self._seen.add(id(fig))
        if not title:
            sup = getattr(fig, "_suptitle", None)
            title = sup.get_text() if sup is not None else ""
        if not title:
            for ax in fig.get_axes():
                if ax.get_title(loc="left") or ax.get_title():
                    title = ax.get_title(loc="left") or ax.get_title()
                    break
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", pad_inches=0.25)
        self.plt.close(fig)
        self.items.append({"title": title or "Gráfica", "png_b64": base64.b64encode(buf.getvalue()).decode("ascii")})

    def flush_open(self) -> None:
        for num in list(self.plt.get_fignums()):
            self.capture(self.plt.figure(num))


# --------------------------------------------------------------------------------------------
# Built-in analyses
# --------------------------------------------------------------------------------------------
def _numeric(df: Any, columns: list[str] | None = None, min_unique: int = 2) -> Any:
    import pandas as pd

    sub = df[columns] if columns else df
    num = sub.select_dtypes(include="number")
    if columns:
        for c in columns:
            if c in sub and c not in num:
                conv = pd.to_numeric(sub[c], errors="coerce")
                if conv.notna().mean() > 0.8:
                    num = num.assign(**{c: conv})
    keep = [c for c in num.columns if num[c].nunique(dropna=True) >= min_unique]
    return num[keep]


def _require_cols(df: Any, cols: list[str]) -> None:
    missing = [c for c in cols if c and c not in df.columns]
    if missing:
        raise ValueError(f"Columnas inexistentes: {missing}. Disponibles: {list(map(str, df.columns))[:40]}")


def _parse_dates(df: Any, col: str) -> Any:
    import pandas as pd

    s = df[col]
    if not pd.api.types.is_datetime64_any_dtype(s):
        s = pd.to_datetime(s, errors="coerce", dayfirst=True)
    return s


def a_profile(df: Any, p: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    plt, pd = ctx["plt"], ctx["pd"]
    num = _numeric(df)
    cat = df.select_dtypes(exclude="number")
    out: dict[str, Any] = {
        "shape": list(df.shape),
        "dtypes": {str(c): str(t) for c, t in df.dtypes.items()},
        "missing_pct": {str(c): round(float(v) * 100, 1) for c, v in df.isna().mean().items() if v > 0},
        "duplicated_rows": int(df.duplicated().sum()),
    }
    if not num.empty:
        desc = num.describe().T
        desc["skew"] = num.skew()
        out["numeric_summary"] = desc.round(3)
    if not cat.empty:
        out["categorical_top"] = {
            str(c): {str(k): int(v) for k, v in cat[c].astype(str).value_counts().head(6).items()} for c in cat.columns[:12]
        }
    cols = list(num.columns[:9])
    if cols:
        n = len(cols)
        ncols = 3 if n > 4 else n
        nrows = math.ceil(n / ncols)
        fig, axes = plt.subplots(nrows, ncols, figsize=(3.2 * ncols, 2.5 * nrows), squeeze=False)
        for ax, c in zip(axes.flat, cols):
            ax.hist(num[c].dropna(), bins=24, color=ctx["pal"]["series"][0], rwidth=0.9)
            ax.set_title(str(c), fontsize=10)
            ax.grid(axis="x", visible=False)
        for ax in list(axes.flat)[n:]:
            ax.set_visible(False)
        fig.suptitle("Distribución de las variables numéricas", x=0.01, ha="left", fontweight="bold", color=ctx["pal"]["text"])
        fig.tight_layout()
        ctx["figs"].capture(fig, "Distribución de las variables numéricas")
    return out


def a_correlation(df: Any, p: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    from scipy import stats

    plt, sns = ctx["plt"], ctx["sns"]
    method = str(p.get("method") or "pearson").lower()
    if method not in {"pearson", "spearman", "kendall"}:
        method = "pearson"
    num = _numeric(df, p.get("columns"))
    if num.shape[1] < 2:
        raise ValueError("Se necesitan al menos 2 columnas numéricas para correlacionar.")
    num = num.iloc[:, :25]
    corr = num.corr(method=method)
    fn = {"pearson": stats.pearsonr, "spearman": stats.spearmanr, "kendall": stats.kendalltau}[method]
    pairs = []
    cols = list(corr.columns)
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            sub = num[[cols[i], cols[j]]].dropna()
            if len(sub) < 4:
                continue
            r, pv = fn(sub.iloc[:, 0], sub.iloc[:, 1])
            pairs.append({"a": str(cols[i]), "b": str(cols[j]), "r": float(r), "p_value": float(pv), "n": int(len(sub))})
    pairs.sort(key=lambda x: abs(x["r"]) if x["r"] == x["r"] else 0, reverse=True)
    out: dict[str, Any] = {"method": method, "top_pairs": pairs[:15], "matrix": corr.round(3)}
    target = p.get("target")
    if target and target in corr:
        out["target_ranking"] = corr[target].drop(target).sort_values(key=abs, ascending=False).round(3)

    size = min(1.0 + 0.55 * len(cols), 11)
    fig, ax = plt.subplots(figsize=(size + 1.2, size))
    shown = corr.iloc[1:, :-1]  # lower triangle without the trivial diagonal
    mask = np.triu(np.ones_like(shown, dtype=bool), k=1)
    sns.heatmap(
        shown,
        mask=mask,
        cmap=_diverging_cmap(ctx["pal"]),
        vmin=-1,
        vmax=1,
        annot=len(cols) <= 12,
        fmt=".2f",
        annot_kws={"fontsize": 8},
        linewidths=1.5,
        linecolor=ctx["pal"]["surface"],
        square=True,
        cbar_kws={"shrink": 0.7, "label": f"r ({method})"},
        ax=ax,
    )
    ax.grid(False)
    ax.set_title(f"Matriz de correlación ({method})")
    ctx["figs"].capture(fig)

    if pairs and p.get("scatter_top", True):
        top = [x for x in pairs[:3] if x["r"] == x["r"]]
        fig, axes = plt.subplots(1, len(top), figsize=(3.6 * len(top), 3.3), squeeze=False)
        for ax, pr in zip(axes.flat, top):
            sub = num[[pr["a"], pr["b"]]].dropna()
            ax.scatter(sub[pr["a"]], sub[pr["b"]], s=14, alpha=0.7, color=ctx["pal"]["series"][0], edgecolors="none")
            if len(sub) > 2 and sub[pr["a"]].nunique() > 1:
                m, b = np.polyfit(sub[pr["a"]], sub[pr["b"]], 1)
                xs = np.linspace(sub[pr["a"]].min(), sub[pr["a"]].max(), 50)
                ax.plot(xs, m * xs + b, color=ctx["pal"]["series"][1], linewidth=1.8)
            ax.set_xlabel(pr["a"])
            ax.set_ylabel(pr["b"])
            ax.set_title(f"r = {pr['r']:.2f}", fontsize=10)
        fig.suptitle("Pares más correlacionados", x=0.01, ha="left", fontweight="bold", color=ctx["pal"]["text"])
        fig.tight_layout()
        ctx["figs"].capture(fig, "Pares más correlacionados")
    return out


def a_pca(df: Any, p: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    from sklearn.decomposition import PCA
    from sklearn.preprocessing import StandardScaler

    plt, pal = ctx["plt"], ctx["pal"]
    num = _numeric(df, p.get("columns")).dropna()
    if num.shape[1] < 2 or len(num) < 3:
        raise ValueError("PCA necesita ≥2 columnas numéricas y ≥3 filas completas.")
    X = StandardScaler().fit_transform(num.values) if p.get("standardize", True) else num.values
    n = int(p.get("n_components") or min(num.shape[1], 10))
    n = max(2, min(n, num.shape[1], len(num)))
    pca = PCA(n_components=n).fit(X)
    scores = pca.transform(X)
    evr = pca.explained_variance_ratio_
    loadings = ctx["pd"].DataFrame(pca.components_.T, index=num.columns, columns=[f"PC{i + 1}" for i in range(n)])
    out = {
        "n_rows_used": int(len(num)),
        "explained_variance_pct": [round(float(v) * 100, 2) for v in evr],
        "cumulative_pct": [round(float(v) * 100, 2) for v in np.cumsum(evr)],
        "components_for_80pct": int(np.searchsorted(np.cumsum(evr), 0.8) + 1),
        "loadings": loadings.round(3).iloc[:, : min(n, 4)],
        "top_loadings_pc1": loadings["PC1"].sort_values(key=abs, ascending=False).head(6).round(3),
        "top_loadings_pc2": loadings["PC2"].sort_values(key=abs, ascending=False).head(6).round(3),
    }

    fig, ax = plt.subplots(figsize=(6.4, 3.6))
    xs = np.arange(1, n + 1)
    ax.bar(xs, evr * 100, color=pal["series"][0], width=0.65)
    ax.plot(xs, np.cumsum(evr) * 100, color=pal["series"][1], marker="o")
    ax.axhline(80, color=pal["text2"], linewidth=0.8, linestyle="--")
    ax.set_xticks(xs)
    ax.set_xticklabels([f"PC{i}" for i in xs])
    ax.set_ylabel("% varianza explicada")
    ax.set_ylim(0, 105)
    ax.grid(axis="x", visible=False)
    ax.set_title("Varianza explicada por componente")
    ctx["figs"].capture(fig)

    fig, ax = plt.subplots(figsize=(6.8, 5.6))
    color_by = p.get("color_by")
    if color_by and color_by in df.columns:
        groups = df.loc[num.index, color_by].astype(str)
        cats = groups.value_counts().index.tolist()
        if len(cats) > 3:
            keep = cats[:3]
            groups = groups.where(groups.isin(keep), "Otros")
            cats = keep + ["Otros"]
        for i, g in enumerate(cats):
            m = (groups == g).values
            col = pal["neutral"] if g == "Otros" else pal["series"][i]
            ax.scatter(scores[m, 0], scores[m, 1], s=18, alpha=0.8, color=col, label=g, edgecolors=pal["surface"], linewidths=0.5)
        ax.legend(title=str(color_by))
    else:
        ax.scatter(scores[:, 0], scores[:, 1], s=18, alpha=0.75, color=pal["series"][0], edgecolors="none")
    scale = np.abs(scores[:, :2]).max() * 0.85
    top_vars = (loadings[["PC1", "PC2"]] ** 2).sum(axis=1).sort_values(ascending=False).head(8).index
    for var in top_vars:
        lx, ly = loadings.loc[var, "PC1"] * scale, loadings.loc[var, "PC2"] * scale
        ax.annotate("", xy=(lx, ly), xytext=(0, 0), arrowprops={"arrowstyle": "->", "color": pal["text2"], "lw": 1.2})
        ax.text(lx * 1.08, ly * 1.08, str(var), fontsize=8.5, color=pal["text"], ha="center", va="center")
    ax.axhline(0, color=pal["grid"], linewidth=0.8)
    ax.axvline(0, color=pal["grid"], linewidth=0.8)
    ax.set_xlabel(f"PC1 ({evr[0] * 100:.1f} %)")
    ax.set_ylabel(f"PC2 ({evr[1] * 100:.1f} %)")
    ax.set_title("PCA · biplot (observaciones y cargas)")
    ctx["figs"].capture(fig)
    return out


def a_clustering(df: Any, p: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    from sklearn.cluster import KMeans
    from sklearn.decomposition import PCA
    from sklearn.metrics import silhouette_score
    from sklearn.preprocessing import StandardScaler

    plt, pal = ctx["plt"], ctx["pal"]
    num = _numeric(df, p.get("columns")).dropna()
    if num.shape[1] < 1 or len(num) < 6:
        raise ValueError("Clustering necesita columnas numéricas y ≥6 filas completas.")
    X = StandardScaler().fit_transform(num.values)
    k_req = p.get("k")
    sil: dict[int, float] = {}
    if k_req:
        best_k = max(2, min(int(k_req), 8, len(num) - 1))
    else:
        for k in range(2, min(8, len(num) - 1) + 1):
            labels = KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(X)
            sil[k] = float(silhouette_score(X, labels))
        best_k = max(sil, key=sil.get) if sil else 2
    km = KMeans(n_clusters=best_k, n_init=10, random_state=0).fit(X)
    labels = km.labels_
    prof = num.assign(cluster=labels).groupby("cluster").mean().round(3)
    prof.insert(0, "n", np.bincount(labels))
    out = {
        "k": int(best_k),
        "silhouette_by_k": {str(k): round(v, 3) for k, v in sil.items()},
        "silhouette": round(float(silhouette_score(X, labels)), 3) if best_k > 1 else None,
        "cluster_profiles": prof,
        "distinctive_features": {
            str(c): num.columns[np.argsort(-np.abs(km.cluster_centers_[c]))[:3]].tolist() for c in range(best_k)
        },
    }
    coords = PCA(n_components=2).fit_transform(X) if X.shape[1] >= 2 else np.c_[X[:, 0], np.zeros(len(X))]
    fig, ax = plt.subplots(figsize=(6.8, 5.2))
    for c in range(best_k):
        m = labels == c
        color = pal["series"][c % len(pal["series"])]
        ax.scatter(coords[m, 0], coords[m, 1], s=20, alpha=0.85, color=color, label=f"Grupo {c} (n={m.sum()})",
                   edgecolors=pal["surface"], linewidths=0.5)
    ax.set_xlabel("Componente 1")
    ax.set_ylabel("Componente 2")
    ax.legend()
    ax.set_title(f"Segmentación k-means (k={best_k}) proyectada en 2D")
    ctx["figs"].capture(fig)
    if sil:
        fig, ax = plt.subplots(figsize=(5.6, 3.0))
        ks = list(sil)
        ax.plot(ks, [sil[k] for k in ks], marker="o", color=pal["series"][0])
        ax.scatter([best_k], [sil[best_k]], s=90, color=pal["series"][1], zorder=3)
        ax.set_xlabel("k")
        ax.set_ylabel("Silhouette")
        ax.set_title("Elección del número de grupos")
        ctx["figs"].capture(fig)
    return out


def a_regression(df: Any, p: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    from scipy import stats
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.inspection import permutation_importance
    from sklearn.model_selection import cross_val_score

    plt, pal, pd = ctx["plt"], ctx["pal"], ctx["pd"]
    target = p.get("target")
    if not target:
        raise ValueError("Indica `target` (columna a explicar).")
    _require_cols(df, [target])
    feats = p.get("features") or [c for c in _numeric(df).columns if c != target]
    _require_cols(df, feats)
    data = _numeric(df, list(feats) + [target]).dropna()
    feats = [f for f in feats if f in data.columns and f != target]
    if not feats or len(data) < len(feats) + 3:
        raise ValueError("Datos insuficientes para la regresión (más filas que variables, numéricas).")
    X = data[feats].values.astype(float)
    y = data[target].values.astype(float)
    Xd = np.c_[np.ones(len(X)), X]
    beta, *_ = np.linalg.lstsq(Xd, y, rcond=None)
    pred = Xd @ beta
    resid = y - pred
    n, k = Xd.shape
    sigma2 = float(resid @ resid) / max(n - k, 1)
    try:
        cov = sigma2 * np.linalg.pinv(Xd.T @ Xd)
        se = np.sqrt(np.clip(np.diag(cov), 0, None))
        tvals = beta / np.where(se == 0, np.nan, se)
        pvals = 2 * stats.t.sf(np.abs(tvals), df=max(n - k, 1))
    except Exception:
        se = tvals = pvals = np.full(k, np.nan)
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - float(resid @ resid) / ss_tot if ss_tot else float("nan")
    adj = 1 - (1 - r2) * (n - 1) / max(n - k, 1)
    std_coef = beta[1:] * data[feats].std().values / (y.std() or 1)
    coef = pd.DataFrame(
        {"coef": beta[1:], "std_coef": std_coef, "p_value": pvals[1:]}, index=feats
    ).sort_values("std_coef", key=abs, ascending=False)
    out: dict[str, Any] = {
        "model": "OLS lineal",
        "n": int(n),
        "r2": round(r2, 4),
        "adj_r2": round(adj, 4),
        "intercept": float(beta[0]),
        "coefficients": coef.round(4),
        "rmse": round(float(np.sqrt((resid**2).mean())), 4),
    }
    if p.get("nonlinear", True) and len(data) >= 30:
        rf = RandomForestRegressor(n_estimators=200, random_state=0, min_samples_leaf=2, n_jobs=1)
        cv = cross_val_score(rf, X, y, cv=min(5, len(data) // 6), scoring="r2")
        rf.fit(X, y)
        imp = permutation_importance(rf, X, y, n_repeats=5, random_state=0, n_jobs=1)
        out["random_forest_cv_r2"] = round(float(cv.mean()), 4)
        out["permutation_importance"] = pd.Series(imp.importances_mean, index=feats).sort_values(ascending=False).round(4)

    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.0))
    ax = axes[0]
    ax.scatter(y, pred, s=16, alpha=0.75, color=pal["series"][0], edgecolors="none")
    lo, hi = float(min(y.min(), pred.min())), float(max(y.max(), pred.max()))
    ax.plot([lo, hi], [lo, hi], color=pal["text2"], linewidth=1, linestyle="--")
    ax.set_xlabel(f"{target} real")
    ax.set_ylabel(f"{target} predicho")
    ax.set_title(f"Real vs predicho (R² = {r2:.2f})", fontsize=10)
    ax = axes[1]
    top = coef.head(10).iloc[::-1]
    colors = [pal["series"][0] if v >= 0 else pal["series"][7] for v in top["std_coef"]]
    ax.barh([str(i) for i in top.index], top["std_coef"], color=colors, height=0.6)
    ax.axvline(0, color=pal["text2"], linewidth=0.8)
    ax.set_xlabel("Coeficiente estandarizado")
    ax.set_title("Peso de cada variable", fontsize=10)
    ax.grid(axis="y", visible=False)
    fig.suptitle(f"Regresión sobre «{target}»", x=0.01, ha="left", fontweight="bold", color=pal["text"])
    fig.tight_layout()
    ctx["figs"].capture(fig, f"Regresión sobre «{target}»")
    return out


def a_timeseries(df: Any, p: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    plt, pal, pd = ctx["plt"], ctx["pal"], ctx["pd"]
    date_col = p.get("date_column")
    if not date_col:
        cands = [c for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])]
        if not cands:
            for c in df.columns:
                if df[c].dtype == object and pd.to_datetime(df[c], errors="coerce", dayfirst=True).notna().mean() > 0.8:
                    cands.append(c)
                    break
        if not cands:
            raise ValueError("Indica `date_column` (no encuentro ninguna columna de fecha).")
        date_col = cands[0]
    _require_cols(df, [date_col])
    values = p.get("value_columns") or [c for c in _numeric(df).columns if c != date_col][:3]
    if isinstance(values, str):
        values = [values]
    _require_cols(df, values)
    agg = str(p.get("agg") or "sum")
    if agg not in {"sum", "mean", "median", "max", "min", "count"}:
        agg = "sum"
    ts = df.assign(**{date_col: _parse_dates(df, date_col)}).dropna(subset=[date_col]).set_index(date_col).sort_index()
    ts = _numeric(ts, values)
    freq = p.get("freq")
    if not freq:
        span_days = (ts.index.max() - ts.index.min()).days if len(ts) else 0
        freq = "D" if span_days <= 120 else ("W" if span_days <= 730 else "MS")
    freq = {"M": "MS", "Y": "YS", "A": "YS", "Q": "QS"}.get(str(freq), str(freq))
    rs = ts.resample(freq).agg(agg)
    counts = ts.resample(freq).count()
    if agg in {"sum", "count"}:
        rs = rs.where(counts > 0)
        # Drop partial periods at the edges (e.g. a 2-day first week) that would fake a drop/spike.
        per = counts.max(axis=1)
        typical = float(per[per > 0].median()) if (per > 0).any() else 0
        if len(rs) > 4 and typical > 1:
            if per.iloc[0] < 0.6 * typical:
                rs = rs.iloc[1:]
            if per.iloc[-1] < 0.6 * typical:
                rs = rs.iloc[:-1]
    window = int(p.get("window") or {"D": 7, "W": 4, "MS": 3}.get(freq, 3))
    out: dict[str, Any] = {"date_column": str(date_col), "freq": freq, "agg": agg, "periods": int(len(rs)), "series": {}}
    fig, ax = plt.subplots(figsize=(8.4, 4.2))
    for i, col in enumerate(rs.columns):
        s = rs[col].dropna()
        if s.empty:
            continue
        color = pal["series"][i % 8]
        roll = s.rolling(window, min_periods=max(1, window // 2)).mean()
        # Robust anomalies: distance to a centred rolling median, scaled by the global MAD.
        med = s.rolling(window * 2 + 1, center=True, min_periods=2).median()
        resid = s - med
        mad = 1.4826 * float(np.median(np.abs(resid.dropna() - np.median(resid.dropna())))) if resid.notna().any() else 0.0
        z = resid / mad if mad > 0 else resid * 0
        anomalies = s[np.abs(z) > float(p.get("z_threshold") or 3.5)]
        x = np.arange(len(s))
        slope, intercept = np.polyfit(x, s.values, 1) if len(s) > 2 else (0.0, float(s.iloc[0]))
        info: dict[str, Any] = {
            "first": float(s.iloc[0]),
            "last": float(s.iloc[-1]),
            "change_pct": round(float((s.iloc[-1] / s.iloc[0] - 1) * 100), 2) if s.iloc[0] else None,
            "trend_per_period": round(float(slope), 4),
            "mean": float(s.mean()),
            "max": {"date": str(s.idxmax().date()), "value": float(s.max())},
            "min": {"date": str(s.idxmin().date()), "value": float(s.min())},
            "anomalies": [{"date": str(d.date()), "value": float(v)} for d, v in anomalies.head(10).items()],
        }
        raw = ts[col].dropna()
        if len(raw) >= 14:
            by_wd = raw.groupby(raw.index.dayofweek).mean()
            info["weekday_profile"] = {["lun", "mar", "mié", "jue", "vie", "sáb", "dom"][int(k)]: float(v) for k, v in by_wd.items()}
        if raw.index.max() - raw.index.min() > pd.Timedelta(days=400):
            info["month_profile"] = {int(k): float(v) for k, v in raw.groupby(raw.index.month).mean().items()}
        out["series"][str(col)] = info
        ax.plot(s.index, s.values, color=color, linewidth=1.4, alpha=0.55 if len(rs.columns) == 1 else 0.9, label=str(col))
        if len(rs.columns) == 1:
            ax.plot(roll.index, roll.values, color=color, linewidth=2.2, label=f"media móvil {window}")
            ax.plot(s.index, intercept + slope * x, color=pal["text2"], linewidth=1, linestyle="--", label="tendencia")
        if not anomalies.empty:
            ax.scatter(anomalies.index, anomalies.values, s=46, color=pal["series"][7], zorder=4,
                       edgecolors=pal["surface"], linewidths=1.2, label="anomalías" if i == 0 else None)
    ax.legend(loc="upper left")
    freq_es = {"D": "día", "W": "semana", "MS": "mes", "QS": "trimestre", "YS": "año"}.get(freq, freq)
    agg_es = {"sum": "total", "mean": "media", "median": "mediana", "max": "máximo", "min": "mínimo", "count": "nº"}.get(agg, agg)
    ax.set_title(f"Evolución ({agg_es} por {freq_es})")
    fig.autofmt_xdate()
    ctx["figs"].capture(fig)
    first = next(iter(out["series"].values()), {})
    if first.get("weekday_profile"):
        fig, ax = plt.subplots(figsize=(5.6, 3.0))
        wp = first["weekday_profile"]
        ax.bar(list(wp), list(wp.values()), color=pal["series"][0], width=0.6)
        ax.grid(axis="x", visible=False)
        ax.set_title(f"Media por día de la semana · {next(iter(out['series']))}")
        ctx["figs"].capture(fig)
    return out


def a_distribution(df: Any, p: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    from scipy import stats

    plt, pal, sns = ctx["plt"], ctx["pal"], ctx["sns"]
    cols = p.get("columns") or list(_numeric(df).columns[:4])
    if isinstance(cols, str):
        cols = [cols]
    _require_cols(df, cols)
    num = _numeric(df, cols)
    group = p.get("group_by")
    out: dict[str, Any] = {}
    for c in num.columns:
        s = num[c].dropna()
        if len(s) < 3:
            continue
        q1, q3 = s.quantile([0.25, 0.75])
        iqr = q3 - q1
        outl = s[(s < q1 - 1.5 * iqr) | (s > q3 + 1.5 * iqr)]
        test = stats.shapiro(s.sample(min(len(s), 5000), random_state=0)) if len(s) <= 5000 else stats.normaltest(s)
        out[str(c)] = {
            "n": int(len(s)), "mean": float(s.mean()), "median": float(s.median()), "std": float(s.std()),
            "skew": float(s.skew()), "kurtosis": float(s.kurt()), "p5": float(s.quantile(0.05)), "p95": float(s.quantile(0.95)),
            "normality_p": float(test.pvalue), "looks_normal": bool(test.pvalue > 0.05),
            "outliers_iqr": int(len(outl)),
        }
    cols = list(num.columns)
    if not cols:
        raise ValueError("No hay columnas numéricas para estudiar la distribución.")
    fig, axes = plt.subplots(len(cols), 2 if group else 1, figsize=(8.4 if group else 6.4, 2.8 * len(cols)), squeeze=False)
    for i, c in enumerate(cols):
        ax = axes[i][0]
        sns.histplot(num[c].dropna(), kde=True, ax=ax, color=pal["series"][0], edgecolor=pal["surface"], linewidth=1)
        ax.set_title(f"Distribución de {c}", fontsize=10)
        ax.grid(axis="x", visible=False)
        if group and group in df.columns:
            ax2 = axes[i][1]
            g = df[group].astype(str)
            order = g.value_counts().index[:6].tolist()
            sub = df.assign(**{c: num[c], group: g})[lambda d: d[group].isin(order)]
            sns.boxplot(data=sub, x=c, y=group, order=order, ax=ax2, color=pal["series"][0], fliersize=2.5,
                        linewidth=1, boxprops={"alpha": 0.85})
            ax2.set_title(f"{c} por {group}", fontsize=10)
    fig.tight_layout()
    ctx["figs"].capture(fig, "Distribuciones")
    return out


def a_compare_groups(df: Any, p: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    from scipy import stats

    plt, pal, sns = ctx["plt"], ctx["pal"], ctx["sns"]
    value, group = p.get("value_column"), p.get("group_column")
    if not value or not group:
        raise ValueError("Indica `value_column` y `group_column`.")
    _require_cols(df, [value, group])
    sub = df[[group]].astype(str).assign(v=_numeric(df, [value])[value]).dropna()
    order = sub[group].value_counts().index[:8].tolist()
    sub = sub[sub[group].isin(order)]
    samples = [sub.loc[sub[group] == g, "v"].values for g in order]
    summary = sub.groupby(group)["v"].agg(["count", "mean", "median", "std"]).loc[order].round(3)
    out: dict[str, Any] = {"summary": summary}
    valid = [s for s in samples if len(s) >= 2]
    if len(valid) == 2:
        t = stats.ttest_ind(*valid, equal_var=False)
        u = stats.mannwhitneyu(*valid)
        d = (valid[0].mean() - valid[1].mean()) / (((valid[0].var(ddof=1) + valid[1].var(ddof=1)) / 2) ** 0.5 or 1)
        out["tests"] = {"welch_t_p": float(t.pvalue), "mann_whitney_p": float(u.pvalue), "cohens_d": float(d)}
    elif len(valid) > 2:
        out["tests"] = {"anova_p": float(stats.f_oneway(*valid).pvalue), "kruskal_p": float(stats.kruskal(*valid).pvalue)}
    fig, ax = plt.subplots(figsize=(7.2, 0.7 * len(order) + 1.6))
    sns.violinplot(data=sub, x="v", y=group, order=order, ax=ax, color=pal["series"][0], inner="quartile",
                   linewidth=1, saturation=0.9, cut=0)
    ax.set_xlabel(str(value))
    ax.set_ylabel("")
    ax.grid(axis="y", visible=False)
    ax.set_title(f"{value} por {group}")
    ctx["figs"].capture(fig)
    return out


_WEEKDAYS_ES = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
_MONTHS_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
_DERIVED = {
    "mes": "month", "month": "month", "dia_semana": "weekday", "dia_de_la_semana": "weekday", "día_semana": "weekday",
    "día_de_la_semana": "weekday", "weekday": "weekday", "day_of_week": "weekday", "dayofweek": "weekday",
    "año": "year", "anio": "year", "ano": "year", "year": "year", "semana": "week", "week": "week",
    "hora": "hour", "hour": "hour", "trimestre": "quarter", "quarter": "quarter", "dia": "day", "día": "day",
    "day": "day", "dia_mes": "day", "fecha_dia": "date", "date": "date",
}


def _derive_date_parts(df: Any, wanted: list[str], date_col: str | None) -> Any:
    """Create missing columns like 'mes' / 'dia_semana' / 'año' from the date column (ordered categoricals)."""
    import pandas as pd

    missing = [c for c in wanted if c and c not in df.columns and c.lower() in _DERIVED]
    if not missing:
        return df
    if not date_col:
        date_col = next((c for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])), None)
    if not date_col or date_col not in df.columns:
        return df
    dt = _parse_dates(df, date_col)
    out = df.copy()
    for col in missing:
        part = _DERIVED[col.lower()]
        if part == "month":
            out[col] = pd.Categorical([_MONTHS_ES[m - 1] if m == m else None for m in dt.dt.month], categories=_MONTHS_ES, ordered=True)
        elif part == "weekday":
            out[col] = pd.Categorical([_WEEKDAYS_ES[d] if d == d else None for d in dt.dt.dayofweek], categories=_WEEKDAYS_ES, ordered=True)
        elif part == "year":
            out[col] = dt.dt.year
        elif part == "week":
            out[col] = dt.dt.isocalendar().week.astype("Int64")
        elif part == "hour":
            out[col] = dt.dt.hour
        elif part == "quarter":
            out[col] = "T" + dt.dt.quarter.astype("Int64").astype(str)
        elif part == "day":
            out[col] = dt.dt.day
        elif part == "date":
            out[col] = dt.dt.normalize()
    return out


def a_chart(df: Any, p: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    """Generic chart: line, bar, barh, scatter, hist, box, violin, heatmap, area, pie, pairplot."""
    import numpy as np

    plt, pal, sns, pd = ctx["plt"], ctx["pal"], ctx["sns"], ctx["pd"]
    kind = str(p.get("kind") or "bar").lower()
    x, y, hue = p.get("x"), p.get("y"), p.get("hue")
    value = p.get("value")
    ys = y if isinstance(y, list) else ([y] if y else [])
    df = _derive_date_parts(df, [c for c in [x, hue, value, *ys] if isinstance(c, str)], p.get("date_column"))
    if kind == "heatmap" and x and ys and value:
        _require_cols(df, [x, ys[0], value])
    else:
        _require_cols(df, [c for c in [x, hue, *ys] if c])
    needs_y = {"line": False, "area": False, "bar": True, "barh": True, "scatter": True, "pie": True, "box": False,
               "violin": False, "hist": False, "heatmap": False, "pairplot": False}
    if needs_y.get(kind) and not ys:
        raise ValueError(f"La gráfica '{kind}' necesita `x` (categoría) e `y` (columna numérica).")
    if kind in {"bar", "barh", "scatter", "pie"} and not x:
        raise ValueError(f"La gráfica '{kind}' necesita `x`.")
    if kind == "hist" and not (x or ys):
        raise ValueError("El histograma necesita `x` (columna numérica).")
    agg = p.get("agg")
    title = p.get("title") or ""
    data = df.copy()
    if x and p.get("x_is_date"):
        data[x] = _parse_dates(data, x)
    numeric_targets = [value] if (kind == "heatmap" and value) else ys
    for c in numeric_targets:
        if c in data.columns and not isinstance(data[c].dtype, pd.CategoricalDtype):
            conv = pd.to_numeric(data[c], errors="coerce")
            if conv.notna().any():
                data[c] = conv
    if agg and x and ys and kind in {"bar", "barh", "line", "area", "pie"}:
        keys = [x] + ([hue] if hue else [])
        data = data.groupby(keys, dropna=True)[ys].agg(agg).reset_index()
    top_n = int(p.get("top_n") or 0)
    if top_n and x and ys and kind in {"bar", "barh", "pie"} and not hue:
        data = data.sort_values(ys[0], ascending=False)
        if len(data) > top_n:
            rest = data.iloc[top_n:][ys].sum()
            data = pd.concat([data.iloc[:top_n], pd.DataFrame([{x: "Otros", **rest.to_dict()}])], ignore_index=True)
    if hue and data[hue].nunique() > 8:
        keep = data[hue].value_counts().index[:7]
        data[hue] = data[hue].where(data[hue].isin(keep), "Otros")
    fig, ax = plt.subplots(figsize=p.get("figsize") or (7.6, 4.4))
    series_colors = pal["series"]
    if kind in {"line", "area"}:
        if hue:
            sns.lineplot(data=data, x=x, y=ys[0], hue=hue, ax=ax, palette=series_colors[: data[hue].nunique()], marker=None)
        else:
            for i, c in enumerate(ys or [c for c in _numeric(data).columns if c != x][:4]):
                d = data.sort_values(x) if x else data
                xs = d[x] if x else d.index
                ax.plot(xs, d[c], color=series_colors[i % 8], label=str(c))
                if kind == "area":
                    ax.fill_between(xs, d[c], alpha=0.18, color=series_colors[i % 8])
            if len(ys) > 1:
                ax.legend()
        if x and pd.api.types.is_datetime64_any_dtype(data[x]):
            fig.autofmt_xdate()
    elif kind in {"bar", "barh"}:
        orient = "h" if kind == "barh" else "v"
        if orient == "h":
            sns.barplot(data=data, y=x, x=ys[0], hue=hue, ax=ax, orient="h", errorbar=None, width=0.7,
                        palette=series_colors[: data[hue].nunique()] if hue else None,
                        color=None if hue else series_colors[0])
            ax.grid(axis="y", visible=False)
        else:
            sns.barplot(data=data, x=x, y=ys[0], hue=hue, ax=ax, errorbar=None, width=0.7,
                        palette=series_colors[: data[hue].nunique()] if hue else None,
                        color=None if hue else series_colors[0])
            ax.grid(axis="x", visible=False)
            if data[x].astype(str).str.len().max() > 8 or data[x].nunique() > 8:
                plt.setp(ax.get_xticklabels(), rotation=35, ha="right")
    elif kind == "scatter":
        if hue:
            sns.scatterplot(data=data, x=x, y=ys[0], hue=hue, ax=ax, s=28, edgecolor=pal["surface"],
                            palette=series_colors[: data[hue].nunique()])
        else:
            ax.scatter(data[x], data[ys[0]], s=20, alpha=0.75, color=series_colors[0], edgecolors="none")
        if p.get("trendline", True):
            sub = data[[x, ys[0]]].apply(pd.to_numeric, errors="coerce").dropna()
            if len(sub) > 2 and sub[x].nunique() > 1:
                m, b = np.polyfit(sub[x], sub[ys[0]], 1)
                xs = np.linspace(sub[x].min(), sub[x].max(), 50)
                ax.plot(xs, m * xs + b, color=pal["text2"], linestyle="--", linewidth=1.2)
    elif kind == "hist":
        col = x or ys[0]
        sns.histplot(data=data, x=col, hue=hue, ax=ax, kde=bool(p.get("kde", True)), edgecolor=pal["surface"],
                     color=None if hue else series_colors[0], bins=p.get("bins") or "auto",
                     palette=series_colors[: data[hue].nunique()] if hue else None)
        ax.grid(axis="x", visible=False)
    elif kind in {"box", "violin"}:
        fn = sns.boxplot if kind == "box" else sns.violinplot
        fn(data=data, x=ys[0] if ys else None, y=x, ax=ax, color=series_colors[0], linewidth=1)
        ax.grid(axis="y", visible=False)
    elif kind == "heatmap":
        if x and ys and value:
            mat = data.pivot_table(index=ys[0], columns=x, values=value, aggfunc=agg or "mean", observed=False)
        elif x and ys and hue:
            mat = data.pivot_table(index=x, columns=hue, values=ys[0], aggfunc=agg or "mean", observed=False)
        else:
            mat = _numeric(data, ys or None)
        sns.heatmap(mat, cmap=_sequential_cmap(pal), ax=ax, linewidths=1, linecolor=pal["surface"],
                    annot=mat.size <= 120, fmt=".1f", annot_kws={"fontsize": 8})
        ax.grid(False)
    elif kind == "pie":
        d = data[[x, ys[0]]].dropna().sort_values(ys[0], ascending=False)
        if len(d) > 6:
            d = pd.concat([d.iloc[:5], pd.DataFrame([{x: "Otros", ys[0]: d.iloc[5:][ys[0]].sum()}])])
        colors = [series_colors[i] if lab != "Otros" else pal["neutral"] for i, lab in enumerate(d[x])]
        ax.pie(d[ys[0]], labels=d[x].astype(str), colors=colors, autopct="%1.0f%%", startangle=90, counterclock=False,
               wedgeprops={"width": 0.42, "edgecolor": pal["surface"], "linewidth": 2},
               textprops={"color": pal["text"], "fontsize": 9})
        ax.axis("equal")
        ax.grid(False)
    elif kind == "pairplot":
        plt.close(fig)
        cols = ys or list(_numeric(data).columns[:5])
        g = sns.pairplot(data[cols + ([hue] if hue else [])].dropna(), hue=hue, corner=True, height=1.9,
                         palette=series_colors[: data[hue].nunique()] if hue else None,
                         plot_kws={"s": 12, "alpha": 0.7, "edgecolor": "none"},
                         diag_kws={"color": series_colors[0]} if not hue else {})
        g.figure.suptitle(title or "Relaciones entre variables", x=0.01, ha="left", fontweight="bold", color=pal["text"])
        ctx["figs"].capture(g.figure, title or "Relaciones entre variables")
        return {"kind": kind, "columns": cols}
    else:
        raise ValueError(f"Tipo de gráfica no soportado: {kind}")
    if title:
        ax.set_title(title)
    if p.get("xlabel"):
        ax.set_xlabel(p["xlabel"])
    if p.get("ylabel"):
        ax.set_ylabel(p["ylabel"])
    ctx["figs"].capture(fig, title)
    return {"kind": kind, "rows_plotted": int(len(data))}


_COLUMN_PARAMS = (
    "x", "y", "hue", "value", "target", "features", "columns", "value_columns", "value_column", "group_column",
    "group_by", "date_column", "color_by",
)


def _norm(text: str) -> str:
    import unicodedata

    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    return "".join(ch for ch in t if ch.isalnum())


def _resolve_column_params(df: Any, params: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Map near-miss column names ('gasto' → 'gasto_eur', 'Sueño' → 'horas_sueno') when the match is unique."""
    cols = [str(c) for c in df.columns]
    by_norm = {_norm(c): c for c in cols}
    fixes: dict[str, str] = {}

    def fix(name: Any) -> Any:
        if not isinstance(name, str) or name in cols or name.lower() in _DERIVED:
            return name
        n = _norm(name)
        if n in by_norm:
            fixes[name] = by_norm[n]
            return by_norm[n]
        cands = [c for c in cols if n and (_norm(c).startswith(n) or n in _norm(c))]
        if len(cands) == 1:
            fixes[name] = cands[0]
            return cands[0]
        return name

    out = dict(params)
    for key in _COLUMN_PARAMS:
        val = out.get(key)
        if isinstance(val, list):
            out[key] = [fix(v) for v in val]
        elif val is not None:
            out[key] = fix(val)
    return out, fixes


ANALYSES: dict[str, Callable[[Any, dict[str, Any], dict[str, Any]], dict[str, Any]]] = {
    "profile": a_profile,
    "correlation": a_correlation,
    "pca": a_pca,
    "clustering": a_clustering,
    "regression": a_regression,
    "timeseries": a_timeseries,
    "distribution": a_distribution,
    "compare_groups": a_compare_groups,
    "chart": a_chart,
}


# --------------------------------------------------------------------------------------------
# User code
# --------------------------------------------------------------------------------------------
SAFE_BUILTINS = (
    "abs all any bool dict divmod enumerate filter float format frozenset int isinstance issubclass iter len list "
    "map max min next pow print range repr reversed round set slice sorted str sum tuple zip complex bin hex oct ord "
    "chr hash id callable ValueError TypeError KeyError IndexError ZeroDivisionError Exception RuntimeError "
    "ArithmeticError StopIteration AssertionError True False None NotImplemented type"
).split()

ALLOWED_IMPORT_ROOTS = {
    "numpy", "pandas", "scipy", "sklearn", "matplotlib", "seaborn", "math", "statistics", "datetime", "itertools",
    "collections", "functools", "re", "json", "random", "string", "textwrap", "decimal", "fractions", "operator",
    "calendar", "typing", "dataclasses", "warnings", "cycler", "time",
}


def _restricted_import(name: str, globals_: Any = None, locals_: Any = None, fromlist: Any = (), level: int = 0) -> Any:
    if level == 0 and (name in sys.modules or name.split(".")[0] in ALLOWED_IMPORT_ROOTS):
        return __import__(name, globals_, locals_, fromlist, level)
    if level or name.split(".")[0] not in ALLOWED_IMPORT_ROOTS:
        raise ImportError(f"Import no permitido en el entorno de análisis: {name}")
    return __import__(name, globals_, locals_, fromlist, level)


def run_user_code(code: str, dfs: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    import builtins

    safe = {n: getattr(builtins, n) for n in SAFE_BUILTINS if hasattr(builtins, n)}
    safe["__import__"] = _restricted_import
    sink: FigureSink = ctx["figs"]
    result: dict[str, Any] = {}
    namespace: dict[str, Any] = {
        "__builtins__": safe,
        "__name__": "analisis",
        "pd": ctx["pd"],
        "np": ctx["np"],
        "plt": ctx["plt"],
        "sns": ctx["sns"],
        "stats": ctx["stats"],
        "dfs": dfs,
        "df": next(iter(dfs.values())) if dfs else None,
        "PALETTE": ctx["pal"]["series"],
        "result": result,
        "show": lambda title="", fig=None: sink.capture(fig, title),
    }
    exec(compile(code, "<analisis>", "exec"), namespace)  # noqa: S102 - validated + jailed
    sink.flush_open()
    res = namespace.get("result", result)
    return res if isinstance(res, dict) else {"result": res}


# --------------------------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------------------------
def main() -> None:
    real_stdout = sys.stdout
    job = json.loads(sys.stdin.read() or "{}")
    payload: dict[str, Any] = {"ok": False}
    captured = io.StringIO()
    try:
        warnings.filterwarnings("ignore")
        mods = _preimport()
        pal = _setup_matplotlib(str(job.get("theme") or "dark"))
        _warm_fonts()
        pd = mods["pd"]
        dfs: dict[str, Any] = {}
        for alias, path in (job.get("datasets") or {}).items():
            dfs[str(alias)] = pd.read_pickle(path)
        _disable_network()
        jailed = _drop_privileges([str(p) for p in job.get("protect") or []]) if job.get("jail", True) else False
        ctx = {**mods, "pal": pal, "figs": FigureSink(mods["plt"])}
        sys.stdout = captured
        if job.get("mode") == "code":
            result = run_user_code(str(job.get("code") or ""), dfs, ctx)
        else:
            name = str(job.get("analysis") or "")
            fn = ANALYSES.get(name)
            if fn is None:
                raise ValueError(f"Análisis desconocido: {name}. Opciones: {sorted(ANALYSES)}")
            if not dfs:
                raise ValueError("No hay dataset cargado.")
            df = next(iter(dfs.values()))
            params, fixes = _resolve_column_params(df, dict(job.get("params") or {}))
            result = fn(df, params, ctx)
            if fixes and isinstance(result, dict):
                result["columnas_interpretadas"] = fixes
            ctx["figs"].flush_open()
        payload = {"ok": True, "result": _clean(result), "figures": ctx["figs"].items, "jailed": jailed}
    except BaseException as exc:  # noqa: BLE001 - report everything to the parent
        tb = traceback.extract_tb(exc.__traceback__)
        where = next((f"línea {fr.lineno}" for fr in reversed(tb) if fr.filename == "<analisis>"), "")
        payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:1500], "where": where}
    finally:
        sys.stdout = real_stdout
    out = captured.getvalue()
    if out:
        payload["stdout"] = out[:MAX_STDOUT_CHARS]
    real_stdout.write(json.dumps(payload, ensure_ascii=False, default=str))
    real_stdout.flush()


if __name__ == "__main__":
    main()
