"""Positive and negative format tests; examples are synthetic/public test values."""
import pytest
from framework.guardrails.pii import SensitiveDataDetector, CLASSIFICATIONS


@pytest.mark.parametrize('tag,text', [
    ('EMAIL_ADDRESS', 'Contact alice@example.org.'),
    ('IP_ADDRESS', 'Server 192.0.2.10.'),
    ('IP_ADDRESS', 'IPv6 [2001:db8::1]'),
    ('IP_ADDRESS', 'Loopback ::1'),
    ('MAC_ADDRESS', 'Device 02:11:22:33:44:55'),
    ('MAC_ADDRESS', 'Device 02-11-22-33-44-55'),
    ('MAC_ADDRESS', 'Device 0211.2233.4455'),
    ('VIN', 'VIN: 1M8GDM9AXKP042788'),
    ('VIN', 'VIN: WVWZZZ1JZXW000001'),
    ('CREDIT_CARD_NUMBER', 'Card: 4111 1111 1111 1111'),
    ('CREDIT_CARD_NUMBER', 'Card: 5555555555554444'),
    ('IBAN_CODE', 'IBAN: GB82 WEST 1234 5698 7654 32'),
    ('IBAN_CODE', 'IBAN: DE89370400440532013000'),
    ('PHONE_NUMBER', 'Call +44 20 7946 0958'),
    ('PHONE_NUMBER', 'Call (212) 555-0123'),
    ('PHONE_NUMBER', 'Call 212-555-0123'),
    ('SOCIAL_SECURITY_NUMBER', 'SSN: 123-45-6789'),
    ('SOCIAL_SECURITY_NUMBER', 'SSN: 123456789'),
    ('ITIN', 'ITIN: 912-70-1234'),
    ('ITIN', 'ITIN: 912701234'),
    ('PASSPORT_NUMBER', 'Passport number: A1234567'),
    ('BANK_ACCOUNT_NUMBER', 'Bank account number: 1234 5678'),
    ('NHS_NUMBER_UK', 'NHS number: 9434765919'),
    ('NHS_NUMBER_UK', 'Record 943 476 5919'),
    ('NATIONAL_INSURANCE_NUMBER_UK', 'NI: AB 12 34 56 C'),
])
def test_valid_formats(tag, text):
    findings = SensitiveDataDetector([tag]).detect(text)
    assert findings, (tag, text)
    assert all(f.classification == tag and text[f.start:f.end] for f in findings)


@pytest.mark.parametrize('tag,text', [
    ('EMAIL_ADDRESS', 'name@ invalid.example'),
    ('IP_ADDRESS', '999.999.999.999'),
    ('IP_ADDRESS', '2001:db8::1::2'),
    ('IP_ADDRESS', 'Time is 12:34:56'),
    ('MAC_ADDRESS', '02:11:22:33:44:ZZ'),
    ('MAC_ADDRESS', '02:11:22:33:44:55:66:77'),
    ('VIN', '1M8GDM9A0KP042788'),  # incorrect check digit
    ('VIN', 'VIN: WVWZZZ1JZIW000001'),  # forbidden I
    ('VIN', 'WVWZZZ1JZXW000001'),  # outside North America needs label
    ('CREDIT_CARD_NUMBER', '4111 1111 1111 1112'),
    ('CREDIT_CARD_NUMBER', '0000000000000000'),
    ('IBAN_CODE', 'GB83 WEST 1234 5698 7654 32'),
    ('IBAN_CODE', 'XX82 WEST 1234 5698 7654 32'),
    ('IBAN_CODE', 'GB82 WEST 1234 5698 7654 321'),
    ('PHONE_NUMBER', 'There were 1234567890 requests.'),
    ('SOCIAL_SECURITY_NUMBER', '000-12-3456 666-12-3456 900-12-3456'),
    ('SOCIAL_SECURITY_NUMBER', '123-00-3456 123-12-0000'),
    ('SOCIAL_SECURITY_NUMBER', 'There were 123456789 requests'),
    ('ITIN', '912-89-1234 912-93-1234'),
    ('PASSPORT_NUMBER', 'An unlabelled A1234567 is ambiguous'),
    ('PASSPORT_NUMBER', 'Passport expires soon'),
    ('BANK_ACCOUNT_NUMBER', 'There were 12345678 requests'),
    ('NHS_NUMBER_UK', 'NHS: 9434765918'),
    ('NHS_NUMBER_UK', 'NHS: 0000000000'),
    ('NATIONAL_INSURANCE_NUMBER_UK', 'QQ123456C BG123456C AB123456E'),
])
def test_invalid_formats_and_context_avoid_false_positives(tag, text):
    assert not SensitiveDataDetector([tag]).detect(text)


def test_all_classifications_present_and_redacted_without_raw_values():
    detector = SensitiveDataDetector()
    assert len(CLASSIFICATIONS) == 13
    text = 'Contact alice@example.org from 192.0.2.10. SSN: 123-45-6789'
    findings = detector.detect(text)
    assert {f.classification for f in findings} == {'EMAIL_ADDRESS', 'IP_ADDRESS', 'SOCIAL_SECURITY_NUMBER'}
    redacted = detector.redact(text, findings)
    assert 'alice@example.org' not in redacted and '123-45-6789' not in redacted
    assert 'alice@example.org' not in repr(findings) and '123-45-6789' not in repr(findings)
    assert not detector.detect(redacted)


def test_classification_selection_is_validated():
    for classifications in ([], ['unknown'], 'EMAIL_ADDRESS', [None]):
        with pytest.raises(ValueError):
            SensitiveDataDetector(classifications)


def test_checksum_identifier_is_not_also_tagged_as_generic_phone():
    findings = SensitiveDataDetector().detect('NHS: 943 476 5919')
    assert [f.classification for f in findings] == ['NHS_NUMBER_UK']


def test_ipv4_mapped_ipv6_and_sentence_punctuation_are_fully_redacted():
    detector = SensitiveDataDetector(['IP_ADDRESS'])
    text = 'Address ::ffff:192.0.2.128.'
    findings = detector.detect(text)
    assert any(text[f.start:f.end] == '::ffff:192.0.2.128' for f in findings)
    assert detector.redact(text, findings) == 'Address [IP_ADDRESS-REDACTED].'


def test_phone_label_supports_national_format_without_guessing_arbitrary_numbers():
    detector = SensitiveDataDetector(['PHONE_NUMBER'])
    assert detector.detect('Phone: 020 7946 0958')
    assert not detector.detect('There were 02079460958 requests')


@pytest.mark.parametrize('value', ['.alice@example.org', 'alice..smith@example.org',
    'alice.@example.org', 'a' * 65 + '@example.org'])
def test_email_dot_and_length_rules(value):
    assert not SensitiveDataDetector(['EMAIL_ADDRESS']).detect(value)
