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
    # Same "Teatro" palette as the web app (web/src/components/artifacts/EChartsArtifact.tsx).
    "dark": {
        "surface": "#14121a",
        "text": "#f6f1e7",
        "text2": "#b9b0a2",
        "grid": "#2a2733",
        "series": ["#e89b48", "#df6c4f", "#e6ba73", "#63a389", "#8b7eb8", "#788496", "#c98aa8", "#5f8fa8"],
        "neutral": "#4b4654",
    },
    "light": {
        "surface": "#faf7f0",
        "text": "#1c1917",
        "text2": "#57534e",
        "grid": "#e7e0d3",
        "series": ["#c27422", "#c25338", "#b38333", "#2b7a5b", "#645896", "#57534e", "#a3557a", "#3f6f88"],
        "neutral": "#cfc6b6",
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

    return LinearSegmentedColormap.from_list("ian_div", [pal["series"][4], pal["neutral"], pal["series"][0]])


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
    ctx["cache"] = {k: v for k, v in locals().items() if k not in {"ctx", "plt", "sns", "pd", "fig", "ax", "axes", "g"}}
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
    ctx["cache"] = {k: v for k, v in locals().items() if k not in {"ctx", "plt", "sns", "pd", "fig", "ax", "axes", "g"}}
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
    ctx["cache"] = {k: v for k, v in locals().items() if k not in {"ctx", "plt", "sns", "pd", "fig", "ax", "axes", "g"}}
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
    ctx["cache"] = {k: v for k, v in locals().items() if k not in {"ctx", "plt", "sns", "pd", "fig", "ax", "axes", "g"}}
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
    ctx["cache"] = {k: v for k, v in locals().items() if k not in {"ctx", "plt", "sns", "pd", "fig", "ax", "axes", "g"}}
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
    ctx["cache"] = {k: v for k, v in locals().items() if k not in {"ctx", "plt", "sns", "pd", "fig", "ax", "axes", "g"}}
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
    ctx["cache"] = {k: v for k, v in locals().items() if k not in {"ctx", "plt", "sns", "pd", "fig", "ax", "axes", "g"}}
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
    ctx["cache"] = {k: v for k, v in locals().items() if k not in {"ctx", "plt", "sns", "pd", "fig", "ax", "axes", "g"}}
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
        ctx["cache"] = {k: v for k, v in locals().items() if k not in {"ctx", "plt", "sns", "pd", "fig", "ax", "axes", "g"}}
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
    ctx["cache"] = {k: v for k, v in locals().items() if k not in {"ctx", "plt", "sns", "pd", "fig", "ax", "axes", "g"}}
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
# Native report (rendered by the web with ECharts + the app's "Teatro" theme)
# --------------------------------------------------------------------------------------------
# Colours are tokens resolved by the frontend for the active theme (light/dark):
#   "$c0".."$c5" categorical slots · "$muted" · "$text" · "$surface" · "$diverging" · "$sequential"
_GRID = {"left": 6, "right": 18, "top": 34, "bottom": 6, "containLabel": True}
MAX_POINTS = 1500


class NativeReport:
    def __init__(self) -> None:
        self.label = ""
        self.subtitle = ""
        self.kpis: list[dict[str, Any]] = []
        self.charts: list[dict[str, Any]] = []
        self.tables: list[dict[str, Any]] = []
        self.notes: list[str] = []

    def kpi(self, label: str, value: Any, unit: str = "", hint: str = "", tone: str = "") -> None:
        if len(self.kpis) < 6:
            self.kpis.append({"label": str(label)[:40], "value": _es(value) if not isinstance(value, str) else value[:40],
                              "unit": str(unit or "")[:8], "hint": str(hint or "")[:60], "tone": tone})

    def chart(self, title: str, option: dict[str, Any], height: int = 320) -> None:
        if len(self.charts) < 6:
            self.charts.append({"title": str(title)[:60] or "Gráfica", "option": option, "height": int(max(200, min(height, 640)))})

    def table(self, title: str, columns: list[str], rows: list[list[Any]]) -> None:
        if len(self.tables) < 3 and columns and rows:
            self.tables.append({"title": str(title)[:60], "columns": [str(c)[:30] for c in columns],
                                "rows": [[_cell(v) for v in r] for r in rows[:30]]})

    def note(self, text: str) -> None:
        if text and len(self.notes) < 3:
            self.notes.append(str(text)[:240])

    def empty(self) -> bool:
        return not (self.charts or self.kpis or self.tables)

    def to_dict(self) -> dict[str, Any]:
        return {"label": self.label, "subtitle": self.subtitle, "kpis": self.kpis, "charts": self.charts,
                "tables": self.tables, "notes": self.notes}


def _num_or_none(v: Any, nd: int = 4) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, nd)


def _es(v: Any, nd: int | None = None) -> str:
    """Spanish number formatting for KPI/table cells (1.234,5)."""
    f = _num_or_none(v, 6)
    if f is None:
        return "—" if v is None else str(v)[:40]
    if nd is None:
        a = abs(f)
        nd = 0 if a >= 1000 or float(f).is_integer() else (1 if a >= 100 else (2 if a >= 1 else 3))
    txt = f"{f:,.{nd}f}"
    return txt.replace(",", "§").replace(".", ",").replace("§", ".")


def _cell(v: Any) -> Any:
    if isinstance(v, str):
        return v[:60]
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "sí" if v else "no"
    f = _num_or_none(v, 6)
    return _es(f) if f is not None else str(v)[:60]


def _p_txt(pv: Any) -> str:
    f = _num_or_none(pv, 6)
    if f is None:
        return "—"
    return "< 0,001" if f < 0.001 else _es(f, 3)


def _sample(n: int, cap: int = MAX_POINTS) -> Any:
    import numpy as np

    if n <= cap:
        return np.arange(n)
    return np.linspace(0, n - 1, cap).astype(int)


def _hist_option(values: Any, unit_name: str = "", bins: int | None = None, kde: bool = False) -> dict[str, Any]:
    import numpy as np

    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) == 0:
        return {}
    nb = bins or int(min(24, max(6, round(math.sqrt(len(v))))))
    counts, edges = np.histogram(v, bins=nb)
    centers = (edges[:-1] + edges[1:]) / 2
    labels = [_es(c) for c in centers]
    series: list[dict[str, Any]] = [{
        "type": "bar", "name": "Frecuencia", "data": [int(c) for c in counts], "barCategoryGap": "8%",
        "itemStyle": {"color": "$c0", "borderRadius": [4, 4, 0, 0]},
    }]
    if kde and len(v) > 5 and np.std(v) > 0:
        try:
            from scipy.stats import gaussian_kde

            dens = gaussian_kde(v)(centers) * len(v) * (edges[1] - edges[0])
            series.append({"type": "line", "name": "Densidad", "data": [round(float(d), 2) for d in dens], "smooth": True,
                           "symbol": "none", "lineStyle": {"width": 2, "color": "$c1"}, "z": 3})
        except Exception:
            pass
    return {
        "tooltip": {"trigger": "axis"},
        "grid": _GRID,
        "xAxis": {"type": "category", "data": labels, "name": unit_name, "nameLocation": "middle", "nameGap": 26,
                  "axisLabel": {"hideOverlap": True}},
        "yAxis": {"type": "value", "name": "nº", "minInterval": 1},
        "series": series,
    }


def _boxplot_stats(values: Any) -> tuple[list[float], list[float]]:
    import numpy as np

    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) == 0:
        return [0, 0, 0, 0, 0], []
    q1, med, q3 = np.percentile(v, [25, 50, 75])
    iqr = q3 - q1
    lo = float(v[v >= q1 - 1.5 * iqr].min())
    hi = float(v[v <= q3 + 1.5 * iqr].max())
    outl = v[(v < lo) | (v > hi)]
    return [round(lo, 3), round(float(q1), 3), round(float(med), 3), round(float(q3), 3), round(hi, 3)], [round(float(o), 3) for o in outl[:60]]


def _box_option(groups: list[str], samples: list[Any], value_name: str, means: list[float] | None = None) -> dict[str, Any]:
    stats_ = [_boxplot_stats(s) for s in samples]
    series: list[dict[str, Any]] = [{
        "type": "boxplot", "name": value_name, "data": [s[0] for s in stats_],
        "itemStyle": {"color": "$c0soft", "borderColor": "$c0", "borderWidth": 1.5}, "boxWidth": ["30%", "55%"],
    }]
    outliers = [[o, i] for i, s in enumerate(stats_) for o in s[1]]
    if outliers:
        series.append({"type": "scatter", "name": "Atípicos", "data": outliers, "symbolSize": 6, "itemStyle": {"color": "$muted"}})
    if means is not None:
        series.append({"type": "scatter", "name": "Media", "data": [[round(float(m), 3), i] for i, m in enumerate(means)],
                       "symbol": "diamond", "symbolSize": 11, "itemStyle": {"color": "$c1", "borderColor": "$surface", "borderWidth": 1.5}, "z": 4})
    return {
        "tooltip": {"trigger": "item"},
        "grid": {**_GRID, "left": 10},
        "xAxis": {"type": "value", "name": value_name, "nameLocation": "middle", "nameGap": 26, "scale": True},
        "yAxis": {"type": "category", "data": groups, "inverse": True},
        "series": series,
    }


def _scatter_option(x: Any, y: Any, x_name: str, y_name: str, trend: bool = True, groups: Any = None,
                    group_name: str = "") -> dict[str, Any]:
    import numpy as np

    xs = np.asarray(x, dtype=float)
    ys = np.asarray(y, dtype=float)
    mask = np.isfinite(xs) & np.isfinite(ys)
    series: list[dict[str, Any]] = []
    if groups is not None:
        g = np.asarray(groups)[mask]
        xs_, ys_ = xs[mask], ys[mask]
        cats = list(dict.fromkeys(g.tolist()))
        for i, cat in enumerate(cats[:6]):
            m = g == cat
            idx = _sample(int(m.sum()), MAX_POINTS // max(1, len(cats)))
            pts = np.c_[xs_[m], ys_[m]][idx]
            series.append({"type": "scatter", "name": str(cat), "data": [[round(float(a), 4), round(float(b), 4)] for a, b in pts],
                           "symbolSize": 7, "itemStyle": {"color": f"$c{i}", "opacity": 0.8, "borderColor": "$surface", "borderWidth": 0.6}})
    else:
        idx = _sample(int(mask.sum()))
        pts = np.c_[xs[mask], ys[mask]][idx]
        series.append({"type": "scatter", "name": y_name, "data": [[round(float(a), 4), round(float(b), 4)] for a, b in pts],
                       "symbolSize": 7, "itemStyle": {"color": "$c0", "opacity": 0.75, "borderColor": "$surface", "borderWidth": 0.6}})
    if trend and mask.sum() > 2 and np.ptp(xs[mask]) > 0:
        m_, b_ = np.polyfit(xs[mask], ys[mask], 1)
        x0, x1 = float(xs[mask].min()), float(xs[mask].max())
        series.append({"type": "line", "name": "Tendencia", "data": [[round(x0, 4), round(m_ * x0 + b_, 4)], [round(x1, 4), round(m_ * x1 + b_, 4)]],
                       "symbol": "none", "lineStyle": {"width": 2, "type": "dashed", "color": "$muted"}, "tooltip": {"show": False}, "z": 3})
    opt: dict[str, Any] = {
        "tooltip": {"trigger": "item"},
        "grid": {**_GRID, "bottom": 22, "left": 14},
        "xAxis": {"type": "value", "name": x_name, "nameLocation": "middle", "nameGap": 28, "scale": True},
        "yAxis": {"type": "value", "name": y_name, "scale": True},
        "series": series,
    }
    if groups is not None:
        opt["legend"] = {"top": 0, "right": 0, "data": [s["name"] for s in series if s["type"] == "scatter"]}
    return opt


def _bar_option(labels: list[str], values: list[Any], horizontal: bool = False, name: str = "", signed: bool = False,
                unit: str = "") -> dict[str, Any]:
    data = []
    for v in values:
        f = _num_or_none(v, 4)
        item: dict[str, Any] = {"value": f}
        if signed and f is not None and f < 0:
            item["itemStyle"] = {"color": "$c1"}
        data.append(item)
    cat_axis = {"type": "category", "data": [str(l)[:28] for l in labels], "axisLabel": {"hideOverlap": True}}
    val_axis = {"type": "value", "name": name}
    radius = [0, 4, 4, 0] if horizontal else [4, 4, 0, 0]
    opt = {
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
        "grid": _GRID,
        "xAxis": val_axis if horizontal else cat_axis,
        "yAxis": {**cat_axis, "inverse": True} if horizontal else val_axis,
        "series": [{"type": "bar", "name": name or "valor", "data": data, "barMaxWidth": 34,
                    "itemStyle": {"color": "$c0", "borderRadius": radius}}],
    }
    if unit:
        opt["_unit"] = unit
    return opt


def n_profile(df: Any, p: dict[str, Any], out: dict[str, Any], c: dict[str, Any], r: NativeReport) -> None:
    num = c["num"]
    r.label = "Perfil del dataset"
    r.kpi("Filas", len(df))
    r.kpi("Columnas", df.shape[1])
    missing = float(df.isna().mean().mean() * 100)
    r.kpi("Celdas vacías", _es(missing, 1), "%", tone="warn" if missing > 5 else "")
    r.kpi("Filas duplicadas", out.get("duplicated_rows", 0), tone="warn" if out.get("duplicated_rows") else "")
    for col in list(num.columns)[:6]:
        r.chart(str(col), _hist_option(num[col].dropna(), str(col), kde=True), 280)
    if not num.empty:
        rows = []
        for col in num.columns[:12]:
            s = num[col]
            rows.append([str(col), s.mean(), s.median(), s.std(), s.min(), s.max(), f"{_es(s.isna().mean() * 100, 1)} %"])
        r.table("Resumen numérico", ["Variable", "Media", "Mediana", "Desv.", "Mín", "Máx", "Vacías"], rows)
    if out.get("missing_pct"):
        worst = sorted(out["missing_pct"].items(), key=lambda kv: -kv[1])[:3]
        r.note("Columnas con más vacíos: " + ", ".join(f"{k} ({_es(v, 1)} %)" for k, v in worst) + ".")


def n_correlation(df: Any, p: dict[str, Any], out: dict[str, Any], c: dict[str, Any], r: NativeReport) -> None:
    corr, num, pairs, method = c["corr"], c["num"], c["pairs"], c["method"]
    r.label = "Correlaciones"
    r.subtitle = {"pearson": "Pearson (lineal)", "spearman": "Spearman (por rangos)", "kendall": "Kendall"}[method]
    cols = [str(x) for x in corr.columns]
    valid = [x for x in pairs if x["r"] == x["r"]]
    if valid:
        top = valid[0]
        r.kpi("Relación más fuerte", _es(top["r"], 2), hint=f"{top['a']} ↔ {top['b']}", tone="pos" if top["r"] > 0 else "neg")
    sig = sum(1 for x in valid if x["p_value"] < 0.05)
    r.kpi("Pares significativos", f"{sig}/{len(valid)}", hint="p < 0,05")
    r.kpi("Variables", len(cols))
    r.kpi("Observaciones", int(num.dropna().shape[0]))
    xs, ys = cols[:-1], cols[1:]
    data = []
    for i, a in enumerate(xs):
        for j, b in enumerate(ys):
            if cols.index(a) < cols.index(b):
                data.append([i, j, _num_or_none(corr.loc[a, b], 2)])
    many = len(cols) > 7
    r.chart("Matriz", {
        "tooltip": {"position": "top"},
        "grid": {"left": 6, "right": 10, "top": 10, "bottom": 52, "containLabel": True},
        "xAxis": {"type": "category", "data": xs, "splitArea": {"show": False}, "axisLabel": {"rotate": 35 if many else 0, "interval": 0}},
        "yAxis": {"type": "category", "data": ys, "inverse": True, "axisLabel": {"interval": 0}},
        "visualMap": {"min": -1, "max": 1, "calculable": False, "orient": "horizontal", "left": "center", "bottom": 0,
                      "itemWidth": 10, "itemHeight": 140, "inRange": {"color": "$diverging"}, "text": ["+1", "−1"]},
        "series": [{"type": "heatmap", "name": f"r ({method})", "data": data,
                    "label": {"show": len(cols) <= 10, "fontSize": 11},
                    "itemStyle": {"borderColor": "$surface", "borderWidth": 3, "borderRadius": 6},
                    "emphasis": {"itemStyle": {"borderColor": "$text", "borderWidth": 1}}}],
    }, 110 + 38 * len(ys))
    for pr in valid[:2]:
        sub = num[[pr["a"], pr["b"]]].dropna()
        r.chart(f"{pr['a']} vs {pr['b']}", _scatter_option(sub[pr["a"]], sub[pr["b"]], pr["a"], pr["b"]), 320)
    r.table("Pares más relacionados", ["Variable A", "Variable B", "r", "p-valor", "n"],
            [[x["a"], x["b"], _es(x["r"], 2), _p_txt(x["p_value"]), x["n"]] for x in valid[:10]])
    r.note("Correlación no implica causalidad: indica que dos variables se mueven juntas, no que una cause la otra.")


def n_pca(df: Any, p: dict[str, Any], out: dict[str, Any], c: dict[str, Any], r: NativeReport) -> None:
    import numpy as np

    evr, scores, loadings, num = c["evr"], c["scores"], c["loadings"], c["num"]
    r.label = "PCA · componentes principales"
    r.subtitle = f"{num.shape[1]} variables estandarizadas"
    r.kpi("PC1", _es(evr[0] * 100, 1), "%", hint="varianza explicada")
    r.kpi("PC2", _es(evr[1] * 100, 1), "%")
    r.kpi("PC1 + PC2", _es((evr[0] + evr[1]) * 100, 1), "%")
    r.kpi("Componentes para 80 %", out["components_for_80pct"])
    color_by = p.get("color_by")
    groups = None
    if color_by and color_by in df.columns:
        g = df.loc[num.index, color_by].astype(str)
        keep = g.value_counts().index[:3].tolist()
        groups = g.where(g.isin(keep), "Otros").values
    opt = _scatter_option(scores[:, 0], scores[:, 1], f"PC1 · {_es(evr[0] * 100, 1)} %", f"PC2 · {_es(evr[1] * 100, 1)} %",
                          trend=False, groups=groups, group_name=str(color_by or ""))
    for s_ in opt["series"]:
        if s_["name"] == "Otros":
            s_["itemStyle"]["color"] = "$muted"
    scale = float(np.abs(scores[:, :2]).max()) * 0.85
    top_vars = (loadings[["PC1", "PC2"]] ** 2).sum(axis=1).sort_values(ascending=False).head(8).index
    for var in top_vars:
        lx, ly = float(loadings.loc[var, "PC1"]) * scale, float(loadings.loc[var, "PC2"]) * scale
        opt["series"].append({"type": "line", "name": str(var), "data": [[0, 0], [round(lx, 3), round(ly, 3)]],
                              "symbol": ["none", "arrow"], "symbolSize": 9, "lineStyle": {"width": 1.6, "color": "$text"},
                              "itemStyle": {"color": "$text"}, "endLabel": {"show": True, "formatter": "{a}", "fontSize": 11},
                              "tooltip": {"show": False}, "z": 5, "silent": True})
    r.chart("Mapa (biplot)", opt, 400)
    xs = [f"PC{i + 1}" for i in range(len(evr))]
    r.chart("Varianza explicada", {
        "tooltip": {"trigger": "axis"},
        "grid": _GRID,
        "legend": {"top": 0, "right": 0},
        "xAxis": {"type": "category", "data": xs},
        "yAxis": {"type": "value", "name": "%", "max": 100},
        "series": [
            {"type": "bar", "name": "Por componente", "data": [round(float(v) * 100, 1) for v in evr], "barMaxWidth": 38,
             "itemStyle": {"color": "$c0", "borderRadius": [4, 4, 0, 0]},
             "markLine": {"silent": True, "symbol": "none", "data": [{"yAxis": 80}], "lineStyle": {"type": "dashed", "color": "$muted"},
                          "label": {"formatter": "80 %", "color": "$muted"}}},
            {"type": "line", "name": "Acumulada", "data": [round(float(v) * 100, 1) for v in np.cumsum(evr)],
             "symbolSize": 7, "lineStyle": {"width": 2.2, "color": "$c1"}, "itemStyle": {"color": "$c1"}},
        ],
    }, 300)
    rows = [[str(v), _es(loadings.loc[v, "PC1"], 2), _es(loadings.loc[v, "PC2"], 2)] for v in top_vars]
    r.table("Peso de cada variable (cargas)", ["Variable", "PC1", "PC2"], rows)
    r.note("Las flechas indican hacia dónde «tira» cada variable; flechas en la misma dirección se mueven juntas.")


def n_clustering(df: Any, p: dict[str, Any], out: dict[str, Any], c: dict[str, Any], r: NativeReport) -> None:
    coords, labels, prof, sil, best_k = c["coords"], c["labels"], c["prof"], c["sil"], c["best_k"]
    r.label = "Segmentos (k-means)"
    r.kpi("Grupos", best_k)
    if out.get("silhouette") is not None:
        s = out["silhouette"]
        r.kpi("Separación (silhouette)", _es(s, 2), hint="0 = solapados · 1 = muy separados", tone="pos" if s >= 0.5 else ("warn" if s < 0.25 else ""))
    sizes = prof["n"].tolist()
    r.kpi("Grupo mayor", max(sizes), hint=f"de {sum(sizes)} filas")
    names = [f"Grupo {int(g) + 1}" for g in labels]
    r.chart("Mapa de grupos", _scatter_option(coords[:, 0], coords[:, 1], "Componente 1", "Componente 2", trend=False, groups=names), 380)
    if sil:
        ks = list(sil)
        r.chart("Elección de k", {
            "tooltip": {"trigger": "axis"}, "grid": _GRID,
            "xAxis": {"type": "category", "data": [str(k) for k in ks], "name": "k"},
            "yAxis": {"type": "value", "name": "silhouette", "scale": True},
            "series": [{"type": "line", "data": [round(sil[k], 3) for k in ks], "symbolSize": 8,
                        "lineStyle": {"width": 2.2, "color": "$c0"}, "itemStyle": {"color": "$c0"},
                        "markPoint": {"data": [{"coord": [str(best_k), round(sil[best_k], 3)], "value": f"k={best_k}"}],
                                      "itemStyle": {"color": "$c1"}, "symbolSize": 44}}],
        }, 280)
    cols = [x for x in prof.columns if x != "n"][:6]
    rows = [[f"Grupo {int(i) + 1}", int(prof.loc[i, "n"]), *[prof.loc[i, col] for col in cols]] for i in prof.index]
    r.table("Perfil medio de cada grupo", ["Grupo", "n", *cols], rows)


def n_regression(df: Any, p: dict[str, Any], out: dict[str, Any], c: dict[str, Any], r: NativeReport) -> None:
    import numpy as np

    y, pred, coef, target = c["y"], c["pred"], c["coef"], c["target"]
    r.label = f"Regresión sobre «{target}»"
    r.subtitle = "Mínimos cuadrados + bosque aleatorio" if "random_forest_cv_r2" in out else "Mínimos cuadrados"
    r2 = out["r2"]
    r.kpi("R²", _es(r2, 2), hint="parte de la variación explicada", tone="pos" if r2 >= 0.5 else ("warn" if r2 < 0.2 else ""))
    r.kpi("R² ajustado", _es(out["adj_r2"], 2))
    r.kpi("Error típico (RMSE)", _es(out["rmse"]))
    r.kpi("Observaciones", out["n"])
    if "random_forest_cv_r2" in out:
        r.kpi("R² no lineal (CV)", _es(out["random_forest_cv_r2"], 2), hint="random forest, validación cruzada")
    top = coef.head(10)
    r.chart("Peso de cada variable", _bar_option([str(i) for i in top.index], top["std_coef"].tolist(), horizontal=True,
                                                 name="coef. estandarizado", signed=True), 70 + 34 * len(top))
    opt = _scatter_option(y, pred, f"{target} real", f"{target} predicho", trend=False)
    lo, hi = float(min(np.min(y), np.min(pred))), float(max(np.max(y), np.max(pred)))
    opt["series"].append({"type": "line", "name": "Predicción perfecta", "data": [[round(lo, 3), round(lo, 3)], [round(hi, 3), round(hi, 3)]],
                          "symbol": "none", "lineStyle": {"type": "dashed", "color": "$muted", "width": 1.5}, "tooltip": {"show": False}})
    r.chart("Real vs predicho", opt, 340)
    imp = out.get("permutation_importance")
    if imp is not None and hasattr(imp, "items") and len(imp):
        items = list(imp.items())[:10]
        r.chart("Importancia (no lineal)", _bar_option([k for k, _ in items], [v for _, v in items], horizontal=True,
                                                       name="pérdida de R² al quitarla"), 70 + 34 * len(items))
    r.table("Coeficientes", ["Variable", "Coef.", "Estandarizado", "p-valor"],
            [[str(i), row["coef"], _es(row["std_coef"], 2), _p_txt(row["p_value"])] for i, row in coef.head(12).iterrows()])
    weak = [str(i) for i, row in coef.iterrows() if row["p_value"] == row["p_value"] and row["p_value"] > 0.05]
    if weak:
        r.note("Sin efecto claro (p > 0,05): " + ", ".join(weak[:5]) + ".")


def n_timeseries(df: Any, p: dict[str, Any], out: dict[str, Any], c: dict[str, Any], r: NativeReport) -> None:
    import numpy as np

    rs, window, freq, agg = c["rs"], c["window"], c["freq"], c["agg"]
    freq_es = {"D": "día", "W": "semana", "MS": "mes", "QS": "trimestre", "YS": "año"}.get(freq, freq)
    agg_es = {"sum": "total", "mean": "media", "median": "mediana", "max": "máximo", "min": "mínimo", "count": "nº"}.get(agg, agg)
    r.label = "Serie temporal"
    r.subtitle = f"{agg_es} por {freq_es} · media móvil de {window}"
    series: list[dict[str, Any]] = []
    single = len([col for col in rs.columns if rs[col].notna().any()]) == 1
    n_points = 0
    for i, col in enumerate(list(rs.columns)[:4]):
        s = rs[col].dropna()
        if s.empty:
            continue
        n_points = max(n_points, len(s))
        ts_ = [d.strftime("%Y-%m-%d") for d in s.index]
        info = out["series"].get(str(col), {})
        color = f"$c{i}"
        series.append({"type": "line", "name": str(col), "data": [[t, round(float(v), 3)] for t, v in zip(ts_, s.values)],
                       "symbol": "none", "lineStyle": {"width": 1.3 if single else 2, "color": color, "opacity": 0.55 if single else 1},
                       "itemStyle": {"color": color}})
        if single:
            roll = s.rolling(window, min_periods=max(1, window // 2)).mean()
            series.append({"type": "line", "name": f"Media móvil ({window})", "smooth": True, "symbol": "none",
                           "data": [[t, _num_or_none(v, 3)] for t, v in zip(ts_, roll.values)],
                           "lineStyle": {"width": 2.6, "color": color}, "itemStyle": {"color": color}})
            if len(s) > 2:
                x = np.arange(len(s))
                m_, b_ = np.polyfit(x, s.values, 1)
                series.append({"type": "line", "name": "Tendencia", "symbol": "none", "tooltip": {"show": False},
                               "data": [[ts_[0], round(float(b_), 3)], [ts_[-1], round(float(b_ + m_ * (len(s) - 1)), 3)]],
                               "lineStyle": {"type": "dashed", "width": 1.6, "color": "$muted"}, "itemStyle": {"color": "$muted"}})
        anomalies = info.get("anomalies") or []
        if anomalies:
            series.append({"type": "scatter", "name": "Anomalías", "symbolSize": 11, "z": 5,
                           "data": [[a["date"], round(float(a["value"]), 3)] for a in anomalies],
                           "itemStyle": {"color": "$c1", "borderColor": "$surface", "borderWidth": 2}})
    opt: dict[str, Any] = {
        "tooltip": {"trigger": "axis"},
        "legend": {"top": 0, "right": 0, "type": "scroll"},
        "grid": {**_GRID, "bottom": 44 if n_points > 60 else 6},
        "xAxis": {"type": "time"},
        "yAxis": {"type": "value", "scale": True},
        "series": series,
    }
    if n_points > 60:
        opt["dataZoom"] = [{"type": "inside"}, {"type": "slider", "height": 18, "bottom": 6, "brushSelect": False}]
    r.chart("Evolución", opt, 340)
    first_name, first = next(iter(out["series"].items()), (None, {}))
    if first:
        ch = first.get("change_pct")
        if ch is not None:
            r.kpi("Cambio inicio → fin", f"{'+' if ch > 0 else ''}{_es(ch, 1)}", "%", tone="pos" if ch > 0 else "neg")
        r.kpi(f"Tendencia por {freq_es}", f"{'+' if first['trend_per_period'] > 0 else ''}{_es(first['trend_per_period'])}")
        r.kpi("Anomalías", len(first.get("anomalies") or []), tone="warn" if first.get("anomalies") else "")
        r.kpi("Máximo", _es(first["max"]["value"]), hint=first["max"]["date"])
        wp = first.get("weekday_profile")
        if wp:
            r.chart("Por día de la semana", _bar_option(list(wp), list(wp.values()), name=str(first_name)), 280)
        mp = first.get("month_profile")
        if mp:
            r.chart("Por mes", _bar_option([_MONTHS_ES[int(k) - 1] for k in mp], list(mp.values()), name=str(first_name)), 280)
        if first.get("anomalies"):
            r.table(f"Anomalías · {first_name}", ["Fecha", "Valor"], [[a["date"], a["value"]] for a in first["anomalies"]])


def n_distribution(df: Any, p: dict[str, Any], out: dict[str, Any], c: dict[str, Any], r: NativeReport) -> None:
    num, group = c["num"], c.get("group")
    r.label = "Distribución"
    first = next(iter(out.items()), (None, None))
    if first[1]:
        name, st = first
        r.subtitle = str(name)
        r.kpi("Media", _es(st["mean"]))
        r.kpi("Mediana", _es(st["median"]))
        r.kpi("Asimetría", _es(st["skew"], 2), hint="0 = simétrica")
        r.kpi("Atípicos", st["outliers_iqr"], tone="warn" if st["outliers_iqr"] else "")
        r.kpi("¿Normal?", "sí" if st["looks_normal"] else "no", hint=f"p = {_p_txt(st['normality_p'])}")
    for col in list(num.columns)[:4]:
        r.chart(str(col), _hist_option(num[col].dropna(), str(col), kde=True), 290)
        if group and group in df.columns:
            g = df[group].astype(str)
            order = g.value_counts().index[:8].tolist()
            samples = [num[col][g == o].dropna().values for o in order]
            r.chart(f"{col} por {group}", _box_option(order, samples, str(col), [float(s.mean()) if len(s) else 0 for s in samples]),
                    80 + 42 * len(order))
    r.table("Estadísticos", ["Variable", "n", "Media", "Mediana", "Desv.", "P5", "P95", "Atípicos"],
            [[k, v["n"], v["mean"], v["median"], v["std"], v["p5"], v["p95"], v["outliers_iqr"]] for k, v in out.items()])


def n_compare_groups(df: Any, p: dict[str, Any], out: dict[str, Any], c: dict[str, Any], r: NativeReport) -> None:
    sub, order, value, group, summary = c["sub"], c["order"], c["value"], c["group"], c["summary"]
    r.label = f"{value} por {group}"
    r.subtitle = "Comparación de grupos"
    tests = out.get("tests") or {}
    if "welch_t_p" in tests:
        pv = tests["welch_t_p"]
        r.kpi("¿Diferencia real?", "sí" if pv < 0.05 else "no", hint=f"t de Welch, p = {_p_txt(pv)}", tone="pos" if pv < 0.05 else "")
        r.kpi("Tamaño del efecto", _es(abs(tests["cohens_d"]), 2), hint="d de Cohen (0,2 pequeño · 0,8 grande)")
        r.kpi("Mann-Whitney", _p_txt(tests["mann_whitney_p"]), hint="p-valor sin suponer normalidad")
    elif "anova_p" in tests:
        pv = tests["anova_p"]
        r.kpi("¿Diferencia real?", "sí" if pv < 0.05 else "no", hint=f"ANOVA, p = {_p_txt(pv)}", tone="pos" if pv < 0.05 else "")
        r.kpi("Kruskal-Wallis", _p_txt(tests["kruskal_p"]), hint="p-valor sin suponer normalidad")
    samples = [sub.loc[sub[group] == g, "v"].values for g in order]
    means = [float(s.mean()) if len(s) else 0 for s in samples]
    r.chart("Distribución por grupo", _box_option(order, samples, str(value), means), 90 + 46 * len(order))
    r.chart("Media por grupo", _bar_option(order, means, horizontal=True, name=f"media de {value}"), 70 + 36 * len(order))
    r.table("Resumen", ["Grupo", "n", "Media", "Mediana", "Desv."],
            [[str(i), int(row["count"]), row["mean"], row["median"], row["std"]] for i, row in summary.iterrows()])
    r.note("El rombo marca la media; la caja, el 50 % central de los valores.")


def n_chart(df: Any, p: dict[str, Any], out: dict[str, Any], c: dict[str, Any], r: NativeReport) -> None:
    import numpy as np
    import pandas as pd

    kind = c.get("kind")
    if kind == "pairplot":
        return
    data, x, ys, hue, title = c["data"], c.get("x"), c.get("ys") or [], c.get("hue"), c.get("title") or ""
    r.label = title or "Gráfica"
    y0 = ys[0] if ys else None
    is_time = bool(x) and pd.api.types.is_datetime64_any_dtype(data[x]) if x in getattr(data, "columns", []) else False

    def xval(v: Any) -> Any:
        if isinstance(v, pd.Timestamp):
            return v.strftime("%Y-%m-%d")
        return _num_or_none(v, 4) if isinstance(v, (int, float, np.number)) else str(v)

    if kind in {"line", "area"}:
        series = []
        d = data.sort_values(x) if x else data
        groups = [(str(g), sub) for g, sub in d.groupby(hue, observed=True)] if hue else [(str(col), d) for col in (ys or [])]
        for i, (name, sub) in enumerate(groups[:8]):
            col = y0 if hue else name
            pts = [[xval(a), _num_or_none(b, 4)] for a, b in zip(sub[x] if x else sub.index, sub[col])]
            s_ = {"type": "line", "name": name, "data": pts, "symbol": "none", "smooth": 0.25,
                  "lineStyle": {"width": 2.2, "color": f"$c{i}"}, "itemStyle": {"color": f"$c{i}"}}
            if kind == "area":
                s_["areaStyle"] = {"opacity": 0.16}
            series.append(s_)
        opt = {"tooltip": {"trigger": "axis"}, "grid": _GRID, "legend": {"top": 0, "right": 0, "type": "scroll"} if len(series) > 1 else {"show": False},
               "xAxis": {"type": "time" if is_time else ("category" if not x or data[x].dtype == object or str(data[x].dtype) in {"str", "category"} else "value"), "scale": True},
               "yAxis": {"type": "value", "scale": True, "name": c.get("p", {}).get("ylabel") or (y0 or "")}, "series": series}
        if any(len(s_["data"]) > 80 for s_ in series):
            opt["dataZoom"] = [{"type": "inside"}]
        r.chart(title or "Evolución", opt, 330)
    elif kind in {"bar", "barh"}:
        horizontal = kind == "barh"
        if hue:
            cats = list(dict.fromkeys(data[x].astype(str).tolist()))[:30]
            series = []
            for i, (g, sub) in enumerate(list(data.groupby(hue, observed=True))[:6]):
                m = dict(zip(sub[x].astype(str), sub[y0]))
                series.append({"type": "bar", "name": str(g), "data": [_num_or_none(m.get(k), 4) for k in cats], "barMaxWidth": 28,
                               "itemStyle": {"color": f"$c{i}", "borderRadius": [0, 4, 4, 0] if horizontal else [4, 4, 0, 0]}})
            cat_axis = {"type": "category", "data": cats}
            opt = {"tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}}, "grid": _GRID, "legend": {"top": 0, "right": 0},
                   "xAxis": {"type": "value"} if horizontal else cat_axis, "yAxis": {**cat_axis, "inverse": True} if horizontal else {"type": "value"},
                   "series": series}
        else:
            d = data[[x, y0]].dropna().head(40)
            opt = _bar_option(d[x].astype(str).tolist(), d[y0].tolist(), horizontal=horizontal, name=str(y0))
        n = len(opt["series"][0]["data"]) if opt["series"] else 0
        r.chart(title or str(y0), opt, (70 + 30 * n) if horizontal else 320)
    elif kind == "scatter":
        groups = data[hue].astype(str).values if hue else None
        r.chart(title or f"{x} vs {y0}", _scatter_option(pd.to_numeric(data[x], errors="coerce"), data[y0], str(x), str(y0),
                                                          trend=bool(c.get("p", {}).get("trendline", True)), groups=groups), 340)
    elif kind == "pie":
        d = data[[x, y0]].dropna().sort_values(y0, ascending=False)
        if len(d) > 6:
            d = pd.concat([d.iloc[:5], pd.DataFrame([{x: "Otros", y0: d.iloc[5:][y0].sum()}])])
        items = [{"name": str(a), "value": _num_or_none(b, 3), "itemStyle": {"color": "$muted" if str(a) == "Otros" else f"$c{i}"}}
                 for i, (a, b) in enumerate(zip(d[x], d[y0]))]
        r.chart(title or str(y0), {"tooltip": {"trigger": "item", "formatter": "{b}: {c} ({d}%)"},
                                   "legend": {"orient": "vertical", "right": 0, "top": "middle"},
                                   "series": [{"type": "pie", "radius": ["46%", "74%"], "center": ["38%", "50%"], "data": items,
                                               "itemStyle": {"borderColor": "$surface", "borderWidth": 3, "borderRadius": 6},
                                               "label": {"formatter": "{d}%"}, "avoidLabelOverlap": True}]}, 320)
    elif kind == "hist":
        col = x or y0
        r.chart(title or str(col), _hist_option(pd.to_numeric(data[col], errors="coerce").dropna(), str(col), kde=True), 300)
    elif kind in {"box", "violin"}:
        col = y0 or x
        if x and y0:
            g = data[x].astype(str)
            order = g.value_counts().index[:10].tolist()
            samples = [pd.to_numeric(data[y0], errors="coerce")[g == o].dropna().values for o in order]
            r.chart(title or f"{y0} por {x}", _box_option(order, samples, str(y0), [float(s.mean()) if len(s) else 0 for s in samples]), 90 + 42 * len(order))
        else:
            v = pd.to_numeric(data[col], errors="coerce").dropna().values
            r.chart(title or str(col), _box_option([str(col)], [v], str(col), [float(v.mean())]), 180)
    elif kind == "heatmap":
        mat = c.get("mat")
        if mat is None:
            return
        rows_, cols_ = [str(i) for i in mat.index], [str(cc) for cc in mat.columns]
        vals = [[j, i, _num_or_none(mat.iat[i, j], 2)] for i in range(len(rows_)) for j in range(len(cols_))]
        finite = [v[2] for v in vals if v[2] is not None]
        r.chart(title or "Mapa de calor", {
            "tooltip": {"position": "top"},
            "grid": {"left": 6, "right": 10, "top": 10, "bottom": 52, "containLabel": True},
            "xAxis": {"type": "category", "data": cols_, "axisLabel": {"interval": 0}},
            "yAxis": {"type": "category", "data": rows_, "inverse": True, "axisLabel": {"interval": 0}},
            "visualMap": {"min": min(finite) if finite else 0, "max": max(finite) if finite else 1, "calculable": False,
                          "orient": "horizontal", "left": "center", "bottom": 0, "itemWidth": 10, "itemHeight": 140,
                          "inRange": {"color": "$sequential"}},
            "series": [{"type": "heatmap", "data": vals, "label": {"show": len(vals) <= 120, "fontSize": 10},
                        "itemStyle": {"borderColor": "$surface", "borderWidth": 2, "borderRadius": 5}}],
        }, 90 + 32 * len(rows_))


NATIVE: dict[str, Callable[..., None]] = {
    "profile": n_profile,
    "correlation": n_correlation,
    "pca": n_pca,
    "clustering": n_clustering,
    "regression": n_regression,
    "timeseries": n_timeseries,
    "distribution": n_distribution,
    "compare_groups": n_compare_groups,
    "chart": n_chart,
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


def _clean_option(option: Any) -> Any:
    """JSON-safe ECharts option from model code (numpy/pandas values → python)."""
    import numpy as np
    import pandas as pd

    if isinstance(option, dict):
        return {str(k): _clean_option(v) for k, v in option.items()}
    if isinstance(option, (list, tuple)):
        return [_clean_option(v) for v in list(option)[:5000]]
    if isinstance(option, np.ndarray):
        return _clean_option(option.tolist())
    if isinstance(option, (pd.Series, pd.Index)):
        return _clean_option(option.tolist())
    if isinstance(option, (pd.Timestamp,)):
        return option.strftime("%Y-%m-%d")
    if isinstance(option, (np.integer,)):
        return int(option)
    if isinstance(option, (float, np.floating)):
        return _num_or_none(option, 6)
    if isinstance(option, (str, int, bool)) or option is None:
        return option
    return str(option)


def _report_table(report: NativeReport, title: str, data: Any, columns: list[str] | None = None) -> None:
    import pandas as pd

    if isinstance(data, pd.Series):
        data = data.reset_index()
    if isinstance(data, pd.DataFrame):
        report.table(title, [str(c) for c in data.columns], data.head(30).values.tolist())
    elif columns:
        report.table(title, columns, [list(r) for r in data][:30])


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
        "echart": lambda option, title="", height=320: ctx["report"].chart(title, _clean_option(option), height),
        "kpi": lambda label, value, unit="", hint="": ctx["report"].kpi(label, value, unit, hint),
        "table": lambda title, data, columns=None: _report_table(ctx["report"], title, data, columns),
        "note": lambda text: ctx["report"].note(text),
    }
    exec(compile(code, "<analisis>", "exec"), namespace)  # noqa: S102 - validated + jailed
    sink.flush_open()
    res = namespace.get("result", result)
    return res if isinstance(res, dict) else {"result": res}


def _json_default(o: Any) -> Any:
    f = _num_or_none(o, 6)
    return f if f is not None else str(o)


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
        ctx = {**mods, "pal": pal, "figs": FigureSink(mods["plt"]), "report": NativeReport()}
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
            ctx["cache"] = {}
            result = fn(df, params, ctx)
            if fixes and isinstance(result, dict):
                result["columnas_interpretadas"] = fixes
            native = NATIVE.get(name)
            if native is not None:
                try:
                    native(df, params, result, ctx["cache"], ctx["report"])
                except Exception as exc:  # native view is best effort; PNGs still exist
                    ctx["report"] = NativeReport()
                    ctx["native_error"] = f"{type(exc).__name__}: {exc}"
            ctx["figs"].flush_open()
        report = ctx["report"]
        payload = {
            "ok": True,
            "result": _clean(result),
            "figures": ctx["figs"].items,
            "report": None if report.empty() else json.loads(json.dumps(report.to_dict(), default=_json_default)),
            "jailed": jailed,
        }
        if ctx.get("native_error"):
            payload["native_error"] = ctx["native_error"]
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
