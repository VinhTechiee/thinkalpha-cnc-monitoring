"""Các kiểm tra chung cho hợp đồng ThinkAlpha v1."""

from datetime import UTC, datetime
from decimal import Decimal
from math import isfinite
import re
from time import time_ns

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
TIMESTAMP = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]{1,9}))?Z")


class InvalidData(ValueError):
    """Dữ liệu vi phạm hợp đồng, với mã lỗi an toàn để ghi log."""


def check(condition: object, code: str) -> None:
    """Dừng xác thực với mã lỗi ổn định."""
    if not condition:
        raise InvalidData(code)


def valid_id(value: object) -> bool:
    """Kiểm tra định danh theo bảng chữ cái của hợp đồng."""
    return isinstance(value, str) and re.fullmatch(r"[a-z0-9-]{1,64}", value) is not None


def uint(value: object) -> bool:
    """Kiểm tra số nguyên không âm trong miền an toàn JSON."""
    return type(value) is int and 0 <= value <= 2**53 - 1


def finite_number(value: object) -> bool:
    """Loại bool và giá trị ngoài miền số hữu hạn của hợp đồng."""
    if type(value) not in (int, float, Decimal):
        return False
    try:
        return isfinite(float(value))
    except OverflowError:
        return False


def dynamo_number(value: int | float | Decimal, code: str) -> Decimal:
    """Represent a number exactly within DynamoDB and the boto3 decimal context."""
    number = Decimal(str(value)) if isinstance(value, float) else Decimal(value)
    check(number.is_finite(), code)
    if number.is_zero():
        return Decimal(0)

    sign, digits, exponent = number.as_tuple()
    end = len(digits)
    while digits[end - 1] == 0:
        end -= 1
    exponent += len(digits) - end
    # boto3 uses precision 38 with Emin -128. Its smallest coefficient exponent is -165.
    check(end <= 38 and exponent >= -165 and -130 <= number.adjusted() <= 125, code)
    return Decimal((sign, digits[:end], exponent))


def timestamp_ns(value: object, *, exact: bool = False) -> int:
    """Đọc timestamp UTC thành số nguyên nano giây."""
    match = TIMESTAMP.fullmatch(value) if isinstance(value, str) else None
    check(match, "TIMESTAMP")
    seconds, fraction = match.groups()
    fraction = fraction or ""
    check(not exact or len(fraction) == 9, "TIMESTAMP")
    try:
        delta = datetime.fromisoformat(seconds).replace(tzinfo=UTC) - EPOCH
    except ValueError:
        raise InvalidData("TIMESTAMP") from None
    # datetime chỉ giữ micro giây, vì vậy đọc phần lẻ riêng để giữ đủ 9 chữ số.
    return (delta.days * 86400 + delta.seconds) * 10**9 + int(fraction.ljust(9, "0"))


def now_ms() -> int:
    """Trả về thời gian Unix hiện tại theo mili giây."""
    return time_ns() // 1_000_000
