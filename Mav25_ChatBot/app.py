# Import necessary libraries
from flask import Flask, render_template, request, redirect, jsonify, session
import openai, os, time, sqlite3, requests, difflib
from sentence_transformers import SentenceTransformer, util


# Set Transformer model
model = SentenceTransformer("all-MiniLM-L6-v2")

# Set the OpenAI API key
openai.api_key = "OPENAI_API"

# Define the name of the bot
name = 'BOT'

# Define the role of the bot
role = 'customer service'

# Define the impersonated role with instructions
impersonated_role = f"""
    From now on, you are going to act as {name}. Your role is {role}.
    You are a true impersonation of {name} and you reply to all requests with I pronoun. You never give unknown information.
    Forward them to the website for more information.
    YOU ARE NOT AN AI MODEL!
"""

# Initialize variables for chat history
CHAT_DIR = os.path.join(os.getcwd(), "chat_history")
os.makedirs(CHAT_DIR, exist_ok=True)
explicit_input = ""
chatgpt_output = 'Chat log: /n'
cwd = os.getcwd()

# Initialize chat history
chat_history = ''

# Create a Flask web application
app = Flask(__name__)
app.secret_key = "sdf890sdf09sdf09sdf09sdf09df" 

class Chatbot:
    """Generate responses from the knowledge base and handle escalations."""
    def __init__(self, model="gpt-4o-mini", temperature=0.2):
        self.model = model
        self.temperature = temperature

    def load_kb_embeddings():
        conn = sqlite3.connect("data.db")
        conn.row_factory = sqlite3.Row
        c = conn.cursor()

        rows = c.execute("SELECT * FROM knowledge_base").fetchall()
        conn.close()

        kb = []
        titles = [row["title"] for row in rows]
        embeddings = model.encode(titles, convert_to_tensor=True)

        for i, row in enumerate(rows):
            kb.append({
                "row": row,
                "embedding": embeddings[i]
            })

        return kb

    

    def search_kb(self, query):
        query_embedding = model.encode(query, convert_to_tensor=True)

        similarity_scores = []
        for item in KB_DATA:
            score = util.cos_sim(query_embedding, item["embedding"]).item()
            similarity_scores.append((score, item["row"]))

        # Sort by highest score
        similarity_scores.sort(reverse=True, key=lambda x: x[0])

        # Filter by threshold (0.35–0.45 is safe)
        matches = [r for score, r in similarity_scores if score > 0.40]

        return matches


    def generate_reply(self, user_message: str):
        """Generate chatbot reply and indicate if escalation is needed."""
        lowered = user_message.lower()

        # --- Escalation check ---
        if any(word in lowered for word in ("escalate", "human", "agent")):
            return {
                "type": "escalation",
                "message": "Your issue has been escalated. Please choose an option to continue."
            }, []

        # --- Search Knowledge Base ---
        relevant = self.search_kb(user_message)
        if not relevant:
            return {
                "type": "text",
                "message": (
                    "I'm sorry, I couldn't find information about that. "
                    "Please provide more details or type 'escalate' to reach a human."
                )
            }, []

        # --- Build prompt for OpenAI ---
        system_prompt = (
            "You are a helpful support chatbot. Answer the user's question "
            "based only on the following knowledge base articles. "
            "If the KB does not contain the answer, politely inform the user."
        )
        messages = [{"role": "system", "content": system_prompt}]
        for art in relevant:
            messages.append({"role": "system", "content": f"Article {art['id']}: {art['title']}\n{art['content']}"})
        messages.append({"role": "user", "content": user_message})

        # --- Call OpenAI ---
        reply_text = ""
        try:
            if openai is not None and openai.api_key:
                completion = openai.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=self.temperature,
                    max_tokens=300,
                )
                reply_text = completion.choices[0].message.content.strip()
        except Exception as e:
            print("OpenAI error:", e)
            reply_text = "Here's what I found in the KB:\n" + "\n".join(f"{a['content']}" for a in relevant)

        # Fallback if OpenAI fails
        if not reply_text:
            reply_text = "Here are the articles that might help:\n" + \
                        "\n".join(f"- {a['title']}: {a['content'][:120]}..." for a in relevant)

        return ({
            "type": "text",
            "message": reply_text
        }, relevant)


KB_DATA = Chatbot.load_kb_embeddings()

# Instantiate the chatbot once
chatbot = Chatbot()


def get_response(userText):
    reply, _ = chatbot.generate_reply(userText)
    return reply


def init_db():
    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    c.execute('''CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE,
                    password TEXT,
                    role TEXT
                )''')
    c.execute("""
        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user TEXT,
            subject TEXT,
            description TEXT,
            status TEXT
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS knowledge_base (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            content TEXT,
            updated TEXT
        )
    """)

    # Default admin user
    users = [
        ('admin', 'admin123', 'Admin'),
        ('johndoe', 'user123', 'User')
    ]

    for u in users:
        try:
            c.execute("INSERT INTO users (username, password, role) VALUES (?, ?, ?)", u)
        except sqlite3.IntegrityError:
            pass  # admin already exists

    sample_articles = [
        ("Password Reset",
         "If you have forgotten your password, click on the 'Forgot Password' link on the login page. "
         "Enter your registered email address and you will receive reset instructions.",
         "2025-01-01"),

        ("Account Locked",
         "Your account may become locked after multiple failed login attempts. "
         "Wait 30 minutes or contact support.",
         "2025-01-01"),

        ("Billing Inquiry",
         "For billing questions, check the Billing section in account settings. "
         "You can view invoices, update payments, and download receipts.",
         "2025-01-01"),

        ("Cancel Subscription",
         "Go to the Subscription page → Click 'Cancel Subscription' → Follow prompts.",
         "2025-01-01"),

        ("Update Profile Information",
         "Go to account settings to update profile information. Click Save after editing.",
         "2025-01-01")
    ]

    # Insert only if KB table is empty
    existing = c.execute("SELECT COUNT(*) FROM knowledge_base").fetchone()[0]

    if existing == 0:
        c.executemany(
            "INSERT INTO knowledge_base (title, content, updated) VALUES (?, ?, ?)",
            sample_articles
        )
        print("Sample knowledge base articles added.")

    conn.commit()
    conn.close()
    print("Database Initialized.")

@app.route("/login", methods=["POST"])
def login():
    username = request.form["username"]
    password = request.form["password"]

    conn = sqlite3.connect('data.db')
    c = conn.cursor()

    c.execute("SELECT * FROM users WHERE username=? AND password=?", 
              (username, password))
    user = c.fetchone()
    conn.close()

    if not user:
        return 'invalid'
    session['username'] = user[1]
    session['role'] = user[3]
    print("Session created:", session)

    if user[3] == "Admin":
        return 'admin'
    else:
        return "invalid"


# Define app routes
@app.route("/")
def index():
      #  if 'username' in session and session.get('role') == 'Admin':
       #     return redirect(url_for('admin_dashboard'))
        return render_template("index.html")

@app.route("/get")
def get_bot_response():
    userText = request.args.get('msg', '')

    # Log user message
    append_chat_log("User", userText)

    reply = get_response(userText)

    # Log bot reply ONLY if reply contains a message
    if isinstance(reply, dict) and "message" in reply:
        append_chat_log("Bot", reply["message"])
    else:
        append_chat_log("Bot", str(reply))

    return jsonify(reply)



@app.route("/admin_dashboard")
def admin_dashboard():
    #if "username" not in session or session.get('role', '') != "Admin":
     #   return redirect('/')
    return render_template("admin_dashboard.html", username=session['username'])
    
@app.route('/refresh')
def refresh():
    time.sleep(600) # Wait for 10 minutes
    return redirect('/refresh')

@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return "logged out"

@app.route('/chat_files')
def chat_files():
    if 'role' not in session or session['role'] != 'Admin':
        return redirect('user')
    files = [
        f for f in os.listdir(CHAT_DIR)
        if f.startswith('chat_history') and f.endswith('.txt')
    ]
    return jsonify(files)

@app.route('/chat_file/<filename>')
def chat_file(filename):
    if 'role' not in session or session['role'] != 'Admin':
        return redirect('user')
    file_path = os.path.join(CHAT_DIR, filename)

    if not os.path.exists(file_path):
        return "File not found", 404
    with open(file_path, 'r') as f:
        content = f.read()
    return jsonify({"content": content})

@app.route("/start_chat", methods=["POST"])
def start_chat():
    # prepare chat directory
    CHAT_DIR = os.path.join(os.getcwd(), "chat_history")
    os.makedirs(CHAT_DIR, exist_ok=True)

    # find next file
    i = 1
    while os.path.exists(os.path.join(CHAT_DIR, f"chat_history{i}.txt")):
        i += 1

    filename = f"chat_history{i}.txt"
    history_file = os.path.join(CHAT_DIR, filename)

    # create file safely
    with open(history_file, "a", encoding="utf-8") as f:
        f.write(f"Chat Start: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")

    # store ONLY filename, NOT full path
    session["history_file"] = filename

    return jsonify({"status": "ok", "file": filename})

def append_chat_log(role, text):
    filename = session.get("history_file")
    if not filename:
        return  # No session active

    CHAT_DIR = os.path.join(os.getcwd(), "chat_history")
    file_path = os.path.join(CHAT_DIR, filename)

    try:
        ts = time.strftime('%Y-%m-%d %H:%M:%S')
        with open(file_path, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {role}: {text}\n")
    except Exception as e:
        print("Failed to write chat log:", e)

@app.route("/create_ticket", methods=["POST"])
def create_ticket():
    data = request.json
    conn = sqlite3.connect("data.db")
    c = conn.cursor()
    c.execute("INSERT INTO tickets (user, subject, status) VALUES (?, ?, 'Open')",
              (data["user"], data["subject"]))
    conn.commit()
    conn.close()
    c = conn.cursor()

    return jsonify({"status": "success", "message": "Ticket created"})

@app.route("/admin/tickets")
def admin_tickets():
    conn = sqlite3.connect("data.db")
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    tickets = c.execute("SELECT * FROM tickets").fetchall()

    # Count stats
    open_count = c.execute("SELECT COUNT(*) FROM tickets WHERE status='Open'").fetchone()[0]
    closed_count = c.execute("SELECT COUNT(*) FROM tickets WHERE status='Closed'").fetchone()[0]
    total_count = c.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]

    conn.close()

    return jsonify({
        "tickets": [dict(row) for row in tickets],
        "counts": {
            "open": open_count,
            "closed": closed_count,
            "total": total_count
        }
    })

@app.route("/admin/ticket_close/<int:tid>", methods=["POST"])
def ticket_close(tid):
    conn = sqlite3.connect("data.db")
    c = conn.cursor()
    c.execute("UPDATE tickets SET status='Closed' WHERE id=?", (tid,))
    conn.commit()
    conn.close()
    return jsonify({"status": "closed"})

@app.route("/admin/Ticket_delete/<int:tid>", methods=["DELETE"])
def Ticket_delete(tid):
    conn = sqlite3.connect("data.db")
    c = conn.cursor()
    c.execute("DELETE FROM tickets WHERE id=?", (tid,))
    conn.commit()
    conn.close()
    return jsonify({"status": "deleted"})

@app.route("/admin/kb")
def kb_list():
    conn = sqlite3.connect("data.db")
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    rows = c.execute("SELECT * FROM knowledge_base").fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])

@app.route("/admin/kb_add", methods=["POST"])
def kb_add():
    data = request.json
    conn = sqlite3.connect("data.db")
    c = conn.cursor()
    c.execute("INSERT INTO knowledge_base (title, content, updated) VALUES (?, ?, datetime('now'))",
              (data["title"], data["content"]))
    conn.commit()
    conn.close()
    return jsonify({"status": "added"})

@app.route("/admin/kb_update/<int:kbid>", methods=["PUT"])
def kb_update(kbid):
    data = request.json
    conn = sqlite3.connect("data.db")
    c = conn.cursor()
    c.execute("UPDATE knowledge_base SET title=?, content=?, updated=datetime('now') WHERE id=?",
              (data["title"], data["content"], kbid))
    conn.commit()
    conn.close()
    return jsonify({"status": "updated"})

@app.route("/admin/kb_delete/<int:kbid>", methods=["DELETE"])
def kb_delete(kbid):
    conn = sqlite3.connect("data.db")
    c = conn.cursor()
    c.execute("DELETE FROM knowledge_base WHERE id=?", (kbid,))
    conn.commit()
    conn.close()
    return jsonify({"status": "deleted"})

@app.route("/ticket_page", methods=["GET"])
def ticket_page():
    return render_template("ticket_page.html")

@app.post("/submit_ticket")
def submit_ticket():
    user = request.form.get("email")
    subject = request.form.get("title")
    description = request.form.get("description")

    conn = sqlite3.connect("data.db")
    c = conn.cursor()

    c.execute("INSERT INTO tickets (user, subject, description, status) VALUES (?, ?, ?, ?)",
              (user, subject, description, "open"))

    conn.commit()
    conn.close()

    return "success"

@app.route("/get_tickets")
def get_tickets():
    conn = sqlite3.connect("data.db")
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    # Select only columns your panel actually uses
    c.execute("""
        SELECT id, user, subject, status
        FROM tickets
        ORDER BY id DESC
    """)
    
    rows = c.fetchall()
    conn.close()

    tickets = [dict(r) for r in rows]
    return jsonify(tickets)

@app.get("/close_ticket")
def close_ticket():
    ticket_id = request.args.get("id")

    conn = sqlite3.connect("data.db")
    c = conn.cursor()
    c.execute("UPDATE tickets SET status='closed' WHERE id=?", (ticket_id,))
    conn.commit()
    conn.close()

    return "success"

@app.route("/ticket_analytics")
def ticket_analytics():
    conn = sqlite3.connect("data.db")
    c = conn.cursor()

    total = c.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
    open_count = c.execute("SELECT COUNT(*) FROM tickets WHERE LOWER(status)='open'").fetchone()[0]
    closed_count = c.execute("SELECT COUNT(*) FROM tickets WHERE LOWER(status)='closed'").fetchone()[0]

    conn.close()

    return jsonify({
        "total": total,
        "open": open_count,
        "closed": closed_count
    })

init_db()

# Run the Flask app
if __name__ == "__main__":
    app.run(debug=True)
