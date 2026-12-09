"""Plot the distribution of Solar System objects by semimajor axis and absolute magnitude.

Generates scatter plots for various orbital populations, such as
trans-Neptunian objects (TNOs), bright centaurs, and large asteroids
from the Main Belt to Jupiter trojans.

Note: Uses raw heliocentric osculating elements directly from MPCORB
without conversion to barycentric coordinates.

Data source: https://www.minorplanetcenter.net/iau/MPCORB.html
"""

import gzip
import struct
from argparse import ArgumentParser
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

from adjustText import adjust_text
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import (
    LogLocator,
    NullFormatter,
    MultipleLocator,
    ScalarFormatter,
)

from plot_sso_supply import TNO, AST


class MPCOrbParser:
    FULL_LAYOUT: ClassVar[tuple[tuple[str, int, str], ...]] = (
        ("Names", 7, "U7"),
        ("H", 6, "f8"),
        ("G", 7, "f8"),
        ("Ep", 5, "U5"),
        ("M", 10, "f8"),
        ("Peri", 11, "f8"),
        ("Node", 11, "f8"),
        ("i", 11, "f8"),
        ("e", 11, "f8"),
        ("n", 12, "f8"),
        ("a", 14, "f8"),
        ("U", 2, "i4"),
        ("Ref", 10, "U10"),
        ("Obs", 6, "i4"),
        ("Opp", 4, "i4"),
        ("Arc", 10, "U9"),
        ("rms", 5, "f8"),
        ("p1", 4, "U3"),
        ("p2", 4, "U3"),
        ("Com", 11, "U10"),
        ("Flags", 5, "U4"),
        ("Desig", 28, "U27"),
        ("Last", 9, "i4"),
    )

    def __init__(self, use_columns: list[str]):
        self.use_columns = use_columns

        # dtype строится строго по порядку из use_columns,
        # чтобы np.fromiter правильно сопоставлял генерируемые кортежи
        layout_dict_types = {name: npy_type for name, _, npy_type in self.FULL_LAYOUT}
        self.dtype = np.dtype(
            [
                (name, layout_dict_types[name])
                for name in use_columns
                if name in layout_dict_types
            ]
        )

        # Распаковщик всегда читает все колонки подряд из строки по спецификации MPC
        fmt_parts = [f"{width}s" for _, width, _ in self.FULL_LAYOUT]
        self._struct_unpacker = struct.Struct("".join(fmt_parts)).unpack_from

        # Запоминаем имена всех колонок, чтобы делать из распакованного кортежа словарь
        self._all_column_names = [name for name, _, _ in self.FULL_LAYOUT]

    def parse(self, file_path: Path) -> np.ndarray:
        """Полный проход по файлу с динамическим обновлением орбит крупных ТНО."""
        from collections import defaultdict

        mpc_lookup = defaultdict(list)
        objects = TNO | AST
        for body in objects.values():
            if body.mpc_id:
                mpc_lookup[body.mpc_id].append(body)

        def _line_generator() -> Generator[tuple, None, None]:
            with gzip.open(file_path, "rb") as f:
                for _ in range(43):
                    f.readline()

                for line in f:
                    if not line.strip() or line.startswith(b"#"):
                        continue
                    try:
                        # Распаковываем абсолютно все колонки в сыром виде
                        raw_parts = self._struct_unpacker(line)

                        # Создаем словарь {ИмяКолонки: Значение} для удобного обращения по имени
                        row_dict = {
                            name: part.decode("utf-8", errors="ignore").strip()
                            for name, part in zip(self._all_column_names, raw_parts, strict=True)
                        }

                        # Безопасная обработка колонки "U" по её имени, а не по индексу
                        u_val = row_dict.get("U", "")
                        row_dict["U"] = int(u_val) if u_val.isdigit() else -1

                        # Явно конвертируем нужные числовые колонки с защитой от пустых строк
                        for col in self.use_columns:
                            if col in ("H", "G", "M", "Peri", "Node", "i", "e", "n", "a", "rms"):
                                val = row_dict[col]
                                row_dict[col] = float(val) if val else np.nan
                            elif col in ("Obs", "Opp", "Last"):
                                val = row_dict[col]
                                row_dict[col] = int(val) if val else -1

                        # Динамическое обновление objects (параметров a и H)
                        line_desig = row_dict["Desig"]
                        if line_desig in mpc_lookup:
                            # Безопасно берем значения a и H (если они есть в use_columns — из row_dict, иначе парсим из сырой строки)
                            line_a = row_dict.get("a")
                            if line_a is None:
                                raw_a = line[91:105].decode("utf-8", errors="ignore").strip()
                                line_a = float(raw_a) if raw_a else np.nan

                            line_h = row_dict.get("H")
                            if line_h is None:
                                raw_h = line[7:13].decode("utf-8", errors="ignore").strip()
                                line_h = float(raw_h) if raw_h else np.nan

                            for body in mpc_lookup[line_desig]:
                                if not np.isnan(line_a):
                                    body.a = line_a
                                if not np.isnan(line_h):
                                    body.h = line_h

                        # Собираем финальный кортеж строго в том порядке, который задан в use_columns
                        yield tuple(row_dict[col] for col in self.use_columns)

                    except (struct.error, ValueError, UnicodeDecodeError):
                        continue

        return np.fromiter(_line_generator(), dtype=self.dtype)


@dataclass(frozen=True)
class PlotConfig:
    xlim: tuple[float, float]
    ylim: tuple[float, float]
    is_tno: bool
    title_key: str
    shift_key: str
    objects: dict
    bbox_style: dict | None


def clean_mpc_name(raw_name: str) -> str:
    """Убирает номер в скобках из обозначения объекта, если после него есть имя."""
    if raw_name.startswith("(") and ")" in raw_name:
        _, name = raw_name.split(")", 1)
        return name.strip() or raw_name
    return raw_name


def get_font_size(h_val: float, is_tno: bool) -> int:
    """Возвращает размер шрифта в зависимости от типа графика и величины H."""
    if is_tno:
        return 13 if h_val < 3.4 else 10
    if h_val < 4.4:
        return 15
    if h_val < 6.25:
        return 13
    return 12


parser = ArgumentParser(
    description="Graph plotter script with distribution of Solar system objects"
)
parser.add_argument("-t", "--translate", action="store_true",
                    help="translate all inscriptions into Russian")

args = parser.parse_args()

MONTHS_RU = (
    "", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
)
today = datetime.now(UTC)
month_str = MONTHS_RU[today.month] if args.translate else today.strftime("%B")
year = today.year


TEXTS = {
    "ru": {
        "title_ast": "Крупнейшие астероиды от Главного пояса до троянцев Юпитера",
        "title": f"Крупнейшие транснептуновые объекты и кандидаты в карликовые планеты. {month_str} {year} года",
        "xlabel": "Большая полуось орбиты, а.е.",
        "ylabel": "Абсолютная зв. величина H",
        "unnumbered": "Ненумерованные объекты",
        "neptune": "Нептун",
        "ceres": "Церера",
        "part_diff": "частичная дифференциация",
        "shape_relax": "релаксация формы",
    },
    "en": {
        "title_ast": "Largest asteroids from the Main Belt to the Jupiter trojans",
        "title": f"Largest trans-Neptunian objects and dwarf planet candidates. {month_str} {year}",
        "xlabel": "Semimajor axis, AU",
        "ylabel": "Absolute magnitude H",
        "unnumbered": "Unnumbered objects",
        "neptune": "Neptune",
        "ceres": "Ceres",
        "part_diff": "partial differentiation",
        "shape_relax": "shape relaxation",
    },
}
txt = TEXTS["ru" if args.translate else "en"]

base_dir = Path(__file__).resolve().parent
data_dir = base_dir / "../../../data/solarsystem"
plots_dir = base_dir / "../../../plots/solarsystem"

data_file = data_dir / "MPCORB.DAT.gz"
if not data_file.exists():
    raise FileNotFoundError(f"Missing data file: {data_file}")

USE_COLUMNS = ["a", "U", "H", "Desig"]
parser = MPCOrbParser(use_columns=USE_COLUMNS)
data = parser.parse(data_file)

CONFIGS = [
    PlotConfig(
        xlim=(29.8, 553),
        ylim=(-1.305, 5.18),
        is_tno=True,
        title_key="title",
        shift_key="alog-H",
        objects=TNO,
        bbox_style={"facecolor": "white", "alpha": 0.8, "edgecolor": "none", "pad": 0},
    ),
    PlotConfig(
        xlim=(2.18, 5.30),
        ylim=(3.08, 7.66),
        is_tno=False,
        title_key="title_ast",
        shift_key="a-H",
        objects=AST,
        bbox_style=None,
    ),
]

SPECIAL_SHRINK = {"Salacia": 4.0, "Lempo": 9.6}

for cfg in CONFIGS:
    a1, a2 = cfg.xlim
    h1, h2 = cfg.ylim

    filtered_data = data[
        (data["a"] >= a1)
        & (data["a"] <= a2)
        & (data["U"] < 9)
        & (data["U"] >= 0)
        & (data["H"] < h2)
    ]

    is_numbered = np.char.startswith(filtered_data["Desig"], "(")
    numbered_data = filtered_data[is_numbered]
    unnumbered_data = filtered_data[~is_numbered]

    print("Length of filtered_data:", len(filtered_data))

    fig, ax = plt.subplots(figsize=(16, 9))
    plt.subplots_adjust(left=0.04, bottom=0.06, right=0.99, top=0.965)

    ax.plot(
        numbered_data["a"],
        numbered_data["H"],
        "o",
        color="#66f",
        ms=5.5,
        markeredgecolor="black",
        markeredgewidth=0.5,
    )

    fixed_texts = []
    if cfg.is_tno:
        ax.set_xscale("log")
        ax.plot(
            unnumbered_data["a"],
            unnumbered_data["H"],
            "o",
            color="orange",
            ms=4,
            markeredgecolor="black",
            markeredgewidth=0.5,
            label=txt["unnumbered"],
        )

        ax.axvline(30.07, linestyle="--", color="#00b", lw=2.3)
        ax.text(30.07 + 0.18, -0.1, txt["neptune"], color="k",
                rotation="vertical", va="top", fontsize=16)

        for y_val in (3.34, 4.0, 4.5):
            ax.axhline(y_val, linestyle="--", color="m", lw=1.5)

        x_pos = a2 - 16
        fixed_texts.extend([
            ax.text(x_pos, 3.34 - 0.15, txt["ceres"], ha="right", color="k", fontsize=12),
            ax.text(x_pos, 4.0 - 0.15, txt["part_diff"], ha="right", color="k", fontsize=12),
            ax.text(x_pos, 4.5 + 0.08, txt["shape_relax"], ha="right", color="k", fontsize=12),
        ])

    ax.set_title(txt[cfg.title_key], fontsize=16)
    ax.set_xlabel(txt["xlabel"], fontsize=14)
    ax.set_ylabel(txt["ylabel"], fontsize=14)
    ax.set_xlim(cfg.xlim)
    ax.set_ylim(cfg.ylim)

    tno_by_mpc = {body.mpc_id: body for body in cfg.objects.values() if body.mpc_id}
    extra_names = list(tno_by_mpc.keys())

    h_limit, a_limit = (3.81, 94.0) if cfg.is_tno else (6.5, 3.3)
    label_mask = (
        (filtered_data["H"] <= h_limit)
        | (filtered_data["a"] >= a_limit)
        | np.isin(filtered_data["Desig"], extra_names)
    )

    auto_texts = []
    for row in filtered_data[label_mask]:
        raw_name = str(row["Desig"]).strip()
        body = tno_by_mpc.get(raw_name)

        if body is not None:
            clean_name = body.runame if args.translate else body.name
            shift = body.plot_configs.get(cfg.shift_key)
            dx = shift.dx if shift else 0.0
            dy = shift.dy if shift else 0.0
            color = shift.color if shift else "#222222"
        else:
            clean_name = clean_mpc_name(raw_name)
            dx, dy = 0.0, 0.0
            color = "#222222"

        fs = get_font_size(row["H"], cfg.is_tno)

        # Если задано ручное смещение, ставим подпись жестко и добавляем в препятствия
        if dx != 0 or dy != 0:
            if body and body.name in SPECIAL_SHRINK:
                lbl = ax.annotate(
                    clean_name,
                    xy=(row["a"], row["H"]),
                    xytext=(row["a"] + dx, row["H"] + dy),
                    fontsize=fs,
                    color=color,
                    zorder=5,
                    arrowprops=dict(
                        arrowstyle="-",
                        color="gray",
                        lw=0.9,
                        alpha=0.9,
                        patchA=None,
                        shrinkA=SPECIAL_SHRINK[body.name],
                        shrinkB=3,
                        relpos=(0.5, 0.5),
                    ),
                )
            else:
                lbl = ax.text(
                    row["a"] + dx,
                    row["H"] + dy,
                    clean_name,
                    fontsize=fs,
                    color=color,
                    bbox=cfg.bbox_style,
                )
            fixed_texts.append(lbl)
        else:
            lbl = ax.text(
                row["a"],
                row["H"],
                clean_name,
                fontsize=fs,
                color=color,
                ha="center",
                va="center",
            )
            auto_texts.append(lbl)

    ax.yaxis.set_major_locator(MultipleLocator(1))
    ax.yaxis.set_minor_locator(MultipleLocator(0.2))

    # Автоматически разводим только те подписи, у которых dx == 0 и dy == 0
    if cfg.is_tno:
        adjust_text(
            auto_texts,
            x=filtered_data["a"],
            y=filtered_data["H"],
            objects=fixed_texts,
            ax=ax,
            expand=(1.13, 1.28),
            force_text=(0.05, 0.1),
            force_points=(0.05, 0.1),
            force_pull=(0.05, 0.05),
            lim=100,
            max_move=(10, 10),
            min_arrow_len=12,
            arrowprops=dict(arrowstyle="-", color="gray", lw=0.5, alpha=0.7),
        )
        ax.xaxis.set_major_locator(LogLocator(base=10.0, subs="all"))
        ax.xaxis.set_major_formatter(ScalarFormatter())
        minor_subs = np.arange(1.2, 10.0, 0.2)
        ax.xaxis.set_minor_locator(LogLocator(base=10.0, subs=minor_subs))
        ax.xaxis.set_minor_formatter(NullFormatter())
        ax.legend(loc="lower right", fontsize=12)
    else:
        ax.xaxis.set_major_locator(MultipleLocator(0.2))
        ax.xaxis.set_minor_locator(MultipleLocator(0.1))

    lang_suffix = "-ru" if args.translate else ""
    save_path = plots_dir / f"mpcorb-a{round(a1, 1)}-{a2}-H{lang_suffix}-.png"
    plt.savefig(save_path, dpi=160)
    plt.close(fig)
