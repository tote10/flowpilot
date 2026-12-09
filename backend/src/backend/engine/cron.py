from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Cron:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]

    def matches_day(self, day: date) -> bool:
        if day.month not in self.months:
            return False
        day_matches = day.day in self.days
        weekday_matches = (day.weekday() + 1) % 7 in self.weekdays
        if len(self.days) == 31:
            return weekday_matches
        if len(self.weekdays) == 7:
            return day_matches
        return day_matches or weekday_matches


def parse_field(source: str, low: int, high: int) -> frozenset[int]:
    result = set()
    for item in source.split(","):
        base, separator, raw_step = item.partition("/")
        step = (
            int(raw_step)
            if separator and raw_step.isascii() and raw_step.isdecimal()
            else 1
        )
        if separator and (
            not raw_step.isascii()
            or not raw_step.isdecimal()
            or step < 1
            or step > high + 1
        ):
            raise ValueError("Cron step is invalid")
        if base == "*":
            start, end = low, high
        else:
            first, range_separator, last = base.partition("-")
            if (
                not first.isascii()
                or not first.isdecimal()
                or (range_separator and (not last.isascii() or not last.isdecimal()))
            ):
                raise ValueError(
                    "Cron fields must use numbers, ranges, lists, or wildcards"
                )
            start = int(first)
            end = int(last) if range_separator else (high if separator else start)
        if start < low or end > high or start > end:
            raise ValueError("Cron field value is outside its allowed range")
        result.update(range(start, end + 1, step))
    return frozenset(result)


def parse_cron(expression: str) -> Cron:
    fields = expression.split()
    if len(fields) != 5:
        raise ValueError("Cron requires minute, hour, day, month, and weekday fields")
    minutes, hours, days, months, weekdays = (
        parse_field(field, low, high)
        for field, (low, high) in zip(
            fields, [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)], strict=True
        )
    )
    return Cron(minutes, hours, days, months, frozenset(day % 7 for day in weekdays))


def next_occurrence(cron: Cron, zone: ZoneInfo, after: datetime) -> datetime:
    if after.tzinfo is None:
        after = after.replace(tzinfo=UTC)
    first_day = after.astimezone(zone).date()
    for offset in range(8 * 366):
        day = first_day + timedelta(days=offset)
        if not cron.matches_day(day):
            continue
        candidates = []
        for hour in cron.hours:
            for minute in cron.minutes:
                nominal = datetime.combine(day, time(hour, minute))
                for fold in (0, 1):
                    local = nominal.replace(tzinfo=zone, fold=fold)
                    candidate = local.astimezone(UTC)
                    if (
                        candidate > after
                        and candidate.astimezone(zone).replace(tzinfo=None) == nominal
                    ):
                        candidates.append(candidate)
        if candidates:
            return min(candidates)
    raise ValueError("Cron has no occurrence within eight years")
