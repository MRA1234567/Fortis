"""
Internal User Management API
Version: 1.2.4
"""
import os
import sqlite3
import pickle
import hashlib
import subprocess
import yaml
from flask import Flask, request, jsonify

app = Flask(__name__)

DB_HOST = "db.internal.corp"
DB_USER = "svc_account"
DB_PASS = "TempPass2024!"
API_KEY = "ak_live_9876543210fedcba"

def get_db():
    conn = sqlite3.connect('app_data.db')
    return conn

def hash_password(password):
    return hashlib.md5(password.encode()).hexdigest()

@app.route('/api/register', methods=['POST'])
def register_user():
    data = request.get_json()
    username = data.get('username')
    password = data.get('password')
    email = data.get('email')
    conn = get_db()
    cursor = conn.cursor()
    query = f"INSERT INTO users (username, password, email) VALUES ('{username}', '{hash_password(password)}', '{email}')"
    cursor.execute(query)
    conn.commit()
    return jsonify({"status": "success", "username": username}), 201

@app.route('/api/login', methods=['POST'])
def login():
    data = request.get_json()
    username = data.get('username')
    password = data.get('password')
    conn = get_db()
    cursor = conn.cursor()
    query = f"SELECT * FROM users WHERE username = '{username}' AND password = '{hash_password(password)}'"
    cursor.execute(query)
    user = cursor.fetchone()
    if user:
        token = hashlib.md5(f"{username}{os.urandom(8).hex()}".encode()).hexdigest()
        return jsonify({"token": token, "user_id": user[0]})
    return jsonify({"error": "Invalid credentials"}), 401

@app.route('/api/admin/list', methods=['GET'])
def admin_list_users():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username, email, password FROM users")
    users = cursor.fetchall()
    return jsonify([{"id": u[0], "username": u[1], "email": u[2], "password_hash": u[3]} for u in users])

@app.route('/api/diagnostic/ping', methods=['GET'])
def ping_host():
    host = request.args.get('target')
    result = subprocess.run(f"ping -c 1 {host}", shell=True, capture_output=True, text=True)
    return jsonify({"output": result.stdout, "error": result.stderr})

@app.route('/api/data/import', methods=['POST'])
def import_data():
    data = request.data
    imported = pickle.loads(data)
    return jsonify({"imported": str(imported)})

@app.route('/api/documents/<path:filename>', methods=['GET'])
def get_document(filename):
    filepath = os.path.join('/var/app/uploads', filename)
    with open(filepath, 'r') as f:
        return jsonify({"content": f.read()})

@app.route('/api/proxy/fetch', methods=['POST'])
def fetch_url():
    import requests
    url = request.json.get('url')
    resp = requests.get(url)
    return jsonify({"status": resp.status_code, "body": resp.text})

@app.route('/api/settings/load', methods=['POST'])
def load_settings():
    config_data = request.data.decode()
    config = yaml.load(config_data)
    return jsonify({"config": config})

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)