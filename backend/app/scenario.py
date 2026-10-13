"""Scenario (শহরের অবস্থা) আর Profile (যাত্রীর ধরন)।"""
import re
from dataclasses import dataclass, field

DAYS = ("SAT", "SUN", "MON", "TUE", "WED", "THU", "FRI")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


@dataclass
class Scenario:
    time: str                                   # "HH:MM", রওনা দেওয়ার সময়
    day: str                                    # DAYS এর একটা
    month: int                                  # 1–12
    rain_mm: float = 0.0
    hours_since_rain: float = 0.0               # 0 মানে এখনও বৃষ্টি হচ্ছে
    profile: str = "general"
    blocked_nodes: list[int] = field(default_factory=list)
    work_zone_edges: list[tuple[int, int]] = field(default_factory=list)

    def __post_init__(self):
        if not _TIME_RE.match(self.time):
            raise ValueError(f"time '{self.time}' HH:MM format এ না")
        if self.day not in DAYS:
            raise ValueError(f"day '{self.day}' অজানা; {DAYS} এর একটা দাও")
        if not 1 <= self.month <= 12:
            raise ValueError(f"month {self.month} 1–12 এর মধ্যে না")
        if self.rain_mm < 0 or self.hours_since_rain < 0:
            raise ValueError("rain_mm আর hours_since_rain ঋণাত্মক হতে পারে না")


@dataclass(frozen=True)
class Profile:
    name: str
    lam: float                                  # weights.yaml এ `lambda`
    beta: float
    gridlock_threshold: float | None = None     # ambulance: এর নিচের jam অর্ধেক
    avoid_rain_factor: float | None = None      # ambulance: F_rain এর বেশি হলে edge বাদ
    work_zone_extra: float | None = None        # ambulance: খোঁড়াখুঁড়িতে বাড়তি গুণ
    terminal_factor: float | None = None        # bus/truck: terminal এ গুণ

    @classmethod
    def from_weights(cls, name: str, w: dict) -> "Profile":
        if name not in w["profiles"]:
            raise ValueError(f"profile '{name}' অজানা; {list(w['profiles'])} এর একটা দাও")
        p = dict(w["profiles"][name])
        return cls(name=name, lam=p.pop("lambda"), beta=p.pop("beta"), **p)
