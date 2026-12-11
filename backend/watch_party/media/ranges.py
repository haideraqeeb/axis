import re

BYTE_RANGE = re.compile(r"bytes=([0-9]{0,20})-([0-9]{0,20})")


def byte_range(header: str, size: int) -> tuple[int, int] | None:
    match = BYTE_RANGE.fullmatch(header)
    if not match or not any(match.groups()):
        return None
    first, last = match.groups()
    if not first:
        count = int(last)
        return (max(0, size - count), size) if count else None
    start = int(first)
    stop = min(int(last) + 1, size) if last else size
    return (start, stop) if start < stop else None
