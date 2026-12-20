import pandas as pd

outlets = pd.read_csv("outlets.csv")
billing = pd.read_csv("billing-monthly.csv")
visits = pd.read_csv("visit-log.csv")
bdms = pd.read_csv("bdms.csv")

# Clean Outlet Codes just in case of spaces
for df in [outlets, billing, visits]:
    df["Outlet Code"] = df["Outlet Code"].astype(str).str.strip().str.upper()

print("=== 1. OUTLETS MISSING FROM OTHER TABLES ===")
all_outlets = set(outlets["Outlet Code"])
billed_outlets = set(billing["Outlet Code"])
visited_outlets = set(visits["Outlet Code"])

print(f"Total outlets in master: {len(all_outlets)}")
print(f"Outlets with ZERO billing rows (all 6 months): {len(all_outlets - billed_outlets)}")
print(f"Outlets with ZERO visits (all 3 months): {len(all_outlets - visited_outlets)}")
print(f"Outlets neither billed nor visited: {len(all_outlets - billed_outlets - visited_outlets)}")

print("\n=== 2. ORPHAN CODES (IN BILLING/VISITS BUT MISSING IN MASTER) ===")
print(f"Billing codes NOT in outlets.csv: {len(billed_outlets - all_outlets)}")
print(f"Visit codes NOT in outlets.csv: {len(visited_outlets - all_outlets)}")
print(f"Visit BDM codes NOT in bdms.csv: {len(set(visits['BDM Code'].dropna()) - set(bdms['BDM Code'].dropna()))}")

print("\n=== 3. HIDDEN MISSING VALUES (empty strings, '-', 'N/A', 'nan') ===")
for name, df in [("outlets", outlets), ("billing", billing), ("visits", visits), ("bdms", bdms)]:
    bad = {}
    for col in df.select_dtypes(include="object").columns:
        vals = df[col].astype(str).str.strip().str.lower()
        count = vals.isin(["", "-", "--", "na", "n/a", "none", "null", "unknown", "0"]).sum()
        if count > 0:
            bad[col] = count
    if bad:
        print(f"{name}: {bad}")

print("\n=== 4. EXACT MISSING CHECK ON VISIT DATE + CHECK IN ===")
visits["Visit Date Clean"] = pd.to_datetime(visits["Visit Date"], format="mixed", dayfirst=True, errors="coerce")
print(f"Unparseable Visit Dates (even with mixed format): {visits['Visit Date Clean'].isna().sum()}")
print(f"Parsed Visit Date range: {visits['Visit Date Clean'].min()} to {visits['Visit Date Clean'].max()}")
print(f"Missing Check In time: {visits['Check In'].isna().sum()}")
print(f"Missing Duration (mins): {visits['Duration (mins)'].isna().sum()}")
print(f"Missing Purpose: {visits['Purpose'].isna().sum()}")
print(f"Missing Remarks: {visits['Remarks'].isna().sum()}")