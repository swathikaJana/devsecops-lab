"""
FIXED version of app.py - compare the two files side by side.
"""
import os
import sqlite3
import subprocess
import ipaddress
from html import escape
from flask import Flask, request, abort

app = Flask(__name__)

# FIX 1: Secrets come from the environment (injected by Vault / K8s Secret / CI)
DB_PASSWORD = os.environ.get("DB_PASSWORD")


def get_db():
    conn = sqlite3.connect("users.db")
    conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER, name TEXT)")
    return conn


@app.route("/user")
def get_user():
    name = request.args.get("name", "")
    # FIX 2: Parameterized query - input is never treated as SQL
    rows = get_db().execute("SELECT * FROM users WHERE name = ?", (name,)).fetchall()
    return {"users": rows}


@app.route("/ping")
def ping():
    host = request.args.get("host", "127.0.0.1")
    # FIX 3: Validate input + no shell=True + argument list
    try:
        ipaddress.ip_address(host)
    except ValueError:
        abort(400, "invalid IP address")
    output = subprocess.run(["ping", "-c", "1", host], capture_output=True, timeout=5)
    return output.stdout


@app.route("/hello")
def hello():
    name = request.args.get("name", "world")
    # FIX 4: Escape user input before putting it in HTML
    return "<h1>Hello " + escape(name) + "</h1>"


if __name__ == "__main__":
    # FIX 5: No debug in prod; in containers run behind gunicorn instead
    app.run(host="127.0.0.1", port=5000, debug=False)
