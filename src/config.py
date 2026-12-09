from dataclasses import dataclass
from pathlib import Path
import yaml


@dataclass(frozen=True)
class SearchConfig:
    queries: list[str]
    cities: list[str]
    scrolls_per_query: int
    min_delay_sec: float
    max_delay_sec: float
    concurrency: int = 3
    radius_km: int = 500


@dataclass(frozen=True)
class FilterConfig:
    min_eur: float
    max_eur: float
    junk_keywords: list[str]


@dataclass(frozen=True)
class PathConfig:
    state_file: Path
    db_path: Path
    debug_dir: Path


@dataclass(frozen=True)
class AppConfig:
    search: SearchConfig
    filters: FilterConfig
    paths: PathConfig


def load_config(path: str | Path = "config.yaml") -> AppConfig:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return AppConfig(
        search=SearchConfig(**raw["search"]),
        filters=FilterConfig(**raw["filters"]),
        paths=PathConfig(
            state_file=Path(raw["paths"]["state_file"]),
            db_path=Path(raw["paths"]["db_path"]),
            debug_dir=Path(raw["paths"]["debug_dir"]),
        ),
    )


if __name__ == "__main__":
    cfg = load_config()
    print(f"Loaded {len(cfg.search.cities)} cities, {len(cfg.search.queries)} queries.")