import hashlib
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "fieldbeat.db"
INDEX_HTML = BASE_DIR / "index.html"

app = FastAPI(title="FieldBeat API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Max 5 checklist items per outlet type (from the PRD)
CHECKLISTS = {
    "General Trade": [
        "Stock availability check",
        "Last month vs. this month billing review",
        "Payment / COD status",
        "Counter display & visibility",
        "Next order commitment",
    ],
    "Mobile Specialist": [
        "Hero iPhone model availability",
        "Attach / accessory push",
        "MoM run-rate check",
        "Credit & collection status",
        "Next order commitment",
    ],
    "Premium Reseller": [
        "Demo unit & launch readiness",
        "Sell-through vs. billing check",
        "Margin / scheme review",
        "Pending claims & collections",
        "Next allocation plan",
    ],
    "Multi-Yard": [
        "Cross-branch stock balance",
        "Consolidated MoM review",
        "Key-model allocation",
        "Central payment clearance",
        "Next bulk order",
    ],
}


def get_conn() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise HTTPException(
            status_code=500,
            detail="fieldbeat.db not found. Run `python seed.py` first.",
        )
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def dict_rows(rows) -> List[dict]:
    return [dict(r) for r in rows]


def hash_password(password: str) -> str:
    return hashlib.sha256(f"fieldbeat-salt:{password}".encode()).hexdigest()


def init_auth_tables():
    conn = get_conn()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                bdm_code TEXT,
                display_name TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                username TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        # Seed Manager account
        conn.execute(
            "INSERT OR IGNORE INTO users VALUES (?, ?, ?, ?, ?)",
            ("manager", hash_password("manager123"), "manager", None, "Head Office Manager"),
        )
        # Seed one login per BDM from the bdms table
        for row in conn.execute("SELECT bdm_code, name FROM bdms").fetchall():
            conn.execute(
                "INSERT OR IGNORE INTO users VALUES (?, ?, ?, ?, ?)",
                (row["bdm_code"], hash_password("bdm123"), "bdm", row["bdm_code"], row["name"]),
            )
        conn.commit()
    finally:
        conn.close()


@app.on_event("startup")
def on_startup():
    if DB_PATH.exists():
        init_auth_tables()


class LoginRequest(BaseModel):
    username: str
    password: str


class VisitCreate(BaseModel):
    bdm_code: str
    outlet_code: str
    purpose: str = "Routine visit"
    duration_mins: int = Field(default=15, ge=1, le=240)
    remarks: Optional[str] = ""
    checklist_completed: List[str] = []
    cluster_confirmed: bool = False
    outcome: Optional[str] = "Completed"


def require_user(authorization: Optional[str] = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    conn = get_conn()
    try:
        row = conn.execute(
            """
            SELECT u.username, u.role, u.bdm_code, u.display_name
            FROM sessions s
            JOIN users u ON u.username = s.username
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="Invalid or expired session")
        return dict(row)
    finally:
        conn.close()


def require_manager(user: dict = Depends(require_user)) -> dict:
    if user["role"] != "manager":
        raise HTTPException(status_code=403, detail="Manager access required")
    return user


@app.post("/api/auth/login")
def login(payload: LoginRequest):
    conn = get_conn()
    try:
        username = payload.username.strip()
        row = conn.execute(
            "SELECT * FROM users WHERE LOWER(username) = LOWER(?)",
            (username,),
        ).fetchone()
        if not row or row["password_hash"] != hash_password(payload.password):
            raise HTTPException(status_code=401, detail="Invalid username or password")

        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO sessions (token, username, created_at) VALUES (?, ?, ?)",
            (token, row["username"], datetime.now().isoformat()),
        )
        conn.commit()
        return {
            "token": token,
            "user": {
                "username": row["username"],
                "role": row["role"],
                "bdm_code": row["bdm_code"],
                "display_name": row["display_name"],
            },
        }
    finally:
        conn.close()


@app.post("/api/auth/logout")
def logout(authorization: Optional[str] = Header(default=None)):
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1].strip()
        conn = get_conn()
        try:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
        finally:
            conn.close()
    return {"ok": True}


@app.get("/api/auth/me")
def get_me(user: dict = Depends(require_user)):
    return user


@app.get("/")
def serve_ui():
    """Serve single-file frontend if present, else return API status."""
    if INDEX_HTML.exists():
        return FileResponse(INDEX_HTML)
    return {
        "app": "FieldBeat API",
        "docs": "/docs",
        "hint": "Add index.html in this folder to serve the mobile-first UI.",
    }


@app.get("/api/bdms")
def list_bdms(user: dict = Depends(require_user)):
    conn = get_conn()
    try:
        if user["role"] == "bdm":
            rows = conn.execute(
                """
                SELECT b.bdm_code, b.name, b.territory, b.phone,
                       COUNT(o.outlet_code) AS total_outlets,
                       SUM(CASE WHEN o.status_flag = 'Quiet' THEN 1 ELSE 0 END) AS quiet_outlets,
                       SUM(CASE WHEN o.status_flag = 'Never Billed' THEN 1 ELSE 0 END) AS never_billed_outlets
                FROM bdms b
                LEFT JOIN outlets o ON o.assigned_bdm_code = b.bdm_code
                WHERE b.bdm_code = ?
                GROUP BY b.bdm_code
                """,
                (user["bdm_code"],),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT b.bdm_code, b.name, b.territory, b.phone,
                       COUNT(o.outlet_code) AS total_outlets,
                       SUM(CASE WHEN o.status_flag = 'Quiet' THEN 1 ELSE 0 END) AS quiet_outlets,
                       SUM(CASE WHEN o.status_flag = 'Never Billed' THEN 1 ELSE 0 END) AS never_billed_outlets
                FROM bdms b
                LEFT JOIN outlets o ON o.assigned_bdm_code = b.bdm_code
                GROUP BY b.bdm_code
                ORDER BY b.bdm_code
                """
            ).fetchall()
        return dict_rows(rows)
    finally:
        conn.close()


@app.get("/api/bdms/{bdm_code}/beat")
def get_bdm_beat(
    bdm_code: str,
    status: Optional[str] = Query(default=None, description="Active, Quiet, or Never Billed"),
    limit: int = Query(default=50, ge=1, le=200),
    user: dict = Depends(require_user),
):
    """Ranked priority beat for a BDM."""
    code = bdm_code.strip().upper()
    if user["role"] == "bdm" and user["bdm_code"] != code:
        raise HTTPException(status_code=403, detail="You can only view your own territory.")

    conn = get_conn()
    try:
        params = [code]
        where = "WHERE o.assigned_bdm_code = ?"
        if status:
            where += " AND o.status_flag = ?"
            params.append(status)
        params.append(limit)

        rows = conn.execute(
            f"""
            SELECT o.*,
                   (SELECT MAX(v.visit_date) FROM visits v WHERE v.outlet_code = o.outlet_code) AS last_visit_date,
                   (SELECT COUNT(*) FROM outlets c
                    WHERE c.shared_cluster_id = o.shared_cluster_id
                      AND o.shared_cluster_id IS NOT NULL) AS cluster_size
            FROM outlets o
            {where}
            ORDER BY o.priority_score DESC, o.total_value_6m DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return dict_rows(rows)
    finally:
        conn.close()


@app.get("/api/outlets/{outlet_code}")
def get_outlet_brief(outlet_code: str, user: dict = Depends(require_user)):
    """3-second shop brief: profile, 6-month billing trend, checklist, cluster peers, and recent visits."""
    conn = get_conn()
    try:
        code = outlet_code.strip().upper()
        outlet = conn.execute(
            "SELECT * FROM outlets WHERE outlet_code = ?",
            (code,),
        ).fetchone()
        if not outlet:
            raise HTTPException(status_code=404, detail=f"Outlet {code} not found")

        outlet_dict = dict(outlet)

        if user["role"] == "bdm" and outlet_dict.get("assigned_bdm_code") != user["bdm_code"]:
            raise HTTPException(status_code=403, detail="You can only view outlets in your own territory.")

        billing = conn.execute(
            """
            SELECT month, units, value
            FROM billing
            WHERE outlet_code = ?
            ORDER BY month ASC
            """,
            (code,),
        ).fetchall()

        visits = conn.execute(
            """
            SELECT visit_id, bdm_code, visit_date, check_in, duration_mins,
                   purpose, remarks, anomaly_flags, is_flagged, source
            FROM visits
            WHERE outlet_code = ?
            ORDER BY visit_date DESC, check_in DESC
            LIMIT 10
            """,
            (code,),
        ).fetchall()

        cluster_peers = []
        if outlet_dict.get("shared_cluster_id"):
            peers = conn.execute(
                """
                SELECT outlet_code, outlet_name, outlet_type, owner_name, latest_month_value, status_flag
                FROM outlets
                WHERE shared_cluster_id = ?
                ORDER BY outlet_code
                """,
                (outlet_dict["shared_cluster_id"],),
            ).fetchall()
            cluster_peers = dict_rows(peers)

        checklist = CHECKLISTS.get(
            outlet_dict.get("outlet_type"), CHECKLISTS["General Trade"]
        )

        return {
            "outlet": outlet_dict,
            "billing_history": dict_rows(billing),
            "recent_visits": dict_rows(visits),
            "checklist": checklist,
            "cluster_peers": cluster_peers,
        }
    finally:
        conn.close()


@app.post("/api/visits")
def create_visit(payload: VisitCreate, user: dict = Depends(require_user)):
    """Record a new BDM visit with automatic anomaly & shared-cluster verification."""
    bdm_code = payload.bdm_code.strip().upper()
    if user["role"] == "bdm" and bdm_code != user["bdm_code"]:
        raise HTTPException(status_code=403, detail="You can only log visits for your own BDM code.")

    conn = get_conn()
    try:
        outlet_code = payload.outlet_code.strip().upper()

        outlet = conn.execute(
            "SELECT outlet_code, shared_cluster_id, assigned_bdm_code FROM outlets WHERE outlet_code = ?",
            (outlet_code,),
        ).fetchone()
        if not outlet:
            raise HTTPException(status_code=404, detail=f"Outlet {outlet_code} not found")

        if user["role"] == "bdm" and outlet["assigned_bdm_code"] != user["bdm_code"]:
            raise HTTPException(status_code=403, detail="You can only log visits for outlets in your own territory.")

        now = datetime.now()
        visit_date = now.strftime("%Y-%m-%d")
        check_in = now.strftime("%H:%M")
        visit_id = f"APP-{now.strftime('%Y%m%d%H%M%S')}"

        flags = []
        if outlet["shared_cluster_id"] and not payload.cluster_confirmed:
            flags.append("shared_cluster_unverified")

        # Rapid-fire check: compare with the BDM's most recent app visit today
        last = conn.execute(
            """
            SELECT visit_date, check_in FROM visits
            WHERE bdm_code = ? AND visit_date = ? AND check_in IS NOT NULL
            ORDER BY check_in DESC LIMIT 1
            """,
            (bdm_code, visit_date),
        ).fetchone()
        if last:
            try:
                last_dt = datetime.strptime(f"{last['visit_date']} {last['check_in']}", "%Y-%m-%d %H:%M")
                if (now - last_dt).total_seconds() < 300:
                    flags.append("rapid_fire")
            except ValueError:
                pass

        anomaly_str = ",".join(flags)
        is_flagged = 1 if flags else 0

        checklist_note = ""
        if payload.checklist_completed:
            checklist_note = f"Checklist ({len(payload.checklist_completed)}/5): " + "; ".join(payload.checklist_completed)
        combined_remarks = " | ".join(
            part for part in [payload.outcome, checklist_note, (payload.remarks or "").strip()] if part
        )

        conn.execute(
            """
            INSERT INTO visits (
                visit_id, bdm_code, outlet_code, visit_date, check_in,
                duration_mins, purpose, remarks, source, cluster_confirmed,
                anomaly_flags, is_flagged
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                visit_id,
                bdm_code,
                outlet_code,
                visit_date,
                check_in,
                payload.duration_mins,
                payload.purpose,
                combined_remarks,
                "fieldbeat_app",
                1 if payload.cluster_confirmed else 0,
                anomaly_str,
                is_flagged,
            ),
        )
        conn.commit()

        return {
            "visit_id": visit_id,
            "visit_date": visit_date,
            "check_in": check_in,
            "is_flagged": bool(is_flagged),
            "anomaly_flags": flags,
        }
    finally:
        conn.close()


@app.get("/api/manager/overview")
def manager_overview(user: dict = Depends(require_manager)):
    """High-level territory health and visit trust summary for head office."""
    conn = get_conn()
    try:
        outlets_summary = conn.execute(
            """
            SELECT status_flag, COUNT(*) AS count, ROUND(SUM(total_value_6m), 0) AS value_6m
            FROM outlets
            GROUP BY status_flag
            """
        ).fetchall()

        visit_totals = conn.execute(
            """
            SELECT COUNT(*) AS total_visits,
                   SUM(is_flagged) AS flagged_visits,
                   SUM(CASE WHEN source = 'fieldbeat_app' THEN 1 ELSE 0 END) AS app_visits
            FROM visits
            """
        ).fetchone()

        bdm_stats = conn.execute(
            """
            SELECT b.bdm_code, b.name, b.territory,
                   COUNT(v.visit_id) AS total_visits,
                   SUM(COALESCE(v.is_flagged, 0)) AS flagged_visits
            FROM bdms b
            LEFT JOIN visits v ON v.bdm_code = b.bdm_code
            GROUP BY b.bdm_code
            ORDER BY flagged_visits DESC
            """
        ).fetchall()

        quiet_recovery = conn.execute(
            """
            SELECT o.outlet_code, o.outlet_name, o.town, o.outlet_type,
                   o.total_value_6m, o.last_billed_month, o.priority_score,
                   o.assigned_bdm_code,
                   (SELECT MAX(v.visit_date) FROM visits v WHERE v.outlet_code = o.outlet_code) AS last_visit_date
            FROM outlets o
            WHERE o.status_flag = 'Quiet'
            ORDER BY o.total_value_6m DESC
            LIMIT 25
            """
        ).fetchall()
        follow_ups = conn.execute(
            """
            SELECT v.visit_id, v.bdm_code, b.name AS bdm_name, v.outlet_code,
                   o.outlet_name, o.town, v.visit_date, v.check_in,
                   v.purpose, v.remarks, v.source
            FROM visits v
            LEFT JOIN bdms b ON b.bdm_code = v.bdm_code
            LEFT JOIN outlets o ON o.outlet_code = v.outlet_code
            WHERE v.remarks LIKE '%Follow-up Needed%'
               OR v.remarks LIKE '%Owner Unavailable%'
               OR v.purpose = 'Issue resolution'
            ORDER BY v.visit_date DESC, v.check_in DESC
            LIMIT 25
            """
        ).fetchall()
        return {
            "outlets_by_status": dict_rows(outlets_summary),
            "visits_summary": dict(visit_totals),
            "bdm_trust_stats": dict_rows(bdm_stats),
            "top_quiet_recovery": dict_rows(quiet_recovery),
            "follow_ups": dict_rows(follow_ups),
        }
    finally:
        conn.close()


@app.get("/api/manager/anomalies")
def manager_anomalies(
    bdm_code: Optional[str] = None,
    flag: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
    user: dict = Depends(require_manager),
):
    """Filterable list of flagged / low-trust visits."""
    conn = get_conn()
    try:
        clauses = ["v.is_flagged = 1"]
        params = []
        if bdm_code:
            clauses.append("v.bdm_code = ?")
            params.append(bdm_code.strip().upper())
        if flag:
            clauses.append("v.anomaly_flags LIKE ?")
            params.append(f"%{flag.strip()}%")
        params.append(limit)

        rows = conn.execute(
            f"""
            SELECT v.visit_id, v.bdm_code, b.name AS bdm_name, v.outlet_code,
                   o.outlet_name, o.town, v.visit_date, v.check_in,
                   v.duration_mins, v.purpose, v.anomaly_flags, v.source
            FROM visits v
            LEFT JOIN bdms b ON b.bdm_code = v.bdm_code
            LEFT JOIN outlets o ON o.outlet_code = v.outlet_code
            WHERE {' AND '.join(clauses)}
            ORDER BY v.visit_date DESC, v.check_in DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return dict_rows(rows)
    finally:
        conn.close()