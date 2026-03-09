from flask import Flask, request, jsonify
from flask_cors import CORS
import os
import sys
import re
import json
import pypdf
from werkzeug.utils import secure_filename
from dotenv import load_dotenv

import docx # For Word support
import requests # For Local AI calls

load_dotenv()

app = Flask(__name__)
CORS(app)

# Cache for fast re-analysis
ANALYSIS_CACHE = {}

# Gemini API will be the sole engine

@app.before_request
def log_request():
    print(f"[Request]: [{request.method}] {request.path}")

@app.route('/api/ai-status', methods=['GET'])
def get_ai_status():
    """Checks connection to Cloud AI (Gemini)"""
    status = {
        "connected": False,
        "model": "Llama 3 70B (via Groq)"
    }
    
    if get_gemini():
        status["connected"] = True
    
    return jsonify(status)

# chat_local_ai removed

class GroqWrapper:
    def __init__(self, client, model_name):
        self.client = client
        self.model_name = model_name

    def generate_content(self, prompt):
        class ResponseWrapper:
            def __init__(self, text):
                self.text = text
        response = self.client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model=self.model_name,
        )
        return ResponseWrapper(response.choices[0].message.content)

def get_gemini():
    try:
        from groq import Groq
        api_key = os.environ.get('GROQ_API_KEY')
        if not api_key:
            return None
        client = Groq(api_key=api_key)
        # Using Llama 3 70B as a high performance drop in
        return GroqWrapper(client, 'llama-3.3-70b-versatile')
    except Exception as e:
        print(f"[Error] Groq load failed: {str(e)}")
        return None

# ==========================================
# 📄 UTILS (Self-contained)
# ==========================================

def extract_text_from_pdf(pdf_path):
    text = ""
    try:
        with open(pdf_path, 'rb') as file:
            reader = pypdf.PdfReader(file)
            # Read all pages for a comprehensive analysis
            for page in reader.pages:
                text += (page.extract_text() or "") + "\n"
    except Exception as e:
        print(f"Error extracting PDF: {str(e)}")
    return text

def extract_text_from_docx(docx_path):
    try:
        doc = docx.Document(docx_path)
        full_text = []
        for para in doc.paragraphs:
            full_text.append(para.text)
        return '\n'.join(full_text)
    except Exception as e:
        print(f"Error extracting DOCX: {str(e)}")
        return ""

def clean_text(text):
    # Keep alphanumeric and basic punctuation
    text = re.sub(r'[^\w\s\.,;:\-\(\)]', ' ', text)
    # Collapse multiple spaces/tabs to single space (but NOT newlines)
    text = re.sub(r'[ \t]+', ' ', text)
    # Collapse multiple newlines to single newline
    text = re.sub(r'\n+', '\n', text)
    return text.strip()

def identify_topics(text):
    """Comprehensive topic extraction from full syllabus"""
    model = get_gemini()
    if not model:
        return ["Introduction", "Core Concepts", "Advanced Modules", "Conclusion"]

    # Use a larger context to ensure nothing is missed (Gemini 1.5 Flash can handle 1M+ tokens)
    full_text = text[:100000].strip()
    
    prompt = f"""
    Full Syllabus Text: {full_text}
    
    Task: Identify the Subject Name and extract a COMPREHENSIVE list of ALL specific technical topics, sub-topics, and learning modules mentioned in the syllabus above. 
    Do not skip anything. Ensure EVERY key concept a student needs to study is included.
    
    Format: Return ONLY a JSON object: {{"subject": "...", "topics": ["...", "...", ...]}}
    """
    
    try:
        response = model.generate_content(prompt)
        raw = response.text.strip()
        
        if '```json' in raw:
            raw = raw.split('```json')[1].split('```')[0].strip()
        elif '```' in raw:
            raw = raw.split('```')[1].split('```')[0].strip()
            
        start, end = raw.find('{'), raw.rfind('}') + 1
        if start != -1 and end != 0:
            data = json.loads(raw[start:end])
            topics = data.get('topics', [])
            subject = data.get('subject', 'Course').capitalize()
            print(f"[Info] Subject Identified: {subject}")
            
            cleaned = []
            for t in topics:
                t = str(t).strip()
                t = re.sub(r'^(?i)(UNIT|MODULE|CHAPTER|TOPIC|SECTION|WEEK|ROMAN)\s*[\d\.\-\:]*', '', t).strip()
                if subjects := re.findall(re.escape(subject), t, flags=re.IGNORECASE):
                    t = t.replace(subjects[0], '').strip()
                t = re.sub(r'^[^a-zA-Z0-9]+', '', t).strip()
                if t and len(t) > 3:
                    cleaned.append(t.capitalize())
            
            # Increased limit to 60 for comprehensive coverage
            return list(dict.fromkeys(cleaned))[:60]
    except Exception as e:
        print(f"[Warning] Comprehensive extraction error: {str(e)}")
            
    # Regex Fallback
    lines = text.split('\n')
    topics = []
    for line in lines:
        line = line.strip()
        if 5 < len(line) < 80 and line[0].isupper():
            topics.append(line.capitalize())
    return list(dict.fromkeys(topics))[:30]
            
    # Fallback remains same for reliability
    print("[Info] Using Regex Fallback...")
    lines = text.split('\n')
    topics = []
    seen = set()
    for line in lines:
        line = line.strip()
        if not line or len(line) < 5: continue
        if (re.match(r'^(UNIT|MODULE|CHAPTER|TOPIC|SECTION)\s', line, re.IGNORECASE) or 
            re.match(r'^[\d\.\-\*\•]+\s+[A-Z]', line) or 
            (line[0].isupper() and len(line) < 80)):
            t = re.sub(r'^[\d\.\-\*\•\s]+', '', line).strip()
            cleaned = t.capitalize()
            if cleaned and cleaned not in seen:
                topics.append(cleaned)
                seen.add(cleaned)
    return topics[:20]

# ==========================================
# ⚙️ PROCESSOR (Self-contained)
# ==========================================

def analyze_dependencies(topics):
    """
    Builds a dependency graph. 
    1. Implicitly assumes sequential topics in the text are related.
    2. Uses Jaccard Similarity to find keywords overlaps.
    """
    graph = {topic: [] for topic in topics}
    tokens = [set(re.findall(r'\w+', t.lower())) for t in topics]
    
    # Keyword-based dependencies
    for i in range(len(topics)):
        for j in range(i + 1, len(topics)):
            if not tokens[i] or not tokens[j]: continue
            # If topics share significant words, assume dependency
            intersection = tokens[i].intersection(tokens[j])
            if len(intersection) >= 1:
                similarity = len(intersection) / len(tokens[i].union(tokens[j]))
                if similarity > 0.15:
                    graph[topics[i]].append(topics[j])
                    
    # Sequential context dependency (Topic N is often a prerequisite for N+1)
    for i in range(len(topics) - 1):
        if topics[i+1] not in graph[topics[i]]:
            graph[topics[i]].append(topics[i+1])
            
    return graph

def get_study_order(graph):
    in_degree = {node: 0 for node in graph}
    for node in graph:
        for neighbor in graph[node]:
            if neighbor in in_degree: in_degree[neighbor] += 1
    
    queue = [node for node in graph if in_degree[node] == 0]
    result = []
    while queue:
        node = queue.pop(0)
        result.append(node)
        for neighbor in graph.get(node, []):
            if neighbor in in_degree:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0: queue.append(neighbor)
    
    if len(result) < len(graph):
        for node in graph:
            if node not in result: result.append(node)
    return result

# Teacher's Insights & Resources Mapping
MENTOR_TIPS = {
    "introduction": "Don't just memorize definitions. Try to understand the 'Why' behind this field.",
    "basic": "Strong foundations make complex topics easier. Spend extra time here if you're a beginner.",
    "neural": "Think of this as biological inspiration. Visualize the layers and connections.",
    "search": "Search algorithms are the heart of problem solving. Draw the search trees to visualize state space.",
    "heuristic": "Heuristics are 'rules of thumb'. Think about how they estimate cost to goals.",
    "logic": "Follow the flow step-by-step. Logical inference is about derivation from facts.",
    "algorithm": "Practice with small examples first. Complexity matters more than syntax.",
    "math": "Focus on the logic, not just the formulas. Use online calculators to verify.",
    "probabilistic": "Probability handles uncertainty. Focus on Bayes' rule and conditional independence.",
    "inference": "This is about drawing conclusions from data. It's the 'reasoning' part of AI.",
    "hard": "Break this into 3 smaller chunks. Don't try to finish it in one sitting.",
    "application": "Think about where you see this in your daily life like Google Maps or Siri."
}

def get_mentor_advice(topic):
    t_lower = topic.lower()
    for key, tip in MENTOR_TIPS.items():
        if key in t_lower: return tip
    return "Focus on understanding the core concepts through real-world examples and practice."

def get_resource_links(topic):
    query = topic.replace(' ', '+')
    return [
        {"name": "YouTube Tutorial", "url": f"https://www.youtube.com/results?search_query={query}+tutorial"},
        {"name": "GeeksforGeeks", "url": f"https://www.google.com/search?q={query}+geeksforgeeks"},
        {"name": "Lecture Notes", "url": f"https://www.google.com/search?q={query}+lecture+notes+pdf"},
        {"name": "Interview Prep", "url": f"https://www.google.com/search?q={query}+interview+questions"},
        {"name": "Wikipedia", "url": f"https://en.wikipedia.org/wiki/{query}"}
    ]

def classify_topics_fully(ordered_topics):
    easy_keywords = ['introduction', 'basics', 'overview', 'concept', 'history', 'units', 'defintion', 'scope', 'applications']
    hard_keywords = ['advanced', 'neural', 'optimization', 'complex', 'inference', 'backpropagation', 'bayesian', 'deep', 'logic', 'calculus', 'integration', 'heuristics', 'probabilistic', 'adversarial', 'learning']
    
    topic_details = {}
    for topic in ordered_topics:
        score = 2  # Default Medium
        t_lower = topic.lower()
        if any(kw in t_lower for kw in easy_keywords): score = 1
        if any(kw in t_lower for kw in hard_keywords): score = 3
        
        topic_details[topic] = {
            "difficulty": score, 
            "advice": get_mentor_advice(topic),
            "resources": get_resource_links(topic)
        }
    return topic_details

def generate_schedule(ordered_topics, topic_details, weeks, hours, level):
    if level == "Beginner":
        weights = {1: 2.5, 2: 3, 3: 4}
    elif level == "Advanced":
        weights = {1: 0.5, 2: 1.5, 3: 3}
    else:  # Intermediate
        weights = {1: 1, 2: 2, 3: 3}
    
    topic_weights = [(t, weights.get(topic_details[t]["difficulty"], 2)) for t in ordered_topics]
    total_weight = sum(w for _, w in topic_weights) or 1
    weight_per_week = total_weight / weeks
    
    schedule = []
    curr_topics, curr_weight, w_num = [], 0, 1
    for topic, weight in topic_weights:
        curr_topics.append(topic)
        curr_weight += weight
        if curr_weight >= weight_per_week and w_num < weeks:
            schedule.append({"week": w_num, "topics": curr_topics})
            curr_topics, curr_weight, w_num = [], 0, w_num + 1
    
    if curr_topics:
        if w_num > weeks:
            schedule[-1]["topics"].extend(curr_topics)
        else:
            schedule.append({"week": w_num, "topics": curr_topics})
    return schedule

def chat_with_mentor(topic, message):
    model = get_gemini()
    if model:
        try:
            prompt = f"""
            You are a friendly and expert academic mentor. 
            The student is studying "{topic}" and has a doubt.
            
            Student Question: "{message}"
            
            Provide a helpful, encouraging, and technically accurate response in 2-3 sentences.
            If the question is unrelated to the topic, gently guide them back to studying.
            """
            return model.generate_content(prompt).text.strip()
        except Exception as e:
            print(f"Chat error: {str(e)}")
    return f"Focus on understanding the core concepts of {topic} through practice. Try checking the resources provided!"

# ==========================================
# 🌐 ROUTES
# ==========================================

@app.route('/', methods=['GET'])
def root():
    return jsonify({
        "status": "online",
        "message": "StudyFlow AI Backend is running! Please access the frontend web interface at http://localhost:5173"
    })

@app.route('/api/health', methods=['GET'])
def health():
    return jsonify({"status": "healthy", "message": "API is running!", "timestamp": "2026-02-17"})

@app.route('/api/chat', methods=['POST'])
def chat():
    data = request.json or {}
    return jsonify({"response": chat_with_mentor(data.get('topic', 'General'), data.get('message', ''))})

@app.route('/api/quiz', methods=['POST'])
def get_quiz():
    data = request.json or {}
    topic = data.get('topic', 'General')
    model = get_gemini()
    if not model:
        return jsonify({"error": "AI not available"}), 500
    
    prompt = f"""
    Generate 3 challenging multiple-choice questions for the topic: "{topic}".
    Return ONLY a JSON array of objects with this structure:
    [
      {{
        "question": "text",
        "options": ["A", "B", "C", "D"],
        "answer": 0, // index of correct option
        "explanation": "why"
      }}
    ]
    """
    
    raw = None
    if model:
        try:
            response = model.generate_content(prompt)
            raw = response.text.strip()
        except Exception as e:
            print(f"Quiz generation error: {str(e)}")

    try:
        if not raw: raise Exception("No AI response")
        start, end = raw.find('['), raw.rfind(']') + 1
        quiz = json.loads(raw[start:end])
        return jsonify(quiz)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/summary', methods=['POST'])
def get_summary():
    data = request.json or {}
    topic = data.get('topic', 'General')
    model = get_gemini()
    if not model:
        return jsonify({"error": "AI not available"}), 500
    
    prompt = f"""
    Provide a concise 'Cheat Sheet' summary for the topic: "{topic}".
    Include:
    1. Core Concept (2 sentences)
    2. 3-5 Key Bullet Points
    3. A 'Pro Tip' for exams.
    Use markdown formatting.
    """
    
    summary = None
    if model:
        try:
            response = model.generate_content(prompt)
            summary = response.text.strip()
        except Exception as e:
            print(f"Summary generation error: {str(e)}")
        # Note: Local AI might return JSON, if so we just want the text
        if summary and summary.startswith('{'):
            try:
                data = json.loads(summary)
                summary = data.get('response', summary)
            except: pass

    if summary:
        return jsonify({"summary": summary})
    return jsonify({"error": "AI not available"}), 500

@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": "Path not found", "path": request.path}), 404

# Handle File Uploads (Vercel requires /tmp for writability)
if os.environ.get('VERCEL'):
    UPLOAD_FOLDER = '/tmp'
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')

if not os.path.exists(UPLOAD_FOLDER): 
    try:
        os.makedirs(UPLOAD_FOLDER)
    except:
        pass # Folders like /tmp might already exist or have restricted permissions

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

@app.route('/api/analyze', methods=['POST'])
def analyze_syllabus():
    import time
    import hashlib
    start_time = time.time()
    try:
        if 'file' not in request.files: 
            return jsonify({"error": "No file"}), 400
        file = request.files['file']
        
        # Calculate hash for caching
        file_content = file.read()
        file.seek(0) # Reset pointer
        file_hash = hashlib.md5(file_content).hexdigest()
        
        # Return cached result if exists
        if file_hash in ANALYSIS_CACHE:
            print(f"[Info] Cache Hit! Returning pre-analyzed result.")
            return jsonify(ANALYSIS_CACHE[file_hash])

        filename = secure_filename(file.filename)
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        
        t1 = time.time()
        print(f"[Info] Extraction started...")
        if filename.endswith('.pdf'):
            raw_text = extract_text_from_pdf(filepath)
        elif filename.endswith('.docx'):
            raw_text = extract_text_from_docx(filepath)
        else:
            raw_text = open(filepath, 'r', errors='ignore').read()
        
        t2 = time.time()
        print(f"[Info] Extraction took: {t2-t1:.2f}s")
        
        cleaned_text = clean_text(raw_text)
        
        print("[Info] Topic identification started...")
        topics = identify_topics(cleaned_text)
        if not topics:
            topics = ["Introduction", "Core Concepts", "Advanced Modules", "Conclusion"]
            
        t3 = time.time()
        print(f"[Info] Topic ID took: {t3-t2:.2f}s")
            
        G = analyze_dependencies(topics)
        ordered_topics = get_study_order(G)
        topic_details = classify_topics_fully(ordered_topics)
        
        schedule = generate_schedule(ordered_topics, topic_details, 
                                     int(request.form.get('weeks', 4)), 
                                     int(request.form.get('hours', 10)), 
                                     request.form.get('level', 'Beginner'))
        
        nodes = [{"id": n, "group": topic_details[n]["difficulty"]} for n in G]
        links = [{"source": u, "target": v} for u in G for v in G[u]]
        
        total_time = time.time() - start_time
        print(f"[Success] Total analysis time: {total_time:.2f}s")
        
        result = {
            "topics": ordered_topics,
            "topic_details": topic_details,
            "schedule": schedule,
            "graph": {"nodes": nodes, "links": links},
            "mentor_summary": f"I've analyzed your content and created a {len(schedule)}-week strategic roadmap!"
        }
        
        # Cache the result
        ANALYSIS_CACHE[file_hash] = result
        return jsonify(result)
    except Exception as e:
        import traceback
        print(f"[Critical Error]: {str(e)}")
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    app.run(debug=True, port=5000)
