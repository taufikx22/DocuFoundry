"""In-process Prometheus text-format metrics registry (zero extra runtime dependency)."""

from __future__ import annotations

import threading
from collections import defaultdict


class MetricsRegistry:
    """Thread-safe counter and latency summary collector."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self.latency_sum_ms: dict[str, float] = defaultdict(float)
        self.latency_count: dict[str, int] = defaultdict(int)

    def inc(self, name: str, labels: dict[str, str] | None = None, value: float = 1.0) -> None:
        key = (name, tuple(sorted((labels or {}).items())))
        with self._lock:
            self.counters[key] += value

    def observe_latency(self, stage: str, duration_ms: float) -> None:
        with self._lock:
            self.latency_sum_ms[stage] += duration_ms
            self.latency_count[stage] += 1

    def render_prometheus(self) -> str:
        lines: list[str] = [
            "# HELP docufoundry_events_total Total pipeline events by metric name and labels.",
            "# TYPE docufoundry_events_total counter",
        ]
        with self._lock:
            for (name, label_items), val in sorted(self.counters.items()):
                if label_items:
                    lbl = ",".join(f'{k}="{v}"' for k, v in label_items)
                    lines.append(f"{name}{{{lbl}}} {val}")
                else:
                    lines.append(f"{name} {val}")

            lines.append("# HELP docufoundry_stage_latency_ms Stage processing latency summary.")
            lines.append("# TYPE docufoundry_stage_latency_ms summary")
            for stage in sorted(self.latency_count.keys()):
                lines.append(f'docufoundry_stage_latency_ms_sum{{stage="{stage}"}} {self.latency_sum_ms[stage]:.2f}')
                lines.append(f'docufoundry_stage_latency_ms_count{{stage="{stage}"}} {self.latency_count[stage]}')

        return "\n".join(lines) + "\n"


METRICS = MetricsRegistry()
