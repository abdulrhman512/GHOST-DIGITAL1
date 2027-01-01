import os
import json
import copy
import hmac
import html
import logging
import secrets
from datetime import datetime, timezone
from contextlib import contextmanager
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
from urllib.parse import urlparse

from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, jsonify, Response
from sqlalchemy import create_engine, Integer, String, Text, DateTime, LargeBinary, select, desc, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.exc import SQLAlchemyError

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("abdulrahman-digital")

APP_ENV = os.getenv("APP_ENV", "development").lower()
SECRET_KEY = os.getenv("SECRET_KEY", "")
if APP_ENV == "production" and (not SECRET_KEY or SECRET_KEY == "development-only-change-this-secret"):
    raise RuntimeError("Set a unique, strong SECRET_KEY before production deployment.")
if not SECRET_KEY:
    SECRET_KEY = secrets.token_urlsafe(48)

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=(APP_ENV == "production"),
    PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,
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


class MediaAsset(Base):
    """Retains uploaded project images from the previous GHOST version."""
    __tablename__ = "media_assets"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    content_type: Mapped[str] = mapped_column(String(80), nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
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


class BotState(Base):
    """Private admin-bot conversation state; kept compatible with the original project."""
    __tablename__ = "telegram_bot_states"
    user_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    chat_id: Mapped[str] = mapped_column(String(40), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    payload: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class CustomerBotState(Base):
    __tablename__ = "customer_bot_states"
    user_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    chat_id: Mapped[str] = mapped_column(String(40), nullable=False)
    lang: Mapped[str] = mapped_column(String(5), default="ar", nullable=False)
    action: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    payload: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


DEFAULT_SETTINGS = {
    "brand": "عبدالرحمن",
    "english_tagline": "DIGITAL STUDIO · TECHNOLOGY · DEVELOPMENT",
    "hero": {
        "ar": {"eyebrow": "استوديو رقمي مستقل", "title": "نصنع حضورك الرقمي\nبثقة تليق بطموحك.", "description": "من الفكرة إلى الإطلاق؛ نصمم ونطور مواقعك وأنظمتك وتجاربك الرقمية بعناية، ونجمع بين الأداء القوي والتصميم المدروس والأمان.", "button": "ابدأ مشروعك"},
        "en": {"eyebrow": "Independent digital studio", "title": "Digital experiences\nbuilt with purpose.", "description": "From first idea to launch, we design and develop websites, systems and digital experiences with care, strong performance and security in mind.", "button": "Start a project"},
    },
    "about": {
        "ar": {"title": "تقنية واضحة. تنفيذ متقن. نتائج تستحق الثقة.", "description": "نؤمن أن الحل الرقمي الناجح يبدأ بفهم احتياج العميل، ثم يتحول إلى تجربة سهلة وأداء موثوق وقابلية للتطوير. نعمل بشفافية في كل خطوة، من التخطيط وحتى التسليم."},
        "en": {"title": "Clear thinking. Crafted delivery. Trusted results.", "description": "Great digital work starts by understanding the people it serves. We turn that understanding into useful experiences, dependable performance and room to grow—with clarity at every step."},
    },
    "notice": "",
    "phone": "777406305",
    "email": "abdrhmenabdrhmen51@gmail.com",
    "telegram": "https://t.me/abdr_n_1",
    "currency": "USD",
    "services": [
        {"title": {"ar": "تصميم وتطوير المواقع", "en": "Web design & development"}, "description": {"ar": "مواقع سريعة ومتجاوبة تعكس علامتك وتحوّل الزوار إلى عملاء.", "en": "Fast, responsive websites that express your brand and turn visitors into customers."}, "price": "", "price_note": {"ar": "يحدد حسب المتطلبات", "en": "Quoted to scope"}, "active": True},
        {"title": {"ar": "تطبيقات الويب والأنظمة", "en": "Web apps & systems"}, "description": {"ar": "لوحات تحكم وأنظمة مخصصة وأدوات تساعدك على إدارة عملك.", "en": "Custom dashboards, workflows and tools that make your operation easier."}, "price": "", "price_note": {"ar": "يحدد حسب المتطلبات", "en": "Quoted to scope"}, "active": True},
        {"title": {"ar": "بوتات تيليجرام والأتمتة", "en": "Telegram bots & automation"}, "description": {"ar": "بوتات تفاعلية لخدمة العملاء والطلبات والتنبيهات والمهام الآلية.", "en": "Interactive bots for customer support, orders, alerts and automated workflows."}, "price": "", "price_note": {"ar": "يحدد حسب المتطلبات", "en": "Quoted to scope"}, "active": True},
        {"title": {"ar": "الحماية والأمن الرقمي", "en": "Digital security"}, "description": {"ar": "مراجعة الإعدادات وتقوية الحماية واختبار الأنظمة بإذن أصحابها.", "en": "Configuration reviews and authorized security testing to strengthen your systems."}, "price": "", "price_note": {"ar": "يحدد حسب المتطلبات", "en": "Quoted to scope"}, "active": True},
        {"title": {"ar": "الاستضافة والنشر السحابي", "en": "Hosting & cloud deployment"}, "description": {"ar": "تجهيز التطبيقات وقواعد البيانات وربط النطاقات ومراقبة التشغيل.", "en": "Application deployment, databases, domain configuration and operational checks."}, "price": "", "price_note": {"ar": "يحدد حسب المتطلبات", "en": "Quoted to scope"}, "active": True},
        {"title": {"ar": "الهوية والتجربة الرقمية", "en": "Digital identity & experience"}, "description": {"ar": "واجهات أنيقة ونظام بصري متناسق وتجربة استخدام واضحة.", "en": "Polished interfaces, consistent visual systems and clear user experiences."}, "price": "", "price_note": {"ar": "يحدد حسب المتطلبات", "en": "Quoted to scope"}, "active": True},
    ],
    "faqs": [
        {"q": {"ar": "كيف أطلب خدمة؟", "en": "How do I request a service?"}, "a": {"ar": "اختر الخدمة المناسبة ثم أرسل تفاصيلك عبر نموذج الطلب أو بوت تيليجرام. سنراجع الطلب ونتواصل معك.", "en": "Choose a service and send your details through the website form or Telegram bot. We will review your request and get back to you."}},
        {"q": {"ar": "هل الأسعار نهائية؟", "en": "Are the listed prices final?"}, "a": {"ar": "الأسعار التي تظهر في الموقع قابلة للتحديث من الإدارة. وقد يحتاج المشروع الخاص إلى عرض سعر بعد مراجعة تفاصيله.", "en": "Prices shown on the site are maintained by the admin. Custom work may require a tailored quote after reviewing the scope."}},
        {"q": {"ar": "هل يمكن متابعة الطلب؟", "en": "Can I track my request?"}, "a": {"ar": "نعم. احتفظ برقم الطلب، ثم استخدم خيار متابعة الطلب في بوت تيليجرام.", "en": "Yes. Keep your request number and use the track request option in the Telegram bot."}},
    ],
    "bot_texts": {
        "welcome_ar": "مرحباً بك في عبدالرحمن 👋\nاختر ما تحتاجه، وسنرشدك إلى الخطوة التالية.",
        "welcome_en": "Welcome to Abdulrahman 👋\nChoose what you need and we will guide you through the next step.",
        "support_ar": "للتواصل المباشر مع الدعم: @abdr_n_1",
        "support_en": "For direct support, contact @abdr_n_1",
        "quote_done_ar": "تم استلام طلبك بنجاح. رقم طلبك: #{id}. سنراجع التفاصيل ونتواصل معك.",
        "quote_done_en": "Your request was received. Reference: #{id}. We will review it and contact you.",
    },
    "projects": [],
    "socials": [{"name": "Telegram", "url": "https://t.me/abdr_n_1"}],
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


def deep_merge(base, update):
    result = copy.deepcopy(base)
    if not isinstance(update, dict):
        return result
    for key, value in update.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def migrate_legacy(data):
    """Translate old GHOST-shaped settings into the new bilingual structure."""
    data = copy.deepcopy(data or {})
    if data.get("brand") in (None, "", "GHOST"):
        data["brand"] = "عبدالرحمن"
    if data.get("email") in (None, "", "ghostteam7011@gmail.com"):
        data["email"] = DEFAULT_SETTINGS["email"]
    if data.get("telegram") in (None, "", "https://t.me/ki7011"):
        data["telegram"] = DEFAULT_SETTINGS["telegram"]
    if not data.get("phone"):
        data["phone"] = DEFAULT_SETTINGS["phone"]
    old_hero = {"eyebrow": data.get("hero_kicker"), "title": data.get("hero_title"),
                "description": data.get("hero_description"), "button": data.get("hero_button")}
    if any(value for value in old_hero.values()):
        current_hero = data.get("hero") if isinstance(data.get("hero"), dict) else {}
        current_ar = current_hero.get("ar") if isinstance(current_hero.get("ar"), dict) else {}
        data["hero"] = {**current_hero, "ar": {**current_ar, **{k: v for k, v in old_hero.items() if v}}}
    old_about = {"title": data.get("about_title"), "description": data.get("about_description")}
    if any(value for value in old_about.values()):
        current_about = data.get("about") if isinstance(data.get("about"), dict) else {}
        current_ar = current_about.get("ar") if isinstance(current_about.get("ar"), dict) else {}
        data["about"] = {**current_about, "ar": {**current_ar, **{k: v for k, v in old_about.items() if v}}}
    if "services" in data and data["services"]:
        converted = []
        for item in data["services"]:
            title = item.get("title", "")
            desc = item.get("description", "")
            if isinstance(title, dict):
                converted.append(item)
            else:
                converted.append({
                    "title": {"ar": title, "en": title},
                    "description": {"ar": desc, "en": desc},
                    "price": item.get("price", ""),
                    "price_note": {"ar": "يحدد حسب المتطلبات", "en": "Quoted to scope"},
                    "active": True,
                })
        data["services"] = converted
    return data


def get_settings(db=None):
    own = db is None
    if own:
        db = SessionLocal()
    try:
        row = db.get(SiteSettings, 1)
        if not row:
            return copy.deepcopy(DEFAULT_SETTINGS)
        try:
            stored = migrate_legacy(json.loads(row.data))
        except (TypeError, json.JSONDecodeError):
            stored = {}
        return deep_merge(DEFAULT_SETTINGS, stored)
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


def clean_text(value, max_len=2000):
    return (value or "").strip()[:max_len]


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
        abort(400, description="انتهت صلاحية النموذج. حدّث الصفحة ثم حاول مجدداً.")


def is_admin():
    return session.get("is_admin") is True


def admin_password_configured():
    return bool(os.getenv("ADMIN_PASSWORD")) and bool(os.getenv("ADMIN_USERNAME", "admin"))


def telegram_admin_ids():
    return {value.strip() for value in os.getenv("TELEGRAM_ADMIN_IDS", "").split(",") if value.strip()}


def bot_token():
    return os.getenv("TELEGRAM_BOT_TOKEN", "").strip()


def telegram_api_result(method, payload):
    token = bot_token()
    if not token:
        return False, None, "TELEGRAM_BOT_TOKEN is not configured"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(f"https://api.telegram.org/bot{token}/{method}", data=body,
                  headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=18) as response:
            result = json.loads(response.read().decode("utf-8"))
        return bool(result.get("ok")), result.get("result"), result.get("description", "")
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        log.warning("Telegram API request failed (%s)", type(exc).__name__)
        return False, None, "تعذر الاتصال بتيليجرام. راجع إعدادات البوت والاستضافة."


def tg_api(method, payload):
    ok, _result, error = telegram_api_result(method, payload)
    return ok, error


def bot_send(chat_id, text, keyboard=None):
    payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if keyboard:
        payload["reply_markup"] = keyboard
    tg_api("sendMessage", payload)


def notify_admins(text):
    for chat_id in telegram_admin_ids():
        bot_send(chat_id, text)


def lang_text(value, lang):
    if isinstance(value, dict):
        return value.get(lang) or value.get("ar") or value.get("en") or ""
    return value or ""


def safe_redirect_target(value):
    if value and value.startswith("/") and not value.startswith("//"):
        return value
    return "/"


@app.before_request
def set_request_language():
    requested = request.args.get("lang")
    if requested in ("ar", "en"):
        session["lang"] = requested
    if session.get("lang") not in ("ar", "en"):
        session["lang"] = "ar"


@app.context_processor
def inject_template_globals():
    return {"lang": session.get("lang", "ar"), "lang_text": lang_text, "is_admin": is_admin}


@app.get("/language/<language>")
def change_language(language):
    if language not in ("ar", "en"):
        abort(404)
    session["lang"] = language
    return redirect(safe_redirect_target(request.args.get("next", "/")))


def set_admin_state(user_id, chat_id, action, payload=None):
    with db_session() as db:
        row = db.get(BotState, str(user_id))
        if row:
            row.chat_id, row.action = str(chat_id), action
            row.payload = json.dumps(payload or {}, ensure_ascii=False)
            row.updated_at = datetime.now(timezone.utc)
        else:
            db.add(BotState(user_id=str(user_id), chat_id=str(chat_id), action=action,
                            payload=json.dumps(payload or {}, ensure_ascii=False)))


def get_admin_state(user_id):
    with SessionLocal() as db:
        row = db.get(BotState, str(user_id))
        if not row:
            return None
        try:
            payload = json.loads(row.payload or "{}")
        except (TypeError, json.JSONDecodeError):
            payload = {}
        return {"action": row.action, "payload": payload}


def clear_admin_state(user_id):
    with db_session() as db:
        row = db.get(BotState, str(user_id))
        if row:
            db.delete(row)


def set_customer_state(user_id, chat_id, lang, action="", payload=None):
    with db_session() as db:
        row = db.get(CustomerBotState, str(user_id))
        if row:
            row.chat_id, row.lang, row.action = str(chat_id), lang, action
            row.payload = json.dumps(payload or {}, ensure_ascii=False)
            row.updated_at = datetime.now(timezone.utc)
        else:
            db.add(CustomerBotState(user_id=str(user_id), chat_id=str(chat_id), lang=lang, action=action,
                                    payload=json.dumps(payload or {}, ensure_ascii=False)))


def get_customer_state(user_id):
    with SessionLocal() as db:
        row = db.get(CustomerBotState, str(user_id))
        if not row:
            return {"lang": "ar", "action": "", "payload": {}}
        try:
            payload = json.loads(row.payload or "{}")
        except (TypeError, json.JSONDecodeError):
            payload = {}
        return {"lang": row.lang, "action": row.action, "payload": payload}


def customer_keyboard(lang, admin=False):
    labels = {
        "ar": [[("الخدمات", "c:services"), ("الأسعار", "c:prices")],
               [("اطلب خدمة / عرض سعر", "c:quote"), ("متابعة طلب", "c:status")],
               [("الأسئلة الشائعة", "c:faq"), ("التواصل والدعم", "c:contact")]],
        "en": [[("Services", "c:services"), ("Pricing", "c:prices")],
               [("Request / Get a quote", "c:quote"), ("Track a request", "c:status")],
               [("FAQs", "c:faq"), ("Contact & support", "c:contact")]],
    }
    rows = [[{"text": label, "callback_data": code} for label, code in row] for row in labels[lang]]
    if admin:
        rows.append([{"text": "⚙️ لوحة الإدارة" if lang == "ar" else "⚙️ Admin panel", "callback_data": "a:home"}])
    rows.append([{"text": "🌐 English" if lang == "ar" else "🌐 العربية", "callback_data": "c:language"}])
    return {"inline_keyboard": rows}


def send_customer_menu(chat_id, user_id, lang=None):
    state = get_customer_state(user_id)
    lang = lang or state["lang"] or "ar"
    settings = get_settings()
    welcome_key = "welcome_ar" if lang == "ar" else "welcome_en"
    welcome = settings.get("bot_texts", {}).get(welcome_key, "")
    if not welcome:
        welcome = DEFAULT_SETTINGS["bot_texts"][welcome_key]
    bot_send(chat_id, welcome, customer_keyboard(lang, user_id in telegram_admin_ids()))


def customer_services_text(lang, prices_only=False):
    settings = get_settings()
    services = [service for service in settings.get("services", []) if service.get("active", True)]
    if not services:
        return "لا توجد خدمات منشورة حالياً." if lang == "ar" else "No services are published yet."
    lines = []
    for index, service in enumerate(services, 1):
        title = lang_text(service.get("title"), lang)
        desc = lang_text(service.get("description"), lang)
        price = clean_text(service.get("price", ""), 60)
        currency = clean_text(service.get("currency", settings.get("currency", "USD")), 8)
        note = lang_text(service.get("price_note"), lang)
        if price:
            price_line = f"💳 {price} {currency}".strip()
        else:
            price_line = f"💳 {note or ('يحدد بعد مراجعة المشروع' if lang == 'ar' else 'Quoted after scope review')}"
        lines.append(f"{index}. {title}\n{price_line}" + ("" if prices_only else f"\n{desc}"))
    heading = "قائمة الأسعار والخدمات" if lang == "ar" else "Services & pricing"
    return heading + "\n\n" + "\n\n".join(lines)


def admin_menu(chat_id):
    keyboard = {"inline_keyboard": [
        [{"text": "📥 طلبات العملاء", "callback_data": "a:orders"}, {"text": "📊 الإحصائيات", "callback_data": "a:stats"}],
        [{"text": "💰 تعديل الأسعار", "callback_data": "a:prices"}],
        [{"text": "↩️ قائمة العملاء", "callback_data": "a:back"}],
    ]}
    bot_send(chat_id, "لوحة الإدارة الخاصة — هذا القسم متاح لحسابات الإدارة المصرح بها فقط.", keyboard)


def admin_show_orders(chat_id):
    with SessionLocal() as db:
        rows = db.scalars(select(Inquiry).order_by(desc(Inquiry.created_at)).limit(12)).all()
        data = [(row.id, row.name, row.status) for row in rows]
    if not data:
        bot_send(chat_id, "لا توجد طلبات مسجلة حالياً.", {"inline_keyboard": [[{"text": "رجوع", "callback_data": "a:home"}]]})
        return
    keyboard = [[{"text": f"#{item_id} · {name[:18]} · {'جديد' if status == 'new' else 'مكتمل'}", "callback_data": f"a:order:{item_id}"}] for item_id, name, status in data]
    keyboard.append([{"text": "رجوع", "callback_data": "a:home"}])
    bot_send(chat_id, "آخر طلبات العملاء:", {"inline_keyboard": keyboard})


def admin_show_prices(chat_id):
    services = get_settings().get("services", [])
    keyboard = []
    for index, service in enumerate(services[:18]):
        title = lang_text(service.get("title"), "ar") or f"خدمة {index + 1}"
        keyboard.append([{"text": f"{title[:22]} · {service.get('price') or 'بدون سعر'}", "callback_data": f"a:price:{index}"}])
    keyboard.append([{"text": "رجوع", "callback_data": "a:home"}])
    bot_send(chat_id, "اختر الخدمة لإضافة السعر أو تعديله. أرسل السعر فقط، أو /cancel للإلغاء:", {"inline_keyboard": keyboard})


def bot_handle_admin_text(message, user_id, chat_id, text):
    state = get_admin_state(user_id)
    if not state:
        return False
    if text.lower() == "/cancel":
        clear_admin_state(user_id)
        bot_send(chat_id, "تم إلغاء العملية.")
        admin_menu(chat_id)
        return True
    if state["action"] == "price_edit":
        index = int(state["payload"].get("index", -1))
        settings = get_settings()
        services = settings.get("services", [])
        if index < 0 or index >= len(services):
            clear_admin_state(user_id)
            bot_send(chat_id, "الخدمة غير موجودة.")
            return True
        if len(text) > 60:
            bot_send(chat_id, "السعر طويل جداً. أرسل رقماً أو عبارة قصيرة لا تتجاوز 60 حرفاً.")
            return True
        services[index]["price"] = "" if text.strip().lower() in ("فارغ", "blank", "clear") else text.strip()
        settings["services"] = services
        save_settings(settings)
        clear_admin_state(user_id)
        bot_send(chat_id, "✅ تم تحديث السعر على الموقع وفي قائمة أسعار البوت.")
        admin_show_prices(chat_id)
        return True
    return False


def start_customer_quote(chat_id, user_id, lang):
    set_customer_state(user_id, chat_id, lang, "quote_name", {})
    prompt = "ما اسمك؟" if lang == "ar" else "What is your name?"
    bot_send(chat_id, prompt + ("\nأرسل /cancel للإلغاء." if lang == "ar" else "\nSend /cancel to cancel."))


def handle_customer_text(message, user_id, chat_id, text):
    state = get_customer_state(user_id)
    lang = state["lang"] or "ar"
    if text.lower() in ("/cancel", "cancel"):
        set_customer_state(user_id, chat_id, lang, "", {})
        bot_send(chat_id, "تم إلغاء العملية." if lang == "ar" else "The process was cancelled.")
        send_customer_menu(chat_id, user_id, lang)
        return True
    action, payload = state["action"], state["payload"]
    if not action:
        return False
    if action == "quote_name":
        if len(text) < 2:
            bot_send(chat_id, "اكتب اسماً صحيحاً." if lang == "ar" else "Please enter a valid name.")
            return True
        payload["name"] = text[:120]
        set_customer_state(user_id, chat_id, lang, "quote_contact", payload)
        bot_send(chat_id, "أرسل رقم هاتفك أو وسيلة التواصل المناسبة." if lang == "ar" else "Send your phone number or preferred contact method.")
        return True
    if action == "quote_contact":
        if len(text) < 4:
            bot_send(chat_id, "وسيلة التواصل قصيرة جداً. حاول مرة أخرى." if lang == "ar" else "That contact detail looks too short. Please try again.")
            return True
        payload["contact"] = text[:180]
        set_customer_state(user_id, chat_id, lang, "quote_service", payload)
        services = [s for s in get_settings().get("services", []) if s.get("active", True)]
        keyboard = [[{"text": lang_text(s.get("title"), lang)[:40], "callback_data": f"c:choose:{i}"}] for i, s in enumerate(services[:18])]
        keyboard.append([{"text": "أخرى / غير متأكد" if lang == "ar" else "Other / Not sure", "callback_data": "c:choose:other"}])
        bot_send(chat_id, "اختر الخدمة المطلوبة:" if lang == "ar" else "Choose the service you need:", {"inline_keyboard": keyboard})
        return True
    if action == "quote_details":
        payload["details"] = text[:1800]
        with db_session() as db:
            inquiry = Inquiry(name=payload.get("name", "عميل"), contact=payload.get("contact", ""),
                              service=payload.get("service", "غير محدد"), details=payload.get("details", ""), status="new")
            db.add(inquiry)
            db.flush()
            item_id = inquiry.id
        settings = get_settings()
        done_key = "quote_done_ar" if lang == "ar" else "quote_done_en"
        done = settings.get("bot_texts", {}).get(done_key) or DEFAULT_SETTINGS["bot_texts"][done_key]
        bot_send(chat_id, done.format(id=item_id))
        notify_admins(
            f"طلب جديد من بوت العملاء\nرقم الطلب: #{item_id}\nالاسم: {payload.get('name')}\n"
            f"التواصل: {payload.get('contact')}\nالخدمة: {payload.get('service')}\nالتفاصيل: {payload.get('details')}"
        )
        set_customer_state(user_id, chat_id, lang, "", {})
        send_customer_menu(chat_id, user_id, lang)
        return True
    if action == "status_id":
        try:
            item_id = int(text.strip().lstrip("#"))
        except ValueError:
            bot_send(chat_id, "أرسل رقم الطلب فقط." if lang == "ar" else "Send the request number only.")
            return True
        set_customer_state(user_id, chat_id, lang, "status_contact", {"id": item_id})
        bot_send(chat_id, "أرسل وسيلة التواصل نفسها المستخدمة في الطلب للتحقق." if lang == "ar" else "Send the same contact detail used in the request for verification.")
        return True
    if action == "status_contact":
        item_id = int(payload.get("id", 0))
        with SessionLocal() as db:
            inquiry = db.get(Inquiry, item_id)
            if inquiry and hmac.compare_digest(inquiry.contact.strip().lower(), text.strip().lower()):
                status = "مكتمل" if inquiry.status == "done" else "قيد المراجعة"
                status_en = "Completed" if inquiry.status == "done" else "Under review"
                result = f"طلبك #{item_id}: {status}." if lang == "ar" else f"Request #{item_id}: {status_en}."
            else:
                result = "لم نتمكن من التحقق من الطلب. راجع الرقم ووسيلة التواصل." if lang == "ar" else "We could not verify that request. Check the reference and contact detail."
        set_customer_state(user_id, chat_id, lang, "", {})
        bot_send(chat_id, result)
        send_customer_menu(chat_id, user_id, lang)
        return True
    return False


def bot_handle_message(message):
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    user = message.get("from") or {}
    user_id = str(user.get("id", ""))
    text = (message.get("text") or "").strip()
    if not chat_id or not user_id or chat.get("type") != "private":
        return
    command = text.split(" ", 1)[0].split("@", 1)[0].lower()
    if command == "/id":
        bot_send(chat_id, f"Telegram ID: {user_id}\nأرسل هذا الرقم لمالك النظام ليضيفه في TELEGRAM_ADMIN_IDS.")
        return
    if user_id in telegram_admin_ids() and command in ("/admin", "/manage"):
        clear_admin_state(user_id)
        admin_menu(chat_id)
        return
    if user_id in telegram_admin_ids() and bot_handle_admin_text(message, user_id, chat_id, text):
        return
    if command in ("/start", "/language", "/lang"):
        set_customer_state(user_id, chat_id, "ar", "", {})
        keyboard = {"inline_keyboard": [[{"text": "العربية 🇸🇦", "callback_data": "c:lang:ar"}, {"text": "English 🇬🇧", "callback_data": "c:lang:en"}]]}
        bot_send(chat_id, "أهلاً بك في عبدالرحمن / Welcome\nاختر لغة البوت:", keyboard)
        return
    if command == "/menu":
        send_customer_menu(chat_id, user_id)
        return
    if command and command.startswith("/"):
        bot_send(chat_id, "استخدم /start لفتح قائمة الخدمات." if get_customer_state(user_id)["lang"] == "ar" else "Use /start to open the service menu.")
        return
    if handle_customer_text(message, user_id, chat_id, text):
        return
    send_customer_menu(chat_id, user_id)


def bot_handle_callback(callback):
    user = callback.get("from") or {}
    user_id = str(user.get("id", ""))
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    data = callback.get("data", "")
    callback_id = callback.get("id")
    if callback_id:
        tg_api("answerCallbackQuery", {"callback_query_id": callback_id})
    if not user_id or not chat_id or chat.get("type") != "private":
        return

    if data.startswith("a:"):
        if user_id not in telegram_admin_ids():
            bot_send(chat_id, "هذا القسم للإدارة المصرح بها فقط.")
            return
        if data == "a:home": admin_menu(chat_id); return
        if data == "a:back": send_customer_menu(chat_id, user_id); return
        if data == "a:orders": admin_show_orders(chat_id); return
        if data == "a:stats":
            with SessionLocal() as db:
                total = db.scalar(select(func.count()).select_from(Inquiry)) or 0
                new_count = db.scalar(select(func.count()).select_from(Inquiry).where(Inquiry.status == "new")) or 0
                done_count = db.scalar(select(func.count()).select_from(Inquiry).where(Inquiry.status == "done")) or 0
            bot_send(chat_id, f"إحصائيات الطلبات\nالإجمالي: {total}\nالجديدة: {new_count}\nالمكتملة: {done_count}", {"inline_keyboard": [[{"text": "رجوع", "callback_data": "a:home"}]]})
            return
        if data == "a:prices": admin_show_prices(chat_id); return
        if data.startswith("a:price:"):
            index = int(data.rsplit(":", 1)[1])
            services = get_settings().get("services", [])
            if 0 <= index < len(services):
                set_admin_state(user_id, chat_id, "price_edit", {"index": index})
                bot_send(chat_id, "أرسل السعر الجديد لهذه الخدمة. اكتب (فارغ) لإزالة السعر الرقمي، أو /cancel للإلغاء.")
            return
        if data.startswith("a:order:"):
            item_id = int(data.rsplit(":", 1)[1])
            with SessionLocal() as db:
                item = db.get(Inquiry, item_id)
                snapshot = None if not item else {"name": item.name, "contact": item.contact, "service": item.service,
                                                    "details": item.details, "status": item.status}
            if not snapshot:
                bot_send(chat_id, "لم أجد الطلب.")
                return
            keyboard = [[{"text": "✅ إغلاق الطلب", "callback_data": f"a:done:{item_id}"}], [{"text": "رجوع", "callback_data": "a:orders"}]]
            bot_send(chat_id, f"طلب #{item_id}\nالاسم: {snapshot['name']}\nالتواصل: {snapshot['contact']}\nالخدمة: {snapshot['service']}\nالتفاصيل: {snapshot['details']}\nالحالة: {snapshot['status']}", {"inline_keyboard": keyboard})
            return
        if data.startswith("a:done:"):
            item_id = int(data.rsplit(":", 1)[1])
            with db_session() as db:
                item = db.get(Inquiry, item_id)
                if item: item.status = "done"
            bot_send(chat_id, "تم تحديث حالة الطلب." if item else "لم أجد الطلب.")
            admin_show_orders(chat_id)
            return
        return

    state = get_customer_state(user_id)
    lang = state["lang"] or "ar"
    if data == "c:language":
        keyboard = {"inline_keyboard": [[{"text": "العربية 🇸🇦", "callback_data": "c:lang:ar"}, {"text": "English 🇬🇧", "callback_data": "c:lang:en"}]]}
        bot_send(chat_id, "اختر اللغة / Choose language:", keyboard)
        return
    if data.startswith("c:lang:"):
        lang = data.rsplit(":", 1)[1]
        if lang not in ("ar", "en"): lang = "ar"
        set_customer_state(user_id, chat_id, lang, "", {})
        send_customer_menu(chat_id, user_id, lang)
        return
    if data == "c:services":
        bot_send(chat_id, customer_services_text(lang, False), {"inline_keyboard": [[{"text": "اطلب خدمة" if lang == "ar" else "Request a service", "callback_data": "c:quote"}], [{"text": "القائمة الرئيسية" if lang == "ar" else "Main menu", "callback_data": "c:menu"}]]})
        return
    if data == "c:prices":
        bot_send(chat_id, customer_services_text(lang, True), {"inline_keyboard": [[{"text": "اطلب عرض سعر" if lang == "ar" else "Get a quote", "callback_data": "c:quote"}], [{"text": "القائمة الرئيسية" if lang == "ar" else "Main menu", "callback_data": "c:menu"}]]})
        return
    if data == "c:quote":
        start_customer_quote(chat_id, user_id, lang)
        return
    if data.startswith("c:choose:"):
        selected = data.rsplit(":", 1)[1]
        settings = get_settings()
        services = [s for s in settings.get("services", []) if s.get("active", True)]
        if selected == "other":
            service_name = "أخرى / غير محدد" if lang == "ar" else "Other / not specified"
        else:
            try: service_name = lang_text(services[int(selected)].get("title"), lang)
            except (ValueError, IndexError): service_name = "غير محدد" if lang == "ar" else "Unspecified"
        payload = state.get("payload", {})
        payload["service"] = service_name
        set_customer_state(user_id, chat_id, lang, "quote_details", payload)
        bot_send(chat_id, "اكتب وصفاً مختصراً لما تحتاجه، والميزانية أو الموعد إن وجد." if lang == "ar" else "Briefly describe what you need, including budget or timeline if known.")
        return
    if data == "c:status":
        set_customer_state(user_id, chat_id, lang, "status_id", {})
        bot_send(chat_id, "أرسل رقم الطلب لمتابعته." if lang == "ar" else "Send your request reference number.")
        return
    if data == "c:faq":
        faqs = get_settings().get("faqs", [])
        if not faqs:
            bot_send(chat_id, "لا توجد أسئلة منشورة." if lang == "ar" else "No FAQs have been published yet.")
        else:
            body = "\n\n".join(f"❔ {lang_text(row.get('q'), lang)}\n{lang_text(row.get('a'), lang)}" for row in faqs[:10])
            bot_send(chat_id, body)
        send_customer_menu(chat_id, user_id, lang)
        return
    if data == "c:contact":
        settings = get_settings()
        support_key = "support_ar" if lang == "ar" else "support_en"
        support = settings.get("bot_texts", {}).get(support_key, "")
        details = f"{support}\nEmail: {settings.get('email')}\nTelegram: {settings.get('telegram')}\nPhone: {settings.get('phone')}"
        bot_send(chat_id, details, {"inline_keyboard": [[{"text": "القائمة الرئيسية" if lang == "ar" else "Main menu", "callback_data": "c:menu"}]]})
        return
    if data == "c:menu":
        set_customer_state(user_id, chat_id, lang, "", {})
        send_customer_menu(chat_id, user_id, lang)


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Content-Security-Policy", "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
    return response


@app.get("/media/<string:asset_key>")
def media_asset(asset_key):
    with SessionLocal() as db:
        asset = db.get(MediaAsset, asset_key)
        if not asset:
            abort(404)
        data = asset.data
        content_type = asset.content_type if asset.content_type in ("image/jpeg", "image/png", "image/webp") else "application/octet-stream"
    return Response(data, mimetype=content_type, headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"})


@app.get("/")
def home():
    settings = get_settings()
    bot_username = clean_text(os.getenv("TELEGRAM_BOT_USERNAME", ""), 80).lstrip("@")
    bot_url = f"https://t.me/{bot_username}" if bot_username else settings.get("telegram", "")
    return render_template("index.html", settings=settings, bot_url=bot_url, bot_ready=bool(bot_username), sent=(request.args.get("sent") == "1"))


@app.post("/submit")
def submit_inquiry():
    check_csrf()
    if request.form.get("company_website", "").strip():
        return redirect(url_for("home", sent=1) + "#contact")
    name = clean_text(request.form.get("name"), 120)
    contact = clean_text(request.form.get("contact"), 180)
    service = clean_text(request.form.get("service"), 160)
    details = clean_text(request.form.get("details"), 1800)
    if not name or not contact or not service:
        flash("يرجى تعبئة الاسم ووسيلة التواصل ونوع الخدمة." if session.get("lang") == "ar" else "Please complete your name, contact method and service.", "error")
        return redirect(url_for("home") + "#contact")
    with db_session() as db:
        inquiry = Inquiry(name=name, contact=contact, service=service, details=details, status="new")
        db.add(inquiry)
        db.flush()
        item_id = inquiry.id
    notify_admins(f"طلب جديد من الموقع\nرقم الطلب: #{item_id}\nالاسم: {name}\nالتواصل: {contact}\nالخدمة: {service}\nالتفاصيل: {details or 'لا توجد تفاصيل'}")
    return redirect(url_for("home", sent=1) + "#contact")


@app.get("/health")
def health():
    try:
        with db_session() as db:
            db.execute(select(1))
        return jsonify({"ok": True, "service": "Abdulrahman Digital", "database": "connected"})
    except SQLAlchemyError:
        return jsonify({"ok": False, "service": "Abdulrahman Digital", "database": "unavailable"}), 503


@app.post("/telegram/webhook")
def telegram_webhook():
    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    if not bot_token() or not secret:
        return jsonify({"ok": False, "error": "Telegram webhook is not configured"}), 503
    supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not hmac.compare_digest(supplied, secret):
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


@app.post("/admin/telegram/setup")
def admin_telegram_setup():
    if not is_admin():
        abort(403)
    check_csrf()
    token = bot_token()
    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    site_url = os.getenv("SITE_URL", request.url_root.rstrip("/")).strip().rstrip("/")
    if not token or not secret or not site_url.startswith("https://"):
        flash("أكمل TELEGRAM_BOT_TOKEN و TELEGRAM_WEBHOOK_SECRET و SITE_URL (https) في إعدادات الاستضافة.", "error")
        return redirect(url_for("admin") + "#telegram")
    ok, _result, error = telegram_api_result("setWebhook", {
        "url": site_url + "/telegram/webhook", "secret_token": secret,
        "allowed_updates": ["message", "callback_query"], "drop_pending_updates": False,
    })
    flash("تم تفعيل Webhook بنجاح." if ok else "تعذر تفعيل Webhook: " + str(error or "خطأ غير معروف"), "success" if ok else "error")
    return redirect(url_for("admin") + "#telegram")


@app.get("/admin")
def admin():
    if not is_admin():
        return redirect(url_for("admin_login"))
    settings = get_settings()
    with SessionLocal() as db:
        inquiries = db.scalars(select(Inquiry).order_by(desc(Inquiry.created_at)).limit(80)).all()
        total = db.scalar(select(func.count()).select_from(Inquiry)) or 0
        new_count = db.scalar(select(func.count()).select_from(Inquiry).where(Inquiry.status == "new")) or 0
    return render_template("admin.html", settings=settings, inquiries=inquiries, total=total, new_count=new_count)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if is_admin():
        return redirect(url_for("admin"))
    if request.method == "POST":
        check_csrf()
        username = os.getenv("ADMIN_USERNAME", "admin")
        password = os.getenv("ADMIN_PASSWORD", "")
        supplied_user = request.form.get("username", "")
        supplied_password = request.form.get("password", "")
        if password and hmac.compare_digest(supplied_user, username) and hmac.compare_digest(supplied_password, password):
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
    settings["brand"] = clean_text(request.form.get("brand"), 60) or "عبدالرحمن"
    settings["english_tagline"] = clean_text(request.form.get("english_tagline"), 120)
    settings["phone"] = clean_text(request.form.get("phone"), 40)
    settings["email"] = clean_text(request.form.get("email"), 180)
    settings["telegram"] = clean_text(request.form.get("telegram"), 240)
    settings["notice"] = clean_text(request.form.get("notice"), 240)
    settings["currency"] = clean_text(request.form.get("currency"), 8) or "USD"
    for key in ("hero", "about"):
        for language in ("ar", "en"):
            for field in settings[key].get(language, {}):
                max_len = 900 if field == "description" else 240
                settings[key][language][field] = clean_text(request.form.get(f"{key}_{language}_{field}"), max_len)
    services = []
    titles_ar = request.form.getlist("service_title_ar[]")
    titles_en = request.form.getlist("service_title_en[]")
    desc_ar = request.form.getlist("service_desc_ar[]")
    desc_en = request.form.getlist("service_desc_en[]")
    prices = request.form.getlist("service_price[]")
    notes_ar = request.form.getlist("service_note_ar[]")
    notes_en = request.form.getlist("service_note_en[]")
    active = request.form.getlist("service_active[]")
    for index, title_ar in enumerate(titles_ar):
        title_ar = clean_text(title_ar, 100)
        title_en = clean_text(titles_en[index] if index < len(titles_en) else "", 100)
        if not title_ar and not title_en:
            continue
        services.append({
            "title": {"ar": title_ar, "en": title_en},
            "description": {"ar": clean_text(desc_ar[index] if index < len(desc_ar) else "", 500), "en": clean_text(desc_en[index] if index < len(desc_en) else "", 500)},
            "price": clean_text(prices[index] if index < len(prices) else "", 60),
            "price_note": {"ar": clean_text(notes_ar[index] if index < len(notes_ar) else "يحدد حسب المتطلبات", 100), "en": clean_text(notes_en[index] if index < len(notes_en) else "Quoted to scope", 100)},
            "active": str(index) in active,
        })
    if request.form.get("services_submitted") == "1":
        settings["services"] = services
    faq_q_ar = request.form.getlist("faq_q_ar[]")
    faq_q_en = request.form.getlist("faq_q_en[]")
    faq_a_ar = request.form.getlist("faq_a_ar[]")
    faq_a_en = request.form.getlist("faq_a_en[]")
    faqs = []
    for index, question in enumerate(faq_q_ar):
        question = clean_text(question, 240)
        if question:
            faqs.append({"q": {"ar": question, "en": clean_text(faq_q_en[index] if index < len(faq_q_en) else "", 240)},
                         "a": {"ar": clean_text(faq_a_ar[index] if index < len(faq_a_ar) else "", 700),
                               "en": clean_text(faq_a_en[index] if index < len(faq_a_en) else "", 700)}})
    settings["faqs"] = faqs
    if request.form.get("projects_submitted") == "1":
        project_titles = request.form.getlist("project_title[]")
        project_categories = request.form.getlist("project_category[]")
        project_descriptions = request.form.getlist("project_description[]")
        project_images = request.form.getlist("project_image[]")
        projects = []
        for index, title in enumerate(project_titles):
            title = clean_text(title, 100)
            category = clean_text(project_categories[index] if index < len(project_categories) else "", 70)
            description = clean_text(project_descriptions[index] if index < len(project_descriptions) else "", 500)
            image_url = clean_text(project_images[index] if index < len(project_images) else "", 500)
            parsed = urlparse(image_url) if image_url else None
            if parsed and (parsed.scheme not in ("https", "http") or not parsed.netloc) and not image_url.startswith("/media/"):
                image_url = ""
            if title and category and description:
                projects.append({"title": title, "category": category, "description": description, "image": image_url})
        settings["projects"] = projects
    bot_texts = settings.setdefault("bot_texts", {})
    for field in ("welcome_ar", "welcome_en", "support_ar", "support_en", "quote_done_ar", "quote_done_en"):
        bot_texts[field] = clean_text(request.form.get(f"bot_{field}"), 900)
    save_settings(settings)
    flash("تم حفظ الهوية والأسعار والخدمات ورسائل البوت.", "success")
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


def init_db():
    Base.metadata.create_all(engine)
    with db_session() as db:
        if not db.get(SiteSettings, 1):
            db.add(SiteSettings(id=1, data=json.dumps(DEFAULT_SETTINGS, ensure_ascii=False), updated_at=datetime.now(timezone.utc)))
        else:
            row = db.get(SiteSettings, 1)
            try:
                existing = json.loads(row.data or "{}")
            except (TypeError, json.JSONDecodeError):
                existing = {}
            migrated = migrate_legacy(existing)
            if migrated != existing:
                row.data = json.dumps(migrated, ensure_ascii=False)
                row.updated_at = datetime.now(timezone.utc)


init_db()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")))
