"""Public JSON API for historical trending snapshots."""

import os
from datetime import datetime

from flask import Blueprint, jsonify, render_template, request

import db
import i18n
from period import TIME_RANGES

PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "https://ghstar.banez.de").rstrip("/")
DEFAULT_LIMIT = 100
MAX_LIMIT = 1000

api_bp = Blueprint("api", __name__)
docs_bp = Blueprint("docs", __name__)


def register(app) -> None:
    """Attach API routes, docs page, and CORS headers."""
    app.register_blueprint(api_bp)
    app.register_blueprint(docs_bp)

    @app.after_request
    def add_cors(response):
        if request.path.startswith("/api"):
            response.headers["Access-Control-Allow-Origin"] = "*"
            response.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Accept, Content-Type"
            response.headers.setdefault("Cache-Control", "public, max-age=60")
        return response


def public_base() -> str:
    configured = os.getenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL).rstrip("/")
    return configured or request.host_url.rstrip("/")


def _ok(**payload):
    return jsonify({
        "ok": True,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        **payload,
    })


def _error(message: str, status: int = 400):
    return jsonify({
        "ok": False,
        "error": message,
        "status": status,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }), status


def _parse_limit(default: int = DEFAULT_LIMIT) -> int | tuple:
    raw = request.args.get("limit", default)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return _error("limit must be an integer")
    if value < 1 or value > MAX_LIMIT:
        return _error(f"limit must be between 1 and {MAX_LIMIT}")
    return value


def _parse_offset() -> int | tuple:
    raw = request.args.get("offset", 0)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return _error("offset must be an integer")
    return max(0, value)


def _parse_min_stars() -> int | None | tuple:
    raw = request.args.get("min_stars")
    if raw is None or raw == "":
        return None
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return _error("min_stars must be an integer")


def _optional_range() -> str | None | tuple:
    time_range = request.args.get("range")
    if not time_range:
        return None
    if time_range not in TIME_RANGES:
        return _error(
            f"unknown range '{time_range}'. Use {', '.join(TIME_RANGES)}."
        )
    return time_range


def _board_scope() -> str:
    """Language board slug; empty means the main (all languages) board."""
    return (request.args.get("scope") or "").strip().lower()


def _filter_scope() -> str | None:
    """For aggregates: omitted covers every board, scope= (empty) the main board only."""
    if "scope" not in request.args:
        return None
    return _board_scope()


def _failed(result) -> bool:
    return isinstance(result, tuple)


def _wants_card() -> bool:
    return (request.args.get("fields") or "").strip().lower() == "card"


def _maybe_cards(items: list[dict]) -> list[dict]:
    if _wants_card():
        return db.as_repo_cards(items)
    return items


def _catalog() -> dict:
    base = public_base()
    return {
        "name": "GitHub Stars Surge API",
        "version": "1.0",
        "base_url": base,
        "docs_url": f"{base}/docs",
        "openapi_url": f"{base}/api/openapi.json",
        "authentication": "none",
        "description": (
            "Public read-only API over stored GitHub Trending snapshots. "
            "Use it to list every seen repo, pull daily/weekly/monthly boards, "
            "and search by keyword without scraping GitHub yourself. "
            "Every repository object always includes name, description, and url "
            "so agents can tell what a repo does without guessing from the name."
        ),
        "repo_fields": {
            "name": "owner/repo",
            "description": "GitHub about/blurb captured with the snapshot",
            "url": "Canonical GitHub link",
        },
        "endpoints": [
            {"method": "GET", "path": "/api", "description": "This catalog"},
            {"method": "GET", "path": "/api/v1/overview", "description": "Dataset stats"},
            {"method": "GET", "path": "/api/v1/periods", "description": "Time-segmented snapshot index"},
            {"method": "GET", "path": "/api/v1/snapshots/{range}", "description": "Latest board for a range"},
            {"method": "GET", "path": "/api/v1/snapshots/{range}/{period}", "description": "One stored board"},
            {"method": "GET", "path": "/api/v1/repos", "description": "Aggregated unique repositories"},
            {"method": "GET", "path": "/api/v1/repos/{owner}/{repo}", "description": "One repo plus appearance history"},
            {"method": "GET", "path": "/api/v1/search", "description": "Relevance-ranked search across name, acronym, description, language"},
            {"method": "GET", "path": "/api/v1/prompts", "description": "Ready-to-paste agent prompts"},
            {"method": "GET", "path": "/feed.xml", "description": "Atom feed of NEW repos (range, scope, q, language)"},
        ],
        "query_parameters": {
            "range": "daily | weekly | monthly",
            "period": "Period key such as 2026-08-15, 2026-W35, or 2026-08",
            "q": "Keyword tokens; all tokens must match (AND)",
            "language": "Exact GitHub language label, e.g. Python",
            "min_stars": "Minimum peak_stars for aggregated repo lists",
            "sort": "peak_stars | appearances | first_seen | last_seen | name; /search also takes relevance (its default)",
            "limit": f"1-{MAX_LIMIT}, default {DEFAULT_LIMIT}. Use {MAX_LIMIT} for a full page",
            "offset": "Skip this many rows; repeat until you have collected total items",
            "fields": "Omit for full objects, or card for only name, description, url",
            "scope": (
                "Language board slug such as python or c++ (see overview.scopes). "
                "Boards default to the main board; repos/search default to every board"
            ),
        },
    }


def _openapi() -> dict:
    base = public_base()
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "GitHub Stars Surge API",
            "version": "1.0.0",
            "description": _catalog()["description"],
        },
        "servers": [{"url": base}],
        "paths": {
            "/api": {"get": {"summary": "API catalog"}},
            "/api/v1/overview": {"get": {"summary": "Dataset overview"}},
            "/api/v1/periods": {"get": {"summary": "List stored periods"}},
            "/api/v1/snapshots/{range}": {"get": {"summary": "Latest snapshot for a range"}},
            "/api/v1/snapshots/{range}/{period}": {"get": {"summary": "One snapshot"}},
            "/api/v1/repos": {"get": {"summary": "Aggregated unique repositories"}},
            "/api/v1/repos/{name}": {"get": {"summary": "Repository history"}},
            "/api/v1/search": {"get": {"summary": "Keyword search"}},
            "/api/v1/prompts": {"get": {"summary": "Example agent prompts"}},
            "/feed.xml": {"get": {"summary": "Atom feed of NEW repos"}},
        },
    }


@api_bp.route("/api", methods=["GET", "OPTIONS"])
def api_index():
    if request.method == "OPTIONS":
        return ("", 204)
    return _ok(**_catalog())


@api_bp.route("/api/openapi.json")
def openapi_spec():
    return jsonify(_openapi())


@api_bp.route("/api/v1/overview")
def api_overview():
    return _ok(data=db.overview())


@api_bp.route("/api/v1/periods")
def api_periods():
    time_range = _optional_range()
    if _failed(time_range):
        return time_range
    scope = _board_scope()
    return _ok(range=time_range, scope=scope, data=db.list_all_periods(time_range, scope))


@api_bp.route("/api/v1/snapshots/<time_range>", defaults={"period": None})
@api_bp.route("/api/v1/snapshots/<time_range>/<period>")
def api_snapshot(time_range: str, period: str | None):
    if time_range not in TIME_RANGES:
        return _error(f"unknown range '{time_range}'. Use {', '.join(TIME_RANGES)}.")
    scope = _board_scope()
    report = db.get_report(time_range, period, scope)
    if not report:
        label = period or "latest"
        board = f"{time_range}[{scope}]" if scope else time_range
        return _error(f"no snapshot for {board}/{label}", 404)
    if _wants_card():
        report = {**report, "repos": db.as_repo_cards(report["repos"])}
    return _ok(data=report)


@api_bp.route("/api/v1/repos")
def api_repos():
    time_range = _optional_range()
    if _failed(time_range):
        return time_range
    limit = _parse_limit()
    if _failed(limit):
        return limit
    offset = _parse_offset()
    if _failed(offset):
        return offset
    min_stars = _parse_min_stars()
    if _failed(min_stars):
        return min_stars

    sort = request.args.get("sort", "peak_stars")
    if sort not in db.REPO_SORTS:
        return _error(f"unknown sort '{sort}'. Use {', '.join(db.REPO_SORTS)}.")

    try:
        result = db.list_unique_repos(
            keyword=request.args.get("q"),
            time_range=time_range,
            period=request.args.get("period"),
            language=request.args.get("language"),
            min_stars=min_stars,
            sort=sort,
            limit=limit,
            offset=offset,
            scope=_filter_scope(),
        )
    except ValueError as exc:
        return _error(str(exc))

    return _ok(
        total=result["total"],
        limit=limit,
        offset=offset,
        sort=sort,
        data=_maybe_cards(result["items"]),
    )


@api_bp.route("/api/v1/repos/<path:name>")
def api_repo_detail(name: str):
    report = db.get_repo_history(name)
    if not report:
        return _error(f"repository '{name}' not found", 404)
    if _wants_card():
        report = db.repo_card(report)
    return _ok(data=report)


@api_bp.route("/api/v1/search")
def api_search():
    query = (request.args.get("q") or "").strip()
    if not query:
        return _error("q is required")

    time_range = _optional_range()
    if _failed(time_range):
        return time_range
    limit = _parse_limit()
    if _failed(limit):
        return limit
    offset = _parse_offset()
    if _failed(offset):
        return offset
    min_stars = _parse_min_stars()
    if _failed(min_stars):
        return min_stars

    sort = request.args.get("sort", "relevance")
    if sort not in db.SEARCH_SORTS:
        return _error(f"unknown sort '{sort}'. Use {', '.join(db.SEARCH_SORTS)}.")

    result = db.search_repos(
        query,
        time_range=time_range,
        period=request.args.get("period"),
        language=request.args.get("language"),
        min_stars=min_stars,
        sort=sort,
        limit=limit,
        offset=offset,
        scope=_filter_scope(),
    )
    return _ok(
        q=query,
        total=result["total"],
        limit=limit,
        offset=offset,
        sort=sort,
        data=_maybe_cards(result["items"]),
    )


@api_bp.route("/api/v1/prompts")
def api_prompts():
    return _ok(lang=i18n.current_lang(), data=i18n.example_prompts(i18n.current_lang()))


@docs_bp.route("/docs")
def docs_page():
    lang = i18n.current_lang()
    catalog = _catalog()
    endpoints = [
        {
            **item,
            "description": i18n.translate(lang, f"endpoint_{item['path']}"),
        }
        for item in catalog["endpoints"]
    ]
    param_keys = (
        "range",
        "period",
        "q",
        "language",
        "min_stars",
        "sort",
        "limit",
        "offset",
        "fields",
        "scope",
    )
    parameters = [
        (
            key,
            i18n.translate(
                lang,
                f"param_{key}",
                default_limit=DEFAULT_LIMIT,
                max_limit=MAX_LIMIT,
            ),
        )
        for key in param_keys
    ]
    prompts = i18n.example_prompts(lang)
    return render_template(
        "api.html",
        base_url=public_base(),
        ranges=TIME_RANGES,
        range_labels=i18n.range_labels(lang),
        prompts=prompts,
        default_limit=DEFAULT_LIMIT,
        max_limit=MAX_LIMIT,
        catalog=catalog,
        endpoints=endpoints,
        parameters=parameters,
        active_nav="docs",
    )
