import requests
import json
import time

BASE_URL = "http://127.0.0.1:5000"

def test_health():
    print("Testing /api/health...")
    resp = requests.get(f"{BASE_URL}/api/health")
    print(resp.status_code, resp.json())
    return resp.status_code == 200

def test_analyze():
    print("\nTesting /api/analyze...")
    with open("sample_syllabus.txt", "rb") as f:
        files = {"file": f}
        data = {"weeks": 4, "hours": 10, "level": "Beginner"}
        resp = requests.post(f"{BASE_URL}/api/analyze", files=files, data=data)
    
    print(f"Status Code: {resp.status_code}")
    if resp.status_code == 200:
        res_json = resp.json()
        print(f"Successfully extracted {len(res_json.get('topics', []))} topics.")
        return True, res_json.get('topics', [])
    else:
        print(resp.text)
        return False, []

def test_chat(topic):
    print(f"\nTesting /api/chat for topic: {topic}...")
    data = {"topic": topic, "message": "Can you explain this simply?"}
    resp = requests.post(f"{BASE_URL}/api/chat", json=data)
    print(f"Status Code: {resp.status_code}")
    if resp.status_code == 200:
        print("Chat Response:", resp.json().get('response', ''))
        return True
    else:
        print(resp.text)
        return False

def test_quiz(topic):
    print(f"\nTesting /api/quiz for topic: {topic}...")
    data = {"topic": topic}
    resp = requests.post(f"{BASE_URL}/api/quiz", json=data)
    print(f"Status Code: {resp.status_code}")
    if resp.status_code == 200:
        print("Quiz loaded.")
        return True
    else:
        print(resp.text)
        return False

def test_summary(topic):
    print(f"\nTesting /api/summary for topic: {topic}...")
    data = {"topic": topic}
    resp = requests.post(f"{BASE_URL}/api/summary", json=data)
    print(f"Status Code: {resp.status_code}")
    if resp.status_code == 200:
        print("Summary loaded.")
        return True
    else:
        print(resp.text)
        return False

if __name__ == "__main__":
    test_health()
    success, topics = test_analyze()
    if success and topics:
        first_topic = topics[0]
        test_chat(first_topic)
        test_quiz(first_topic)
        test_summary(first_topic)
    else:
        print("Skipping AI-dependent endpoints due to analyze failure.")
