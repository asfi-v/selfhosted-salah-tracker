import secrets
from datetime import date, datetime, timedelta
from functools import wraps
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from flask import (
    Blueprint,
    abort,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from . import db
from .config import (
    CALCULATION_METHODS,
    COMMON_TIMEZONES,
    PRAYER_NAMES,
    get_local_now,
    load_settings,
    save_settings,
    validate_settings_form,
)
from .prayer_times import (
    fetch_display_schedule,
    fetch_prayer_timings,
    find_next_prayer,
    format_display_time,
)
from .reflections import BUILTIN_REFLECTIONS, get_reflection
from .weather import fetch_weather_forecast

bp = Blueprint("main", __name__)

END_NOTES = {
    "Fajr": "at sunrise",
    "Dhuhr": "when Asr begins",
    "Asr": "at sunset",
    "Maghrib": "when Isha begins",
    "Isha": "middle of the night",
}


def _current_settings() -> dict:
    return load_settings(current_app.config["SETTINGS_PATH"])


def _resolve_date(raw_value: str | None, today: date) -> date:
    if not raw_value:
        return today
    try:
        parsed = date.fromisoformat(str(raw_value).strip())
    except ValueError:
        return today
    if parsed > today:
        return today
    return parsed


def _parse_strict_date(raw_value: str | None, today: date) -> date | None:
    if not raw_value:
        return today
    try:
        return date.fromisoformat(str(raw_value).strip())
    except ValueError:
        return None


def _active_user(users: list[dict]) -> dict | None:
    uid = session.get("user_id")
    if uid is None:
        return None
    for user in users:
        if user["id"] == uid:
            return user
    session.pop("user_id", None)
    return None


def _is_same_origin_post() -> bool:
    fetch_site = request.headers.get("Sec-Fetch-Site")
    if fetch_site not in (None, "same-origin", "none"):
        return False
    origin = request.headers.get("Origin")
    if origin:
        parsed = urlparse(origin)
        if parsed.netloc and parsed.netloc != request.host:
            return False
    return True


def _safe_next_url(raw_next: str | None, default_endpoint: str = "main.settings_page") -> str:
    if raw_next and raw_next.startswith("/") and not raw_next.startswith("//") and "\\" not in raw_next:
        return raw_next
    return url_for(default_endpoint)


def _is_admin_authenticated() -> bool:
    if not session.get("is_admin"):
        return False
    admin = db.get_admin()
    if not admin:
        return False
    stored_ver = str(session.get("admin_ver", ""))
    return bool(stored_ver) and secrets.compare_digest(stored_ver, admin["session_version"])


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not _is_admin_authenticated():
            if db.get_admin() is None:
                return redirect(url_for("main.admin_setup", next=url_for("main.settings_page")))
            return redirect(url_for("main.admin_login", next=url_for("main.settings_page")))
        return view(*args, **kwargs)
    return wrapped


def _redirect_dashboard(selected_iso: str, today_iso: str):
    if selected_iso == today_iso:
        return redirect(url_for("main.dashboard"))
    return redirect(url_for("main.dashboard", date=selected_iso))


def _combine_local(day: date, hhmm: str, tz: ZoneInfo) -> datetime | None:
    if not hhmm or hhmm == "--:--":
        return None
    try:
        hh, mm = (int(part) for part in hhmm.split(":"))
        return datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
    except ValueError:
        return None


@bp.app_context_processor
def inject_globals():
    cfg = _current_settings()
    admin = db.get_admin()
    return {
        "app_title": cfg["app_title"],
        "time_format": cfg["time_format"],
        "is_admin": _is_admin_authenticated(),
        "admin_configured": admin is not None,
    }


@bp.route("/healthz")
def healthz():
    return jsonify({"status": "ok"}), 200


@bp.route("/")
def dashboard():
    cfg = _current_settings()
    local_now = get_local_now(cfg)
    today = local_now.date()
    selected_date = _resolve_date(request.args.get("date"), today)
    selected_iso = selected_date.isoformat()
    today_iso = today.isoformat()

    users = db.list_users()
    active_user = _active_user(users)

    if active_user is None:
        return render_template(
            "welcome.html",
            users=users,
            selected_date=selected_iso,
            active_nav="today",
            active_user=None,
        )

    timings_24h, timings_ok = fetch_prayer_timings(selected_date, cfg)
    display_times = {
        name: format_display_time(timings_24h.get(name, "--:--"), cfg["time_format"])
        for name in PRAYER_NAMES
    }

    is_today = selected_date == today
    next_prayer = find_next_prayer(timings_24h, local_now) if is_today and timings_ok else None
    if next_prayer:
        next_prayer["display_time"] = format_display_time(next_prayer["time_24h"], cfg["time_format"])

    prayers = db.get_user_prayers_for_date(active_user["id"], selected_iso)
    household = db.get_household_progress(selected_iso)
    completed_count = sum(1 for item in prayers if item["completed"])

    reflection = ""
    if cfg.get("show_reflections", True):
        reflection = get_reflection(active_user["id"], selected_date, prayers)

    return render_template(
        "dashboard.html",
        active_nav="today",
        active_user=active_user,
        users=users,
        prayers=prayers,
        display_times=display_times,
        timings_ok=timings_ok,
        completed_count=completed_count,
        progress_pct=int((completed_count / len(PRAYER_NAMES)) * 100),
        household=household,
        prayer_names=PRAYER_NAMES,
        reflection=reflection,
        next_prayer=next_prayer,
        formatted_date=selected_date.strftime("%A, %B %d, %Y"),
        selected_date=selected_iso,
        today_iso=today_iso,
        prev_date=(selected_date - timedelta(days=1)).isoformat(),
        next_date=(selected_date + timedelta(days=1)).isoformat() if selected_date < today else None,
        is_today=is_today,
        timezone_name=cfg["timezone"],
        location_label=(
            f"{cfg['city']}, {cfg['country']}"
            if cfg["mode"] == "city"
            else f"{cfg['latitude']}, {cfg['longitude']}"
        ),
    )


@bp.route("/join", methods=["POST"])
def join():
    cfg = _current_settings()
    today = get_local_now(cfg).date()
    name = (request.form.get("name") or "").strip()
    user = db.get_or_create_user(name, today.isoformat())
    if user:
        session["user_id"] = user["id"]
    selected_date = _resolve_date(request.form.get("date"), today)
    return _redirect_dashboard(selected_date.isoformat(), today.isoformat())


@bp.route("/switch/<int:user_id>")
def switch_user(user_id: int):
    cfg = _current_settings()
    today = get_local_now(cfg).date()
    user = db.get_user(user_id)
    if user:
        session["user_id"] = user["id"]
    selected_date = _resolve_date(request.args.get("date"), today)
    return _redirect_dashboard(selected_date.isoformat(), today.isoformat())


@bp.route("/toggle", methods=["POST"])
def toggle_prayer():
    cfg = _current_settings()
    local_now = get_local_now(cfg)
    today = local_now.date()

    users = db.list_users()
    active_user = _active_user(users)
    if active_user is None:
        return redirect(url_for("main.dashboard"))

    prayer_name = (request.form.get("prayer_name") or "").strip()
    selected_date = _resolve_date(request.form.get("prayer_date"), today)

    if prayer_name in PRAYER_NAMES and selected_date <= today:
        db.toggle_user_prayer(
            active_user["id"],
            prayer_name,
            selected_date.isoformat(),
            local_now.isoformat(timespec="seconds"),
        )
    return _redirect_dashboard(selected_date.isoformat(), today.isoformat())


@bp.route("/analytics")
def analytics():
    cfg = _current_settings()
    today = get_local_now(cfg).date()
    users = db.list_users()
    active_user = _active_user(users)
    if active_user is None:
        return redirect(url_for("main.dashboard"))

    stats = db.get_user_analytics(active_user["id"], today)
    return render_template(
        "analytics.html",
        active_nav="analytics",
        active_user=active_user,
        users=users,
        prayer_names=PRAYER_NAMES,
        stats=stats,
        selected_date=today.isoformat(),
        timezone_name=cfg["timezone"],
    )


# --- Admin auth routes ---

@bp.route("/admin/setup", methods=["GET", "POST"])
def admin_setup():
    if db.get_admin() is not None:
        return redirect(url_for("main.admin_login", next=request.args.get("next") or request.form.get("next")))

    users = db.list_users()
    active_user = _active_user(users)
    next_url = _safe_next_url(request.args.get("next") or request.form.get("next"))
    error = None

    if request.method == "POST":
        if not _is_same_origin_post():
            abort(403)
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        if not username or len(username) < 3:
            error = "Username must be at least 3 characters."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."
        elif password != confirm:
            error = "Passwords do not match."
        else:
            cfg = _current_settings()
            now_iso = get_local_now(cfg).isoformat(timespec="seconds")
            ver = db.create_admin(username, generate_password_hash(password), now_iso)
            if ver is None:
                return redirect(url_for("main.admin_login", next=next_url))
            prev_uid = session.get("user_id")
            session.clear()
            if prev_uid is not None:
                session["user_id"] = prev_uid
            session["is_admin"] = True
            session["admin_ver"] = ver
            session["admin_username"] = username[:40]
            session["settings_notice"] = {"type": "success", "text": "Admin account created and unlocked."}
            return redirect(next_url)

    return render_template(
        "admin_auth.html",
        mode="setup",
        error=error,
        next_url=next_url,
        active_nav="settings",
        active_user=active_user,
        users=users,
    )


@bp.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if db.get_admin() is None:
        return redirect(url_for("main.admin_setup", next=request.args.get("next")))

    users = db.list_users()
    active_user = _active_user(users)
    next_url = _safe_next_url(request.args.get("next") or request.form.get("next"))
    error = None

    if request.method == "POST":
        if not _is_same_origin_post():
            abort(403)
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        admin = db.get_admin()

        if (
            admin
            and admin["username"].lower() == username.lower()
            and check_password_hash(admin["password_hash"], password)
        ):
            prev_uid = session.get("user_id")
            session.clear()
            if prev_uid is not None:
                session["user_id"] = prev_uid
            session["is_admin"] = True
            session["admin_ver"] = admin["session_version"]
            session["admin_username"] = admin["username"]
            session["settings_notice"] = {"type": "success", "text": "Admin unlocked."}
            return redirect(next_url)
        error = "Invalid admin username or password."

    return render_template(
        "admin_auth.html",
        mode="login",
        error=error,
        next_url=next_url,
        active_nav="settings",
        active_user=active_user,
        users=users,
    )


@bp.route("/admin/logout", methods=["POST"])
def admin_logout():
    if not _is_same_origin_post():
        abort(403)
    session.pop("is_admin", None)
    session.pop("admin_ver", None)
    session.pop("admin_username", None)
    session["settings_notice"] = {"type": "success", "text": "Admin session locked."}
    return redirect(url_for("main.settings_page"))


# --- Settings & Admin-only Profile Management ---

@bp.route("/settings", methods=["GET", "POST"])
def settings_page():
    users = db.list_users()
    active_user = _active_user(users)
    saved = False
    error = None

    if request.method == "POST":
        cleaned, error = validate_settings_form(request.form)
        if not error and cleaned is not None:
            save_settings(current_app.config["SETTINGS_PATH"], cleaned)
            saved = True

    cfg = _current_settings()
    today = get_local_now(cfg).date()
    timings_24h, timings_ok = fetch_prayer_timings(today, cfg, force_refresh=saved)
    preview_times = {
        name: format_display_time(timings_24h.get(name, "--:--"), cfg["time_format"])
        for name in PRAYER_NAMES
    }

    admin = db.get_admin()
    notice = session.pop("settings_notice", None)

    return render_template(
        "settings.html",
        active_nav="settings",
        active_user=active_user,
        users=users,
        settings=cfg,
        methods=CALCULATION_METHODS,
        common_timezones=COMMON_TIMEZONES,
        prayer_names=PRAYER_NAMES,
        preview_times=preview_times,
        timings_ok=timings_ok,
        saved=saved,
        error=error,
        notice=notice,
        admin_username=admin["username"] if (admin and _is_admin_authenticated()) else "",
        selected_date=today.isoformat(),
        reflection_mode=current_app.config.get("REFLECTION_MODE", "builtin"),
    )


@bp.route("/settings/admin-account", methods=["POST"])
@admin_required
def update_admin_account():
    if not _is_same_origin_post():
        abort(403)
    admin = db.get_admin()
    current_pw = request.form.get("current_password") or ""
    new_username = (request.form.get("new_username") or "").strip()
    new_pw = request.form.get("new_password") or ""
    confirm_pw = request.form.get("confirm_password") or ""

    if not admin or not check_password_hash(admin["password_hash"], current_pw):
        session["settings_notice"] = {"type": "error", "text": "Current password is incorrect."}
        return redirect(url_for("main.settings_page"))
    if len(new_username) < 3:
        session["settings_notice"] = {"type": "error", "text": "Admin username must be at least 3 characters."}
        return redirect(url_for("main.settings_page"))
    if new_pw:
        if len(new_pw) < 8:
            session["settings_notice"] = {"type": "error", "text": "New password must be at least 8 characters."}
            return redirect(url_for("main.settings_page"))
        if new_pw != confirm_pw:
            session["settings_notice"] = {"type": "error", "text": "New password and confirmation do not match."}
            return redirect(url_for("main.settings_page"))

    pw_hash = generate_password_hash(new_pw) if new_pw else admin["password_hash"]
    cfg = _current_settings()
    now_iso = get_local_now(cfg).isoformat(timespec="seconds")
    new_ver = db.update_admin(new_username, pw_hash, now_iso)
    if new_ver:
        session["admin_ver"] = new_ver
        session["admin_username"] = new_username[:40]
        session["settings_notice"] = {"type": "success", "text": "Admin username/password updated."}
    else:
        session["settings_notice"] = {"type": "error", "text": "Could not update admin account."}
    return redirect(url_for("main.settings_page"))


@bp.route("/settings/add-user", methods=["POST"])
@admin_required
def add_user_admin():
    if not _is_same_origin_post():
        abort(403)
    cfg = _current_settings()
    today = get_local_now(cfg).date()
    name = (request.form.get("name") or "").strip()
    user = db.get_or_create_user(name, today.isoformat())
    if user:
        session["settings_notice"] = {"type": "success", "text": f"Profile '{user['name']}' is ready."}
    else:
        session["settings_notice"] = {"type": "error", "text": "Profile name cannot be empty."}
    return redirect(url_for("main.settings_page"))


@bp.route("/settings/delete-user/<int:user_id>", methods=["POST"])
@admin_required
def remove_user(user_id: int):
    if not _is_same_origin_post():
        abort(403)
    db.delete_user(user_id)
    if session.get("user_id") == user_id:
        session.pop("user_id", None)
    session["settings_notice"] = {"type": "success", "text": "Profile removed."}
    return redirect(url_for("main.settings_page"))


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("main.dashboard"))


# --- Public Wall / Kiosk Display ---

@bp.route("/display")
def display_page():
    cfg = _current_settings()
    loc_label = (
        f"{cfg['city']}, {cfg['country']}"
        if cfg["mode"] == "city"
        else f"{cfg['latitude']}, {cfg['longitude']}"
    )
    return render_template("display.html", location_label=loc_label, timezone_name=cfg["timezone"])


@bp.route("/api/v1/display")
def api_display():
    cfg = _current_settings()
    fmt = request.args.get("fmt")
    if fmt not in ("12h", "24h"):
        fmt = cfg["time_format"]

    local_now = get_local_now(cfg)
    today = local_now.date()
    try:
        tz = ZoneInfo(cfg["timezone"])
    except Exception:
        tz = local_now.tzinfo

    sched, timings_ok = fetch_display_schedule(today, cfg)
    timings = sched["timings"]
    iqamah = sched["iqamah"]

    end_map = {
        "Fajr": sched["sunrise"],
        "Dhuhr": timings.get("Asr", "--:--"),
        "Asr": sched["sunset"],
        "Maghrib": timings.get("Isha", "--:--"),
        "Isha": sched["midnight"],
    }

    windows = []
    for name in PRAYER_NAMES:
        start_dt = _combine_local(today, timings.get(name, "--:--"), tz)
        end_dt = _combine_local(today, end_map.get(name, "--:--"), tz)
        if name == "Isha" and start_dt and end_dt and end_dt <= start_dt:
            end_dt += timedelta(days=1)
        windows.append((name, start_dt, end_dt))

    current_prayer = None
    current_ends_str = "--:--"
    next_name = None
    next_dt = None

    prayers_out = []
    for name, start_dt, end_dt in windows:
        state = "upcoming"
        if start_dt and end_dt:
            if local_now >= end_dt:
                state = "past"
            elif start_dt <= local_now < end_dt:
                state = "active"
                current_prayer = name
                current_ends_str = format_display_time(end_map[name], fmt)
        elif start_dt and local_now >= start_dt:
            state = "past"

        if next_dt is None and start_dt and start_dt > local_now:
            next_name = name
            next_dt = start_dt

        prayers_out.append(
            {
                "name": name,
                "adhan": format_display_time(timings.get(name, "--:--"), fmt),
                "iqamah": format_display_time(iqamah.get(name, "--:--"), fmt),
                "ends": format_display_time(end_map.get(name, "--:--"), fmt),
                "note": END_NOTES[name],
                "state": state,
            }
        )

    # After Isha, point countdown to tomorrow's Fajr
    if next_dt is None and timings_ok:
        tmrw = today + timedelta(days=1)
        tmrw_sched, tmrw_ok = fetch_display_schedule(tmrw, cfg)
        if tmrw_ok:
            fajr_tmrw = _combine_local(tmrw, tmrw_sched["timings"].get("Fajr", "--:--"), tz)
            if fajr_tmrw:
                next_name = "Fajr"
                next_dt = fajr_tmrw

    location_label = (
        f"{cfg['city']}, {cfg['country']}"
        if cfg["mode"] == "city"
        else f"{cfg['latitude']}, {cfg['longitude']}"
    )
    reflection = BUILTIN_REFLECTIONS[today.toordinal() % len(BUILTIN_REFLECTIONS)]

    return jsonify(
        {
            "app_title": cfg["app_title"],
            "location": location_label,
            "timezone": cfg["timezone"],
            "time_format": fmt,
            "timings_ok": timings_ok,
            "server_now_iso": local_now.isoformat(timespec="seconds"),
            "gregorian": local_now.strftime("%A, %d %B %Y"),
            "hijri": sched["hijri"],
            "method": sched["method_name"],
            "sunrise": format_display_time(sched["sunrise"], fmt),
            "sunset": format_display_time(sched["sunset"], fmt),
            "jumuah": format_display_time(sched["jumuah"], fmt),
            "current_prayer": current_prayer,
            "current_ends": current_ends_str,
            "next_prayer": next_name or "--",
            "next_time": format_display_time(next_dt.strftime("%H:%M"), fmt) if next_dt else "--:--",
            "next_iso": next_dt.isoformat() if next_dt else None,
            "prayers": prayers_out,
            "family": db.get_family_7day_analytics(today),
            "weather": fetch_weather_forecast(cfg, current_app.config["DATA_DIR"]),
            "reflection": reflection,
        }
    )


# --- JSON API v1 ---

@bp.route("/api/v1/status")
def api_status():
    cfg = _current_settings()
    local_now = get_local_now(cfg)
    timings_24h, timings_ok = fetch_prayer_timings(local_now.date(), cfg)
    return jsonify(
        {
            "app": cfg["app_title"],
            "date": local_now.date().isoformat(),
            "timezone": cfg["timezone"],
            "method": cfg["method"],
            "school": cfg["school"],
            "timings_ok": timings_ok,
            "timings": timings_24h,
        }
    )


@bp.route("/api/v1/users")
def api_users():
    return jsonify(db.list_users())


@bp.route("/api/v1/prayers/<int:user_id>")
def api_prayers(user_id: int):
    if not db.get_user(user_id):
        return jsonify({"error": "User not found."}), 404
    cfg = _current_settings()
    target = _parse_strict_date(request.args.get("date"), get_local_now(cfg).date())
    if target is None:
        return jsonify({"error": "Invalid date format. Use YYYY-MM-DD."}), 400
    return jsonify(
        {
            "user_id": user_id,
            "date": target.isoformat(),
            "prayers": db.get_user_prayers_for_date(user_id, target.isoformat()),
        }
    )


@bp.route("/api/v1/prayers/<int:user_id>/toggle", methods=["POST"])
def api_toggle_prayer(user_id: int):
    if not db.get_user(user_id):
        return jsonify({"error": "User not found."}), 404
    payload = request.get_json(silent=True) or {}
    prayer_name = payload.get("prayer_name")
    if prayer_name not in PRAYER_NAMES:
        return jsonify({"error": "Invalid prayer_name."}), 400

    cfg = _current_settings()
    local_now = get_local_now(cfg)
    today = local_now.date()
    target = _parse_strict_date(payload.get("prayer_date") or payload.get("date"), today)
    if target is None:
        return jsonify({"error": "Invalid date format. Use YYYY-MM-DD."}), 400
    if target > today:
        return jsonify({"error": "Cannot track prayers for a future date."}), 400

    new_val = db.toggle_user_prayer(
        user_id,
        prayer_name,
        target.isoformat(),
        local_now.isoformat(timespec="seconds"),
    )
    return jsonify(
        {
            "user_id": user_id,
            "prayer_name": prayer_name,
            "prayer_date": target.isoformat(),
            "completed": new_val,
        }
    )


@bp.route("/api/v1/social")
def api_social():
    cfg = _current_settings()
    target = _parse_strict_date(request.args.get("date"), get_local_now(cfg).date())
    if target is None:
        return jsonify({"error": "Invalid date format. Use YYYY-MM-DD."}), 400
    return jsonify({"date": target.isoformat(), "members": db.get_household_progress(target.isoformat())})


@bp.route("/api/v1/analytics/<int:user_id>")
def api_analytics(user_id: int):
    if not db.get_user(user_id):
        return jsonify({"error": "User not found."}), 404
    cfg = _current_settings()
    today = get_local_now(cfg).date()
    return jsonify(db.get_user_analytics(user_id, today))
