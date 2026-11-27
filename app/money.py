"""Money helpers. All money is stored as integer paise so sums never drift."""


def rupees_to_paise(rupees) -> int:
    """Convert a rupee value (int/float/str) to integer paise, rounding to nearest paisa."""
    return int(round(float(rupees) * 100))


def paise_to_rupees(paise: int) -> float:
    return paise / 100


def indian_group(n: int) -> str:
    """Group digits the Indian way: 1234567 -> 12,34,567."""
    s = str(abs(int(n)))
    if len(s) <= 3:
        out = s
    else:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        out = ",".join(parts) + "," + tail
    return ("-" if n < 0 else "") + out


def fmt_rupees(paise: int, symbol: bool = False) -> str:
    """Format paise as rupees, e.g. 230000 -> '2,300'. Shows paise only if non-zero."""
    sign = "-" if paise < 0 else ""
    paise = abs(int(paise))
    rupees, rem = divmod(paise, 100)
    text = indian_group(rupees)
    if rem:
        text += f".{rem:02d}"
    return f"{sign}{'₹' if symbol else ''}{text}"
