import os
import json
import copy
import hmac
import secrets
import logging
import html
from datetime import datetime, timezone
from contextlib import contextmanager
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
from urllib.parse import urlparse

from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, jsonify
from sqlalchemy import create_engine, Integer, String, Text, DateTime, select, desc, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.exc import SQLAlchemyError

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("ghost-site")

APP_ENV = os.getenv("APP_ENV", "development").lower()
SECRET_KEY = os.getenv("SECRET_KEY", "development-only-change-this-secret")
if APP_ENV == "production" and SECRET_KEY == "development-only-change-this-secret":
    raise RuntimeError("Set a strong SECRET_KEY environment variable before production deployment.")

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=(APP_ENV == "production"),
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,
    PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
)

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///ghost.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

engine_options = {"pool_pre_ping": True}
if DATABASE_URL.startswith("sqlite:"):
    engine_options["connect_args"] = {"check_same_thread": False}
engine = create_engine(DATABASE_URL, **engine_options)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class SiteSettings(Base):
    __tablename__ = "site_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    data: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Inquiry(Base):
    __tablename__ = "inquiries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    contact: Mapped[str] = mapped_column(String(180), nullable=False)
    service: Mapped[str] = mapped_column(String(160), nullable=False)
    details: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(24), default="new", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


DEFAULT_SETTINGS = {
    "brand": "GHOST",
    "english_tagline": "DIGITAL DEVELOPMENT & TECHNOLOGY",
    "hero_kicker": "نحوّل الأفكار إلى حلول رقمية متقنة",
    "hero_title": "حلول تقنية وخدمات رقمية",
    "hero_description": "نصمم ونبرمج ونطور حلولك الرقمية؛ من المواقع والتطبيقات إلى الأنظمة السحابية والأمن السيبراني. نبدأ بفهم فكرتك، ونبني لها تجربة رقمية تليق بطموحك.",
    "hero_button": "ابدأ مشروعك الآن",
    "about_title": "تقنية تصنع فرقاً حقيقياً",
    "about_description": "في GHOST نؤمن أن الحل الرقمي الناجح يجمع بين الفكرة الواضحة، والتصميم المدروس، والبرمجة المتقنة. نعمل على بناء وتطوير حلول تقنية تساعد الأفراد والشركات على تقديم خدماتهم بصورة أكثر احترافية.",
    "email": "ghostteam7011@gmail.com",
    "telegram": "https://t.me/ki7011",
    "notice": "",
    "services": [
        {"title": "المواقع الإلكترونية", "description": "تصميم وبرمجة مواقع احترافية سريعة ومتجاوبة تعكس هوية مشروعك وتعمل على مختلف الأجهزة.", "number": "01"},
        {"title": "التطبيقات", "description": "تطوير تطبيقات الويب والحلول التفاعلية لتسهيل الخدمات وتحسين تجربة المستخدم.", "number": "02"},
        {"title": "الأمن السيبراني", "description": "اختبار أمان الخدمات والأنظمة الرقمية بموافقة أصحابها، ورصد نقاط الضعف ورفع مستوى الحماية.", "number": "03"},
        {"title": "الأنظمة السحابية", "description": "بناء وتطوير الأنظمة والحلول السحابية وربط الخدمات بما يناسب احتياج العمل.", "number": "04"},
        {"title": "خدمات التواصل الاجتماعي", "description": "خدمات تطوير وإدارة الحضور الرقمي وحسابات ومنصات التواصل الاجتماعي.", "number": "05"},
        {"title": "حلول رقمية مخصصة", "description": "تصميم وبرمجة أدوات وأنظمة مخصصة لتحويل احتياجاتك إلى منتجات رقمية عملية.", "number": "06"},
    ],
    "projects": [],
    "socials": [
        {"name": "Telegram", "url": "https://t.me/ki7011"},
    ],
}


@contextmanager
def db_session():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_settings(db=None):
    own = db is None
    if own:
        db = SessionLocal()
    try:
        row = db.get(SiteSettings, 1)
        if not row:
            return copy.deepcopy(DEFAULT_SETTINGS)
        try:
            data = json.loads(row.data)
        except (TypeError, json.JSONDecodeError):
            data = {}
        merged = copy.deepcopy(DEFAULT_SETTINGS)
        merged.update(data)
        return merged
    finally:
        if own:
            db.close()


def save_settings(data, db=None):
    own = db is None
    if own:
        db = SessionLocal()
    try:
        row = db.get(SiteSettings, 1)
        serialized = json.dumps(data, ensure_ascii=False)
        if row:
            row.data = serialized
            row.updated_at = datetime.now(timezone.utc)
        else:
            db.add(SiteSettings(id=1, data=serialized, updated_at=datetime.now(timezone.utc)))
        if own:
            db.commit()
    except Exception:
        if own:
            db.rollback()
        raise
    finally:
        if own:
            db.close()


def init_db():
    Base.metadata.create_all(engine)
    with db_session() as db:
        if not db.get(SiteSettings, 1):
            db.add(SiteSettings(id=1, data=json.dumps(DEFAULT_SETTINGS, ensure_ascii=False), updated_at=datetime.now(timezone.utc)))


init_db()


def csrf_token():
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


app.jinja_env.globals["csrf_token"] = csrf_token


def check_csrf():
    supplied = request.form.get("_csrf", "")
    expected = session.get("_csrf", "")
    if not supplied or not expected or not hmac.compare_digest(supplied, expected):
        abort(400, description="انتهت صلاحية النموذج. حدّث الصفحة ثم أعد المحاولة.")


def is_admin():
    return session.get("is_admin") is True


def admin_password_configured():
    return bool(os.getenv("ADMIN_PASSWORD"))


def clean_text(value, max_len=2000):
    return (value or "").strip()[:max_len]


def valid_http_url(value):
    try:
        parsed = urlparse(value)
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def tg_api(method, payload):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return False, "TELEGRAM_BOT_TOKEN is not configured"
    url = f"https://api.telegram.org/bot{token}/{method}"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=12) as response:
            result = json.loads(response.read().decode("utf-8"))
            return bool(result.get("ok")), result.get("description", "")
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        log.warning("Telegram API request failed: %s", exc)
        return False, str(exc)


def notify_admins(text):
    ids = [x.strip() for x in os.getenv("TELEGRAM_ADMIN_IDS", "").split(",") if x.strip()]
    for chat_id in ids:
        tg_api("sendMessage", {"chat_id": chat_id, "text": text, "disable_web_page_preview": True})


def command_text(chat_id, text):
    tg_api("sendMessage", {"chat_id": chat_id, "text": text, "disable_web_page_preview": True})


def telegram_admin_ids():
    return {x.strip() for x in os.getenv("TELEGRAM_ADMIN_IDS", "").split(",") if x.strip()}


def bot_handle_message(message):
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    from_user = message.get("from") or {}
    user_id = str(from_user.get("id", ""))
    text = (message.get("text") or "").strip()
    if not chat_id or not text:
        return

    if text.split()[0].split("@")[0].lower() == "/id":
        command_text(chat_id, f"معرّف تيليجرام الخاص بك (Telegram ID): {user_id}\nأضفه في متغير TELEGRAM_ADMIN_IDS داخل إعدادات الاستضافة.")
        return

    if user_id not in telegram_admin_ids():
        command_text(chat_id, "هذا البوت مخصص لإدارة GHOST. حسابك غير مضاف كمسؤول. أرسل /id لمعرفة رقم Telegram ID الخاص بك.")
        return

    command, _, argument = text.partition(" ")
    command = command.split("@")[0].lower()
    argument = argument.strip()
    settings = get_settings()

    if command in ("/start", "/help"):
        command_text(chat_id,
            "مرحباً بك في لوحة تحكم GHOST عبر تيليجرام.\n\n"
            "/stats — إحصائيات الطلبات\n"
            "/requests — آخر الطلبات\n"
            "/done رقم — إغلاق طلب\n"
            "/title النص — تعديل عنوان الواجهة\n"
            "/description النص — تعديل وصف الواجهة\n"
            "/notice النص — نشر تنبيه بالموقع\n"
            "/notice_off — إخفاء التنبيه\n"
            "/addservice عنوان | وصف — إضافة خدمة\n"
            "/delservice رقم — حذف خدمة\n"
            "/addproject عنوان | تصنيف | وصف — إضافة مشروع\n"
            "/delproject رقم — حذف مشروع\n"
            "/site — بيانات الموقع والتواصل")
        return

    if command == "/stats":
        with db_session() as db:
            total = db.scalar(select(func.count()).select_from(Inquiry)) or 0
            new_count = db.scalar(select(func.count()).select_from(Inquiry).where(Inquiry.status == "new")) or 0
            done_count = db.scalar(select(func.count()).select_from(Inquiry).where(Inquiry.status == "done")) or 0
        command_text(chat_id, f"إحصائيات GHOST\nإجمالي الطلبات: {total}\nالجديدة: {new_count}\nالمكتملة: {done_count}")
        return

    if command == "/requests":
        with db_session() as db:
            rows = db.scalars(select(Inquiry).where(Inquiry.status == "new").order_by(desc(Inquiry.created_at)).limit(10)).all()
        if not rows:
            command_text(chat_id, "لا توجد طلبات جديدة حالياً.")
        else:
            lines = ["أحدث الطلبات الجديدة:"]
            for row in rows:
                lines.append(f"#{row.id} | {row.name} | {row.service}\nالتواصل: {row.contact}\n{row.details[:180]}")
            command_text(chat_id, "\n\n".join(lines))
        return

    if command == "/done":
        try:
            item_id = int(argument)
        except ValueError:
            command_text(chat_id, "استخدم الأمر هكذا: /done 12")
            return
        with db_session() as db:
            item = db.get(Inquiry, item_id)
            if item:
                item.status = "done"
        command_text(chat_id, f"تم تحديث حالة الطلب #{item_id}." if item else "لم أجد هذا الطلب.")
        return

    if command == "/title" and argument:
        settings["hero_title"] = argument[:120]
        save_settings(settings)
        command_text(chat_id, "تم تحديث العنوان الرئيسي للموقع.")
        return

    if command == "/description" and argument:
        settings["hero_description"] = argument[:600]
        save_settings(settings)
        command_text(chat_id, "تم تحديث وصف الواجهة الرئيسية.")
        return

    if command == "/notice" and argument:
        settings["notice"] = argument[:240]
        save_settings(settings)
        command_text(chat_id, "تم نشر التنبيه أعلى الموقع.")
        return

    if command == "/notice_off":
        settings["notice"] = ""
        save_settings(settings)
        command_text(chat_id, "تم إخفاء التنبيه من الموقع.")
        return

    if command == "/addservice":
        parts = [x.strip() for x in argument.split("|", 1)]
        if len(parts) != 2 or not all(parts):
            command_text(chat_id, "استخدم: /addservice عنوان الخدمة | وصف الخدمة")
            return
        services = settings.get("services", [])
        services.append({"title": parts[0][:90], "description": parts[1][:280], "number": f"{len(services)+1:02d}"})
        settings["services"] = services
        save_settings(settings)
        command_text(chat_id, "تمت إضافة الخدمة إلى الموقع.")
        return

    if command == "/delservice":
        try:
            idx = int(argument) - 1
            services = settings.get("services", [])
            if idx < 0 or idx >= len(services):
                raise ValueError
            removed = services.pop(idx)
            for n, service in enumerate(services, 1):
                service["number"] = f"{n:02d}"
            settings["services"] = services
            save_settings(settings)
            command_text(chat_id, f"تم حذف الخدمة: {removed.get('title', '')}")
        except ValueError:
            command_text(chat_id, "استخدم رقم الخدمة كما يظهر في الموقع، مثال: /delservice 2")
        return

    if command == "/addproject":
        parts = [x.strip() for x in argument.split("|", 2)]
        if len(parts) != 3 or not all(parts):
            command_text(chat_id, "استخدم: /addproject اسم المشروع | التصنيف | وصف مختصر")
            return
        projects = settings.get("projects", [])
        projects.append({"title": parts[0][:100], "category": parts[1][:70], "description": parts[2][:260], "image": ""})
        settings["projects"] = projects
        save_settings(settings)
        command_text(chat_id, "تمت إضافة المشروع إلى قسم أعمالنا.")
        return

    if command == "/delproject":
        try:
            idx = int(argument) - 1
            projects = settings.get("projects", [])
            if idx < 0 or idx >= len(projects):
                raise ValueError
            removed = projects.pop(idx)
            settings["projects"] = projects
            save_settings(settings)
            command_text(chat_id, f"تم حذف المشروع: {removed.get('title', '')}")
        except ValueError:
            command_text(chat_id, "استخدم رقم المشروع كما يظهر في لوحة الإدارة، مثال: /delproject 1")
        return

    if command == "/site":
        site_url = os.getenv("SITE_URL", request.url_root.rstrip("/"))
        command_text(chat_id, f"موقع GHOST: {site_url}\nالبريد: {settings.get('email','')}\nتيليجرام: {settings.get('telegram','')}")
        return

    command_text(chat_id, "الأمر غير معروف. أرسل /help لعرض قائمة الأوامر.")


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


@app.get("/")
def home():
    return render_template("index.html", settings=get_settings(), sent=(request.args.get("sent") == "1"))


@app.post("/submit")
def submit_inquiry():
    check_csrf()
    # Honeypot field; real visitors never see or fill it.
    if request.form.get("company_website", "").strip():
        return redirect(url_for("home", sent=1) + "#contact")
    name = clean_text(request.form.get("name"), 120)
    contact = clean_text(request.form.get("contact"), 180)
    service = clean_text(request.form.get("service"), 160)
    details = clean_text(request.form.get("details"), 1800)
    if not name or not contact or not service:
        flash("يرجى تعبئة الاسم ووسيلة التواصل ونوع الخدمة.", "error")
        return redirect(url_for("home") + "#contact")
    with db_session() as db:
        inquiry = Inquiry(name=name, contact=contact, service=service, details=details, status="new")
        db.add(inquiry)
        db.flush()
        new_id = inquiry.id
    message = (
        "طلب جديد من موقع GHOST\n"
        f"رقم الطلب: #{new_id}\n"
        f"الاسم: {name}\n"
        f"التواصل: {contact}\n"
        f"الخدمة: {service}\n"
        f"التفاصيل: {details or 'لم يضف تفاصيل'}"
    )
    notify_admins(message)
    return redirect(url_for("home", sent=1) + "#contact")


@app.get("/health")
def health():
    try:
        with db_session() as db:
            db.execute(select(1))
        return jsonify({"ok": True, "service": "GHOST website"})
    except SQLAlchemyError:
        return jsonify({"ok": False, "service": "GHOST website"}), 503


@app.post("/telegram/webhook")
def telegram_webhook():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    if not token or not secret:
        return jsonify({"ok": False, "error": "Telegram webhook is not configured"}), 503
    incoming = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not hmac.compare_digest(incoming, secret):
        abort(403)
    update = request.get_json(silent=True) or {}
    message = update.get("message") or update.get("edited_message")
    if message:
        try:
            bot_handle_message(message)
        except Exception:
            log.exception("Telegram update handling failed")
    return jsonify({"ok": True})


@app.get("/admin")
def admin():
    if not is_admin():
        return redirect(url_for("admin_login"))
    settings = get_settings()
    with db_session() as db:
        inquiries = db.scalars(select(Inquiry).order_by(desc(Inquiry.created_at)).limit(60)).all()
        total = db.scalar(select(func.count()).select_from(Inquiry)) or 0
        new_count = db.scalar(select(func.count()).select_from(Inquiry).where(Inquiry.status == "new")) or 0
    return render_template("admin.html", settings=settings, inquiries=inquiries, total=total, new_count=new_count)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if is_admin():
        return redirect(url_for("admin"))
    if request.method == "POST":
        check_csrf()
        configured = os.getenv("ADMIN_PASSWORD", "")
        username = os.getenv("ADMIN_USERNAME", "admin")
        entered_user = request.form.get("username", "")
        entered_password = request.form.get("password", "")
        if configured and hmac.compare_digest(entered_user, username) and hmac.compare_digest(entered_password, configured):
            session.clear()
            session["is_admin"] = True
            session.permanent = True
            csrf_token()
            return redirect(url_for("admin"))
        flash("بيانات الدخول غير صحيحة أو لم يتم إعداد كلمة المرور في الاستضافة.", "error")
    return render_template("admin_login.html", password_configured=admin_password_configured())


@app.post("/admin/logout")
def admin_logout():
    if not is_admin():
        return redirect(url_for("admin_login"))
    check_csrf()
    session.clear()
    return redirect(url_for("home"))


@app.post("/admin/save")
def admin_save():
    if not is_admin():
        abort(403)
    check_csrf()
    settings = get_settings()
    for field, limit in {
        "hero_kicker": 140, "hero_title": 120, "hero_description": 600,
        "hero_button": 70, "about_title": 120, "about_description": 900,
        "email": 180, "telegram": 240, "notice": 240,
    }.items():
        settings[field] = clean_text(request.form.get(field), limit)
    settings["brand"] = clean_text(request.form.get("brand"), 40) or "GHOST"
    settings["english_tagline"] = clean_text(request.form.get("english_tagline"), 100)

    services = []
    titles = request.form.getlist("service_title[]")
    descriptions = request.form.getlist("service_description[]")
    for idx, title in enumerate(titles):
        title = clean_text(title, 90)
        description = clean_text(descriptions[idx] if idx < len(descriptions) else "", 280)
        if title and description:
            services.append({"title": title, "description": description, "number": f"{len(services)+1:02d}"})
    settings["services"] = services

    projects = []
    p_titles = request.form.getlist("project_title[]")
    p_categories = request.form.getlist("project_category[]")
    p_descriptions = request.form.getlist("project_description[]")
    p_images = request.form.getlist("project_image[]")
    for idx, title in enumerate(p_titles):
        title = clean_text(title, 100)
        category = clean_text(p_categories[idx] if idx < len(p_categories) else "", 70)
        description = clean_text(p_descriptions[idx] if idx < len(p_descriptions) else "", 260)
        image_url = clean_text(p_images[idx] if idx < len(p_images) else "", 500)
        if title and category and description:
            if image_url and not valid_http_url(image_url):
                image_url = ""
            projects.append({"title": title, "category": category, "description": description, "image": image_url})
    settings["projects"] = projects

    social_names = request.form.getlist("social_name[]")
    social_urls = request.form.getlist("social_url[]")
    socials = []
    for idx, name in enumerate(social_names):
        name = clean_text(name, 40)
        link = clean_text(social_urls[idx] if idx < len(social_urls) else "", 400)
        if name and valid_http_url(link):
            socials.append({"name": name, "url": link})
    settings["socials"] = socials
    save_settings(settings)
    flash("تم حفظ تعديلات الموقع بنجاح.", "success")
    return redirect(url_for("admin") + "#content")


@app.post("/admin/inquiries/<int:item_id>/status")
def update_inquiry_status(item_id):
    if not is_admin():
        abort(403)
    check_csrf()
    status = request.form.get("status")
    if status not in ("new", "done"):
        abort(400)
    with db_session() as db:
        item = db.get(Inquiry, item_id)
        if item:
            item.status = status
    flash("تم تحديث حالة الطلب.", "success")
    return redirect(url_for("admin") + "#inquiries")


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", code=400, message=getattr(error, "description", "طلب غير صالح")), 400


@app.errorhandler(403)
def forbidden(_error):
    return render_template("error.html", code=403, message="ليس لديك صلاحية للوصول إلى هذه الصفحة."), 403


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)
