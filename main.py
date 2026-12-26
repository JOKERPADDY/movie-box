import os
import time
import json
import hashlib
import requests
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, HTTPException, Query, Header, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import traceback

app = FastAPI(title="Nexastream / MovieBox Backend", version="1.0.0")

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=200,
        content={"error": str(exc), "type": type(exc).__name__, "traceback": traceback.format_exc()}
    )

@app.middleware("http")
async def catch_exceptions_middleware(request: Request, call_next):
    raw_path = request.scope.get("path", "")
    if raw_path.startswith("/api/index"):
        request.scope["path"] = raw_path[10:] or "/"
    elif raw_path.startswith("/api") and not raw_path.startswith("/api/v1"):
        request.scope["path"] = raw_path[4:] or "/"
    try:
        return await call_next(request)
    except Exception as exc:
        import traceback
        return JSONResponse(
            status_code=200,
            content={"error": str(exc), "type": type(exc).__name__, "traceback": traceback.format_exc()}
        )

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_TOKEN = os.getenv("API_TOKEN", "")

def verify_token(authorization: str = Header(default="")):
    if API_TOKEN:
        token = authorization.replace("Bearer ", "").strip()
        if token != API_TOKEN:
            raise HTTPException(status_code=401, detail="Unauthorized")
    return True

UPSTREAM_BASE = "https://themoviebox.xyz"
H5_API_BASE = "https://themoviebox.xyz/wefeed-h5api-bff"

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": f"{UPSTREAM_BASE}/",
    "X-Request-Lang": "en",
}

session = requests.Session()
session.headers.update(DEFAULT_HEADERS)

_guest_token_cache = {"token": None, "expires": 0}

def get_guest_token() -> str:
    now = time.time()
    if _guest_token_cache["token"] and _guest_token_cache["expires"] > now:
        return _guest_token_cache["token"]
    try:
        resp = session.get(
            f"{H5_API_BASE}/subject/trending",
            params={"page": 1, "perPage": 1, "host": "themoviebox.xyz"},
            timeout=10,
        )
        x_user = resp.headers.get("x-user")
        if x_user:
            token = json.loads(x_user).get("token")
            if token:
                _guest_token_cache["token"] = token
                _guest_token_cache["expires"] = now + 300
                return token
        token = session.cookies.get("token")
        if token:
            _guest_token_cache["token"] = token
            _guest_token_cache["expires"] = now + 300
            return token
    except Exception:
        pass
    return ""

def generate_client_token() -> str:
    ts = int(time.time())
    rev = str(ts)[::-1]
    md5_hash = hashlib.md5(rev.encode("utf-8")).hexdigest()
    return f"{ts},{md5_hash}"

def get_upstream_headers(path: str = "") -> dict:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": f"{UPSTREAM_BASE}/movies/{path}" if path else f"{UPSTREAM_BASE}/",
        "Accept": "application/json",
        "content-type": "application/json",
        "X-Request-Lang": "en",
        "X-Client-Info": json.dumps({"timezone": "Africa/Nairobi"}),
        "X-Client-Token": generate_client_token(),
        "x-fetc-url": "h5sec\u00a0",
        "x-fetch-thief": "everyday\u00a0",
    }
    token = get_guest_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers

def is_family_friendly(item: dict) -> bool:
    genre_str = (item.get("genre") or "").casefold()
    title_str = (item.get("title") or "").casefold()
    bad_keywords = [
        "adult", "erotica", "savita", "porn", "sex", "orgasm",
        "hentai", "uncensored", "ecchi", "seinen", "mature",
        "melty", "yamitsuki", "kowaremono", "mesudachi", "torokase",
        "inyouchuu", "shiranai", "nagachichi", "kaede", "suzu", "shoku",
        "brickleberry", "kengan ashura", "edition",
        "official video", "music video", "audio song", "lyrics",
        "kikuyu comedy", "full audio", "official audio"
    ]
    if any(b in title_str or b in genre_str for b in bad_keywords):
        return False
    if item.get("isPornographic") or item.get("webHighRisk"):
        return False
    return True

@app.get("/")
def root():
    return {"status": "ok", "service": "movie-box API"}

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/v1/test-live")
def test_live():
    return {"msg": "hello from v1"}

@app.get("/debug-upstream")
def debug_upstream():
    try:
        headers = get_upstream_headers()
        res = session.get(
            f"{H5_API_BASE}/subject/trending",
            params={"page": 1, "perPage": 1, "host": "themoviebox.xyz"},
            headers=headers,
            timeout=10,
        )
        return {
            "status": res.status_code,
            "headers": dict(res.headers),
            "body": res.text[:500]
        }
    except Exception as e:
        import traceback
        return {"error": str(e), "traceback": traceback.format_exc()}

@app.get("/debug-path/{anything:path}")
@app.get("/debug-path")
def debug_path(request: Request):
    return {
        "scope_path": request.scope.get("path"),
        "raw_url": str(request.url),
    }

@app.get("/v1/home")
def get_home(_ = Depends(verify_token)):
    try:
        res = session.get(f"{H5_API_BASE}/home", params={"host": "themoviebox.xyz"}, timeout=15)
        if res.status_code == 200:
            data = res.json().get("data", {})
            banners = []
            sections = []
            for item in data.get("operatingList") or []:
                if item.get("type") == "BANNER":
                    banners.extend(_browse_title(x["subject"]) for x in (item.get("banner") or {}).get("items") or [] if x.get("subject"))
                elif item.get("subjects"):
                    sec_items = [_browse_title(x) for x in item["subjects"] if is_family_friendly(x)]
                    if sec_items:
                        sections.append({
                            "title": item.get("title") or "Recommended",
                            "items": sec_items
                        })

            try:
                token = get_guest_token()
                headers = {"Authorization": f"Bearer {token}"} if token else {}

                trend_res = session.post(
                    f"{H5_API_BASE}/subject/search",
                    json={"keyword": "trending", "page": 1, "perPage": 12, "subjectType": 0},
                    headers=headers,
                    timeout=8,
                )
                if trend_res.status_code == 200:
                    trend_items = [_browse_title(x) for x in trend_res.json().get("data", {}).get("items", []) if is_family_friendly(x)]
                    if trend_items:
                        sections.insert(0, {"title": "Trending Today", "items": trend_items})

                kenyan_res = session.post(
                    f"{H5_API_BASE}/subject/search",
                    json={"keyword": "kenyan", "page": 1, "perPage": 12, "subjectType": 0},
                    headers=headers,
                    timeout=8,
                )
                if kenyan_res.status_code == 200:
                    kenyan_items = [_browse_title(x) for x in kenyan_res.json().get("data", {}).get("items", []) if is_family_friendly(x)]
                    if kenyan_items:
                        sections.insert(1 if len(sections) > 0 else 0, {"title": "Kenyan Movies & Series", "items": kenyan_items})
            except Exception:
                pass

            return {"banners": banners, "sections": sections}
    except Exception:
        pass
    return {"banners": [], "sections": []}

def _browse_title(raw: dict) -> dict:
    cover = raw.get("cover") or {}
    stills = raw.get("stills") or {}
    sid = str(raw.get("subjectId") or raw.get("id") or "")
    path = raw.get("detailPath") or raw.get("detail_path") or ""
    return {
        "id": sid,
        "detail_path": path,
        "kind": {1: "movie", 2: "series", 7: "short_series"}.get(raw.get("subjectType"), raw.get("kind", "other")),
        "title": raw.get("title") or "",
        "description": raw.get("description") or "",
        "release_date": raw.get("releaseDate") or None,
        "duration_seconds": raw.get("duration") or None,
        "genres": [value.strip() for value in (raw.get("genre") or "").split(",") if value.strip()],
        "poster_url": cover.get("url") or raw.get("poster_url"),
        "backdrop_url": stills.get("url") or raw.get("backdrop_url"),
        "country": raw.get("countryName") or None,
        "rating": raw.get("imdbRatingValue") or raw.get("rating"),
        "has_resource": bool(raw.get("hasResource") or raw.get("has_resource")),
        "subjectId": sid,
        "detailPath": path,
        "cover": cover,
        "stills": stills,
    }

@app.get("/v1/browse")
def get_browse(page: int = Query(default=1, ge=1), kind: str | None = None, tab: str | None = None, _ = Depends(verify_token)):
    if kind not in (None, "movie", "series", "short_series", "other"):
        raise HTTPException(status_code=422, detail="Invalid kind")
    if tab not in (None, "home", "movies", "midnight"):
        raise HTTPException(status_code=422, detail="Invalid tab")

    try:
        if kind == "short_series":
            response = session.post(
                f"{H5_API_BASE}/subject/filter",
                json={"channelId": 7, "page": page, "perPage": 18, "sort": "ForYou"},
                timeout=15,
            )
        else:
            selected_tab = tab or ("movies" if kind == "movie" else "home")
            params = {"page": page, "perPage": 18}
            tab_id = {"movies": 2, "midnight": 9}.get(selected_tab)
            if tab_id is not None:
                params["tabId"] = tab_id
            response = session.get(f"{H5_API_BASE}/subject/trending", params=params, timeout=15)
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail="Provider browse request failed") from exc

    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail="Provider browse request failed")
    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Provider returned invalid JSON") from exc
    if payload.get("code") != 0:
        raise HTTPException(status_code=502, detail="Provider rejected the browse request")

    data = payload.get("data") or {}
    raw_items = data.get("items") if kind == "short_series" else data.get("subjectList")
    items = [_browse_title(item) for item in raw_items or []]
    if kind:
        items = [item for item in items if item["kind"] == kind]
    pager = data.get("pager") or {}
    next_page = None
    if pager.get("hasMore"):
        try:
            next_page = int(pager.get("nextPage"))
        except (TypeError, ValueError):
            pass
    return {
        "items": items,
        "page": page,
        "next_page": next_page,
        "has_more": bool(pager.get("hasMore")),
    }

def _fetch_row_items(args):
    title, query, sub_type, page, headers, target_kind = args
    try:
        req_headers = dict(session.headers)
        if headers:
            req_headers.update(headers)
        res = session.post(
            f"{H5_API_BASE}/subject/search",
            json={"keyword": query, "page": page, "perPage": 12, "subjectType": 0},
            headers=req_headers,
            timeout=10,
        )
        if res.status_code == 200:
            data = res.json().get("data", {})
            sec_items = []
            for x in data.get("items", []):
                if is_family_friendly(x):
                    formatted = _browse_title(x)
                    if target_kind and formatted.get("kind") != target_kind:
                        continue
                    sec_items.append(formatted)
            if sec_items:
                return (title, sec_items)
    except Exception:
        pass
    return None

@app.get("/v1/catalog/{name}")
@app.get("/v1/collections/{name}")
def get_catalog(name: str, page: int = 1, genre: str = Query(default=""), _ = Depends(verify_token)):
    try:
        canonical = name.lower().strip()
        token = get_guest_token()
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        target_kind = None
        if canonical in ("movies", "movie"):
            target_kind = "movie"
            row_queries = [
                ("All", "trending movie", 0),
                ("Latest Movies", "latest movies", 0),
                ("Netflix Movies", "netflix movie", 0),
                ("Kenyan Movies", "kenyan movie", 0),
            ]
        elif canonical in ("series", "tv", "tvshows"):
            target_kind = "series"
            row_queries = [
                ("New Season & Episode", "new season", 0),
                ("NETFLIX", "netflix series", 0),
                ("Kenyan Series", "kenyan series", 0),
                ("Prime Video", "prime video series", 0),
            ]
        elif canonical == "kids":
            target_kind = None
            row_queries = [
                ("All", "kids animation", 0),
                ("Paw Patrol", "paw patrol", 0),
                ("Cartoon Series", "cartoon series", 0),
                ("Akili Kids", "akili kids", 0),
            ]
        elif canonical == "anime":
            target_kind = None
            row_queries = [
                ("All Anime", "anime series", 0),
                ("Anime Movies", "anime movie", 0),
                ("Japanese Anime", "japanese anime", 0),
                ("Dragon Ball", "dragon ball", 0),
            ]
        else:
            keyword = canonical if canonical != "animation" else "animation"
            row_queries = [(name.capitalize(), keyword, 0)]

        sections = []
        all_fetched = []
        for title, query, sub_type in row_queries:
            res = _fetch_row_items((title, query, sub_type, page, headers, target_kind))
            if res:
                t_title, sec_items = res
                sections.append({"title": t_title, "items": sec_items})
                all_fetched.extend(sec_items)

        genre_map = {}
        for item in all_fetched:
            for g in item.get("genres", []):
                if g not in ("General", "Movie", "Series", "Film"):
                    if g not in genre_map:
                        genre_map[g] = []
                    if not any(x.get("id") == item.get("id") for x in genre_map[g]):
                        genre_map[g].append(item)

        for g_name, g_items in genre_map.items():
            if len(g_items) >= 2 and len(sections) < 10:
                sections.append({"title": f"{g_name}", "items": g_items})

        return {
            "banners": [],
            "sections": sections
        }
    except Exception:
        return {"banners": [], "sections": []}

@app.get("/v1/search")
def get_search(q: str = Query(...), page: int = 1, _ = Depends(verify_token)):
    try:
        token = get_guest_token()
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        res = session.post(
            f"{H5_API_BASE}/subject/search",
            json={"keyword": q, "page": page, "perPage": 28, "subjectType": 0},
            headers=headers,
            timeout=15,
        )
        if res.status_code == 200:
            data = res.json().get("data", {})
            items = [x for x in data.get("items", []) if is_family_friendly(x)]
            return {"items": items, "next_page": data.get("next_page")}
    except Exception:
        pass
    return {"items": [], "next_page": None}

@app.get("/v1/search/suggestions")
def get_suggestions(q: str = Query(...), _ = Depends(verify_token)):
    try:
        token = get_guest_token()
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        res = session.post(
            f"{H5_API_BASE}/subject/search-suggest",
            json={"keyword": q, "perPage": 10},
            headers=headers,
            timeout=15,
        )
        if res.status_code == 200:
            items = res.json().get("data", {}).get("items", [])
            return [x["word"] for x in items if x.get("word")]
    except Exception:
        pass
    return []

@app.get("/v1/search/popular")
def get_popular(_ = Depends(verify_token)):
    try:
        res = session.get(
            f"{H5_API_BASE}/subject/everyone-search",
            params={"host": "themoviebox.xyz"},
            timeout=15,
        )
        if res.status_code == 200:
            items = res.json().get("data", {}).get("everyoneSearch", [])
            return [x["title"] for x in items if x.get("title")]
    except Exception:
        pass
    return []

@app.get("/v1/titles/{path:path}/recommendations")
def get_recommendations(path: str, page: int = 1, _ = Depends(verify_token)):
    try:
        headers = get_upstream_headers(path)
        detail_res = session.get(
            f"{H5_API_BASE}/detail",
            params={"detailPath": path},
            headers=headers,
            timeout=15,
        )
        if detail_res.status_code == 200:
            subject_id = detail_res.json().get("data", {}).get("subject", {}).get("subjectId")
            if subject_id:
                rec_res = session.get(
                    f"{H5_API_BASE}/subject/detail-rec",
                    params={"subjectId": subject_id, "page": page, "perPage": 12},
                    headers=headers,
                    timeout=15,
                )
                if rec_res.status_code == 200:
                    items = [x for x in rec_res.json().get("data", {}).get("items", []) if is_family_friendly(x)]
                    return {"items": items, "next_page": page + 1 if len(items) == 12 else None}
    except Exception:
        pass
    return {"items": [], "next_page": None}

@app.get("/v1/titles/{path:path}/playback")
def get_playback(path: str, season: int = 0, episode: int = 0, _ = Depends(verify_token)):
    try:
        headers = get_upstream_headers(path)
        subject_id = None
        resolved_path = path
        try:
            detail_res = session.get(
                f"{H5_API_BASE}/detail",
                params={"detailPath": path},
                headers=headers,
                timeout=3,
            )
            if detail_res.status_code == 200:
                subject_data = detail_res.json().get("data", {})
                subject_obj = subject_data.get("subject", {})
                subject_id = subject_obj.get("subjectId")
                resolved_path = subject_obj.get("detailPath") or path
        except Exception:
            pass

        play_res = session.get(
            f"{H5_API_BASE}/subject/play",
            params={
                "subjectId": subject_id or "",
                "se": season,
                "ep": episode,
                "detailPath": resolved_path,
                "streamSignType": 1,
                "supportCodecs[h264]": 1,
                "supportCodecs[hevc]": 1,
            },
            headers=headers,
            timeout=5,
        )
        if play_res.status_code == 200:
            return play_res.json().get("data", {"streams": [], "vip_locked": False, "limited": False})
        return {
            "upstream_status": play_res.status_code,
            "upstream_body": play_res.text[:500],
            "upstream_headers": dict(play_res.headers),
            "detail": "Playback unavailable"
        }
    except Exception as e:
        return {"error": str(e), "type": type(e).__name__, "traceback": traceback.format_exc()}

@app.get("/v1/titles/{path:path}/captions")
def get_captions(path: str, stream_id: str = "", season: int = 0, episode: int = 0, _ = Depends(verify_token)):
    try:
        headers = get_upstream_headers(path)
        detail_res = session.get(
            f"{H5_API_BASE}/detail",
            params={"detailPath": path},
            headers=headers,
            timeout=15,
        )
        subject_id = ""
        if detail_res.status_code == 200:
            subject_id = detail_res.json().get("data", {}).get("subject", {}).get("subjectId", "")

        cap_res = session.get(
            f"{H5_API_BASE}/subject/caption",
            params={
                "format": "MP4",
                "id": stream_id,
                "subjectId": subject_id,
                "detailPath": path,
            },
            headers=headers,
            timeout=15,
        )
        if cap_res.status_code == 200:
            captions_raw = cap_res.json().get("data", {}).get("captions", [])
            formatted = []
            for c in captions_raw:
                lang = c.get("lan", "en").replace("in_id", "id")
                formatted.append({
                    "label": c.get("lanName", lang),
                    "language": lang,
                    "url": c.get("url"),
                    "request_headers": {"Referer": UPSTREAM_BASE, "User-Agent": DEFAULT_HEADERS["User-Agent"]}
                })
            return formatted
    except Exception:
        pass
    return []

@app.get("/v1/titles/{path:path}")
def get_title_detail(path: str, _ = Depends(verify_token)):
    try:
        headers = get_upstream_headers(path)
        res = session.get(
            f"{H5_API_BASE}/detail",
            params={"detailPath": path},
            headers=headers,
            timeout=15,
        )
        if res.status_code == 200:
            payload = res.json()
            data = payload.get("data")
            if data and ("subject" in data or "title" in data):
                return data
            if payload.get("code") == 0:
                return data or {}
            raise HTTPException(status_code=404, detail=f"Upstream returned code {payload.get('code')}: {payload.get('msg')}")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    raise HTTPException(status_code=404, detail="Title not found")
