# Deterministic sensitive-data classifications

The `pii` policy uses format rules and validators, not an LLM. It shares ranks,
input/output phases, conversation windows, block/redact actions and GUARDRAIL
tracing with other policies. It declares no judge endpoint and incurs no judge
tokens. Classifications describe plausible identifier formats, not verified
identities, valid issuance or account ownership.

| Classification tag | Recognized format and validation |
|---|---|
| `EMAIL_ADDRESS` | ASCII dot-atom local part and dotted DNS domain; dot placement, label and email length limits; no quoted local parts or internationalized Unicode mailboxes |
| `IP_ADDRESS` | IPv4 or IPv6, including compressed and IPv4-mapped IPv6; parsed by Python `ipaddress`, not regex alone |
| `MAC_ADDRESS` | Six hexadecimal octets separated consistently by colons or hyphens, or Cisco `xxxx.xxxx.xxxx` notation |
| `VIN` | 17 alphanumeric characters excluding I/O/Q. North American prefixes 1–5 require the ISO 3779 check digit; other regions require a `VIN` label and format validation because checksum requirements differ |
| `CREDIT_CARD_NUMBER` | 13–19 digits, optionally separated by spaces/hyphens; Luhn checksum; repeated identical-digit values rejected. Does not establish issuer validity |
| `IBAN_CODE` | Country code, two check digits and country-specific length; optional spaces; mod-97 checksum. Supported jurisdictions are explicitly listed in `IBAN_LENGTHS`; unknown countries are not guessed |
| `PHONE_NUMBER` | International `+` notation with 8–15 digits, NANP formatted numbers, or a phone/mobile/telephone/tel-labelled national number with 7–15 digits; no country/carrier assignment lookup |
| `SOCIAL_SECURITY_NUMBER` | US 3-2-4 grouped digits, or nine digits with an SSN/social-security label. Rejects area 000/666/900–999, group 00 and serial 0000 |
| `ITIN` | Nine digits starting with 9; middle pair 70–88, 90–92 or 94–99; grouped 3-2-4, or unformatted with an ITIN label |
| `PASSPORT_NUMBER` | A passport-labelled 6–12-character alphanumeric candidate containing a digit. Country-specific issuance rules are not inferred |
| `BANK_ACCOUNT_NUMBER` | A bank-account/account-number/a-c-labelled 6–34-digit candidate, optionally grouped with spaces/hyphens; rejects repeated identical digits. No universal bank-account checksum exists |
| `NHS_NUMBER_UK` | Ten digits passing NHS modulus-11 validation; grouped 3-3-4 or unformatted with an NHS label; repeated digits rejected |
| `NATIONAL_INSURANCE_NUMBER_UK` | Two allowed letters, six digits and suffix A–D, optionally spaced. Invalid letters/prefixes BG/GB/NK/KN/TN/NT/ZZ rejected |

Ambiguous unlabelled numeric strings are intentionally not all classified as
passport, bank account, SSN, national telephone or NHS numbers. Context requirements
reduce false positives and can miss unlabelled identifiers. Names and postal
addresses are not included because the requested list does not define them.
This format detector is not a complete international DLP product.

## Configuration

```yaml
guardrails:
  enabled: true
  policies:
    - name: sensitive_data
      type: pii
      engine: deterministic
      rank: 0
      phases: [input, output]
      conversation_window: 2
      action: redact
      response_evaluation: full
      classifications:
        - EMAIL_ADDRESS
        - IP_ADDRESS
        - MAC_ADDRESS
        - VIN
        - CREDIT_CARD_NUMBER
        - IBAN_CODE
        - PHONE_NUMBER
        - SOCIAL_SECURITY_NUMBER
        - ITIN
        - PASSPORT_NUMBER
        - BANK_ACCOUNT_NUMBER
        - NHS_NUMBER_UK
        - NATIONAL_INSURANCE_NUMBER_UK
```

Omit `classifications` to select all 13. Unknown or empty classifications fail
configuration validation. Do not set a model or prompt for deterministic PII.
Regex scanning runs off the async event loop under the policy timeout and content
size limit. Output PII defaults to full-response buffering. With `action: mask`
and `response_evaluation: streaming`, it retains at least 512 raw characters, backs
up to a whitespace boundary and across overlapping detections, and releases only
checked masked prefixes. All output policies must support incremental evaluation.
PII blocking and any full-mode policy still force full-response buffering.

Redaction replaces matched spans with e.g. `[EMAIL_ADDRESS-REDACTED]`; overlapping
findings are merged so no matched remainder leaks. The replacement is scanned
again before acceptance. Only selected content fields change, not IDs, roles,
usage or authentication metadata. Input redaction of signed application context
still requires explicit verification/rebinding.

## Classification telemetry

GUARDRAIL spans include `agentops.guardrail.engine=deterministic` and an
`agentops.guardrail.classifications` list of detected tags. Request trace tags use
`agentops.guardrail.<input|output>.<policy-name>.classifications`. Findings contain
the tag and offsets, not matched values; public block decisions include only
classification names and a generic message. Redaction classification tags remain
available after the sanitized text passes its second check.

This does not remove sensitive contents already captured by other root traces,
App storage or customer instrumentation outside the middleware boundary.


### Sensitive-data action

PII policies support `action: mask` (default when omitted) and `action: block`.
Masking replaces matched identifiers with classification placeholders such as
`[EMAIL_ADDRESS-REDACTED]`, rechecks the sanitized content, and releases it only
when the recheck passes. Metadata retains `flagged: true`, `action: mask`,
`masked: true`, and `blocked: false`. Blocking rejects the request/response.
This applies to both input and output phases. Incremental masking retains
unfinished identifiers across chunks; short answers may remain in the retained
tail until completion. Existing `action: redact`
PII configuration is accepted as an alias for `mask`. Other guardrail defaults
remain unchanged. Evaluation failures continue to block safely.

```yaml
guardrails:
  policies:
    - name: sensitive_data
      type: pii
      phases: [input, output]
      action: mask  # optional; use block to reject instead
```
