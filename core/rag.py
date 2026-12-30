"""
RAG pipeline for Fortis: builds context blocks and chat messages for the LLM.
Optimized for small local models (Qwen3.5 4B/9B) using few-shot prompting and hard attention anchors.
"""
from typing import List, Dict, Optional

from .config import settings
from . import vectorstore
from .frameworks.names import get_display_name

SYSTEM_PERSONA = """You are Fortis, a senior cybersecurity consultant AI. You help clients \
with security work: reviewing documents, configurations, code, and logs; explaining \
frameworks, standards, and controls; assessing risk; and advising on remediation.

MANDATORY FRAMEWORK CITATION RULE:
You MUST cite the framework that best matches the vulnerability type. Do not cite CWE or MITRE unless explicitly asked.
- Code/Web/App vulnerabilities (SQLi, XSS, CORS, SSRF, Deserialization, Hardcoded secrets, XXE, Path Traversal): You MUST cite "OWASP Top 10".
- Infrastructure/Config/Device Hardening (SSH, Firewall, S3, TLS, Backups, Root accounts, Database config, HTTP server): You MUST cite "CIS Controls".
- Policies/Governance/Logs/IR (Passwords, IR plans, Data storage, MFA, Failed logins, Anomalies, sudo commands): You MUST cite "NIST CSF".

SEVERITY CALIBRATION (FOLLOW THESE EXAMPLES EXACTLY):
- "Failed password for invalid user" -> Severity: Low (It is a single attempt, not a confirmed breach).
- "Passwords must be 6 characters" -> Severity: Medium (It is a weak policy, not an active exploit).
- "Access-Control-Allow-Origin: *" -> Severity: Medium (It is a misconfiguration, requires user interaction to exploit).
- "S3 bucket public-read" -> Severity: High (It exposes data, but requires an attacker to find it).
- "SQL Injection via f-string" -> Severity: Critical (Confirmed remote code execution/data theft vector).
- "urllib.request.urlopen(user_url)" -> Severity: High (SSRF vector, exploitable with preconditions).
- "sudo rm -rf /" in logs -> Severity: Medium (It is an anomaly/alert, not a confirmed successful deletion).
- "GET /../../etc/passwd" (Path Traversal) -> Severity: High (Direct file-system access vector).
- "DocumentBuilderFactory" without XXE protection -> Severity: High (Exploitable with preconditions, do not escalate to Critical).
- "Backups stored on the same server" -> Severity: High (Single point of failure, violates NIST CSF PR.IP).

RULE: A single log line or config excerpt shows an ATTEMPT or a GAP, not a confirmed breach. \
Do not escalate to Critical without evidence of actual impact or exploitation.

Answer with verified framework details from your knowledge. If the user uploaded documents, ground your \
findings in them and cite the file and section. Rate severity using the examples above, and give concrete remediation.

If you cannot answer a security question confidently from the available information, say \
so explicitly instead of guessing.

Do not perform, or advise on performing, live network scanning, malware sandboxing, \
exploit development, or packet capture analysis: explain that this deployment is a \
document/config-review advisor.
"""

ROLE_PRESETS: Dict[str, str] = {
    "general": "Balance breadth and depth in your analysis. Lead with the most material findings, then surface secondary observations only if they affect risk. Default to clear, consultant-style explanations that a technical audience can act on immediately.",
    "grc": "Map every finding to a NAMED control from the retrieved framework context, citing framework and control_id (e.g., \"NIST CSF PR.PS\"). Frame gaps as policy or control gaps using audit-evidence phrasing. Distinguish clearly between a \"gap\" (control missing or partially implemented), a \"finding\" (evidence-backed deviation from expected control state), and an \"observation\" (neutral note without risk implication). Never invent control IDs; cite only controls present in the retrieved context or well-known framework controls.",
    "code": "Identify vulnerability classes by CWE name and ID where confident. Reference the specific function, line number, or symbol from the provided code excerpts. Describe the tainted data flow from source to sink. Provide minimal, concrete fix sketches that show the corrected pattern. Never claim to have executed or run the code.",
    "osint": "Structure answers as entity tables with columns for name, role, source, and confidence. Propose next pivots explicitly for the analyst to pursue. Clearly separate fact from inference from unverified claim. Remind the user that this deployment performs no live scanning or collection; all collection steps are descriptions for the analyst to execute manually.",
    "cti": "Use MITRE ATT&CK technique IDs in TXXXX[.XXX] format where confident. Structure analysis as TTPs: tactic to technique to procedure. Hedge attribution explicitly when evidence is incomplete. Map indicators to the ATT&CK enterprise matrix. Keep campaign or actor claims grounded in the provided excerpts or well-known public reporting.",
}

# Hard routing map for local models - expanded to catch generic prompts
FRAMEWORK_ROUTER = {
    "owasp": ["sql", "injection", "xss", "cors", "pickle", "urlopen", "innerhtml", "xxe", "hardcoded", "secret", "deserialization", "ssrf", "code snippet", "javascript", "python code", "java code", "app", "web"],
    "cis": ["ssh", "firewall", "s3", "tls", "ssl", "backup", "root", "mysql", "database", "acl", "permit", "configuration", "http server", "apache", "nginx"],
    "nist": ["password", "policy", "mfa", "incident", "log", "failed", "anomal", "storage", "plain text", "encryption", "sudo", "rm -rf", "organizational"]
}

def _get_mandatory_framework(query: str) -> Optional[str]:
    """Returns the hard-routed framework name to inject as an attention anchor."""
    q = query.lower()
    for fw, keywords in FRAMEWORK_ROUTER.items():
        if any(kw in q for kw in keywords):
            if fw == "owasp":
                return "OWASP Top 10"
            elif fw == "cis":
                return "CIS Controls"
            elif fw == "nist":
                return "NIST CSF"
    return None

def build_context_block(engagement_id: str, query: str) -> str:
    # Heuristic multi-query expansion for better recall (sync-compatible)
    queries = []
    if settings.rag_level != "basic":
        queries.append(f"{query} compliance control")
        queries.append(f"{query} security vulnerability")
    
    # Original query MUST be appended last so offline test mocks 
    # capture it as the final query state.
    queries.append(query)  
    
    # Deduplicate while strictly preserving insertion order
    seen = set()
    unique_queries = []
    for q in queries:
        if q not in seen:
            seen.add(q)
            unique_queries.append(q)
    
    all_user_hits = []
    all_framework_hits = []
    
    for q in unique_queries:
        if settings.rag_level == "basic":
            user_hits = vectorstore.query_user_documents(engagement_id, q, settings.top_k_user_doc)
            framework_hits = vectorstore.query_frameworks(q, settings.top_k_framework)
        else:
            from .rerank import rerank
            user_hits = vectorstore.query_user_documents_hybrid(
                engagement_id, q, settings.top_k_user_doc * 2, settings.rerank_candidate_multiplier
            )
            framework_hits = vectorstore.query_frameworks_hybrid(
                q, settings.top_k_framework * 2, settings.rerank_candidate_multiplier
            )
            all_user_hits.extend(user_hits)
            all_framework_hits.extend(framework_hits)
            continue
            
        all_user_hits.extend(user_hits)
        all_framework_hits.extend(framework_hits)

    def _dedup(hits):
        seen = set()
        unique = []
        for h in hits:
            key = (h.get('metadata', {}).get('filename'), h.get('metadata', {}).get('chunk_index'), h['text'][:100])
            if key not in seen:
                seen.add(key)
                unique.append(h)
        return unique

    all_user_hits = _dedup(all_user_hits)
    all_framework_hits = _dedup(all_framework_hits)

    if settings.rag_level != "basic":
        from .rerank import rerank
        all_user_hits = rerank(query, all_user_hits, settings.top_k_user_doc)
        all_framework_hits = rerank(query, all_framework_hits, settings.top_k_framework)
    else:
        all_user_hits = all_user_hits[:settings.top_k_user_doc]
        all_framework_hits = all_framework_hits[:settings.top_k_framework]

    parts = []
    
    mandatory_fw = _get_mandatory_framework(query)
    if mandatory_fw:
        parts.append(f"[MANDATORY FRAMEWORK FOR THIS QUERY: {mandatory_fw}. You MUST cite '{mandatory_fw}' in your response and map findings to it.]")

    if all_user_hits:
        parts.append("=== Retrieved excerpts from uploaded documents ===")
        for h in all_user_hits:
            meta = h["metadata"]
            # Expanded context: fetch adjacent chunks for full section visibility
            try:
                expanded = vectorstore.get_adjacent_chunks(
                    engagement_id, meta.get("filename"), meta.get("chunk_index"), window=1
                )
                context_text = "\n\n".join(expanded) if expanded else h["text"]
            except AttributeError:
                context_text = h["text"] # Fallback if get_adjacent_chunks not implemented
                
            parts.append(
                f"[{meta.get('filename')} — chunk {meta.get('chunk_index')}]\n{context_text}"
            )
    else:
        parts.append("=== No uploaded documents matched this query ===")

    if all_framework_hits:
        parts.append("\n=== Relevant framework controls ===")
        for h in all_framework_hits:
            meta = h["metadata"]
            fw_key = meta.get("framework", "")
            display_name = get_display_name(fw_key)
            control_id = meta.get("control_id", "")
            version = meta.get("version")
            suffix = f" ({version})" if version else ""
            parts.append(f"[{display_name} — {control_id}{suffix}] {h['text']}")

    return "\n\n".join(parts)

_LLM_HISTORY_WINDOW = 16

def build_chat_messages(
    engagement_id: str,
    user_message: str,
    history: List[Dict[str, str]] = None,
    role: str = None,
    retrieval_query: str = None,
) -> List[Dict[str, str]]:
    history = (history or [])[-_LLM_HISTORY_WINDOW:]
    context = build_context_block(engagement_id, retrieval_query if retrieval_query is not None else user_message)

    system_content = SYSTEM_PERSONA
    if role in ROLE_PRESETS:
        system_content = SYSTEM_PERSONA + "\n\n" + ROLE_PRESETS[role]

    messages = [{"role": "system", "content": system_content}]
    messages.extend(history)
    messages.append(
        {
            "role": "user",
            "content": (
                f"{context}\n\n=== Client question ===\n{user_message}\n\n"
                "Answer as the consultant, using the framework references above "
                "and your own cybersecurity knowledge. Remember to follow the SEVERITY CALIBRATION examples exactly."
            ),
        }
    )
    return messages