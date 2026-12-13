import re
from decimal import Decimal, InvalidOperation


_CURRENCY_PREFIX = re.compile(r"(?:\bRs\.?\s*|\bINR\s*|₹\s*)(?=\d)", re.IGNORECASE)
_INTERNAL_CLIENT_TEXT = re.compile(
    r"^(?:to verify|note to ca|ca note|internal|please verify)\b",
    re.IGNORECASE,
)


def normalize_currency(value: str | None) -> str:
    if value is None:
        return ""
    return _CURRENCY_PREFIX.sub("₹", str(value))


def inr(value: object) -> str:
    text = normalize_currency(None if value is None else str(value)).strip()
    if not text:
        return ""

    amount = text.removeprefix("₹").strip()
    amount = re.sub(r"[\s,]", "", amount)
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", amount):
        return text

    try:
        number = Decimal(amount)
    except InvalidOperation:
        return text
    if not number.is_finite():
        return text

    whole, separator, fraction = format(number, "f").partition(".")
    sign = ""
    if whole.startswith(("-", "+")):
        sign, whole = whole[0], whole[1:]
    if len(whole) > 3:
        trailing = whole[-3:]
        leading = whole[:-3]
        groups = []
        while leading:
            groups.insert(0, leading[-2:])
            leading = leading[:-2]
        whole = f"{','.join(groups)},{trailing}"
    return f"₹{sign}{whole}{separator}{fraction}"


def client_display_text(value: str | None) -> str:
    text = normalize_currency(value).strip()
    if not text:
        return ""

    displayed_lines = []
    for line in text.splitlines():
        sentences = re.split(r"(?<=[.!?])\s+", line.strip())
        visible = []
        for sentence in sentences:
            candidate = sentence.lstrip(" \t\"'“‘([{")
            if not _INTERNAL_CLIENT_TEXT.match(candidate):
                visible.append(sentence)
        if visible:
            displayed_lines.append(" ".join(visible))
    return "\n".join(displayed_lines)
