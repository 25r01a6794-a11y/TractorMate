
from flask import Flask, request, jsonify, session, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from pathlib import Path
import sqlite3
import os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-before-deployment")

BASE = Path(__file__).resolve().parent
DB = BASE / "tractormate.db"


def connect():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def setup():
    with connect() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            mobile TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL,
            owner_id INTEGER,
            FOREIGN KEY(owner_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS works(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            driver_id INTEGER NOT NULL,
            customer TEXT NOT NULL,
            work_type TEXT NOT NULL,
            work_date TEXT NOT NULL,
            hours REAL,
            amount REAL,
            notes TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(owner_id) REFERENCES users(id),
            FOREIGN KEY(driver_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS expenses(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            description TEXT NOT NULL,
            amount REAL NOT NULL,
            expense_date TEXT NOT NULL,
            FOREIGN KEY(owner_id) REFERENCES users(id)
        );
        """)


def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    with connect() as con:
        return con.execute(
            "SELECT * FROM users WHERE id=?", (uid,)
        ).fetchone()


@app.route("/")
def home():
    return send_from_directory(BASE, "tractorMate.html")


@app.route("/api/register", methods=["POST"])
def register():
    data = request.get_json() or {}
    name = str(data.get("name", "")).strip()
    mobile = str(data.get("mobile", "")).strip()
    password = str(data.get("password", ""))
    role = str(data.get("role", "")).lower()
    owner_mobile = str(data.get("owner_mobile", "")).strip()

    if not name or len(mobile) != 10 or not mobile.isdigit():
        return jsonify(error="Enter a name and valid 10-digit mobile number."), 400

    if len(password) < 6:
        return jsonify(error="Password must contain at least 6 characters."), 400

    if role not in ("owner", "driver"):
        return jsonify(error="Choose Owner or Driver."), 400

    with connect() as con:
        if con.execute(
            "SELECT id FROM users WHERE mobile=?", (mobile,)
        ).fetchone():
            return jsonify(error="This mobile number is already registered."), 409

        owner_id = None

        if role == "driver":
            if len(owner_mobile) != 10 or not owner_mobile.isdigit():
                return jsonify(error="Enter the Owner's 10-digit mobile number."), 400

            owner = con.execute(
                "SELECT id FROM users WHERE mobile=? AND role='owner'",
                (owner_mobile,)
            ).fetchone()

            if not owner:
                return jsonify(error="Owner account not found. Check the mobile number."), 404

            owner_id = owner["id"]

        con.execute("""
            INSERT INTO users(name,mobile,password,role,owner_id)
            VALUES(?,?,?,?,?)
        """, (
            name,
            mobile,
            generate_password_hash(password),
            role,
            owner_id
        ))

    return jsonify(message="Registration successful."), 201


@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json() or {}
    mobile = str(data.get("mobile", "")).strip()
    password = str(data.get("password", ""))

    with connect() as con:
        user = con.execute(
            "SELECT * FROM users WHERE mobile=?", (mobile,)
        ).fetchone()

    if not user or not check_password_hash(user["password"], password):
        return jsonify(error="Incorrect mobile number or password."), 401

    session.clear()
    session["user_id"] = user["id"]

    return jsonify(
        message="Login successful.",
        user={
            "id": user["id"],
            "name": user["name"],
            "mobile": user["mobile"],
            "role": user["role"]
        }
    )


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify(message="Logged out.")


@app.route("/api/me")
def me():
    user = current_user()
    if not user:
        return jsonify(error="Please log in."), 401

    return jsonify(
        id=user["id"],
        name=user["name"],
        mobile=user["mobile"],
        role=user["role"]
    )


@app.route("/api/drivers")
def drivers():
    user = current_user()
    if not user or user["role"] != "owner":
        return jsonify(error="Owner login required."), 403

    with connect() as con:
        rows = con.execute("""
            SELECT id,name,mobile FROM users
            WHERE role='driver' AND owner_id=?
            ORDER BY name
        """, (user["id"],)).fetchall()

    return jsonify([dict(row) for row in rows])


@app.route("/api/works", methods=["GET", "POST"])
def works():
    user = current_user()
    if not user:
        return jsonify(error="Please log in."), 401

    if request.method == "POST":
        data = request.get_json() or {}

        customer = str(data.get("customer", "")).strip()
        work_type = str(data.get("work_type", "")).strip()
        work_date = str(data.get("work_date", "")).strip()

        if not customer or not work_type or not work_date:
            return jsonify(error="Customer, work type and date are required."), 400

        try:
            hours = float(data["hours"]) if data.get("hours") not in ("", None) else None
            amount = float(data["amount"]) if data.get("amount") not in ("", None) else None
            if (hours is not None and hours < 0) or (amount is not None and amount < 0):
                raise ValueError()
        except (ValueError, TypeError):
            return jsonify(error="Enter valid non-negative hours and amount."), 400

        owner_id = user["id"] if user["role"] == "owner" else user["owner_id"]

        if owner_id is None:
            return jsonify(error="This driver is not connected to an Owner."), 400

        with connect() as con:
            cur = con.execute("""
                INSERT INTO works(
                    owner_id,driver_id,customer,work_type,
                    work_date,hours,amount,notes
                ) VALUES(?,?,?,?,?,?,?,?)
            """, (
                owner_id, user["id"], customer, work_type,
                work_date, hours, amount,
                str(data.get("notes", "")).strip()
            ))
            new_id = cur.lastrowid

        return jsonify(id=new_id, message="Work saved."), 201

    with connect() as con:
        if user["role"] == "owner":
            rows = con.execute("""
                SELECT works.*, users.name AS driver_name
                FROM works
                JOIN users ON users.id=works.driver_id
                WHERE works.owner_id=?
                ORDER BY works.work_date DESC, works.id DESC
            """, (user["id"],)).fetchall()
        else:
            rows = con.execute("""
                SELECT works.*, users.name AS driver_name
                FROM works
                JOIN users ON users.id=works.driver_id
                WHERE works.driver_id=?
                ORDER BY works.work_date DESC, works.id DESC
            """, (user["id"],)).fetchall()

    return jsonify([dict(row) for row in rows])


@app.route("/api/works/<int:work_id>", methods=["PUT", "DELETE"])
def change_work(work_id):
    user = current_user()
    if not user:
        return jsonify(error="Please log in."), 401

    with connect() as con:
        work = con.execute(
            "SELECT * FROM works WHERE id=?", (work_id,)
        ).fetchone()

        if not work:
            return jsonify(error="Work not found."), 404

        allowed = (
            user["role"] == "owner" and work["owner_id"] == user["id"]
        ) or (
            user["role"] == "driver" and work["driver_id"] == user["id"]
        )

        if not allowed:
            return jsonify(error="You cannot change this work record."), 403

        if request.method == "DELETE":
            con.execute("DELETE FROM works WHERE id=?", (work_id,))
            return jsonify(message="Work deleted.")

        data = request.get_json() or {}
        customer = str(data.get("customer", "")).strip()
        work_type = str(data.get("work_type", "")).strip()
        work_date = str(data.get("work_date", "")).strip()

        if not customer or not work_type or not work_date:
            return jsonify(error="Customer, work type and date are required."), 400

        try:
            hours = float(data["hours"]) if data.get("hours") not in ("", None) else None
            amount = float(data["amount"]) if data.get("amount") not in ("", None) else None
            if (hours is not None and hours < 0) or (amount is not None and amount < 0):
                raise ValueError()
        except (ValueError, TypeError):
            return jsonify(error="Enter valid non-negative hours and amount."), 400

        con.execute("""
            UPDATE works SET customer=?,work_type=?,work_date=?,
            hours=?,amount=?,notes=? WHERE id=?
        """, (
            customer, work_type, work_date, hours, amount,
            str(data.get("notes", "")).strip(), work_id
        ))

    return jsonify(message="Work updated.")


@app.route("/api/expenses", methods=["GET", "POST"])
def expenses():
    user = current_user()
    if not user:
        return jsonify(error="Please log in."), 401

    owner_id = user["id"] if user["role"] == "owner" else user["owner_id"]
    if owner_id is None:
        return jsonify(error="No Owner account connected."), 400

    with connect() as con:
        if request.method == "POST":
            if user["role"] != "owner":
                return jsonify(error="Only the Owner can add expenses."), 403

            data = request.get_json() or {}
            description = str(data.get("description", "")).strip()
            expense_date = str(data.get("expense_date", "")).strip()

            try:
                amount = float(data.get("amount"))
                if amount <= 0:
                    raise ValueError()
            except (ValueError, TypeError):
                return jsonify(error="Enter a valid expense amount."), 400

            if not description or not expense_date:
                return jsonify(error="Description and date are required."), 400

            cur = con.execute("""
                INSERT INTO expenses(owner_id,description,amount,expense_date)
                VALUES(?,?,?,?)
            """, (owner_id, description, amount, expense_date))
            return jsonify(id=cur.lastrowid, message="Expense saved."), 201

        rows = con.execute("""
            SELECT * FROM expenses WHERE owner_id=?
            ORDER BY expense_date DESC,id DESC
        """, (owner_id,)).fetchall()

    return jsonify([dict(row) for row in rows])


if __name__ == "__main__":
    setup()
    app.run(host="0.0.0.0", port=5000, debug=False)
