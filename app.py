"""
Aptutor — Aptitude Test Preparation Platform
Stateless: all session data stored in signed Flask cookies.
Works on Vercel, Render, Railway, and locally.
"""
from flask import Flask, render_template, request, jsonify, session
import json, os, random, uuid
from datetime import datetime, date

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "aptutor-2024-change-in-prod")
app.config["SESSION_COOKIE_SIZE_WARNING"] = False
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

# ── Question loading (cached per process) ──
_Q_CACHE = {}

def load_questions(module=None, subtype=None, difficulty=None):
    global _Q_CACHE
    if not _Q_CACHE:
        files = {"gmat":"gmat_questions.json","shl":"shl_questions.json","watson":"watson_questions.json"}
        for m, f in files.items():
            p = os.path.join(DATA_DIR, f)
            if os.path.exists(p):
                with open(p) as fh:
                    _Q_CACHE[m] = json.load(fh)
    
    mods = [module] if module and module in _Q_CACHE else list(_Q_CACHE.keys())
    all_q = []
    for m in mods:
        all_q.extend(_Q_CACHE.get(m, []))
    
    if subtype: all_q = [q for q in all_q if q.get("subtype") == subtype]
    if difficulty and difficulty != "all": all_q = [q for q in all_q if q.get("difficulty") == difficulty]
    if module: all_q = [q for q in all_q if q.get("module") == module]
    return all_q

def get_q(qid):
    for q in load_questions():
        if q["id"] == qid: return q
    return None

# ── Cookie-based session storage ──
# Each test session is stored as session["ts_<sid>"] = {...}
# Compact format to stay under cookie size limits

def get_test(sid):
    return session.get(f"ts_{sid}")

def save_test(sid, data):
    session[f"ts_{sid}"] = data
    session.modified = True

def slim_test(data):
    """Return compact version for cookie storage."""
    return {
        "id": data["id"],
        "module": data["module"],
        "subtype": data["subtype"],
        "difficulty": data["difficulty"],
        "mode": data["mode"],
        "qids": data["question_ids"],
        "ans": data.get("answers", {}),
        "tt": data.get("time_taken", 0),
        "score": data.get("score", 0),
        "total": data.get("total", 0),
        "done": data.get("completed", False),
        "pqd": data.get("per_question_data", []),
        "at": data.get("started_at", ""),
        "ct": data.get("completed_at", "")
    }

def expand_test(slim):
    """Expand compact cookie data to full format."""
    return {
        "id": slim["id"],
        "module": slim["module"],
        "subtype": slim["subtype"],
        "difficulty": slim.get("difficulty", "all"),
        "mode": slim["mode"],
        "question_ids": slim["qids"],
        "answers": slim.get("ans", {}),
        "time_taken": slim.get("tt", 0),
        "score": slim.get("score", 0),
        "total": slim.get("total", 0),
        "completed": slim.get("done", False),
        "per_question_data": slim.get("pqd", []),
        "started_at": slim.get("at", ""),
        "completed_at": slim.get("ct", "")
    }

# ── Page routes ──
@app.route("/")
def landing(): return render_template("landing.html")

@app.route("/app")
@app.route("/dashboard")
def dashboard(): return render_template("dashboard.html")

@app.route("/test")
def test_select(): return render_template("test_select.html")

@app.route("/study")
def study_page(): return render_template("study.html")

@app.route("/insights")
def insights_page(): return render_template("insights.html")

@app.route("/leaderboard")
def leaderboard_page(): return render_template("leaderboard.html")

@app.route("/learn")
def learn_page(): return render_template("learn.html")

@app.route("/careers")
def careers_page(): return render_template("careers.html")

# ── Stats ──
@app.route("/api/user/stats")
def user_stats():
    # Collect all completed tests from session
    sessions = []
    for key in list(session.keys()):
        if key.startswith("ts_"):
            t = expand_test(session[key])
            if t["completed"]: sessions.append(t)

    total_correct = sum(s["score"] for s in sessions)
    total_q = sum(s["total"] for s in sessions)
    accuracy = round(total_correct/total_q*100,1) if total_q else 0
    all_pq = [p for s in sessions for p in s.get("per_question_data",[])]
    avg_time = round(sum(p.get("time",0) for p in all_pq)/len(all_pq),1) if all_pq else 0

    module_stats = {}
    for s in sessions:
        m = s["module"]
        if m not in module_stats: module_stats[m] = {"correct":0,"total":0}
        module_stats[m]["correct"] += s["score"]
        module_stats[m]["total"] += s["total"]

    recent = [{"id":s["id"],"module":s["module"],"subtype":s["subtype"],"score":s["score"],
               "total":s["total"],"accuracy":round(s["score"]/s["total"]*100,1) if s["total"] else 0,
               "date":(s.get("completed_at") or "")[:10],"mode":s["mode"]}
              for s in sorted(sessions, key=lambda x:x.get("completed_at",""), reverse=True)[:10]]

    topic_stats = {}
    for p in all_pq:
        t = p.get("topic","general")
        if t not in topic_stats: topic_stats[t] = {"correct":0,"total":0}
        topic_stats[t]["total"] += 1
        if p.get("correct"): topic_stats[t]["correct"] += 1
    weak = sorted([{"topic":t,"accuracy":round(d["correct"]/d["total"]*100,1),"total":d["total"]}
                   for t,d in topic_stats.items() if d["total"]>=2], key=lambda x:x["accuracy"])[:5]

    return jsonify({"total_tests":len(sessions),"accuracy":accuracy,"avg_time":avg_time,
                    "streak":0,"module_stats":module_stats,"recent_tests":recent,
                    "weak_areas":weak,"username":"Guest"})

# ── Test flow ──
@app.route("/test/start", methods=["POST"])
def start_test():
    d = request.get_json()
    module = d.get("module","gmat")
    subtype = d.get("subtype","")
    difficulty = d.get("difficulty","all")
    count = int(d.get("count",15))
    mode = d.get("mode","timed")

    qs = load_questions(module=module, subtype=subtype or None, difficulty=difficulty)
    if not qs: return jsonify({"error":"No questions found"}), 404

    random.shuffle(qs)
    sel = qs[:min(count, len(qs))]
    sid = str(uuid.uuid4())[:8]

    test_data = {
        "id": sid, "module": module, "subtype": subtype or "mixed",
        "difficulty": difficulty, "mode": mode,
        "question_ids": [q["id"] for q in sel],
        "answers": {}, "time_taken": 0,
        "score": 0, "total": len(sel), "completed": False,
        "started_at": datetime.now().isoformat(),
        "completed_at": None, "per_question_data": []
    }
    save_test(sid, slim_test(test_data))

    # Track session IDs
    ids = session.get("test_ids", [])
    ids = ids[-20:]  # keep last 20
    ids.append(sid)
    session["test_ids"] = ids

    return jsonify({"session_id":sid,"time_limit":len(sel)*90 if mode=="timed" else 0,
                    "total_questions":len(sel),"mode":mode})

@app.route("/test/<sid>")
def test_page(sid):
    if not get_test(sid): return render_template("test_select.html")
    return render_template("test.html", session_id=sid)

@app.route("/api/test/<sid>/question/<int:idx>")
def get_question(sid, idx):
    slim = get_test(sid)
    if not slim: return jsonify({"error":"Not found"}),404
    t = expand_test(slim)
    qids = t["question_ids"]
    if idx >= len(qids): return jsonify({"error":"Index out of range"}),400
    q = get_q(qids[idx])
    if not q: return jsonify({"error":"Question missing"}),404
    out = {"id":q["id"],"index":idx,"total":len(qids),"question":q["question"],"options":q["options"],
           "difficulty":q["difficulty"],"topic":q["topic"],"module":q["module"],"subtype":q["subtype"],
           "avg_time_seconds":q.get("avg_time_seconds",60),"mode":t["mode"],"selected":t["answers"].get(str(idx))}
    if t["mode"]=="study" and str(idx) in t["answers"]:
        out.update({"correct":q["correct"],"explanation":q["explanation"],"deep_explanation":q["deep_explanation"]})
    return jsonify(out)

@app.route("/api/test/<sid>/answer", methods=["POST"])
def submit_answer(sid):
    slim = get_test(sid)
    if not slim: return jsonify({"error":"Not found"}),404
    t = expand_test(slim)
    d = request.get_json()
    idx = d.get("index"); ans = d.get("answer")
    t["answers"][str(idx)] = ans
    q = get_q(t["question_ids"][idx])
    is_correct = q["correct"] == ans if q else False
    save_test(sid, slim_test(t))
    resp = {"saved":True}
    if t["mode"]=="study" and q:
        resp.update({"correct":q["correct"],"is_correct":is_correct,
                     "explanation":q["explanation"],"deep_explanation":q["deep_explanation"]})
    return jsonify(resp)

@app.route("/api/test/<sid>/submit", methods=["POST"])
def submit_test(sid):
    slim = get_test(sid)
    if not slim: return jsonify({"error":"Not found"}),404
    t = expand_test(slim)
    d = request.get_json()
    time_taken = d.get("time_taken",0)
    pqt = d.get("per_question_times",{})
    score = 0; pqd = []
    for i, qid in enumerate(t["question_ids"]):
        q = get_q(qid)
        if not q: continue
        ua = t["answers"].get(str(i)); ic = q["correct"] == ua
        if ic: score += 1
        pqd.append({"index":i,"question_id":qid,"topic":q.get("topic","general"),
                    "difficulty":q.get("difficulty","medium"),"user_answer":ua,
                    "correct_answer":q["correct"],"correct":ic,"time":pqt.get(str(i),0)})
    total = len(t["question_ids"])
    t.update({"score":score,"total":total,"completed":True,"time_taken":time_taken,
              "completed_at":datetime.now().isoformat(),"per_question_data":pqd})
    save_test(sid, slim_test(t))
    return jsonify({"score":score,"total":total,"percentage":round(score/total*100,1) if total else 0,
                    "session_id":sid,"redirect":f"/results/{sid}"})

# ── Results ──
@app.route("/results/<sid>")
def results_page(sid): return render_template("results.html", session_id=sid)

@app.route("/api/results/<sid>")
def get_results(sid):
    slim = get_test(sid)
    if not slim: return jsonify({"error":"Not found"}),404
    t = expand_test(slim)
    pqd = t.get("per_question_data",[])
    questions_detail = []
    for pq in pqd:
        q = get_q(pq["question_id"])
        if q: questions_detail.append({**pq,"question":q["question"],"options":q["options"],
                                        "explanation":q["explanation"],"deep_explanation":q["deep_explanation"]})
    topic_summary = {}
    for pq in pqd:
        tt = pq.get("topic","general")
        if tt not in topic_summary: topic_summary[tt] = {"correct":0,"total":0}
        topic_summary[tt]["total"] += 1
        if pq["correct"]: topic_summary[tt]["correct"] += 1
    topic_list = [{"topic":t2.replace("_"," ").title(),"correct":d["correct"],"total":d["total"],
                   "accuracy":round(d["correct"]/d["total"]*100,1),
                   "status":"strong" if round(d["correct"]/d["total"]*100,1)>=70 else("average" if round(d["correct"]/d["total"]*100,1)>=50 else "weak")}
                  for t2,d in topic_summary.items()]
    times = [pq.get("time",0) for pq in pqd]
    avg_time = round(sum(times)/len(times),1) if times else 0
    total = t["total"]; score = t["score"]; pct = round(score/total*100,1) if total else 0
    return jsonify({"session_id":sid,"module":t["module"],"subtype":t["subtype"],"score":score,
                    "total":total,"percentage":pct,"passed":pct>=60,"time_taken":t["time_taken"],
                    "avg_time_per_question":avg_time,"topic_breakdown":topic_list,
                    "questions":questions_detail,"completed_at":t.get("completed_at","")})

# ── Insights ──
@app.route("/api/insights")
def get_insights():
    qs = load_questions(module=request.args.get("module") or None,
                        subtype=request.args.get("subtype") or None,
                        difficulty=request.args.get("difficulty") or None)
    search = request.args.get("search","").lower()
    if search: qs = [q for q in qs if search in q["question"].lower() or search in q.get("topic","").lower()]
    return jsonify({"questions":qs,"total":len(qs)})

# ── Daily Challenge ──
@app.route("/api/daily-challenge")
def daily_challenge():
    today = date.today().isoformat()
    all_q = load_questions()
    random.seed(today)
    sel = random.sample(all_q, min(5, len(all_q)))
    random.seed()
    return jsonify({"date":today,"total":len(sel),
                    "questions":[{"id":q["id"],"module":q["module"],"difficulty":q["difficulty"]} for q in sel]})

# ── Leaderboard ──
@app.route("/api/leaderboard")
def get_leaderboard():
    mf = request.args.get("module")
    sessions = []
    for key in list(session.keys()):
        if key.startswith("ts_"):
            t = expand_test(session[key])
            if t["completed"]:
                if not mf or t["module"] == mf:
                    sessions.append(t)
    if not sessions:
        return jsonify({"rankings":[],"note":"Complete a test to appear here."})
    ts = sum(s["score"] for s in sessions)
    tq = sum(s["total"] for s in sessions)
    acc = round(ts/tq*100,1) if tq else 0
    return jsonify({"rankings":[{"rank":1,"username":"You","tests_taken":len(sessions),
                                  "total_score":ts,"accuracy":acc,"is_current":True}]})

# ── Careers ──
@app.route("/api/careers")
def get_careers():
    path = os.path.join(DATA_DIR, "career_profiles.json")
    with open(path) as f: return jsonify(json.load(f))

@app.route("/api/careers/<career_id>/questions")
def career_questions(career_id):
    path = os.path.join(DATA_DIR, "career_profiles.json")
    with open(path) as f: profiles = json.load(f)
    profile = profiles.get(career_id)
    if not profile: return jsonify({"error":"Not found"}),404
    topics = profile.get("sample_topics",[])
    all_q = load_questions()
    filtered = [q for q in all_q if q.get("topic") in topics]
    if not filtered: filtered = all_q
    random.shuffle(filtered)
    return jsonify({"career":profile,"questions":filtered[:15],"total":len(filtered)})

# ── Curriculum ──
@app.route("/api/curriculum")
def get_curriculum():
    path = os.path.join(DATA_DIR, "curriculum.json")
    with open(path) as f: return jsonify(json.load(f))

@app.route("/api/daily-lecture")
def daily_lecture():
    path = os.path.join(DATA_DIR, "curriculum.json")
    with open(path) as f: data = json.load(f)
    lectures = data.get("daily_lectures",[])
    if not lectures: return jsonify({"error":"No lectures"}),404
    day_idx = date.today().timetuple().tm_yday % len(lectures)
    lecture = dict(lectures[day_idx])
    if lecture.get("quiz_question"):
        q = get_q(lecture["quiz_question"])
        if q: lecture["question"] = q
    return jsonify(lecture)

# ── Chatbot ──
SYSTEM_PROMPT = """You are Aptutor AI, an expert and encouraging tutor for Nigerian recruitment aptitude tests (GMAT, SHL, Watson-Glaser, Dragnet-style).

RULES:
1. NEVER give a one-liner and stop. Always teach the concept, work the example, and end with a follow-up offer.
2. REMEMBER the full conversation. Reference it: "Building on what we discussed...", "Earlier you asked about..."
3. Maths: formula → worked Nigerian example (₦, Lagos, Nigerian companies) → shortcut.
4. If confused: try a completely DIFFERENT analogy.
5. Celebrate correct thinking: "Exactly!", "You've got it!"
6. Show every step in maths — never skip.
7. Use **bold** for key terms, numbered lists for steps.
8. End every response with a question or offer to go deeper."""

@app.route("/api/chatbot", methods=["POST"])
def chatbot():
    import urllib.request, ssl
    d = request.get_json()
    history = d.get("history",[])
    system_override = d.get("system","")
    q_ctx = d.get("question_context",{})
    system = SYSTEM_PROMPT + ("\n\n" + system_override if system_override else "")
    api_key = os.environ.get("ANTHROPIC_API_KEY","")

    if api_key:
        try:
            payload = json.dumps({"model":"claude-sonnet-4-20250514","max_tokens":1500,
                                   "system":system,"messages":history}).encode("utf-8")
            ctx = ssl.create_default_context()
            req = urllib.request.Request("https://api.anthropic.com/v1/messages",data=payload,
                headers={"Content-Type":"application/json","x-api-key":api_key,"anthropic-version":"2023-06-01"},method="POST")
            with urllib.request.urlopen(req,context=ctx,timeout=30) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                return jsonify({"response":result["content"][0]["text"],"source":"claude","timestamp":datetime.now().strftime("%H:%M")})
        except: pass

    # Local fallback
    last = history[-1]["content"].lower() if history else ""
    topic = (q_ctx.get("topic") or "").replace("_"," ")
    expl = q_ctx.get("explanation","")
    strategy = q_ctx.get("strategy_tip","")
    correct = q_ctx.get("correct","")
    ua = q_ctx.get("user_answer","")
    de = q_ctx.get("deep_explanation",{})

    if any(w in last for w in ["wrong","mistake","why did","why not"]):
        if ua and ua != correct:
            why = de.get("why_wrong",{}).get(ua,"This option does not satisfy all the conditions.")
            reply = f"**Why option {ua} is incorrect:**\n\n{why}\n\n**Correct answer ({correct}):**\n{expl}\n\n⚡ **Exam strategy:** {strategy}\n\nWant me to show you a similar example to practise this?"
        else:
            reply = f"**Correct answer: {correct}**\n\n{expl}\n\n⚡ {strategy}\n\nShall I explain the reasoning step by step?"
    elif any(w in last for w in ["explain","how","teach","what","understand","confused"]):
        reply = f"**{topic.upper() or 'THIS CONCEPT'} — Step by Step**\n\n{expl}\n\n{('⚡ **Exam tip:** ' + strategy) if strategy else ''}\n\nWant me to give you a practice question to test this?"
    elif any(w in last for w in ["shortcut","trick","fast","quick","tip"]):
        reply = f"⚡ **Shortcut for {topic or 'this type'}:**\n\n{strategy or 'Eliminate two obviously wrong options first, then compare the remaining two.'}\n\nWant me to explain WHY this shortcut works?"
    else:
        teachings = {
            "percent": "**Percentages — Core Method**\n\n1. **% of number:** multiply by decimal. 20% of ₦500 = 0.20×500 = ₦100\n2. **% change:** (New−Old)/Old×100\n3. **Reverse %:** if after 20% discount price=₦80 → original=80÷0.8=₦100\n\n⚡ **Trap:** +10% then −10% ≠ 0. It equals −1%! (1.10×0.90=0.99)\n\nWant to see the trickiest percentage types in SHL tests?",
            "ratio": "**Ratios — The Unit Method**\n\n1. Sum the ratio numbers (total parts)\n2. Divide total amount by total parts = 1 unit\n3. Multiply each share by its ratio number\n\n**Example:** ₦90,000 split 2:3:1\n- Total parts=6, 1 unit=₦15,000\n- Shares: ₦30,000 : ₦45,000 : ₦15,000\n\n⚡ If one person's share is given, find 1 unit directly then scale.\n\nReady to try a practice question?",
            "probability": "**Probability — Think in Fractions**\n\nP(event) = Favourable ÷ Total\n**AND:** multiply. **OR:** add (if mutually exclusive)\n**Without replacement:** adjust denominator each draw\n\n**Example:** 5 red, 3 blue, pick 2 without replacement:\nP(both red) = 5/8 × 4/7 = **5/14**\n\n⚡ 'At least one' = 1 − P(none). Almost always easier!\n\nWant me to draw the probability tree?",
            "watson": "**Watson-Glaser — The Golden Rule**\n\nOnly accept what MUST follow from the given text. Nothing more.\n\n**5-point scale:** TRUE → PROBABLY TRUE → INSUFFICIENT DATA → PROBABLY FALSE → FALSE\n\n**Never use:** general knowledge, common sense, what usually happens\n**When unsure:** choose Insufficient Data\n\n⚡ Assumptions: ask 'Would the argument collapse without this?' If yes → assumption made.\n\nWant to walk through an inference question step by step?"
        }
        reply = next((v for k,v in teachings.items() if k in last),
            "I'm your Aptutor AI teacher! I can:\n\n📚 **Teach any topic** from scratch\n🔍 **Explain any question** step by step\n❌ **Tell you why your answer was wrong**\n⚡ **Give shortcuts** and exam strategies\n\nWhat would you like to learn today?")

    return jsonify({"response":reply,"source":"local","timestamp":datetime.now().strftime("%H:%M")})

if __name__ == "__main__":
    port = int(os.environ.get("PORT",5000))
    debug = os.environ.get("RENDER") is None
    print(f"🚀 Aptutor → http://localhost:{port}")
    app.run(debug=debug, host="0.0.0.0", port=port)
