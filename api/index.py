"""
Aptutor — Vercel Serverless Entry Point
All test session state stored in signed client-side cookies (Flask session).
No server-side memory needed — works perfectly on Vercel.
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask import Flask, render_template, request, jsonify, session
import json, random, urllib.request, ssl
from datetime import datetime, date

# ── App setup ──
app = Flask(
    __name__,
    template_folder=os.path.join(os.path.dirname(os.path.dirname(__file__)), 'templates'),
    static_folder=os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static'),
)
app.secret_key = os.environ.get("SECRET_KEY", "aptutor-vercel-2024-change-me")
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = True
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")

# ── Question loading (stateless — reads JSON files) ──
_Q_CACHE = {}

def load_questions(module=None, subtype=None, difficulty=None):
    files = {"gmat": "gmat_questions.json", "shl": "shl_questions.json", "watson": "watson_questions.json"}
    mods = [module] if module and module in files else list(files.keys())
    all_q = []
    for m in mods:
        if m not in _Q_CACHE:
            p = os.path.join(DATA_DIR, files[m])
            with open(p) as f:
                _Q_CACHE[m] = json.load(f)
        all_q.extend(_Q_CACHE[m])
    if subtype:
        all_q = [q for q in all_q if q.get("subtype") == subtype]
    if difficulty and difficulty != "all":
        all_q = [q for q in all_q if q.get("difficulty") == difficulty]
    if module:
        all_q = [q for q in all_q if q.get("module") == module]
    return all_q

def get_q(qid):
    for q in load_questions():
        if q["id"] == qid:
            return q
    return None

# ── Session helpers (all state lives in signed cookie) ──
def get_sessions():
    return session.get("sessions", {})

def save_sessions(sessions):
    # Keep only last 5 sessions to stay within cookie size limit (~4KB)
    if len(sessions) > 5:
        keys = sorted(sessions.keys(), key=lambda k: sessions[k].get("started_at",""))
        for k in keys[:-5]:
            del sessions[k]
    session["sessions"] = sessions
    session.modified = True

def new_sid():
    import time
    return int(time.time() * 1000) % 999999 + random.randint(1, 999)

# ══════════════════════════════════════════
# PAGE ROUTES
# ══════════════════════════════════════════

@app.route("/")
def landing():
    return render_template("landing.html")

@app.route("/app")
@app.route("/dashboard")
def dashboard():
    return render_template("dashboard.html")

@app.route("/test")
def test_select():
    return render_template("test_select.html")

@app.route("/study")
def study_page():
    return render_template("study.html")

@app.route("/insights")
def insights_page():
    return render_template("insights.html")

@app.route("/leaderboard")
def leaderboard_page():
    return render_template("leaderboard.html")

@app.route("/learn")
def learn_page():
    return render_template("learn.html")

@app.route("/careers")
def careers_page():
    return render_template("careers.html")

@app.route("/results/<int:sid>")
def results_page(sid):
    return render_template("results.html", session_id=sid)

@app.route("/test/<int:sid>")
def test_page(sid):
    sessions = get_sessions()
    if str(sid) not in sessions:
        return render_template("test_select.html")
    return render_template("test.html", session_id=sid)

# ══════════════════════════════════════════
# API ROUTES
# ══════════════════════════════════════════

@app.route("/api/user/stats")
def user_stats():
    sessions = get_sessions()
    completed = [s for s in sessions.values() if s.get("completed")]
    total_correct = sum(s.get("score", 0) for s in completed)
    total_q = sum(s.get("total", 0) for s in completed)
    accuracy = round(total_correct / total_q * 100, 1) if total_q else 0
    all_pq = [p for s in completed for p in s.get("per_question_data", [])]
    avg_time = round(sum(p.get("time", 0) for p in all_pq) / len(all_pq), 1) if all_pq else 0

    module_stats = {}
    for s in completed:
        m = s["module"]
        if m not in module_stats:
            module_stats[m] = {"correct": 0, "total": 0}
        module_stats[m]["correct"] += s.get("score", 0)
        module_stats[m]["total"] += s.get("total", 0)

    recent = sorted(completed, key=lambda x: x.get("completed_at", ""), reverse=True)[:10]
    recent = [{"id": s["id"], "module": s["module"], "subtype": s["subtype"],
               "score": s["score"], "total": s["total"],
               "accuracy": round(s["score"] / s["total"] * 100, 1) if s["total"] else 0,
               "date": (s.get("completed_at") or "")[:10], "mode": s["mode"]} for s in recent]

    topic_stats = {}
    for p in all_pq:
        t = p.get("topic", "general")
        if t not in topic_stats:
            topic_stats[t] = {"correct": 0, "total": 0}
        topic_stats[t]["total"] += 1
        if p.get("correct"):
            topic_stats[t]["correct"] += 1

    weak = [{"topic": t, "accuracy": round(d["correct"] / d["total"] * 100, 1), "total": d["total"]}
            for t, d in topic_stats.items() if d["total"] >= 2]
    weak.sort(key=lambda x: x["accuracy"])

    return jsonify({"total_tests": len(completed), "accuracy": accuracy, "avg_time": avg_time,
                    "streak": 0, "module_stats": module_stats, "recent_tests": recent,
                    "weak_areas": weak[:5], "username": "Guest"})


@app.route("/test/start", methods=["POST"])
def start_test():
    d = request.get_json()
    module = d.get("module", "gmat")
    subtype = d.get("subtype", "")
    difficulty = d.get("difficulty", "all")
    count = min(int(d.get("count", 15)), 30)
    mode = d.get("mode", "timed")

    qs = load_questions(module=module, subtype=subtype or None, difficulty=difficulty)
    if not qs:
        return jsonify({"error": "No questions found"}), 404

    random.shuffle(qs)
    sel = qs[:min(count, len(qs))]
    sid = new_sid()

    new_session = {
        "id": sid, "module": module, "subtype": subtype or "mixed",
        "difficulty": difficulty, "mode": mode,
        "question_ids": [q["id"] for q in sel],
        "answers": {}, "time_taken": 0, "score": 0, "total": len(sel),
        "completed": False, "started_at": datetime.now().isoformat(),
        "completed_at": None, "per_question_data": []
    }

    sessions = get_sessions()
    sessions[str(sid)] = new_session
    save_sessions(sessions)

    return jsonify({"session_id": sid,
                    "time_limit": len(sel) * 90 if mode == "timed" else 0,
                    "total_questions": len(sel), "mode": mode})


@app.route("/api/test/<int:sid>/question/<int:idx>")
def get_question(sid, idx):
    sessions = get_sessions()
    t = sessions.get(str(sid))
    if not t:
        return jsonify({"error": "Session not found"}), 404

    qids = t["question_ids"]
    if idx >= len(qids):
        return jsonify({"error": "Index out of range"}), 400

    q = get_q(qids[idx])
    if not q:
        return jsonify({"error": "Question missing"}), 404

    out = {"id": q["id"], "index": idx, "total": len(qids),
           "question": q["question"], "options": q["options"],
           "difficulty": q["difficulty"], "topic": q["topic"],
           "module": q["module"], "subtype": q["subtype"],
           "avg_time_seconds": q.get("avg_time_seconds", 60),
           "mode": t["mode"], "selected": t["answers"].get(str(idx))}

    if t["mode"] == "study" and str(idx) in t["answers"]:
        out.update({"correct": q["correct"], "explanation": q["explanation"],
                    "deep_explanation": q["deep_explanation"]})
    return jsonify(out)


@app.route("/api/test/<int:sid>/answer", methods=["POST"])
def submit_answer(sid):
    sessions = get_sessions()
    t = sessions.get(str(sid))
    if not t:
        return jsonify({"error": "Session not found"}), 404

    d = request.get_json()
    idx = d.get("index")
    ans = d.get("answer")
    t["answers"][str(idx)] = ans

    q = get_q(t["question_ids"][idx])
    is_correct = q["correct"] == ans if q else False

    sessions[str(sid)] = t
    save_sessions(sessions)

    resp = {"saved": True}
    if t["mode"] == "study" and q:
        resp.update({"correct": q["correct"], "is_correct": is_correct,
                     "explanation": q["explanation"], "deep_explanation": q["deep_explanation"]})
    return jsonify(resp)


@app.route("/api/test/<int:sid>/submit", methods=["POST"])
def submit_test(sid):
    sessions = get_sessions()
    t = sessions.get(str(sid))
    if not t:
        return jsonify({"error": "Session not found"}), 404

    d = request.get_json()
    time_taken = d.get("time_taken", 0)
    pqt = d.get("per_question_times", {})

    score = 0
    pqd = []
    for i, qid in enumerate(t["question_ids"]):
        q = get_q(qid)
        if not q:
            continue
        ua = t["answers"].get(str(i))
        ic = q["correct"] == ua
        if ic:
            score += 1
        pqd.append({"index": i, "question_id": qid, "topic": q.get("topic", "general"),
                    "difficulty": q.get("difficulty", "medium"), "user_answer": ua,
                    "correct_answer": q["correct"], "correct": ic, "time": pqt.get(str(i), 0)})

    total = len(t["question_ids"])
    t.update({"score": score, "total": total, "completed": True, "time_taken": time_taken,
              "completed_at": datetime.now().isoformat(), "per_question_data": pqd})

    sessions[str(sid)] = t
    save_sessions(sessions)

    return jsonify({"score": score, "total": total,
                    "percentage": round(score / total * 100, 1) if total else 0,
                    "session_id": sid, "redirect": f"/results/{sid}"})


@app.route("/api/results/<int:sid>")
def get_results(sid):
    sessions = get_sessions()
    t = sessions.get(str(sid))
    if not t:
        return jsonify({"error": "Not found"}), 404

    pqd = t.get("per_question_data", [])
    questions_detail = []
    for pq in pqd:
        q = get_q(pq["question_id"])
        if q:
            questions_detail.append({**pq, "question": q["question"], "options": q["options"],
                                      "explanation": q["explanation"], "deep_explanation": q["deep_explanation"]})

    topic_summary = {}
    for pq in pqd:
        tt = pq.get("topic", "general")
        if tt not in topic_summary:
            topic_summary[tt] = {"correct": 0, "total": 0}
        topic_summary[tt]["total"] += 1
        if pq["correct"]:
            topic_summary[tt]["correct"] += 1

    topic_list = [{"topic": t2.replace("_", " ").title(), "correct": d["correct"], "total": d["total"],
                   "accuracy": round(d["correct"] / d["total"] * 100, 1),
                   "status": "strong" if round(d["correct"] / d["total"] * 100, 1) >= 70
                   else ("average" if round(d["correct"] / d["total"] * 100, 1) >= 50 else "weak")}
                  for t2, d in topic_summary.items()]

    times = [pq.get("time", 0) for pq in pqd]
    avg_time = round(sum(times) / len(times), 1) if times else 0
    total = t["total"]
    score = t["score"]
    pct = round(score / total * 100, 1) if total else 0

    return jsonify({"session_id": sid, "module": t["module"], "subtype": t["subtype"],
                    "score": score, "total": total, "percentage": pct, "passed": pct >= 60,
                    "time_taken": t["time_taken"], "avg_time_per_question": avg_time,
                    "topic_breakdown": topic_list, "questions": questions_detail,
                    "completed_at": t.get("completed_at", "")})


@app.route("/api/insights")
def get_insights():
    qs = load_questions(
        module=request.args.get("module") or None,
        subtype=request.args.get("subtype") or None,
        difficulty=request.args.get("difficulty") or None
    )
    search = request.args.get("search", "").lower()
    if search:
        qs = [q for q in qs if search in q["question"].lower() or search in q.get("topic", "").lower()]
    return jsonify({"questions": qs, "total": len(qs)})


@app.route("/api/daily-challenge")
def daily_challenge():
    today = date.today().isoformat()
    all_q = load_questions()
    random.seed(today)
    sel = random.sample(all_q, min(5, len(all_q)))
    random.seed()
    return jsonify({"date": today, "total": len(sel),
                    "questions": [{"id": q["id"], "module": q["module"],
                                   "difficulty": q["difficulty"]} for q in sel]})


@app.route("/api/leaderboard")
def get_leaderboard():
    mf = request.args.get("module")
    sessions = get_sessions()
    completed = [s for s in sessions.values() if s.get("completed")]
    if mf:
        completed = [s for s in completed if s["module"] == mf]
    if not completed:
        return jsonify({"rankings": [], "beta_note": "Complete a test to appear here."})
    ts = sum(s["score"] for s in completed)
    tq = sum(s["total"] for s in completed)
    acc = round(ts / tq * 100, 1) if tq else 0
    return jsonify({"rankings": [{"rank": 1, "username": "You", "tests_taken": len(completed),
                                   "total_score": ts, "accuracy": acc, "is_current": True}],
                    "beta_note": "Multi-user leaderboard coming soon."})


@app.route("/api/careers")
def get_careers():
    path = os.path.join(DATA_DIR, "career_profiles.json")
    with open(path) as f:
        return jsonify(json.load(f))


@app.route("/api/careers/<career_id>/questions")
def career_questions(career_id):
    path = os.path.join(DATA_DIR, "career_profiles.json")
    with open(path) as f:
        profiles = json.load(f)
    profile = profiles.get(career_id)
    if not profile:
        return jsonify({"error": "Career not found"}), 404
    topics = profile.get("sample_topics", [])
    all_q = load_questions()
    filtered = [q for q in all_q if q.get("topic") in topics] or all_q
    random.shuffle(filtered)
    return jsonify({"career": profile, "questions": filtered[:15], "total": len(filtered)})


@app.route("/api/curriculum")
def get_curriculum():
    path = os.path.join(DATA_DIR, "curriculum.json")
    with open(path) as f:
        return jsonify(json.load(f))


@app.route("/api/daily-lecture")
def daily_lecture():
    path = os.path.join(DATA_DIR, "curriculum.json")
    with open(path) as f:
        data = json.load(f)
    lectures = data.get("daily_lectures", [])
    if not lectures:
        return jsonify({"error": "No lectures"}), 404
    day_idx = date.today().timetuple().tm_yday % len(lectures)
    lecture = lectures[day_idx]
    if lecture.get("quiz_question"):
        q = get_q(lecture["quiz_question"])
        if q:
            lecture = {**lecture, "question": q}
    return jsonify(lecture)


SYSTEM_PROMPT = """You are Aptutor AI, an expert and encouraging tutor for Nigerian recruitment aptitude tests (GMAT, SHL, Watson-Glaser, Dragnet-style).

RULES — follow every one:
1. NEVER give a one-liner and stop. Always teach the concept, work through the example, and end with a follow-up question or offer to go deeper.
2. REMEMBER the full conversation history. Reference it: "Building on what we discussed...", "Earlier you asked about..."
3. When explaining maths: formula → worked Nigerian example (₦, Lagos, Nigerian companies) → shortcut.
4. If student says "I don't understand", try a DIFFERENT analogy or approach.
5. Celebrate correct thinking: "Exactly!", "You've got it!", "That's the key insight!"
6. Show every step in maths — never skip.
7. Use **bold** for key terms, numbered lists for steps.
8. Be warm, direct, never condescending.
9. End every response with a question, offer to go deeper, or a practice problem."""


@app.route("/api/chatbot", methods=["POST"])
def chatbot():
    d = request.get_json()
    history = d.get("history", [])
    system_override = d.get("system", "")
    q_ctx = d.get("question_context", {})

    system = SYSTEM_PROMPT
    if system_override:
        system += "\n\n" + system_override

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")

    if api_key:
        try:
            payload = json.dumps({
                "model": "claude-sonnet-4-20250514",
                "max_tokens": 1500,
                "system": system,
                "messages": history
            }).encode("utf-8")

            ctx = ssl.create_default_context()
            req = urllib.request.Request(
                "https://api.anthropic.com/v1/messages",
                data=payload,
                headers={"Content-Type": "application/json",
                         "x-api-key": api_key,
                         "anthropic-version": "2023-06-01"},
                method="POST"
            )
            with urllib.request.urlopen(req, context=ctx, timeout=30) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                reply = result["content"][0]["text"]
                return jsonify({"response": reply, "source": "claude",
                                "timestamp": datetime.now().strftime("%H:%M")})
        except Exception:
            pass

    # Local fallback
    last_msg = history[-1]["content"].lower() if history else ""
    topic = (q_ctx.get("topic") or "").replace("_", " ")
    explanation = q_ctx.get("explanation", "")
    strategy = q_ctx.get("strategy_tip", "")
    correct = q_ctx.get("correct", "")
    user_answer = q_ctx.get("user_answer", "")
    de = q_ctx.get("deep_explanation", {})

    if any(w in last_msg for w in ["wrong", "mistake", "why did", "why not"]):
        if user_answer and user_answer != correct:
            why = de.get("why_wrong", {}).get(user_answer, "This option does not satisfy all the conditions.")
            reply = f"**Why option {user_answer} is incorrect:**\n\n{why}\n\n**The correct answer is {correct}:**\n{explanation}\n\n⚡ **Exam strategy:** {strategy}\n\nWant me to walk through a similar example so you can recognise this pattern next time?"
        else:
            reply = f"**Correct answer: {correct}**\n\n{explanation}\n\n⚡ {strategy}\n\nShall I show you the fastest way to spot this type of question?"
    elif any(w in last_msg for w in ["explain", "how", "teach", "what", "understand", "confused"]):
        reply = f"**{topic.upper() if topic else 'This concept'} — Step by Step**\n\n{explanation}\n\n{('⚡ **Exam tip:** ' + strategy) if strategy else ''}\n\nWant me to show you a similar practice question to test your understanding?"
    elif any(w in last_msg for w in ["shortcut", "trick", "fast", "quick", "tip"]):
        reply = f"⚡ **Shortcut for {topic or 'this type'}:**\n\n{strategy or 'Eliminate two obviously wrong options first. Then compare the remaining two carefully.'}\n\nWant me to explain WHY this shortcut works?"
    else:
        topic_guides = {
            "percent": "**Percentages — Core Method**\n\n1. Basic: x% of N = (x/100)×N\n2. Change: % change = (New−Old)/Old×100\n3. Reverse: Original = Final÷(1±rate)\n\n⚡ Trap: +10% then −10% ≠ 0%. It's −1%. Always multiply, never add rates.\n\nShall I show you a worked Nigerian example?",
            "ratio": "**Ratios — Unit Method**\n\n1. Sum the ratio numbers\n2. 1 unit = Total÷sum\n3. Each share = its ratio number × 1 unit\n\nExample: ₦90,000 in ratio 2:3:1\n- 6 parts total\n- 1 unit = ₦15,000\n- Shares: ₦30k : ₦45k : ₦15k\n\nReady to try one?",
            "probability": "**Probability — Think Fractions**\n\nP(event) = Favourable÷Total\nAND = multiply · OR = add\nWithout replacement: adjust denominator\n\nExample: 5 red, 3 blue, pick 2 (no replace):\nP(both red) = 5/8 × 4/7 = 5/14\n\nWant the tree diagram method?",
            "watson": "**Watson-Glaser — The Golden Rule**\n\nOnly conclude what MUST follow from the text. Nothing more.\n\nScale: TRUE → PROB TRUE → INSUFF DATA → PROB FALSE → FALSE\n\nWhen unsure: choose Insufficient Data.\n\nWant me to walk through a full example?",
        }
        reply = next((v for k, v in topic_guides.items() if k in last_msg),
                     "I'm your Aptutor AI teacher! Ask me to:\n\n📚 **Teach any topic** from scratch\n🔍 **Explain this question** step by step\n❌ **Tell you why your answer was wrong**\n⚡ **Give you a shortcut**\n\nWhat would you like to learn?")

    return jsonify({"response": reply, "source": "local",
                    "timestamp": datetime.now().strftime("%H:%M")})


# Vercel needs the app object exposed as `app`
# For local dev:
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"🚀 Aptutor → http://localhost:{port}")
    app.run(debug=True, host="0.0.0.0", port=port)
