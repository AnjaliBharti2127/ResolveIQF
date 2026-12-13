"""JSON-lines application logging, the format ResolveIQ's log search tool reads."""
import json
from datetime import UTC, datetime
from pathlib import Path


class AppLogger:
    def __init__(self, path: str | Path | None, clock=None):
        self.path = Path(path) if path else None
        self.clock = clock or (lambda: datetime.now(UTC))
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, level: str, service: str, event: str, **fields) -> None:
        if not self.path:
            return
        record = {"ts": self.clock().isoformat(timespec="seconds"), "level": level, "service": service,
                  "event": event, **fields}
        with self.path.open("a") as f:
            f.write(json.dumps(record) + "\n")
