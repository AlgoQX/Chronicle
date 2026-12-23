"""Mask Indian PII before anything reaches the model, the evidence store or a report.

Three layers, applied by mask():

1. Key-based: a dict value whose key names a PII field (consignee_mobile, phone, shipper_gstin, pan,
   aadhaar, consignee_kyc, uid, ...) becomes "[MASKED]" whatever its type or format, so an int
   mobile or a badly formatted GSTIN in a SQL row can't slip through. Keys are compared
   case-insensitively with "_" and "-" removed. None stays None (absence isn't PII).
2. Typed values: an int (or integral float) whose digits form an Indian mobile number (10 digits
   starting 6-9, optionally with a leading 91) or an Aadhaar number (12 digits starting 2-9) is
   replaced by "[MOBILE]" / "[AADHAAR]".
3. Text patterns on every string: credentials (bearer tokens, api_key=/token=/password= values,
   sk-/ghp_/AKIA style keys), email addresses, GSTIN, PAN, mobile (incl. "98765 43210", "+91-98765-43210",
   "(+91) 9876543210") and Aadhaar (incl. "2345 6789 0123", "2345.6789.0123"). GSTIN contains a
   PAN, so it is masked first; +91 mobiles go before Aadhaar so their 12 digits aren't taken for one.

Scoped pseudonyms: each masked value carries a short keyed tag, "[MOBILE#dpakmc...]" (128-bit, letters a-p), so the same
mobile number gets the same tag everywhere in one investigation and different numbers get different
tags. Equality and inequality survive masking (two events from one consignee still look alike) but
the value doesn't: the tag is an HMAC under a key made of a per-process random secret and the scope
name (set_scope(incident_id)), so tags can't be reversed by guessing numbers, and tags from different
scopes or processes don't link. Credentials get no tag. Dict keys are masked like values.

mask() is idempotent: masking already-masked data changes nothing (the evidence chain relies on
this, because masking happens before hashing and must not change a sealed record).
"""
from __future__ import annotations

import contextvars
import hashlib
import hmac
import math
import numbers
import os
import re
from decimal import Decimal
from typing import Any

MASKED = "[MASKED]"
TAG_HEX = 32  # 128-bit tags: collisions are negligible at any incident's cardinality
# tags are spelt with the letters a-p (one per hex digit), never digits, so a tag can't itself look like a
# mobile or Aadhaar number to a later masking pass
TAG_RX = re.compile(r"\[(?:MASKED|MOBILE|AADHAAR|PAN|GSTIN|EMAIL)#[a-p]{%d}\]|\[(?:MASKED|CREDENTIAL)\]" % TAG_HEX)
_LETTERS = str.maketrans("0123456789abcdef", "abcdefghijklmnop")

_SECRET = os.urandom(32)
# per-investigation key, held in a context variable so concurrent investigations (API jobs, threads)
# never share or overwrite each other's scope
_KEY: contextvars.ContextVar[bytes] = contextvars.ContextVar("chronicle_pseudonym_key",
                                                             default=hmac.new(_SECRET, b"default", hashlib.sha256).digest())


def set_scope(name: str) -> None:
    """Start a pseudonym scope (one investigation) in the current context."""
    _KEY.set(hmac.new(_SECRET, name.encode(), hashlib.sha256).digest())


def _norm(label: str, raw: str) -> str:
    if label in ("MOBILE", "AADHAAR"):
        d = re.sub(r"\D", "", raw)
        return d[-10:] if label == "MOBILE" else d
    if label == "EMAIL":
        return raw.lower()
    return raw.upper().replace(" ", "") if label in ("PAN", "GSTIN") else raw


def pseudonym(label: str, raw: Any) -> str:
    tag = hmac.new(_KEY.get(), f"{label}:{_norm(label, str(raw))}".encode(), hashlib.sha256).hexdigest()[:TAG_HEX].translate(_LETTERS)
    return f"[{label}#{tag}]"

# normalised (lower case, "_" and "-" removed) dict keys whose values are always masked
PII_KEYS = frozenset({
    "consigneemobile", "mobile", "phone", "phonenumber", "contactnumber",
    "shippergstin", "gstin", "gst", "pan", "pannumber",
    "aadhaar", "aadhar", "consigneekyc", "kyc", "uid",
    "email", "emailaddress", "consigneeemail", "password", "passwd", "secret", "token", "apikey",
    "accesstoken", "authorization", "auth", "bearer",
})

_MOBILE_PREFIX = r"(?:(?:\+91|\(\+91\)|0091)[ .-]?|0)"
PATTERNS = [
    # credentials first, so their characters can't be read as a phone or Aadhaar number.
    # URI userinfo (postgres://user:pass@host, https://user:token@host) loses user and password both.
    ("CREDENTIAL_URI", re.compile(r"(?i)\b([a-z][a-z0-9+.-]{1,20}://)[^\s/@:\[\]]+(?::[^\s/@]*)?@")),
    ("CREDENTIAL", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}")),
    ("CREDENTIAL", re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|secret|password|token)"
                              r"(\s*[:=]\s*)[\"']?[^\s\"',;]{6,}")),
    ("CREDENTIAL", re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAKIA[0-9A-Z]{16}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    # case-insensitive: "abcde1234f" is the same PAN as "ABCDE1234F" (and gets the same tag)
    ("GSTIN", re.compile(r"(?i)\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")),
    ("PAN", re.compile(r"(?i)\b[A-Z]{5}\d{4}[A-Z]\b")),
    # 10 digits starting 6-9, optionally split 5-5 by a space or hyphen, with an optional +91 /
    # (+91) / 0091 / 0 prefix. Not preceded or followed by a word character, so it can't be a
    # slice of an id, a hex hash or a longer number.
    ("MOBILE", re.compile(rf"(?<!\w){_MOBILE_PREFIX}?[6-9]\d{{4}}[ -]?\d{{5}}(?!\w)")),
    # 12 digits starting 2-9, optionally split 4-4-4 by one consistent separator
    ("AADHAAR", re.compile(r"\b[2-9]\d{3}([ .-]?)\d{4}\1\d{4}\b")),
]

_INT_PATTERNS = [
    ("MOBILE", re.compile(r"(?:91)?[6-9]\d{9}")),
    ("AADHAAR", re.compile(r"[2-9]\d{11}")),
]


def normalise_key(key: Any) -> str:
    return str(key).lower().replace("_", "").replace("-", "")


def is_pii_key(key: Any) -> bool:
    return isinstance(key, str) and normalise_key(key) in PII_KEYS


def mask_text(text: str) -> str:
    for label, rx in PATTERNS:
        if label == "CREDENTIAL_URI":
            text = rx.sub(lambda m: m.group(1) + "[CREDENTIAL]@", text)
        elif label == "CREDENTIAL":
            text = rx.sub("[CREDENTIAL]", text)
        else:
            text = rx.sub(lambda m, lb=label: pseudonym(lb, m.group(0)), text)
    return text


def mask_number(value: Any) -> Any:
    """Return the masked label if a number's digits form a mobile or Aadhaar number, else the number.

    Handles ints (and other integral types), integral floats and integral Decimals (DuckDB returns
    Decimal for DECIMAL columns)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, numbers.Integral):
        digits = str(int(value))
    elif isinstance(value, (float, Decimal)):
        try:
            if not math.isfinite(value) or value != int(value):
                return value
        except (TypeError, ValueError, OverflowError, ArithmeticError):
            return value
        digits = str(int(value))
    else:
        return value
    for label, rx in _INT_PATTERNS:
        if rx.fullmatch(digits):
            return pseudonym(label, digits)
    return value


def _mask_pii_value(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, str) and TAG_RX.fullmatch(v):
        return v  # already masked: idempotent
    return pseudonym("MASKED", v if not isinstance(v, str) else v.strip())


def mask(value: Any) -> Any:
    """Recursively mask strings and numbers inside dicts, lists and tuples. Returns a new value."""
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, bool):
        return value
    if isinstance(value, (numbers.Number, Decimal)):
        return mask_number(value)
    if isinstance(value, dict):
        return {(mask_text(k) if isinstance(k, str) else mask_number(k)): (_mask_pii_value(v) if is_pii_key(k) else mask(v))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(mask(v) for v in value)
    return value
