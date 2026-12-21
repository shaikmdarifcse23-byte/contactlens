"""Mobile numbers: looked up from licensed providers, never guessed. Normalized to E.164."""
import phonenumbers


def to_e164(raw: str, default_region: str = "IN") -> str | None:
    try:
        num = phonenumbers.parse(raw, default_region)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(num):
        return None
    return phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)


def is_mobile(e164: str) -> bool:
    num = phonenumbers.parse(e164, None)
    return phonenumbers.number_type(num) in (phonenumbers.PhoneNumberType.MOBILE,
                                             phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE)
