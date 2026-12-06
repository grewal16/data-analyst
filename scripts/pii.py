"""PII detection (by column name or values) and masking."""
import re

NAME = re.compile(
    r"^((first|last|middle|full|given|family|customer|cust|client|employee|emp|holder|account_holder|contact)_?)?"
    r"(name|surname)$"
    r"|^(e_?mail|email_address|phone|phone_no|phone_number|mobile|mobile_no|msisdn|tel|telephone|"
    r"address|addr|address_line_?\d?|street|post_?code|postal_code|zip|zip_code|dob|date_of_birth|birth_date|"
    r"ssn|nino|ni_number|national_id|pan|pan_number|aadhaar|passport|passport_no|tax_id|iban|card_no|"
    r"card_number|account_number|acct_no|account_no|sort_code|ip|ip_address)$", re.I)
VALUES = [
    re.compile(r"^[\w.+-]+@[\w-]+\.[\w.]+$"),            # email
    re.compile(r"^\+?\d[\d -]{9,14}\d$"),                 # phone
    re.compile(r"^\d{13,19}$"),                           # card number
    re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$"),        # IBAN
]
MASK = "***"


def is_pii_value(value):
    return isinstance(value, str) and any(p.match(value.strip()) for p in VALUES)


def is_pii(column, sample=()):
    """True if the column name or at least half of its sampled text values look like PII."""
    if NAME.match(column):
        return True
    texts = [v for v in sample if isinstance(v, str) and v.strip()]
    return bool(texts) and sum(map(is_pii_value, texts)) >= 0.5 * len(texts)


def mask(value):
    return MASK if is_pii_value(value) else value
