# AI Usage

I planned and designed FieldBeat myself, checked the data, made the security decisions, and tested everything. I used AI tools only to write boilerplate code faster and help with repetitive edits.

## Tools I Used

- **Gemini:** Helped brainstorm edge cases, plan the structure, and polish my docs.
- **VS Code Codex:** Helped write and update code faster across `seed.py`, `main.py`, and `index.html`.

## How I Used Them

- **I decided:** how the BDM workflow should work, how to clean the 4 CSV files, the 5 visit-trust rules, shared-wall clustering, login rules (no public signup, BDMs only see their own shops), and all final testing.
- **AI helped with:** writing repetitive FastAPI routes, Tailwind layout code in `index.html`, and quick edits I asked for.

## Mistakes AI Made (and How I Caught Them)

### 1. Wrong field name for "Last visit"
- **Problem:** In `index.html`, AI tried to read `brief.outlet.last_visit_date`, which didn't exist. The real date was inside `brief.recent_visits[0].visit_date`.
- **How I fixed it:** The date showed up blank when I tested a shop in the browser. I checked the API response in DevTools, saw the mismatch, and fixed the line.

### 2. Missing login protection in an early draft
- **Problem:** The first backend draft didn't require login tokens on every route or stop one BDM from seeing another BDM's shops.
- **How I fixed it:** I reviewed the routes myself, added `require_user` and `require_manager` checks everywhere, and tested `401`/`403` errors by logging in as `BDM001` and `manager`.

### 3. Extra closing bracket (`});`)
- **Problem:** After an edit in `index.html`, AI left an extra `});` in the script, which broke button clicks.
- **How I fixed it:** I saw the error in the browser Console, removed the extra `});`, and tested the form again.