"""Name cleanup: strip credentials, pronouns and nicknames; fold to ASCII for email patterns."""
import re
import unicodedata

# 'Md' is deliberately not here: it is a common first-name abbreviation (Mohammed).
_CREDENTIALS = re.compile(r",?\s*\b(ph\.?d|mba|cfa|cpa|frm|pmp|cissp|ms|msc|bsc|btech|mtech)\b\.?", re.I)
_BRACKETS = re.compile(r"[\(\[\{\"\u201c\u2018].*?[\)\]\}\"\u201d\u2019]")


def ascii_fold(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def split_name(full_name: str) -> tuple[str, str]:
    """'Dr. José García-López, PhD (he/him)' -> ('jose', 'garcialopez')."""
    s = _BRACKETS.sub(" ", full_name or "")
    s = _CREDENTIALS.sub(" ", s)
    s = re.sub(r"\b(dr|mr|mrs|ms|prof)\.?\s", " ", s, flags=re.I)
    s = "".join(ch if (ch.isalpha() or ch in " -'.") else " " for ch in s)
    parts = [p for p in re.split(r"[\s.]+", s) if p]
    if not parts:
        return "", ""
    first = ascii_fold(parts[0]).replace("'", "").replace("-", "")
    last = ascii_fold(parts[-1]).replace("'", "").replace("-", "") if len(parts) > 1 else ""
    return first, last
