import pandas as pd
import numpy as np
from pathlib import Path

DATA_DIR = Path(".")
FILES = {
    "outlets": DATA_DIR / "outlets.csv",
    "billing": DATA_DIR / "billing-monthly.csv",
    "visits": DATA_DIR / "visit-log.csv",
    "bdms": DATA_DIR / "bdms.csv",
}

def find_col(df, candidates):
    """Return the first matching column name (case-insensitive) or None."""
    lower_map = {c.lower().strip(): c for c in df.columns}
    for cand in candidates:
        if cand in lower_map:
            return lower_map[cand]
    for col_low, orig in lower_map.items():
        if any(cand in col_low for cand in candidates):
            return orig
    return None

def print_header(title):
    print("\n" + "=" * 60)
    print(f" {title}")
    print("=" * 60)

dfs = {}
for name, path in FILES.items():
    if not path.exists():
        print(f"[MISSING] {path} not found.")
        continue
    df = pd.read_csv(path)
    dfs[name] = df
    print_header(f"{name.upper()} ({path.name}) — {len(df)} rows x {len(df.columns)} cols")
    print("Columns:", list(df.columns))
    nulls = df.isna().sum()
    nulls = nulls[nulls > 0]
    print("Nulls:\n" + (nulls.to_string() if not nulls.empty else "  None"))
    print(f"Exact duplicate rows: {df.duplicated().sum()}")
    print("\nSample (first 3 rows):")
    print(df.head(3).to_string(index=False))

# 1. OUTLETS: Types, cities, and shared/close GPS coordinates
if "outlets" in dfs:
    print_header("OUTLETS DEEP DIVE")
    o = dfs["outlets"]
    oid = find_col(o, ["outlet_id", "store_id", "shop_id", "id"])
    otype = find_col(o, ["outlet_type", "type", "tier", "category", "segment"])
    city = find_col(o, ["city", "town", "district", "territory"])
    lat = find_col(o, ["lat", "latitude"])
    lng = find_col(o, ["lng", "lon", "longitude"])

    if oid:
        print(f"Unique {oid}: {o[oid].nunique()} (dupes: {o[oid].duplicated().sum()})")
    if otype:
        print(f"\nOutlet types ({otype}):\n{o[otype].value_counts(dropna=False).to_string()}")
    if city:
        print(f"\nTop 10 cities/territories ({city}):\n{o[city].value_counts(dropna=False).head(10).to_string()}")

    if lat and lng:
        coords = o.dropna(subset=[lat, lng]).copy()
        # Round to 4 decimals (~11m) to catch outlets sharing a wall / building
        coords["_lat_r"] = pd.to_numeric(coords[lat], errors="coerce").round(4)
        coords["_lng_r"] = pd.to_numeric(coords[lng], errors="coerce").round(4)
        shared = coords.groupby(["_lat_r", "_lng_r"]).size()
        shared = shared[shared > 1].sort_values(ascending=False)
        print(f"\nShared coordinate clusters (within ~11m): {len(shared)}")
        if not shared.empty:
            print(shared.head(10).to_string())
            if city:
                print("\nCities with shared-wall clusters:")
                cluster_keys = set(shared.index)
                flagged = coords[coords.apply(lambda r: (r["_lat_r"], r["_lng_r"]) in cluster_keys, axis=1)]
                print(flagged[city].value_counts().head(10).to_string())
    else:
        print("\n[INFO] No lat/lng columns detected in outlets.csv.")

# 2. BILLING: Active vs quiet outlets
if "billing" in dfs:
    print_header("BILLING DEEP DIVE")
    b = dfs["billing"]
    b_oid = find_col(b, ["outlet_id", "store_id", "shop_id"])
    b_month = find_col(b, ["month", "period", "date", "billing_month"])
    b_amt = find_col(b, ["amount", "revenue", "value", "billing", "sales", "total"])

    if b_month:
        print(f"Unique months ({b_month}): {sorted(b[b_month].dropna().astype(str).unique())}")
    if b_amt:
        b["_amt"] = pd.to_numeric(b[b_amt], errors="coerce")
        print(f"Amount stats: min={b['_amt'].min()}, median={b['_amt'].median()}, max={b['_amt'].max()}, zeros={(b['_amt'] == 0).sum()}")
    if b_oid and b_month:
        active_per_month = b[b["_amt"] > 0].groupby(b_month)[b_oid].nunique() if b_amt else b.groupby(b_month)[b_oid].nunique()
        print(f"\nUnique active outlets per month:\n{active_per_month.to_string()}")

# 3. VISITS: Suspicious patterns (timestamps, rapid-fire, batching, GPS)
if "visits" in dfs:
    print_header("VISIT LOG SUSPICIOUS PATTERNS")
    v = dfs["visits"]
    v_oid = find_col(v, ["outlet_id", "store_id", "shop_id"])
    v_bdm = find_col(v, ["bdm_id", "bdm", "rep_id", "user_id"])
    v_time = find_col(v, ["timestamp", "check_in", "visit_time", "visited_at", "datetime", "date"])
    v_lat = find_col(v, ["lat", "latitude"])
    v_lng = find_col(v, ["lng", "lon", "longitude"])

    if v_bdm:
        print(f"Visits per BDM ({v_bdm}):\n{v[v_bdm].value_counts(dropna=False).to_string()}")

    if "outlets" in dfs and v_oid:
        o_oid = find_col(dfs["outlets"], ["outlet_id", "store_id", "shop_id", "id"])
        if o_oid:
            unknown = set(v[v_oid].dropna()) - set(dfs["outlets"][o_oid].dropna())
            print(f"\nVisit outlet_ids NOT in outlets.csv: {len(unknown)}")

    if v_time:
        dt = pd.to_datetime(v[v_time], errors="coerce")
        print(f"\nUnparseable timestamps: {dt.isna().sum()} / {len(v)}")
        valid_dt = dt.dropna()
        if not valid_dt.empty:
            print(f"Date range: {valid_dt.min()} to {valid_dt.max()}")
            # Check for end-of-day batch logging
            print("\nVisits by hour of day (look for big spikes like 6-9 PM):")
            print(valid_dt.dt.hour.value_counts().sort_index().to_string())

            # Check for rapid-fire visits by same BDM (< 5 minutes apart)
            if v_bdm:
                tmp = v[[v_bdm]].copy()
                tmp["_dt"] = dt
                tmp = tmp.dropna().sort_values([v_bdm, "_dt"])
                tmp["_gap_min"] = tmp.groupby(v_bdm)["_dt"].diff().dt.total_seconds() / 60.0
                rapid = tmp[tmp["_gap_min"] < 5]
                print(f"\nRapid-fire visits (<5 min apart by same BDM): {len(rapid)}")
                if not rapid.empty:
                    print(rapid[v_bdm].value_counts().head(10).to_string())

    if v_lat and v_lng:
        dup_coords = v.dropna(subset=[v_lat, v_lng]).duplicated(subset=[v_lat, v_lng]).sum()
        print(f"\nVisits with exact duplicate lat/lng: {dup_coords}")

print("\nDone.")