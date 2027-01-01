"""Settings read from the environment."""

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    stats_dir: Path
    me: str
    data_dir: Path
    port: int
    api_base: str
    games_dir: Path

    @property
    def local_db(self) -> Path:
        return self.data_dir / "rio.db"

    @property
    def community_db(self) -> Path:
        return self.data_dir / "community.db"

    @property
    def baselines_path(self) -> Path:
        return self.data_dir / "baselines.json"

    @property
    def baselines_snapshot(self) -> Path:
        return self.games_dir / "baselines.json"

    @property
    def baselines_read_path(self) -> Path:
        """Prefer computed baselines to a snapshot supplied with the input files."""
        return self.baselines_path if self.baselines_path.exists() else self.baselines_snapshot


def get_settings() -> Settings:
    data_dir = Path(os.environ.get("RIO_DATA_DIR", REPO_ROOT / "data")).expanduser()
    stats_dir = Path(os.environ.get("RIO_STATS_DIR", data_dir / "imports")).expanduser()
    games_dir = Path(os.environ.get("RIO_GAMES_DIR", stats_dir)).expanduser()
    return Settings(
        stats_dir=stats_dir,
        me=os.environ.get("RIO_ME", ""),
        data_dir=data_dir,
        port=int(os.environ.get("RIO_PORT", "8765")),
        api_base=os.environ.get("RIO_API_BASE", "https://api.projectrio.app"),
        games_dir=games_dir,
    )
