"""Deterministic sensitive-data formats. Findings contain offsets, never values.

Checks classify plausible identifiers; they do not establish identity, ownership,
or issuance. Ambiguous national/document numbers require contextual labels.
"""
from dataclasses import dataclass
import ipaddress
import re

CLASSIFICATIONS = (
    'EMAIL_ADDRESS', 'IP_ADDRESS', 'MAC_ADDRESS', 'VIN', 'CREDIT_CARD_NUMBER',
    'IBAN_CODE', 'PHONE_NUMBER', 'SOCIAL_SECURITY_NUMBER', 'ITIN',
    'PASSPORT_NUMBER', 'BANK_ACCOUNT_NUMBER', 'NHS_NUMBER_UK',
    'NATIONAL_INSURANCE_NUMBER_UK',
)

# Published national IBAN lengths; unknown jurisdictions are not guessed.
IBAN_LENGTHS = dict(AO=25, AL=28, AD=24, AT=20, AZ=28, BH=22, BE=16, BI=27,
    BJ=28, BY=28, BA=20, BR=29, BG=22, BF=28, CV=25, CM=27, CF=27, TD=27, KM=27,
    CG=27, CR=22, CI=28, HR=21, CY=28, CZ=24, DK=18, DJ=27, DO=28, EG=29,
    SV=28, GQ=27, EE=20, FO=18, FK=18, FI=18, FR=27, GA=27, GE=22, DE=22, GI=23,
    GR=27, GL=18, GT=28, GW=25, HN=28, HU=28, IS=26, IQ=23, IE=22, IL=23,
    IT=27, JO=30, KZ=20, XK=20, KW=30, LV=21, LB=28, LY=25, LI=21, LT=20,
    LU=20, MG=27, ML=28, MT=31, MR=27, MU=30, MD=24, MC=27, MN=20, ME=22,
    MZ=25, NL=18, NI=28, NE=28, MK=19, NO=15, OM=23, PK=24, PS=29, PL=28,
    PT=25, QA=29, RO=24, RU=33, LC=32, SM=27, ST=25, SA=24, SN=28, RS=22,
    SC=31, SK=24, SI=19, SO=23, ES=24, SD=18, SE=24, CH=21, TL=23, TG=28,
    TN=24, TR=26, YE=30, UA=29, AE=23, GB=22, VA=22, VG=24)


@dataclass(frozen=True)
class Finding:
    classification: str
    start: int
    end: int


def _digits(value):
    return ''.join(c for c in value if c.isascii() and c.isdigit())


def _email(value):
    local, domain = value.rsplit('@', 1)
    return (len(value) <= 254 and len(local) <= 64 and len(domain) <= 253 and
            not local.startswith('.') and not local.endswith('.') and '..' not in local and
            all(1 <= len(label) <= 63 for label in domain.split('.')))


def _luhn(value):
    digits = _digits(value)
    if not 13 <= len(digits) <= 19 or len(set(digits)) == 1:
        return False
    total = 0
    for index, char in enumerate(reversed(digits)):
        n = int(char)
        if index % 2:
            n = n * 2 - (9 if n >= 5 else 0)
        total += n
    return total % 10 == 0


def _iban(value):
    value = value.replace(' ', '').upper()
    if IBAN_LENGTHS.get(value[:2]) != len(value):
        return False
    remainder = 0
    for char in value[4:] + value[:4]:
        for digit in (str(ord(char) - 55) if char.isalpha() else char):
            remainder = (remainder * 10 + int(digit)) % 97
    return remainder == 1


def _vin(value):
    value = value.upper()
    if not re.fullmatch(r'[A-HJ-NPR-Z0-9]{17}', value) or len(set(value)) == 1:
        return False
    # ISO 3779 check digit is mandatory for North American VINs. Elsewhere,
    # use the explicit VIN label and format; check digit is not universal.
    if value[0] not in '12345':
        return True
    mapping = {**dict(zip('ABCDEFGH', range(1, 9))),
               **dict(zip('JKLMNPR', (1, 2, 3, 4, 5, 7, 9))),
               **dict(zip('STUVWXYZ', range(2, 10)))}
    weights = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)
    checksum = sum((int(c) if c.isdigit() else mapping[c]) * w for c, w in zip(value, weights)) % 11
    return value[8] == ('X' if checksum == 10 else str(checksum))


def _nhs(value):
    digits = _digits(value)
    if len(digits) != 10 or len(set(digits)) == 1:
        return False
    check = 11 - sum(int(d) * weight for d, weight in zip(digits[:9], range(10, 1, -1))) % 11
    return check != 10 and (0 if check == 11 else check) == int(digits[-1])


def _ssn(value):
    digits = _digits(value)
    return (len(digits) == 9 and 1 <= int(digits[:3]) <= 899 and
            digits[:3] != '666' and digits[3:5] != '00' and digits[5:] != '0000')


def _itin(value):
    digits = _digits(value)
    return (len(digits) == 9 and digits[0] == '9' and
            (70 <= int(digits[3:5]) <= 88 or 90 <= int(digits[3:5]) <= 92 or
             94 <= int(digits[3:5]) <= 99))


def _nino(value):
    compact = re.sub(r'\s', '', value).upper()
    return compact[:2] not in {'BG', 'GB', 'NK', 'KN', 'TN', 'NT', 'ZZ'}


class SensitiveDataDetector:
    """Format-specific matching and checksums, with selectable classifications."""

    def __init__(self, classifications=None):
        selected = CLASSIFICATIONS if classifications is None else classifications
        if (not isinstance(selected, (list, tuple)) or not selected or
                any(not isinstance(x, str) or x not in CLASSIFICATIONS for x in selected)):
            raise ValueError('PII classifications must select known classification tags')
        self.classifications = frozenset(selected)

    def detect(self, text):
        found = []

        def add(tag, pattern, validate=lambda _: True, group=0, flags=re.I):
            if tag not in self.classifications:
                return
            for match in re.finditer(pattern, text, flags):
                value = match.group(group)
                if validate(value):
                    found.append(Finding(tag, *match.span(group)))

        add('EMAIL_ADDRESS', r'(?<![\w.+-])[A-Z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[A-Z0-9](?:[A-Z0-9-]*[A-Z0-9])?(?:\.[A-Z0-9](?:[A-Z0-9-]*[A-Z0-9])?)+\b', _email)
        add('IP_ADDRESS', r'(?<![\w.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![\w]|\.[0-9])', self._ip)
        if 'IP_ADDRESS' in self.classifications:
            for match in re.finditer(r'(?<![\w:])(?=[A-F0-9:.]*:[A-F0-9:.]*:)[A-F0-9:.]+(?![\w:])', text, re.I):
                value = match.group().rstrip('.')
                if self._ip(value):
                    found.append(Finding('IP_ADDRESS', match.start(), match.start() + len(value)))
        add('MAC_ADDRESS', r'(?<![\w:.-])(?:[0-9A-F]{2}:){5}[0-9A-F]{2}(?![\w:])')
        add('MAC_ADDRESS', r'(?<![\w:.-])(?:[0-9A-F]{2}-){5}[0-9A-F]{2}(?![\w-])')
        add('MAC_ADDRESS', r'(?<![\w.])(?:[0-9A-F]{4}\.){2}[0-9A-F]{4}(?![\w.])')
        add('VIN', r'\b[1-5][A-HJ-NPR-Z0-9]{16}\b', _vin)
        add('VIN', r'\bVIN(?:\s+(?:number|no\.?))?\s*[:#=-]?\s*(?P<value>[A-HJ-NPR-Z0-9]{17})\b', _vin, 'value')
        add('CREDIT_CARD_NUMBER', r'(?<!\w)(?:[0-9][ -]?){12,18}[0-9](?!\w|[ -]?[0-9])', _luhn)
        if 'IBAN_CODE' in self.classifications:
            for start in re.finditer(r'(?<![A-Z0-9])[A-Z]{2}[0-9]{2}', text, re.I):
                length = IBAN_LENGTHS.get(start.group()[:2].upper())
                if length:
                    match = re.match(r'[A-Z]{2}[0-9]{2}(?: ?[A-Z0-9]){' + str(length - 4) + r'}(?![A-Z0-9])', text[start.start():], re.I)
                    if match and _iban(match.group()):
                        found.append(Finding('IBAN_CODE', start.start(), start.start() + match.end()))
        add('SOCIAL_SECURITY_NUMBER', r'(?<!\w)[0-9]{3}(?P<s>[- ])[0-9]{2}(?P=s)[0-9]{4}(?!\w|[- ]?[0-9])', _ssn)
        add('SOCIAL_SECURITY_NUMBER', r'\b(?:SSN|social\s+security(?:\s+number)?)\s*[:#=-]?\s*(?P<value>[0-9]{9})\b', _ssn, 'value')
        add('ITIN', r'(?<!\w)9[0-9]{2}(?P<s>[- ])(?:7[0-9]|8[0-8]|9[0-2]|9[4-9])(?P=s)[0-9]{4}(?!\w)', _itin)
        add('ITIN', r'\bITIN\s*[:#=-]?\s*(?P<value>[0-9]{9})\b', _itin, 'value')
        add('PASSPORT_NUMBER', r'\bpassport(?:\s+(?:number|no\.?))?\s*[:#=-]?\s*(?P<value>[A-Z0-9]{6,12})\b',
            lambda v: any(c.isdigit() for c in v), 'value')
        add('BANK_ACCOUNT_NUMBER', r'\b(?:bank\s+account(?:\s+(?:number|no\.?))?|account\s+(?:number|no\.?)|a/c)\s*[:#=-]?\s*(?P<value>[0-9](?:[ -]?[0-9]){5,33})(?!\w|[ -]?[0-9])',
            lambda v: len(set(_digits(v))) > 1, 'value')
        add('NHS_NUMBER_UK', r'(?<!\w)[0-9]{3} [0-9]{3} [0-9]{4}(?!\w)', _nhs)
        add('NHS_NUMBER_UK', r'\bNHS(?:\s+(?:number|no\.?))?\s*[:#=-]?\s*(?P<value>[0-9]{10})\b', _nhs, 'value')
        add('NATIONAL_INSURANCE_NUMBER_UK', r'\b[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\s?[0-9]{2}\s?[0-9]{2}\s?[0-9]{2}\s?[A-D]\b', _nino)
        specific = list(found)
        def phone(value):
            count = len(_digits(value))
            return 8 <= count <= 15
        before = len(found)
        add('PHONE_NUMBER', r'(?<!\w)\+[1-9](?:[ .-]?[0-9]){7,14}(?!\w|[ .-]?[0-9])', phone)
        add('PHONE_NUMBER', r'(?<!\w)(?:\([2-9][0-9]{2}\)[ .-]?|[2-9][0-9]{2}[-.])[2-9][0-9]{2}[-.][0-9]{4}(?!\w)', phone)
        add('PHONE_NUMBER', r'\b(?:phone|mobile|telephone|tel)(?:\s+(?:number|no\.?))?\s*[:#=-]?\s*(?P<value>\+?(?:\([0-9]{1,4}\)|[0-9])[0-9 .()-]{5,24}[0-9])(?!\w|[ .()-]?[0-9])',
            lambda v: 7 <= len(_digits(v)) <= 15, 'value')
        # Prefer checksum/context-backed identifiers to generic telephone formats.
        found[before:] = [f for f in found[before:] if not any(f.start < p.end and p.start < f.end for p in specific)]
        return sorted(set(found), key=lambda f: (f.start, f.end, f.classification))

    @staticmethod
    def _ip(value):
        try:
            ipaddress.ip_address(value)
            return True
        except ValueError:
            return False

    def redact(self, text, findings):
        # Resolve overlaps by covering the union and retaining all classification tags.
        groups = []
        for finding in findings:
            if groups and finding.start < groups[-1][1]:
                start, end, tags = groups[-1]
                groups[-1] = (start, max(end, finding.end), tags | {finding.classification})
            else:
                groups.append((finding.start, finding.end, {finding.classification}))
        for start, end, tags in reversed(groups):
            text = text[:start] + '[' + '|'.join(sorted(tags)) + '-REDACTED]' + text[end:]
        return text


class SensitiveDataEvaluator:
    """Same decision contract as LLM judges; no model invocation or token usage."""

    async def evaluate(self, policy, texts, *, phase, context=None):
        import asyncio
        return await asyncio.to_thread(self._evaluate_sync, policy, texts)

    @staticmethod
    def _evaluate_sync(policy, texts):
        from .judge import JudgeDecision
        detector = SensitiveDataDetector(policy.classifications)
        matches = [detector.detect(text) for text in texts]
        tags = tuple(sorted({f.classification for findings in matches for f in findings}))
        replacement = (tuple(detector.redact(text, findings) for text, findings in zip(texts, matches))
                       if tags and policy.action in ('mask', 'redact') else None)
        return JudgeDecision(bool(tags), 'Sensitive-data format detected' if tags else 'No selected format detected',
                             replacement, tags)
