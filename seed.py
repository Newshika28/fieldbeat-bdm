import re
import sqlite3
from pathlib import Path
import pandas as pd

DATA_DIR = Path(".")
DB_PATH = DATA_DIR / "fieldbeat.db"

TOWN_ALIASES = {
    "madras": "Chennai",
    "trichy": "Tiruchirappalli",
}

def clean_town(val) -> str:
    if pd.isna(val):
        return "Unknown"
    s = str(val).strip()
    if not s:
        return "Unknown"
    return TOWN_ALIASES.get(s.lower(), s.title())

def clean_phone(val) -> str | None:
    if pd.isna(val):
        return None
    s = re.sub(r"\D", "", str(val))  # strip hyphens, spaces, etc.
    if len(s) < 10:
        return None
    return s[-10:]

def clean_credit_days(val) -> int:
    if pd.isna(val):
        return 0
    s = str(val).strip().lower()
    if s in ("", "cod", "-", "--", "na", "n/a", "none", "null"):
        return 0
    m = re.search(r"\d+", s)
    return int(m.group()) if m else 0

def parse_mixed_date(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, format="mixed", dayfirst=True, errors="coerce")

def build_database():
    # 1. Load raw CSVs
    bdms = pd.read_csv(DATA_DIR / "bdms.csv")
    outlets = pd.read_csv(DATA_DIR / "outlets.csv")
    billing = pd.read_csv(DATA_DIR / "billing-monthly.csv")
    visits = pd.read_csv(DATA_DIR / "visit-log.csv")

    # 2. Clean BDMs
    bdms_clean = pd.DataFrame({
        "bdm_code": bdms["BDM Code"].astype(str).str.strip().str.upper(),
        "name": bdms["Name"].astype(str).str.strip(),
        "territory": bdms["Territory"].apply(clean_town),
        "phone": bdms["Phone"].apply(clean_phone),
        "joined": parse_mixed_date(bdms["Joined"]).dt.strftime("%Y-%m-%d"),
    })

    # 3. Clean Billing
    billing_clean = pd.DataFrame({
        "outlet_code": billing["Outlet Code"].astype(str).str.strip().str.upper(),
        "month": billing["Month"].astype(str).str.strip(),
        "units": pd.to_numeric(billing["Units"], errors="coerce").fillna(0).astype(int),
        "value": pd.to_numeric(billing["Value"], errors="coerce").fillna(0.0),
    })

    # Aggregate billing metrics per outlet
    months_sorted = sorted(billing_clean["month"].unique())
    latest_month = months_sorted[-1] if months_sorted else None
    prev_month = months_sorted[-2] if len(months_sorted) >= 2 else None

    b_agg = billing_clean.groupby("outlet_code").agg(
        total_value_6m=("value", "sum"),
        total_units_6m=("units", "sum"),
        active_months=("value", lambda s: int((s > 0).sum())),
        last_billed_month=("month", "max"),
    ).reset_index()

    if latest_month:
        latest_val = (
            billing_clean[billing_clean["month"] == latest_month]
            .set_index("outlet_code")["value"]
            .rename("latest_month_value")
        )
        b_agg = b_agg.merge(latest_val, on="outlet_code", how="left")
    else:
        b_agg["latest_month_value"] = 0.0

    if prev_month:
        prev_val = (
            billing_clean[billing_clean["month"] == prev_month]
            .set_index("outlet_code")["value"]
            .rename("prev_month_value")
        )
        b_agg = b_agg.merge(prev_val, on="outlet_code", how="left")
    else:
        b_agg["prev_month_value"] = 0.0

    b_agg["latest_month_value"] = b_agg["latest_month_value"].fillna(0.0)
    b_agg["prev_month_value"] = b_agg["prev_month_value"].fillna(0.0)

    # 4. Clean Outlets
    o = pd.DataFrame({
        "outlet_code": outlets["Outlet Code"].astype(str).str.strip().str.upper(),
        "outlet_name": outlets["Outlet Name"].fillna("Unnamed Outlet").astype(str).str.strip(),
        "outlet_type": outlets["Type"].fillna("General Trade").astype(str).str.strip(),
        "town": outlets["Town"].apply(clean_town),
        "owner_name": outlets["Owner Name"].fillna("Unknown").astype(str).str.strip(),
        "phone": outlets["Phone"].apply(clean_phone),
        "onboarded": parse_mixed_date(outlets["Onboarded"]).dt.strftime("%Y-%m-%d"),
        "credit_days": outlets["Credit Days"].apply(clean_credit_days),
        "latitude": pd.to_numeric(outlets["Latitude"], errors="coerce"),
        "longitude": pd.to_numeric(outlets["Longitude"], errors="coerce"),
        "raw_status": outlets["Status"].fillna("Unknown").astype(str).str.strip().str.title(),
    })

    # Detect shared-wall coordinate clusters (rounded to 4 decimals ~11m)
    o["gps_missing"] = o["latitude"].isna() | o["longitude"].isna()
    lat_r = o["latitude"].round(4)
    lng_r = o["longitude"].round(4)
    coord_key = lat_r.astype(str) + "," + lng_r.astype(str)
    cluster_counts = coord_key[~o["gps_missing"]].value_counts()
    shared_keys = set(cluster_counts[cluster_counts > 1].index)

    cluster_id_map = {k: f"CL-{i+1:02d}" for i, k in enumerate(sorted(shared_keys))}
    o["shared_cluster_id"] = [
        cluster_id_map.get(k) if not miss else None
        for k, miss in zip(coord_key, o["gps_missing"])
    ]

    # Merge billing summary onto outlets
    o = o.merge(b_agg, on="outlet_code", how="left")
    for col in ["total_value_6m", "total_units_6m", "active_months", "latest_month_value", "prev_month_value"]:
        o[col] = o[col].fillna(0)

    # Derive status_flag & MoM change
    def derive_status(row):
        if row["total_value_6m"] == 0:
            return "Never Billed"
        if row["latest_month_value"] == 0:
            return "Quiet"
        return "Active"

    o["status_flag"] = o.apply(derive_status, axis=1)
    o["mom_change_pct"] = o.apply(
        lambda r: round(((r["latest_month_value"] - r["prev_month_value"]) / r["prev_month_value"]) * 100, 1)
        if r["prev_month_value"] > 0 else None,
        axis=1,
    )

    # Assign simple explainable priority_score (0–100) + priority_reason
    def score_outlet(row):
        score = 0
        reasons = []
        if row["status_flag"] == "Quiet" and row["total_value_6m"] > 0:
            score += 45
            reasons.append("Quiet (has past billing)")
        elif row["status_flag"] == "Never Billed":
            score += 20
            reasons.append("Zero billing (6m)")
        if row["mom_change_pct"] is not None and row["mom_change_pct"] <= -30:
            score += 25
            reasons.append(f"MoM drop {row['mom_change_pct']}%")
        if row["total_value_6m"] >= 1_500_000:
            score += 20
            reasons.append("High value")
        elif row["total_value_6m"] >= 500_000:
            score += 10
        if row["shared_cluster_id"]:
            score += 5
            reasons.append("Shared wall")
        if row["gps_missing"]:
            score += 5
            reasons.append("Missing GPS")
        return min(score, 100), " · ".join(reasons) if reasons else "Routine"

    scores = o.apply(score_outlet, axis=1)
    o["priority_score"] = [s[0] for s in scores]
    o["priority_reason"] = [s[1] for s in scores]

    # Map outlet -> BDM by territory (case-insensitive fallback)
    terr_to_bdm = dict(zip(bdms_clean["territory"].str.lower(), bdms_clean["bdm_code"]))
    o["assigned_bdm_code"] = o["town"].str.lower().map(terr_to_bdm)

    # 5. Clean Visits & Flag Anomalies
    v = pd.DataFrame({
        "visit_id": visits["Visit ID"].astype(str).str.strip(),
        "bdm_code": visits["BDM Code"].astype(str).str.strip().str.upper(),
        "outlet_code": visits["Outlet Code"].astype(str).str.strip().str.upper(),
        "visit_date": parse_mixed_date(visits["Visit Date"]).dt.strftime("%Y-%m-%d"),
        "check_in": visits["Check In"].where(visits["Check In"].notna(), None),
        "duration_mins": pd.to_numeric(visits["Duration (mins)"], errors="coerce"),
        "purpose": visits["Purpose"].where(visits["Purpose"].notna(), None),
        "remarks": visits["Remarks"].where(visits["Remarks"].notna(), None),
        "source": "historical_csv",
        "cluster_confirmed": 0,
    })

    # Build combined datetime for rapid-fire detection
    v["_dt"] = pd.to_datetime(
        v["visit_date"].fillna("") + " " + v["check_in"].fillna(""),
        errors="coerce",
    )
    v = v.sort_values(["bdm_code", "_dt"]).reset_index(drop=True)
    gap_mins = v.groupby("bdm_code")["_dt"].diff().dt.total_seconds() / 60.0

    shared_outlets = set(o.loc[o["shared_cluster_id"].notna(), "outlet_code"])

    def build_flags(idx, row):
        flags = []
        if pd.isna(row["check_in"]):
            flags.append("missing_check_in")
        if pd.isna(row["duration_mins"]):
            flags.append("missing_duration")
        if pd.isna(row["purpose"]):
            flags.append("missing_purpose")
        if pd.notna(gap_mins.iloc[idx]) and gap_mins.iloc[idx] < 5:
            flags.append("rapid_fire")
        if row["outlet_code"] in shared_outlets and row["cluster_confirmed"] == 0:
            flags.append("shared_cluster_unverified")
        return ",".join(flags) if flags else ""

    v["anomaly_flags"] = [build_flags(i, row) for i, row in v.iterrows()]
    v["is_flagged"] = (v["anomaly_flags"] != "").astype(int)
    v = v.drop(columns=["_dt"])

    # 6. Write to SQLite
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    bdms_clean.to_sql("bdms", conn, index=False)
    o.to_sql("outlets", conn, index=False)
    billing_clean.to_sql("billing", conn, index=False)
    v.to_sql("visits", conn, index=False)

    # Helpful indexes for fast API queries
    conn.execute("CREATE INDEX idx_outlets_bdm ON outlets(assigned_bdm_code)")
    conn.execute("CREATE INDEX idx_outlets_cluster ON outlets(shared_cluster_id)")
    conn.execute("CREATE INDEX idx_billing_outlet ON billing(outlet_code)")
    conn.execute("CREATE INDEX idx_visits_bdm ON visits(bdm_code)")
    conn.execute("CREATE INDEX idx_visits_outlet ON visits(outlet_code)")
    conn.commit()
    conn.close()

    print(f"Seeded {DB_PATH.name} successfully:")
    print(f"  BDMs:    {len(bdms_clean)}")
    print(f"  Outlets: {len(o)} ({o['status_flag'].value_counts().to_dict()})")
    print(f"  Shared-wall clusters: {len(cluster_id_map)} ({o['shared_cluster_id'].notna().sum()} outlets)")
    print(f"  Billing: {len(billing_clean)} rows")
    print(f"  Visits:  {len(v)} rows ({v['is_flagged'].sum()} flagged)")

if __name__ == "__main__":
    build_database()