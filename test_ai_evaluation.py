import requests
import csv
import pytest
import os
import re

FORTIS_API_BASE = "http://127.0.0.1:8757"
CSV_PATH = os.path.join(os.path.dirname(__file__), "training", "evaluation_dataset.csv")

# Common English stopwords to ignore when checking for keyword overlap
STOPWORDS = {"the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", 
             "of", "with", "by", "is", "are", "was", "were", "be", "been", "being", 
             "have", "has", "had", "do", "does", "did", "will", "would", "could", 
             "should", "may", "might", "must", "shall", "can", "this", "that", "it", 
             "its", "as", "if", "then", "than", "too", "very", "just", "because", "so"}

def get_significant_words(text):
    """Extracts meaningful words from text, ignoring punctuation and stopwords."""
    text = text.lower()
    words = re.findall(r'\b\w+\b', text)
    return set(w for w in words if len(w) > 2 and w not in STOPWORDS)

def check_keyword_overlap(expected_text, actual_text, threshold=0.4):
    """Returns True if at least 'threshold' % of significant words match."""
    expected_words = get_significant_words(expected_text)
    if not expected_words:
        return True
    actual_words = get_significant_words(actual_text)
    matches = expected_words.intersection(actual_words)
    overlap_score = len(matches) / len(expected_words)
    return overlap_score >= threshold

def load_test_cases():
    assert os.path.exists(CSV_PATH), f"Dataset not found at {CSV_PATH}"
    with open(CSV_PATH, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return [row for row in reader if row.get('id')]

@pytest.fixture(scope="module")
def test_engagement():
    engagement_payload = {
        "client_name": "Auto-Eval-Client",
        "engagement_name": "Automated Test Run",
        "notes": "Temporary engagement for CSV evaluation"
    }
    eng_res = requests.post(f"{FORTIS_API_BASE}/engagements", json=engagement_payload)
    assert eng_res.status_code == 200, f"Failed to create engagement: {eng_res.text}"
    engagement_id = eng_res.json()["id"]
    
    print(f"\nCreated test engagement: {engagement_id}")
    yield engagement_id
    
    requests.delete(f"{FORTIS_API_BASE}/engagements/{engagement_id}")
    print("\nCleanup: Test engagement deleted.")

@pytest.mark.parametrize("row", load_test_cases(), ids=lambda row: row['id'])
def test_csv_evaluation_dataset(row):
    # 1. Create a FRESH engagement for this specific test
    eng_payload = {"client_name": "auto-eval-client", "engagement_name": f"test-{row['id']}"}
    eng_res = requests.post(f"{FORTIS_API_BASE}/engagements", json=eng_payload)
    assert eng_res.status_code == 200, f"Failed to create engagement for {row['id']}"
    engagement_id = eng_res.json()["id"]

    try:
        # 2. Upload File
        files = {"file": (f"test_{row['id']}.txt", row["content"], "text/plain")}
        data = {"engagement_id": engagement_id}
        upload_res = requests.post(f"{FORTIS_API_BASE}/upload", files=files, data=data)
        assert upload_res.status_code == 200, f"Upload failed for {row['id']}: {upload_res.text}"

        # 3. Send Chat Prompt
        chat_payload = {"engagement_id": engagement_id, "message": row["prompt"]}
        chat_res = requests.post(f"{FORTIS_API_BASE}/chat", json=chat_payload)
        assert chat_res.status_code == 200, f"Chat failed for {row['id']}: {chat_res.text}"
        
        ai_response_text = chat_res.json()["reply"]
        ai_response_lower = ai_response_text.lower()

        # 4. Checks (Framework, Severity, Overlap)
        expected_framework = row["expected_framework"].strip('"').strip().lower()
        framework_pass = expected_framework in ai_response_lower

        expected_severity = row["expected_severity"].strip('"').strip().lower()
        severity_pass = expected_severity in ai_response_lower

        expected_desc = row.get("expected_description", "").strip('"').strip()
        expected_rem = row.get("expected_remediation", "").strip('"').strip()
        desc_pass = check_keyword_overlap(expected_desc, ai_response_text, threshold=0.4) if expected_desc else True
        rem_pass = check_keyword_overlap(expected_rem, ai_response_text, threshold=0.4) if expected_rem else True

        # 5. Assertion
        all_pass = framework_pass and severity_pass and desc_pass and rem_pass
        if not all_pass:
            fail_reasons = []
            if not framework_pass: fail_reasons.append(f"Framework (Expected '{expected_framework}')")
            if not severity_pass: fail_reasons.append(f"Severity (Expected '{expected_severity}')")
            if not desc_pass: fail_reasons.append("Description (Keyword overlap < 40%)")
            if not rem_pass: fail_reasons.append("Remediation (Keyword overlap < 40%)")
            
            snippet = ai_response_text[:2000].replace('\n', ' ') + "..."
            pytest.fail(f"Failed on: {', '.join(fail_reasons)}\nAI Response Snippet: {snippet}")

    finally:
        # 6. CLEANUP: Delete the engagement so the next test starts fresh
        requests.delete(f"{FORTIS_API_BASE}/engagements/{engagement_id}")