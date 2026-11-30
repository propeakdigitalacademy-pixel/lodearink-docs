"""Apply the maintainer's replacement inventory and verify its concrete requests."""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import pathlib
import re
import subprocess
import tempfile
import time
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE = "https://api.lodearink.name.ng"
IMAGE = "https://i.ibb.co/V07DrJhG/image-1795678603774.jpg"
VIDEO = "https://www.youtube.com/watch?v=Wi-HjAXdKoA"
SPOTIFY = "https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b"
AI_CHAT_MODEL_SLUG = "nvidia-nemotron-3-5-lightning-free"
AI_VISION_MODEL_SLUG = "nvidia-nemotron-3-nano-omni-30b-a3b-free"
UNKNOWN_ROUTE = re.compile(r"unknown.*(?:endpoint|route)|unknown route", re.I)
SAFE = re.compile(r"^/(health$|search$|bulktext/search$|images/search$|npm/|pypi/|github/|hn/|football/|ytsearch/|spotsearch/|bing/web/|anime/(catalog|characters|series|search)|movie/(titles|search|tv$))")
SOCIAL_SERVICES = frozenset(("tiktok", "fb", "twitter", "ig", "pinterest", "reddit", "ytdl"))
SERVICE_GROUPS = {
    "health": "Overview",
    "llama": "Text AI",
    "visionai": "Vision AI",
    "img": "Image AI",
    "aivideo": "Video AI",
    "removebg": "Media Tools", "bg": "Media Tools", "videobg": "Media Tools",
    "upload": "Uploads",
    "football": "Sports",
    "pypi": "Developer Tools", "npm": "Developer Tools", "github": "Developer Tools", "web2apk": "Developer Tools",
    "hn": "Developer News",
    "anime": "Entertainment", "movie": "Entertainment",
    "tts": "Audio & Music", "speak": "Audio & Music", "music": "Audio & Music",
    "lyricsdb": "Audio & Music", "lyricfind": "Audio & Music", "spdl": "Audio & Music", "spotsearch": "Audio & Music",
    "tmail": "Utilities", "whatsapp-channel": "Utilities", "whatsapp-group": "Utilities",
    "search": "Search", "bulktext": "Search", "images": "Search", "bing": "Search", "ytsearch": "Search",
    "playstore": "App Stores", "uptodown": "App Stores",
    "mediafire": "File Downloads",
    "aio": "Media Downloaders", "aiov2": "Media Downloaders",
}

AI_IMAGE_SERVICES = frozenset(("aiart", "phota", "photoroom"))
AI_AUDIO_SERVICES = frozenset(("musicai", "vocalremover", "transcribe", "1transcribe"))
ENTERTAINMENT_SERVICES = frozenset(("anime", "movie", "webtoon", "manga", "imdb"))


def group(path):
    """Classify services explicitly; downloading alone does not make a service social."""
    path = path.rstrip("/") or "/"
    parts = path.strip("/").split("/")
    service = parts[0]
    operation = parts[1:] or []
    if path == "/api.json":
        return "Overview"
    if service == "ai":
        return "Vision AI" if operation and operation[-1] == "vision" else "Text AI"
    if service == "chatbot-ai":
        return "Image AI" if operation and operation[-1] in {
            "image-generation", "logo-generation", "tattoo-generation", "signature-generation"
        } else "Text AI"
    if service == "summarizer":
        return "Text AI"
    if service == "aiartgen":
        if operation and operation[0] == "video":
            return "Video AI"
        if operation and operation[0] == "upload":
            return "Uploads"
        if operation and operation[0] in ("status", "result"):
            return "Media Tools"
        return "Image AI"
    if service == "photoflux":
        if operation and operation[0] == "video":
            return "Video AI"
        if operation and operation[0] in ("upscale", "remove-bg"):
            return "Media Tools"
        return "Image AI"
    if service == "nanobanana":
        return "Media Tools" if operation and operation[0] in ("remove-bg", "upscale") else "Image AI"
    if service == "dezgo":
        if operation and operation[0] in ("remove-bg", "upscale"):
            return "Media Tools"
        return "Image AI"
    if service in AI_IMAGE_SERVICES:
        if service == "aiart" and operation and operation[0] in ("character-sessions", "character-tags"):
            return "Text AI"
        return "Image AI"
    if service in ("transcribe", "1transcribe") and operation and operation[-1] in {
        "summary", "translate", "flashcards", "quiz"
    }:
        return "Text AI"
    if service in AI_AUDIO_SERVICES or service in ("soundcloud", "joox"):
        return "Audio & Music"
    if service in ENTERTAINMENT_SERVICES:
        return "Entertainment"
    if service == "placeholder":
        return "Developer Tools"
    if service == "nmail" or service == "weather":
        return "Utilities"
    if service == "cloudstorage":
        return "Uploads"
    if service in ("removebgv3", "bg"):
        return "Media Tools"
    if service == "ytdl":
        return "Social Downloaders"
    if path in ("/pinterest/search", "/reddit/search"):
        return "Search"
    if service == "image":
        operation = operation[:1]
        if operation and operation[0] in ("proxy", "upscale"): return "Media Tools"
        if operation and operation[0] in ("generate", "flux", "flux-dev", "z-turbo", "z-image-turbo", "status"): return "Image AI"
        return "Other Tools"
    if service in SOCIAL_SERVICES:
        return "Social Downloaders"
    return SERVICE_GROUPS.get(service, "Other Tools")


def should_probe_route(entry, probe_source_only=False):
    """Keep source-reviewed routes out of live discovery unless explicitly opted in."""
    return probe_source_only or not entry.get("sourceOnly", False)


def path_parameter_value(name, path):
    """Choose a concrete route value from the service namespace, not another API's samples."""
    if name == "subreddit":
        return "programming"
    if name == "id":
        return SEEDS.get("movie_id", "1399")
    if name == "slug":
        if path.startswith("/ai/"):
            return AI_VISION_MODEL_SLUG if path.endswith("/vision") else AI_CHAT_MODEL_SLUG
        if path.startswith("/anime/"):
            return SEEDS.get("anime_slug", "one-piece")
        if path.startswith("/movie/"):
            return SEEDS.get("movie_slug", "inception")
    return SEEDS.get("poster", "")


def regroup_inventory(root):
    """Update taxonomy offline, preserving all request contracts and live evidence."""
    paths = [root / "data/contracts.json", root / "data/catalog.json"]
    documents = [json.loads(path.read_text()) for path in paths]
    inventories = [[entry["path"] for entry in doc["endpoints"]] for doc in documents]
    if any(len(items) != len(set(items)) for items in inventories) or set(inventories[0]) != set(inventories[1]):
        raise ValueError("Cannot regroup: contracts and catalog must contain the same unique routes.")
    for document in documents:
        for entry in document["endpoints"]:
            entry["category"] = group(entry["path"])
    documents[1]["endpoints"].sort(key=lambda entry: (entry["category"], entry["service"], entry["path"]))
    for path, document in zip(paths, documents):
        path.write_text(json.dumps(document, indent=2))
    print(f"Regrouped {len(inventories[0])} routes offline. Request contracts, evidence and timestamps were preserved.")


def parse_spec(path):
    text = pathlib.Path(path).read_text()
    contracts = {}
    service = "API"
    for line in text.splitlines():
        if line.startswith("# "):
            service = re.split(r" not working| supports| which ", line[2:], flags=re.I)[0].strip().title()
        for match in re.finditer(r"https://api\.lodearink\.name\.ng/[^\s'\"`\\]*", line):
            url = urllib.parse.urlsplit(match[0])
            if "MODEL_SLUG" in url.path:
                # This is a placeholder, not an additional model service. Llama only.
                continue
            entry = contracts.setdefault(url.path, {"path": url.path, "service": service, "category": group(url.path), "requests": {}})
            if line.strip().startswith(("https://", "`https://")) or re.match(r"curl\s+['\"]?https://", line.strip()):
                params = dict(urllib.parse.parse_qsl(url.query, keep_blank_values=True))
                entry["requests"].setdefault("GET", {"query": {}})
                entry["requests"]["GET"]["query"].update(params)
    for match in re.finditer(r"curl\s+-X\s+POST\s+['\"](https://api\.lodearink\.name\.ng/[^'\"\s]+)['\"]([\s\S]*?)(?=\ncurl|\n# |\nanything aside|\Z)", text):
        url = urllib.parse.urlsplit(match[1])
        if "MODEL_SLUG" in url.path: continue
        entry = contracts[url.path]
        body = match[2]
        query = dict(urllib.parse.parse_qsl(url.query, keep_blank_values=True))
        json_body = re.search(r"-d\s+'([\s\S]*?)'", body)
        fields = re.findall(r"-F\s+['\"]([^=]+)=([^'\"]*)['\"]", body)
        request = {"query": query, "payloadType": "raw"}
        if json_body:
            request.update(payloadType="json", body=json.loads(json_body[1]))
        elif fields:
            request.update(payloadType="multipart", fields=[{"name": n, "value": v.lstrip("@"), "isFile": v.startswith("@")} for n, v in fields])
        # Keep both JSON and multipart contracts for routes exposing both.
        previous = entry["requests"].get("POST")
        if previous and previous.get("payloadType") != request["payloadType"]:
            request["alternatives"] = [{k: v for k, v in previous.items() if k != "alternatives"}] + previous.get("alternatives", [])
        entry["requests"]["POST"] = request
    for entry in contracts.values():
        if not entry["requests"]:
            entry["requests"]["GET"] = {"query": {}}
    return list(contracts.values())


def redact(value):
    if isinstance(value, dict):
        clean = {}
        for key, item in value.items():
            normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key).lower()
            if re.search(r"token|secret|password|authorization|delete_url|api[_-]?key", key, re.I) or normalized in {
                "email", "email_address", "e_mail", "mail_address", "recipient_email"
            }:
                clean[key] = "[redacted]"
            else:
                clean[key] = redact(item)
        return clean
    if isinstance(value, list): return [redact(v) for v in value]
    if isinstance(value, str):
        return re.sub(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[redacted email]", value, flags=re.I)
    return value


def redact_url(url):
    parts = urllib.parse.urlsplit(url)
    query = [
        (name, "[redacted]" if re.search(r"email|e_mail|mailbox|recipient|address", name, re.I) and value else value)
        for name, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), parts.fragment))


def probe(path, method, query=None, body=None, fields=None, fixture=None):
    url = BASE + path
    if query: url += "?" + urllib.parse.urlencode(query)
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as directory:
        header_file, body_file = directory + "/headers", directory + "/body"
        args = ["curl", "-sS", "--max-time", "25", "--max-filesize", "350000", "-X", method, "-D", header_file, "-o", body_file, "-w", "%{http_code}", url]
        if body is not None: args += ["-H", "Content-Type: application/json", "--data-raw", json.dumps(body)]
        for f in fields or []:
            args += ["-F" if f["isFile"] else "--form-string", f'{f["name"]}=@{fixture}' if f["isFile"] else f'{f["name"]}={f["value"]}']
        result = subprocess.run(args, capture_output=True, text=True)
        headers = pathlib.Path(header_file).read_text() if pathlib.Path(header_file).exists() else ""
        raw = pathlib.Path(body_file).read_bytes() if pathlib.Path(body_file).exists() else b""
    mime = re.findall(r"content-type:\s*([^\r\n]+)", headers, re.I)
    mime = mime[-1] if mime else ""
    text = raw.decode(errors="replace") if re.search("json|text", mime) else ""
    try:
        parsed = json.loads(text)
        text = json.dumps(redact(parsed), indent=2)
    except ValueError: parsed = None
    if parsed is None:
        text = redact(text)
    return {
        "method": method, "url": redact_url(url), "requestBody": redact(body), "requestFields": redact(fields),
        "httpStatus": int(result.stdout or 0), "contentType": mime, "response": text[:5000],
        "responseTime": round((time.monotonic() - started) * 1000),
        "checkedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "error": redact(result.stderr.strip())[:250], "_parsed": parsed,
    }


def classify(result):
    code, data = result["httpStatus"], result.get("_parsed")
    error = str(data.get("error") or data.get("message") or "") if isinstance(data, dict) else ""
    if code == 0 or code == 403: return "unknown", "The request could not be completed."
    if code in (400, 405, 422): return "requires-parameters", error or "Check the request inputs."
    if code == 404:
        return ("offline", "Route not found.") if UNKNOWN_ROUTE.search(error) else ("requires-parameters", error or "Resource not found.")
    if code in (401, 429) or code >= 500: return "degraded", error or f"HTTP {code} from the service."
    if 200 <= code < 400:
        if isinstance(data, dict) and data.get("endpoints") and not urllib.parse.urlsplit(result["url"]).path.endswith("/health"):
            return "degraded", "Returned service information instead of an operation result."
        failed = isinstance(data, dict) and (data.get("ok") is False or data.get("success") is False or data.get("status") is False or data.get("error") or data.get("success") == 0 and data.get("count", 0) > 0)
        return ("degraded", error or "The upstream service returned an error.") if failed else ("online", "Available")
    return "unknown", f"HTTP {code}"


def sample_value(name, path, default=""):
    if name in ("q", "query") and (not default or str(default).strip().lower() == "replit"):
        return search_example(path)
    if name == "messages" and path.endswith("/vision"):
        return json.dumps([{
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe the main subject in this image."},
                {"type": "image_url", "image_url": {"url": IMAGE}},
            ],
        }], separators=(",", ":"))
    values = {
        "query": "Ada Lovelace", "q": "The Matrix",
        "url": VIDEO, "image": IMAGE, "image_url": IMAGE, "prompt": "A blue sphere on a dark background",
        "text": "Hello world", "voice": "voice-1", "name": "express", "owner": "octocat", "username": "instagram",
        "id": "8863", "limit": "2", "count": "2", "page": "1", "offset": "0",
        "city": "Lagos", "latitude": "6.5244", "longitude": "3.3792", "days": "7",
        "league": "premier-league", "days": "7", "sort": "hot", "subreddit": "programming",
        "format": "mp3", "quality": "hqdefault", "task_id": "", "color": "FF0000",
        "detail": "standard", "language": "en", "gender": "female", "country": "US",
        "period": "last-week", "since": "daily", "email": "", "latest": "true",
        "version": "", "series": "Naruto", "character": "Naruto", "slugs": "",
        "images": IMAGE + "," + IMAGE, "items": json.dumps([{"image": IMAGE, "prompt": "Describe this image."}]),
        "urls": VIDEO if path.startswith("/ytdl") else SPOTIFY,
    }
    value = default or values.get(name, "")
    if name == "name":
        value = "requests" if path.startswith("/pypi") else "octocat" if path == "/github/user" else "Hello-World" if path in ("/github/repo", "/github/readme") else "coldplay" if path == "/lyricfind/artist" else value
    if name == "id" and path.startswith("/playstore"): value = "org.telegram.messenger"
    if name == "id" and path == "/hn/user": value = "jl"
    if name == "url":
        if any(s in path for s in ["/removebg", "/bg/", "/image/", "/upload/image"]): value = IMAGE
        elif path.startswith("/spdl") or path == "/lyricsdb/stream": value = SPOTIFY
        elif path.startswith("/uptodown/"): value = "https://telegram.en.uptodown.com/android"
        elif path.startswith("/web2apk/"): value = "https://example.com"
        elif path.startswith("/twitter"): value = "https://x.com/jack/status/20"
        elif path.startswith("/fb"): value = "https://www.facebook.com/watch/?v=10153231379946729"
        elif path.startswith("/ig"): value = "https://www.instagram.com/p/C/"
        elif path.startswith("/reddit"): value = "https://www.reddit.com/r/programming/"
        elif path.startswith("/pinterest"): value = "https://www.pinterest.com/pin/99360735500167749/"
        elif path.startswith("/tiktok"): value = "https://www.tiktok.com/@scout2015/video/6718335390845095173"
        elif path.startswith("/whatsapp"): value = "https://whatsapp.com/channel/0029Va4WwfS3mFY34I5WfX0w" if "channel" in path else ""
        elif path == "/upload/video": value = "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4"
        elif path == "/videobg": value = "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4"
        elif path == "/upload/audio": value = "https://interactive-examples.mdn.mozilla.net/media/cc0-audio/t-rex-roar.mp3"
        elif path == "/upload/file": value = "https://www.w3.org/TR/PNG/iso_8859-1.txt"
        elif path.startswith("/mediafire"): value = ""
    return value


def search_example(path):
    """Return a varied, service-specific value for search-style request samples."""
    path = path.lower()
    examples = {
        "/playstore/search": "YouTube Music",
        "/tts/voices": "Aria",
        "/tts/voices/search": "Samantha",
        "/github/repos": "vercel/next.js",
        "/github/users": "torvalds",
        "/npm/search": "video.js",
        "/bing/images": "Dune Part Two poster",
        "/bing/images/random": "Zendaya film still",
        "/bing/images/random.json": "Pedro Pascal portrait",
        "/bing/images/zip": "Studio Ghibli landscapes",
        "/bing/web": "Christopher Nolan filmography",
        "/bing/web/links": "Interstellar official trailer",
        "/bing/web/snippets": "Arrival movie review",
        "/bing/web/summary": "The Matrix plot summary",
        "/bing/web/titles": "Spider-Man Across the Spider-Verse",
        "/bing/web/top": "Best science fiction films",
        "/pinterest/search": "Blade Runner 2049 poster",
        "/reddit/search": "Dune Part Two discussion",
        "/ytsearch": "Interstellar trailer",
        "/ytsearch/channel": "MrBeast",
        "/ytsearch/links": "The Dark Knight trailer",
        "/ytsearch/thumb": "Spider-Man No Way Home trailer",
        "/ytsearch/titles": "The Lord of the Rings",
        "/ytsearch/video": "Oppenheimer official trailer",
        "/ytsearch/say": "Interstellar official trailer",
        "/ytsearch/ask": "The Dark Knight trailer",
        "/spotsearch/say": "Daft Punk",
        "/spotsearch/ask": "Billie Eilish",
        "/movie/scenes.json": "Dune Part Two",
        "/webtoon/search": "Solo Leveling",
        "/manga/search": "Fullmetal Alchemist",
        "/imdb/search": "Dune Part Two",
        "/joox/search": "Adele",
        "/weather": "Lagos",
        "/weather/current": "Lagos",
        "/weather/forecast": "Lagos",
        "/chatbot-ai/gpt4": "Who directed the movie Arrival?",
        "/chatbot-ai/deepseek-v4": "Name three memorable science fiction films.",
        "/chatbot-ai/llama-4": "What makes the movie Arrival memorable?",
        "/ai/:slug": "Who directed the movie Arrival?",
        "/ai/:slug/chat": "Name three memorable science fiction films.",
        "/ytdl/search": "Arrival film trailer",
        "/football/search": "Arsenal",
        "/llama/ask": "Who directed the movie Arrival?",
        "/llama/chat": "What makes the movie Arrival memorable?",
        "/llama/v1/chat/completions": "Name three memorable science fiction films.",
    }
    if path in examples:
        return examples[path]
    if path.startswith("/spotsearch") or path.startswith("/lyricsdb") or path.startswith("/lyricfind") or path.startswith("/music"):
        return "Coldplay"
    if path.startswith("/anime/"):
        return "One Piece"
    if path.startswith("/webtoon/"):
        return "Solo Leveling"
    if path.startswith("/manga/"):
        return "Fullmetal Alchemist"
    if path.startswith("/imdb/"):
        return "Dune Part Two"
    if path.startswith("/weather"):
        return "Lagos"
    if path.startswith("/joox/"):
        return "Adele"
    if path.startswith("/chatbot-ai/") or path.startswith("/ai/"):
        return "What makes the movie Arrival memorable?"
    if path.startswith("/movie/"):
        return "Inception"
    if path.startswith("/uptodown/"):
        return "Telegram"
    return "Ada Lovelace" if path in ("/search", "/hn/search") else "The Matrix"


def refresh_catalog_examples(root):
    """Refresh only user-facing generated samples, leaving live evidence untouched."""
    catalog_path = root / "data/catalog.json"
    catalog = json.loads(catalog_path.read_text())
    changed = 0
    for endpoint in catalog["endpoints"]:
        path = endpoint["path"]
        requests = [endpoint.get("sample", {}), *endpoint.get("methodSamples", {}).values()]
        for sample in requests:
            url = sample.get("url")
            if not url:
                continue
            parts = urllib.parse.urlsplit(url)
            query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
            updated = []
            sample_changed = False
            for name, value in query:
                if name in ("q", "query") and value.strip().lower() == "replit":
                    value = search_example(path)
                    sample_changed = True
                updated.append((name, value))
            if sample_changed:
                sample["url"] = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(updated), parts.fragment))
                changed += 1
        for parameter in endpoint.get("parameters", []):
            if parameter.get("name") in ("q", "query") and str(parameter.get("example", "")).strip().lower() == "replit":
                parameter["example"] = search_example(path)
                changed += 1
    catalog_path.write_text(json.dumps(catalog, indent=2))
    print(f"Refreshed {changed} sample URLs and parameter examples offline; saved API evidence was preserved.")


def prepare_body(value, path, key=""):
    if isinstance(value, dict): return {k: prepare_body(v, path, k) for k, v in value.items()}
    if isinstance(value, list):
        if key == "urls": return [VIDEO if path.startswith("/ytdl") else SPOTIFY]
        if key == "slugs": return SEEDS.get("slugs", [])
        return [prepare_body(v, path, key) for v in value]
    if isinstance(value, str):
        if "example.com" in value and ("image" in key or key in ("images", "icon_url")): return IMAGE
        if key in ("image", "image_url"): return IMAGE
        if key == "url": return sample_value("url", path)
        if key == "slugs": return ",".join(SEEDS.get("slugs", []))
        if key in ("images",): return IMAGE
    return value


SEEDS = {}
def update(entry, old, fixture):
    path = entry["path"]
    concrete_path = path
    for name in re.findall(r":(\w+)", path):
        value = path_parameter_value(name, path)
        concrete_path = concrete_path.replace(":" + name, urllib.parse.quote(str(value), safe="/"))
    evidence = []
    samples = {}
    for method, definition in entry["requests"].items():
        params = {}
        for name, default in definition.get("query", {}).items():
            value = sample_value(name, path, default)
            if name == "slugs": value = ",".join(SEEDS.get("slugs", []))
            if value: params[name] = value
        body = prepare_body(definition.get("body"), path)
        fields = [{**f, "value": "sample.jpg" if f["isFile"] else sample_value(f["name"], path, f["value"])} for f in definition.get("fields", [])]
        result = probe(concrete_path, method, params, body, fields, fixture)
        evidence.append(result)
        samples[method] = {"method": method, "url": result["url"], "body": body, "headers": {"Content-Type": "application/json"} if body is not None else {}, "payloadType": definition.get("payloadType", "raw"), "fields": fields}
        # Confirm only valid alternatives; multipart requires an actual file.
        for alternative in definition.get("alternatives", []):
            alt_body = prepare_body(alternative.get("body"), path)
            alt_fields = [{**f, "value": "sample.jpg" if f["isFile"] else sample_value(f["name"], path, f["value"])} for f in alternative.get("fields", [])]
            alt_query = {n: sample_value(n, path, v) for n, v in alternative.get("query", {}).items()}
            alt_result = probe(concrete_path, method, alt_query, alt_body, alt_fields, fixture)
            evidence.append(alt_result)
    methods = []
    for method in entry["requests"]:
        results = [ev for ev in evidence if ev["method"] == method]
        # A validation/upstream error is not proof that the method is unsupported.
        if any(ev["httpStatus"] not in (404, 405) or ev["httpStatus"] == 404 and not re.search("unknown.*endpoint|unknown route", ev["response"], re.I) for ev in results):
            methods.append(method)
    best = next((ev for ev in reversed(evidence) if classify(ev)[0] == "online"), evidence[-1])
    state, note = classify(best)
    if state == "offline" and not all(any(ev["method"] == m and classify(ev)[0] == "offline" for ev in evidence) for m in entry["requests"]):
        state, note = "unknown", "Route was not found for the tested method."
    sample_method = next((m for m in methods if any(ev["method"] == m and classify(ev)[0] == "online" for ev in evidence)), methods[0] if methods else next(iter(samples)))
    sample = samples[sample_method]
    parameters = []
    for method, definition in entry["requests"].items():
        for name, default in definition.get("query", {}).items():
            if any(p["name"] == name and p["in"] == "query" for p in parameters): continue
            parameters.append({"name": name, "in": "query", "required": None, "example": sample_value(name, path, default), "description": "Query parameter", "source": "maintainer"})
        for name, value in (prepare_body(definition.get("body"), path) or {}).items():
            parameters.append({"name": name, "in": "body", "required": None, "example": json.dumps(value) if not isinstance(value, str) else value, "description": "JSON body field", "source": "maintainer"})
        for field in definition.get("fields", []):
            parameters.append({"name": field["name"], "in": "file" if field["isFile"] else "form", "required": None, "example": "sample.jpg" if field["isFile"] else field["value"], "description": "File upload" if field["isFile"] else "Form field", "source": "maintainer"})
    for name in re.findall(r":(\w+)", path):
        parameters.append({"name": name, "in": "path", "required": True, "example": path_parameter_value(name, path), "description": "Path parameter", "source": "maintainer"})
    for ev in evidence: ev.pop("_parsed", None)
    title = path.strip("/").split("/")[-1].replace("-", " ").title()
    if path.startswith("/visionai/"): title = path.split("/")[2].title() + " · " + title
    safe = sample_method == "GET" and state == "online" and bool(SAFE.match(path)) and not any(s in path for s in ["/random", "/bulk", "/batch", "/download", "/stream", "/zip"])
    return {
        "path": path, "title": title, "category": entry["category"], "service": entry["service"],
        "description": f'{entry["service"]} · {title}', "methods": methods,
        "providedMethods": list(entry["requests"]), "parameters": parameters, "sample": sample,
        "methodSamples": samples, "formats": entry["requests"], "evidence": evidence,
        "status": {"state": state, "checkedAt": best["checkedAt"], "note": note},
        "verified": state == "online", "listed": True, "safeCheck": safe,
    }


def walk_dicts(value):
    if isinstance(value, dict):
        yield value
        for child in value.values(): yield from walk_dicts(child)
    elif isinstance(value, list):
        for child in value: yield from walk_dicts(child)


def apply_probe(entry, result):
    state, note = classify(result)
    sample = {"method": result["method"], "url": result["url"], "body": result["requestBody"], "headers": {"Content-Type": "application/json"} if result["requestBody"] is not None else {}, "payloadType": "json" if result["requestBody"] is not None else "raw", "fields": []}
    entry["sample"] = sample
    entry["methodSamples"][result["method"]] = sample
    entry["status"] = {"state": state, "note": note, "checkedAt": result["checkedAt"]}
    entry["verified"] = state == "online"
    entry["safeCheck"] = entry["safeCheck"] and state == "online"
    result.pop("_parsed", None)
    entry["evidence"].append(result)


def refine_results(results):
    by_path = {entry["path"]: entry for entry in results}
    # A 200 directory is not successful completion of the requested operation.
    for entry in results:
        latest = entry["evidence"][-1]
        try: parsed = json.loads(latest["response"])
        except ValueError: continue
        state, note = classify({**latest, "_parsed": parsed})
        if state == "degraded" and "operation result" in note:
            entry["status"].update(state=state, note=note)
            entry.update(verified=False, safeCheck=False)
    # Reuse live resource identifiers rather than placeholder IDs.
    for path, query in [("/football/teams", {"league": "premier-league"}), ("/football/scoreboard", {"league": "premier-league"})]:
        result = probe(path, "GET", query)
        parsed = result.get("_parsed") or {}
        if path.endswith("teams"):
            rows = parsed.get("teams", [])
            if rows:
                apply_probe(by_path["/football/team"], probe("/football/team", "GET", {"id": rows[0]["id"]}))
        else:
            rows = parsed.get("events") or parsed.get("matches") or []
            if rows:
                apply_probe(by_path["/football/match"], probe("/football/match", "GET", {"league": "premier-league", "id": rows[0]["id"]}))
        apply_probe(by_path[path], result)
    for path in ["/anime/random", "/anime/random.json", "/anime/images"]:
        apply_probe(by_path[path], probe(path, "GET"))
    apply_probe(by_path["/videobg"], probe("/videobg", "GET", {"url": sample_value("url", "/videobg")}))
    for entry in list(results):
        for evidence in list(entry["evidence"]):
            try: parsed = json.loads(evidence["response"])
            except ValueError: continue
            if not isinstance(parsed, dict): continue
            task_id, status_url = parsed.get("task_id"), parsed.get("status_url")
            if task_id and status_url:
                status = urllib.parse.urlsplit(urllib.parse.urljoin(BASE, status_url))
                if status.scheme == "https" and status.netloc == "api.lodearink.name.ng" and status.path in by_path:
                    params = dict(urllib.parse.parse_qsl(status.query))
                    params.setdefault("task_id", task_id)
                    apply_probe(by_path[status.path], probe(status.path, "GET", params))
    # Inspect only the mailbox created by this test, never a third-party mailbox.
    created = by_path["/tmail/new"]
    for evidence in reversed(created["evidence"]):
        try: parsed = json.loads(evidence["response"])
        except ValueError: continue
        email = parsed.get("email") if isinstance(parsed, dict) else None
        if email:
            for path in ["/tmail/check", "/tmail/otp", "/tmail/links"]:
                apply_probe(by_path[path], probe(path, "GET", {"email": email}))
            break


def reclassify_existing_inventory(root):
    """Sanitize saved evidence and recompute status/methods without new API calls."""
    contract_doc = json.loads((root / "data/contracts.json").read_text())
    catalog_path = root / "data/catalog.json"
    catalog_doc = json.loads(catalog_path.read_text())
    contracts = {entry["path"]: entry for entry in contract_doc["endpoints"]}
    catalog = {entry["path"]: entry for entry in catalog_doc["endpoints"]}
    missing = contracts.keys() - catalog.keys()
    if missing:
        raise ValueError("Catalog is missing contract routes: " + ", ".join(sorted(missing)))

    def classify_saved(evidence):
        parsed = None
        try:
            parsed = json.loads(evidence.get("response", ""))
        except (TypeError, ValueError):
            pass
        return classify({**evidence, "_parsed": parsed})

    results = []
    for path, entry in catalog.items():
        contract = contracts.get(path)
        if contract is None:
            continue
        evidence = entry.get("evidence", [])
        for item in evidence:
            if item.get("url"):
                item["url"] = redact_url(item["url"])
            if "requestBody" in item:
                item["requestBody"] = redact(item["requestBody"])
            if "requestFields" in item:
                item["requestFields"] = redact(item["requestFields"])
            try:
                body = json.loads(item.get("response", ""))
            except (TypeError, ValueError):
                item["response"] = redact(item.get("response", ""))
            else:
                item["response"] = json.dumps(redact(body), indent=2)[:5000]
        for sample in [entry.get("sample"), *entry.get("methodSamples", {}).values()]:
            if not isinstance(sample, dict):
                continue
            if sample.get("url"):
                sample["url"] = redact_url(sample["url"])
            if "body" in sample:
                sample["body"] = redact(sample["body"])
            if "fields" in sample:
                sample["fields"] = redact(sample["fields"])
        for parameter in entry.get("parameters", []):
            if re.search(r"email|e_mail|mailbox|recipient|address", parameter.get("name", ""), re.I):
                parameter["example"] = "[redacted]"
        requests = contract.get("requests", {})
        methods = []
        for method in requests:
            method_results = [item for item in evidence if item.get("method") == method]
            if any(
                item.get("httpStatus") not in (404, 405)
                or item.get("httpStatus") == 404 and not UNKNOWN_ROUTE.search(item.get("response", ""))
                for item in method_results
            ):
                methods.append(method)

        classified = [(item, classify_saved(item)) for item in evidence]
        best = next((item for item, result in reversed(classified) if result[0] == "online"), evidence[-1] if evidence else None)
        if best is None:
            state, note = "unknown", "No live request evidence is available."
            checked_at = None
        else:
            state, note = classify_saved(best)
            if state == "offline" and not all(
                any(item.get("method") == method and result[0] == "offline" for item, result in classified)
                for method in requests
            ):
                state, note = "unknown", "Route was not found for every documented method."
            checked_at = best.get("checkedAt")

        entry["service"] = contract["service"]
        entry["category"] = group(path)
        entry["providedMethods"] = list(requests)
        entry["methods"] = methods
        entry["status"] = {"state": state, "checkedAt": checked_at, "note": note}
        entry["verified"] = state == "online"
        entry["safeCheck"] = bool(entry.get("safeCheck")) and state == "online"
        sample_method = entry.get("sample", {}).get("method")
        if sample_method not in methods:
            sample_method = next(
                (method for method in methods if any(item.get("method") == method and result[0] == "online" for item, result in classified)),
                methods[0] if methods else None,
            )
            if sample_method and sample_method in entry.get("methodSamples", {}):
                entry["sample"] = entry["methodSamples"][sample_method]
        results.append(entry)

    catalog_doc["endpoints"] = sorted(results, key=lambda entry: (entry["category"], entry["service"], entry["path"]))
    catalog_path.write_text(json.dumps(catalog_doc, indent=2))
    removed = len(catalog) - len(results)
    print(f"Reclassified {len(results)} routes from saved evidence; removed {removed} routes absent from contracts.")


def refresh_selected_paths(root, paths):
    """Refresh only explicitly selected routes while preserving the full catalog."""
    contract_doc = json.loads((root / "data/contracts.json").read_text())
    catalog_path = root / "data/catalog.json"
    catalog_doc = json.loads(catalog_path.read_text())
    contracts = {entry["path"]: entry for entry in contract_doc["endpoints"]}
    catalog = {entry["path"]: entry for entry in catalog_doc["endpoints"]}
    selected = list(dict.fromkeys(paths))
    missing = [path for path in selected if path not in contracts or path not in catalog]
    if missing:
        raise ValueError("Cannot refresh unknown catalog routes: " + ", ".join(missing))

    selected_entries = [contracts[path] for path in selected]
    needs_fixture = any(
        field.get("isFile")
        for entry in selected_entries
        for request in entry.get("requests", {}).values()
        for field in request.get("fields", [])
    )
    with tempfile.TemporaryDirectory() as directory:
        fixture = None
        if needs_fixture:
            fixture = directory + "/sample.jpg"
            subprocess.run(["curl", "-sS", "--fail", "--max-time", "25", IMAGE, "-o", fixture], check=True)
            if pathlib.Path(fixture).stat().st_size < 100:
                raise RuntimeError("Real image fixture was not downloaded.")
        for entry in selected_entries:
            catalog[entry["path"]] = update(entry, catalog[entry["path"]], fixture)

    catalog_doc["discoveredAt"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    catalog_doc["endpoints"] = sorted(catalog.values(), key=lambda entry: (entry["category"], entry["service"], entry["path"]))
    catalog_path.write_text(json.dumps(catalog_doc, indent=2))
    print(f"Refreshed {len(selected)} selected routes with live requests; kept {len(catalog) - len(selected)} saved routes.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec")
    parser.add_argument("--resume", action="store_true", help="Resume an interrupted verification run from its local checkpoint.")
    parser.add_argument("--regroup-only", action="store_true", help="Refresh service groups without making any API requests.")
    parser.add_argument("--refresh-examples", action="store_true", help="Refresh query examples offline without changing saved API evidence.")
    parser.add_argument("--probe-source-only", action="store_true", help="Also live-test routes added from source review; this can create jobs, uploads, or provider usage.")
    parser.add_argument("--reclassify-existing", action="store_true", help="Sanitize evidence and recompute methods/status without API requests.")
    parser.add_argument("--refresh-path", action="append", help="Live-test one selected catalog path while preserving other routes; repeat as needed.")
    args = parser.parse_args()
    if args.reclassify_existing:
        if args.spec or args.resume or args.regroup_only or args.refresh_examples or args.probe_source_only or args.refresh_path:
            parser.error("--reclassify-existing cannot be combined with other options")
        reclassify_existing_inventory(ROOT)
        return
    if args.refresh_path:
        if args.spec or args.resume or args.regroup_only or args.refresh_examples or args.probe_source_only:
            parser.error("--refresh-path cannot be combined with other options")
        refresh_selected_paths(ROOT, args.refresh_path)
        return
    if args.refresh_examples:
        if args.spec or args.resume or args.regroup_only or args.probe_source_only: parser.error("--refresh-examples cannot be combined with other options")
        refresh_catalog_examples(ROOT)
        return
    if args.regroup_only:
        if args.spec or args.resume or args.probe_source_only: parser.error("--regroup-only cannot be combined with other options")
        regroup_inventory(ROOT)
        return
    contracts_path = ROOT / "data/contracts.json"
    if args.spec:
        contracts_path.write_text(json.dumps({"version": 2, "endpoints": parse_spec(args.spec)}, indent=2))
    contracts = json.loads(contracts_path.read_text())
    for entry in contracts["endpoints"]:
        entry["category"] = group(entry["path"])
    contracts_path.write_text(json.dumps(contracts, indent=2))
    entries = contracts["endpoints"]
    fingerprint = hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()
    checkpoint_path = ROOT / "generated-artifacts/discovery-progress.json"
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    saved = json.loads(checkpoint_path.read_text()) if checkpoint_path.exists() else {}
    cached = {e["path"]: e for e in saved.get("endpoints", [])} if args.resume and saved.get("fingerprint") == fingerprint else {}
    old = {e["path"]: e for e in json.loads((ROOT / "data/catalog.json").read_text())["endpoints"]}
    source_only = {
        entry["path"] for entry in entries
        if not should_probe_route(entry, args.probe_source_only) and entry["path"] not in cached
    }
    missing_source_only = source_only - old.keys()
    if missing_source_only:
        raise ValueError(
            "Source-only routes have no saved catalog records: "
            + ", ".join(sorted(missing_source_only))
            + ". Use --probe-source-only only if you intend to make live requests."
        )
    with tempfile.TemporaryDirectory() as directory:
        fixture = directory + "/sample.jpg"
        subprocess.run(["curl", "-sS", "--fail", "--max-time", "25", IMAGE, "-o", fixture], check=True)
        if pathlib.Path(fixture).stat().st_size < 100: raise RuntimeError("Real image fixture was not downloaded.")
        for path in ["/anime/random.json", "/movie/random.json", "/movie/tv"]:
            result = probe(path, "GET", {"limit": "1"})
            rows = list(walk_dicts(result["_parsed"]))
            if "anime" in path:
                slugs = [row["slug"] for row in rows if row.get("slug")]
                if slugs: SEEDS.update(slugs=slugs[:1], anime_slug=slugs[0])
            elif path == "/movie/tv":
                ids = [row["id"] for row in rows if row.get("id")]
                if ids: SEEDS["movie_id"] = str(ids[0])
            else:
                for row in rows:
                    if row.get("slug"): SEEDS.setdefault("movie_slug", row["slug"])
                    if row.get("poster_path"): SEEDS.setdefault("poster", row["poster_path"].lstrip("/"))
        print(
            f"Updating {len(entries) - len(source_only)} routes; keeping "
            f"{len(source_only)} source-reviewed routes without live requests.",
            flush=True,
        )
        results = list(cached.values())
        results.extend(old[path] for path in source_only)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = {
                pool.submit(update, e, old.get(e["path"]), fixture): e["path"]
                for e in entries if e["path"] not in cached and should_probe_route(e, args.probe_source_only)
            }
            for future in concurrent.futures.as_completed(futures):
                entry = future.result()
                results.append(entry)
                checkpoint_path.write_text(json.dumps({"fingerprint": fingerprint, "endpoints": results}))
                print(f'{len(results)}/{len(entries)} {entry["path"]} {entry["status"]["state"]}', flush=True)
        refine_results(results)
    results.sort(key=lambda e: (e["category"], e["service"], e["path"]))
    (ROOT / "data/catalog.json").write_text(json.dumps({"baseUrl": BASE, "version": 2, "discoveredAt": datetime.datetime.now(datetime.timezone.utc).isoformat(), "endpoints": results}, indent=2))


if __name__ == "__main__":
    main()
