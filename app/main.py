import os
import sys
import json
import webview
import threading
import requests
import time
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
import uvicorn
from pathlib import Path

# --- Helper for PyInstaller ---
def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        # Use the directory of the current script as the base
        base_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    
    path = os.path.join(base_path, relative_path)
    if not os.path.exists(path):
        # Fallback to current working directory if not found
        path = os.path.join(os.path.abspath("."), relative_path)
    return path

# --- Persistent Storage ---
STORAGE_FILE = os.path.join(str(Path.home()), ".scholarly_lens_premium.json")
# New Structure: collections is now a list of {name: str, papers: list}
app_data = {"history": [], "collections": []}

def load_db():
    global app_data
    if os.path.exists(STORAGE_FILE):
        try:
            with open(STORAGE_FILE, 'r') as f:
                loaded = json.load(f)
                # Migration check: if collections is a list of papers instead of groups
                if "collections" in loaded and len(loaded["collections"]) > 0:
                    first = loaded["collections"][0]
                    if "name" not in first:
                        # Convert old format to a default group
                        loaded["collections"] = [{"name": "Legacy Collection", "papers": loaded["collections"]}]
                app_data.update(loaded)
        except: pass

def save_db():
    try:
        with open(STORAGE_FILE, 'w') as f:
            json.dump(app_data, f)
    except: pass

load_db()

# --- Server ---
app = FastAPI()
templates = Jinja2Templates(directory=resource_path("app/templates"))

# Load Journal DB
JOURNAL_DB = {}
DB_PATH = resource_path("app/data/journal_db.json")
if os.path.exists(DB_PATH):
    try:
        with open(DB_PATH, 'r', encoding='utf-8') as f:
            JOURNAL_DB = json.load(f)
        print(f"Loaded {len(JOURNAL_DB)} journals from {DB_PATH}")
    except Exception as e:
        print(f"Failed to load journal DB: {e}")

# Pre-calculate normalized keys only when needed
NORMALIZED_DB = {}
_is_ready = False

def init_db_on_demand():
    global NORMALIZED_DB, _is_ready, JOURNAL_DB
    if _is_ready: return
    
    # Load JSON only when needed if not already loaded
    if not JOURNAL_DB:
        DB_PATH = resource_path("app/data/journal_db.json")
        if os.path.exists(DB_PATH):
            with open(DB_PATH, 'r', encoding='utf-8') as f:
                JOURNAL_DB = json.load(f)
    
    if JOURNAL_DB:
        print("Initializing journal database on demand...")
        NORMALIZED_DB = {k.replace(".", "").replace("&", "AND").upper(): v for k, v in JOURNAL_DB.items()}
        _is_ready = True
        print("Database ready.")

def get_rank(name):
    if not _is_ready: return "Q?" # Fallback before DB is ready
    n = str(name).strip().upper().replace(".", "").replace("&", "AND")
    if n in NORMALIZED_DB: return NORMALIZED_DB[n]
    if len(n) > 5:
        for k, v in NORMALIZED_DB.items():
            if len(k) > 5 and (n in k or k in n): return v
    return "Q?"

# ... (JsApi and endpoints)

@app.post("/api/search")
def do_search(data: dict):
    # Ensure DB is ready before search
    if not _is_ready:
        init_db_on_demand()
    
    topic = data.get("topic", "")
    # ... (rest of search logic)

# --- Native API for pywebview ---
class JsApi:
    def save_bib_file(self, content, filename):
        """Opens a native save file dialog to download the BIB file"""
        try:
            if not webview.windows: return False
            active_window = webview.windows[0]
            result = active_window.create_file_dialog(
                webview.SAVE_DIALOG, 
                directory=os.path.join(os.path.expanduser("~"), "Downloads"), 
                save_filename=filename
            )
            if result:
                save_path = result[0] if isinstance(result, (list, tuple)) else result
                if save_path:
                    with open(save_path, 'w', encoding='utf-8') as f:
                        f.write(content)
                    return True
        except Exception as e:
            print(f"Save dialog error: {e}")
        return False

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/api/init")
async def get_init():
    # Just return data, don't start threads here
    return {**app_data, "db_size": len(JOURNAL_DB), "ready": len(NORMALIZED_DB) > 0}

@app.post("/api/search")
def do_search(data: dict):
    # Ensure DB is ready before search
    if not _is_ready:
        init_db_on_demand()
    
    topic = data.get("topic", "")
    max_p = int(data.get("max_papers", 30))
    if max_p > 100: max_p = 100 # Safety cap
    
    q_filter = data.get("quartile", "Q1 & Q2")
    start_y = data.get("start_year")
    end_y = data.get("end_year")
    
    if topic:
        app_data['history'] = [h for h in app_data['history'] if h['q'] != topic]
        app_data['history'].insert(0, {"q": topic, "t": time.strftime("%H:%M")})
        app_data['history'] = app_data['history'][:10]
        save_db()

    # Build params for OpenAlex
    url = "https://api.openalex.org/works"
    filters = []
    if start_y and end_y: filters.append(f"publication_year:{start_y}-{end_y}")
    elif start_y: filters.append(f"publication_year:>{start_y}")
    
    # We fetch more if user wants more, to allow for quartile filtering
    params = {
        "search": topic, 
        "per_page": 200 if max_p > 50 else 100, 
        "select": "id,title,publication_year,primary_location,authorships,doi"
    }
    if filters: params["filter"] = ",".join(filters)
    
    headers = {"User-Agent": "ScholarlyLens/1.0 (Academic Research Tool; mailto:support@scholarlylens.app)"}
    
    raw = []
    # Simplified request without blocking sleep
    try:
        r = requests.get(url, params=params, headers=headers, timeout=15)
        if r.status_code == 200:
            raw = r.json().get("results", [])
    except: pass

    if not raw: return {"papers": [], "message": "No results from OpenAlex", "topic": topic}

    results = []
    for w in raw:
        if len(results) >= max_p: break
        loc = w.get("primary_location")
        venue = (loc.get("source") or {}).get("display_name") if loc else "Unknown Venue"
        rank = get_rank(venue)
        
        venue_upper = str(venue).upper()
        if any(t in venue_upper for t in ["NATURE", "SCIENCE", "CELL", "IEEE", "LANCET", "ACM", "PNAS"]) and rank == "Q?":
            rank = "Q1"

        match = (q_filter == "All") or (q_filter == "Q1 Only" and rank == "Q1") or (q_filter == "Q1 & Q2" and rank in ["Q1", "Q2"])
        
        if match:
            author_list = w.get("authorships", [])
            author = author_list[0]["author"]["display_name"] if author_list else "Unknown"
            raw_doi = w.get("doi") or ""
            results.append({
                "id": w.get("id"), "title": w.get("title"), "year": w.get("publication_year"),
                "author": author, "journal": venue, "quartile": rank,
                "doi": raw_doi.replace("https://doi.org/", "")
            })
    
    return {"papers": results, "total_found": len(raw), "topic": topic}

@app.post("/api/collect_group")
def do_collect_group(data: dict):
    name = data.get("name", "Unnamed Collection")
    papers = data.get("papers", [])
    if papers:
        app_data['collections'].insert(0, {"name": name, "papers": papers, "time": time.strftime("%Y-%m-%d %H:%M")})
        save_db()
    return {"ok": True}

@app.post("/api/delete_collection")
def do_delete(data: dict):
    idx = data.get("index")
    if idx is not None and 0 <= idx < len(app_data['collections']):
        app_data['collections'].pop(idx)
        save_db()
    return {"ok": True}

@app.post("/api/export")
def do_export(data: dict):
    papers = data.get("papers", [])
    bibs = []
    for p in papers:
        title = p.get("title", "No Title").replace("{", "").replace("}", "")
        author = p.get("author", "Unknown Author")
        key = "".join(filter(str.isalnum, (author.split()[-1] if author else "Paper") + str(p.get("year", "2024"))))
        bib = f"@article{{{key},\n  title = {{{title}}},\n  author = {{{author}}},\n  journal = {{{p.get('journal', 'Unknown')}}},\n  year = {{{p.get('year', '2024')}}},\n  doi = {{{p.get('doi', '')}}}\n}}"
        bibs.append(bib)
    return {"bib": "\n\n".join(bibs)}

def run_srv():
    # Remove background threads entirely from start
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="error")

def focus_hacks(window):
    """Force focus twice to ensure macOS activates the window for input"""
    time.sleep(1.0)
    try: window.focus()
    except: pass
    time.sleep(2.0)
    try: window.focus()
    except: pass

if __name__ == "__main__":
    api = JsApi()
    threading.Thread(target=run_srv, daemon=True).start()
    window = webview.create_window(
        'The Scholarly Lens Premium', 
        'http://127.0.0.1:8000', 
        js_api=api,
        width=1280, 
        height=850
    )
    # Start focus helper
    threading.Thread(target=focus_hacks, args=(window,), daemon=True).start()
    webview.start()
