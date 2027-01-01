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

TOTAL_CASES = 20
PROCESSED_CASES = 0
PASSED_CASES = 0
FAILED_CASES = 0

def calculate_classification_metrics():
    accuracy = PASSED_CASES / TOTAL_CASES

    print("\n========== Classification Metrics ==========")
    print(f"Total cases: {TOTAL_CASES}")
    print(f"Passed cases: {PASSED_CASES}")
    print(f"Failed cases: {FAILED_CASES}")
    print(f"Accuracy: {accuracy:.4f} ({accuracy:.2%})")
    print("============================================")

@pytest.fixture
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
def test_csv_evaluation_dataset(row, test_engagement):
    global PROCESSED_CASES, PASSED_CASES, FAILED_CASES
    engagement_id = test_engagement
    
    # --- Upload File ---
    files = {"file": (f"test_{row['id']}.txt", row["content"], "text/plain")}
    data = {"engagement_id": engagement_id}
    upload_res = requests.post(f"{FORTIS_API_BASE}/upload", files=files, data=data)
    assert upload_res.status_code == 200, f"Upload failed for {row['id']}: {upload_res.text}"
	
    # --- Send Chat Prompt ---
    chat_payload = {"engagement_id": engagement_id, "message": row["prompt"]}
    chat_res = requests.post(f"{FORTIS_API_BASE}/chat", json=chat_payload)
    assert chat_res.status_code == 200, f"Chat failed for {row['id']}: {chat_res.text}"
    
    ai_response_text = chat_res.json()["reply"]
    ai_response_lower = ai_response_text.lower()
    
    # --- 1. Framework Check (Case-insensitive substring) ---
    expected_framework = row["expected_framework"].strip('"').strip().lower()
    framework_pass = expected_framework in ai_response_lower
    
    # --- 2. Severity Check ---
    expected_severity = row["expected_severity"].strip('"').strip().lower()
    severity_pass = expected_severity in ai_response_lower
    
    # --- 3. Description & Remediation Check (Keyword Overlap) ---
    expected_desc = row.get("expected_description", "").strip('"').strip()
    expected_rem = row.get("expected_remediation", "").strip('"').strip()
    
    desc_pass = check_keyword_overlap(expected_desc, ai_response_text, threshold=0.4) if expected_desc else True
    rem_pass = check_keyword_overlap(expected_rem, ai_response_text, threshold=0.4) if expected_rem else True
    
    # --- Final Assertion & Reporting ---
    all_pass = framework_pass and severity_pass and desc_pass and rem_pass

    PROCESSED_CASES = PROCESSED_CASES + 1

    if all_pass:
        PASSED_CASES = PASSED_CASES + 1
    else:
        FAILED_CASES = FAILED_CASES + 1

    # Print metrics after the final test case.
    if PROCESSED_CASES == TOTAL_CASES:
        calculate_classification_metrics()
    
    if not all_pass:
        # Build a detailed failure message so you know exactly what failed
        fail_reasons = []
        if not framework_pass: fail_reasons.append(f"Framework (Expected '{expected_framework}')")
        if not severity_pass: fail_reasons.append(f"Severity (Expected '{expected_severity}')")
        if not desc_pass: fail_reasons.append("Description (Keyword overlap < 40%)")
        if not rem_pass: fail_reasons.append("Remediation (Keyword overlap < 40%)")
        
        # Print the first 2000 chars of the AI response to help debug
        snippet = ai_response_text[:5000].replace('\n', ' ') + "..."
        
        pytest.fail(
            f"Failed on: {', '.join(fail_reasons)}\n"
            f"AI Response Snippet: {snippet}"
        )
    else:
        print(f"PASS: {row['id']}")
        