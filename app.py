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
import uuid

from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, jsonify, Response
from sqlalchemy import create_engine, Integer, String, Text, DateTime, LargeBinary, select, desc, func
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


class MediaAsset(Base):
    __tablename__ = "media_assets"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    content_type: Mapped[str] = mapped_column(String(80), nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class BotState(Base):
    __tablename__ = "telegram_bot_states"
    user_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    chat_id: Mapped[str] = mapped_column(String(40), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    payload: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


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
    "hero_image": "",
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


def save_media_asset(key, content_type, data):
    with db_session() as db:
        row = db.get(MediaAsset, key)
        if row:
            row.content_type = content_type
            row.data = data
            row.updated_at = datetime.now(timezone.utc)
        else:
            db.add(MediaAsset(key=key, content_type=content_type, data=data, updated_at=datetime.now(timezone.utc)))


def delete_media_asset(key):
    if not key:
        return
    with db_session() as db:
        row = db.get(MediaAsset, key)
        if row:
            db.delete(row)


def remove_local_media(url):
    if isinstance(url, str) and url.startswith("/media/"):
        delete_media_asset(url.rsplit("/", 1)[-1].split("?", 1)[0])


def set_bot_state(user_id, chat_id, action, payload=None):
    with db_session() as db:
        row = db.get(BotState, str(user_id))
        serialized = json.dumps(payload or {}, ensure_ascii=False)
        if row:
            row.chat_id = str(chat_id)
            row.action = action
            row.payload = serialized
            row.updated_at = datetime.now(timezone.utc)
        else:
            db.add(BotState(user_id=str(user_id), chat_id=str(chat_id), action=action,
                            payload=serialized, updated_at=datetime.now(timezone.utc)))


def get_bot_state(user_id):
    with SessionLocal() as db:
        row = db.get(BotState, str(user_id))
        if not row:
            return None
        try:
            payload = json.loads(row.payload or "{}")
        except (TypeError, json.JSONDecodeError):
            payload = {}
        return {"chat_id": row.chat_id, "action": row.action, "payload": payload}


def clear_bot_state(user_id):
    with db_session() as db:
        row = db.get(BotState, str(user_id))
        if row:
            db.delete(row)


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


def telegram_api_result(method, payload):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return False, None, "TELEGRAM_BOT_TOKEN is not configured"
    url = f"https://api.telegram.org/bot{token}/{method}"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=18) as response:
            result = json.loads(response.read().decode("utf-8"))
        return bool(result.get("ok")), result.get("result"), result.get("description", "")
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        log.warning("Telegram API request failed (%s)", type(exc).__name__)
        return False, None, "تعذر الاتصال بتيليجرام. تحقق من إعدادات البوت والاستضافة."


def tg_api(method, payload):
    ok, _data, error = telegram_api_result(method, payload)
    return ok, error


def command_text(chat_id, text, reply_markup=None):
    payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    tg_api("sendMessage", payload)


def notify_admins(text):
    for chat_id in telegram_admin_ids():
        command_text(chat_id, text)


def telegram_admin_ids():
    return {x.strip() for x in os.getenv("TELEGRAM_ADMIN_IDS", "").split(",") if x.strip()}


SETTING_FIELDS = {
    "title": ("hero_title", "العنوان الرئيسي", 120),
    "kicker": ("hero_kicker", "السطر التمهيدي", 140),
    "description": ("hero_description", "وصف الواجهة الرئيسية", 600),
    "button": ("hero_button", "نص الزر الرئيسي", 70),
    "about_title": ("about_title", "عنوان من نحن", 120),
    "about_description": ("about_description", "وصف من نحن", 900),
    "notice": ("notice", "التنبيه أعلى الموقع", 240),
    "email": ("email", "البريد الإلكتروني", 180),
    "telegram": ("telegram", "رابط تيليجرام", 240),
}


def main_keyboard():
    return {"inline_keyboard": [
        [{"text": "✏️ تعديل محتوى الموقع", "callback_data": "content"}],
        [{"text": "🧩 إدارة الخدمات", "callback_data": "services"}, {"text": "🖼 الأعمال والصور", "callback_data": "projects"}],
        [{"text": "📩 طلبات العملاء", "callback_data": "requests"}, {"text": "📊 الإحصائيات", "callback_data": "stats"}],
        [{"text": "🌐 بيانات الموقع", "callback_data": "site"}],
    ]}


def content_keyboard():
    labels = [
        ("العنوان الرئيسي", "content:title"), ("السطر التمهيدي", "content:kicker"),
        ("وصف الواجهة", "content:description"), ("نص الزر", "content:button"),
        ("عنوان من نحن", "content:about_title"), ("وصف من نحن", "content:about_description"),
        ("التنبيه", "content:notice"), ("البريد", "content:email"),
        ("رابط تيليجرام", "content:telegram"),
    ]
    rows = []
    for i in range(0, len(labels), 2):
        row = [{"text": labels[i][0], "callback_data": labels[i][1]}]
        if i + 1 < len(labels):
            row.append({"text": labels[i + 1][0], "callback_data": labels[i + 1][1]})
        rows.append(row)
    rows.append([{"text": "إخفاء التنبيه", "callback_data": "noticeoff"}])
    rows.append([{"text": "↩️ القائمة الرئيسية", "callback_data": "home"}])
    return {"inline_keyboard": rows}


def send_main_menu(chat_id, greeting=False):
    title = "مرحباً بك في مركز التحكم الخاص بموقع GHOST." if greeting else "لوحة تحكم GHOST — اختر القسم الذي تريد إدارته:"
    command_text(chat_id, title, main_keyboard())


def show_services(chat_id):
    settings = get_settings()
    rows = []
    for i, service in enumerate(settings.get("services", [])[:18]):
        name = (service.get("title") or f"خدمة {i+1}")[:24]
        rows.append([
            {"text": f"✏️ {i+1}. {name}", "callback_data": f"svc:edit:{i}"},
            {"text": "🗑 حذف", "callback_data": f"svc:confirmdel:{i}"},
        ])
    rows.append([{"text": "➕ إضافة خدمة", "callback_data": "svc:add"}])
    rows.append([{"text": "↩️ القائمة الرئيسية", "callback_data": "home"}])
    command_text(chat_id, f"إدارة الخدمات — العدد الحالي: {len(settings.get('services', []))}\nاختر خدمة لتعديلها أو حذفها:", {"inline_keyboard": rows})


def show_projects(chat_id):
    settings = get_settings()
    rows = [[{"text": "🌟 تغيير صورة الواجهة الرئيسية", "callback_data": "hero:image"}],
            [{"text": "➕ إضافة عمل جديد", "callback_data": "prj:add"}]]
    for i, project in enumerate(settings.get("projects", [])[:16]):
        name = (project.get("title") or f"عمل {i+1}")[:22]
        rows.append([
            {"text": f"✏️ {i+1}. {name}", "callback_data": f"prj:edit:{i}"},
            {"text": "🖼 الصورة", "callback_data": f"prj:image:{i}"},
            {"text": "🗑", "callback_data": f"prj:confirmdel:{i}"},
        ])
    rows.append([{"text": "↩️ القائمة الرئيسية", "callback_data": "home"}])
    command_text(chat_id, f"إدارة معرض الأعمال والصور — {len(settings.get('projects', []))} مشروعاً.\nيمكنك إضافة عمل بصورة، تعديل بياناته، أو استبدال صورته:", {"inline_keyboard": rows})


def show_requests(chat_id):
    with db_session() as db:
        rows = db.scalars(select(Inquiry).where(Inquiry.status == "new").order_by(desc(Inquiry.created_at)).limit(10)).all()
        data = [(x.id, x.name, x.service) for x in rows]
    if not data:
        command_text(chat_id, "لا توجد طلبات جديدة حالياً.", {"inline_keyboard": [[{"text": "↩️ القائمة الرئيسية", "callback_data": "home"}]]})
        return
    keyboard = [[{"text": f"#{i} — {name[:18]} / {service[:18]}", "callback_data": f"req:view:{i}"}] for i, name, service in data]
    keyboard.append([{"text": "↩️ القائمة الرئيسية", "callback_data": "home"}])
    command_text(chat_id, "أحدث طلبات العملاء الجديدة — اختر طلباً لعرض تفاصيله:", {"inline_keyboard": keyboard})


def split_fields(value, expected):
    parts = [x.strip() for x in value.split("|", expected - 1)]
    return parts if len(parts) == expected and all(parts) else None


def download_telegram_photo(file_id):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    ok, info, error = telegram_api_result("getFile", {"file_id": file_id})
    if not ok or not info or not info.get("file_path"):
        return None, None, error or "لم أتمكن من الوصول إلى الصورة."
    file_path = info["file_path"]
    if info.get("file_size", 0) > 2_000_000:
        return None, None, "الصورة كبيرة جداً. أرسلها كصورة عادية داخل تيليجرام وليس كملف، أو اختر نسخة أصغر من 2 ميغابايت."
    url = f"https://api.telegram.org/file/bot{token}/{file_path}"
    try:
        req = Request(url, headers={"User-Agent": "GHOST-Website-Bot/1.0"})
        with urlopen(req, timeout=25) as response:
            data = response.read(2_000_001)
            content_type = response.headers.get("Content-Type", "")
        if len(data) > 2_000_000:
            return None, None, "حجم الصورة يتجاوز الحد المسموح (2 ميغابايت)."
        if not content_type.startswith("image/"):
            ext = file_path.lower().rsplit(".", 1)[-1]
            content_type = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(ext, "image/jpeg")
        if content_type not in ("image/jpeg", "image/png", "image/webp"):
            return None, None, "نوع الصورة غير مدعوم. أرسل JPG أو PNG أو WEBP."
        return data, content_type, None
    except (HTTPError, URLError, TimeoutError) as exc:
        log.warning("Telegram photo download failed (%s)", type(exc).__name__)
        return None, None, "تعذر تنزيل الصورة من تيليجرام. حاول إرسالها مرة أخرى."


def store_uploaded_photo(message, user_id, chat_id, state):
    photos = message.get("photo") or []
    if not photos:
        return False
    file_id = photos[-1].get("file_id")
    data, content_type, error = download_telegram_photo(file_id)
    if error:
        command_text(chat_id, error)
        return True
    action = state["action"]
    payload = state.get("payload", {})
    settings = get_settings()
    new_key = f"ghost-{uuid.uuid4().hex}"
    save_media_asset(new_key, content_type, data)
    new_url = f"/media/{new_key}"

    if action == "hero_photo":
        old_url = settings.get("hero_image", "")
        settings["hero_image"] = new_url
        save_settings(settings)
        remove_local_media(old_url)
        clear_bot_state(user_id)
        command_text(chat_id, "✅ تم تغيير صورة الواجهة الرئيسية وحفظها. ستظهر الصورة الجديدة عند تحديث الموقع.")
        send_main_menu(chat_id)
        return True

    if action == "project_replace_photo":
        idx = int(payload.get("index", -1))
        projects = settings.get("projects", [])
        if idx < 0 or idx >= len(projects):
            delete_media_asset(new_key)
            clear_bot_state(user_id)
            command_text(chat_id, "لم أجد المشروع المطلوب. افتح قائمة الأعمال وحاول مجدداً.")
            return True
        old_url = projects[idx].get("image", "")
        projects[idx]["image"] = new_url
        settings["projects"] = projects
        save_settings(settings)
        remove_local_media(old_url)
        clear_bot_state(user_id)
        command_text(chat_id, f"✅ تم استبدال صورة المشروع: {projects[idx].get('title', '')}")
        show_projects(chat_id)
        return True

    if action == "project_add_photo":
        project = payload.get("project", {})
        project["image"] = new_url
        projects = settings.get("projects", [])
        projects.append(project)
        settings["projects"] = projects
        save_settings(settings)
        clear_bot_state(user_id)
        command_text(chat_id, f"✅ تمت إضافة العمل إلى معرض الموقع: {project.get('title', '')}")
        show_projects(chat_id)
        return True

    delete_media_asset(new_key)
    command_text(chat_id, "لم تكن هناك عملية تنتظر صورة. افتح إدارة الصور وابدأ من جديد.")
    return True


def handle_pending_text(message, user_id, chat_id, text):
    state = get_bot_state(user_id)
    if not state:
        return False
    action, payload = state["action"], state.get("payload", {})
    if action in ("hero_photo", "project_add_photo", "project_replace_photo"):
        if text.lower() == "/skip" and action == "project_add_photo":
            settings = get_settings()
            project = payload.get("project", {})
            project["image"] = ""
            projects = settings.get("projects", [])
            projects.append(project)
            settings["projects"] = projects
            save_settings(settings)
            clear_bot_state(user_id)
            command_text(chat_id, f"✅ تمت إضافة المشروع بدون صورة: {project.get('title', '')}")
            show_projects(chat_id)
        else:
            command_text(chat_id, "أرسل الصورة كصورة عادية، وليس كملف. لإلغاء العملية أرسل /cancel.")
        return True

    if action == "edit_setting":
        field = payload.get("field", "")
        allowed = {v[0]: v[2] for v in SETTING_FIELDS.values()}
        if field not in allowed:
            clear_bot_state(user_id)
            command_text(chat_id, "انتهت صلاحية العملية. افتح القائمة وحاول مجدداً.")
            return True
        settings = get_settings()
        settings[field] = text[:allowed[field]]
        save_settings(settings)
        clear_bot_state(user_id)
        command_text(chat_id, "✅ تم حفظ التعديل وظهر على الموقع.")
        send_main_menu(chat_id)
        return True

    if action in ("service_add", "service_edit"):
        parts = split_fields(text, 2)
        if not parts:
            command_text(chat_id, "الصيغة غير صحيحة. أرسلها هكذا:\nاسم الخدمة | وصف الخدمة")
            return True
        settings = get_settings()
        services = settings.get("services", [])
        item = {"title": parts[0][:90], "description": parts[1][:280]}
        if action == "service_add":
            services.append(item)
        else:
            idx = int(payload.get("index", -1))
            if idx < 0 or idx >= len(services):
                clear_bot_state(user_id)
                command_text(chat_id, "لم أجد الخدمة المطلوبة.")
                return True
            services[idx].update(item)
        for i, service in enumerate(services, 1):
            service["number"] = f"{i:02d}"
        settings["services"] = services
        save_settings(settings)
        clear_bot_state(user_id)
        command_text(chat_id, "✅ تم حفظ الخدمة على الموقع.")
        show_services(chat_id)
        return True

    if action == "project_add_details":
        parts = split_fields(text, 3)
        if not parts:
            command_text(chat_id, "أرسل بيانات العمل بهذه الصيغة:\nاسم المشروع | التصنيف | وصف مختصر")
            return True
        project = {"title": parts[0][:100], "category": parts[1][:70], "description": parts[2][:260], "image": ""}
        set_bot_state(user_id, chat_id, "project_add_photo", {"project": project})
        command_text(chat_id, "تم حفظ بيانات العمل مؤقتاً. أرسل صورة المشروع الآن، أو أرسل /skip لإضافته دون صورة.")
        return True

    if action == "project_add_photo":
        return True

    if action == "project_edit":
        parts = split_fields(text, 3)
        if not parts:
            command_text(chat_id, "أرسل البيانات هكذا:\nاسم المشروع | التصنيف | وصف مختصر")
            return True
        settings = get_settings()
        projects = settings.get("projects", [])
        idx = int(payload.get("index", -1))
        if idx < 0 or idx >= len(projects):
            clear_bot_state(user_id)
            command_text(chat_id, "لم أجد المشروع المطلوب.")
            return True
        projects[idx].update({"title": parts[0][:100], "category": parts[1][:70], "description": parts[2][:260]})
        settings["projects"] = projects
        save_settings(settings)
        clear_bot_state(user_id)
        command_text(chat_id, "✅ تم تحديث بيانات المشروع.")
        show_projects(chat_id)
        return True
    return False


def bot_handle_message(message):
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    from_user = message.get("from") or {}
    user_id = str(from_user.get("id", ""))
    text = (message.get("text") or "").strip()
    if not chat_id or not user_id or chat.get("type") != "private":
        return

    if text.split(" ", 1)[0].split("@")[0].lower() == "/id":
        command_text(chat_id, f"معرّف تيليجرام الخاص بك (Telegram ID): {user_id}\nأضف هذا الرقم في TELEGRAM_ADMIN_IDS داخل متغيرات الاستضافة، ثم أعد تشغيل التطبيق.")
        return

    if text.lower() == "/cancel":
        clear_bot_state(user_id)
        command_text(chat_id, "تم إلغاء العملية.")
        send_main_menu(chat_id)
        return

    if user_id not in telegram_admin_ids():
        command_text(chat_id, "هذا البوت خاص بإدارة موقع GHOST. حسابك غير مصرح له. أرسل /id للحصول على رقم حسابك لإضافته كمسؤول.")
        return

    state = get_bot_state(user_id)
    if message.get("photo"):
        if state:
            store_uploaded_photo(message, user_id, chat_id, state)
        else:
            command_text(chat_id, "استقبلت الصورة، لكن لا توجد عملية رفع نشطة. افتح إدارة الأعمال والصور أولاً.")
        return

    if state and text and handle_pending_text(message, user_id, chat_id, text):
        return

    if not text:
        return
    command, _, argument = text.partition(" ")
    command = command.split("@")[0].lower()
    argument = argument.strip()

    if command in ("/start", "/help", "/menu"):
        send_main_menu(chat_id, greeting=(command == "/start"))
        return
    if command == "/stats":
        with db_session() as db:
            total = db.scalar(select(func.count()).select_from(Inquiry)) or 0
            new_count = db.scalar(select(func.count()).select_from(Inquiry).where(Inquiry.status == "new")) or 0
            done_count = db.scalar(select(func.count()).select_from(Inquiry).where(Inquiry.status == "done")) or 0
        command_text(chat_id, f"إحصائيات GHOST\nإجمالي الطلبات: {total}\nالجديدة: {new_count}\nالمكتملة: {done_count}", {"inline_keyboard": [[{"text": "↩️ القائمة الرئيسية", "callback_data": "home"}]]})
        return
    if command == "/requests":
        show_requests(chat_id)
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
        command_text(chat_id, f"✅ تم تحديث حالة الطلب #{item_id}." if item else "لم أجد هذا الطلب.")
        return
    if command in ("/title", "/description", "/notice") and argument:
        settings = get_settings()
        field, limit = {"/title": ("hero_title", 120), "/description": ("hero_description", 600), "/notice": ("notice", 240)}[command]
        settings[field] = argument[:limit]
        save_settings(settings)
        command_text(chat_id, "✅ تم تحديث الموقع.")
        return
    if command == "/notice_off":
        settings = get_settings(); settings["notice"] = ""; save_settings(settings)
        command_text(chat_id, "✅ تم إخفاء التنبيه.")
        return
    if command == "/site":
        settings = get_settings()
        site_url = os.getenv("SITE_URL", request.url_root.rstrip("/"))
        command_text(chat_id, f"موقع GHOST: {site_url}\nالبريد: {settings.get('email','')}\nتيليجرام: {settings.get('telegram','')}")
        return
    command_text(chat_id, "استخدم أزرار لوحة التحكم أو أرسل /menu لفتحها. للإلغاء أثناء التعديل أرسل /cancel.")


def bot_handle_callback(callback):
    from_user = callback.get("from") or {}
    user_id = str(from_user.get("id", ""))
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    data = callback.get("data", "")
    callback_id = callback.get("id")
    if callback_id:
        tg_api("answerCallbackQuery", {"callback_query_id": callback_id})
    if not user_id or not chat_id or chat.get("type") != "private":
        return
    if user_id not in telegram_admin_ids():
        command_text(chat_id, "هذا الحساب غير مصرح له بإدارة الموقع.")
        return

    # A new button action cancels any unfinished text/photo prompt for this admin.
    clear_bot_state(user_id)
    if data == "home":
        send_main_menu(chat_id); return
    if data == "content":
        command_text(chat_id, "اختر العنصر الذي تريد تعديله. سترسل النص الجديد في الرسالة التالية:", content_keyboard()); return
    if data.startswith("content:"):
        key = data.split(":", 1)[1]
        if key not in SETTING_FIELDS:
            return
        field, label, limit = SETTING_FIELDS[key]
        set_bot_state(user_id, chat_id, "edit_setting", {"field": field, "label": label})
        command_text(chat_id, f"أرسل الآن {label} الجديد (حتى {limit} حرفاً).\nلإلغاء العملية أرسل /cancel.")
        return
    if data == "noticeoff":
        settings = get_settings(); settings["notice"] = ""; save_settings(settings)
        command_text(chat_id, "✅ تم إخفاء التنبيه من الموقع.", content_keyboard()); return
    if data == "services":
        show_services(chat_id); return
    if data == "svc:add":
        set_bot_state(user_id, chat_id, "service_add", {})
        command_text(chat_id, "أرسل الخدمة الجديدة بهذه الصيغة:\nاسم الخدمة | وصف الخدمة\nللإلغاء أرسل /cancel."); return
    if data.startswith("svc:edit:"):
        idx = int(data.rsplit(":", 1)[1]); settings = get_settings(); services = settings.get("services", [])
        if idx < 0 or idx >= len(services): command_text(chat_id, "هذه الخدمة لم تعد موجودة."); return
        set_bot_state(user_id, chat_id, "service_edit", {"index": idx})
        command_text(chat_id, f"أرسل الاسم والوصف الجديدين لخدمة: {services[idx].get('title','')}\nبالصيغة: الاسم | الوصف"); return
    if data.startswith("svc:confirmdel:"):
        idx = int(data.rsplit(":", 1)[1]); settings = get_settings(); services = settings.get("services", [])
        if idx < 0 or idx >= len(services): command_text(chat_id, "هذه الخدمة لم تعد موجودة."); return
        command_text(chat_id, f"هل تريد حذف الخدمة: {services[idx].get('title','')}؟", {"inline_keyboard": [[{"text": "نعم، احذف", "callback_data": f"svc:del:{idx}"}, {"text": "إلغاء", "callback_data": "services"}]]}); return
    if data.startswith("svc:del:"):
        idx = int(data.rsplit(":", 1)[1]); settings = get_settings(); services = settings.get("services", [])
        if 0 <= idx < len(services):
            removed = services.pop(idx)
            for i, service in enumerate(services, 1): service["number"] = f"{i:02d}"
            settings["services"] = services; save_settings(settings)
            command_text(chat_id, f"✅ تم حذف الخدمة: {removed.get('title','')}")
        show_services(chat_id); return
    if data == "projects":
        show_projects(chat_id); return
    if data == "hero:image":
        set_bot_state(user_id, chat_id, "hero_photo", {})
        command_text(chat_id, "أرسل صورة الواجهة الرئيسية الجديدة كصورة عادية في المحادثة.\nالحد الأقصى 2 ميغابايت. للإلغاء أرسل /cancel."); return
    if data == "prj:add":
        set_bot_state(user_id, chat_id, "project_add_details", {})
        command_text(chat_id, "لإضافة عمل جديد أرسل البيانات بهذه الصيغة:\nاسم المشروع | التصنيف | وصف مختصر\nثم سأطلب منك الصورة."); return
    if data.startswith("prj:edit:"):
        idx = int(data.rsplit(":", 1)[1]); settings = get_settings(); projects = settings.get("projects", [])
        if idx < 0 or idx >= len(projects): command_text(chat_id, "هذا المشروع لم يعد موجوداً."); return
        set_bot_state(user_id, chat_id, "project_edit", {"index": idx})
        command_text(chat_id, f"أرسل بيانات المشروع الجديدة:\nاسم المشروع | التصنيف | وصف مختصر\nالمشروع الحالي: {projects[idx].get('title','')}"); return
    if data.startswith("prj:image:"):
        idx = int(data.rsplit(":", 1)[1]); settings = get_settings(); projects = settings.get("projects", [])
        if idx < 0 or idx >= len(projects): command_text(chat_id, "هذا المشروع لم يعد موجوداً."); return
        set_bot_state(user_id, chat_id, "project_replace_photo", {"index": idx})
        command_text(chat_id, f"أرسل الصورة الجديدة للمشروع: {projects[idx].get('title','')}\nالحد الأقصى 2 ميغابايت."); return
    if data.startswith("prj:confirmdel:"):
        idx = int(data.rsplit(":", 1)[1]); settings = get_settings(); projects = settings.get("projects", [])
        if idx < 0 or idx >= len(projects): command_text(chat_id, "هذا المشروع لم يعد موجوداً."); return
        command_text(chat_id, f"هل تريد حذف العمل: {projects[idx].get('title','')}؟", {"inline_keyboard": [[{"text": "نعم، احذف", "callback_data": f"prj:del:{idx}"}, {"text": "إلغاء", "callback_data": "projects"}]]}); return
    if data.startswith("prj:del:"):
        idx = int(data.rsplit(":", 1)[1]); settings = get_settings(); projects = settings.get("projects", [])
        if 0 <= idx < len(projects):
            removed = projects.pop(idx); remove_local_media(removed.get("image", ""))
            settings["projects"] = projects; save_settings(settings)
            command_text(chat_id, f"✅ تم حذف العمل: {removed.get('title','')}")
        show_projects(chat_id); return
    if data == "requests":
        show_requests(chat_id); return
    if data.startswith("req:view:"):
        item_id = int(data.rsplit(":", 1)[1])
        with db_session() as db: item = db.get(Inquiry, item_id)
        if not item: command_text(chat_id, "لم أجد الطلب."); return
        details = (f"طلب GHOST رقم #{item.id}\nالاسم: {item.name}\nالتواصل: {item.contact}\nالخدمة: {item.service}\nالتفاصيل: {item.details or 'لا توجد تفاصيل'}\nالحالة: {'جديد' if item.status == 'new' else 'مكتمل'}")
        keyboard = [[{"text": "✅ إغلاق الطلب", "callback_data": f"req:done:{item_id}"}], [{"text": "↩️ رجوع للطلبات", "callback_data": "requests"}]]
        command_text(chat_id, details, {"inline_keyboard": keyboard}); return
    if data.startswith("req:done:"):
        item_id = int(data.rsplit(":", 1)[1])
        with db_session() as db:
            item = db.get(Inquiry, item_id)
            if item: item.status = "done"
        command_text(chat_id, f"✅ تم إغلاق الطلب #{item_id}." if item else "لم أجد الطلب.")
        show_requests(chat_id); return
    if data == "stats":
        with db_session() as db:
            total = db.scalar(select(func.count()).select_from(Inquiry)) or 0
            new_count = db.scalar(select(func.count()).select_from(Inquiry).where(Inquiry.status == "new")) or 0
            done_count = db.scalar(select(func.count()).select_from(Inquiry).where(Inquiry.status == "done")) or 0
        command_text(chat_id, f"إحصائيات الموقع\nإجمالي الطلبات: {total}\nالطلبات الجديدة: {new_count}\nالطلبات المكتملة: {done_count}", {"inline_keyboard": [[{"text": "↩️ القائمة الرئيسية", "callback_data": "home"}]]}); return
    if data == "site":
        settings = get_settings(); site_url = os.getenv("SITE_URL", request.url_root.rstrip("/"))
        command_text(chat_id, f"موقع GHOST: {site_url}\nالبريد: {settings.get('email','')}\nتيليجرام: {settings.get('telegram','')}", {"inline_keyboard": [[{"text": "↩️ القائمة الرئيسية", "callback_data": "home"}]]}); return

    command_text(chat_id, "لم أتعرف على هذا الخيار. أرسل /menu لفتح القائمة من جديد.")


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


@app.get("/media/<string:asset_key>")
def media_asset(asset_key):
    with SessionLocal() as db:
        asset = db.get(MediaAsset, asset_key)
        if not asset:
            abort(404)
        data, content_type = asset.data, asset.content_type
    return Response(data, mimetype=content_type, headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"})


@app.post("/admin/telegram/setup")
def admin_telegram_setup():
    if not is_admin():
        abort(403)
    check_csrf()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    site_url = os.getenv("SITE_URL", request.url_root.rstrip("/")).strip().rstrip("/")
    if not token or not secret or not site_url.startswith("https://"):
        flash("أكمل TELEGRAM_BOT_TOKEN و TELEGRAM_WEBHOOK_SECRET و SITE_URL (يجب أن يبدأ https://) في متغيرات الاستضافة أولاً.", "error")
        return redirect(url_for("admin") + "#telegram")
    ok, result, error = telegram_api_result("setWebhook", {
        "url": site_url + "/telegram/webhook",
        "secret_token": secret,
        "allowed_updates": ["message", "callback_query"],
        "drop_pending_updates": False,
    })
    if ok:
        flash("تم تفعيل Webhook بنجاح. افتح البوت وأرسل /id لمعرفة رقم حسابك.", "success")
    else:
        flash("تعذر تفعيل Webhook: " + str(error or "خطأ غير معروف"), "error")
    return redirect(url_for("admin") + "#telegram")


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
    try:
        if update.get("callback_query"):
            bot_handle_callback(update["callback_query"])
        else:
            message = update.get("message") or update.get("edited_message")
            if message:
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
            if image_url and not valid_http_url(image_url) and not image_url.startswith("/media/"):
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
