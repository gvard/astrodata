from dataclasses import dataclass
from typing import Literal, TypeAlias

MARS_LOW_ORBIT_DV: int = 5776
# MOON_LOW_ORBIT_DV: int = 3959
MARS_TRIP_TT: int = 244

PlotMode: TypeAlias = Literal["deltav", "tt"]

@dataclass(frozen=True, slots=True)
class PlotModeConfig:
    mode: PlotMode
    xlim: tuple[float, float]
    ylim: tuple[float, float]
    threshold_value: float
    xlabel: str = "Большая полуось орбиты, а.е."
    x_maj_loc: float = 0.1
    fig_size: tuple[int, int] = (16, 9)
    subplot_adjust_borders: tuple[float, float, float, float] = (0.054, 0.06, 0.99, 0.97)
    legend_loc: str = "upper right"

    @property
    def ylabel(self) -> str:
        return "Δv, м/с" if self.mode == "deltav" else "Время полета, дни"

    @property
    def _title_template(self) -> str:
        if self.mode == "deltav":
            return "Характеристическая скорость орбитального маневра для {filtered} из {total} астероидов. {month} {year} года"
        return "Время полета для {filtered} из {total} астероидов. {month} {year} года"

    def format_title(self, filtered: int, total: int, month: str, year: int | str) -> str:
        return self._title_template.format(
            filtered=filtered,
            total=total,
            month=month,
            year=year,
        )

PLOT_PRESETS: dict[tuple[Literal["deltav", "tt"], float, float], PlotModeConfig] = {
    ("deltav", 0.59, 2.9): PlotModeConfig(
        mode="deltav",
        xlim=(0.592, 2.928),
        ylim=(3260, 33000),
        threshold_value=MARS_LOW_ORBIT_DV,
    ),
    ("tt", 0.59, 2.9): PlotModeConfig(
        mode="tt",
        xlim=(0.592, 2.928),
        ylim=(138, 790),
        legend_loc = "lower right",
        threshold_value=MARS_TRIP_TT,
    ),
    ("deltav", 0.59, 5.3): PlotModeConfig(
        mode="deltav",
        xlim=(0.592, 5.299),
        ylim=(3260, 33000),
        x_maj_loc=0.2,
        legend_loc="upper center",
        threshold_value=MARS_LOW_ORBIT_DV,
    ),
    ("tt", 0.59, 5.3): PlotModeConfig(
        mode="tt",
        xlim=(0.592, 5.299),
        ylim=(138, 1520),
        x_maj_loc=0.2,
        legend_loc="upper center",
        threshold_value=MARS_TRIP_TT,
    ),
}
