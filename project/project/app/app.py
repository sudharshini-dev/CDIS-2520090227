"""Cloud-Based High Availability and Disaster Recovery Application.
Web app + API: live status, load-balancer health check, failure simulation,
database backup/restore and an activity log. Works locally (SQLite) and on AWS (MySQL/RDS)."""
import os, json, time, socket, datetime, urllib.request
from flask import Flask, jsonify, render_template, request, redirect, url_for
from sqlalchemy import create_engine, text

app = Flask(__name__)
DB_URL = os.environ.get("DB_URL", "sqlite:///local.db")  # AWS: mysql+pymysql://user:pass@host:3306/appdb
IS_SQLITE = DB_URL.startswith("sqlite")
engine = create_engine(DB_URL, pool_pre_ping=True, pool_recycle=280)
START = time.time()
STATE = {"failed": False, "requests": 0}
_meta, _ready = {}, {"v": False}

def now():
    return datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

def init_db():
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if IS_SQLITE else "INTEGER PRIMARY KEY AUTO_INCREMENT"
    with engine.begin() as c:
        c.execute(text(f"CREATE TABLE IF NOT EXISTS notes (id {pk}, author VARCHAR(80), message VARCHAR(255), created_at VARCHAR(40))"))
        c.execute(text(f"CREATE TABLE IF NOT EXISTS events (id {pk}, created_at VARCHAR(40), kind VARCHAR(30), detail VARCHAR(255))"))
        c.execute(text(f"CREATE TABLE IF NOT EXISTS backups (id {pk}, created_at VARCHAR(40), records INTEGER, payload TEXT)"))

def db_ok():
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        if not _ready["v"]:
            init_db(); _ready["v"] = True
        return True
    except Exception:
        return False

def log_event(kind, detail):
    try:
        with engine.begin() as c:
            c.execute(text("INSERT INTO events (created_at,kind,detail) VALUES (:t,:k,:d)"),
                      {"t": now(), "k": kind, "d": detail[:255]})
    except Exception:
        pass

def imds(path):
    """EC2 instance metadata (IMDSv2); None when not running on EC2."""
    try:
        r = urllib.request.Request("http://169.254.169.254/latest/api/token", method="PUT",
                                   headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"})
        tok = urllib.request.urlopen(r, timeout=1).read().decode()
        g = urllib.request.Request("http://169.254.169.254/latest/meta-data/" + path,
                                   headers={"X-aws-ec2-metadata-token": tok})
        return urllib.request.urlopen(g, timeout=1).read().decode()
    except Exception:
        return None

def server_info():
    if not _meta:
        _meta["instance"] = imds("instance-id") or socket.gethostname()
        _meta["zone"] = imds("placement/availability-zone") or "Local machine"
    return dict(_meta)

def fmt_uptime(s):
    s = int(s); return f"{s//3600:02d}:{(s%3600)//60:02d}:{s%60:02d}"

@app.before_request
def count():
    if request.path == "/" or request.method == "POST":
        STATE["requests"] += 1

@app.route("/")
def index():
    info = server_info(); ok = db_ok(); notes = events = backups = []; total = 0
    if ok:
        with engine.connect() as c:
            notes = c.execute(text("SELECT author,message,created_at FROM notes ORDER BY id DESC LIMIT 8")).fetchall()
            total = c.execute(text("SELECT COUNT(*) FROM notes")).scalar()
            events = c.execute(text("SELECT created_at,kind,detail FROM events ORDER BY id DESC LIMIT 8")).fetchall()
            backups = c.execute(text("SELECT id,created_at,records FROM backups ORDER BY id DESC LIMIT 5")).fetchall()
    return render_template("index.html", info=info, db_ok=ok, notes=notes, total=total, events=events,
                           backups=backups, failed=STATE["failed"], uptime=fmt_uptime(time.time() - START),
                           requests=STATE["requests"])

@app.route("/notes", methods=["POST"])
def add_note():
    a = (request.form.get("author") or "anonymous")[:80]; m = (request.form.get("message") or "")[:255]
    if m.strip():
        with engine.begin() as c:
            c.execute(text("INSERT INTO notes (author,message,created_at) VALUES (:a,:m,:t)"), {"a": a, "m": m, "t": now()})
        log_event("record", f"Record saved by {a}")
    return redirect(url_for("index") + "#records")

@app.route("/backup", methods=["POST"])
def backup():
    with engine.begin() as c:
        rows = c.execute(text("SELECT author,message,created_at FROM notes ORDER BY id")).fetchall()
        data = json.dumps([list(r) for r in rows])
        c.execute(text("INSERT INTO backups (created_at,records,payload) VALUES (:t,:n,:p)"),
                  {"t": now(), "n": len(rows), "p": data})
    log_event("backup", f"Backup created ({len(rows)} records)")
    return redirect(url_for("index") + "#backup")

@app.route("/restore", methods=["POST"])
def restore():
    bid = request.form.get("id")
    with engine.begin() as c:
        row = (c.execute(text("SELECT id,records,payload FROM backups WHERE id=:i"), {"i": bid}).fetchone() if bid
               else c.execute(text("SELECT id,records,payload FROM backups ORDER BY id DESC LIMIT 1")).fetchone())
        if not row:
            return redirect(url_for("index") + "#backup")
        c.execute(text("DELETE FROM notes"))
        for a, m, t in json.loads(row[2]):
            c.execute(text("INSERT INTO notes (author,message,created_at) VALUES (:a,:m,:t)"), {"a": a, "m": m, "t": t})
    log_event("restore", f"Restored backup #{row[0]} ({row[1]} records)")
    return redirect(url_for("index") + "#backup")

@app.route("/health")
def health():
    if STATE["failed"]:
        return jsonify(status="failed"), 500
    return jsonify(status="ok"), 200

@app.route("/api/status")
def status():
    d = server_info()
    d.update(db_ok=db_ok(), failed=STATE["failed"], uptime=fmt_uptime(time.time() - START), requests=STATE["requests"])
    return jsonify(d)

@app.route("/fail", methods=["POST"])
def fail():
    STATE["failed"] = True; log_event("failure", f"Failure simulated on {server_info()['instance']}")
    return redirect(url_for("index") + "#test")

@app.route("/recover", methods=["POST"])
def recover():
    STATE["failed"] = False; log_event("recovery", f"Server {server_info()['instance']} recovered")
    return redirect(url_for("index") + "#test")

db_ok()
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
