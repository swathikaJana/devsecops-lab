"""
Intentionally VULNERABLE demo app for DevSecOps practice.
Never deploy this anywhere real.
"""
import sqlite3
import subprocess
from flask import Flask, request

app = Flask(__name__)

import os

# Secrets come from the environment, never from source code
AWS_ACCESS_KEY_ID = os.environ.get("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = os.environ.get("AWS_SECRET_ACCESS_KEY")
DB_PASSWORD = os.environ.get("DB_PASSWORD")


def get_db():
    conn = sqlite3.connect("users.db")
    conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER, name TEXT)")
    return conn


@app.route("/user")
def get_user():
    name = request.args.get("name", "")
    # VULN 2: SQL injection (caught by Semgrep / Bandit B608)
    query = "SELECT * FROM users WHERE name = '" + name + "'"
    rows = get_db().execute(query).fetchall()
    return {"users": rows}


@app.route("/ping")
def ping():
    host = request.args.get("host", "127.0.0.1")
    # VULN 3: Command injection (caught by Semgrep / Bandit B602)
    output = subprocess.check_output("ping -c 1 " + host, shell=True)
    return output


@app.route("/hello")
def hello():
    name = request.args.get("name", "world")
    # VULN 4: Reflected XSS (caught by Semgrep / OWASP ZAP)
    return "<h1>Hello " + name + "</h1>"


if __name__ == "__main__":
    # VULN 5: Debug mode + bind to all interfaces (Bandit B201 / B104)
    app.run(host="0.0.0.0", port=5000, debug=True)
