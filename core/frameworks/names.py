"""
Canonical display names for security frameworks.
Used to render framework tags in prompts and enforce consistent naming in LLM outputs.
"""

DISPLAY_NAMES = {
    "NIST_CSF": "NIST CSF",
    "OWASP_TOP10": "OWASP Top 10",
    "CIS_CONTROLS": "CIS Controls",
    "NIST_800_53": "NIST SP 800-53",
    "MITRE_ATTACK": "MITRE ATT&CK",
    "ISO_27001": "ISO/IEC 27001",
    "PCI_DSS": "PCI DSS",
    "CWE_TOP25": "CWE Top 25",
    "GDPR": "GDPR",
    "HIPAA_SECURITY_RULE": "HIPAA Security Rule",
    "SOC2_TSC": "SOC 2 TSC",
    "CIS_BENCHMARKS": "CIS Benchmarks",
}

def get_display_name(framework_key: str) -> str:
    """Returns the canonical display name for a framework key."""
    if not framework_key:
        return "Unknown Framework"
    return DISPLAY_NAMES.get(framework_key, framework_key.replace("_", " ").title())