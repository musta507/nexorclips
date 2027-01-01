"""ClipProfit Hispano — plataforma de clipping: campañas, clips, vistas y pagos."""
import base64
import csv
import hashlib
import hmac
import io
import json
from concurrent.futures import ThreadPoolExecutor
import logging
import math
import os

# Web de pruebas (18 dic, Mustapha): una segunda web en Railway con STAGING=1 que enseña la rama panel-nuevo con datos
# de ejemplo. Nunca gasta ni mueve dinero: se quitan aquí, antes de cargar nada, las claves de Apify, Whop, correo,
# Bunny, avisos y WhatsApp, aunque Railway las haya copiado de la web real.
STAGING = os.environ.get("STAGING") == "1"
if STAGING:
    for _k in list(os.environ):
        if _k.startswith(("APIFY_TOKEN", "WHOP_", "RESEND_", "SMTP_", "MAIL_FROM", "BUNNY_", "NTFY_", "SENTRY_",
                          "WHATSAPP_", "VAPID_", "CRON_SECRET", "ANTHROPIC_")):
            os.environ.pop(_k, None)
import re
import secrets
import unicodedata
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from functools import wraps
from urllib.parse import quote, urlencode, urlparse

import requests

import clipdata
import ghl
from flask import (Flask, Response, abort, flash as _flask_flash, has_request_context, jsonify, redirect, render_template,
                   g, request, send_from_directory, session, url_for)
from flask import get_flashed_messages as _flashed
from flask.sessions import SecureCookieSessionInterface
from flask_login import (LoginManager, UserMixin, current_user, login_required,
                         login_user, logout_user)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event, inspect as sa_inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from PIL import Image as _PILImage
import warnings as _warnings
# 21 dic (auditoría): una foto de pocos KB puede pedir cientos de MB al abrirse; por encima de 40 megapíxeles no se abre
# (Pillow da el error al doble del límite; entre 20 y 40 solo avisa, y ese aviso también se trata como error)
_PILImage.MAX_IMAGE_PIXELS = 20_000_000
_warnings.simplefilter("error", _PILImage.DecompressionBombWarning)
IMG_BOMB = (_PILImage.DecompressionBombError, _PILImage.DecompressionBombWarning)
from werkzeug.security import check_password_hash, generate_password_hash

import push as webpush
import views as viewcounter
import official

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("clipprofit")

# ---------------------------------------------------------------- configuración
PRODUCTION = bool(os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("PRODUCTION") == "1")

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

secret = os.environ.get("SECRET_KEY", "")
if not secret:
    if PRODUCTION:
        raise RuntimeError("Falta la variable SECRET_KEY en Railway. Añádela y vuelve a desplegar.")
    secret = "solo-para-pruebas-en-local"
TOKEN_SECRET = secret                                     # las claves guardadas (cifradas) siguen con la de siempre
if STAGING:
    # 21 dic (auditoría): la web de pruebas entra sola como admin; si Railway le copió la SECRET_KEY de la real, su
    # cookie valía también allí. Aquí se firma con otra clave y con otro nombre de cookie: nunca sirven en la real.
    import hashlib as _hl
    secret = _hl.sha256(("staging|" + secret).encode()).hexdigest()
app.config.update(
    SECRET_KEY=secret,
    SESSION_COOKIE_NAME="stg_session" if STAGING else "session",
    REMEMBER_COOKIE_NAME="stg_remember" if STAGING else "remember_token",
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=PRODUCTION,
    REMEMBER_COOKIE_SECURE=PRODUCTION,
    REMEMBER_COOKIE_HTTPONLY=True,
    REMEMBER_COOKIE_DURATION=timedelta(days=30),
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,
    SEND_FILE_MAX_AGE_DEFAULT=31536000,          # css, js, fuentes e iconos: el móvil los guarda un año
    COMPRESS_MIMETYPES=["text/html", "text/css", "application/javascript", "text/javascript", "application/json",
                        "image/svg+xml", "application/manifest+json"],
    COMPRESS_MIN_SIZE=600,
)
SENTRY_DSN = os.environ.get("SENTRY_DSN", "").strip()
if SENTRY_DSN:                                    # aviso automático de errores: página, usuario y línea
    try:
        import sentry_sdk
        sentry_sdk.init(dsn=SENTRY_DSN, traces_sample_rate=0, send_default_pii=False,
                        environment="produccion" if PRODUCTION else "pruebas")
    except Exception:  # noqa: BLE001  (si falta la librería o la clave está mal, la web arranca igual)
        SENTRY_DSN = ""
def preloading():
    """¿Es una página que el navegador pide por adelantado (static/instante.js, o al pasar el ratón por un enlace)? Nadie la está mirando
    todavía: no puede gastar los avisos pendientes («Guardado») ni pisar la sesión de lo que esa persona esté haciendo a la vez."""
    return bool(has_request_context() and request.method == "GET" and "_csrf" in session
                and (request.headers.get("X-Precarga") or request.headers.get("X-Sec-Purpose") == "prefetch"))


class _Sessions(SecureCookieSessionInterface):
    """La sesión va en una cookie, y cada respuesta la volvía a escribir aunque no la hubiera tocado: una foto o un aviso que tardaba un poco
    más dejaba la de antes, y el siguiente botón fallaba o se perdía el «Guardado». Ahora solo la escribe quien la cambia, y las páginas
    que alguien abre (para que dure 30 días más)."""
    def should_set_cookie(self, app, session):
        if preloading() or not session.modified and "text/html" not in request.headers.get("Accept", ""):
            return False
        return super().should_set_cookie(app, session)


app.session_interface = _Sessions()
app.jinja_env.globals["get_flashed_messages"] = lambda *a, **k: [] if preloading() else _flashed(*a, **k)

from flask_compress import Compress
Compress(app)                                     # envía las páginas comprimidas: cargan mucho antes con datos móviles
db_url = (os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PRIVATE_URL")
          or os.environ.get("DATABASE_PUBLIC_URL") or "").strip().strip('"').strip("'")
if not db_url and os.environ.get("PGHOST"):      # también vale si Railway nos da las piezas sueltas
    from urllib.parse import quote
    db_url = "postgresql://{}:{}@{}:{}/{}".format(quote(os.environ.get("PGUSER", "postgres")), quote(os.environ.get("PGPASSWORD", "")),
                                                   os.environ["PGHOST"], os.environ.get("PGPORT", "5432"), os.environ.get("PGDATABASE", "railway"))
db_url = db_url or "sqlite:///plataforma.db"
if PRODUCTION and not db_url.startswith(("postgres://", "postgresql")):
    seen = sorted(k for k in os.environ if "DATABASE" in k or k.startswith("PG"))
    raise RuntimeError("Falta la base de datos. En Railway: añade PostgreSQL y en la web la variable "
                       "DATABASE_URL=${{Postgres.DATABASE_URL}}. Variables de base de datos que veo (solo el nombre, "
                       "nunca el valor): " + (", ".join(f"{k}{' (vacía)' if not os.environ.get(k) else ''}" for k in seen) or "ninguna"))
for prefix in ("postgres://", "postgresql://"):   # Railway da "postgresql://"; usamos el conector psycopg2
    if db_url.startswith(prefix):
        db_url = "postgresql+psycopg2://" + db_url[len(prefix):]
app.config["SQLALCHEMY_DATABASE_URI"] = db_url
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True, "pool_recycle": 280}

APP_NAME = os.environ.get("APP_NAME", "ClipProfit Hispano")
SUPPORT_EMAIL = os.environ.get("SUPPORT_EMAIL", "")
CURRENCY = os.environ.get("CURRENCY", "$")
CURRENCY_CODE = os.environ.get("CURRENCY_CODE", "USD")
REFRESH_DAYS = int(os.environ.get("REFRESH_DAYS", "0"))        # 0 = se cuentan hasta que acaba la campaña
MIN_WITHDRAW = float(os.environ.get("MIN_WITHDRAW", "1"))           # Whop no envía pagos de menos de 1 $
# Pagos (24 nov, Mustapha, opción A): el clipper ya no pide retiros; al terminar cada campaña el equipo la revisa y paga a
# todos de una vez (Pagos de la campaña). CLIPPER_WITHDRAW=1 en Railway vuelve a enseñar «Retirar».
CLIPPER_WITHDRAW = os.environ.get("CLIPPER_WITHDRAW", "").strip() == "1"
MAX_CLIPS_DAY = int(os.environ.get("MAX_CLIPS_DAY", "0"))      # 0 = sin límite de clips al día
PAYOUT_DAYS = int(os.environ.get("PAYOUT_DAYS", "7"))          # plazo de pago que se promete al clipper
ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get("ADMIN_EMAIL", "").split(",") if e.strip()}          # dueños: todo
REVIEWER_EMAILS = {e.strip().lower() for e in os.environ.get("REVIEWER_EMAILS", "").split(",") if e.strip()}   # revisan clips y solicitudes
SUPPORT_EMAILS = {e.strip().lower() for e in os.environ.get("SUPPORT_EMAILS", "").split(",") if e.strip()}     # atienden mensajes
# 31 dic (Mustapha: «vuelve a poner la parte de clippers… tal cual como estaba antes»): la parte pública de los clippers está abierta. El panel nuevo
# del equipo sigue sin nada de ella (clippers_here) y con su entrada «ClipProfit Team» en /equipo. CLIPPERS=0 la cierra otra vez, como el 30 dic.
CLIPPERS_ON = os.environ.get("CLIPPERS", "1").strip() != "0"
ADMIN_ROLES = {"owner": "Dueño", "reviewer": "Revisor", "support": "Soporte"}
# Panel técnico (claves, errores, Apify, Whop, copias…): solo estos correos. Vacío = cualquier dueño (hasta configurarlo)
TECH_EMAILS = {e.strip().lower() for e in os.environ.get("TECH_EMAILS", "").split(",") if e.strip()}


def creators_on():
    """Cada creador paga desde su propio Whop (con la app de ClipProfit instalada). Es la única forma (Mustapha, 24 nov):
    el dinero va del creador al clipper sin pasar por ClipProfit. Solo las campañas sin creador usan el Whop principal."""
    return True
CRON_SECRET = os.environ.get("CRON_SECRET", "")
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()           # avisos al móvil del admin con la app ntfy
NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
WHOP_API_KEY = os.environ.get("WHOP_API_KEY", "").strip()
# Avisos a los clippers: al navegador/móvil (Web Push) y por WhatsApp (API oficial de Meta, con plantilla aprobada)
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
VAPID_PUBLIC_KEY = webpush.vapid_public(VAPID_PRIVATE_KEY) if VAPID_PRIVATE_KEY else ""
WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "").strip()
WHATSAPP_PHONE_ID = os.environ.get("WHATSAPP_PHONE_ID", "").strip()
WHATSAPP_TEMPLATE = os.environ.get("WHATSAPP_TEMPLATE", "aviso_general").strip()
WHATSAPP_LANG = os.environ.get("WHATSAPP_LANG", "es").strip()
# Formación: los vídeos se suben a Bunny Stream (la clave solo vive en Railway; el navegador sube con una firma temporal)
BUNNY_LIBRARY_ID = os.environ.get("BUNNY_LIBRARY_ID", "").strip()
BUNNY_API_KEY = os.environ.get("BUNNY_API_KEY", "").strip()
BUNNY_TOKEN_KEY = os.environ.get("BUNNY_TOKEN_KEY", "").strip()     # opcional: solo se ven los vídeos desde la web
BUNNY_CDN_HOST = os.environ.get("BUNNY_CDN_HOST", "").strip().removeprefix("https://").strip("/")   # vz-xxxx.b-cdn.net: miniaturas
# El dinero de cada campaña sale del Whop de su creador, nunca de la cuenta principal (Mustapha, 24 nov): en la web real
# no se puede activar una campaña sin creador. REQUIRE_CREATOR=0 en Railway lo quita
REQUIRE_CREATOR = os.environ.get("REQUIRE_CREATOR", "1" if PRODUCTION else "0").strip() == "1"
NO_CREATOR_MSG = "Elige qué creador paga esta campaña («Paga desde el Whop de»). Si aún no está, añádelo en Creadores."
# Modo oscuro: apagado (24 nov, Mustapha: «quítalo y luego lo ponemos mejor»). El código y los colores siguen; DARK_MODE=1 lo enciende
DARK_MODE = os.environ.get("DARK_MODE", "").strip() == "1"
WHOP_COMPANY_ID = os.environ.get("WHOP_COMPANY_ID", "").strip()
WHOP_APP_API_KEY = os.environ.get("WHOP_APP_API_KEY", "").strip()
# «Conectar con Whop» para los clippers (OAuth de Whop): el código app_… de la app y, si Whop lo pide, su secreto
WHOP_CLIENT_ID = os.environ.get("WHOP_CLIENT_ID", "").strip()
WHOP_CLIENT_SECRET = os.environ.get("WHOP_CLIENT_SECRET", "").strip()
# La app de ClipProfit en Whop que instalan los creadores (sin claves): su app_… para el enlace de instalación
WHOP_APP_ID = (os.environ.get("WHOP_APP_ID", "").strip() or WHOP_CLIENT_ID)   # prueba de la opción 2: la app de Whop que instalan los creadores
WHOP_API = os.environ.get("WHOP_API_URL", "https://api.whop.com/api/v1").rstrip("/")
WHOP_AUTO_MAX = float(os.environ.get("WHOP_AUTO_MAX", "50"))    # retiros por encima de esto los aprueba un admin (0 = sin tope)
WHOP_AUTO_DAILY = float(os.environ.get("WHOP_AUTO_DAILY", "300"))  # máximo pagado solo en 24 h entre todos; lo que pase espera a un admin (0 = sin tope)
WHOP_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{2,40}$")
# En producción la web vive en app.clipprofit.es (la dirección de Railway manda ahí); BASE_URL en Railway lo cambia
BASE_URL = os.environ.get("BASE_URL", "https://app.clipprofit.es" if PRODUCTION else "").strip().strip('"').rstrip("/")
if BASE_URL and not BASE_URL.startswith("http"):
    BASE_URL = "https://" + BASE_URL
if PRODUCTION and not STAGING and ".up.railway.app" in BASE_URL:      # una BASE_URL vieja con la dirección de Railway: manda el dominio propio
    BASE_URL = "https://app.clipprofit.es"
IMG_FORMATS = ("JPEG", "PNG", "WEBP", "GIF")      # solo se abren estos formatos de imagen: los raros (TIFF, BMP, PDF…) son los que traen los fallos
DEV_LOGIN_KEY = os.environ.get("DEV_LOGIN_KEY", "").strip()   # en la web de pruebas, clave para entrar sin Google
DEV_LOGIN = os.environ.get("DEV_LOGIN") == "1" and (not PRODUCTION or (STAGING and len(DEV_LOGIN_KEY) >= 12))
# «Empezar de cero» borra datos reales: en producción está apagado salvo que se active a propósito en Railway
ALLOW_WIPE = os.environ.get("ALLOW_WIPE") == "1" or not PRODUCTION

PLATFORMS = {"tiktok": "TikTok", "instagram": "Instagram", "youtube": "YouTube Shorts", "facebook": "Facebook Reels"}
CATEGORIES = {"streamer": "Creadores"}          # todas las campañas son de clipping de creadores
CATEGORY_ONE = {"streamer": "Creador"}
USDT_METHOD = "Cripto (USDT · TRC20)"
WHOP_METHOD = "Whop"
PAYOUT_METHODS = [WHOP_METHOD]                                    # Whop es la única forma de cobro
PAYOUT_AVAILABLE = {WHOP_METHOD}
PAYOUT_OPEN = ("solicitado", "procesando")                        # retiros que aún no han terminado
PAYOUT_ONLY_WHOP_MSG = "Los pagos se hacen solo por Whop. Conecta tu usuario de Whop para cobrar."
FLAG_LABELS = {
    "cuenta_no_declarada": "Cuenta no vinculada",
    "cuenta_de_otro": "Cuenta de otro clipper",
    "subida_rapida": "Subida de vistas sospechosa",
    "pocos_likes": "Muy pocos likes para sus vistas",
    "publicado_antes": "Publicado antes de unirse a la campaña",
}
# Motivos de rechazo fijos (el clipper ve el texto; se puede añadir un mensaje)
REJECT_REASONS = {
    "reglas": "No cumple las reglas de la campaña",
    "menciones": "Faltan las menciones o hashtags obligatorios",
    "audio": "No usa el material de la campaña",
    "calidad": "Calidad baja (imagen, audio o edición)",
    "duplicado": "Contenido repetido o reutilizado",
    "vistas": "Vistas no orgánicas o sospechosas",
    "antiguo": "Publicado antes de unirte a la campaña",
    "cuenta": "La cuenta no está verificada en esta campaña",
    "otro": "Otro motivo",
}
SYSTEM_REASONS = {"caducado": "No llegó al pago mínimo a tiempo",
                  "sin_estadisticas": "No verificaste las vistas a tiempo"}
STATS_HOURS = 72                    # plazo para subir el vídeo de estadísticas desde que el clip llega al mínimo
STATS_MAX_MB = 100
CAMPAIGN_KINDS = {"clipping": "Clipping"}
COUNTRIES = {
    "ES": "España", "MX": "México", "AR": "Argentina", "CO": "Colombia", "CL": "Chile", "PE": "Perú",
    "VE": "Venezuela", "EC": "Ecuador", "GT": "Guatemala", "CU": "Cuba", "BO": "Bolivia", "DO": "República Dominicana",
    "HN": "Honduras", "PY": "Paraguay", "SV": "El Salvador", "NI": "Nicaragua", "CR": "Costa Rica", "PA": "Panamá",
    "UY": "Uruguay", "PR": "Puerto Rico", "US": "Estados Unidos", "GQ": "Guinea Ecuatorial", "OT": "Otro país",
}
LANGUAGES = {"es": "Español", "en": "Inglés", "pt": "Portugués", "ca": "Catalán", "fr": "Francés", "it": "Italiano"}
MAX_HANDLES = 5
MAX_QUESTIONS = 10
CENT = 0.005

db = SQLAlchemy(app)
# Dinero: se guarda como número decimal exacto (NUMERIC), nunca como coma flotante. Python lo recibe como float
# y cents() redondea cada operación al céntimo; así lo guardado siempre cuadra.
Money = db.Numeric(14, 2, asdecimal=False)
Rate = db.Numeric(14, 4, asdecimal=False)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = None


# ---------------------------------------------------------------- modelos
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    avatar_url = db.Column(db.String(500), default="")
    google_sub = db.Column(db.String(64), unique=True, nullable=True)
    password_hash = db.Column(db.String(255), default="")      # solo si se registró con correo y contraseña
    is_admin = db.Column(db.Boolean, default=False)
    admin_role = db.Column(db.String(20), default="")          # owner · reviewer · support (sale de las variables de Railway)
    admin_seen_at = db.Column(db.DateTime, nullable=True)       # última vez que abrió el panel (Panel técnico → Salud)
    email_verified_at = db.Column(db.DateTime, nullable=True)   # confirmó su correo (Google ya lo confirma)
    email_off = db.Column(db.Boolean, default=False)           # no quiere avisos por correo (los de su cuenta sí le llegan)
    clips_manual = db.Column(db.Boolean, default=False)        # apagó la «subida automática» de las 3:00: solo cuentan los clips que añade por enlace
    admin_seen_ua = db.Column(db.String(200), default="")      # con qué dispositivo
    staff_perms = db.Column(db.String(300), default="")        # funciones generales de un mod (STAFF_PERMS, separadas por comas)
    team_perms = db.Column(db.String(300), default="")         # Equipo del panel nuevo: secciones que puede abrir (TEAM_PERMS)
    is_banned = db.Column(db.Boolean, default=False)
    ban_reason = db.Column(db.String(255), default="")
    payout_method = db.Column(db.String(60), default="")
    payout_details = db.Column(db.String(255), default="")
    whop_user_id = db.Column(db.String(40), default="")
    whop_username = db.Column(db.String(80), default="")
    whop_changed_at = db.Column(db.DateTime, nullable=True)   # cuándo cambió su Whop por otro (aviso en Pagos, WHOP_CHANGE_DAYS)
    tiktok_handles = db.Column(db.String(400), default="")
    instagram_handles = db.Column(db.String(400), default="")
    youtube_handles = db.Column(db.String(400), default="")
    facebook_handles = db.Column(db.String(400), default="")
    verified_handles = db.Column(db.String(1200), default="")   # sin uso (de una versión antigua); se puede borrar más adelante
    verify_code = db.Column(db.String(12), default="")           # código que el clipper pone en su bio para verificar sus cuentas
    accepted_terms_at = db.Column(db.DateTime, nullable=True)
    terms_version = db.Column(db.String(12), default="")         # versión de los Términos que aceptó con la casilla (TERMS_VERSION)
    trusted = db.Column(db.Boolean, default=False)                # de confianza: sus clips se pueden aprobar solos
    country = db.Column(db.String(2), default="")
    country_other = db.Column(db.String(60), default="")       # si elige «Otro país», el que escribe
    username = db.Column(db.String(24), default="", index=True)   # @usuario en la web (se elige al entrar la primera vez)
    theme = db.Column(db.String(8), default="")   # "dark" = modo oscuro (lo elige el usuario; por defecto claro)

    @property
    def country_name(self):
        if self.country == "OT":
            return self.country_other or "Otro país"
        return COUNTRIES.get(self.country or "", "")
    languages = db.Column(db.String(60), default="")
    whatsapp = db.Column(db.String(30), default="")
    onboarded_at = db.Column(db.DateTime, nullable=True)
    wa_joined_at = db.Column(db.DateTime, nullable=True)        # pulsó «Unirme» al grupo general de WhatsApp
    notify_off = db.Column(db.String(400), default="")             # avisos apagados: «evento.canal» separados por comas
    avatar_data = db.deferred(db.Column(db.LargeBinary, nullable=True))
    avatar_ver = db.Column(db.Integer, default=0)
    last_seen_at = db.Column(db.DateTime, nullable=True)
    rank_pos = db.Column(db.Integer, nullable=True)        # puesto en la clasificación en la última lectura diaria
    rank_prev = db.Column(db.Integer, nullable=True)       # …y en la anterior (para enseñar cuántos puestos sube)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def initial(self):
        return (self.name or self.email or "?")[0].upper()

    @property
    def payout_ready(self):
        """True si tiene una forma de cobro activa y completa."""
        if self.payout_method == WHOP_METHOD:
            return bool(self.whop_user_id) and whop_enabled()
        return self.payout_method in PAYOUT_AVAILABLE and bool(self.payout_details)

    @property
    def payout_label(self):
        if self.payout_method == WHOP_METHOD and self.whop_user_id:
            return f"Whop · @{self.whop_username}"
        if self.payout_details:
            d = self.payout_details
            return f"USDT · {d[:6]}…{d[-4:]}" if len(d) > 12 else f"USDT · {d}"
        return ""

    def bio_code(self):
        """Código que el clipper pone en su bio para demostrar que la cuenta es suya."""
        if not self.verify_code:
            self.verify_code = "CP" + str(secrets.randbelow(900000) + 100000)
            db.session.commit()
        return self.verify_code

    def handles(self, platform):
        raw = getattr(self, f"{platform}_handles", "") or ""
        return [h for h in raw.split(",") if h]

    @property
    def has_any_handle(self):
        return any(self.handles(p) for p in PLATFORMS)



class Creator(db.Model):
    """Creador que paga sus campañas desde SU Whop. La clave nunca se guarda aquí:
    va en una variable de Railway (p. ej. WHOP_KEY_PABLO) y aquí solo se guarda el NOMBRE de esa variable."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    contact = db.Column(db.String(255), default="")          # correo, WhatsApp… para avisarle
    key_var = db.Column(db.String(60), default="")           # nombre de la variable de Railway con su clave de Whop
    company_id = db.Column(db.String(40), default="")        # biz_ de su empresa (si se deja vacío, se detecta con la clave)
    notes = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    campaigns = db.relationship("Campaign", backref="creator", lazy=True)


class Campaign(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    creator_id = db.Column(db.Integer, db.ForeignKey("creator.id"), nullable=True, index=True)   # quién paga (vacío = cuenta principal)
    song = db.Column(db.String(200), nullable=False)
    artist = db.Column(db.String(200), nullable=False)
    cover_url = db.Column(db.String(500), default="")
    cover_data = db.deferred(db.Column(db.LargeBinary, nullable=True))
    cover_mime = db.Column(db.String(40), default="")
    cover_version = db.Column(db.Integer, default=0)       # 0 = sin imagen subida
    cover_tint = db.Column(db.String(200), default="")     # color de la tarjeta destacada, sacado de la portada
    backfill_days = db.Column(db.Integer, default=0)       # plan de distribución: cuenta también los vídeos de N días antes de añadir la cuenta
    private_to = db.Column(db.Integer, nullable=True)      # plan «solo lo veo yo» (19 dic): id del único usuario que lo ve
    cover_lqip = db.Column(db.Text, default="")            # versión diminuta de la portada (se ve mientras carga la buena)
    cover_meta_v = db.Column(db.Integer, default=0)        # de qué versión de la portada son el color y la miniatura
    sound_url = db.Column(db.String(500), default="")
    materials = db.Column(db.Text, default="")               # materiales de referencia: «Nombre | enlace» por línea
    rules = db.Column(db.Text, default="")                 # reglas: qué publicar
    rules_required = db.Column(db.Text, default="")        # reglas: obligatorio
    rules_forbidden = db.Column(db.Text, default="")       # reglas: prohibido
    rate = db.Column(Rate, nullable=False)              # pago por cada 1.000.000 de vistas (el más alto de las redes)
    rate_tiktok = db.Column(Rate, nullable=True)        # pago de cada red (vacío = el general)
    rate_instagram = db.Column(Rate, nullable=True)
    rate_youtube = db.Column(Rate, nullable=True)
    rate_facebook = db.Column(Rate, nullable=True)
    min_tiktok = db.Column(Money, nullable=True)         # pago mínimo por clip de cada red en dinero (vacío = el general, 0 = sin mínimo)
    min_instagram = db.Column(Money, nullable=True)
    min_youtube = db.Column(Money, nullable=True)
    min_facebook = db.Column(Money, nullable=True)
    max_tiktok = db.Column(Money, nullable=True)         # pago máximo por clip de cada red (vacío = el general, 0 = sin tope)
    max_instagram = db.Column(Money, nullable=True)
    max_youtube = db.Column(Money, nullable=True)
    max_facebook = db.Column(Money, nullable=True)
    budget = db.Column(Money, nullable=False)
    spent = db.Column(Money, default=0.0)                # dinero ya asignado a clips (libro de cuentas)
    min_views = db.Column(db.Integer, default=0)            # mínimo para cobrar un vídeo
    max_per_video = db.Column(Money, nullable=True)      # tope por vídeo (vacío = sin tope)
    platforms = db.Column(db.String(100), default="tiktok,instagram,youtube")
    status = db.Column(db.String(20), default="activa")     # activa / pausada / finalizada
    featured = db.Column(db.Boolean, default=False)
    full = db.Column(db.Boolean, default=False)              # plazas completas: no se aceptan solicitudes nuevas
    spots_opened_at = db.Column(db.DateTime, nullable=True)  # última vez que se abrieron plazas (para el destacado automático)
    apply_form_url = db.Column(db.String(500), default="")   # formulario de Google para apuntarse (opcional)
    category = db.Column(db.String(20), default="streamer")
    join_questions = db.Column(db.Text, default="")         # preguntas para unirse, una por línea
    kind = db.Column(db.String(20), default="clipping")      # siempre clipping
    bonus_per_clip = db.Column(Money, nullable=True)        # dinero fijo extra por clip aprobado que llega al mínimo
    starts_at = db.Column(db.DateTime, nullable=True)        # antes de esta fecha no se aceptan clips
    ends_on = db.Column(db.DateTime, nullable=True)          # al llegar, la campaña se cierra sola
    max_members = db.Column(db.Integer, default=0)           # plazas (0 = sin límite); al llenarse pasa a «plazas completas»
    countries = db.Column(db.String(200), default="")        # países permitidos (vacío = todos)
    new_accounts_only = db.Column(db.Boolean, default=False) # hay que usar una cuenta nueva, solo para esta campaña
    earn_days = db.Column(db.Integer, default=0)             # días que un clip suma vistas desde que se envía (0 = hasta el final)
    expire_days = db.Column(db.Integer, default=0)           # días para llegar al mínimo; si no, se rechaza solo (0 = nunca)
    review_at_min = db.Column(db.Boolean, default=True)      # solo se revisa un clip cuando llega al pago mínimo
    auto_approve_trusted = db.Column(db.Boolean, default=False)
    auto_reject_old = db.Column(db.Boolean, default=False)   # rechaza solo los vídeos publicados antes de unirse
    auto_reject_unverified = db.Column(db.Boolean, default=False)
    low_alert_sent = db.Column(db.Boolean, default=False)    # ya se avisó de que queda poco presupuesto
    announcements = db.Column(db.Text, default="")           # anuncios para los clippers («fecha | texto» por línea)
    ideas = db.Column(db.Text, default="")                   # ideas de clips, una por línea
    discord_url = db.Column(db.String(300), default="")      # antiguo (ya no se usa)
    whatsapp_url = db.Column(db.String(300), default="")     # enlace al grupo de WhatsApp de la campaña
    stats_required = db.Column(db.Boolean, default=False)     # al llegar al mínimo, el clipper sube un vídeo de sus estadísticas
    stats_note = db.Column(db.String(300), default="")        # qué países se piden (lo lee el clipper antes de grabar)
    channels_ready = db.Column(db.Boolean, default=False)    # ya tiene sus canales (se crean la primera vez)
    report_token = db.Column(db.String(40), unique=True, nullable=True)
    report_hide = db.Column(db.String(200), default="")      # secciones del informe del cliente que no se enseñan (claves con comas)
    plan_accounts = db.Column(db.Integer, nullable=True)     # lo contratado: cuentas y vídeos al mes (ver plan_quota)
    plan_videos = db.Column(db.Integer, nullable=True)
    go_url = db.Column(db.String(500), default="")     # web a la que llevan los enlaces de sus cuentas (vacío = la landing)
    web_key = db.Column(db.String(16), default="", index=True)    # el código que va en su web para saber qué vídeo trae clientes (web_cliente.py); vacío = no se mide
    web_thanks = db.Column(db.String(200), default="") # la página que sale después de reservar en su web («/gracias»)
    web_seen = db.Column(db.DateTime, nullable=True)   # la última señal que llegó de ese código
    ended_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    submissions = db.relationship("Submission", backref="campaign", lazy=True)

    def rate_for(self, platform):
        """Pago por 1M de vistas de una red concreta."""
        return getattr(self, f"rate_{platform}", None) or self.rate or 0

    @property
    def platform_rates(self):
        """[(red, pago por 1M)] de las redes que acepta la campaña."""
        return [(p, self.rate_for(p)) for p in self.platform_list]

    @property
    def rates_vary(self):
        return len({round(r, 4) for _, r in self.platform_rates}) > 1

    @property
    def min_money(self):
        """Pago mínimo por clip en dinero (lo que un clip tiene que valer para empezar a cobrar)."""
        return round((self.min_views or 0) / 1_000_000 * (self.rate or 0), 2)   # en céntimos, como se escribió

    def min_for(self, platform):
        """Pago mínimo por clip en una red (0 = sin mínimo)."""
        v = getattr(self, f"min_{platform}", None)
        return self.min_money if v is None else round(v, 2)

    def max_for(self, platform):
        """Pago máximo por clip en una red (None = sin tope)."""
        v = getattr(self, f"max_{platform}", None)
        v = self.max_per_video if v is None else v
        return v if v and v > 0 else None

    def min_views_for(self, platform):
        r, m = self.rate_for(platform), self.min_for(platform)
        return int(math.ceil(m * 1_000_000 / r)) if r and m else 0

    @property
    def pay_rows(self):
        """[(red, pago por 1M, mínimo, máximo)] de las redes que acepta la campaña."""
        return [(p, self.rate_for(p), self.min_for(p), self.max_for(p)) for p in self.platform_list]

    @property
    def min_range(self):
        """(el mínimo más bajo, el más alto) de todas las redes — para las tarjetas de fuera."""
        mins = [m for _, _, m, _ in self.pay_rows] or [0]
        return min(mins), max(mins)

    @property
    def top_max(self):
        """El máximo por clip más alto de las redes, o None si alguna no tiene tope."""
        maxs = [m for _, _, _, m in self.pay_rows]
        return None if (not maxs or None in maxs) else max(maxs)

    @property
    def maxs_vary(self):
        return len({m for _, _, _, m in self.pay_rows}) > 1

    @property
    def material_list(self):
        """[(nombre, enlace, tipo)] — tipo sirve para el icono: tiktok, instagram, youtube, drive o link."""
        return [(r["name"], r["url"], r["kind"]) for r in self.resources]

    @property
    def resources(self):
        """Recursos de la campaña: [{icon, name, url, desc, kind}]. Cada línea: «icono | Nombre | enlace | descripción»
        (el icono y la descripción son opcionales; las campañas antiguas tenían «Nombre | enlace»)."""
        out = []
        lines = (self.materials or "").splitlines() or ([self.sound_url] if self.sound_url else [])
        for line in lines:
            parts = [p.strip() for p in line.split("|")]
            ui = next((i for i, p in enumerate(parts) if p.startswith(("https://", "http://"))), None)
            if ui is None:
                continue
            url, before, desc = parts[ui], parts[:ui], " | ".join(parts[ui + 1:]).strip()
            ico = before[0] if len(before) >= 2 and before[0] in RESOURCE_ICONS else ""
            name = (before[1] if ico else " | ".join(before)).strip() if before else ""
            host = urlparse(url).netloc.lower()
            kind = ("tiktok" if "tiktok." in host else "instagram" if "instagram." in host
                    else "youtube" if ("youtube." in host or "youtu.be" in host)
                    else "facebook" if ("facebook." in host or "fb.watch" in host)
                    else "drive" if host.endswith(("drive.google.com", "docs.google.com")) else "link")
            if not name:
                name = {"tiktok": "TikTok", "instagram": "Instagram", "youtube": "YouTube", "facebook": "Facebook",
                        "drive": "Google Drive"}.get(kind) or host.removeprefix("www.") or "Enlace"
            if not ico:
                ico = kind if kind in RESOURCE_ICONS else "folder" if kind == "drive" else "link"
            out.append({"icon": ico, "name": name[:80], "url": url, "desc": desc[:200], "kind": kind})
        return out[:12]

    @property
    def rules_text(self):
        """Todas las reglas en un solo texto (las campañas antiguas tenían 3 apartados separados)."""
        parts = [(self.rules or "").strip()]
        if (self.rules_required or "").strip():
            parts.append("Obligatorio:\n" + self.rules_required.strip())
        if (self.rules_forbidden or "").strip():
            parts.append("Prohibido:\n" + self.rules_forbidden.strip())
        return "\n\n".join(p for p in parts if p)

    @property
    def question_list(self):
        return [q.strip() for q in (self.join_questions or "").splitlines() if q.strip()][:MAX_QUESTIONS]

    @property
    def platform_list(self):
        return [p for p in (self.platforms or "").split(",") if p]

    @property
    def remaining(self):
        return max(round((self.budget or 0) - (self.spent or 0), 2), 0.0)

    @property
    def exhausted(self):
        return (self.spent or 0) >= (self.budget or 0) - CENT

    @property
    def country_list(self):
        return [c for c in (self.countries or "").split(",") if c in COUNTRIES]

    @property
    def not_started(self):
        return bool(self.starts_at and self.starts_at > datetime.utcnow())

    @property
    def low_budget(self):
        return bool(self.budget) and not self.exhausted and self.remaining <= self.budget * 0.2

    @property
    def members_accepted(self):
        return CampaignMember.query.filter_by(campaign_id=self.id, status="aceptada").count() if self.id else 0

    @property
    def announcement_list(self):
        out = []
        for line in (self.announcements or "").splitlines():
            d, sep, t = line.partition("|")
            if sep and t.strip():
                out.append((d.strip(), t.strip()))
            elif line.strip():
                out.append(("", line.strip()))
        return out

    @property
    def idea_list(self):
        return [i.strip() for i in (self.ideas or "").splitlines() if i.strip()][:30]


class Submission(db.Model):
    __table_args__ = (db.Index("ix_submission_status", "status"),                       # casi todo filtra por estado
                      db.Index("ix_submission_campaign_status", "campaign_id", "status"))
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    url = db.Column(db.String(500), nullable=False)
    platform = db.Column(db.String(20), nullable=False)
    video_key = db.Column(db.String(120), unique=True, nullable=False)  # evita repetir vídeos
    views = db.Column(db.Integer, default=0)
    likes = db.Column(db.Integer, nullable=True)
    comments = db.Column(db.Integer, nullable=True)
    shares = db.Column(db.Integer, nullable=True)
    author = db.Column(db.String(80), default="")
    earned = db.Column(Money, default=0.0)              # dinero asignado a este clip; nunca baja solo
    flags = db.Column(db.String(200), default="")
    status = db.Column(db.String(20), default="pendiente")  # pendiente / aprobado / rechazado
    reject_reason = db.Column(db.String(255), default="")
    reject_code = db.Column(db.String(20), default="")
    reviewed_at = db.Column(db.DateTime, nullable=True)
    posted_at = db.Column(db.DateTime, nullable=True)       # cuándo se publicó el vídeo (lo dice Apify)
    appeal_text = db.Column(db.String(1000), default="")     # el clipper puede apelar un rechazo una sola vez
    appeal_status = db.Column(db.String(20), default="")     # "" · pendiente · aceptada · rechazada
    appeal_at = db.Column(db.DateTime, nullable=True)
    review_since = db.Column(db.DateTime, nullable=True)    # cuándo llegó al mínimo y pasó a «Por revisar»
    stats_status = db.Column(db.String(12), default="")      # vídeo de estadísticas: "" · pedido · subiendo · enviado
    stats_guid = db.Column(db.String(64), default="")        # el vídeo en Bunny
    stats_at = db.Column(db.DateTime, nullable=True)        # cuándo lo envió
    stats_asked_at = db.Column(db.DateTime, nullable=True)  # cuándo se le pidió (desde aquí cuenta el plazo)
    stats_reason = db.Column(db.String(300), default="")    # si se le pide otra: qué corregir
    source = db.Column(db.String(10), default="")          # "auto" = la web lo encontró sola en el perfil
    video_guid = db.Column(db.String(64), default="")        # copia del vídeo en Bunny para revisarlo
    video_status = db.Column(db.String(20), default="")      # "" · subiendo · listo · error · borrado
    video_tries = db.Column(db.Integer, default=0)
    media_url = db.Column(db.String(1000), default="")       # enlace de descarga que da Apify (caduca)
    video_error = db.Column(db.String(300), default="")      # por qué falló la copia en Bunny
    thumb_url = db.Column(db.String(1000), default="")       # portada que da Apify (se renueva en cada lectura)
    thumb_data = db.deferred(db.Column(db.LargeBinary, nullable=True))   # portada guardada (las de las redes caducan)
    thumb_ok = db.Column(db.Boolean, default=False)
    caption = db.Column(db.String(300), default="")          # texto del vídeo
    views_updated_at = db.Column(db.DateTime, nullable=True)
    checked_at = db.Column(db.DateTime, nullable=True)
    views_error = db.Column(db.String(255), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    my_demo = db.Column(db.Boolean, default=False)          # demo personal del admin (se quita aparte)
    user = db.relationship("User", backref="submissions")

    @property
    def flag_list(self):
        return [f for f in (self.flags or "").split(",") if f]

    def add_flag(self, f):
        if f not in self.flag_list:
            self.flags = ",".join(self.flag_list + [f])

    def drop_flag(self, f):
        self.flags = ",".join(x for x in self.flag_list if x != f)


class ViewSnapshot(db.Model):
    __table_args__ = (db.Index("ix_view_snapshot_sub_time", "submission_id", "taken_at"),)   # «última lectura hasta tal día»
    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(db.Integer, db.ForeignKey("submission.id"), nullable=False, index=True)
    views = db.Column(db.Integer, nullable=False)
    likes = db.Column(db.Integer, nullable=True)
    comments = db.Column(db.Integer, nullable=True)
    shares = db.Column(db.Integer, nullable=True)
    taken_at = db.Column(db.DateTime, default=datetime.utcnow)


class Payout(db.Model):
    """Retiros: el clipper los solicita y el admin los marca como pagados."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    creator_id = db.Column(db.Integer, db.ForeignKey("creator.id"), nullable=True, index=True)  # de qué Whop sale (vacío = principal)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=True, index=True)  # pago de campaña (vacío = retiro)
    amount = db.Column(Money, nullable=False)
    method = db.Column(db.String(60), default="")
    details = db.Column(db.String(255), default="")
    status = db.Column(db.String(20), default="solicitado")  # solicitado / procesando / pagado / rechazado
    note = db.Column(db.String(255), default="")
    ext_id = db.Column(db.String(80), default="")    # ID de la transferencia en Whop
    error = db.Column(db.String(400), default="")    # última respuesta de Whop si falló (solo la ve el admin)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    paid_at = db.Column(db.DateTime, nullable=True)
    user = db.relationship("User", backref="payouts")
    creator = db.relationship("Creator")


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, index=True)   # Mods: actividad de cada uno
    action = db.Column(db.String(60), nullable=False)
    detail = db.Column(db.String(500), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    admin = db.relationship("User")


class Message(db.Model):
    """Chat de soporte: cada clipper tiene una conversación privada con el equipo (admins)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)   # dueño de la conversación
    from_admin = db.Column(db.Boolean, default=False)
    sender_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    body = db.Column(db.Text, nullable=False)
    image_data = db.deferred(db.Column(db.LargeBinary, nullable=True))     # foto adjunta (captura, etc.)
    image_mime = db.Column(db.String(40), default="")
    read_by_admin = db.Column(db.Boolean, default=False)
    read_by_user = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    user = db.relationship("User", foreign_keys=[user_id])
    sender = db.relationship("User", foreign_keys=[sender_id])


class IgnoredClip(db.Model):
    """Vídeo que el clipper borró de Mis clips: la detección automática no lo vuelve a añadir."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    video_key = db.Column(db.String(120), unique=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class CampMessage(db.Model):
    """Soporte de una campaña: conversación privada de un clipper con el equipo y los mods de esa campaña."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)    # el clipper (dueño del hilo)
    sender_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    from_staff = db.Column(db.Boolean, default=False)
    body = db.Column(db.Text, nullable=False)
    read_by_user = db.Column(db.Boolean, default=False)
    read_by_staff = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    user = db.relationship("User", foreign_keys=[user_id])
    sender = db.relationship("User", foreign_keys=[sender_id])


class CampaignAccount(db.Model):
    """Cuenta con la que un clipper se une a una campaña. Solo puede subir vídeos cuando el equipo la acepta."""
    __table_args__ = (db.UniqueConstraint("campaign_id", "platform", "handle", name="uq_campaign_account"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    platform = db.Column(db.String(20), nullable=False)
    handle = db.Column(db.String(100), nullable=False)
    status = db.Column(db.String(20), default="pendiente", index=True)    # pendiente · aceptada · rechazada
    answers = db.Column(db.Text, default="")                              # respuestas al formulario (JSON)
    bio_verified = db.Column(db.Boolean, default=False)                   # el código estaba en su bio
    bio_status = db.Column(db.String(160), default="")                    # resultado de la última comprobación
    bio_checked_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    decided_at = db.Column(db.DateTime, nullable=True)
    my_demo = db.Column(db.Boolean, default=False)          # demo personal del admin (se quita aparte)
    last_post_at = db.Column(db.DateTime, nullable=True)       # último vídeo que vimos en su perfil
    last_scan_at = db.Column(db.DateTime, nullable=True)       # última vez que miramos su perfil
    avatar_url = db.Column(db.String(1000), default="")        # foto de perfil que da Apify (se renueva)
    display_name = db.Column(db.String(200), default="")      # nombre que da la red (páginas de Facebook: su id no dice nada)
    followers = db.Column(db.Integer, nullable=True)           # seguidores que da la API de la red (21 dic)
    avatar_data = db.deferred(db.Column(db.LargeBinary, nullable=True))  # foto guardada (las de las redes caducan)
    avatar_ok = db.Column(db.Boolean, default=False)
    go_code = db.Column(db.String(40), default="", index=True)    # su enlace neutro: <dominio>/<go_code>
    msgs_at = db.Column(db.DateTime, nullable=True)            # última vez que se leyeron sus mensajes para la bandeja
    msgs_err = db.Column(db.String(300), default="")           # por qué no se pudieron leer
    user = db.relationship("User")
    campaign = db.relationship("Campaign")

    @property
    def answer_list(self):
        try:
            return [(str(q), str(a)) for q, a in json.loads(self.answers or "[]")]
        except (ValueError, TypeError):
            return []


class CampaignMember(db.Model):
    """Solicitud de un clipper para entrar en una campaña: responde a las preguntas y el equipo la acepta o rechaza.
    Una vez aceptado, el clipper añade la cuenta (normalmente creada solo para esa campaña) y la verifica con su bio."""
    __table_args__ = (db.UniqueConstraint("user_id", "campaign_id", name="uq_campaign_member"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    status = db.Column(db.String(20), default="pendiente", index=True)    # pendiente · aceptada · rechazada
    answers = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    decided_at = db.Column(db.DateTime, nullable=True)
    my_demo = db.Column(db.Boolean, default=False)          # demo personal del admin (se quita aparte)
    user = db.relationship("User")
    campaign = db.relationship("Campaign")

    @property
    def answer_list(self):
        try:
            return [(str(q), str(a)) for q, a in json.loads(self.answers or "[]")]
        except (ValueError, TypeError):
            return []


class CampaignWaitlist(db.Model):
    """Clippers que quieren que les avisemos cuando una campaña con plazas completas vuelva a abrir."""
    __table_args__ = (db.UniqueConstraint("user_id", "campaign_id", name="uq_campaign_waitlist"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


def notify_waitlist(camp, sender_id=None):
    """La campaña vuelve a tener plazas: aviso por el chat a todos los que lo pidieron y se vacía la lista."""
    rows = CampaignWaitlist.query.filter_by(campaign_id=camp.id).all()
    for w in rows:
        db.session.add(Message(user_id=w.user_id, from_admin=True, sender_id=sender_id, read_by_admin=True, read_by_user=False,
                               body=f"¡Hay plazas en «{camp.song}»! Ya puedes solicitar entrar en la campaña."))
        notify_user(w.user_id, "plazas", f"Hay plazas en {camp.song}", "Entra ya y pide unirte antes de que se llenen.",
                    f"/campana/{camp.id}", camp_id=camp.id)
        db.session.delete(w)
    return len(rows)


def campaign_member(user_id, campaign_id):
    return CampaignMember.query.filter_by(user_id=user_id, campaign_id=campaign_id).first()


JOIN_STATUSES = {"pendiente": "Sin verificar", "aceptada": "Verificada", "rechazada": "Rechazada"}        # cuentas
MEMBER_STATUSES = {"pendiente": "En revisión", "aceptada": "Aceptado", "rechazada": "Rechazado"}          # solicitudes
MAX_JOIN_ACCOUNTS = 5


def campaign_accounts(user_id, campaign_id, status=None, platform=None):
    def load():
        q = CampaignAccount.query.filter_by(user_id=user_id, campaign_id=campaign_id)
        if status:
            q = q.filter_by(status=status)
        if platform:
            q = q.filter_by(platform=platform)
        return q.order_by(CampaignAccount.created_at).all()
    if has_request_context() and request.method == "GET":      # al pintar listas se pide lo mismo por cada clip: una vez basta
        return list(_per_request(("camp_accs", user_id, campaign_id, status, platform), load))
    return load()


class EmailLog(db.Model):
    """Cada correo que manda la web (Panel técnico → Salud): para contar el tope de Resend y ver los que fallan."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=True, index=True)
    to = db.Column(db.String(255), default="")
    kind = db.Column(db.String(30), default="", index=True)   # confirmar · recuperar · y las claves de los avisos
    subject = db.Column(db.String(200), default="")
    status = db.Column(db.String(12), default="enviando", index=True)   # enviando · ok · error · tope
    error = db.Column(db.String(300), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class StatHour(db.Model):
    """Cifras del servidor por hora para Panel técnico → Salud (cada proceso las junta en memoria y las suma aquí cada minuto)."""
    hour = db.Column(db.DateTime, primary_key=True)
    requests = db.Column(db.Integer, default=0)        # páginas servidas (sin archivos ni consultas automáticas)
    ms_total = db.Column(db.Float, default=0)          # suma de lo que tardó el servidor en prepararlas
    slow = db.Column(db.Integer, default=0)            # las que tardaron más de SLOW_MS
    errors = db.Column(db.Integer, default=0)          # fallos de la web (500)
    blocked = db.Column(db.Integer, default=0)         # frenadas por demasiados intentos
    csrf = db.Column(db.Integer, default=0)            # formularios caducados o falsos
    bots = db.Column(db.Integer, default=0)            # robots buscando fallos (wp-admin, .env…)


class TechNote(db.Model):
    """Notas de Mustapha en Panel técnico → Notas (solo las ve quien ve el Panel técnico)."""
    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.Text, nullable=False)
    done = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class ErrorLog(db.Model):
    """Fallos con código (p. ej. «K7M2QX»): el usuario ve el código y Mustapha lo busca en Panel técnico → Errores."""
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(8), index=True, nullable=False)
    kind = db.Column(db.String(20), default="servidor", index=True)   # servidor · aviso · pagina · navegador · tarea · google
    what = db.Column(db.String(200), default="")
    explain = db.Column(db.Text, default="")                          # qué pasó, en palabras normales
    times = db.Column(db.Integer, default=1)                          # veces que se ha repetido (mismo fallo, misma página)
    last_at = db.Column(db.DateTime, nullable=True, index=True)
    path = db.Column(db.String(300), default="")
    user_id = db.Column(db.Integer, nullable=True)
    detail = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class LandingVisit(db.Model):
    """Una visita a la landing (clipprofit.es), para «Tráfico de la landing» (12 dic, Mustapha). Sin cookies ni IP:
    `visitor` es un resumen de IP + navegador con una clave que cambia cada día, así que no sirve para seguir a nadie."""
    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(32), unique=True, index=True)     # lo inventa la página al cargar (no se guarda en el dispositivo)
    visitor = db.Column(db.String(16), index=True)
    started_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    last_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    seconds = db.Column(db.Integer, default=0)       # tiempo con la página delante
    scroll = db.Column(db.Integer, default=0)        # hasta dónde bajó, en %
    source = db.Column(db.String(60), default="Directo", index=True)
    link_id = db.Column(db.Integer, nullable=True, index=True)
    device = db.Column(db.String(10), default="")
    country = db.Column(db.String(40), default="")
    browser = db.Column(db.String(20), default="")
    page = db.Column(db.String(120), default="/")
    clicks = db.Column(db.Integer, default=0)
    booking_opened = db.Column(db.Boolean, default=False)
    booked = db.Column(db.Boolean, default=False)
    auto_code = db.Column(db.String(12), default="")               # vino del enlace de una respuesta automática (AutoEvent.code)


class LandingEvent(db.Model):
    """Lo que pasa dentro de una visita: botón pulsado (clic), plan, sección vista; y los clics de un enlace (enlace)."""
    id = db.Column(db.Integer, primary_key=True)
    visit_id = db.Column(db.Integer, nullable=True, index=True)
    kind = db.Column(db.String(12), index=True)
    key = db.Column(db.String(80), default="")
    at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class AccountClick(db.Model):
    """Clic en el enlace neutro de una cuenta de un cliente (20 dic, Mustapha: «trackear los clics de cada cuenta»)."""
    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.Integer, index=True)
    campaign_id = db.Column(db.Integer, index=True)
    visitor = db.Column(db.String(16), default="")      # huella del día (IP + navegador, cifrada): para contar personas
    at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class WebVisit(db.Model):
    """Alguien que llegó desde las redes a la web de un cliente con nuestro código (web_cliente.py): de qué vídeo y si contactó.
    Sin cookies ni IP: `visitor` cambia cada día y es distinto en cada web."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, nullable=False, index=True)
    token = db.Column(db.String(20), index=True)                  # lo inventa la página al cargar
    visitor = db.Column(db.String(16), index=True)
    at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    how = db.Column(db.String(10), default="red")                 # mensaje · enlace (los dos dicen el vídeo) · bio (la cuenta) · red (nada más)
    platform = db.Column(db.String(20), default="")
    handle = db.Column(db.String(100), default="")
    media = db.Column(db.String(120), default="")
    url = db.Column(db.String(500), default="")
    post_id = db.Column(db.Integer, nullable=True)
    goal = db.Column(db.String(12), default="")                   # reserva · formulario · whatsapp · llamada · correo
    goal_at = db.Column(db.DateTime, nullable=True)


class LandingLink(db.Model):
    """Enlace con contador (app.clipprofit.es/l/<slug> → clipprofit.es): uno por sitio donde se comparte."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60))
    slug = db.Column(db.String(40), unique=True, index=True)
    network = db.Column(db.String(20), default="")    # red donde se pone (para sumarlo en «Por red»)
    section = db.Column(db.String(40), default="")    # sección del panel («Historias», «Vídeos de YouTube»…); vacío = sin sección
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class AdCampaign(db.Model):
    """Campaña de anuncios (18 dic, panel nuevo de Felipe): lo gastado se apunta a mano y las visitas y reservas salen
    de su enlace corto (LandingLink)."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    network = db.Column(db.String(20), default="Meta")
    link_id = db.Column(db.Integer, nullable=True, index=True)
    spend = db.Column(db.Float, default=0.0)          # euros gastados (a mano); desde el 19 dic, solo si no hay días (AdDay)
    impressions = db.Column(db.Integer, default=0)
    clicks = db.Column(db.Integer, default=0)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    budget_month = db.Column(db.Float, default=0.0)   # presupuesto al mes (0 = sin presupuesto)
    external_id = db.Column(db.String(40), default="", index=True)   # número de la campaña en Meta Ads (al conectar)
    external_name = db.Column(db.String(200), default="")            # nombre en la plataforma (para emparejar archivos)


class AdDay(db.Model):
    """Lo de un día de una campaña de anuncios (19 dic, «llevarlo al siguiente nivel»): gasto, impresiones y clics,
    apuntados a mano, importados de un archivo de Meta/TikTok Ads o leídos de la API de Meta Ads."""
    id = db.Column(db.Integer, primary_key=True)
    ad_id = db.Column(db.Integer, nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, index=True)
    spend = db.Column(db.Float, default=0.0)
    impressions = db.Column(db.Integer, default=0)
    clicks = db.Column(db.Integer, default=0)
    source = db.Column(db.String(10), default="mano")  # mano · archivo · meta
    __table_args__ = (db.UniqueConstraint("ad_id", "day", name="uq_adday"),)


class CampaignLead(db.Model):
    """Solicitudes de creadores que quieren lanzar una campaña (desde la portada)."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), nullable=False)
    brand = db.Column(db.String(200), nullable=False)          # nombre del creador o canal
    category = db.Column(db.String(20), default="streamer")
    budget = db.Column(db.String(40), default="")
    link = db.Column(db.String(500), default="")
    message = db.Column(db.Text, default="")
    status = db.Column(db.String(20), default="nueva")         # nueva / contactada / convertida / descartada
    phone = db.Column(db.String(30), default="")               # WhatsApp (reservas de llamada desde la landing)
    meet_at = db.Column(db.DateTime, nullable=True, index=True)  # hora de la llamada reservada (UTC)
    plan = db.Column(db.String(80), default="", index=True)    # plan de la landing desde el que reservó
    button = db.Column(db.String(80), default="", index=True)  # botón de la landing que pulsó
    tz = db.Column(db.String(64), default="")                  # zona horaria del navegador del creador (p. ej. America/Mexico_City)
    ip = db.Column(db.String(64), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    visit_id = db.Column(db.Integer, nullable=True, index=True)  # la visita de la landing que acabó en esta reserva (anuncios)
    status_at = db.Column(db.DateTime, nullable=True)            # cuándo se cambió el estado en el panel
    ghl_contact_id = db.Column(db.String(64), default="", index=True)   # su ficha en GoHighLevel
    ghl_appt_id = db.Column(db.String(64), default="", index=True)      # su cita en GoHighLevel
    ghl_appt = db.Column(db.String(20), default="")              # último estado de la cita que se sabe de allí
    ghl_state = db.Column(db.String(20), default="")             # envío del estado: "" / pendiente / ok / sin_ficha / error
    ghl_note = db.Column(db.String(200), default="")             # por qué no se pudo enviar


class Notice(db.Model):
    """Aviso de la campanita de un clipper."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    kind = db.Column(db.String(30), default="")
    title = db.Column(db.String(120), default="")
    body = db.Column(db.String(400), default="")
    url = db.Column(db.String(300), default="")
    campaign_id = db.Column(db.Integer, nullable=True)    # para enseñar la portada de la campaña (sin clave ajena: se borra aparte)
    read = db.Column(db.Boolean, default=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    my_demo = db.Column(db.Boolean, default=False)          # demo personal del admin (se quita aparte)


class ChannelSection(db.Model):
    """Grupo de canales dentro de una campaña (p. ej. «Empieza aquí»)."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    title = db.Column(db.String(80), nullable=False)
    position = db.Column(db.Integer, default=0)
    deleted_at = db.Column(db.DateTime, nullable=True)      # borrada (se puede deshacer o restaurar)
    channels = db.relationship("Channel", backref="section", lazy=True, order_by="Channel.position",
                               cascade="all, delete-orphan")

    @property
    def live(self):
        return [c for c in self.channels if not c.deleted_at]


class Channel(db.Model):
    """Canal de una campaña. kind: posts (publicaciones) · rules (normas de la campaña) · resources (materiales)
    · winners (los clips con más vistas, automático)."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    section_id = db.Column(db.Integer, db.ForeignKey("channel_section.id"), nullable=False, index=True)
    name = db.Column(db.String(60), nullable=False)
    emoji = db.Column(db.String(8), default="")
    kind = db.Column(db.String(12), default="posts")
    position = db.Column(db.Integer, default=0)
    deleted_at = db.Column(db.DateTime, nullable=True)      # borrado (se puede deshacer o restaurar)
    posts = db.relationship("Post", backref="channel", lazy=True, order_by="Post.created_at.desc()",
                            cascade="all, delete-orphan")


class ApiToken(db.Model):
    """Cuenta de TikTok / Instagram / YouTube conectada con la API oficial. Los tokens se guardan cifrados."""
    __table_args__ = (db.UniqueConstraint("platform", "ext_id", name="uq_api_token"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    platform = db.Column(db.String(20), nullable=False)
    ext_id = db.Column(db.String(120), nullable=False)        # id de la cuenta en la red
    handle = db.Column(db.String(100), default="", index=True)
    avatar_url = db.Column(db.String(1000), default="")
    access_enc = db.Column(db.Text, default="")
    refresh_enc = db.Column(db.Text, default="")
    expires_at = db.Column(db.DateTime, nullable=True)
    status = db.Column(db.String(20), default="ok")           # ok · caducado
    error = db.Column(db.String(300), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_read_at = db.Column(db.DateTime, nullable=True)
    audience_at = db.Column(db.DateTime, nullable=True)
    scopes = db.Column(db.Text, default="")                   # permisos que dio al conectar (para saber si deja contestar)
    user = db.relationship("User")

    @property
    def scope_set(self):
        return {x for x in re.split(r"[ ,]+", self.scopes or "") if x}


# ---------- agentes que contestan solos (28 dic, Felipe: «un ManyChat propio»; Mustapha: «un agente que trabaje solo»). Van en social_auto.py y social_agent.py ----------
def _json_list(name):
    """Una lista guardada en JSON dentro de una columna de texto, para leerla y escribirla como lista."""
    def get(self):
        try:
            v = json.loads(getattr(self, name) or "[]")
        except ValueError:
            return []
        return v if isinstance(v, list) else []
    return property(get, lambda self, v: setattr(self, name, json.dumps(v, ensure_ascii=False)))


def _json_dict(name):
    """Como _json_list, para un diccionario."""
    def get(self):
        try:
            v = json.loads(getattr(self, name) or "{}")
        except ValueError:
            return {}
        return v if isinstance(v, dict) else {}
    return property(get, lambda self, v: setattr(self, name, json.dumps(v, ensure_ascii=False)))


class AutoAgent(db.Model):
    """El agente de un cliente: contesta solo comentarios y privados en todas sus cuentas. Cada cliente tiene el suyo, se crea solo y nace
    apagado. Se cambia hablando con él."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, unique=True)
    web = db.Column(db.String(500), default="")                  # su web, si se la han dicho
    knows_js = db.Column(db.Text, default="")                    # lo que sabe: [{t: texto, by: web · equipo}]
    asks_js = db.Column(db.Text, default="")                     # lo que no encontró al leer su web
    orders_js = db.Column(db.Text, default="")                   # lo que le ha mandado el equipo
    links_js = db.Column(db.Text, default="")                    # enlaces que puede mandar: [{n: para qué, u: dirección}]
    tone = db.Column(db.String(400), default="")                 # cómo habla
    off = db.Column(db.Text, default="")                         # cuentas en las que no contesta (números de CampaignAccount)
    comments = db.Column(db.Boolean, default=True)               # contesta comentarios
    dms = db.Column(db.Boolean, default=True)                    # escribe por privado
    robot = db.Column(db.Boolean, default=True)                  # pone 🤖 al final de los comentarios
    ai_model = db.Column(db.String(10), default="")              # con qué Claude funciona (social_ia.MODELS); vacío = el de Ajustes
    gap_from = db.Column(db.Integer, default=2)                  # entre dos respuestas públicas de la misma cuenta pasa un rato al azar:
    gap_to = db.Column(db.Integer, default=8)                    # de gap_from a gap_to minutos
    day_limit = db.Column(db.Integer, default=150)               # respuestas públicas al día en cada cuenta
    hour_from = db.Column(db.Integer, default=9)
    hour_to = db.Column(db.Integer, default=23)
    exam_js = db.Column(db.Text, default="")                     # ya no se usa (el examen se quitó el 29 dic): forget_people lo vacía
    busy = db.Column(db.String(10), default="")                  # aprender: está leyendo su web ahora
    busy_at = db.Column(db.DateTime, nullable=True)
    learned_at = db.Column(db.DateTime, nullable=True)           # cuándo la leyó, si se lo pidieron
    on = db.Column(db.Boolean, default=False, index=True)
    on_at = db.Column(db.DateTime, nullable=True)                # solo contesta lo escrito después de encenderlo
    stop_until = db.Column(db.DateTime, nullable=True)           # «para hasta el lunes»
    note = db.Column(db.String(300), default="")                 # el último problema, en claro
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    campaign = db.relationship("Campaign")
    knows, asks, orders = _json_list("knows_js"), _json_list("asks_js"), _json_list("orders_js")
    links = _json_list("links_js")


# ---------- programador de publicaciones (28 dic, Felipe: «un Metricool propio»). Va en social_posts.py y social_publish.py ----------
class SocialFile(db.Model):
    """Un vídeo o una foto para publicar. Se guarda en Bunny Storage (carpeta «publicar/») hasta que sale en todas sus redes."""
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(60), unique=True, nullable=False)  # su nombre en Bunny; el de una foto es también su dirección para Instagram
    kind = db.Column(db.String(8), default="video")              # video · foto
    name = db.Column(db.String(200), default="")
    size = db.Column(db.BigInteger, default=0)
    seconds = db.Column(db.Float, default=0.0)
    width = db.Column(db.Integer, default=0)
    height = db.Column(db.Integer, default=0)
    mini = db.deferred(db.Column(db.LargeBinary, nullable=True)) # una copia pequeña, para el calendario
    created_by = db.Column(db.Integer, nullable=True)
    clip = db.Column(db.Boolean, default=False)                  # lo subió un clipper en «Programar»: solo lo ve y lo usa quien lo subió
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    gone_at = db.Column(db.DateTime, nullable=True)              # ya borrado de Bunny


class SocialPost(db.Model):
    """Una publicación para una o varias cuentas de un cliente."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    kind = db.Column(db.String(10), default="video")             # video · foto · carrusel · historia · texto
    files_js = db.Column(db.Text, default="")                    # números de SocialFile, en orden
    title = db.Column(db.String(100), default="")                # solo lo usa YouTube
    caption = db.Column(db.Text, default="")
    texts_js = db.Column(db.Text, default="")                    # el texto de una red, si es distinto: {red: texto}
    link = db.Column(db.String(500), default="")                 # solo en las de texto de Facebook
    first_comment = db.Column(db.Text, default="")
    opts_js = db.Column(db.Text, default="")                     # opciones de cada red (social_posts.OPTS)
    cover = db.deferred(db.Column(db.LargeBinary, nullable=True))
    cover_ok = db.Column(db.Boolean, default=False)
    cover_ms = db.Column(db.Integer, default=0)
    token = db.Column(db.String(32), unique=True, index=True)    # dirección de la portada y de la página para el cliente
    publish_at = db.Column(db.DateTime, nullable=True, index=True)
    status = db.Column(db.String(12), default="borrador", index=True)   # borrador · programada · publicando · publicada · parcial · error
    ask = db.Column(db.String(10), default="")                   # visto bueno del cliente: "" · pedido · ok · cambios
    ask_note = db.Column(db.String(1000), default="")            # lo que ha pedido cambiar
    serie = db.Column(db.String(16), default="", index=True)     # las que se crearon juntas al repetir
    labels_js = db.Column(db.Text, default="")                   # números de SocialLabel
    board = db.Column(db.String(10), default="")                 # un borrador, en qué columna de «Ideas» está: "" (idea) · haciendo · lista
    created_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    campaign = db.relationship("Campaign")
    targets = db.relationship("SocialTarget", backref="post", cascade="all, delete-orphan", order_by="SocialTarget.id")
    files, texts, opts = _json_list("files_js"), _json_dict("texts_js"), _json_dict("opts_js")
    labels = _json_list("labels_js")


class SocialTarget(db.Model):
    """Una cuenta donde sale una publicación, con lo que ha pasado en esa red."""
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("social_post.id"), nullable=False, index=True)
    platform = db.Column(db.String(20), nullable=False)
    handle = db.Column(db.String(100), nullable=False)
    status = db.Column(db.String(12), default="pendiente", index=True)  # pendiente · publicando · publicada · en_app · error
    state = db.Column(db.Text, default="{}")                     # por qué paso va (para seguir si se corta)
    next_at = db.Column(db.DateTime, nullable=True, index=True)
    started_at = db.Column(db.DateTime, nullable=True)
    tries = db.Column(db.Integer, default=0)
    ext_id = db.Column(db.String(120), default="", index=True)
    url = db.Column(db.String(500), default="")
    error = db.Column(db.String(400), default="")
    done_at = db.Column(db.DateTime, nullable=True)
    comment_state = db.Column(db.String(10), default="")         # "" · pendiente · hecho · error
    comment_id = db.Column(db.String(120), default="")
    pinned = db.Column(db.Boolean, default=False)                # alguien ha marcado que ya lo fijó a mano
    choice_js = db.Column(db.Text, default="")                   # TikTok: lo que eligió el dueño de la cuenta al dar el visto bueno (quién lo ve, si se puede comentar…)
    choice = _json_dict("choice_js")


class ClipperPost(db.Model):
    """Un vídeo que un clipper deja programado en una cuenta suya («Programar», clipper_posts.py). Solo lo ve quien lo creó. Tiene los mismos nombres que
    SocialPost y SocialTarget a la vez, para que salga con el mismo motor (social_posts.run_target)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    token_id = db.Column(db.Integer, nullable=True, index=True)  # la cuenta conectada (ApiToken); vacío si la desconectó
    platform = db.Column(db.String(20), nullable=False)
    handle = db.Column(db.String(100), nullable=False)
    file_id = db.Column(db.Integer, nullable=False)              # SocialFile
    title = db.Column(db.String(100), default="")                # YouTube
    caption = db.Column(db.Text, default="")
    opts_js = db.Column(db.Text, default="")                     # YouTube: quién lo ve, si es para niños…; en las dos, si está hecho con IA
    choice_js = db.Column(db.Text, default="")                   # TikTok: lo que elige su dueño (quién lo ve, comentarios, si promociona algo)
    tz = db.Column(db.String(60), default="")                    # su zona horaria: las horas se le enseñan en la suya
    publish_at = db.Column(db.DateTime, nullable=False, index=True)
    status = db.Column(db.String(12), default="pendiente", index=True)  # pendiente · publicando · publicada · error
    state = db.Column(db.Text, default="{}")
    next_at = db.Column(db.DateTime, nullable=True, index=True)
    started_at = db.Column(db.DateTime, nullable=True)
    tries = db.Column(db.Integer, default=0)
    ext_id = db.Column(db.String(120), default="")
    url = db.Column(db.String(500), default="")
    error = db.Column(db.String(400), default="")
    done_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    opts, choice = _json_dict("opts_js"), _json_dict("choice_js")
    kind, ask, link, token, cover, cover_ok, cover_ms, texts = "video", "ok", "", "", None, False, 0, {}
    files, post, targets, post_id = (property(lambda self: [self.file_id]), property(lambda self: self), property(lambda self: [self]), property(lambda self: self.id))


class SocialText(db.Model):
    """Un texto guardado de un cliente (hashtags, una despedida…) para ponerlo en sus publicaciones."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    name = db.Column(db.String(60), default="")
    text = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class SocialLabel(db.Model):
    """Una etiqueta de color para ordenar las publicaciones. Sirve para todos los clientes."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(40), nullable=False)
    color = db.Column(db.Integer, default=1)                     # del 1 al 8 (planificar.css)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class SocialNote(db.Model):
    """Una nota del equipo: en un día del calendario o en una publicación. El cliente no las ve."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=True, index=True)   # vacío: para todos los clientes
    post_id = db.Column(db.Integer, nullable=True, index=True)
    day = db.Column(db.Date, nullable=True, index=True)
    text = db.Column(db.String(1000), default="")
    user_id = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class SocialShare(db.Model):
    """El enlace con el que un cliente ve su calendario sin entrar en la web."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, unique=True)
    token = db.Column(db.String(32), unique=True, index=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ConnectLink(db.Model):
    """El enlace con el que un cliente conecta él mismo sus cuentas, sin entrar en la web (social_client.py)."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, unique=True)
    token = db.Column(db.String(32), unique=True, index=True, nullable=False)
    user_id = db.Column(db.Integer, nullable=True)               # quién del equipo lo creó: a su nombre quedan las conexiones
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ClaudeLink(db.Model):
    """Un Claude conectado al panel por una persona (claude_mcp.py). De los permisos solo se guarda la huella."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    client = db.Column(db.String(10), default="claude")          # claude (web, escritorio y móvil) · code (Claude Code)
    can = db.Column(db.String(10), default="mirar")              # mirar · preparar · programar
    client_id = db.Column(db.String(200), default="")
    redirect = db.Column(db.String(200), default="")
    code = db.Column(db.String(64), nullable=True, index=True)   # el código de un solo uso, hasta que se cambia por el permiso
    code_until = db.Column(db.DateTime, nullable=True)
    challenge = db.Column(db.String(64), default="")
    access = db.Column(db.String(64), nullable=True, index=True) # vale una hora
    access_until = db.Column(db.DateTime, nullable=True)
    refresh = db.Column(db.String(64), nullable=True, index=True)        # para renovarlo: 90 días sin usarse y caduca
    refresh_until = db.Column(db.DateTime, nullable=True)
    old_access = db.Column(db.String(64), nullable=True, index=True)     # los de antes de renovar: valen unos minutos más
    old_refresh = db.Column(db.String(64), nullable=True, index=True)
    turned_at = db.Column(db.DateTime, nullable=True)
    uses = db.Column(db.Integer, default=0)
    last_at = db.Column(db.DateTime, nullable=True)
    campaign_id = db.Column(db.Integer, nullable=True, index=True)       # el Claude de un cliente (claude_cliente.py): solo ve ese cliente
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User")


class ClaudeCode(db.Model):
    """El código con el que un cliente conecta su Claude (claude_cliente.py). Vale una vez; solo se guarda la huella."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, nullable=False, index=True)
    digest = db.Column(db.String(64), unique=True, nullable=False)
    until = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class MovilPhone(db.Model):
    """Un Android que alguien del equipo tiene enchufado y ha compartido (movil_equipo.py). Del número de serie solo se guarda la huella."""
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(64), unique=True, nullable=False)
    name = db.Column(db.String(80), default="")
    android = db.Column(db.String(10), default="")
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)     # quien lo tiene enchufado
    shared = db.Column(db.Boolean, default=False)                # lo decide quien lo enchufa, y lo puede quitar cuando quiera
    tab = db.Column(db.String(32), default="")                   # la pestaña que lo lleva ahora
    battery = db.Column(db.Integer, nullable=True)
    seen_at = db.Column(db.DateTime, nullable=True)              # último latido de esa pestaña: si se calla, está desconectado
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User")


class MovilTask(db.Model):
    """Un encargo a un móvil del equipo: quién lo pidió, los pasos y la respuesta. Las fotos de la pantalla solo están mientras viajan."""
    id = db.Column(db.Integer, primary_key=True)
    phone_id = db.Column(db.Integer, nullable=False, index=True)
    phone = db.Column(db.String(80), default="")                 # cómo se llamaba
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    link_id = db.Column(db.Integer, nullable=True)               # el Claude que lo hace; vacío: escrito en la propia web
    text = db.Column(db.Text, default="")
    steps = db.Column(db.Text, default="")                       # uno por línea
    answer = db.Column(db.Text, default="")
    note = db.Column(db.String(200), default="")                 # por qué se paró, si se paró
    state = db.Column(db.String(10), default="abierto", index=True)       # abierto · hecho · parado
    at = db.Column(db.DateTime, default=datetime.utcnow, index=True)      # último cambio
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    ended_at = db.Column(db.DateTime, nullable=True)
    order_n = db.Column(db.Integer, default=0)                   # la mano en marcha, de una en una: «» · nueva · cogida · hecha
    order_state = db.Column(db.String(8), default="")
    order_what = db.Column(db.Text, default="")
    out = db.Column(db.Text, default="")
    out_photo = db.deferred(db.Column(db.Text, nullable=True))
    ask_n = db.Column(db.Integer, default=0)                     # el permiso que espera un sí, y quién ha contestado
    ask = db.Column(db.Text, default="")
    ask_photo = db.deferred(db.Column(db.Text, nullable=True))
    ask_say = db.Column(db.String(4), default="")
    ask_by = db.Column(db.Integer, nullable=True)
    user = db.relationship("User")


class MovilCopy(db.Model):
    """La copia privada de lo que el técnico habla con la IA en un móvil sin compartir (movil_web.py). Llega ya cerrada de su navegador: la web no la puede leer."""
    __table_args__ = (db.UniqueConstraint("user_id", "chat", "n"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    chat = db.Column(db.String(32), nullable=False)              # una vez que se enchufó el móvil
    n = db.Column(db.Integer, nullable=False)                    # el encargo, dentro de ese chat
    data = db.Column(db.Text, default="")                        # «versión|sobre»: el sobre solo lo abre su contraseña, que aquí no está
    at = db.Column(db.DateTime, default=datetime.utcnow)         # último cambio
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class MovilLock(db.Model):
    """La cerradura de «Mis chats». Solo puede haber una (id = 1): desde que se crea, «Mis chats» no existe para ninguna otra cuenta."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    pub = db.Column(db.Text, nullable=False)                     # con esta se cierra; no sirve para abrir
    sal = db.Column(db.String(32), nullable=False)
    caja = db.Column(db.Text, nullable=False)                    # la llave que abre, cerrada con su contraseña
    prueba = db.Column(db.String(64), nullable=False)            # para saber si acierta la contraseña sin conocerla
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class MovilShot(db.Model):
    """Los pantallazos que la IA va mirando en un chat de «Mis chats» (30 dic, Mustapha). También en su sobre: la web no los puede ver."""
    __table_args__ = (db.UniqueConstraint("user_id", "chat", "n", "i"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    chat = db.Column(db.String(32), nullable=False)
    n = db.Column(db.Integer, nullable=False)                    # el encargo
    i = db.Column(db.Integer, nullable=False)                    # el orden dentro del encargo
    size = db.Column(db.Integer, default=0)
    data = db.deferred(db.Column(db.LargeBinary, nullable=True))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class AgentMsg(db.Model):
    """La conversación del equipo con el agente de un cliente."""
    id = db.Column(db.Integer, primary_key=True)
    agent_id = db.Column(db.Integer, index=True, nullable=False)
    mine = db.Column(db.Boolean, default=False)                  # lo escribe el equipo
    text = db.Column(db.Text, default="")
    done = db.Column(db.Text, default="")                        # lo que cambió con ese mensaje, una cosa por línea
    before = db.Column(db.Text, default="")                      # cómo estaba antes, para «Deshacer»
    user_id = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class AutoEvent(db.Model):
    """Una persona que comentó o escribió, lo que se le contestó y lo que hizo después (clic y reserva)."""
    __table_args__ = (db.UniqueConstraint("platform", "ext_id", name="uq_auto_event"),)
    id = db.Column(db.Integer, primary_key=True)
    agent_id = db.Column(db.Integer, index=True)                 # vacío: lo contestó el equipo a mano
    campaign_id = db.Column(db.Integer, index=True)
    platform = db.Column(db.String(20), nullable=False)
    handle = db.Column(db.String(100), default="", index=True)
    kind = db.Column(db.String(10), default="comentario")
    ext_id = db.Column(db.String(190), nullable=False)           # número del comentario o del mensaje
    media = db.Column(db.String(120), default="", index=True)
    url = db.Column(db.String(500), default="")
    person = db.Column(db.String(120), default="", index=True)   # número de la persona en esa red
    who = db.Column(db.String(120), default="")
    text = db.Column(db.String(300), default="")
    # estados: "" · pensar (la escribe la IA) · espera (su turno) · mandando · hecho · saltado · error
    reply_state = db.Column(db.String(10), default="", index=True)
    reply_text = db.Column(db.String(300), default="")
    reply_at = db.Column(db.DateTime, nullable=True, index=True)
    dm_state = db.Column(db.String(10), default="", index=True)
    dm_text = db.Column(db.Text, default="")                     # lo que se le mandó (o lo que propone la IA)
    dm_at = db.Column(db.DateTime, nullable=True, index=True)
    hot = db.Column(db.Boolean, default=False)                   # le interesa lo que ofrece el cliente
    team_at = db.Column(db.DateTime, nullable=True, index=True)  # el agente se lo ha pasado al equipo
    team_done = db.Column(db.DateTime, nullable=True)            # el equipo ya lo ha atendido
    team_text = db.Column(db.Text, default="")                   # lo que le contestó el equipo desde el panel
    note = db.Column(db.String(300), default="")
    code = db.Column(db.String(12), unique=True, index=True)     # su enlace: /r/<código>
    clicks = db.Column(db.Integer, default=0)
    click_at = db.Column(db.DateTime, nullable=True)
    booked_at = db.Column(db.DateTime, nullable=True, index=True)
    lead_id = db.Column(db.Integer, nullable=True, index=True)   # la reserva del panel, si se hizo aquí
    said_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class SocialTalk(db.Model):
    """La bandeja «Mensajes»: un comentario con sus respuestas, o la conversación privada con una persona, en la cuenta de un cliente."""
    __table_args__ = (db.UniqueConstraint("platform", "handle", "kind", "key", name="uq_social_talk"),)
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, index=True)
    platform = db.Column(db.String(20), nullable=False)
    handle = db.Column(db.String(100), nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False)              # comentario · privado
    key = db.Column(db.String(190), nullable=False, index=True)  # número del comentario, o de la persona si es un privado
    person = db.Column(db.String(120), default="")
    who = db.Column(db.String(120), default="")
    media = db.Column(db.String(120), default="")
    url = db.Column(db.String(500), default="")
    caption = db.Column(db.String(300), default="")              # el texto del vídeo donde ha comentado
    msgs_js = db.Column(db.Text, default="")                     # [{i: número, t: texto, a: hora, m: ¿nuestro?, w: quién, l: mandado desde aquí}]
    said_at = db.Column(db.DateTime, nullable=True, index=True)  # lo último que ha escrito la persona
    waiting = db.Column(db.Boolean, default=False, index=True)   # espera respuesta
    done_at = db.Column(db.DateTime, nullable=True)              # «Ya está»: no cuenta como pendiente hasta que escriba otra vez
    busy_at = db.Column(db.DateTime, nullable=True)              # se le está mandando algo ahora mismo
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    msgs = _json_list("msgs_js")


class SocialFace(db.Model):
    """La foto de perfil de quien escribe en la cuenta de un cliente, para «Mensajes». Se borra con sus mensajes (social_faces.py)."""
    __table_args__ = (db.UniqueConstraint("platform", "handle", "person", name="uq_social_face"),)
    id = db.Column(db.Integer, primary_key=True)
    platform = db.Column(db.String(20), nullable=False)
    handle = db.Column(db.String(100), nullable=False)
    person = db.Column(db.String(120), nullable=False, index=True)
    data = db.deferred(db.Column(db.LargeBinary, nullable=True))
    ok = db.Column(db.Boolean, default=False)                    # hay foto
    next_at = db.Column(db.DateTime, nullable=False)             # cuándo se vuelve a mirar


class LandingTile(db.Model):
    """Imágenes de las columnas de la portada pública: portadas de vídeos que elige el admin pegando sus enlaces."""
    id = db.Column(db.Integer, primary_key=True)
    url = db.Column(db.String(500), nullable=False)
    views = db.Column(db.BigInteger, nullable=True)
    thumb_data = db.deferred(db.Column(db.LargeBinary, nullable=True))
    status = db.Column(db.String(12), default="cargando")      # cargando · ok · error
    error = db.Column(db.String(200), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class AudienceStat(db.Model):
    """Audiencia (país, edad y sexo, en %) de una cuenta o de un clip, según lo que deja cada red."""
    id = db.Column(db.Integer, primary_key=True)
    platform = db.Column(db.String(20), nullable=False)
    handle = db.Column(db.String(100), default="", index=True)
    submission_id = db.Column(db.Integer, db.ForeignKey("submission.id"), nullable=True, index=True)
    data = db.Column(db.Text, default="{}")                   # {"country": {...}, "age": {...}, "gender": {...}}
    taken_at = db.Column(db.DateTime, default=datetime.utcnow)
    demo = db.Column(db.Boolean, default=False)


class Invite(db.Model):
    """Enlace de invitación a una campaña: entra directo, aceptado. Sirve una sola vez."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    token = db.Column(db.String(40), unique=True, nullable=False)
    note = db.Column(db.String(120), default="")             # para quién es (lo ve solo el equipo)
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    used_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    used_at = db.Column(db.DateTime, nullable=True)
    campaign = db.relationship("Campaign")
    user = db.relationship("User", foreign_keys=[used_by])


class Call(db.Model):
    """Llamada de una campaña (directo con el equipo). La hora se guarda en UTC y se enseña en España y en la hora de cada uno."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    title = db.Column(db.String(120), nullable=False)
    notes = db.Column(db.String(600), default="")
    starts_at = db.Column(db.DateTime, nullable=False, index=True)
    minutes = db.Column(db.Integer, default=60)
    link = db.Column(db.String(500), default="")             # Zoom / Meet / Discord…
    recording_url = db.Column(db.String(500), default="")    # grabación, cuando la haya
    reminded = db.Column(db.Boolean, default=False)          # ya se avisó 30 min antes
    author_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    demo = db.Column(db.Boolean, default=False)
    campaign = db.relationship("Campaign")

    @property
    def ends_at(self):
        return self.starts_at + timedelta(minutes=self.minutes or 60)


class Post(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    channel_id = db.Column(db.Integer, db.ForeignKey("channel.id"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    body = db.Column(db.Text, default="")
    image_data = db.deferred(db.Column(db.LargeBinary, nullable=True))
    image_mime = db.Column(db.String(30), default="")
    pinned = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    edited_at = db.Column(db.DateTime, nullable=True)
    demo = db.Column(db.Boolean, default=False)              # de los datos de demostración (se quita con ellos)
    author = db.relationship("User")
    likes = db.relationship("PostLike", backref="post", lazy=True, cascade="all, delete-orphan")
    comments = db.relationship("PostComment", backref="post", lazy=True, order_by="PostComment.created_at",
                               cascade="all, delete-orphan")


class PostLike(db.Model):
    __table_args__ = (db.UniqueConstraint("post_id", "user_id", name="uq_post_like"),)
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("post.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)


class PostComment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("post.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    body = db.Column(db.String(1000), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User")


class CampaignMod(db.Model):
    """Moderador de una campaña: publica en sus canales, modera comentarios, revisa clips y acepta solicitudes.
    No toca dinero ni ajustes, y no revisa sus propios clips."""
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey("campaign.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    perms = db.Column(db.String(300), default="")             # permisos separados por comas ("" = los de siempre: MOD_DEFAULT)
    user = db.relationship("User")
    campaign = db.relationship("Campaign")
    __table_args__ = (db.UniqueConstraint("campaign_id", "user_id"),)

    @property
    def perm_set(self):
        return set(MOD_DEFAULT) if not self.perms else {p_ for p_ in self.perms.split(",") if p_ in MOD_PERMS}


def is_mod(user, cid):
    if not getattr(user, "is_authenticated", False) or not cid:
        return False
    return bool(CampaignMod.query.filter_by(campaign_id=cid, user_id=user.id).first())


def campaign_mod_ids(cid):
    return {m.user_id for m in CampaignMod.query.filter_by(campaign_id=cid)}


def mod_campaigns(user):
    if not getattr(user, "is_authenticated", False) or getattr(user, "is_admin", False):
        return []
    return [m.campaign for m in CampaignMod.query.filter_by(user_id=user.id).all() if m.campaign]


# Todo lo que se puede hacer en una campaña. Los 6 primeros vienen marcados al añadir un mod; el resto, desmarcados.
MOD_PERMS = {"revisar": "Revisar clips", "verificar": "Pedir otra verificación de vistas", "solicitudes": "Solicitudes y cuentas",
             "canales": "Publicar en canales", "comentarios": "Moderar comentarios", "soporte": "Soporte de la campaña",
             "estadisticas": "Ver estadísticas", "clippers": "Ver clippers y lo que gana cada uno",
             "gestionar_canales": "Gestionar canales y grupo de WhatsApp", "informe": "Informe del creador",
             "csv": "Descargar CSV de clips", "editar": "Editar la campaña (normas, materiales, plazas…)",
             "dinero": "Presupuesto y tarifas",
             "estado": "Pausar, abrir/cerrar plazas y finalizar"}
MOD_DEFAULT = ("revisar", "verificar", "solicitudes", "canales", "comentarios", "soporte")
MOD_RISKY = {"dinero": "toca el dinero de la campaña", "estado": "puede cerrar la campaña"}

# Funciones generales de un mod (24 nov, Mustapha: «todas las que tiene un admin y ahí puede elegir»). Cada casilla abre una
# sección del panel en TODAS las campañas. Clave: (nombre, explicación, pantallas del panel, permisos de campaña que da en
# todas, aviso si es arriesgada). El Panel técnico (y lo que solo se ve desde él: Creadores, Actividad) nunca se puede dar.
STAFF_PERMS = {
    "resumen": ("Resumen", "Las cifras generales del panel", {"admin_home"}, (), ""),
    "revisar": ("Revisar clips y solicitudes", "En todas las campañas, sin añadirlo una a una",
                {"admin_campaigns", "admin_clips", "admin_requests", "admin_campaign", "admin_campaign_review",
                 "admin_campaign_requests", "admin_review", "admin_review_bulk", "admin_campaign_member",
                 "admin_campaign_account", "admin_invites"}, ("revisar", "verificar", "solicitudes", "estadisticas"), ""),
    "campanas": ("Crear y editar campañas", "Crear, editar, pausar y cerrar campañas, canales y soporte de cada campaña",
                 {"admin_campaigns", "admin_campaign", "admin_campaign_form", "admin_campaign_duplicate", "admin_campaign_state",
                  "admin_campaign_close", "admin_campaign_channels", "admin_campaign_content", "admin_campaign_csv",
                  "admin_campaign_clippers", "admin_campaign_support", "admin_invites"}, tuple(MOD_PERMS),
                 "toca presupuestos y tarifas"),
    "retiros": ("Pagos y retiros", "Revisar y pagar las campañas terminadas", {"admin_payouts", "admin_payouts_csv",
                                                                             "admin_campaign_pay"}, (), "mueve dinero"),
    "destacado": ("Campaña destacada", "Elegir qué campaña sale destacada", {"admin_featured"}, (), ""),
    "distribucion": ("Distribución", "Los planes de distribución", {"admin_dists", "admin_dist"}, (), ""),
    "interesados": ("Creadores interesados", "Las reservas de llamada que llegan de la portada",
                    {"admin_leads", "admin_lead_whatsapp", "admin_book_hours", "admin_traffic"}, (), ""),
    "clippers": ("Clippers", "Buscar y ver la ficha de cualquier clipper", {"admin_clippers", "admin_clipper", "admin_find"},
                 ("clippers",), ""),
    "mensajes": ("Mensajes", "Leer y contestar el soporte general", {"admin_inbox", "admin_chat", "admin_chat_poll"}, (), ""),
    "avisos": ("Avisos", "Enviar avisos y elegir los automáticos", {"admin_notify", "admin_auto_notices"}, (), ""),
    "formacion": ("Formación", "Cursos y lecciones",
                  {"admin_courses", "admin_course", "admin_lesson", "admin_lesson_video", "admin_lesson_video_status"}, (), ""),
    "mods": ("Mods de campaña", "Añadir y quitar mods de campaña (las funciones generales solo las das tú)",
             {"admin_mods", "admin_campaign_mods"}, (), "da permisos a otros"),
}


# Equipo del panel nuevo (20 dic, Mustapha: «una sección de equipo para meter cuentas con determinados permisos del panel»).
# Cada persona del equipo entra con su Google y solo ve las secciones marcadas. Ajustes y Equipo son solo del técnico.
TEAM_PERMS = {
    "resumen": ("Resumen", "Las cifras de todos los clientes", {"admin_home"}),
    "clientes": ("Clientes", "Ver y editar los clientes y sus planes", {"admin_dists", "admin_dist", "admin_client_web", "admin_client_claude", "admin_client_connect", "admin_find", "admin_ag_alerts"}),
    "cuentas": ("Cuentas", "Ver y añadir cuentas de los clientes", {"admin_ag_accounts", "admin_find"}),
    "informes": ("Informes", "Los enlaces de informe de cada cliente", {"admin_ag_reports"}),
    "respuestas": ("Mensajes", "Leer y contestar los comentarios y privados de las cuentas de los clientes",
                   {"admin_autos", "admin_inbox_read", "admin_inbox_send", "admin_inbox_done", "admin_inbox_draft", "admin_inbox_try", "admin_inbox_photo", "admin_agent", "admin_agent_talk", "admin_agent_try", "admin_agent_act"}),
    "publicaciones": ("Publicaciones", "Programar y publicar en las cuentas de los clientes",
                      {"admin_posts", "admin_post", "admin_post_act", "admin_posts_many", "admin_post_upload", "admin_post_mini", "admin_post_video", "admin_post_write", "admin_post_texts",
                       "admin_posts_day", "admin_posts_ideas", "admin_posts_note", "admin_posts_label", "admin_posts_bulk",
                       "admin_posts_share", "admin_posts_csv", "admin_post_music", "admin_post_tags"}),
    "reservas": ("Reservas", "Las llamadas reservadas y el horario", {"admin_leads", "admin_lead_whatsapp", "admin_book_hours"}),
    "trafico": ("Tráfico de la landing", "Visitas y conversión de la web", {"admin_traffic"}),
    "anuncios": ("Anuncios", "Las campañas de Meta Ads", {"admin_ag_ads", "admin_ag_ad"}),   # conectar Meta Ads: solo el técnico
    "movil": ("Móviles", "Manejar los móviles compartidos con su propio Claude Code y ver el chat de cada uno", {"admin_movil", "admin_movil_equipo", "admin_movil_foto", "admin_claude"}),
    "claude": ("Claude", "Conectar su Claude al panel: ahí puede lo mismo que aquí", {"admin_claude"}),
}
TEAM_HOME = {"resumen": "admin_home", "clientes": "admin_dists", "cuentas": "admin_ag_accounts", "informes": "admin_ag_reports",
             "reservas": "admin_leads", "trafico": "admin_traffic", "anuncios": "admin_ag_ads", "respuestas": "admin_autos", "publicaciones": "admin_posts", "movil": "admin_movil", "claude": "admin_claude"}


def team_keys(user=None):
    user = user or current_user
    if not getattr(user, "is_authenticated", True) or getattr(user, "is_admin", False):
        return []
    return [k for k in (getattr(user, "team_perms", "") or "").split(",") if k in TEAM_PERMS]


def team_endpoints(user=None):
    keys = team_keys(user)
    return set().union(*(TEAM_PERMS[k][2] for k in keys)) if keys else set()


def staff_keys(user=None):
    """Funciones generales de un mod (vacío para los admins, que ya lo tienen todo según su rol, y para el resto)."""
    user = user or current_user
    if not getattr(user, "is_authenticated", False) or getattr(user, "is_admin", False) or getattr(user, "is_banned", False):
        return set()
    return {k for k in (getattr(user, "staff_perms", "") or "").split(",") if k in STAFF_PERMS}


def staff_endpoints(user=None):
    return set().union(*(STAFF_PERMS[k][2] for k in staff_keys(user))) if staff_keys(user) else set()


def staff_home_url(user=None):
    """Primera pantalla del panel que puede abrir: el Resumen si lo tiene; si no, la primera de sus funciones."""
    user = user or current_user
    if getattr(user, "is_admin", False):
        return url_for("admin_home")
    if team_keys(user):                                         # Equipo: la primera sección que tiene
        return url_for(next((TEAM_HOME[k] for k in team_keys(user) if admin_can(TEAM_HOME[k], user)), "admin_claude"))
    first = {"resumen": "admin_home", "revisar": "admin_clips", "campanas": "admin_campaigns", "retiros": "admin_payouts",
             "destacado": "admin_featured", "distribucion": "admin_dists", "interesados": "admin_leads",
             "clippers": "admin_clippers", "mensajes": "admin_inbox", "avisos": "admin_notify", "formacion": "admin_courses",
             "mods": "admin_mods"}
    keys = staff_keys(user)
    for k in STAFF_PERMS:
        if k in keys:
            return url_for(first[k])
    return url_for("index")
ENDPOINT_PERM = {"admin_campaign_review": "revisar", "admin_review": ("revisar", "verificar"), "admin_review_bulk": "revisar",
                 "admin_campaign_requests": "solicitudes", "admin_invites": "solicitudes", "admin_campaign_member": "solicitudes",
                 "admin_campaign_account": "solicitudes", "admin_campaign_channels": ("canales", "gestionar_canales"),
                 "admin_campaign_support": "soporte", "admin_campaign": ("estadisticas", "informe"),
                 "admin_campaign_clippers": "clippers", "admin_campaign_csv": "csv", "admin_campaign_form": "editar",
                 "admin_campaign_state": ("estado", "dinero"), "admin_campaign_close": "estado"}


def mod_perms(user, cid):
    if not getattr(user, "is_authenticated", False) or not cid:
        return set()
    m = CampaignMod.query.filter_by(campaign_id=cid, user_id=user.id).first()
    general = set().union(*(STAFF_PERMS[k][3] for k in staff_keys(user))) if staff_keys(user) else set()
    return (m.perm_set if m else set()) | set(general)             # lo de esta campaña + lo que le dan sus funciones generales


def mod_can(user, cid, perm):
    if isinstance(perm, (tuple, set, list)):
        return bool(set(perm) & mod_perms(user, cid))
    return perm in mod_perms(user, cid)


def perm_ok(cid, perm, admin_ep=None):
    """Para pantallas compartidas: el admin según su rol; el mod según sus permisos en esa campaña."""
    if getattr(current_user, "is_admin", False):
        return admin_can(admin_ep or request.endpoint)
    return mod_can(current_user, cid, perm)


def mod_home(cid, user=None):
    """Primera pantalla del panel de la campaña a la que el mod tiene acceso."""
    ps = mod_perms(user or current_user, cid)
    for perm, ep in (("revisar", "admin_campaign_review"), ("solicitudes", "admin_campaign_requests"),
                     ("soporte", "admin_campaign_support"), ("canales", "admin_campaign_channels"),
                     ("gestionar_canales", "admin_campaign_channels"), ("estadisticas", "admin_campaign"),
                     ("informe", "admin_campaign"), ("clippers", "admin_campaign_clippers"), ("editar", "admin_campaign_form")):
        if perm in ps:
            return url_for(ep, cid=cid)
    return url_for("campaign", cid=cid)


MOD_ENDPOINTS = set(ENDPOINT_PERM)
MOD_CHANNEL_ACTS = {"publicar", "post_editar", "post_borrar", "post_fijar", "llamada_nueva", "llamada_editar", "llamada_borrar"}


DIST_STATUS = "distribucion"     # plan de distribución: cuentas del cliente que lleva la agencia (no es una campaña de clippers)

RESOURCE_ICONS = {   # biblioteca de iconos para los recursos de una campaña
    "folder": "Carpeta", "film": "Vídeos", "music": "Sonido", "doc": "Guía", "bulb": "Ideas", "cap": "Curso",
    "play": "Ejemplos", "trend": "Tendencias", "stack": "Plantillas", "link": "Enlace",
    "tiktok": "TikTok", "instagram": "Instagram", "youtube": "YouTube",
}

DEFAULT_CHANNELS = [
    ("Empieza aquí", [("📜", "Normas", "rules")]),
    ("Comunidad", [("📣", "Anuncios", "posts"), ("📞", "Llamadas", "calls")]),
    ("Contenido y herramientas", [("🏆", "Cuentas TOP", "top"), ("💡", "Ideas virales", "posts"),
                                  ("📁", "Recursos", "resources"), ("🔥", "Vídeos virales", "winners")]),
]
CHANNEL_ICONS = {"rules": "doc", "calls": "phone", "top": "trophy", "resources": "folder", "winners": "trend"}


def chan_icon(chan):
    """Icono de línea de un canal del hub (ya no se pintan emojis): según su tipo y, en los de publicaciones, su nombre."""
    kind = getattr(chan, "kind", "") or ""
    if kind in CHANNEL_ICONS:
        return CHANNEL_ICONS[kind]
    name = (getattr(chan, "name", "") or "").lower()
    return "bulb" if "idea" in name else "megaphone"


CHANNEL_KINDS = {"posts": "Publicaciones", "calls": "Llamadas", "top": "Cuentas TOP (automático)",
                 "winners": "Vídeos virales (automático)"}   # los que se pueden crear a mano (normas y recursos ya vienen)
# Para «Estructura del hub» del panel: etiqueta del tipo, si es automático y qué hace (las tarjetas al crear un canal)
CHANNEL_KIND_INFO = {
    "posts": ("Publicaciones", "", "Anuncios y novedades. Los clippers dan me gusta y responden."),
    "calls": ("Llamadas", "", "Llamadas en directo con día y hora. Se avisa sola 30 min antes."),
    "top": ("Automático", "auto", "Las cuentas de la campaña con más vistas, por red. Se rellena sola."),
    "winners": ("Automático", "auto", "Los clips con más vistas, con filtros por red y fecha. Se rellena solo."),
    "rules": ("Normas", "", "Las normas de la campaña como documento (se escriben en Ajustes)."),
    "resources": ("Recursos", "", "Los materiales de la campaña y publicaciones debajo."),
}


def upgrade_channels(camp, sections):
    """Campañas creadas antes: «Cuentas TOP» pasa a ser automático, «Clips ganadores» a «Vídeos virales» y se añade «Llamadas»."""
    changed = False
    chans = [c for s in sections for c in s.channels]
    for c in chans:
        if c.kind == "posts" and c.name == "Cuentas TOP" and not c.posts:
            c.kind, changed = "top", True
        if c.kind == "winners" and c.name == "Clips ganadores":
            c.name, c.emoji, changed = "Vídeos virales", "🔥", True
    if not any(c.kind == "calls" for c in chans) and not get_setting(f"calls_ch_{camp.id}", ""):
        sec = next((s for s in sections if s.title == "Comunidad" and not s.deleted_at), None) or next(
            (s for s in sections if not s.deleted_at), None)
        if sec:
            db.session.add(Channel(campaign_id=camp.id, section_id=sec.id, name="Llamadas", emoji="📞", kind="calls",
                                   position=len(sec.channels)))
            changed = True
        db.session.merge(Setting(key=f"calls_ch_{camp.id}", value="1"))   # solo una vez: si lo borran, no vuelve
        changed = True
    if changed:
        db.session.commit()
    return changed


def ensure_channels(camp):
    """La primera vez crea los canales de la campaña y pasa a ellos los anuncios y las ideas que ya hubiera."""
    if camp.channels_ready:
        return
    if ChannelSection.query.filter_by(campaign_id=camp.id).first():
        camp.channels_ready = True
        db.session.commit()
        return
    made = {}
    for i, (title, chans) in enumerate(DEFAULT_CHANNELS):
        sec = ChannelSection(campaign_id=camp.id, title=title, position=i)
        db.session.add(sec)
        db.session.flush()
        for j, (emo, name, kind) in enumerate(chans):
            ch = Channel(campaign_id=camp.id, section_id=sec.id, name=name, emoji=emo, kind=kind, position=j)
            db.session.add(ch)
            db.session.flush()
            made[name] = ch
    for d, t in camp.announcement_list:                  # anuncios antiguos → publicaciones en «Anuncios»
        when = None
        for fmt in ("%d/%m/%Y", "%d/%m"):
            try:
                when = datetime.strptime(d, fmt)
                if fmt == "%d/%m":
                    when = when.replace(year=datetime.utcnow().year)
                break
            except ValueError:
                pass
        db.session.add(Post(channel_id=made["Anuncios"].id, body=t, created_at=when or camp.created_at))
    if camp.idea_list:                                   # ideas antiguas → una publicación en «Ideas virales»
        db.session.add(Post(channel_id=made["Ideas virales"].id, body="\n".join("• " + x for x in camp.idea_list),
                            created_at=camp.created_at))
    camp.channels_ready = True
    db.session.commit()


def campaign_channels(camp, deleted=False):
    """Secciones de la campaña (sin las borradas). Con deleted=True, todas (para restaurar)."""
    ensure_channels(camp)
    q = lambda: (ChannelSection.query.filter_by(campaign_id=camp.id).order_by(ChannelSection.position, ChannelSection.id)  # noqa: E731
                 .options(selectinload(ChannelSection.channels)).all())
    secs = q()
    if upgrade_channels(camp, secs):
        secs = q()
    return secs if deleted else [s for s in secs if not s.deleted_at]


def is_campaign_member(user, camp):
    if getattr(user, "is_admin", False) or is_mod(user, camp.id):     # los mods de la campaña también ven y comentan el hub
        return True
    m = campaign_member(user.id, camp.id)
    return bool(m and m.status == "aceptada") or bool(campaign_accounts(user.id, camp.id, "aceptada"))


_URL_RE = re.compile(r"(https?://[^\s<]+)")


def linkify(text_):
    """Texto de una publicación con los enlaces clicables (todo lo demás se escapa)."""
    from markupsafe import Markup, escape
    out, last = [], 0
    for m in _URL_RE.finditer(text_ or ""):
        url = m.group(1).rstrip(".,);:!?»\"'")
        out.append(escape((text_ or "")[last:m.start()]))
        out.append(Markup('<a class="link" href="{0}" target="_blank" rel="noopener nofollow">{0}</a>').format(url))
        last = m.start() + len(url)
    out.append(escape((text_ or "")[last:]))
    return Markup("").join(out)


_RT_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_RT_ITAL = re.compile(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])")
_RT_OL = re.compile(r"^(\d{1,3})[.)]\s+")


def _rt_heading(line):
    """Una línea corta escrita en MAYÚSCULAS se toma como título (así salen bien las normas copiadas de Whop)."""
    letters = [ch for ch in line if ch.isalpha()]
    return len(letters) >= 4 and len(line) <= 90 and line == line.upper() and not line.endswith((".", ","))


@app.template_filter("richtext")
def richtext(text_):
    """Normas de la campaña con formato sencillo (30 nov, Mustapha quería que se vieran como en Whop): «# », «## » y
    «### » títulos; las líneas cortas en MAYÚSCULAS también son títulos; «- », «* » o «• » listas; «1. » listas
    numeradas; «---» una raya; **negrita** y *cursiva*; los enlaces se pueden pulsar. Todo lo demás se escapa."""
    from markupsafe import Markup

    def inline(t):
        h = str(linkify(t))
        h = _RT_BOLD.sub(r"<b>\1</b>", h)
        return _RT_ITAL.sub(r"<i>\1</i>", h)
    out, para, items, kind = [], [], [], None

    def close_para():
        if para:
            out.append("<p>" + "<br>".join(inline(x) for x in para) + "</p>")
            para.clear()

    def close_list():
        nonlocal kind
        if items:
            out.append(f"<{kind}>" + "".join(f"<li>{inline(x)}</li>" for x in items) + f"</{kind}>")
            items.clear()
        kind = None
    for raw in (text_ or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            close_para(); close_list()
            continue
        m_ol = _RT_OL.match(line)
        if line.startswith(("- ", "* ", "• ")) or m_ol:
            close_para()
            k = "ol" if m_ol else "ul"
            if kind and kind != k:
                close_list()
            kind = k
            items.append(line[m_ol.end():] if m_ol else line[2:].strip())
            continue
        close_list()
        if line in ("---", "***", "___"):
            close_para(); out.append("<hr>")
        elif line.startswith("#"):
            close_para()
            lvl = min(3, len(line) - len(line.lstrip("#")))
            out.append(f"<h{lvl + 1}>{inline(line.lstrip('#').strip())}</h{lvl + 1}>")
        elif _rt_heading(line):
            close_para(); out.append(f"<h3>{inline(line)}</h3>")
        else:
            para.append(line)
    close_para(); close_list()
    return Markup("".join(out))


@app.template_filter("plainrules")
def plainrules(text_):
    """Las normas sin las marcas de formato (para el resumen corto de la campaña)."""
    t = re.sub(r"(?m)^\s*#{1,3}\s*", "", text_ or "")
    t = re.sub(r"(?m)^\s*(---|\*\*\*|___)\s*$", "", t)
    return re.sub(r"\*\*?(\S(?:.*?\S)?)\*\*?", r"\1", t)


class PushSub(db.Model):
    """Un navegador o móvil del clipper que aceptó recibir avisos."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    endpoint = db.Column(db.String(800), unique=True, nullable=False)
    p256dh = db.Column(db.String(200), nullable=False)
    auth = db.Column(db.String(60), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Course(db.Model):
    """Curso de formación: capítulos con lecciones (vídeo, texto y archivos)."""
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, default="")
    position = db.Column(db.Integer, default=0)
    published = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    cover_data = db.deferred(db.Column(db.LargeBinary, nullable=True))   # portada de la tarjeta del curso
    cover_version = db.Column(db.Integer, default=0)                     # 0 = sin portada (se dibuja una con el nombre)
    chapters = db.relationship("Chapter", backref="course", lazy=True, order_by="Chapter.position",
                               cascade="all, delete-orphan")

    @property
    def lessons(self):
        return [ls for ch in self.chapters for ls in ch.lessons]

    @property
    def visible_lessons(self):
        return [ls for ls in self.lessons if ls.published]


class Chapter(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("course.id"), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    position = db.Column(db.Integer, default=0)
    lessons = db.relationship("Lesson", backref="chapter", lazy=True, order_by="Lesson.position",
                              cascade="all, delete-orphan")


class Lesson(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    chapter_id = db.Column(db.Integer, db.ForeignKey("chapter.id"), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    body = db.Column(db.Text, default="")                    # texto de la lección
    video_guid = db.Column(db.String(64), default="")        # vídeo subido a Bunny Stream
    video_url = db.Column(db.String(500), default="")        # o un enlace de YouTube / Vimeo
    video_status = db.Column(db.String(20), default="")      # subiendo · procesando · listo
    duration = db.Column(db.Integer, default=0)              # segundos
    file_name = db.Column(db.String(160), default="")
    file_mime = db.Column(db.String(80), default="")
    file_data = db.deferred(db.Column(db.LargeBinary, nullable=True))
    position = db.Column(db.Integer, default=0)
    published = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    progress = db.relationship("LessonProgress", backref="lesson", lazy=True, cascade="all, delete-orphan")


class LessonProgress(db.Model):
    __table_args__ = (db.UniqueConstraint("user_id", "lesson_id", name="uq_lesson_progress"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lesson.id"), nullable=False, index=True)
    seconds = db.Column(db.Integer, default=0)               # hasta dónde lo vio (para seguir)
    watched = db.Column(db.Text, default="")                 # tramos vistos de verdad, en segundos: "0-120,300-410"
    completed_at = db.Column(db.DateTime, nullable=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)


class Setting(db.Model):
    key = db.Column(db.String(60), primary_key=True)
    value = db.Column(db.Text, default="")


@login_manager.user_loader
def load_user(uid):
    try:
        user = db.session.get(User, int(uid))
    except (TypeError, ValueError):
        return None
    if user and user.is_admin:
        role = role_for(user.email)
        if not role:
            user.is_admin, user.admin_role = False, ""     # su correo ya no está en ninguna lista: deja de ser admin al momento
            db.session.commit()
        elif role != user.admin_role:
            user.admin_role = role                          # le han cambiado de lista en Railway
            db.session.commit()
    return user


def role_for(email):
    """Rol de admin según las variables de Railway: ADMIN_EMAIL (dueño), REVIEWER_EMAILS (revisor), SUPPORT_EMAILS (soporte)."""
    email = (email or "").lower()
    if email in ADMIN_EMAILS:
        return "owner"
    if email in REVIEWER_EMAILS:
        return "reviewer"
    if email in SUPPORT_EMAILS:
        return "support"
    return ""


def ensure_schema():
    """Crea las tablas y añade columnas nuevas a tablas existentes (migración sencilla y segura)."""
    db.create_all()
    insp = sa_inspect(db.engine)
    dialect = db.engine.dialect
    for table in db.metadata.sorted_tables:
        existing = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in existing:
                continue
            ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col.type.compile(dialect=dialect)}'
            default = col.default.arg if col.default is not None and not callable(col.default.arg) else None
            if isinstance(default, bool):
                ddl += " DEFAULT " + ("TRUE" if default else "FALSE")
            elif isinstance(default, (int, float)):
                ddl += f" DEFAULT {default}"
            elif isinstance(default, str):
                ddl += " DEFAULT '" + default.replace("'", "''") + "'"
            with db.engine.begin() as conn:
                conn.execute(text(ddl))
            log.info("Columna añadida: %s.%s", table.name, col.name)
        have = {ix["name"] for ix in insp.get_indexes(table.name)}
        for ix in table.indexes:                       # índices nuevos en tablas que ya existían
            if ix.name and ix.name not in have:
                ix.create(bind=db.engine, checkfirst=True)
                log.info("Índice añadido: %s", ix.name)


MONEY_COLUMNS = {
    "campaign": {"budget": 2, "spent": 2, "max_per_video": 2, "min_tiktok": 2, "min_instagram": 2, "min_youtube": 2,
                 "min_facebook": 2, "max_tiktok": 2, "max_instagram": 2, "max_youtube": 2, "max_facebook": 2,
                 "rate": 4, "rate_tiktok": 4, "rate_instagram": 4, "rate_youtube": 4, "rate_facebook": 4},
    "submission": {"earned": 2},
    "payout": {"amount": 2},
}


def migrate_money_columns():
    """Las columnas de dinero eran coma flotante: en PostgreSQL se pasan a NUMERIC exacto, redondeando al céntimo (una sola vez)."""
    if db.engine.dialect.name != "postgresql":
        return
    with db.engine.begin() as conn:
        for table, cols in MONEY_COLUMNS.items():
            for col, scale in cols.items():
                kind = conn.execute(text("SELECT data_type FROM information_schema.columns WHERE table_name = :t AND column_name = :c"),
                                    {"t": table, "c": col}).scalar()
                if kind in ("double precision", "real"):
                    conn.execute(text(f'ALTER TABLE "{table}" ALTER COLUMN "{col}" TYPE NUMERIC(14,{scale}) '
                                      f'USING round("{col}"::numeric, {scale})'))
                    log.info("Dinero exacto: %s.%s pasa a NUMERIC", table, col)
        kind = conn.execute(text("SELECT data_type FROM information_schema.columns WHERE table_name = 'setting' AND column_name = 'value'")).scalar()
        if kind == "character varying":                 # los ajustes pueden ser largos (anuncio de inicio, su imagen)
            conn.execute(text('ALTER TABLE "setting" ALTER COLUMN "value" TYPE TEXT'))
        n = conn.execute(text("SELECT character_maximum_length FROM information_schema.columns "
                              "WHERE table_name = 'campaign_account' AND column_name = 'go_code'")).scalar()
        if n and n < 40:                                # 20 dic: el final del enlace de cada cuenta se puede cambiar
            conn.execute(text('ALTER TABLE "campaign_account" ALTER COLUMN "go_code" TYPE VARCHAR(40)'))


def forget_agent_chat():
    """29 dic, Mustapha pidió borrar lo hablado con el agente de Fixcal Asesores. Solo ese chat y una sola vez: lo que se hable después se queda."""
    try:
        if db.session.get(Setting, "chat_fixcal_borrado"):
            return
        ag = AutoAgent.query.join(Campaign, Campaign.id == AutoAgent.campaign_id).filter(Campaign.id == 15, Campaign.artist == "Fixcal Asesores").first()
        if ag:
            n = AgentMsg.query.filter_by(agent_id=ag.id).delete(synchronize_session=False)
            db.session.add(Setting(key="chat_fixcal_borrado", value=str(n)))
            db.session.commit()
            log.info("Borrado lo hablado con el agente de Fixcal Asesores: %s mensajes", n)
    except Exception as e:  # noqa: BLE001 — si falla, la web arranca igual
        db.session.rollback()
        log.warning("No se pudo borrar el chat del agente: %s", e)


def forget_found():
    """29 dic, Mustapha: el agente no sabe nada del cliente «hasta que te lo digan». Quita, una sola vez, lo que habían encontrado solos; lo que les dijo
    el equipo se queda. Lo quitado se guarda en el ajuste «agentes_encontrado» por si hiciera falta."""
    try:
        if db.session.get(Setting, "agentes_encontrado"):
            return
        old = {}
        for ag in AutoAgent.query.filter(AutoAgent.learned_at.isnot(None)).all():
            told = "\n".join(d or "" for (d,) in db.session.query(AgentMsg.done).filter(AgentMsg.agent_id == ag.id))
            old[ag.campaign_id] = {"web": ag.web, "knows": ag.knows, "asks": ag.asks, "links": ag.links, "tone": ag.tone}
            ag.knows, ag.asks, ag.web, ag.learned_at = [f for f in ag.knows if f.get("by") == "equipo"], [], "", None
            ag.links = [x for x in ag.links if x.get("u") and x["u"] in told]
            ag.tone = ag.tone if ag.tone and ag.tone in told else ""
        db.session.add(Setting(key="agentes_encontrado", value=json.dumps(old, ensure_ascii=False)))
        db.session.commit()
        log.info("Agentes en blanco: quitado lo que habían buscado solos en %s", len(old))
    except Exception as e:  # noqa: BLE001 — si falla, la web arranca igual
        db.session.rollback()
        log.warning("No se pudo quitar lo que habían buscado los agentes: %s", e)


def migrate_members():
    """Antes, la solicitud iba unida a la cuenta. Crea la solicitud de quien ya tenía cuentas en una campaña (solo una vez)."""
    if CampaignMember.query.first() or not CampaignAccount.query.first():
        return
    seen = {}
    for a in CampaignAccount.query.order_by(CampaignAccount.created_at).all():
        key = (a.user_id, a.campaign_id)
        m = seen.get(key)
        if not m:
            m = seen[key] = CampaignMember(user_id=a.user_id, campaign_id=a.campaign_id, status=a.status,
                                          answers=a.answers or "", created_at=a.created_at, decided_at=a.decided_at)
            db.session.add(m)
        elif a.status == "aceptada" or (a.status == "pendiente" and m.status == "rechazada"):
            m.status = a.status
        if a.status == "aceptada" and not a.bio_verified:
            a.bio_verified, a.bio_status = True, "Verificada"     # ya la había aceptado el equipo a mano
    db.session.commit()
    log.info("Solicitudes creadas a partir de cuentas antiguas: %s", len(seen))


def staging_db_guard():
    """En la web de pruebas, no arrancar nunca sobre la base de datos de la web real: la de pruebas se marca al
    empezar vacía; si no tiene la marca y ya hay usuarios, es otra base de datos (p. ej. la real copiada en Railway)."""
    if not STAGING:
        return
    if get_setting("staging_db"):
        return
    if User.query.count() > 0:
        log.critical("STAGING=1 con una base de datos que no es la de pruebas: la web no arranca")
        raise SystemExit("La web de pruebas está conectada a una base de datos con datos reales. Cambia DATABASE_URL.")
    try:                                    # los dos procesos arrancan a la vez: si el otro ya la marcó, vale
        set_setting("staging_db", "1")
    except Exception:  # noqa: BLE001
        db.session.rollback()


def _startup_migrations():
    ensure_schema()
    migrate_money_columns()
    migrate_members()
    forget_agent_chat()
    forget_found()


with app.app_context():
    # Los procesos de gunicorn arrancan a la vez: en una base de datos nueva (p. ej. la web de pruebas) chocaban al
    # crear las tablas. En Postgres, un candado hace que se preparen de uno en uno.
    if db.engine.dialect.name == "postgresql":
        with db.engine.connect() as _lk:
            _lk.execute(text("SELECT pg_advisory_lock(7271801)"))
            try:
                _startup_migrations()
            finally:
                _lk.execute(text("SELECT pg_advisory_unlock(7271801)"))
                _lk.commit()
    else:
        _startup_migrations()


def rename_beginner_course():
    """Una sola vez: el curso de cómo clipear pasa a llamarse «Guía para principiantes»."""
    try:
        if get_setting("beginner_renamed") or beginner_course():
            return
        c = (Course.query.filter(db.func.lower(Course.title).like("%clip%"))
             .order_by(Course.published.desc(), Course.position, Course.id).first())
        if c:
            log.info("Curso «%s» renombrado a «Guía para principiantes»", c.title)
            c.title = "Guía para principiantes"
        set_setting("beginner_renamed", "1")
        db.session.commit()
    except Exception:  # noqa: BLE001
        db.session.rollback()
        log.exception("No se pudo renombrar el curso para principiantes")


# ---------------------------------------------------------------- utilidades generales
WHOP_CHANGE_DAYS = 14          # días que Pagos avisa de que un clipper cambió su Whop por otro


def set_whop(user, uid, uname):
    """Guarda el Whop de un clipper. Si ya tenía otro distinto, apunta cuándo lo cambió: durante WHOP_CHANGE_DAYS días
    Pagos lo avisa antes de enviarle dinero (si le roban la cuenta, el ladrón pondría su Whop para cobrar él)."""
    old_id, old_name = user.whop_user_id or "", user.whop_username or ""
    if old_id and old_id != uid:
        user.whop_changed_at = datetime.utcnow()
        db.session.add(AuditLog(admin_id=None, action="whop_cambiado",
                                detail=f"{user.name} · antes @{old_name} ({old_id}) · ahora @{uname} ({uid})"[:500]))
    user.whop_user_id, user.whop_username = uid, uname[:80]
    user.payout_method = WHOP_METHOD


def audit(action, detail=""):
    db.session.add(AuditLog(admin_id=current_user.id if getattr(current_user, "is_authenticated", False) else None,
                            action=action, detail=str(detail)[:500]))


def set_setting(key, value):
    db.session.merge(Setting(key=key, value=value))
    db.session.commit()


def get_setting(key, default=""):
    """Un ajuste. Al abrir una página se leen todos de una vez y se guardan en memoria: hay pantallas que preguntan por 10 o 30, y cada
    pregunta era un viaje de 10 ms a la base de datos (29 dic, auditoría de rendimiento). Al guardar algo se lee siempre lo último."""
    if has_request_context():
        memo = g.setdefault("_memo", {})
        memo["settings_n"] = memo.get("settings_n", 0) + 1
        if request.method == "GET" or memo["settings_n"] > 2:
            have = _per_request("settings", _settings_mem)
            if key not in have:
                return default
            if have[key] is not None:
                return have[key]
    row = db.session.get(Setting, key)
    return row.value if row else default


_settings = {"gen": 0, "at": 0.0, "have": None}       # los ajustes en memoria; se tiran en cuanto alguien guarda uno


def _settings_mem():
    """Los ajustes de la memoria (como mucho, de hace un minuto). La página que está guardando algo los lee de la base de datos."""
    if app.testing or os.environ.get("PYTEST_CURRENT_TEST") or request.method != "GET" or g.get("_settings_own"):
        return _settings_load()
    if _settings["have"] is None or time.time() - _settings["at"] > 60:
        gen, have = _settings["gen"], _settings_load()
        if gen != _settings["gen"]:                       # mientras se leían ha cambiado alguno: valen para esta página y ya
            return have
        _settings.update(have=have, at=time.time())
    return _settings["have"]


def _settings_load():
    """{ajuste: valor}. Los muy largos van con None: se leen solo si se piden."""
    size = db.func.length(Setting.value)
    return {k: v if n is None or n < 4000 else None for k, n, v in
            db.session.query(Setting.key, size, db.case((size < 4000, Setting.value), else_=None))}


def _memo_drop(_session, _ctx=None):
    """Los ajustes y las conexiones que se guardan durante una página se tiran en cuanto en ella se guarda algo."""
    memo = g.get("_memo") if has_request_context() else None
    if memo:
        memo.pop("settings", None)
        memo.pop("tokens", None)


def _settings_seen(ses, _ctx=None):
    if any(isinstance(x, Setting) for xs in (ses.new, ses.dirty, ses.deleted) for x in xs):
        _settings_drop(ses)


def _settings_drop(ses):
    """Se está guardando un ajuste: fuera los de la memoria ahora y otra vez al terminar de guardar."""
    ses.info["settings"] = True
    _settings.update(gen=_settings["gen"] + 1, have=None)
    if has_request_context():
        g._settings_own = True


def _settings_done(ses):
    if ses.info.pop("settings", None):
        _settings.update(gen=_settings["gen"] + 1, have=None)


for _ev in ("after_flush", "after_commit", "after_rollback"):
    event.listen(db.session, _ev, _memo_drop)
event.listen(db.session, "after_flush", _settings_seen)
for _ev in ("after_commit", "after_rollback"):
    event.listen(db.session, _ev, _settings_done)
for _ev in ("after_bulk_update", "after_bulk_delete"):    # los cambios en bloque no pasan por after_flush
    event.listen(db.session, _ev, lambda ctx: _settings_drop(ctx.session))


def _sql_start(_conn, _cur, _sql, _params, ctx, _many):
    ctx._t0 = time.perf_counter()


def _sql_end(_conn, _cur, _sql, _params, ctx, _many):
    if has_request_context():                         # cuántas preguntas a la base de datos lleva esta página y cuánto han tardado
        n, sec = g.get("_sql", (0, 0.0))
        g._sql = (n + 1, sec + time.perf_counter() - ctx._t0)


with app.app_context():
    event.listen(db.engine, "before_cursor_execute", _sql_start)
    event.listen(db.engine, "after_cursor_execute", _sql_end)
    _ping, _used = db.engine.dialect.do_ping, {}

    @event.listens_for(db.engine, "checkin")
    def _conn_used(conn, _rec):
        _used[id(conn)] = time.monotonic()

    def _ping_if_idle(conn):
        """Antes de usar una conexión se comprueba que sigue viva; si se acaba de usar, sobra: era un viaje más en cada petición."""
        return True if time.monotonic() - _used.get(id(conn), -1e9) < 20 else _ping(conn)
    db.engine.dialect.do_ping = _ping_if_idle


with app.app_context():
    staging_db_guard()


_THOUSANDS_DOT = re.compile(r"^-?[1-9]\d{0,2}(\.\d{3})+$")


def parse_dt(value):
    """Fecha y hora de un <input type=datetime-local> (se guarda tal cual, como UTC). Vacío = None."""
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(value[:16], fmt)
        except ValueError:
            pass
    return None


def parse_float(value, default=None):
    """Lee números como los escribe alguien de España o Latinoamérica:
    5000 · 5.000 · 5.000,50 · 1,5 · 1.5 · 1.500.000 · 5000 $  →  el número correcto.
    Con punto y coma a la vez, el último es el decimal. Un punto seguido de grupos de 3 cifras es de miles."""
    if value is None:
        return default
    t = str(value).strip().replace(" ", "").replace("\u00a0", "").replace("$", "").replace("€", "")
    if not t:
        return default
    if "," in t and "." in t:
        dec = "," if t.rfind(",") > t.rfind(".") else "."
        t = t.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in t:
        t = t.replace(",", ".") if t.count(",") == 1 else t.replace(",", "")
    elif _THOUSANDS_DOT.match(t):
        t = t.replace(".", "")
    try:
        v = float(t)
        return v if v == v and abs(v) < 1e12 else default   # descarta NaN y cifras absurdas
    except (TypeError, ValueError):
        return default


def csv_safe(v):
    """Evita que Excel o Google Sheets ejecuten como fórmula un texto que empiece por = + - @."""
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def lock_row(model, row_id):
    """Bloquea la fila hasta el final de la transacción (SELECT … FOR UPDATE) y la relee de la base de datos.
    Así dos procesos o servidores no pueden tocar a la vez el mismo saldo o presupuesto. En SQLite no hace falta."""
    if db.engine.dialect.name != "postgresql":
        return db.session.get(model, row_id)
    return db.session.query(model).filter_by(id=row_id).with_for_update().populate_existing().one()


class GlobalLock:
    """Candado compartido entre procesos (pg_advisory_lock) para tareas que no deben correr dos veces a la vez."""
    def __init__(self, key):
        self.key, self.conn, self.local = key, None, threading.Lock()

    def acquire(self):
        if not self.local.acquire(blocking=False):
            return False
        if db.engine.dialect.name == "postgresql":
            self.conn = db.engine.connect()
            if not self.conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": self.key}).scalar():
                self.conn.close()
                self.conn = None
                self.local.release()
                return False
        return True

    def release(self):
        if self.conn is not None:
            try:
                self.conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": self.key})
            finally:
                self.conn.close()
                self.conn = None
        self.local.release()


def cents(v):
    return round(float(v or 0) + 1e-9, 2)


# ---------------------------------------------------------------- dinero (libro de cuentas)
def raw_earning(sub, camp):
    """Lo que valdría el clip por sus vistas, según el pago de su red, con mínimo y tope por clip aplicados."""
    amount = (sub.views or 0) / 1_000_000 * camp.rate_for(sub.platform)
    low = camp.min_for(sub.platform)
    if low and amount + 1e-9 < low:
        return 0.0
    top = camp.max_for(sub.platform)
    if top:
        amount = min(amount, top)
    return cents(amount)


def reached_min(sub, camp=None):
    """¿El clip ya vale el pago mínimo de su red?"""
    camp = camp or sub.campaign
    low = camp.min_for(sub.platform)
    return not low or (sub.views or 0) / 1_000_000 * camp.rate_for(sub.platform) + 1e-9 >= low


def stats_on(camp):
    """La prueba de estadísticas es obligatoria en todas las campañas (sin Bunny no se puede subir, así que no se pide)."""
    return bunny_ready()


def needs_stats(sub):
    """El clip llegó al mínimo, la campaña pide estadísticas y el clipper aún no ha enviado el vídeo."""
    return (sub.status == "pendiente" and stats_on(sub.campaign) and sub.stats_status != "enviado"
            and reached_min(sub, sub.campaign))


def stats_due(sub):
    start = sub.stats_asked_at or datetime.utcnow()
    return start + timedelta(hours=STATS_HOURS)


def clip_stage(sub):
    """En qué punto está un clip: contando (aún no llega al mínimo), estadisticas (falta el vídeo), revisar, aprobado o rechazado."""
    if sub.status != "pendiente":
        return sub.status
    camp = sub.campaign
    if not reached_min(sub, camp):
        return "contando"
    return "estadisticas" if needs_stats(sub) else "revisar"


STAGE_LABELS = {"contando": "Contando vistas", "estadisticas": "Falta verificar vistas", "revisar": "En revisión",
                "aprobado": "Aprobado", "rechazado": "Rechazado"}
STAGE_DOTS = {"aprobado": "ok", "rechazado": "bad", "estadisticas": "warn"}   # punto de color de las listas en una línea (móvil)


def earn_window_closed(sub, now=None):
    """(Opción quitada: los clips suman vistas hasta que termina la campaña.)"""
    return False


def join_date(user_id, camp):
    m = campaign_member(user_id, camp.id)
    return m.created_at if m else camp.created_at


def reject_text(code, message=""):
    label = REJECT_REASONS.get(code) or SYSTEM_REASONS.get(code) or ""
    message = (message or "").strip()
    return (f"{label}: {message}" if label and message and code != "otro" else message or label)[:255]


def approve_sub(sub, by="admin"):
    sub.status, sub.reject_reason, sub.reject_code, sub.reviewed_at = "aprobado", "", "", datetime.utcnow()
    added = accrue(sub)
    audit("clip_aprobado" if by == "admin" else "clip_aprobado_auto",
          f"#{sub.id} de {sub.user.email} en «{sub.campaign.song}» · {money(added)} asignados")
    notify_user(sub.user_id, "clip_aprobado", f"Tu clip de {sub.campaign.song} está aprobado",
                f"Lleva {num(sub.views or 0)} vistas y {money(sub.earned or 0)} ganados. Sigue sumando mientras crezca.",
                "/mis-clips?tab=aprobado", camp_id=sub.campaign_id)
    return added


def reject_sub(sub, code, message="", by="admin"):
    removed = clawback(sub) if sub.status == "aprobado" else 0
    sub.status, sub.reject_code, sub.reviewed_at = "rechazado", code, datetime.utcnow()
    sub.reject_reason = reject_text(code, message)
    audit("clip_rechazado" if by == "admin" else "clip_rechazado_auto",
          f"#{sub.id} de {sub.user.email} · motivo: {sub.reject_reason}" + (f" · {money(removed)} retirados" if removed else ""))
    notify_user(sub.user_id, "clip_rechazado", f"Clip rechazado en {sub.campaign.song}",
                f"{sub.reject_reason}", "/mis-clips?tab=rechazado", camp_id=sub.campaign_id)
    return removed


def auto_review(sub, now=None):
    """Marca con un aviso los vídeos publicados antes de unirse a la campaña (decide el admin) y gestiona el vídeo
    de estadísticas: lo pide al llegar al mínimo y rechaza el clip si no llega a tiempo. Devuelve "" o "rechazado"."""
    if sub.status != "pendiente":
        return ""
    now = now or datetime.utcnow()
    if needs_stats(sub):
        if not sub.stats_status or not sub.stats_asked_at:
            sub.stats_status, sub.stats_asked_at = "pedido", now
            notify_user(sub.user_id, "estadisticas", f"Verifica las vistas de tu clip · {sub.campaign.song}",
                        f"Tu clip llegó al mínimo. Tienes {STATS_HOURS} h para subir la grabación de sus estadísticas en «Verificar vistas».",
                        "/mis-clips?tab=estadisticas", camp_id=sub.campaign_id)
        elif now > stats_due(sub) + timedelta(hours=1 if sub.stats_status == "subiendo" else 0):
            reject_sub(sub, "sin_estadisticas", by="auto")
            return "rechazado"
    if sub.posted_at and sub.posted_at < join_date(sub.user_id, sub.campaign) - timedelta(hours=1):
        sub.add_flag("publicado_antes")
    return ""


def near_min_notice(sub):
    """Aviso (una vez por clip) cuando un clip que aún cuenta vistas vale ya el 80 % del pago mínimo de su red."""
    camp = sub.campaign
    low = camp.min_for(sub.platform)
    if not low:
        return False
    value = (sub.views or 0) / 1_000_000 * camp.rate_for(sub.platform)
    if not (low * 0.8 <= value < low):
        return False
    url = f"/mis-clips?clip={sub.id}"
    if Notice.query.filter_by(user_id=sub.user_id, kind="minimo_cerca", url=url).first():
        return False
    notify_user(sub.user_id, "minimo_cerca", f"Tu clip está a punto de cobrar · {camp.song}",
                f"Ya vale {money(value)} y el mínimo es {money(low)}. Unas pocas vistas más y pasa a revisión.", url, camp_id=camp.id)
    return True


def finalize_if_exhausted(camp):
    if camp.exhausted and camp.status == "activa":
        close_campaign(camp)
        log.info("Campaña %s agotada y finalizada", camp.id)


def close_campaign(camp, sender_id=None):
    """Cierra la campaña y avisa por el chat a cada clipper de lo que ya puede retirar."""
    camp.status, camp.ended_at = "finalizada", datetime.utcnow()
    totals = {}
    for s in camp.submissions:
        if s.status == "aprobado" and (s.earned or 0) > 0:
            totals[s.user_id] = totals.get(s.user_id, 0) + s.earned
    for uid, amount in totals.items():
        if CLIPPER_WITHDRAW:
            fin = (f"Ya puedes retirar {money(amount)}. Ve a Ganancias y pulsa «Retirar».",
                   f"La campaña «{camp.song}» ha terminado. Ya puedes retirar lo que ganaste en ella: "
                   f"{money(amount)}. Ve a Ganancias y pulsa «Retirar».")
        else:
            fin = (f"Has ganado {money(amount)}. Revisamos la campaña y te lo enviamos a tu Whop.",
                   f"La campaña «{camp.song}» ha terminado. Has ganado {money(amount)}: revisamos los clips y te lo "
                   "enviamos a tu Whop en los próximos días. Si aún no lo tienes conectado, conéctalo en Ajustes → Cobros.")
        notify_user(uid, "campana_fin", f"{camp.song} ha terminado", fin[0], "/ganancias", camp_id=camp.id)
        db.session.add(Message(user_id=uid, from_admin=True, sender_id=sender_id, read_by_admin=True, read_by_user=False,
                               body=fin[1]))


def accrue(sub, allow_decrease=False):
    """Asigna al clip el dinero que le corresponde, sin pasarse del presupuesto de la campaña.

    Las ganancias de un clip solo suben automáticamente. Solo una corrección manual del admin
    (allow_decrease=True) puede bajarlas.
    """
    if sub.status != "aprobado":
        return 0.0
    camp = lock_row(Campaign, sub.campaign_id)     # nadie más toca este presupuesto hasta guardar
    target = raw_earning(sub, camp)
    current = sub.earned or 0.0
    delta = cents(target - current)
    if delta < 0 and not allow_decrease:
        return 0.0
    if delta > 0:
        delta = min(delta, camp.remaining)
    if abs(delta) < CENT:
        return 0.0
    sub.earned = cents(current + delta)
    camp.spent = cents((camp.spent or 0) + delta)
    finalize_if_exhausted(camp)
    return delta


def clawback(sub):
    """Quita al clip todo lo asignado (cuando el admin lo rechaza tras aprobarlo)."""
    amount = sub.earned or 0.0
    if amount:
        camp = lock_row(Campaign, sub.campaign_id)
        camp.spent = cents(max((camp.spent or 0) - amount, 0))
        sub.earned = 0.0
    return amount


def _camp_aggs():
    """Clips y vistas de cada campaña por estado, en UNA consulta (y una sola vez por página).
    Antes se cargaban todos los clips de todas las campañas para sumarlos uno a uno."""
    def load():
        out = {}
        q = (db.session.query(Submission.campaign_id, Submission.status, db.func.count(Submission.id),
                              db.func.coalesce(db.func.sum(Submission.views), 0))
             .filter(Submission.status.in_(("aprobado", "pendiente")))
             .group_by(Submission.campaign_id, Submission.status))
        for cid, st, n, v in q:
            out.setdefault(cid, {})[st] = (int(n), int(v or 0))
        return out
    return ttl_cache("camp_aggs", 30, load)


def campaign_stats(camp):
    ag = _camp_aggs().get(camp.id, {})
    clips, views = ag.get("aprobado", (0, 0))
    pending = ag.get("pendiente", (0, 0))[0]
    spent = cents(camp.spent)
    pct = min(100, round(spent / camp.budget * 100)) if camp.budget else 100
    return {
        "spent": spent,
        "remaining": camp.remaining,
        "pct": pct,
        "left_pct": 0 if camp.exhausted else max(0, 100 - pct),
        "views": views,
        "clips": clips,
        "pending": pending,
        "exhausted": camp.exhausted,
        "effective_cpm": cents(spent / (views or 1) * 1_000_000) if clips else 0,
    }


METRICS = ("views", "likes", "comments", "shares")


def _no_dips(vals):
    """Serie diaria sin días negativos y con la misma suma. Si la red corrige a la baja, lo que sobra se quita de los días
    anteriores: antes se tiraba, y el total salía más alto que la suma de las redes y las cuentas (22 dic, auditoría)."""
    out, owed = list(vals), 0
    for i in range(len(out) - 1, -1, -1):
        v = out[i] + owed
        out[i], owed = max(0, v), min(0, v)
    return out


def campaign_analytics(camp, max_days=730, split=False):
    """Estadísticas de una campaña para el panel: totales, por red y la evolución día a día de cada métrica.
    Los días sin lectura arrastran la última conocida. Si un clip no tiene historial de me gusta / comentarios /
    compartidos (se empezaron a guardar después), se estiman en proporción a sus vistas de ese momento.
    Solo se leen las columnas necesarias y cada lectura suma su diferencia en su día (no se recorre clip × día).
    split=True (informe del cliente) añade `acc_daily`: las cuatro métricas por día de cada cuenta, {(red, cuenta): [4 listas]}."""
    subs = (db.session.query(Submission.id, Submission.created_at, Submission.platform, Submission.views,
                             Submission.likes, Submission.comments, Submission.shares, Submission.posted_at, Submission.author)
            .filter(Submission.campaign_id == camp.id, Submission.status == "aprobado").all())
    cur = {s.id: (s.views or 0, s.likes or 0, s.comments or 0, s.shares or 0) for s in subs}
    totals = {m: sum(v[k] for v in cur.values()) for k, m in enumerate(METRICS)}
    spent = cents(camp.spent)
    by_platform = [{"key": p, "name": PLATFORMS[p],
                    "views": sum(s.views or 0 for s in subs if s.platform == p),
                    "posts": sum(1 for s in subs if s.platform == p)}
                   for p in camp.platform_list + sorted(({s.platform for s in subs} | (
                       {pl for (pl,) in db.session.query(CampaignAccount.platform).filter_by(campaign_id=camp.id).distinct()}
                       if camp.status == DIST_STATUS else set())) - set(camp.platform_list))
                   if p in PLATFORMS]                 # también la red de un clip aunque no esté en la lista (Facebook en un plan)
    out = {"totals": totals, "spent": spent, "posts": len(subs),
           "ecpm": spent / totals["views"] * 1000 if totals["views"] else 0,
           "cpm": (camp.rate or 0) / 1000,
           "engagement": (totals["likes"] + totals["comments"] + totals["shares"]) / totals["views"] * 100 if totals["views"] else 0,
           "by_platform": by_platform, "series": None}
    if not subs:                                     # sin clips: la gráfica a cero, con sus fechas (como en Mis clips)
        today = datetime.utcnow().date()
        days = [today - timedelta(days=i) for i in range(min(30, max_days) - 1, -1, -1)]
        zero = {m: [0] * len(days) for m in METRICS}
        out["series"] = {"labels": [d.isoformat() for d in days], "cumulative": zero, "daily": {m: list(v) for m, v in zero.items()}}
        return out
    now = datetime.utcnow()
    today = now.date()
    # Un clip que se lee por primera vez días después de publicarse (vídeos de antes en un plan, o enviado tarde): lo
    # que ya tenía se pone en su día de publicación, no todo de golpe en el día de la primera lectura (2 dic, Fixcal).
    posted = {s.id: s.posted_at for s in subs if s.posted_at and s.posted_at < s.created_at - timedelta(days=1)}
    first_day = min(min(s.created_at.date(), posted[s.id].date() if s.id in posted else s.created_at.date()) for s in subs)
    # toda la historia (el selector de fechas de la gráfica elige el periodo; por defecto 30 días), como poco 7 días
    start = max(min(first_day, today - timedelta(days=6)), today - timedelta(days=max_days - 1))
    n = (today - start).days + 1
    diff = [[0] * n for _ in METRICS]
    net_of = {s.id: s.platform for s in subs}
    net_diff = {p: [0] * n for p in set(net_of.values())}   # visitas de cada red por día (informe del cliente)
    acc_of = {s.id: (s.platform, (s.author or "").lower()) for s in subs} if split else {}
    acc_diff = {k: [[0] * n for _ in METRICS] for k in set(acc_of.values())}
    last = {s.id: [0, 0, 0, 0] for s in subs}
    seen = set()

    def put(sid, when, vals):
        if sid not in seen:
            seen.add(sid)
            p = posted.get(sid)
            if p and p.date() < when.date():
                when = p
        i = (when.date() - start).days
        if i >= n:                                   # una lectura «del futuro»: no entra en ningún día
            return
        i = max(i, 0)
        prev = last[sid]
        for k in range(4):
            d = vals[k] - prev[k]
            if d:
                diff[k][i] += d
                if k == 0:
                    net_diff[net_of[sid]][i] += d
                if split:
                    acc_diff[acc_of[sid]][k][i] += d
        last[sid] = vals

    q = (db.session.query(ViewSnapshot.submission_id, ViewSnapshot.taken_at, ViewSnapshot.views, ViewSnapshot.likes,
                          ViewSnapshot.comments, ViewSnapshot.shares)
         .join(Submission, Submission.id == ViewSnapshot.submission_id)
         .filter(Submission.campaign_id == camp.id, Submission.status == "aprobado")
         .order_by(ViewSnapshot.taken_at))
    for sid, when, v, lk, cm, sh in q:
        c = cur.get(sid)
        if c is None or when > now:
            continue
        v = v or 0
        cv = c[0]
        put(sid, when, [v,
                        lk if lk is not None else round(v * (c[1] / cv if cv else 0)),
                        cm if cm is not None else round(v * (c[2] / cv if cv else 0)),
                        sh if sh is not None else round(v * (c[3] / cv if cv else 0))])
    for sid, c in cur.items():                       # la lectura de ahora
        put(sid, now, list(c))
    cum = {}
    for k, m in enumerate(METRICS):
        run, col = 0, []
        for d in diff[k]:
            run += d
            col.append(run)
        cum[m] = col
    days = [start + timedelta(days=i) for i in range(n)]
    daily = {m: _no_dips(diff[k]) for k, m in enumerate(METRICS)}
    out["series"] = {"labels": [d.isoformat() for d in days], "cumulative": cum, "daily": daily}
    out["net_daily"] = net_diff
    out["acc_daily"] = acc_diff
    return out


CLIP_RANGES = {7: "Últimos 7 días", 14: "Últimos 14 días", 30: "Últimos 30 días", 90: "Últimos 3 meses", 180: "Últimos 6 meses",
               0: "Todo el tiempo"}
CLIP_METRICS = ("views", "likes", "comments", "shares", "earned", "sent", "approved")


def clip_period(raw, subs):
    """Periodo elegido en Mis clips (`?dias=`): un número de CLIP_RANGES o dos fechas, «2026-11-18_2026-12-02».
    Nunca empieza antes del primer clip (como poco se pueden elegir los últimos 30 días, como mucho un año)."""
    today = datetime.utcnow().date()
    first = max(min([s.created_at.date() for s in subs] + [today - timedelta(days=29)]), today - timedelta(days=364))
    out = {"first": first, "last": today, "end": today}
    try:
        a, b = sorted(datetime.strptime(x, "%Y-%m-%d").date() for x in (raw or "").split("_"))
        a, b = (min(max(d, first), today) for d in (a, b))
        return f"{a}_{b}", {**out, "start": a, "end": b}
    except ValueError:                                  # no son dos fechas: uno de los periodos de la lista
        dias = next((d for d in CLIP_RANGES if str(d) == raw), 30)
        return dias, {**out, "start": max(first, today - timedelta(days=dias - 1)) if dias else first}


def clipper_analytics(subs, days=30, start=None, end=None):
    """Panel de Mis clips: totales, evolución día a día de cada métrica y vistas por red de los clips del periodo.
    Con `end` en el pasado, las cifras son las que tenían esos clips ese día (lo mismo que enseña la gráfica)."""
    today = datetime.utcnow().date()
    past = bool(end and end < today)
    if start:
        pass
    elif days:
        start = today - timedelta(days=days - 1)
    else:
        # sin clips, «Todo» enseña los últimos 30 días (la gráfica a cero necesita fechas)
        start = max(min((s.created_at.date() for s in subs), default=today - timedelta(days=29)), today - timedelta(days=364))
    subs = [s for s in subs if s.created_at.date() >= start and not (past and s.created_at.date() > end)]
    live = [s for s in subs if s.status != "rechazado"]
    approved = [s for s in subs if s.status == "aprobado"]
    totals = {m: sum(getattr(s, m) or 0 for s in live) for m in METRICS}
    totals.update({"earned": cents(sum(s.earned or 0 for s in approved)), "sent": len(subs), "approved": len(approved)})
    by_platform = sorted(({"key": p, "name": PLATFORMS[p], "posts": sum(1 for s in subs if s.platform == p),
                           "views": sum(s.views or 0 for s in live if s.platform == p)} for p in PLATFORMS
                          if any(s.platform == p for s in subs)), key=lambda r: -r["views"])
    dates = [start + timedelta(days=i) for i in range(((end if past else today) - start).days + 1)]
    cum = {m: [0] * len(dates) for m in CLIP_METRICS}
    idx = {d: i for i, d in enumerate(dates)}
    now = datetime.utcnow()
    n = len(dates)
    last = {}
    if live:                                            # vistas, me gusta…: la última lectura de cada día (se arrastra)
        cur = {s.id: (s.views or 0, s.likes or 0, s.comments or 0, s.shares or 0) for s in live}
        last = {sid: [0, 0, 0, 0] for sid in cur}
        diff = [[0] * n for _ in METRICS]

        def put(sid, when, vals):                       # cada lectura suma su diferencia en su día (no clip × día)
            i = (when.date() - start).days
            if i >= n:
                return
            i = max(i, 0)
            prev = last[sid]
            for k in range(4):
                d = vals[k] - prev[k]
                if d:
                    diff[k][i] += d
            last[sid] = vals
        ids = list(cur)
        for a in range(0, len(ids), 500):
            for sid, when, v, lk, cm, sh in (db.session.query(ViewSnapshot.submission_id, ViewSnapshot.taken_at, ViewSnapshot.views,
                                                              ViewSnapshot.likes, ViewSnapshot.comments, ViewSnapshot.shares)
                                             .filter(ViewSnapshot.submission_id.in_(ids[a:a + 500])).order_by(ViewSnapshot.taken_at)):
                if when > now:
                    continue
                c = cur[sid]
                v = v or 0
                cv = c[0]
                put(sid, when, [v, lk if lk is not None else round(v * (c[1] / cv if cv else 0)),
                                cm if cm is not None else round(v * (c[2] / cv if cv else 0)),
                                sh if sh is not None else round(v * (c[3] / cv if cv else 0))])
        for sid, c in cur.items():
            put(sid, now, list(c))
        for k, m in enumerate(METRICS):
            run = 0
            for i2 in range(n):
                run += diff[k][i2]
                cum[m][i2] = run
    def add_from(day, metric, amount):                  # suma desde ese día en adelante
        i = idx.get(max(day, start))
        if i is None:
            return
        for k in range(i, len(dates)):
            cum[metric][k] += amount
    for s in subs:
        add_from(s.created_at.date(), "sent", 1)
    for s in approved:
        when = (s.reviewed_at or s.created_at).date()
        add_from(when, "approved", 1)
        add_from(when, "earned", float(s.earned or 0))
    cum["earned"] = [round(v, 2) for v in cum["earned"]]
    daily = {m: [max(0, round(cum[m][i] - (cum[m][i - 1] if i else 0), 2)) for i in range(len(dates))] for m in CLIP_METRICS}
    if past:
        totals = {m: cum[m][-1] for m in CLIP_METRICS}
        for r in by_platform:
            r["views"] = sum(last[s.id][0] for s in live if s.platform == r["key"])
        by_platform.sort(key=lambda r: -r["views"])
    return {"totals": totals, "by_platform": by_platform,
            "series": {"labels": [d.isoformat() for d in dates], "cumulative": cum, "daily": daily}}


def own_subs(user):
    """Clips del usuario como clipper, sin los de los planes de distribución: esas cuentas son del cliente y se guardan a
    nombre del admin que las añade (26 nov: los clips de un plan salían en «Mis clips» del admin como si fueran suyos)."""
    return [s for s in user.submissions if s.campaign.status != DIST_STATUS]


def user_money(user):
    """Disponible = ganado en clips aprobados de campañas ya cerradas − retirado.
    En curso = ganado en campañas que siguen abiertas (se libera al cerrarse). Pendiente = clips en revisión."""
    earned_rows, live_rows, pending_rows = [], [], []
    for s in user.submissions:
        if s.status == "aprobado":
            (earned_rows if s.campaign.status == "finalizada" else live_rows).append((s, cents(s.earned)))
        elif s.status == "pendiente":
            pending_rows.append((s, min(raw_earning(s, s.campaign), s.campaign.remaining)))
    closed = cents(sum(a for _, a in earned_rows))
    live = cents(sum(a for _, a in live_rows))
    earned = cents(closed + live)
    withdrawn = cents(sum(p.amount for p in user.payouts if p.status in PAYOUT_OPEN + ("pagado",)))
    paid = cents(sum(p.amount for p in user.payouts if p.status == "pagado"))
    balance = cents(closed - withdrawn)
    # Saldo por creador: cada creador paga desde su Whop lo que se ganó en SUS campañas
    by_creator, on_cr = {}, creators_on()
    for s_, a in earned_rows:
        k = s_.campaign.creator_id if on_cr else None
        by_creator[k] = by_creator.get(k, 0) + a
    for p in user.payouts:
        if p.status in PAYOUT_OPEN + ("pagado",):
            k = p.creator_id if on_cr else None
            by_creator[k] = by_creator.get(k, 0) - p.amount
    by_creator = {k: cents(v) for k, v in by_creator.items() if cents(v) >= CENT}
    return {
        "by_creator": by_creator,
        "earned": earned,
        "live": live,
        "pending": cents(sum(a for _, a in pending_rows)),
        "available": max(balance, 0.0),
        "debt": max(-balance, 0.0),
        "paid": paid,
        "open_payout": next((p for p in user.payouts if p.status in PAYOUT_OPEN), None),
        "earned_rows": sorted(earned_rows, key=lambda r: r[0].created_at, reverse=True),
        "live_rows": sorted(live_rows, key=lambda r: r[0].created_at, reverse=True),
        "pending_rows": sorted(pending_rows, key=lambda r: r[0].created_at, reverse=True),
    }


# ---------------------------------------------------------------- antifraude
def handle_owner(platform, handle, exclude_user_id=None):
    """Devuelve el usuario que tiene vinculada esa cuenta (o None)."""
    if not handle:
        return None
    col = getattr(User, f"{platform}_handles")
    for u in User.query.filter(col.ilike(f"%{handle}%")).all():
        if u.id != exclude_user_id and handle in u.handles(platform):
            return u
    return None


def check_author(sub):
    """Marca el clip si el autor del vídeo no es una cuenta del clipper."""
    sub.drop_flag("cuenta_no_declarada")
    sub.drop_flag("cuenta_de_otro")
    if not sub.author:
        return
    if sub.author in sub.user.handles(sub.platform):
        return
    owner = handle_owner(sub.platform, sub.author, exclude_user_id=sub.user_id)
    sub.add_flag("cuenta_de_otro" if owner else "cuenta_no_declarada")


def profile_url(platform, handle):
    return {"tiktok": f"https://www.tiktok.com/@{handle}", "instagram": f"https://www.instagram.com/{handle}/",
            "youtube": f"https://www.youtube.com/@{handle}", "facebook": f"https://www.facebook.com/{handle}"}[platform]


def account_verified(sub):
    """¿El clip viene de una cuenta aceptada por el equipo en esta campaña?
    Auditoría 24 nov: si aún no sabemos de qué cuenta es el vídeo (Instagram o YouTube enviados a mano, antes de la
    primera lectura), NO cuenta como verificado. Antes bastaba con tener alguna cuenta aceptada, y así se podía enviar y
    aprobar el vídeo viral de otra persona y cobrarlo."""
    if not sub.author:
        return False
    ok = {a.handle for a in campaign_accounts(sub.user_id, sub.campaign_id, "aceptada", sub.platform)}
    return sub.author in ok


def check_growth(sub, new_views, likes):
    last = (ViewSnapshot.query.filter_by(submission_id=sub.id)
            .order_by(ViewSnapshot.taken_at.desc()).first())
    if last:
        hours = (datetime.utcnow() - last.taken_at).total_seconds() / 3600
        gained = new_views - last.views
        if hours <= 24 and gained >= 100_000 and gained >= 4 * max(last.views, 1):
            sub.add_flag("subida_rapida")
    if likes is not None and new_views >= 20_000 and likes / new_views < 0.003:
        sub.add_flag("pocos_likes")
    else:
        sub.drop_flag("pocos_likes")


# ---------------------------------------------------------------- actualizar vistas
_refresh_lock = GlobalLock(731902)       # un solo recuento de vistas a la vez, aunque haya varios procesos


DEMO_DOMAIN = "@demo.clipprofit.app"     # los clippers de demostración tienen este correo (no existe)


def is_demo(user):
    return bool(user and (user.email or "").endswith(DEMO_DOMAIN))


# Cada cuánto se leen las vistas de un clip según su edad (12 dic, Mustapha: «gasta mucho»): (edad hasta N días, cada M días).
# Casi todas las vistas llegan los primeros días; luego el clip apenas crece y leerlo a diario es tirar dinero.
READ_TIERS = ((3, 0), (7, 2), (30, 4))   # 0: siempre (también al pulsar «Actualizar vistas ahora»)
READ_STOP_DAYS = 30                       # 12 dic, Mustapha: los clips de más de 30 días dejan de leerse (se quedan con sus vistas)
READ_OLDEST_EVERY = 7                     # (sin uso mientras READ_STOP_DAYS corte antes)
READ_STALLED_MAX = 14                     # si en la última lectura no subió nada, el doble de espera (como mucho 14 días)
APIFY_DAILY_MAX = int(os.environ.get("APIFY_DAILY_MAX", "800"))     # resultados de Apify al día como mucho (0 = sin tope)


def _drop(objs):
    """Suelta de la memoria una tanda de clips ya guardada (con decenas de miles, no caben todos a la vez)."""
    for o in objs:
        try:
            db.session.expunge(o)
        except Exception:  # noqa: BLE001
            pass


def read_every(sub, now):
    """Días entre lecturas de un clip: los nuevos cada día y cuanto más viejo, más espaciado; parado, el doble."""
    age = now - (sub.posted_at or sub.created_at or now)
    every = READ_OLDEST_EVERY
    for upto, n in READ_TIERS:
        if age < timedelta(days=upto):
            every = n
            break
    upd, chk = getattr(sub, "views_updated_at", None), sub.checked_at
    if every > 1 and chk and (upd is None or upd < chk - timedelta(hours=1)):   # la última lectura no subió las vistas
        every = min(every * 2, READ_STALLED_MAX)
    return every


def read_due(sub, now):
    """¿Toca leer hoy las vistas de este clip? Nunca leído, siempre; con más de 30 días, ya no; si no, según `read_every`."""
    if not sub.checked_at:
        return True                                   # nunca leído: una vez, aunque sea viejo
    if READ_STOP_DAYS and now - (sub.posted_at or sub.created_at or now) >= timedelta(days=READ_STOP_DAYS):
        return False
    return now - sub.checked_at >= timedelta(days=read_every(sub, now)) - timedelta(hours=6)


def apify_daily_max():
    try:
        return int(get_setting("apify_daily_max", "") or APIFY_DAILY_MAX)
    except ValueError:
        return APIFY_DAILY_MAX


def apify_used_today():
    try:
        st = json.loads(get_setting("apify_day", "") or "{}")
    except ValueError:
        st = {}
    return int(st.get("n", 0)) if st.get("day") == _local().strftime("%Y-%m-%d") else 0


def apify_left():
    """Resultados de Apify que quedan hoy antes del tope (cada resultado cuesta dinero). Sin tope: muchos."""
    top = apify_daily_max()
    return 10 ** 9 if top <= 0 else max(0, top - apify_used_today())


def is_fake(obj):
    """Clip o cuenta inventados: de un clipper de demostración o de la demo personal del admin. Nunca se leen en Apify."""
    return bool(getattr(obj, "my_demo", False)) or is_demo(getattr(obj, "user", None))


def apply_reading(sub, info, now):
    """Guarda una lectura de Apify en el clip: vistas, likes, autor, historial y avisos."""
    views = info["views"] if isinstance(info, dict) else int(info)
    likes = info.get("likes") if isinstance(info, dict) else None
    author = info.get("author") if isinstance(info, dict) else ""
    comments = info.get("comments") if isinstance(info, dict) else None
    shares = info.get("shares") if isinstance(info, dict) else None
    posted = info.get("posted_at") if isinstance(info, dict) else None
    if isinstance(info, dict) and info.get("video_url") and (sub.platform != "tiktok" or "apify" in str(info["video_url"])):
        sub.media_url = str(info["video_url"])[:1000]       # el enlace directo de TikTok pide cookies: solo vale el de Apify
    if isinstance(info, dict) and info.get("thumb"):
        sub.thumb_url = str(info["thumb"])[:1000]
        if not sub.thumb_ok:                                   # la portada se guarda una vez, al llegar (luego caduca)
            keep_image(sub, "thumb", sub.thumb_url, (240, 320))
    if isinstance(info, dict) and info.get("caption") and not sub.caption:
        sub.caption = str(info["caption"])[:300]
    if isinstance(info, dict) and info.get("avatar") and (author or sub.author):   # foto de la cuenta, también al leer vistas
        h = viewcounter.clean_handle(author or sub.author)
        acc = CampaignAccount.query.filter_by(campaign_id=sub.campaign_id, platform=sub.platform, handle=h).first()
        if acc and (acc.avatar_url != info["avatar"] or not acc.avatar_ok):
            acc.avatar_url = str(info["avatar"])[:1000]
            keep_image(acc, "avatar", acc.avatar_url, (96, 96))
    sub.checked_at = now
    sub.views_error = ""
    if posted and not sub.posted_at:
        sub.posted_at = posted
    if author:
        sub.author = author
    engaged = any(v is not None and v != getattr(sub, k) for k, v in (("likes", likes), ("comments", comments), ("shares", shares)))
    if likes is not None:
        sub.likes = likes
    if comments is not None:
        sub.comments = comments
    if shares is not None:
        sub.shares = shares
    check_author(sub)
    if views > (sub.views or 0):
        check_growth(sub, views, likes)
        sub.views = views
        sub.views_updated_at = now
    elif likes is not None:
        check_growth(sub, sub.views or 0, likes)
    if views > 0 and (sub.views_updated_at == now or engaged):     # historial para las gráficas
        db.session.add(ViewSnapshot(submission_id=sub.id, views=sub.views or 0, likes=sub.likes,
                                    comments=sub.comments, shares=sub.shares, taken_at=now))


def refresh_views(only=None):
    """Pide a Apify las vistas de los clips recientes de campañas activas y reparte el dinero.
    `only`: una sola red («Actualizar» de esa red en el Panel técnico, 3 dic); por defecto, todas."""
    if not _refresh_lock.acquire():
        return "Ya hay una actualización en marcha."
    try:
        try:                                      # primero, los clips nuevos que haya en los perfiles de los clippers
            discover_clips(only=only)
        except Exception:  # noqa: BLE001
            db.session.rollback()
            log.exception("Fallo buscando clips nuevos en los perfiles")
        q = (Submission.query.join(Campaign)
             .filter(Campaign.status.in_(live_statuses()), Submission.status != "rechazado"))
        if only:
            q = q.filter(Submission.platform == only)
        if REFRESH_DAYS > 0:
            q = q.filter(Submission.created_at >= datetime.utcnow() - timedelta(days=REFRESH_DAYS))
        # Con decenas de miles de clips no se cargan todos a la vez: primero solo sus números, luego por tandas
        all_ids = [i for (i,) in q.with_entities(Submission.id).order_by(Submission.created_at, Submission.id)]
        apply_schedule()
        now0 = datetime.utcnow()
        todo, live_n, waiting = {p: [] for p in PLATFORMS}, 0, 0
        for a in range(0, len(all_ids), 1000):
            page = (Submission.query.options(joinedload(Submission.user), joinedload(Submission.campaign))
                    .filter(Submission.id.in_(all_ids[a:a + 1000])).all())
            for s in page:
                if is_fake(s) or not (s.campaign.status == DIST_STATUS
                                      or (not s.campaign.exhausted and not earn_window_closed(s, now0))):
                    continue
                live_n += 1
                if s.id in _api_fresh:                    # ya lo leyó hoy la API oficial o el perfil (gratis)
                    continue
                if not read_due(s, now0):                 # clip antiguo: no toca hoy
                    waiting += 1
                    continue
                todo.setdefault(s.platform, []).append((s.checked_at or datetime.min, s.id))
            _drop(page)
        read, errors, deferred = 0, [], 0
        for platform in PLATFORMS:
            ids = [i for _, i in sorted(todo.get(platform, []))]      # primero los que llevan más tiempo sin leerse
            if api_mode() != "off" and ids:               # clips de cuentas conectadas: por la API; el resto, a Apify
                rest = []
                for a in range(0, len(ids), 500):
                    objs = Submission.query.filter(Submission.id.in_(ids[a:a + 500])).all()
                    rest += [s.id for s in api_refresh(platform, objs)]
                    read += sum(1 for s in objs if s.id in _api_fresh)
                    db.session.commit()
                    _drop(objs)
                keep = set(rest)
                ids = [i for i in ids if i in keep]
            if ids and platform in viewcounter.YTDLP_PLATFORMS:   # TikTok y YouTube: primero gratis con yt-dlp, vídeo a vídeo
                ids, n_yt = ytdlp_read_clips(platform, ids)
                read += n_yt
            if api_mode() == "solo":
                ids = []                                  # modo «solo APIs»: no se gasta nada en Apify
            for a in range(0, len(ids), 50):
                left = apify_left()
                take = ids[a:a + min(50, left)] if left > 0 else []
                if not take:                              # tope diario de Apify: lo que falta, mañana (los más atrasados primero)
                    deferred += len(ids) - a
                    break
                chunk = Submission.query.filter(Submission.id.in_(take)).all()
                try:
                    found = viewcounter.fetch_views(platform, list(dict.fromkeys(s.url for s in chunk)))   # sin repetir (planes)
                except Exception as exc:  # noqa: BLE001
                    log.exception("Error de Apify (%s)", platform)
                    errors.append(f"{PLATFORMS[platform]}: {exc}")
                    for s in chunk:
                        s.views_error = "Error al consultar Apify"
                    db.session.commit()
                    _drop(chunk)
                    continue
                now = datetime.utcnow()
                for s in chunk:
                    info = found.get(vid_of(s.video_key))
                    if info is None:
                        s.checked_at = now
                        s.views_error = "No se pudieron leer las vistas (¿vídeo borrado o privado?)"
                    else:
                        apply_reading(s, info, now)
                        read += 1
                db.session.commit()
                _drop(chunk)
                if len(take) < len(ids[a:a + 50]):        # el tope cortó esta tanda
                    deferred += len(ids) - a - len(take)
                    break
        set_setting("apify_deferred", json.dumps({"day": _local().strftime("%Y-%m-%d"), "n": deferred}))
        # Reparto del dinero por orden de envío, hasta agotar cada presupuesto
        assigned = 0.0
        auto = {"aprobado": 0, "rechazado": 0}
        pend = (Submission.query.join(Campaign)
                .filter(Campaign.status == "activa", Submission.status == "pendiente").all())
        near_on = auto_on("minimo_cerca")
        for s in pend:                                   # reglas automáticas (también caduca lo que no llegó al mínimo)
            if not s.review_since and reached_min(s):
                s.review_since = datetime.utcnow()
            if is_fake(s):
                continue
            if near_on and not s.review_since:
                near_min_notice(s)
            r = auto_review(s)
            if r:
                auto[r] += 1
        db.session.commit()
        _drop(pend)
        ok_ids = [i for (i,) in q.with_entities(Submission.id).filter(Submission.status == "aprobado")
                  .order_by(Submission.created_at, Submission.id)]
        for a in range(0, len(ok_ids), 1000):             # por tandas, en el mismo orden de envío
            page = (Submission.query.options(joinedload(Submission.user), joinedload(Submission.campaign))
                    .filter(Submission.id.in_(ok_ids[a:a + 1000])).all())
            for s in sorted(page, key=lambda s: (s.created_at, s.id)):
                if is_fake(s) or s.campaign.status != "activa" and s.campaign.status != DIST_STATUS:
                    continue
                if s.campaign.exhausted or earn_window_closed(s, now0):
                    continue
                if cents(raw_earning(s, s.campaign) - float(s.earned or 0)) < CENT:
                    continue                              # ya tiene lo que le toca: sin tocar el presupuesto
                assigned += accrue(s)
            db.session.commit()
            _drop(page)
        subs_n = live_n
        db.session.commit()
        budget_alerts()
        try:
            copy_review_videos()
        except Exception:  # noqa: BLE001
            log.exception("Fallo copiando vídeos a Bunny")
        what = "clips" if CLIPPERS_ON else "vídeos"
        msg = f"Vistas leídas en {read + len(_api_fresh)} de {subs_n} {what}" + (f" · {money(assigned)} repartidos." if CLIPPERS_ON else ".")
        if waiting:
            msg += f" {waiting} {what} antiguos no tocaban hoy."
        if deferred:
            msg += f" Tope diario de Apify: {deferred} {what} se leerán mañana."
        if auto["aprobado"] or auto["rechazado"]:
            msg += f" Automático: {auto['aprobado']} aprobados, {auto['rechazado']} rechazados."
        if errors:
            msg += " Errores: " + " | ".join(errors)
        log.info(msg)
        _ttl.clear()                                   # cifras nuevas: fuera lo guardado (ranking, totales de campaña…)
        plans_warm()
        set_setting("last_refresh", datetime.utcnow().strftime("%d/%m/%Y %H:%M") + " UTC · " + msg)
        set_setting("last_refresh_at", datetime.utcnow().isoformat())   # el reloj interno cuenta desde aquí
        return msg
    except Exception:  # noqa: BLE001
        db.session.rollback()
        log.exception("Fallo actualizando vistas")
        set_setting("last_refresh", datetime.utcnow().strftime("%d/%m/%Y %H:%M") + " UTC · Error inesperado, revisa los logs de Railway.")
        raise
    finally:
        _refresh_lock.release()


def apply_schedule():
    """Cierra las campañas cuya fecha de fin ya pasó."""
    now = datetime.utcnow()
    closed = 0
    for c in []:                                       # (opción de fecha de fin quitada)
        close_campaign(c)
        audit("campaña_cerrada_fecha", f"#{c.id} {c.song}")
        closed += 1
    if closed:
        db.session.commit()
    return closed


def budget_alerts():
    """Aviso al móvil cuando a una campaña le queda el 20 % del presupuesto (una vez)."""
    for c in Campaign.query.filter_by(status="activa", low_alert_sent=False).all():
        if c.low_budget:
            c.low_alert_sent = True
            if auto_on("presupuesto_bajo"):
                for (uid,) in db.session.query(CampaignMember.user_id).filter_by(campaign_id=c.id, status="aceptada").all():
                    notify_user(uid, "presupuesto_bajo", f"A {c.song} le queda poco dinero",
                                f"Quedan {money(c.remaining, 0)} por repartir. Sube tus clips ya para no quedarte fuera.",
                                f"/campana/{c.id}", camp_id=c.id)
            db.session.commit()
            notify_phone(f"💸 A «{c.song}» le queda poco presupuesto",
                         f"Quedan {money(c.remaining)} de {money(c.budget)}. Añade más si quieres que siga.",
                         url_for("admin_campaign", cid=c.id) if has_request_context() else "", tags="money_with_wings")


VIDEO_KEEP_DAYS = int(os.environ.get("VIDEO_KEEP_DAYS", "7"))   # días que se guarda la copia tras revisar el clip


def copy_review_videos(limit=30):
    """Copia a Bunny el vídeo de los clips que esperan revisión, para verlos en el panel aunque la red falle.
    Y borra las copias de los clips revisados hace más de VIDEO_KEEP_DAYS días."""
    if not bunny_ready():
        return 0
    now = datetime.utcnow()
    old = (Submission.query.filter(Submission.video_guid != "", Submission.status != "pendiente",
                                   Submission.reviewed_at.isnot(None),
                                   Submission.reviewed_at < now - timedelta(days=VIDEO_KEEP_DAYS)).limit(200).all())
    for s_ in old:
        try:
            bunny_call("DELETE", f"/videos/{s_.video_guid}")
        except requests.RequestException:
            continue
        s_.video_guid, s_.video_status = "", "borrado"
    old_stats = (Submission.query.join(Campaign).filter(Submission.stats_guid != "", Campaign.status == "finalizada",
                                                       Campaign.ended_at.isnot(None),
                                                       Campaign.ended_at < now - timedelta(days=90)).limit(200).all())
    for s_ in old_stats:                        # vídeos de estadísticas: se borran a los 90 días de cerrar la campaña
        try:
            bunny_call("DELETE", f"/videos/{s_.stats_guid}")
        except requests.RequestException:
            continue
        s_.stats_guid = ""
    db.session.commit()
    return copy_videos_now()[0]


def bunny_test():
    """(ok, mensaje): comprueba que las variables llegan y que la clave de Bunny funciona."""
    if not BUNNY_LIBRARY_ID or not BUNNY_API_KEY:
        falta = [n for n, v in (("BUNNY_LIBRARY_ID", BUNNY_LIBRARY_ID), ("BUNNY_API_KEY", BUNNY_API_KEY)) if not v]
        return False, "Falta en Railway: " + ", ".join(falta)
    try:
        ok, code, data = bunny_call("GET", "/videos", params={"page": 1, "itemsPerPage": 1})
    except requests.RequestException as e:
        return False, f"No se pudo conectar con Bunny: {e.__class__.__name__}"
    if code == 401:
        return False, "Bunny rechaza la clave (401): revisa BUNNY_API_KEY (es la clave de la librería, pestaña API)"
    if code == 404:
        return False, "Bunny no encuentra la librería (404): revisa BUNNY_LIBRARY_ID"
    if not ok:
        return False, f"Bunny respondió {code}"
    return True, f"Conexión correcta · {data.get('totalItems', 0)} vídeos en la librería"


def copy_candidates(ids=None):
    q = Submission.query.filter(Submission.status == "pendiente", Submission.video_guid == "",
                                Submission.platform.in_(("tiktok", "instagram")))
    if ids:
        q = q.filter(Submission.id.in_(ids))
    else:
        q = q.filter(Submission.video_tries < 3)
    subs = q.options(joinedload(Submission.user), joinedload(Submission.campaign)).order_by(Submission.created_at).all()
    return [s_ for s_ in subs if not is_fake(s_) and clip_stage(s_) != "contando"]       # (antes: 2 consultas por clip)


def poll_bunny_copies():
    """Mira en Bunny si las copias que se están subiendo ya están listas."""
    if not bunny_ready():
        return
    for s_ in Submission.query.filter(Submission.video_status == "subiendo").limit(100).all():
        try:
            ok, code, data = bunny_call("GET", f"/videos/{s_.video_guid}")
        except requests.RequestException:
            continue
        if ok:
            st = data.get("status")
            s_.video_status = {4: "listo", 5: "error", 6: "error"}.get(st, "subiendo")
            if s_.video_status == "error":
                s_.video_error = "Bunny no pudo procesar el vídeo"
        elif code == 404:
            s_.video_guid, s_.video_status, s_.video_error = "", "error", "El vídeo ya no está en Bunny"
    db.session.commit()


def _bunny_upload(s_, content):
    """Sube un vídeo ya descargado a Bunny y deja el clip en «subiendo»."""
    if len(content) < 10_000 or len(content) > 300 * 1024 * 1024:
        raise RuntimeError(f"la descarga no parece un vídeo ({len(content)} bytes)")
    ok, code, data = bunny_call("POST", "/videos", json={"title": f"Clip {s_.id} · {s_.campaign.song}"[:200]})
    if not ok or not data.get("guid"):
        raise RuntimeError(f"Bunny no dejó crear el vídeo ({code})")
    guid = data["guid"]
    up = requests.put(f"https://video.bunnycdn.com/library/{BUNNY_LIBRARY_ID}/videos/{guid}", data=content,
                      headers={"AccessKey": BUNNY_API_KEY, "Content-Type": "application/octet-stream"}, timeout=180)
    if up.status_code >= 300:
        raise RuntimeError(f"la subida a Bunny dio {up.status_code}")
    s_.video_guid, s_.video_status, s_.video_error = guid, "subiendo", ""


def copy_videos_now(ids=None, limit=30):
    """Copia a Bunny los clips que ya están en revisión, de uno en uno (descargar → subir → soltar la memoria).
    Devuelve (copiados, [(clip, resultado)])."""
    if not bunny_ready():
        return 0, []
    todo = copy_candidates(ids)[:limit]
    report, done, later = [], 0, []
    OK = "copiado: Bunny lo está procesando (1–3 min)"

    def fail(s_, msg):
        s_.video_status, s_.video_error = "error", str(msg)[:300]
        s_.media_url = ""                            # la próxima vez se pide un enlace nuevo
        report.append((s_, s_.video_error))

    # 1) TikTok con yt-dlp (gratis): cada vídeo se sube nada más descargarlo; nunca hay más de uno en memoria
    for s_ in todo:
        if not (s_.platform == "tiktok" and search_engine() == "ytdlp"):
            later.append(s_)
            continue
        try:
            content = viewcounter.ytdlp_download(s_.url)
        except Exception as e:  # noqa: BLE001
            log.warning("yt-dlp no pudo descargar el clip %s: %s", s_.id, e)
            later.append(s_)                         # este, por Apify
            continue
        s_.video_tries = (s_.video_tries or 0) + 1
        try:
            _bunny_upload(s_, content)
            done += 1
            report.append((s_, OK))
        except Exception as e:  # noqa: BLE001
            log.warning("No se pudo copiar el vídeo del clip %s: %s", s_.id, e)
            fail(s_, e)
        del content
        db.session.commit()
    # 2) El resto (Instagram, y los TikTok que yt-dlp no pudo): con el enlace de descarga de Apify
    tiktok = [s_ for s_ in later if s_.platform == "tiktok" and "apify" not in (s_.media_url or "")]
    if tiktok and api_mode() == "solo":              # sin Apify no hay enlace de descarga de TikTok
        for s_ in tiktok:
            report.append((s_, "sin copiar: en modo «solo APIs» no se puede descargar de TikTok"))
        later = [s_ for s_ in later if s_ not in tiktok]
        tiktok = []
    if tiktok:
        try:
            links = viewcounter.fetch_download_urls("tiktok", [s_.url for s_ in tiktok])
        except Exception as e:  # noqa: BLE001
            log.warning("Apify no dio los vídeos de TikTok: %s", e)
            links = {}
            for s_ in tiktok:
                s_.video_error = f"Apify falló al pedir la descarga: {e}"[:300]
        for s_ in tiktok:
            s_.media_url = (links.get(vid_of(s_.video_key)) or "")[:1000]
    for s_ in later:
        s_.video_tries = (s_.video_tries or 0) + 1
        if not s_.media_url:
            s_.video_status = "error"
            s_.video_error = (s_.video_error if (s_.video_error or "").startswith("Apify") else
                              "Apify no guardó el vídeo (no devolvió mediaUrls): vídeo privado, borrado o Apify no pudo descargarlo")[:300]
            report.append((s_, s_.video_error))
            db.session.commit()
            continue
        try:
            r = viewcounter.download_video(s_.media_url)
            if r.status_code >= 400:
                raise RuntimeError(f"la descarga del vídeo dio {r.status_code} desde {urlparse(s_.media_url).netloc}")
            _bunny_upload(s_, r.content)
            done += 1
            report.append((s_, OK))
        except Exception as e:  # noqa: BLE001
            log.warning("No se pudo copiar el vídeo del clip %s: %s", s_.id, e)
            fail(s_, e)
        r = None
        db.session.commit()
    poll_bunny_copies()
    return done, report


_bunny_lock = GlobalLock(731903)         # una sola copia de vídeos a la vez


def copy_videos_background(limit=15):
    """«Copiar vídeos ahora» sin bloquear la web: corre aparte y deja el informe en el ajuste bunny_report."""
    def run():
        with app.app_context():
            if not _bunny_lock.acquire():
                return
            try:
                set_setting("bunny_report", json.dumps({"running": True, "at": datetime.utcnow().isoformat(timespec="seconds")}))
                db.session.commit()
                done, rep_ = copy_videos_now(limit=limit)
                rows = [[s_.id, f"{s_.campaign.song} · {PLATFORMS.get(s_.platform, s_.platform)}", r] for s_, r in rep_][:15]
                set_setting("bunny_report", json.dumps({"running": False, "done": done, "rows": rows,
                                                        "at": datetime.utcnow().isoformat(timespec="seconds")}))
                db.session.commit()
            except Exception:  # noqa: BLE001
                db.session.rollback()
                log.exception("Fallo copiando vídeos a Bunny en segundo plano")
                set_setting("bunny_report", json.dumps({"running": False, "error": "La copia falló: revisa los logs.",
                                                        "at": datetime.utcnow().isoformat(timespec="seconds")}))
                db.session.commit()
            finally:
                _bunny_lock.release()
    threading.Thread(target=run, daemon=True, name="bunny-copy").start()


def bunny_report():
    try:
        rep_ = json.loads(get_setting("bunny_report", "") or "null")
    except ValueError:
        return None
    if rep_ and rep_.get("running"):                 # si lleva más de 20 min «en marcha», es que se cortó
        try:
            if datetime.utcnow() - datetime.fromisoformat(rep_["at"]) > timedelta(minutes=20):
                rep_ = {"running": False, "error": "La copia se interrumpió. Vuelve a pulsar el botón.", "at": rep_["at"]}
        except (KeyError, ValueError):
            pass
    return rep_


def clip_player(sub):
    """Reproductor del clip en la revisión: la copia propia (Bunny) si ya está lista; si no, el de la red."""
    if sub.video_guid and sub.video_status == "listo" and BUNNY_LIBRARY_ID:
        return f"https://iframe.mediadelivery.net/embed/{BUNNY_LIBRARY_ID}/{sub.video_guid}?autoplay=false&preload=true&responsive=true", True
    return viewcounter.embed_url(sub.platform, sub.url), False


def refresh_in_background(only=None):
    def run():
        with app.app_context():
            try:
                refresh_views(only=only)
            except Exception:  # noqa: BLE001
                pass
    threading.Thread(target=run, daemon=True).start()


AUTO_PLATFORMS = ("tiktok", "instagram", "youtube")
SCAN_CHUNK = 20                         # cuentas por llamada a Apify
APP_TZ = os.environ.get("APP_TZ", "Europe/Madrid")
REMIND_HOUR = int(os.environ.get("REMIND_HOUR", "3"))       # hora (de España) del aviso «no has publicado en 24 h»


# ---------------------------------------------------------------- APIs oficiales (TikTok, Instagram, YouTube)
API_MODES = {"off": "Apagadas (todo con Apify)", "on": "Opcional: quien conecta su cuenta se lee con la API",
             "required": "Obligatoria: para verificar una cuenta hay que conectarla (Apify de respaldo)",
             "solo": "Solo APIs: sin Apify (las cuentas sin conectar no se leen)"}


def api_mode():
    m = get_setting("api_mode", "off")
    return m if m in API_MODES else "off"


def api_ready(platform):
    """¿Se puede conectar esta red? (claves puestas en Railway y las APIs encendidas)."""
    return api_mode() != "off" and official.configured(platform)


def api_required():
    return api_mode() in ("required", "solo")


def _fernet():
    from cryptography.fernet import Fernet
    import hashlib
    key = os.environ.get("TOKEN_KEY") or TOKEN_SECRET or "dev"
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(str(key).encode()).digest()))


def enc(text_):
    return _fernet().encrypt(text_.encode()).decode() if text_ else ""


def dec(text_):
    from cryptography.fernet import InvalidToken
    if not text_:
        return ""
    try:
        return _fernet().decrypt(text_.encode()).decode()
    except InvalidToken:
        return ""


def api_token_for(platform, handle):
    """Token que funciona para esa cuenta (o None)."""
    h = viewcounter.clean_handle(handle)
    if has_request_context() and request.method == "GET":
        return next((t for t in page_tokens().get((platform, h), ()) if t.status == "ok"), None) if h else None
    return (ApiToken.query.filter(ApiToken.platform == platform, db.func.lower(ApiToken.handle) == h,
                                  ApiToken.status == "ok").first() if h else None)


def page_tokens():
    """{(red, cuenta): [conexiones]}, de una vez para toda la página: Publicar preguntaba 25 veces, una por cuenta."""
    def load():
        out = {}
        for t in ApiToken.query.order_by(ApiToken.id):
            out.setdefault((t.platform, (t.handle or "").lower()), []).append(t)
        return out
    return _per_request("tokens", load)


def api_access(tok):
    """El token de acceso, renovado si está a punto de caducar."""
    if tok.expires_at and tok.expires_at - datetime.utcnow() < timedelta(days=1 if tok.platform == "instagram" else 0, minutes=10):
        r = official.refresh_token(tok.platform, dec(tok.refresh_enc), dec(tok.access_enc))
        tok.access_enc = enc(r["access"])
        if r.get("refresh"):
            tok.refresh_enc = enc(r["refresh"])
        tok.expires_at = datetime.utcnow() + timedelta(seconds=int(r.get("expires_in") or 3600))
        db.session.commit()
    return dec(tok.access_enc)


def api_failed(tok, e):
    tok.error = str(e)[:300]
    if getattr(e, "expired", False) and tok.status == "ok":
        tok.status = "caducado"
        notify_user(tok.user_id, "conexion", f"Vuelve a conectar tu {official.LABELS[tok.platform]}",
                    f"El permiso de @{tok.handle} ha caducado. Mientras tanto seguimos contando tus vistas, pero conéctala otra vez.",
                    "/admin/cuentas" if panel_user(db.session.get(User, tok.user_id)) or not CLIPPERS_ON else "/cuenta#redes")
    db.session.commit()


def api_redirect(platform):
    return (BASE_URL or request.host_url.rstrip("/")) + url_for("api_callback", platform=platform)


def api_refresh(platform, subs):
    """Lee por la API oficial las cifras de los clips de cuentas conectadas. Devuelve los que quedan para Apify."""
    if api_mode() == "off" or not subs:
        return subs
    by_tok, rest = {}, []
    for s in subs:
        tok = api_token_for(platform, s.author or "")
        if tok:
            by_tok.setdefault(tok.id, (tok, []))[1].append(s)
        else:
            rest.append(s)
    now = datetime.utcnow()
    for tok, group in by_tok.values():
        try:
            found = official.stats_by_ids(platform, api_access(tok), list(dict.fromkeys(vid_of(s.video_key) for s in group)), tok.handle)
        except official.ApiError as e:
            api_failed(tok, e)
            rest.extend(group)
            continue
        for s in group:
            info = found.get(vid_of(s.video_key))
            if info and info.get("views") is not None:
                apply_reading(s, info, now)
                _api_fresh.add(s.id)
            else:
                rest.append(s)                        # no lo encuentra la API (¿borrado?): que lo mire Apify
        tok.last_read_at = now
        db.session.commit()
    return rest


def save_audience(tok, now=None):
    """Una vez al día por cuenta conectada: audiencia de la cuenta y de sus clips recientes (lo que deje cada red)."""
    now = now or datetime.utcnow()
    if tok.audience_at and now - tok.audience_at < timedelta(hours=20):
        return 0
    subs = (Submission.query.filter(Submission.platform == tok.platform, db.func.lower(Submission.author) == tok.handle.lower(),
                                    Submission.created_at >= now - timedelta(days=30), Submission.status != "rechazado").all())
    keys = {}
    for s in subs:                                    # el mismo vídeo puede estar en varios planes (20 dic)
        keys.setdefault(vid_of(s.video_key), []).append(s)
    save_followers(tok)
    data = official.audience(tok.platform, api_access(tok), list(keys))
    n = 0
    if data.get("account"):
        AudienceStat.query.filter_by(platform=tok.platform, handle=tok.handle, submission_id=None).delete()
        db.session.add(AudienceStat(platform=tok.platform, handle=tok.handle, data=json.dumps(data["account"]), taken_at=now))
        n += 1
    for vid, d in (data.get("videos") or {}).items():
        for s in ((keys.get(vid) or []) if d else []):
            AudienceStat.query.filter_by(submission_id=s.id).delete()
            db.session.add(AudienceStat(platform=tok.platform, handle=tok.handle, submission_id=s.id, data=json.dumps(d), taken_at=now))
            n += 1
    tok.audience_at = now
    db.session.commit()
    return n


def read_audiences():
    """Después de la lectura diaria: la audiencia de todas las cuentas conectadas."""
    if api_mode() == "off":
        return 0
    n = 0
    for tok in ApiToken.query.filter_by(status="ok").all():
        try:
            n += save_audience(tok)
        except official.ApiError as e:
            api_failed(tok, e)
        except Exception:  # noqa: BLE001
            log.exception("Fallo leyendo la audiencia de @%s", tok.handle)
            db.session.rollback()
    return n


def aud_rows_of(subs):
    """(audiencias de esos vídeos, audiencias de todas las cuentas), para no preguntarlo otra vez por cada red."""
    if not subs:
        return [], []
    return (AudienceStat.query.filter(AudienceStat.submission_id.in_([s.id for s in subs])).all(),
            AudienceStat.query.filter(AudienceStat.submission_id.is_(None)).all())


def audience_for(subs, real_only=False, stats=None):
    """Audiencia media (en %) de unos clips, pesada por sus vistas. Usa la del clip y, si no hay, la de su cuenta.
    real_only: solo lo que dio la API de la red (sin los datos de demostración). stats: lo de aud_rows_of, si ya está leído."""
    if not subs:
        return {}
    ids = {s.id for s in subs}
    aud_all, acc_all = stats or aud_rows_of(subs)
    aud_rows = [r for r in aud_all if r.submission_id in ids]
    if real_only:
        aud_rows = [r for r in aud_rows if not r.demo]
    per_sub = {r.submission_id: json.loads(r.data or "{}") for r in aud_rows}
    demo_only = bool(aud_rows) and all(r.demo for r in aud_rows)      # todo lo que hay es inventado (datos de demostración)
    handles = {(s.platform, (s.author or "").lower()) for s in subs}
    acc_rows = [r for r in acc_all
                if (r.platform, r.handle.lower()) in handles and not (real_only and r.demo)]
    per_acc = {(r.platform, r.handle.lower()): json.loads(r.data or "{}") for r in acc_rows}
    acc_demo = {(r.platform, r.handle.lower()): bool(r.demo) for r in acc_rows}
    sub_demo = {r.submission_id: bool(r.demo) for r in aud_rows}
    acc = {"country": {}, "age": {}, "gender": {}}
    weight = {"country": 0, "age": 0, "gender": 0}
    sources, demo_flags = 0, []
    for s in subs:
        key = (s.platform, (s.author or "").lower())
        d = per_sub.get(s.id)
        if d:
            demo_flags.append(sub_demo.get(s.id, False))
        else:
            d = per_acc.get(key)
            if d:
                demo_flags.append(acc_demo.get(key, False))
        if not d:
            continue
        sources += 1
        w = max(s.views or 0, 1)
        for k in acc:
            if d.get(k):
                weight[k] += w
                for key, pct in d[k].items():
                    acc[k][key] = acc[k].get(key, 0) + pct * w
    out = {k: dict(sorted(((key, round(v / weight[k], 1)) for key, v in acc[k].items()), key=lambda kv: -kv[1])[:8])
           for k in acc if weight[k]}
    if out:
        out["clips"] = sources
        out["demo"] = bool(demo_flags) and all(demo_flags) if demo_flags else demo_only
    return out


def audience_real(subs):
    """21 dic, Mustapha: «los datos reales que da cada API; las redes que no los tengan, con la media de las que sí;
    sin cuentas conectadas, vacío». Devuelve (audiencia de todo, {red: audiencia}); la de una red sin datos propios
    lleva est=True. Solo cuenta lo que dio la API (nunca los datos de demostración)."""
    nets = {s.platform for s in subs}
    stats = aud_rows_of(subs)
    by = {k: audience_for([s for s in subs if s.platform == k], real_only=True, stats=stats) for k in nets}
    have = [k for k in nets if by.get(k)]
    if not have:
        return {}, {}
    overall = audience_for([s for s in subs if s.platform in have], real_only=True, stats=stats)
    overall["demo"] = False
    overall["est_nets"] = sorted(k for k in nets if not by.get(k))
    for k in nets:
        if by.get(k):
            by[k]["demo"] = False
        else:
            by[k] = {**{x: overall[x] for x in ("country", "age", "gender") if overall.get(x)}, "clips": 0, "demo": False, "est": True}
    return overall, by


def plan_subs(cid):
    """Los vídeos de un cliente para sumar y contar: solo las columnas que hacen falta (con miles, la ficha tardaba más de un segundo)."""
    x = Submission
    return db.session.query(x.id, x.platform, x.author, x.status, x.views, x.likes, x.comments, x.shares, x.posted_at, x.created_at).filter(x.campaign_id == cid).all()


def plan_accs(cid):
    return CampaignAccount.query.filter_by(campaign_id=cid).order_by(CampaignAccount.platform, CampaignAccount.handle).all()


def plan_net_extra(camp, subs, accs=None):
    """Por red, lo que dan las APIs además de las visitas: seguidores de las cuentas, me gusta, comentarios y compartidos."""
    out = {}
    api = {k for k, toks in page_tokens().items() if any(t.status == "ok" for t in toks)}
    for a in accs if accs is not None else plan_accs(camp.id):
        r = out.setdefault(a.platform, {"followers": None, "likes": 0, "comments": 0, "shares": 0, "api": 0})
        if a.followers is not None:
            r["followers"] = (r["followers"] or 0) + a.followers
        if (a.platform, a.handle.lower()) in api:
            r["api"] += 1
    for x in subs:
        if x.status == "rechazado":
            continue
        r = out.setdefault(x.platform, {"followers": None, "likes": 0, "comments": 0, "shares": 0, "api": 0})
        r["likes"] += x.likes or 0
        r["comments"] += x.comments or 0
        r["shares"] += x.shares or 0
    return out


REPORT_SECTIONS = (("grafica", "Gráfica y cifras"), ("mejores", "Los que mejor han funcionado"), ("redes", "En qué red te ven"),
                   ("cuentas", "Tus cuentas"), ("clics", "Clics de tus cuentas"), ("audiencia", "Quién lo ve"), ("audiencia_redes", "Quién lo ve en cada red"),
                   ("videos", "Vídeos con más visitas"))


REPORT_VIDEOS_FIRST, REPORT_VIDEOS_MORE = 20, 30     # los que van en la página (y en el PDF) y los que trae cada «Ver más»


def report_videos(camp, raw="30", skip=0, auto=False):
    """Vídeos del informe del cliente, del más visto al menos visto (24 dic, Mustapha: «todos los vídeos que elija ver el
    cliente, como nosotros en el panel»): los publicados en el periodo de su calendario, por tandas y sin tope.
    `auto`: el periodo no lo ha elegido nadie, así que si está vacío se abre a 3 meses y, si no, a todo."""
    when = db.func.coalesce(Submission.posted_at, Submission.created_at)
    ok = (Submission.campaign_id == camp.id, Submission.status == "aprobado")
    first, today = db.session.query(db.func.min(when)).filter(*ok).scalar(), _local().date()
    tz = ZoneInfo(APP_TZ)
    for opt in (raw, "90", "0") if auto else (raw,):
        rng = pick_range(opt, _local(first).date() if first else today, today)
        t0, t1 = (datetime.combine(d, datetime.min.time(), tz).astimezone(timezone.utc).replace(tzinfo=None)
                  for d in (rng["start"], rng["end"] + timedelta(days=1)))
        q = Submission.query.filter(*ok, when >= t0, when < t1)
        total = q.count()
        if total:
            break
    subs = q.order_by(db.func.coalesce(Submission.views, 0).desc(), Submission.id.desc()).offset(skip).limit(
        REPORT_VIDEOS_MORE if skip else REPORT_VIDEOS_FIRST).all() if total > skip else []
    accs = {(a.platform, a.handle.lower()): a for a in CampaignAccount.query.filter_by(campaign_id=camp.id)}
    rows = [(s, report_name(s.platform, s.author, accs.get((s.platform, s.author.lower()))) if s.author else PLATFORMS[s.platform],
             public_clip_cover(s)) for s in subs]
    return {**rng, "rows": rows, "total": total, "skip": skip, "next": skip + len(rows)}


def can_edit_report(camp=None):
    """¿Quien mira puede editar el informe? Hace falta sesión y el permiso de Clientes. Nunca el cliente con su enlace."""
    if not (getattr(current_user, "is_authenticated", False) and admin_can("admin_dist") and panel_nuevo()):
        return False
    return not camp or not camp.private_to or camp.private_to == current_user.id


def report_shown(camp):
    """Claves de las secciones del informe que ve el cliente. Se guardan las ocultas: una sección nueva sale por defecto."""
    hide = set((camp.report_hide or "").split(","))
    return [k for k, _ in REPORT_SECTIONS if k not in hide]


def report_name(platform, handle, a=None):
    """Cómo se llama una cuenta en el informe: el nombre que da la red (como en el panel) o su @. Las que llegan solo con un
    número (id interno de la red) y sin nombre salen como «Cuenta de TikTok»: al cliente un número no le dice nada."""
    if a and a.display_name:
        return a.display_name
    return f"Cuenta de {PLATFORMS[platform]}" if handle.isdigit() and len(handle) >= 10 else "@" + handle


def report_extra(camp, an, subs, per):
    """Todo lo demás del informe del cliente (22 dic, Mustapha: «todos los datos que puedas poner»): el cambio contra el
    periodo anterior, cada red y cada cuenta con sus cuatro métricas y los clics de los enlaces de sus cuentas. Solo datos
    leídos; lo que no hay, no sale."""
    ser = an.get("series") or {"labels": [], "daily": {m: [] for m in METRICS}}
    days = [datetime.fromisoformat(x).date() for x in ser["labels"]]
    start, end = per["start"], per["end"]
    idx = [i for i, d in enumerate(days) if start <= d <= end]
    ok = [s for s in subs if s.status == "aprobado"]
    when = lambda s: _local(s.posted_at or s.created_at)  # noqa: E731
    posted = [s for s in ok if start <= when(s).date() <= end]
    nd = (end - start).days + 1
    # cambio contra el periodo anterior, solo si se tiene entero
    prev, ini = None, start - timedelta(days=nd)
    if days and per["dias"] != 0 and days[0] <= ini:
        j = [i for i, d in enumerate(days) if ini <= d < start]
        prev = {m: [ser["daily"][m][i] for i in j] for m in METRICS}
        prev["clips"] = [0] * nd
        for s in ok:
            k = (when(s).date() - ini).days
            if 0 <= k < nd:
                prev["clips"][k] += 1
    clips = [0] * nd
    for s in posted:
        clips[(when(s).date() - start).days] += 1
    clips = [clips[(days[i] - start).days] for i in idx] if idx else clips         # los mismos días que la gráfica
    now = {**{m: per["series"][m] for m in METRICS}, "clips": clips}
    change = {k: round((sum(v) - sum(prev[k])) / sum(prev[k]) * 100) if prev and sum(prev[k]) else None for k, v in now.items()}
    # cada cuenta: las del plan y las de sus vídeos
    accs, rows = {(a.platform, a.handle.lower()): a for a in CampaignAccount.query.filter_by(campaign_id=camp.id).all()}, []
    names = {k: report_name(k[0], a.handle, a) for k, a in accs.items() if k[0] in PLATFORMS}
    for s in ok:
        if s.author:
            names.setdefault((s.platform, s.author.lower()), report_name(s.platform, s.author))
    clicks = go_stats(camp, start, end)
    daily = an.get("acc_daily") or {}
    for key in set(accs) | set(daily):
        a, mine = accs.get(key), [s for s in posted if (s.platform, (s.author or "").lower()) == key]
        v = [max(0, sum(col[i] for i in idx)) for col in daily[key]] if key in daily else [0, 0, 0, 0]
        dates = [when(s).date() for s in ok if (s.platform, (s.author or "").lower()) == key]
        if key[0] not in PLATFORMS or not (a or key[1]):
            continue
        rows.append({"platform": key[0], "name": names.get(key) or report_name(key[0], a.handle if a else key[1], a),
                     "photo": a.id if a and (a.avatar_ok or a.avatar_url) else None,
                     "views": v[0], "likes": v[1], "comments": v[2], "shares": v[3], "clips": len(mine),
                     "best": max((s.views or 0 for s in mine), default=0), "followers": a.followers if a else None,
                     "clicks": clicks.get(a.id, {}).get("clicks", 0) if a else 0,
                     "people": clicks.get(a.id, {}).get("people", 0) if a else 0, "last": max(dates, default=None)})
    rows.sort(key=lambda r: (-r["views"], -r["clips"], r["name"]))
    nets = []
    for r in per["nets"]:
        col = [[sum(c[k][i] for i in idx) for (p, _), c in daily.items() if p == r["key"]] for k in range(4)]
        v = [max(0, sum(c)) for c in col]
        nets.append({**r, "likes": v[1], "comments": v[2], "shares": v[3], "pct": 100 * r["views"] / per["total"] if per["total"] else 0,
                     "eng": (v[1] + v[2]) / r["views"] * 100 if r["views"] else 0, "avg": r["views"] / r["clips"] if r["clips"] else 0,
                     "accounts": sum(1 for x in rows if x["platform"] == r["key"])})
    top_i = max(range(len(idx)), key=lambda i: per["views"][i]) if idx and per["total"] else None
    return {"change": change, "prev": prev, "clips": clips, "nets": nets, "accounts": rows,
            "per_day": per["total"] / max(1, per["read"]), "best_day": (days[idx[top_i]], per["views"][top_i]) if top_i is not None else None,
            "clicks": sum(c["clicks"] for c in clicks.values()), "people": sum(c["people"] for c in clicks.values()),
            "followers": sum(r["followers"] or 0 for r in rows) if any(r["followers"] is not None for r in rows) else None,
            "names": names}


def _has_api(platform, handle):
    return ApiToken.query.filter(ApiToken.platform == platform, db.func.lower(ApiToken.handle) == (handle or "").lower(),
                                 ApiToken.status == "ok").first() is not None


def save_followers(tok):
    """Seguidores de una cuenta conectada (una vez al día, con la audiencia) en sus cuentas de los planes."""
    try:
        n = official.profile(tok.platform, api_access(tok)).get("followers")
    except Exception:  # noqa: BLE001
        return
    if n is None:
        return
    for a in CampaignAccount.query.filter(CampaignAccount.platform == tok.platform,
                                          db.func.lower(CampaignAccount.handle) == (tok.handle or "").lower()):
        a.followers = int(n)


AUD_AGES = ["13-17", "18-24", "25-34", "35-44", "45-54", "55-64", "65-"]


def plan_audience(camp, aud):
    """Ajustes → Datos (20 dic, Mustapha: «modificar un número de audiencia a tu antojo»): si se ha retocado la
    audiencia de un cliente, se usa la retocada (sexo, edad y países) en su ficha y en su informe."""
    try:
        fix = json.loads(get_setting(f"aud_fix:{camp.id}", "") or "{}")
    except ValueError:
        fix = {}
    if not fix:
        return aud
    out = dict(aud or {})
    for k in ("gender", "age", "country"):
        if fix.get(k):
            out[k] = dict(sorted(fix[k].items(), key=lambda kv: -kv[1])) if k == "country" else fix[k]
    out.setdefault("clips", 0)
    out["demo"] = False
    return out


AUD_RING = ["#14b8a6", "#9a9ca4", "#c0c2c8", "#dcdde1", "#eceef1"]    # el primero en turquesa, el resto en grises
AUD_GENDER = {"male": "Hombres", "female": "Mujeres", "M": "Hombres", "F": "Mujeres"}


def _age_label(k):
    """«18-24» → «18–24»; «65-» o «65+» → «65+»."""
    k = str(k)
    return k.rstrip("-+") + "+" if k.endswith(("-", "+")) else k.replace("-", "–")


def _age_upper(k):
    k = str(k)
    if k.endswith(("-", "+")):
        return 999
    try:
        return int(k.split("-")[-1])
    except ValueError:
        return 999


def audience_view(aud):
    """Lo que pinta la sección Audiencia (30 nov, diseño elegido por Mustapha: anillo de países, barras de edad y
    barra partida de sexo, en grises con lo principal en turquesa, y abajo una línea «Quién ve los clips»)."""
    if not aud:
        return None
    import math
    out = {"country": [], "ring": [], "age": [], "gender": [], "who": "", "chips": []}
    ctry = list((aud.get("country") or {}).items())
    if ctry:
        top4 = ctry[:4]
        rest = max(0.0, round(100 - sum(v for _, v in top4), 1))
        rows = [(COUNTRIES.get(k, k), v) for k, v in top4] + ([("Otros", rest)] if rest >= 0.5 else [])
        r_, size, gap = 59.0, 140, 3.0
        circ = 2 * math.pi * r_
        off = 0.0
        for i, (name, v) in enumerate(rows):
            color = AUD_RING[i] if name != "Otros" else AUD_RING[-1]
            ln = circ * v / 100
            out["country"].append({"name": name, "pct": v, "color": color})
            out["ring"].append({"color": color, "dash": f"{max(ln - gap, 0.5):.1f} {circ - max(ln - gap, 0.5):.1f}",
                                "off": f"{-off:.1f}"})
            off += ln
        out["ring_r"], out["ring_size"] = r_, size
        out["top_country"] = out["country"][0]
    ages = sorted((aud.get("age") or {}).items(), key=lambda kv: (_age_upper(kv[0]), kv[0]))
    if ages:
        mx = max(v for _, v in ages) or 1
        out["age"] = [{"label": _age_label(k), "pct": v, "w": round(v / mx * 100), "top": v == mx} for k, v in ages]
        out["top_age"] = max(out["age"], key=lambda a: a["pct"])
    gen = sorted(((AUD_GENDER.get(k, "Otros"), v) for k, v in (aud.get("gender") or {}).items()), key=lambda kv: -kv[1])
    out["gender"] = [{"label": k, "pct": v} for k, v in gen]
    # la frase de abajo y sus tres datos
    parts = []
    if gen and gen[0][0] != "Otros" and gen[0][1] > 50:
        parts.append(f"<b>{gen[0][0].lower()}</b>")
        out["chips"].append(f"{gen[0][1]:.0f} % {gen[0][0].lower()}")
    if ages:
        lab = out["top_age"]["label"]
        parts.append("de <b>" + (f"más de {lab[:-1]}" if lab.endswith("+") else lab.replace("–", " a ")) + " años</b>")
        young = sum(v for k, v in ages if _age_upper(k) <= 34)
        if young:
            out["chips"].append(f"{young:.0f} % menores de 35")
    if ctry:
        names = [f"<b>{COUNTRIES.get(ctry[0][0], ctry[0][0])}</b>"]
        if len(ctry) > 1 and ctry[1][1] >= 10:
            names.append(f"<b>{COUNTRIES.get(ctry[1][0], ctry[1][0])}</b>")
        parts.append("desde " + " y ".join(names))
        out["chips"].append(f"{ctry[0][1]:.0f} % {COUNTRIES.get(ctry[0][0], ctry[0][0])}")
    if parts:
        from markupsafe import Markup
        out["who"] = Markup("Sobre todo " + " ".join(parts) if parts[0].startswith("<b>") else "Sobre todo gente " + " ".join(parts))
    return out


app.jinja_env.globals["audience_view"] = audience_view


_api_fresh = set()      # clips cuyas cifras ya leyó la API oficial en esta pasada (refresh_views no los manda a Apify)


YTDLP_PARALLEL = int(os.environ.get("YTDLP_PARALLEL", "6"))            # perfiles que se miran a la vez con yt-dlp
YTDLP_PER = int(os.environ.get("YTDLP_PER", "30"))                     # últimos vídeos que se miran de cada cuenta
APIFY_FALLBACK_MAX = int(os.environ.get("APIFY_FALLBACK_MAX", "40"))   # cuentas al día que pueden pasar a Apify si yt-dlp falla
DORMANT_AFTER = 21                                                      # días sin publicar para tratar una cuenta como parada
QUIET_AFTER = 3                            # Instagram/Facebook: sin publicar en 3 días, el perfil se mira un día sí y otro no
APIFY_SCAN_PLATFORMS = ("instagram", "facebook")


def scan_today(acc, now):
    """Las cuentas paradas (aceptadas hace tiempo y sin publicar en 3 semanas) se miran un día a la semana, no cada día.
    Con miles de personas que entran, ponen su cuenta y no vuelven, mirarlas a diario no sirve de nada."""
    since = acc.decided_at or acc.created_at or now
    if acc.last_post_at and now - acc.last_post_at < timedelta(days=DORMANT_AFTER):
        if getattr(acc, "platform", "") in APIFY_SCAN_PLATFORMS and now - acc.last_post_at >= timedelta(days=QUIET_AFTER) \
                and now - since >= timedelta(days=QUIET_AFTER):
            return (acc.id + now.toordinal()) % 2 == 0        # Instagram/Facebook (Apify) sin publicar en 3 días: un día sí y otro no
        return True
    if now - since < timedelta(days=DORMANT_AFTER):
        return True
    return (acc.id + now.toordinal()) % 7 == 0


SCAN_PER_MIN, SCAN_PER_MAX = 4, 12          # vídeos que se piden a Apify por perfil y día


def scan_sizes(accs, now):
    """Vídeos que se piden a Apify de cada perfil: los clips que subió esa cuenta en la última semana y 3 más
    (entre 4 y 12). Antes siempre 12: quien sube un clip cada pocos días pagaba 12 resultados para 1 vídeo nuevo."""
    if not accs:
        return {}
    since = now - timedelta(days=7)
    rows = (db.session.query(Submission.campaign_id, Submission.user_id, Submission.platform, db.func.count(Submission.id))
            .filter(Submission.campaign_id.in_({a.campaign_id for a in accs}),
                    db.func.coalesce(Submission.posted_at, Submission.created_at) >= since)
            .group_by(Submission.campaign_id, Submission.user_id, Submission.platform).all())
    recent = {(c, u, p): n for c, u, p, n in rows}
    return {a.id: max(SCAN_PER_MIN, min(SCAN_PER_MAX, recent.get((a.campaign_id, a.user_id, a.platform), 0) + 3))
            for a in accs}


def ytdlp_stats_on():
    """¿Se usan las cifras que trae el listado de yt-dlp (gratis) en vez de pedirlas a Apify? Por defecto, sí."""
    return get_setting("ytdlp_use_stats", "on") != "off"   # 9 dic: antes compartía «ytdlp_stats» con el contador de fallos


def discover_clips(now=None, only=None, acc_ids=None, floor_days=0):
    """Mira el perfil de cada cuenta aceptada en una campaña activa y añade solos los vídeos nuevos.
    Cada cuenta es de una sola campaña, así que todo lo que publica después de entrar es un clip de esa campaña.
    Orden: API oficial si la cuenta está conectada; si no, yt-dlp (gratis, varias cuentas a la vez); si falla, Apify
    (con un máximo de cuentas al día, para que un bloqueo de TikTok no dispare el gasto)."""
    now = now or datetime.utcnow()
    _api_fresh.clear()
    q = (CampaignAccount.query.join(Campaign)
         .filter(CampaignAccount.status == "aceptada", Campaign.status.in_(live_statuses()),
                 CampaignAccount.platform.in_(AUTO_PLATFORMS + ("facebook",))))
    if acc_ids:                                   # solo estas cuentas (recién añadidas a un plan), sin calendario de lectura
        q = q.filter(CampaignAccount.id.in_(acc_ids))
    accs = q.all()
    floor = now - timedelta(days=floor_days) if floor_days else None
    # Facebook: con la página conectada, por la API oficial; si no, con Apify (lector de reels), salvo en «Solo APIs»
    accs = [a for a in accs if not is_fake(a) and (a.campaign.status == DIST_STATUS
            or (not a.campaign.exhausted and a.platform in a.campaign.platform_list)) and (not only or a.platform == only)]
    # quien apagó la «subida automática» solo suma los clips que añade por enlace (las vistas de esos se siguen leyendo)
    manual = {uid for (uid,) in db.session.query(User.id).filter(User.clips_manual.is_(True))}
    accs = [a for a in accs if a.campaign.status == DIST_STATUS or a.user_id not in manual]
    skipped = len(accs)
    if not acc_ids:
        accs = [a for a in accs if scan_today(a, now)]
    skipped -= len(accs)
    added, errors = 0, []
    by_platform, with_ytdlp = {}, []
    engine, use_stats = search_engine(), ytdlp_stats_on()
    for a in accs:
        if api_mode() != "off":
            tok = api_token_for(a.platform, a.handle)
            if tok:
                try:
                    if not a.display_name and a.campaign.status == DIST_STATUS:
                        nm = (official.profile(a.platform, api_access(tok)).get("name") or "")[:200]
                        if nm and nm != a.handle:
                            a.display_name = nm
                    items = official.videos(a.platform, api_access(tok), a.handle, since=floor) if floor \
                        else official.videos(a.platform, api_access(tok), a.handle)
                    tok.last_read_at, tok.error = now, ""
                    a.last_scan_at = now
                    added += _ingest(a.platform, [a], items, now, update_existing=True, since_floor=floor)
                    continue
                except official.ApiError as e:
                    api_failed(tok, e)
                    errors.append(f"API {PLATFORMS[a.platform]} @{a.handle}: {e}")
                except Exception as e:  # noqa: BLE001
                    log.warning("API oficial de %s falló para @%s: %s", a.platform, a.handle, e)
        if a.platform in viewcounter.YTDLP_PLATFORMS and engine == "ytdlp":
            with_ytdlp.append(a)
        elif api_mode() != "solo":
            by_platform.setdefault(a.platform, []).append(a)   # sin API ni yt-dlp: Apify
    # yt-dlp: se piden varios perfiles a la vez (solo la parte de red); guardar, de uno en uno
    failed = []
    if with_ytdlp:
        jobs = [(a, a.platform, a.handle, _known_vids(a)) for a in with_ytdlp]

        def fetch(job):
            try:
                return job[0], viewcounter.ytdlp_profile_videos(job[1], job[2], per=max(YTDLP_PER, 30) if floor else YTDLP_PER,
                                                                known=job[3]), None
            except Exception as e:  # noqa: BLE001
                return job[0], None, e
        with ThreadPoolExecutor(max_workers=max(1, YTDLP_PARALLEL)) as pool:
            for a, items, err in pool.map(fetch, jobs):
                if err is not None:
                    ytdlp_note(False, f"@{a.handle} ({PLATFORMS[a.platform]}): {str(err)[:160]}")
                    log.warning("yt-dlp no pudo leer @%s (%s): %s", a.handle, a.platform, err)
                    failed.append(a)
                    continue
                if use_stats:                              # el listado ya trae las cifras: no hace falta pedirlas a Apify
                    for it in items:
                        if it.get("yt_views") is not None:
                            it["views"] = it["yt_views"]
                a.last_scan_at = now
                added += _ingest(a.platform, [a], items, now, update_existing=use_stats, since_floor=floor)
                ytdlp_note(True)
    if failed and api_mode() != "solo":
        room = failed[:max(0, APIFY_FALLBACK_MAX)]
        for a in room:
            by_platform.setdefault(a.platform, []).append(a)
        if len(failed) > len(room):
            errors.append(f"yt-dlp falló en {len(failed)} cuentas: solo {len(room)} se buscan hoy con Apify (tope de gasto); "
                          f"las otras {len(failed) - len(room)}, mañana")
    for platform, group in by_platform.items():
        step = 1 if platform == "facebook" else SCAN_CHUNK    # Facebook de una en una: el lector no dice de qué página es cada reel
        need = ({a.id: DIST_NEW_PER for a in group} if floor   # cuenta nueva de un plan: sus 30 días (hasta DIST_NEW_PER)
                else scan_sizes(group, now))              # cuántos vídeos pedir de cada perfil (cada uno se paga)
        group = sorted(group, key=lambda a: need[a.id])   # juntos los que piden lo mismo: Apify usa un tope por llamada
        for i in range(0, len(group), step):
            chunk = group[i:i + step]
            per = max(need[a.id] for a in chunk)
            if apify_left() <= 0:
                errors.append(f"{PLATFORMS[platform]}: tope diario de Apify alcanzado, {len(group) - i} cuentas sin mirar hoy")
                break
            try:
                back = max(max((a.campaign.backfill_days or 0) for a in chunk), floor_days or 0)
                items = (viewcounter.fetch_profile_videos(platform, [a.handle for a in chunk], per=per,
                                                          days=max(viewcounter.FACEBOOK_REELS_DAYS, back + 2))
                         if platform == "facebook" else viewcounter.fetch_profile_videos(platform, [a.handle for a in chunk], per=per))
            except Exception as e:  # noqa: BLE001
                errors.append(f"{PLATFORMS[platform]}: {e}")
                log.warning("No se pudieron leer perfiles de %s: %s", platform, e)
                continue
            for a in chunk:
                a.last_scan_at = now
            added += _ingest(platform, chunk, items, now, update_existing=True, since_floor=floor)   # el perfil ya trae las cifras
    db.session.commit()
    try:
        fill_avatars(now)
    except Exception:  # noqa: BLE001
        db.session.rollback()
        log.exception("No se pudieron traer las fotos de perfil")
    if not acc_ids:
        set_setting("scan_info", json.dumps({"at": now.isoformat(timespec="seconds"), "scanned": len(accs), "dormant": skipped,
                                             "ytdlp_failed": len(failed), "added": added}))
        db.session.commit()
    if added:
        log.info("Clips detectados solos: %s", added)
    return added, errors


AVATAR_DAY_MAX = int(os.environ.get("AVATAR_DAY_MAX", "30"))      # fotos de Instagram/Facebook que se piden a Apify al día


def fill_avatars(now=None):
    """Instagram y Facebook no traen la foto de la cuenta al listar sus vídeos: se pide aparte, una vez por cuenta,
    para las cuentas aceptadas (campañas activas y planes de distribución) que aún no tienen foto. Si falla, se vuelve
    a probar a la semana. Como mucho AVATAR_DAY_MAX al día y siempre dentro del tope de Apify."""
    now = now or datetime.utcnow()
    if api_mode() == "solo" or not viewcounter.APIFY_TOKEN:
        return 0
    try:
        tried = json.loads(get_setting("avatar_tried", "{}") or "{}")
    except ValueError:
        tried = {}
    week = (now - timedelta(days=7)).isoformat()
    tried = {k: v for k, v in tried.items() if v >= week}
    accs = (CampaignAccount.query.join(Campaign)
            .filter(CampaignAccount.status == "aceptada", Campaign.status.in_(live_statuses()),
                    CampaignAccount.platform.in_(("instagram", "facebook")),
                    db.or_(CampaignAccount.avatar_ok.is_(False), CampaignAccount.avatar_ok.is_(None)))
            .order_by(CampaignAccount.id).all())
    accs = [a for a in accs if not is_fake(a) and str(a.id) not in tried][:max(0, AVATAR_DAY_MAX)]
    got = 0
    for platform in ("instagram", "facebook"):
        group = [a for a in accs if a.platform == platform]
        step = SCAN_CHUNK if platform == "instagram" else 1
        for i in range(0, len(group), step):
            chunk = group[i:i + step]
            if apify_left() < len(chunk):
                break
            for a in chunk:
                tried[str(a.id)] = now.isoformat()
            try:
                pics = viewcounter.fetch_avatars(platform, list({a.handle for a in chunk}))
            except Exception as e:  # noqa: BLE001
                log.warning("No se pudieron leer las fotos de %s: %s", platform, e)
                continue
            for a in chunk:
                pic = pics.get(a.handle)
                if pic:
                    a.avatar_url = pic[:1000]
                    keep_image(a, "avatar", a.avatar_url, (96, 96))
                    got += 1
    set_setting("avatar_tried", json.dumps(tried))
    db.session.commit()
    return got


SEARCH_ENGINES = {"ytdlp": "yt-dlp busca los clips de TikTok y YouTube (gratis) · Apify si falla",
                  "apify": "Solo Apify (como antes)"}


def search_engine():
    v = get_setting("search_engine", os.environ.get("SEARCH_ENGINE", "ytdlp"))
    if v == "ytdlp" and not viewcounter.ytdlp_available():
        return "apify"
    return v if v in SEARCH_ENGINES else "ytdlp"


def vid_of(key):
    """Número del vídeo en la red a partir de su clave: «tiktok:123» o, si está en otro plan más, «tiktok:123#<plan>»."""
    return (key or "").split(":", 1)[-1].split("#", 1)[0]


def _known_vids(acc):
    rows = (Submission.query.with_entities(Submission.video_key)
            .filter(Submission.campaign_id == acc.campaign_id, Submission.platform == acc.platform,
                    Submission.user_id == acc.user_id).all())
    return {vid_of(k) for (k,) in rows if k and ":" in k}


YTDLP_SINGLE_MAX = int(os.environ.get("YTDLP_SINGLE_MAX", "1500"))   # clips que se leen al día con yt-dlp uno a uno


def ytdlp_read_clips(platform, ids):
    """Lectura diaria (9 dic): los clips de TikTok y YouTube que no salieron en el listado del perfil se leen uno a uno con
    yt-dlp (gratis). Devuelve (ids que quedan para Apify, cuántos se leyeron). Si las 12 primeras fallan todas
    (yt-dlp bloqueado), para enseguida y el resto va a Apify como antes."""
    if not (ytdlp_stats_on() and viewcounter.ytdlp_available()):
        return ids, 0
    take, rest = ids[:max(0, YTDLP_SINGLE_MAX)], ids[max(0, YTDLP_SINGLE_MAX):]
    left, read, tried, ok_any = [], 0, 0, False

    def one(item):
        sid, url = item
        try:
            return sid, viewcounter.ytdlp_video_stats(url), None
        except Exception as e:  # noqa: BLE001
            return sid, None, e
    for a in range(0, len(take), 50):
        chunk = Submission.query.filter(Submission.id.in_(take[a:a + 50])).all()
        by_id = {s.id: s for s in chunk}
        with ThreadPoolExecutor(max_workers=max(1, YTDLP_PARALLEL)) as pool:
            results = list(pool.map(one, [(s.id, s.url) for s in chunk]))
        now = datetime.utcnow()
        for sid, info, err in results:
            tried += 1
            if info is None:
                left.append(sid)
                continue
            ok_any = True
            apply_reading(by_id[sid], info, now)
            _api_fresh.add(sid)
            read += 1
        db.session.commit()
        _drop(chunk)
        ytdlp_note(read > 0 or not results, "" if ok_any else f"{PLATFORMS[platform]}: yt-dlp no leyó ningún vídeo")
        if not ok_any and tried >= 12:                   # bloqueado: no se pierde el tiempo con el resto
            left += take[a + 50:]
            break
    return left + rest, read


YTDLP_TEST_NETS = ("tiktok", "youtube", "instagram", "facebook")


def ytdlp_test_one(platform, handle):
    """Prueba de una red para «Probar yt-dlp en cada red» (12 dic, Mustapha): lista sus últimos vídeos y, de los dos
    primeros, lee las cifras vídeo a vídeo (como hace la lectura diaria). No gasta Apify."""
    t0 = time.time()
    out = {"platform": platform, "handle": handle}
    try:
        items = viewcounter.ytdlp_profile_videos(platform, handle, per=8)
    except Exception as e:  # noqa: BLE001
        out.update(error=str(e)[:300], secs=round(time.time() - t0, 1))
        return out
    single = []
    for it in items[:2]:
        try:
            single.append(viewcounter.ytdlp_video_stats(it["url"])["views"])
        except Exception:  # noqa: BLE001
            single.append(None)
    out.update(ytdlp_test_rows(platform, handle, items, 0))
    out.update(single=single, secs=round(time.time() - t0, 1))
    out["ok"] = bool(items) and (out["with_views"] > 0 or any(v is not None for v in single))
    return out


def run_ytdlp_tests(handles):
    """Lanza las pruebas en segundo plano (pueden tardar más que una página) y guarda el resultado en `ytdlp_test_all`."""
    def one(ph):
        with app.app_context():                 # cada hilo necesita su propia conexión a la base de datos
            try:
                return ytdlp_test_one(*ph)
            finally:
                db.session.remove()

    def work():
        with app.app_context():
            with ThreadPoolExecutor(max_workers=4) as pool:
                res = list(pool.map(one, handles))
            set_setting("ytdlp_test_all", json.dumps({"at": datetime.utcnow().isoformat(timespec="seconds"),
                                                      "running": False, "results": res}, default=str))
            db.session.commit()
    set_setting("ytdlp_test_all", json.dumps({"at": datetime.utcnow().isoformat(timespec="seconds"), "running": True,
                                              "results": [{"platform": p, "handle": h} for p, h in handles]}))
    db.session.commit()
    ytdlp_test_start(work)


def ytdlp_test_start(fn):
    threading.Thread(target=fn, daemon=True).start()


def ytdlp_test_state():
    try:
        st = json.loads(get_setting("ytdlp_test_all", "") or "{}")
    except ValueError:
        return {}
    if st.get("running") and datetime.utcnow() - datetime.fromisoformat(st["at"]) > timedelta(minutes=5):
        st["running"], st["stuck"] = False, True
    return st


def ytdlp_test_rows(platform, handle, items, secs):
    """Prueba de yt-dlp del Panel técnico (5 dic, Mustapha: «testear si da bien las visitas»): por cada vídeo,
    las cifras que trae yt-dlp y, si la web ya tiene ese clip, las vistas que tiene guardadas (de Apify o de la API)
    para compararlas. No gasta nada. Filas compactas (van en la sesión):
    [url, fecha, vistas yt, me gusta yt, comentarios yt, vistas guardadas, hace cuánto se leyeron]."""
    keys = {f"{platform}:{it['vid']}": it for it in items}
    saved = {s.video_key: s for s in Submission.query.filter(Submission.video_key.in_(list(keys)))} if keys else {}
    now = datetime.utcnow()
    rows, with_views, compared, close = [], 0, 0, 0
    for k, it in keys.items():
        sub = saved.get(k)
        yv = it.get("yt_views")
        sv = sub.views if sub is not None and sub.views_updated_at else None
        ago = ""
        if sv is not None:
            h = int((now - sub.views_updated_at).total_seconds() // 3600)
            ago = f"hace {h} h" if h < 48 else f"hace {h // 24} días"
        if yv is not None:
            with_views += 1
            if sv is not None:
                compared += 1
                if sv == 0 or abs(yv - sv) <= max(50, sv * 0.1) or yv >= sv:   # igual o más (las vistas solo suben)
                    close += 1
        rows.append([it["url"], it["posted_at"].strftime("%d/%m/%Y") if it.get("posted_at") else "—",
                     yv, it.get("likes"), it.get("comments"), sv, ago])
    return {"handle": handle, "platform": platform, "secs": secs, "rows": rows,
            "with_views": with_views, "compared": compared, "close": close}


def ytdlp_note(ok, err=""):
    """Lleva la cuenta de los fallos de yt-dlp de hoy (para el aviso del panel técnico)."""
    day = _local().strftime("%Y-%m-%d")
    try:
        st = json.loads(get_setting("ytdlp_stats", "{}") or "{}")
    except ValueError:
        st = {}
    if st.get("day") != day:
        st = {"day": day, "ok": 0, "fail": 0, "errors": []}
    st["ok" if ok else "fail"] += 1
    if err:
        st["errors"] = ([err] + st.get("errors", []))[:10]
    set_setting("ytdlp_stats", json.dumps(st))


def apify_log(kind, platform, n_in, n_out, code):
    """Apunta cada llamada a Apify (para ver qué es lo que gasta)."""
    try:
        with app.app_context():
            try:
                rows = json.loads(get_setting("apify_log", "[]") or "[]")
            except ValueError:
                rows = []
            rows.insert(0, [datetime.utcnow().isoformat(timespec="seconds"), kind, platform, n_in, n_out, code])
            set_setting("apify_log", json.dumps(rows[:300]))
            day = _local().strftime("%Y-%m-%d")
            try:
                st = json.loads(get_setting("apify_day", "") or "{}")
            except ValueError:
                st = {}
            st = st if st.get("day") == day else {"day": day, "n": 0}
            st["n"] += int(n_out or 0)
            set_setting("apify_day", json.dumps(st))
            db.session.commit()
    except Exception:  # noqa: BLE001
        log.exception("No se pudo apuntar la llamada a Apify")


viewcounter.APIFY_HOOK = apify_log


def apify_summary():
    try:
        rows = json.loads(get_setting("apify_log", "[]") or "[]")
    except ValueError:
        rows = []
    week = (datetime.utcnow() - timedelta(days=7)).isoformat()
    by = {}
    for r in rows:
        if r[0] >= week:
            k = by.setdefault(r[1], {"calls": 0, "items": 0})
            k["calls"] += 1
            k["items"] += r[4] or 0
    return {"rows": rows[:40], "by": by}


YTDLP_CHECK_AT = [x.strip() for x in os.environ.get("YTDLP_CHECK_AT", "03:30,11:00,19:00").split(",") if x.strip()]


YTDLP_CHECK_MAX = int(os.environ.get("YTDLP_CHECK_MAX", "300"))     # cuentas por comprobación como mucho


def ytdlp_check_slot(now=None):
    """Si toca una comprobación de yt-dlp, devuelve su clave (día + hora); si no, None."""
    local = _local(now)
    cur = local.hour * 60 + local.minute
    due = None
    for t in YTDLP_CHECK_AT:
        try:
            hh, mm = (int(x) for x in t.split(":"))
        except ValueError:
            continue
        if cur >= hh * 60 + mm:
            due = f"{local.strftime('%Y-%m-%d')} {t}"
    if due and get_setting("ytdlp_check_slot", "") != due:
        return due
    return None


def ytdlp_check(now=None):
    """Comprobación con yt-dlp que NO cambia nada: compara los perfiles con lo que tiene la web.
    Avisa de vídeos publicados antes de la última búsqueda que no están, de clips que ya no están en el perfil
    y de cuentas que yt-dlp no puede leer."""
    now = now or datetime.utcnow()
    try:
        last_search = datetime.fromisoformat(get_setting("last_refresh_at", ""))
    except ValueError:
        last_search = None
    accs = (CampaignAccount.query.join(Campaign)
            .filter(CampaignAccount.status == "aceptada", Campaign.status.in_(live_statuses()),
                    CampaignAccount.platform.in_(viewcounter.YTDLP_PLATFORMS)).all())
    accs = [a for a in accs if not is_fake(a) and scan_today(a, now)]      # las paradas no se miran a diario
    if len(accs) > YTDLP_CHECK_MAX:                  # con muchas cuentas, una muestra distinta cada vez
        import random as _rnd
        accs = _rnd.sample(accs, YTDLP_CHECK_MAX)
    issues, ok = [], 0
    jobs = [(a, a.platform, a.handle, _known_vids(a)) for a in accs]

    def fetch(job):
        try:
            return job[0], job[3], viewcounter.ytdlp_profile_videos(job[1], job[2], known=job[3]), None
        except Exception as e:  # noqa: BLE001
            return job[0], job[3], None, e
    with ThreadPoolExecutor(max_workers=max(1, YTDLP_PARALLEL)) as pool:
        results = list(pool.map(fetch, jobs))
    for a, known, items, err in results:
        if err is not None:
            issues.append(["cuenta", f"@{a.handle} ({PLATFORMS[a.platform]}) · {a.campaign.song}",
                           f"yt-dlp no puede leer la cuenta: {str(err)[:150]}", ""])
            continue
        ok += 1
        since = (a.decided_at or a.created_at or now) - timedelta(hours=1)
        listed = {it["vid"] for it in items}
        for it in items:
            p = it.get("posted_at")
            if (it["vid"] not in known and p and last_search and since <= p < last_search
                    and not IgnoredClip.query.filter_by(video_key=f"{a.platform}:{it['vid']}").first()):
                issues.append(["falta", f"@{a.handle} ({PLATFORMS[a.platform]}) · {a.campaign.song}",
                               f"Vídeo publicado el {p:%d/%m %H:%M} (UTC) que la búsqueda no añadió", it["url"]])
        dates = [it["posted_at"] for it in items if it.get("posted_at")]
        if a.platform == "tiktok" and dates and len(items) >= 1:
            oldest = min(dates)
            gone = (Submission.query.filter(Submission.campaign_id == a.campaign_id, Submission.platform == "tiktok",
                                            Submission.user_id == a.user_id, Submission.status != "rechazado",
                                            Submission.posted_at.isnot(None), Submission.posted_at >= oldest).all())
            for s_ in gone:
                if viewcounter.clean_handle(s_.author or "") == viewcounter.clean_handle(a.handle) \
                        and vid_of(s_.video_key) not in listed:
                    issues.append(["borrado", f"@{a.handle} (TikTok) · {a.campaign.song}",
                                   f"El clip #{s_.id} ya no está en el perfil (¿borrado o privado?)", s_.url])
    res = {"at": now.isoformat(timespec="seconds"), "accounts": len(accs), "ok": ok, "issues": issues[:60]}
    prev = get_setting("ytdlp_check", "")
    set_setting("ytdlp_check", json.dumps(res))
    db.session.commit()
    try:
        prev_issues = json.loads(prev).get("issues", []) if prev else []
    except ValueError:
        prev_issues = []
    new = [i for i in issues if i not in prev_issues]
    if new:
        notify_phone(f"🔎 Comprobación de clips: {len(new)} cosas raras",
                     "; ".join(i[2] for i in new[:3])[:300], url_for_safe("admin_settings", "ytdlp"), tags="mag")
    return res


def url_for_safe(endpoint, anchor=""):
    try:
        return url_for(endpoint, _anchor=anchor or None)
    except RuntimeError:
        return f"/admin/ajustes#{anchor}" if anchor else ""


def _ingest(platform, chunk, items, now, update_existing=False, since_floor=None):
    """Añade los vídeos nuevos de esas cuentas. Con la API, además actualiza las cifras de los clips que ya estaban.
    «since_floor»: también cuentan los publicados desde esa fecha (al conectar con API se traen los últimos 30 días)."""
    added = 0
    by_handle = {viewcounter.clean_handle(a.handle): a for a in chunk}
    for it in items:
        acc = by_handle.get(viewcounter.clean_handle(it.get("author") or ""))
        if not acc and len(chunk) == 1:
            acc = chunk[0]
        if not acc:
            continue
        if platform == "facebook" and len(chunk) == 1:
            it["author"] = acc.handle                         # Apify da el nombre de la página, no su dirección
        posted = it.get("posted_at")
        if posted and (not acc.last_post_at or posted > acc.last_post_at):
            acc.last_post_at = posted
        if it.get("avatar") and (acc.avatar_url != it["avatar"][:1000] or not acc.avatar_ok):
            acc.avatar_url = it["avatar"][:1000]
            keep_image(acc, "avatar", acc.avatar_url, (96, 96))
        key = f"{platform}:{it['vid']}"
        dist = acc.campaign.status == DIST_STATUS
        if dist:
            # 20 dic, Mustapha: un mismo vídeo puede estar en varios planes de distribución (cada uno con su copia).
            # La primera copia usa la clave normal; las demás, «clave#<plan>».
            old = (Submission.query.filter(Submission.campaign_id == acc.campaign_id,
                                           Submission.video_key.in_((key, f"{key}#{acc.campaign_id}"))).first())
            if not old and Submission.query.filter_by(video_key=key).first():
                key = f"{key}#{acc.campaign_id}"
        else:
            old = Submission.query.filter_by(video_key=key).first()
        if old:
            if update_existing and it.get("views") is not None and old.status != "rechazado":
                apply_reading(old, it, now)                   # la API ya trae las vistas: no hace falta Apify
                _api_fresh.add(old.id)
            continue
        since = (acc.decided_at or acc.created_at or now) - timedelta(hours=1)
        if acc.campaign.backfill_days:
            since -= timedelta(days=acc.campaign.backfill_days)   # «Vídeos que cuentan» (Panel técnico): también los de días antes
        if since_floor and since_floor < since:
            since = since_floor
        if not posted or posted < since:
            continue                                          # solo cuentan los vídeos publicados después de entrar
        if IgnoredClip.query.filter_by(video_key=f"{platform}:{it['vid']}").first():
            continue                                          # el clipper lo borró a propósito
        camp = acc.campaign
        sub = Submission(user_id=acc.user_id, campaign_id=camp.id, url=viewcounter.normalize_url(it["url"], resolve=False),
                         platform=platform, video_key=key, author=acc.handle, source="auto", posted_at=posted,
                         review_since=None if (dist or camp.min_for(platform)) else now)
        if dist:                                          # plan de distribución: sin revisión ni dinero, solo estadísticas
            sub.status, sub.reviewed_at, sub.earned = "aprobado", now, 0
        db.session.add(sub)
        db.session.flush()
        if it.get("views") is not None:
            apply_reading(sub, it, now)
            if update_existing:
                _api_fresh.add(sub.id)
        added += 1
        if not dist:
            notify_user(acc.user_id, "clip_nuevo", f"Clip detectado en {camp.song}",
                        f"Hemos añadido solo tu nuevo vídeo de @{acc.handle}. Ya está contando vistas.",
                        "/mis-clips", camp_id=camp.id)
    db.session.commit()
    return added


def parse_madrid(d, t):
    """«2026-11-13» + «19:00» en hora de España → UTC (con el cambio de hora). None si no es válida."""
    try:
        local = datetime.strptime(f"{d.strip()} {t.strip()}", "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(APP_TZ))
    except ValueError:
        return None
    return local.astimezone(timezone.utc).replace(tzinfo=None)


DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def when_madrid(dt, fmt="full"):
    """Fecha UTC → «jueves 13 nov · 19:00» en hora de España."""
    if not dt:
        return ""
    l_ = dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(APP_TZ))
    if fmt == "date":
        return l_.strftime("%Y-%m-%d")
    if fmt == "time":
        return l_.strftime("%H:%M")
    return f"{DIAS[l_.weekday()]} {l_.day} {MESES_ES[l_.month - 1]} · {l_.strftime('%H:%M')}"


def inactivity_reminders(now=None):
    """Aviso diario (apagado por defecto: admin → Avisos → «Automáticos»): cuentas de campañas activas que no han publicado en 24 h."""
    now = now or datetime.utcnow()
    accs = (CampaignAccount.query.join(Campaign)
            .filter(CampaignAccount.status == "aceptada", Campaign.status == "activa").all())
    n = 0
    for a in accs:
        camp = a.campaign
        if camp.exhausted or is_fake(a) or (a.user and a.user.is_banned):
            continue
        if (a.decided_at or a.created_at or now) > now - timedelta(hours=12):
            continue                                          # recién aceptada: aún no toca
        if a.platform not in AUTO_PLATFORMS or not a.last_scan_at or a.last_scan_at < now - timedelta(hours=26):
            continue                                          # si no hemos podido mirar su perfil, no avisamos a ciegas
        if a.last_post_at and a.last_post_at > now - timedelta(hours=24):
            continue
        if not a.last_post_at or now - a.last_post_at > timedelta(days=DORMANT_AFTER):
            continue                                          # cuenta parada (nunca publicó o lleva semanas): sin aviso diario
        st = campaign_stats(camp)
        notify_user(a.user_id, "inactividad", f"@{a.handle} no ha subido ningún clip en 24 h",
                    f"Quedan {money(st['remaining'], 0)} por repartir en {camp.song}. Sube un clip para no quedarte fuera.",
                    f"/campana/{camp.id}", camp_id=camp.id)
        n += 1
    db.session.commit()
    return n


def call_reminders(now=None):
    """30 min antes de cada llamada: aviso a los clippers de la campaña (campanita y móvil). Una sola vez por llamada."""
    now = now or datetime.utcnow()
    n = 0
    for call in Call.query.filter(Call.reminded.is_(False), Call.starts_at > now,
                                  Call.starts_at <= now + timedelta(minutes=35)).all():
        call.reminded = True
        ch = Channel.query.filter_by(campaign_id=call.campaign_id, kind="calls", deleted_at=None).first()
        for m in CampaignMember.query.filter_by(campaign_id=call.campaign_id, status="aceptada").all():
            notify_user(m.user_id, "llamada", "La llamada empieza en 30 min",
                        f"{call.title} · {call.campaign.song}. Entra desde el canal de llamadas.",
                        f"/campana/{call.campaign_id}" + (f"?canal={ch.id}" if ch else ""), camp_id=call.campaign_id)
            n += 1
    db.session.commit()
    return n


def _local(now=None):
    return (now or datetime.utcnow()).replace(tzinfo=timezone.utc).astimezone(ZoneInfo(APP_TZ))


app.jinja_env.globals["local_dt"] = _local      # fechas de las plantillas en hora de España


def reminders_due(now=None):
    """¿Ya pasó la hora del aviso diario (justo después de la lectura de las 3:00 en España) y aún no se ha mandado hoy?"""
    local = _local(now)
    return local.hour >= REMIND_HOUR and get_setting("reminders_sent", "") != local.strftime("%Y-%m-%d"), local.strftime("%Y-%m-%d")


REFRESH_HOURS = parse_float(os.environ.get("REFRESH_HOURS"), 6) or 0   # solo si REFRESH_AT está vacío: cada cuántas horas
REFRESH_AT = (os.environ.get("REFRESH_AT", "") or "").strip() or "03:00"    # siempre una vez al día (las lecturas cuestan)      # hora fija (España) de la lectura diaria: clips nuevos + vistas


def _refresh_minute():
    try:
        h, m = REFRESH_AT.split(":")
        return int(h) * 60 + int(m)
    except ValueError:
        return 180


def next_scan_utc(now=None):
    """La próxima lectura diaria, en UTC (la web la enseña en la hora de cada clipper). Tiene en cuenta el cambio de hora."""
    if not REFRESH_AT:
        return None
    local = _local(now)
    mins = _refresh_minute()
    day = local.date() if local.hour * 60 + local.minute < mins else local.date() + timedelta(days=1)
    target = datetime(day.year, day.month, day.day, mins // 60, mins % 60, tzinfo=ZoneInfo(APP_TZ))
    return target.astimezone(timezone.utc).replace(tzinfo=None)


def _refresh_due(now=None):
    """¿Toca leer los perfiles y las vistas? Una vez al día a la hora fija (REFRESH_AT, en España),
    o cada REFRESH_HOURS horas si REFRESH_AT está vacío."""
    if not viewcounter.APIFY_TOKEN:
        return False
    if REFRESH_AT:
        local = _local(now)
        return (local.hour * 60 + local.minute >= _refresh_minute()
                and get_setting("refresh_day", "") != local.strftime("%Y-%m-%d"))
    if REFRESH_HOURS <= 0:
        return False
    now = now or datetime.utcnow()
    try:
        last = datetime.fromisoformat(get_setting("last_refresh_at", ""))
    except ValueError:
        return True
    return now - last >= timedelta(hours=REFRESH_HOURS)


REFRESH_TRIES = 3            # intentos al día de la lectura diaria
REFRESH_RETRY_MIN = 45       # si un intento no termina (reinicio, fallo), se reintenta pasado este tiempo


def _refresh_run():
    try:
        st = json.loads(get_setting("refresh_run", "") or "{}")
    except ValueError:
        st = {}
    today = _local().strftime("%Y-%m-%d")
    return st if st.get("day") == today else {"day": today, "tries": 0}


def job_mark(name, ok=True, info="", started=None):
    """Apunta cómo salió una tarea automática (Panel técnico → Salud → Tareas automáticas)."""
    now = datetime.utcnow()
    secs = (now - started).total_seconds() if started else None
    set_setting("job:" + name, json.dumps({"at": now.isoformat(timespec="seconds"), "ok": bool(ok), "info": str(info)[:300],
                                          "secs": round(secs) if secs is not None else None}))


def job_info(name):
    try:
        return json.loads(get_setting("job:" + name, "") or "{}")
    except ValueError:
        return {}


def run_daily_refresh(now=None):
    """La lectura diaria (perfiles, vistas, dinero). El día solo se da por hecho CUANDO TERMINA: si la web se reinicia
    a mitad o falla, se reintenta a los 45 min (hasta 3 veces) y, si no sale, avisa al móvil. Devuelve True si se completó."""
    now = now or datetime.utcnow()
    st = _refresh_run()
    if st.get("done") or st["tries"] >= REFRESH_TRIES:
        return False
    if st.get("started"):
        try:
            if now - datetime.fromisoformat(st["started"]) < timedelta(minutes=REFRESH_RETRY_MIN):
                return False                          # hay un intento en marcha (o recién fallado): se espera
        except ValueError:
            pass
    st["tries"] += 1
    st["started"] = now.isoformat(timespec="seconds")
    set_setting("refresh_run", json.dumps(st))
    set_setting("last_refresh_at", now.isoformat())
    db.session.commit()
    ok = False
    try:
        res = refresh_views()                         # primero busca los clips nuevos en los perfiles, luego las vistas
        ok = res != "Ya hay una actualización en marcha."
        if ok:
            read_audiences()                          # audiencia de las cuentas conectadas con la API oficial
            if CLIPPERS_ON:
                check_creator_balances()
            try:
                if CLIPPERS_ON:
                    snapshot_ranks()
            except Exception:  # noqa: BLE001
                db.session.rollback()
                log.exception("Fallo guardando los puestos de la clasificación")
            try:
                prune_snapshots()
            except Exception:  # noqa: BLE001
                db.session.rollback()
                log.exception("Fallo resumiendo el historial de vistas antiguo")
            try:
                purge_old_records()
            except Exception:  # noqa: BLE001
                db.session.rollback()
                log.exception("Fallo borrando datos que han pasado su plazo")
            try:
                meta_ads_sync(days=7)                     # Anuncios: lo de la última semana (Meta corrige días recientes)
            except Exception:  # noqa: BLE001
                db.session.rollback()
                log.exception("Fallo leyendo Meta Ads")
    except Exception:  # noqa: BLE001
        db.session.rollback()
        log.exception("La lectura diaria falló (intento %s)", st["tries"])
    job_mark("lectura", ok, get_setting("last_refresh", "").split(" · ", 1)[-1] if ok else
             f"No terminó (intento {st['tries']} de {REFRESH_TRIES})", started=now)
    st = _refresh_run()
    if ok:
        st["done"] = True
        set_setting("refresh_day", st["day"])
    elif st["tries"] >= REFRESH_TRIES and not st.get("alerted"):
        st["alerted"] = True
        notify_phone("⚠️ La lectura diaria no ha terminado",
                     f"Se intentó {REFRESH_TRIES} veces y no se completó: hoy no se han leído vistas ni repartido dinero. "
                     "Pulsa «Actualizar vistas» en el Panel técnico.", tags="warning")
    set_setting("refresh_run", json.dumps(st))
    db.session.commit()
    return ok


def refresh_pending():
    """¿Queda por hacer la lectura de hoy y aún se va a intentar?"""
    return _refresh_due() and _refresh_run()["tries"] < REFRESH_TRIES


SNAP_KEEP_DAYS = int(os.environ.get("SNAP_KEEP_DAYS", "90"))


def prune_snapshots(now=None):
    """El historial de vistas crece una fila por clip y día. De lo que tiene más de 90 días se deja una lectura por
    semana y clip (las gráficas antiguas siguen saliendo, con menos detalle). Una vez a la semana, solo en Postgres."""
    now = now or datetime.utcnow()
    week = now.strftime("%G-%V")
    if db.engine.dialect.name != "postgresql" or get_setting("snap_pruned", "") == week:
        return 0
    res = db.session.execute(text("""
        DELETE FROM view_snapshot v USING (
            SELECT id, row_number() OVER (PARTITION BY submission_id, date_trunc('week', taken_at) ORDER BY taken_at DESC) AS rn
            FROM view_snapshot WHERE taken_at < :lim) d
        WHERE v.id = d.id AND d.rn > 1"""), {"lim": now - timedelta(days=SNAP_KEEP_DAYS)})
    set_setting("snap_pruned", week)
    job_mark("historial", True, f"{res.rowcount or 0} lecturas antiguas resumidas")
    db.session.commit()
    return res.rowcount or 0


def check_creator_balances():
    """Una vez al día: si a algún creador no le llega el saldo de su Whop para lo que deben sus campañas, aviso al móvil."""
    today = datetime.utcnow().strftime("%Y-%m-%d")
    if get_setting("creators_checked", "") == today:
        return
    set_setting("creators_checked", today)
    short = []
    for r in (creators_overview() if creators_on() else []):
        if r["missing"]:
            short.append(f"{r['c'].name}: debe {money(r['owed'])}, tiene {money(r['balance'])} (faltan {money(r['missing'])})")
    set_setting("creators_short_list", json.dumps(short))                # sale como aviso en el panel (los del móvil están apagados)
    job_mark("saldos", not short, f"{len(short)} {'creador' if len(short) == 1 else 'creadores'} sin saldo suficiente" if short
             else "A todos los creadores les llega el saldo")


_leader_lock = GlobalLock(731900)       # quién lleva el reloj interno cuando hay varios procesos


def _auto_refresh_loop():
    """Reloj interno: cada 10 minutos mira si toca la lectura diaria (o la de cada REFRESH_HOURS horas)."""
    time.sleep(10)
    try:
        with app.app_context():
            plans_warm()
    except Exception:  # noqa: BLE001
        log.exception("No se pudieron preparar las cifras de los clientes")
    time.sleep(80)                          # deja arrancar la web primero
    leader = False
    while True:
        try:
            with app.app_context():
                if not leader:                            # con varios procesos, solo uno lleva las tareas automáticas
                    leader = _leader_lock.acquire()
                if not leader:
                    time.sleep(600)
                    continue
                set_setting("clock_tick", datetime.utcnow().isoformat(timespec="seconds"))   # el reloj interno sigue vivo
                db.session.commit()
                if get_setting("dist_api_backfill_20dic") != "1":   # una sola vez: 30 días de las cuentas con API ya conectadas
                    set_setting("dist_api_backfill_20dic", "1")
                    db.session.commit()
                    dist_import_start(dist_api_backfill_all)
                if get_setting("aud_demo_off_21dic") != "1":     # una sola vez (21 dic, Mustapha): fuera la audiencia de demostración
                    try:
                        log.info("Audiencia de demostración borrada: %s filas", purge_demo_audience())
                    except Exception:  # noqa: BLE001
                        db.session.rollback()
                        log.exception("Fallo borrando la audiencia de demostración")
                    set_setting("aud_demo_off_21dic", "1")
                if get_setting("dist_orphans_19dic") != "1":     # una sola vez: restos de cuentas quitadas de planes
                    try:
                        log.info("Restos de planes borrados: %s vídeos", purge_dist_orphans())
                    except Exception:  # noqa: BLE001
                        db.session.rollback()
                        log.exception("Fallo borrando los restos de los planes")
                    set_setting("dist_orphans_19dic", "1")
                if CLIPPERS_ON:
                    call_reminders()
                try:
                    ghl_retry()
                except Exception:  # noqa: BLE001
                    db.session.rollback()
                    log.exception("Fallo reintentando los envíos a GoHighLevel")
                try:
                    poll_bunny_copies()
                except Exception:  # noqa: BLE001
                    log.exception("Fallo mirando las copias de Bunny")
                fresh = False
                slot = ytdlp_check_slot()
                if slot and search_engine() == "ytdlp" and not refresh_pending():
                    set_setting("ytdlp_check_slot", slot)
                    db.session.commit()
                    t0 = datetime.utcnow()
                    try:
                        ytdlp_check()
                        job_mark("ytdlp", True, "Comprobación hecha", started=t0)
                    except Exception as e:  # noqa: BLE001
                        log.exception("Fallo en la comprobación con yt-dlp")
                        job_mark("ytdlp", False, str(e)[:200], started=t0)
                    db.session.commit()
                if _refresh_due():
                    fresh = run_daily_refresh()           # el día se marca al terminar; si se corta, se reintenta
                if backup_due() and not refresh_pending():
                    run_offsite_backup()                  # copia de la noche a Bunny Storage
                due, day = reminders_due()
                if due:                                   # justo después de la lectura (el aviso «no has publicado en 24 h» se quitó el 24 nov)
                    set_setting("reminders_sent", day)
                    db.session.commit()
                    if not fresh and not REFRESH_AT:
                        discover_clips()
                    if auto_on("inactividad"):            # solo si Mustapha lo enciende en Avisos → «Automáticos»
                        inactivity_reminders()
                        db.session.commit()
        except Exception:  # noqa: BLE001
            log.exception("Fallo en la actualización automática de vistas")
        time.sleep(600)


if PRODUCTION and (REFRESH_AT or REFRESH_HOURS > 0) and not os.environ.get("PYTEST_CURRENT_TEST"):
    threading.Thread(target=_auto_refresh_loop, daemon=True, name="auto-refresh").start()


# ---------------------------------------------------------------- seguridad
def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


CSRF_EXEMPT = {"auto_booked", "meta_data_deletion", "landing_lead", "book_call", "browser_error", "mail_unsubscribe", "traffic_event", "web_event", "ghl_hook",
               "mcp", "mcp_client", "claude_join", "claude_token"}     # Meta (firmada) y el formulario de la landing de clipprofit.es (otra web)


@app.before_request
def _start_timer():
    g._t0 = time.perf_counter()


CANON_HOST = urlparse(BASE_URL).netloc.lower() if BASE_URL else ""
NO_CANON = {"health", "static"}          # el chequeo de Railway y los archivos no se mandan al dominio


@app.before_request
def _canonical_host():
    """Con BASE_URL puesto (https://app.clipprofit.es), quien entre por la dirección de Railway pasa al dominio propio.
    Solo visitas normales (GET); los avisos de otros servicios (POST) siguen funcionando por cualquiera de las dos."""
    if (CANON_HOST and request.method in ("GET", "HEAD") and request.host.lower() != CANON_HOST
            and request.host.lower().endswith(".up.railway.app") and request.endpoint not in NO_CANON
            and not request.path.startswith("/cron/")):
        return redirect(BASE_URL + request.full_path.rstrip("?"), code=301)


GO_DOMAIN = (os.environ.get("GO_DOMAIN", "") or "").strip().lower().removeprefix("https://").removeprefix("http://").strip("/")


@app.before_request
def _go_domain():
    """Dominio neutro de los enlaces de las cuentas (20 dic, Mustapha): en ese dominio, /<código> cuenta el clic y lleva
    a la web del cliente; cualquier otra cosa lleva a la landing. No enseña nada de la web."""
    if not GO_DOMAIN or request.host.split(":")[0].lower() != GO_DOMAIN or request.endpoint in ("health",):
        return None
    code = request.path.strip("/").split("/")[0]
    return go_redirect(code) if code else redirect(LANDING_URL)


@app.before_request
def _staging_auto_admin():
    """Web de pruebas (18 dic, Mustapha: «que sea abrir el enlace y ya, directo al panel»): sin pantalla de entrar;
    quien abre la web entra como el admin de ADMIN_EMAIL y la portada y el acceso llevan al panel. Solo con STAGING=1:
    allí no hay datos reales ni claves que gasten o muevan dinero."""
    if not STAGING or request.endpoint in ("static", "health") or not ADMIN_EMAILS:
        return None
    if not current_user.is_authenticated:
        sign_in(sorted(ADMIN_EMAILS)[0], "Admin")
    if not get_setting("agency_demo"):            # la primera vez, la web de pruebas se llena sola de datos de ejemplo
        try:
            set_setting("agency_demo", "cargando")     # que el otro proceso no lo cargue a la vez
            load_agency_demo()
        except Exception:  # noqa: BLE001
            db.session.rollback()
            log.exception("No se pudieron cargar los datos de ejemplo del panel nuevo")
    if request.method == "GET" and request.path in ("/", "/login", "/pruebas"):
        return redirect(url_for("admin_home"))
    return None


SEEN_EVERY = 120      # cada cuánto se guarda la última visita de un usuario (segundos)
ONLINE_FOR = 300      # si entró hace menos de esto, sale «En línea»


# Las pantallas de los clippers y del panel antiguo (también los Ajustes de cada usuario, /cuenta: 30 dic, Mustapha «quita todo de la web
# anterior»). Cerradas para quien usa el panel nuevo: con un enlace viejo se acaba en el panel. Los clippers sí las abren (31 dic).
CLIPPER_PAGES = frozenset("""
    campaigns_page join_whatsapp clips_auto campaign post_like post_comment delete_comment post_image campaign_waitlist join_campaign
    add_campaign_account verify_bio remove_account bio_state my_clips delete_clip ranking_page onboarding earnings withdraw use_invite
    modero campaign_support_send whop_connect whop_callback appeal_clip home_feature_image courses course course_cover lesson
    lesson_progress lesson_file stats_video_prepare stats_video_done support support_mini support_poll chat_image register start launch
    launch_thanks read_notices notification_settings push_subscribe push_unsubscribe
    admin_campaigns admin_requests admin_campaign_requests admin_campaign_review admin_campaign_clippers admin_mods admin_panel_test
    admin_invites admin_campaign_support admin_campaign_mods admin_clips admin_payouts admin_payouts_csv admin_whop_app_test
    admin_campaign_form admin_featured admin_campaign_duplicate admin_campaign_state admin_campaign_channels admin_campaign_content
    admin_creators admin_creator_form admin_campaign admin_campaign_csv admin_review admin_review_bulk admin_campaign_close admin_clipper
    admin_campaign_pay admin_clippers admin_ban admin_courses admin_course admin_lesson admin_lesson_video admin_lesson_video_status
    admin_notify admin_auto_notices admin_inbox admin_chat admin_chat_poll admin_campaign_account admin_campaign_member admin_demo
    admin_my_demo admin_delete_my_data admin_delete_test_users admin_vapid_keys
    account net_videos set_theme admin_activity admin_activity_delete admin_find
    clip_posts clip_post clip_post_del clip_post_upload clip_post_mini clip_post_video
""".split())
NO_ACCESS_MSG = "Esta cuenta no tiene acceso. Pide a quien lleva el equipo que te añada."


def panel_user(user):
    """¿Es del equipo? Los admins y las personas añadidas en «Equipo». Nadie más entra en la web."""
    return bool(user and (getattr(user, "is_admin", False) or team_keys(user)))


def live_statuses():
    """Las campañas que se leen cada noche: los clientes y, con la web de los clippers puesta, también las suyas (leer cuesta dinero)."""
    return ("activa", DIST_STATUS) if CLIPPERS_ON else (DIST_STATUS,)


def clippers_here():
    """¿Se enseña aquí la parte de los clippers? En toda la web menos en el panel nuevo del equipo, que se queda sin nada de ella (31 dic).
    El técnico la lleva desde «Panel antiguo», en el menú de su foto."""
    return CLIPPERS_ON and not panel_nuevo()


@app.before_request
def _only_team():
    """Quien usa el panel nuevo no abre lo de los clippers ni con el enlace. Con la parte de clippers cerrada (CLIPPERS=0), nadie, y a quien no
    es del equipo se le cierra la sesión."""
    if request.endpoint in ("static", "favicon", "health"):
        return None
    if request.endpoint in CLIPPER_PAGES and not clippers_here() and not (CLIPPERS_ON and (
            request.endpoint == "admin_panel_test" or not current_user.is_authenticated)):
        if request.method not in ("GET", "HEAD"):
            abort(404)
        return redirect(LANDING_URL if request.endpoint in ("launch", "launch_thanks") else url_for("index"))
    if not CLIPPERS_ON and current_user.is_authenticated and not panel_user(current_user):
        session.clear()
        logout_user()                       # después de vaciar la sesión: así también borra la cookie de «recordarme»
    return None


@app.before_request
def before():
    if request.method == "POST" and request.endpoint not in CSRF_EXEMPT:
        sent, expected = request.form.get("_csrf", ""), session.get("_csrf", "")
        if not sent or not expected or not secrets.compare_digest(sent, expected):
            stat_add(csrf=1)
            abort(400, description="csrf")
    if request.endpoint in ("static", "favicon"):                             # los archivos de diseño son iguales para todos: ni se mira quién los pide
        return None
    if current_user.is_authenticated:
        if request.method == "GET" and "text/html" in request.headers.get("Accept", ""):
            csrf_token()                                         # desde la primera página: dos a la vez no pueden inventar dos códigos distintos
        now = datetime.utcnow()
        if (current_user.is_admin and (request.endpoint or "").startswith("admin_")
                and (not current_user.admin_seen_at or (now - current_user.admin_seen_at).total_seconds() > 300)):
            current_user.admin_seen_at = now                     # Panel técnico → Salud: últimos accesos al panel
            current_user.admin_seen_ua = (request.headers.get("User-Agent") or "")[:200]
            db.session.commit()
        if not current_user.last_seen_at or (now - current_user.last_seen_at).total_seconds() > SEEN_EVERY:
            current_user.last_seen_at = now
            db.session.commit()
        if needs_confirm(current_user) and request.endpoint not in CONFIRM_FREE:
            if request.method == "GET" and not request.path.startswith("/api/"):
                return redirect(url_for("confirm_pending"))
            abort(403)
        if current_user.is_banned and request.endpoint not in ("logout", "static", "terms", "privacy", "health",
                                                               "support", "support_poll", "notices"):
            return render_template("banned.html"), 403
        # Cuenta nueva: hasta completar «Crea tu perfil» (nombre, @usuario y país) no se entra en la web (Mustapha)
        if (not current_user.onboarded_at and not current_user.is_admin and request.endpoint not in ONBOARDING_FREE
                and not mod_campaigns(current_user) and not staff_keys(current_user) and not team_keys(current_user)):
            if request.method == "GET" and not request.path.startswith("/api/"):
                return redirect(url_for("onboarding"))
    return None


TERMS_NEEDED_MSG = "Para seguir, marca la casilla: tienes que aceptar los Términos y condiciones."


def needs_terms(user):
    """Le falta aceptar la versión vigente de los Términos (los admins no: son el equipo). Solo se pide al crear la cuenta
    (registro con correo o «Crea tu perfil»); a quien ya tenía cuenta no se le vuelve a pedir (29 nov, Mustapha)."""
    return bool(user and not getattr(user, "is_admin", False) and (user.terms_version or "") != TERMS_VERSION)


ONBOARDING_FREE = {"onboarding", "logout", "static", "terms", "privacy", "legal_notice", "cookies_page", "health", "avatar",
                   "confirm_pending", "confirm_email", "mail_unsubscribe", "mail_prefs",
                   "browser_error", "notices", "google_callback", "login_google", "book_call", "login", None}


_BOOT = time.time()                                       # cuándo arrancó este proceso (Panel técnico → Salud)
STAT_SKIP = {"static", "health", "notices", "support_poll", "browser_error", "clip_cover", "account_photo", "cover",
             "avatar", "landing_cover", "report_photo", "report_videos_list", "ghl_hook", "admin_inbox_photo",
             "admin_movil_equipo", "admin_movil_foto", "admin_movil_copia", "admin_post_mini", "admin_post_video", "clip_post_mini", "clip_post_video", "clip_post_upload", "post_cover", "post_photo", "post_ok_video", "admin_post_upload", "mcp", "mcp_client", "claude_upload", "web_script", "web_event"}   # archivos y consultas automáticas: no cuentan como páginas
_stat, _stat_lock = {"hour": None, "flushed": 0.0, "n": {}}, threading.Lock()


def stat_add(**inc):
    """Suma cifras a la hora actual (en memoria); cada minuto, o al cambiar de hora, se pasan a StatHour."""
    hour = datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    with _stat_lock:
        if _stat["hour"] != hour:
            old, _stat["hour"], _stat["n"] = (_stat["hour"], dict(_stat["n"])), hour, {}
        else:
            old = None
        for k, v in inc.items():
            _stat["n"][k] = _stat["n"].get(k, 0) + v
        due = time.time() - _stat["flushed"] >= 60
    if old and old[0] and old[1]:
        _stat_write(*old)
    if due:
        stat_flush()


def stat_flush():
    with _stat_lock:
        hour, n = _stat["hour"], dict(_stat["n"])
        _stat["n"], _stat["flushed"] = {}, time.time()
    if hour and n:
        _stat_write(hour, n)


def _stat_write(hour, n):
    """Suma en su propia conexión (no toca la de la página); si falla, se pierde ese minuto y ya está."""
    t = StatHour.__table__
    vals = {k: getattr(t.c, k) + v for k, v in n.items() if k in t.c}
    if not vals:
        return
    try:
        with db.engine.begin() as conn:
            if not conn.execute(t.update().where(t.c.hour == hour).values(**vals)).rowcount:
                conn.execute(t.insert().values(hour=hour, **{k: v for k, v in n.items() if k in t.c}))
    except Exception:  # noqa: BLE001 — dos procesos a la vez: el otro creó la fila, se suma encima
        try:
            with db.engine.begin() as conn:
                conn.execute(t.update().where(t.c.hour == hour).values(**vals))
        except Exception:  # noqa: BLE001
            logging.getLogger("salud").debug("No se pudieron guardar las cifras de la hora", exc_info=True)


SLOW_MS = int(os.environ.get("SLOW_MS", "1500"))          # a partir de aquí una página cuenta como lenta
SLOW_SKIP = {"static", "admin_backup", "admin_refresh", "admin_probe", "admin_probe_covers", "clip_cover", "account_photo",
             "api_callback", "google_callback"}             # descargas, lecturas a mano y cosas que dependen de fuera
_slow, _slow_lock = [], threading.Lock()                   # (cuándo, pantalla, ms) de las últimas 24 h, en este proceso


def note_slow(endpoint, ms):
    now = time.time()
    with _slow_lock:
        _slow[:] = [x for x in _slow if now - x[0] < 86400][-400:]
        _slow.append((now, endpoint, int(ms)))


def slow_pages():
    """[(pantalla, veces, peor tiempo en ms)] de las últimas 24 h en este proceso, de la más repetida a la menos."""
    now, agg = time.time(), {}
    with _slow_lock:
        rows = [x for x in _slow if now - x[0] < 86400]
    for _t, ep, ms in rows:
        n, worst = agg.get(ep, (0, 0))
        agg[ep] = (n + 1, max(worst, ms))
    return sorted(((ep, n, w) for ep, (n, w) in agg.items()), key=lambda r: -r[1])


CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "font-src 'self'; img-src 'self' data: https:; connect-src 'self' https://video.bunnycdn.com; "
       "frame-src https://www.tiktok.com https://www.instagram.com https://www.youtube-nocookie.com "
       "https://iframe.mediadelivery.net https://player.vimeo.com https://www.facebook.com; "
       "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


def _url_ok(url):
    """¿Es una dirección con dominio? (una mal escrita, como «https://[::1», ya no da error 500)."""
    try:
        return bool(urlparse(url).netloc)
    except ValueError:
        return False


CLIENT_COLORS = ["#3566f0", "#e8577a", "#f08a24", "#14b8a6", "#8b6cf0", "#0ea5e9", "#d946ef", "#65a30d"]


@app.template_global()
def client_color(plan_id):
    """El color del círculo de cada cliente: el mismo en Clientes, Cuentas, Resumen e Informes (antes había dos paletas)."""
    return CLIENT_COLORS[int(plan_id or 0) % len(CLIENT_COLORS)]


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    if not getattr(g, "_framable", False):
        resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    resp.headers.setdefault("Content-Security-Policy", CSP)
    # Con Turbo, un formulario que responde con una página (sin redirigir) tiene que llevar un código 4xx para que se pinte
    if (request.method == "POST" and resp.status_code == 200 and request.headers.get("X-Turbo-Request-Id")
            and resp.mimetype == "text/html"):
        resp.status_code = 422
    if getattr(g, "_t0", None):     # cuánto tarda el servidor en preparar la página (sin contar internet)
        ms = (time.perf_counter() - g._t0) * 1000
        n, sql = g.get("_sql", (0, 0))
        resp.headers["Server-Timing"] = f"app;dur={ms:.0f}, db;dur={sql * 1000:.0f};desc=\"{n}\""
        if ms >= SLOW_MS and request.endpoint not in SLOW_SKIP:
            note_slow(request.endpoint or request.path, ms)
        if request.endpoint not in STAT_SKIP and not request.path.startswith("/static/"):
            stat_add(requests=1, ms_total=ms, slow=int(ms >= SLOW_MS and request.endpoint not in SLOW_SKIP),
                     errors=int(resp.status_code >= 500))
    if PRODUCTION:
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    # 21 dic (auditoría): las páginas del panel (teléfonos, correos, cifras) no se quedan guardadas en el navegador
    if request.path.startswith("/admin") and resp.mimetype == "text/html":
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


ERROR_TEXT = {
    400: ("La página ha caducado", "Vuelve atrás, recarga la página e inténtalo otra vez."),
    403: ("No tienes acceso", "Esta sección no está disponible para tu cuenta."),
    404: ("No encontramos esta página", "Puede que el enlace esté mal o que la campaña ya no exista."),
    413: ("El archivo es demasiado grande", "Sube una imagen de menos de 8 MB."),
    500: ("Algo ha fallado", "Ya estamos avisados. Inténtalo de nuevo en unos minutos."),
}


@app.errorhandler(HTTPException)
def http_error(e):
    if BOT_PATHS.search(request.path):
        stat_add(bots=1)
    elif e.code >= 400 and request.endpoint != "static":
        note_error(f"{e.code} {e.description or e.name}"[:200], kind="pagina", http_code=e.code)
    title, body = ERROR_TEXT.get(e.code, (e.name, e.description or ""))
    if e.code == 404 and not clippers_here():
        body = "Puede que el enlace esté mal o que ya no exista."
    return render_template("error.html", code=e.code, title=title, body=body), e.code


ERROR_CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"     # sin 0/O ni 1/I, para que no se confundan al copiarlo
ERROR_KINDS = {"servidor": "Fallo de la web", "aviso": "Aviso a un usuario", "pagina": "Página no válida",
               "navegador": "Fallo en el navegador", "tarea": "Tarea automática", "google": "Acceso con Google"}
_err_local = threading.local()
BOT_PATHS = re.compile(r"(\.php|wp-|\.env|\.git|/cgi-bin|/admin\.|xmlrpc|/vendor/|\.aspx?|/boaform|/HNAP)", re.I)


def _cause(exc_name, text=""):
    """La causa probable de un fallo, en palabras normales."""
    t = f"{exc_name} {text}"
    for keys, why in (
            (("OperationalError", "DisconnectionError", "could not connect", "server closed the connection"),
             "La base de datos no respondió a tiempo o se cortó la conexión."),
            (("IntegrityError", "UniqueViolation", "duplicate key"), "Se intentó guardar algo repetido o incompleto en la base de datos."),
            (("Timeout", "timed out"), "Un servicio de fuera (Apify, Whop, Google, Bunny…) tardó demasiado en responder."),
            (("ConnectionError", "Max retries", "Name or service not known"), "No se pudo conectar con un servicio de fuera."),
            (("UndefinedError", "TemplateSyntaxError", "TemplateNotFound"), "Fallo al dibujar la pantalla: hay que arreglarlo en el código."),
            (("MemoryError",), "La web se quedó sin memoria."),
            (("KeyError", "AttributeError", "TypeError", "ValueError", "IndexError", "NameError", "ZeroDivisionError",
              "AssertionError"), "Fallo en el código de la web (un dato no estaba como se esperaba): hay que arreglarlo."),
            (("csrf",), "El formulario estaba caducado (página abierta mucho rato o en otra pestaña).")):
        if any(k in t for k in keys):
            return why
    return "Fallo inesperado."


def _who(uid):
    if not uid:
        return "un visitante sin sesión"
    try:
        u = db.session.get(User, uid)
        return f"{u.name} ({u.email})" if u else f"el usuario #{uid}"
    except Exception:
        return f"el usuario #{uid}"


def explain_error(kind, what, path, uid, code=None):
    who, page = _who(uid), path or "—"
    if kind == "servidor":
        return f"A {who} le falló la página {page} y vio la pantalla de error. {_cause(what)}"
    if kind == "aviso":
        return f"A {who} le salió este aviso en {page}: «{what}»."
    if kind == "pagina":
        return {404: f"{who.capitalize()} intentó abrir {page}, que no existe (enlace roto o mal escrito).",
                403: f"{who.capitalize()} intentó abrir {page} sin tener permiso.",
                400: f"La web rechazó lo que envió {who} en {page}. {_cause(what)}",
                405: f"{who.capitalize()} abrió {page} de una forma que esa página no admite.",
                413: f"{who.capitalize()} intentó subir un archivo demasiado grande en {page}.",
                429: f"{who.capitalize()} hizo demasiadas peticiones seguidas en {page} y la web le frenó."}.get(
            code, f"{who.capitalize()} recibió el error {code} en {page}.")
    if kind == "navegador":
        return f"En el navegador de {who}, en {page}, falló algo de la pantalla: {what}"
    if kind == "google":
        return f"{who.capitalize()} no pudo entrar con Google: {what}"
    return f"Tarea automática de la web: {what}. {_cause(what)}"


def note_error(what, detail="", kind="servidor", http_code=None, path=None):
    """Apunta un fallo (en su propia conexión, sin tocar lo que esté haciendo la página) y devuelve su código.
    El mismo fallo en la misma página y del mismo usuario en 10 minutos no se repite: suma una vez más."""
    if getattr(_err_local, "busy", False):
        return ""
    _err_local.busy = True
    code = "".join(secrets.choice(ERROR_CODE_CHARS) for _ in range(6))
    try:
        try:
            uid = current_user.id if has_request_context() and current_user.is_authenticated else None
        except Exception:
            uid = None
        path = (path if path is not None else (request.full_path.rstrip("?") if has_request_context() else ""))[:300]
        what = str(what)[:200]
        now = datetime.utcnow()
        log.warning("Fallo %s · %s · %s · %s", code, kind, what, path, extra={"noted": True})
        explain = explain_error(kind, what, path, uid, http_code)[:2000]
        t = ErrorLog.__table__
        with db.engine.begin() as conn:
            prev = conn.execute(db.select(t.c.id, t.c.code).where(
                t.c.kind == kind, t.c.what == what, t.c.path == path,
                (t.c.user_id == uid) if uid else t.c.user_id.is_(None),
                db.func.coalesce(t.c.last_at, t.c.created_at) >= now - timedelta(minutes=10)).limit(1)).first()
            if prev:
                conn.execute(t.update().where(t.c.id == prev.id).values(times=t.c.times + 1, last_at=now))
                code = prev.code
            else:
                conn.execute(t.insert().values(code=code, kind=kind, what=what, explain=explain, path=path, user_id=uid,
                                               detail=str(detail)[:20000], times=1, created_at=now, last_at=now))
            if secrets.randbelow(50) == 0:                       # de vez en cuando, fuera los de hace más de un mes
                conn.execute(t.delete().where(t.c.created_at < now - timedelta(days=30)))
    except Exception:
        logging.getLogger("errores").warning("No se pudo guardar el fallo %s", code, exc_info=True)
    finally:
        _err_local.busy = False
    return code


def flash(message, category="message"):
    """Igual que el de Flask, pero cada aviso de error que ve un usuario queda apuntado en Panel técnico → Errores."""
    _flask_flash(message, category)
    if category == "error":
        note_error(str(message), kind="aviso")


class _ErrorsToPanel(logging.Handler):
    """Todo lo que la web apunta como error (también las tareas automáticas: lectura, Apify, Whop, Bunny…) va al panel."""
    def emit(self, record):
        if getattr(record, "noted", False) or getattr(_err_local, "busy", False) or record.name in ("errores",):
            return
        try:
            import traceback
            detail = "".join(traceback.format_exception(*record.exc_info)) if record.exc_info else ""
            what = record.getMessage()
            if record.exc_info and record.exc_info[1] is not None:
                what = f"{what} ({type(record.exc_info[1]).__name__}: {record.exc_info[1]})"
            kind = "servidor" if has_request_context() else "tarea"
            if has_app_context_():
                note_error(what, detail, kind=kind)
            else:
                with app.app_context():
                    note_error(what, detail, kind=kind)
        except Exception:
            pass


def has_app_context_():
    from flask import has_app_context
    return has_app_context()


if not os.environ.get("PYTEST_CURRENT_TEST") and "pytest" not in sys.modules:
    _h = _ErrorsToPanel(level=logging.ERROR)
    logging.getLogger().addHandler(_h)


@app.errorhandler(Exception)
def unhandled_error(e):
    import traceback
    db.session.rollback()
    log.error("Error no controlado: %s", e, exc_info=True, extra={"noted": True})
    code = note_error(f"{type(e).__name__}: {e}"[:200], traceback.format_exc())
    title, body = ERROR_TEXT[500]
    return render_template("error.html", code=500, title=title, body=body, error_code=code), 500


# Qué puede abrir cada rol. El dueño, todo. Lo que no está en la lista es solo para el dueño (dinero, campañas, ajustes…).
ROLE_ENDPOINTS = {
    "reviewer": {"admin_home", "admin_clips", "admin_requests", "admin_review", "admin_review_bulk", "admin_campaign_member",
                 "admin_campaign_review", "admin_campaign_requests", "admin_campaign_clippers",
                 "admin_campaign_account", "admin_campaign", "admin_campaigns", "admin_clipper", "admin_find"},
    "support": {"admin_home", "admin_inbox", "admin_chat", "admin_chat_poll", "admin_clipper", "admin_find"},
}


TECH_ENDPOINTS = {"admin_settings", "admin_backups_ok", "admin_backup_now", "admin_delete_test_users", "admin_delete_my_data", "admin_errors", "admin_notes", "admin_probe", "admin_refresh", "admin_whop_app_test", "admin_vapid_keys", "admin_backup",
                  "admin_demo", "admin_my_demo", "admin_wipe", "admin_activity", "admin_activity_delete", "admin_creators", "admin_creator_form",
                  # 20 dic (Mustapha: «el cambiazo»): el panel nuevo es el de todos; solo Ajustes y lo que cuelga de
                  # él (datos de ejemplo, conectar Meta Ads) sigue siendo del técnico
                  "admin_agency_demo", "admin_meta_ads_connect", "admin_meta_ads_back", "admin_meta_ads", "admin_ag_data"}


# «Móviles» (30 dic, Mustapha): si TECH_EMAILS está vacío no lo abre nadie, en vez de todos los dueños. La IA de pago, solo él
ONLY_TECH = {"admin_movil_ia", "admin_movil_copia"}
# Los móviles compartidos (30 dic: «que todo el equipo utilice los mismos móviles, cada uno desde su propio Claude Code»): el resto entra cuando él lo abre
MOVIL_TEAM = {"admin_movil", "admin_movil_equipo", "admin_movil_foto"}


def is_tech(user=None):
    user = user or current_user
    if not getattr(user, "is_admin", False) or (user.admin_role or "owner") != "owner":
        return False
    return (user.email or "").lower() in TECH_EMAILS if TECH_EMAILS else True


def admin_can(endpoint, user=None):
    user = user or current_user
    if endpoint in ONLY_TECH:
        return bool(TECH_EMAILS) and is_tech(user)
    if endpoint in MOVIL_TEAM and not (TECH_EMAILS and (is_tech(user) or get_setting("movil_equipo", "") == "1")):
        return False
    if not getattr(user, "is_admin", False):
        if endpoint in TECH_ENDPOINTS:                          # lo del técnico no lo abre nadie más, tenga el permiso que tenga
            return False
        if endpoint in team_endpoints(user):                    # persona del Equipo del panel nuevo
            return True
        return endpoint in staff_endpoints(user)                # mod con funciones generales
    if endpoint in ("admin_creators", "admin_creator_form") and not creators_on():
        return False
    if endpoint in TECH_ENDPOINTS:
        return is_tech(user)
    role = user.admin_role or "owner"
    return role == "owner" or endpoint in ROLE_ENDPOINTS.get(role, set())


def _private_guard(kw):
    """Un plan «solo lo veo yo» no existe para los demás tampoco por las rutas de campaña (21 dic, auditoría)."""
    cid = kw.get("cid")
    if cid:
        c = db.session.get(Campaign, cid)
        if c is not None and c.private_to and c.private_to != current_user.id:
            abort(404)


def admin_required(f):
    @wraps(f)
    @login_required
    def wrapper(*a, **kw):
        if not admin_can(request.endpoint):          # admin según su rol, o mod con esa función general
            abort(403)
        _private_guard(kw)
        return f(*a, **kw)
    return wrapper


def staff_required(campaign_of):
    """Admin con permiso, o mod de la campaña que toca (campaign_of saca el id de campaña de los argumentos)."""
    def deco(f):
        @wraps(f)
        @login_required
        def wrapper(*a, **kw):
            _private_guard(kw)
            if current_user.is_admin:
                _private_guard({"cid": campaign_of(kw)})      # también si se llega por un clip o una cuenta (22 dic, auditoría)
                if not admin_can(request.endpoint):
                    abort(403)
                return f(*a, **kw)
            cid = campaign_of(kw)
            if request.endpoint in MOD_ENDPOINTS and cid and mod_can(current_user, cid, ENDPOINT_PERM.get(request.endpoint, "")):
                g.mod_cid = cid
                return f(*a, **kw)
            if admin_can(request.endpoint):          # mod con funciones generales (p. ej. crear campañas, sin campaña aún)
                return f(*a, **kw)
            abort(403)
        return wrapper
    return deco


def staff_can(endpoint, cid):
    """Para las plantillas: ¿puede el usuario entrar en esta pantalla de la campaña?"""
    if getattr(current_user, "is_admin", False):
        return admin_can(endpoint)
    return ((endpoint in MOD_ENDPOINTS and mod_can(current_user, cid, ENDPOINT_PERM.get(endpoint, "")))
            or admin_can(endpoint))                       # mod con funciones generales


def acting_as_mod():
    return not getattr(current_user, "is_admin", False)


def _sub_camp(kw):
    s_ = db.session.get(Submission, kw.get("sid") or 0)
    return s_.campaign_id if s_ else None


def _member_camp(kw):
    m_ = db.session.get(CampaignMember, kw.get("mid") or 0)
    return m_.campaign_id if m_ else None


def _account_camp(kw):
    a_ = db.session.get(CampaignAccount, kw.get("aid") or 0)
    return a_.campaign_id if a_ else None


def _bulk_camp(kw):
    """Revisión en bloque: vale si todos los clips marcados son de campañas que modera."""
    ids = [int(x) for x in request.form.getlist("ids") if x.isdigit()][:200]
    cids = {c for (c,) in db.session.query(Submission.campaign_id).filter(Submission.id.in_(ids or [0]))}
    return cids.pop() if len(cids) == 1 else None


# ---------------------------------------------------------------- plantillas
def _cover_meta(data):
    """Color de fondo para la tarjeta destacada y una miniatura difuminada (en texto) a partir de la portada."""
    import base64
    from PIL import Image
    img = Image.open(io.BytesIO(data), formats=IMG_FORMATS).convert("RGB")
    small = img.resize((24, 24))
    r = g = b = n = 0.0
    for pr, pg, pb in small.getdata():
        w = 1 + (max(pr, pg, pb) - min(pr, pg, pb)) / 40      # más peso a los colores vivos que a los grises
        r += pr * w; g += pg * w; b += pb * w; n += w
    r, g, b = r / n, g / n, b / n
    k = 0.42 * 255 / max(r, g, b, 1)
    deep = f"rgb({round(r * k)},{round(g * k)},{round(b * k)})"
    mid = f"rgb({round(r * .62)},{round(g * .62)},{round(b * .62)})"
    tint = f"radial-gradient(120% 140% at 0% 0%, {mid} 0%, {deep} 45%, #0b0b0c 100%)"
    tiny = img.copy()
    tiny.thumbnail((20, 20))
    out = io.BytesIO()
    tiny.save(out, "WEBP", quality=45)
    return tint, "data:image/webp;base64," + base64.b64encode(out.getvalue()).decode()


def cover_meta(camp):
    """(color de la tarjeta, miniatura difuminada). Se calcula una vez por portada y se guarda."""
    if not camp.cover_version:
        return "", ""
    if camp.cover_meta_v != camp.cover_version or not camp.cover_lqip:
        try:
            camp.cover_tint, camp.cover_lqip = _cover_meta(camp.cover_data)
            camp.cover_meta_v = camp.cover_version
            db.session.commit()
        except Exception:  # noqa: BLE001
            log.exception("No se pudo preparar la miniatura de la portada %s", camp.id)
            db.session.rollback()
            return "", ""
    return camp.cover_tint or "", camp.cover_lqip or ""


def cover_src(camp, size=None):
    if camp.cover_version:
        return url_for("cover", cid=camp.id, v=camp.cover_version, t=size if size in COVER_SIZES else None)
    return camp.cover_url or ""


def split_logo(name):
    """Separa el nombre para el logo antiguo (ya no se usa en las plantillas)."""
    flat = name.replace(" ", "")
    if len(flat) > 5 and flat.lower().endswith("clips"):
        return flat[:-5].upper(), "CLIPS"
    return name.upper(), ""


LOGO_MAIN, LOGO_SUB = split_logo(APP_NAME)


_static_versions = {}


def static_url(filename):
    """Dirección del archivo con su versión: si cambia, el móvil descarga el nuevo; si no, usa el guardado."""
    if filename not in _static_versions:
        try:
            _static_versions[filename] = int(os.path.getmtime(os.path.join(app.static_folder, filename)))
        except OSError:
            _static_versions[filename] = 0
    return url_for("static", filename=filename, v=_static_versions[filename])


@app.context_processor
def inject_globals():
    return {"csrf_token": csrf_token, "CLIPPERS_ON": clippers_here(), "CLIPPERS_OPEN": CLIPPERS_ON, "api_pick_view": api_pick_view, "DARK_MODE": DARK_MODE, "REQUIRE_CREATOR": REQUIRE_CREATOR, "admin_can": admin_can, "team_keys": team_keys, "legal_info": legal_info, "LEGAL_FIELDS": LEGAL_FIELDS, "LEGAL_UPDATED": LEGAL_UPDATED, "SENTRY_ON": bool(SENTRY_DSN), "site_verify": site_verify, "camp_admin_url": camp_admin_url, "is_tech": is_tech, "panel_nuevo": panel_nuevo, "pulido_on": pulido_on, "pulido_aqui": pulido_aqui, "ag_alert_count": ag_alert_count, "CLIPPER_WITHDRAW": CLIPPER_WITHDRAW, "storage_ready": storage_ready, "BACKUP_AT": BACKUP_AT, "staff_keys": staff_keys, "staff_home_url": staff_home_url, "bell_data": bell_data, "wallet_ready": wallet_ready, "ADMIN_ROLES": ADMIN_ROLES, "static_url": static_url, "APP_NAME": APP_NAME, "CUR": CURRENCY, "CUR_CODE": CURRENCY_CODE,
            "PLATFORMS": PLATFORMS, "cover_src": cover_src, "chan_icon": chan_icon, "cover_meta": cover_meta, "min_pay": min_pay, "MIN_WITHDRAW": MIN_WITHDRAW,
            "PAYOUT_METHODS": PAYOUT_METHODS, "PAYOUT_AVAILABLE": PAYOUT_AVAILABLE, "USDT_METHOD": USDT_METHOD, "WHOP_METHOD": WHOP_METHOD, "WHOP_CLIENT_ID": WHOP_CLIENT_ID, "WHOP_AUTO_MAX": WHOP_AUTO_MAX, "whop_enabled": whop_enabled, "account_verified": account_verified, "profile_url": profile_url, "CATEGORIES": CATEGORIES, "CATEGORY_ONE": CATEGORY_ONE,
            "LOGO_MAIN": LOGO_MAIN, "LOGO_SUB": LOGO_SUB, "SUPPORT_EMAIL": SUPPORT_EMAIL,
            "FLAG_LABELS": FLAG_LABELS, "PAYOUT_DAYS": PAYOUT_DAYS, "YEAR": datetime.utcnow().year, "now_utc": datetime.utcnow(),
            "REFRESH_DAYS": REFRESH_DAYS, "REFRESH_HOURS": REFRESH_HOURS, "REFRESH_AT": REFRESH_AT, "next_scan_utc": next_scan_utc, "panel_counts": panel_counts, "admin_counts": admin_counts, "unread_messages": unread_messages, "notice_data": notice_data, "new_leads": new_leads,
            "REJECT_REASONS": REJECT_REASONS, "COUNTRIES": COUNTRIES, "LANGUAGES": LANGUAGES, "CAMPAIGN_KINDS": CAMPAIGN_KINDS,
            "clip_stage": clip_stage, "STAGE_LABELS": STAGE_LABELS, "STAGE_DOTS": STAGE_DOTS, "stats_embed": stats_embed, "stats_due": stats_due, "staff_can": staff_can, "perm_ok": perm_ok, "clip_deletable": clip_deletable, "clip_thumb": clip_thumb, "pop_undo": pop_undo, "api_ready": api_ready, "api_mode": api_mode, "OFFICIAL": official, "BASE_URL": BASE_URL, "STAGING": STAGING, "my_available": my_available, "when_madrid": when_madrid, "RESOURCE_ICONS": RESOURCE_ICONS, "is_mod": is_mod, "mod_can": mod_can, "mod_home": mod_home,
            "mod_campaigns": mod_campaigns, "acting_as_mod": acting_as_mod,
            "STATS_HOURS": STATS_HOURS, "bunny_ready": bunny_ready, "reached_min": reached_min,
            "raw_earning_of": lambda s_: raw_earning(s_, s_.campaign),
            "VAPID_ON": bool(VAPID_PUBLIC_KEY), "WHATSAPP_ON": whatsapp_ready(),
            "WHATSAPP_TEMPLATE": WHATSAPP_TEMPLATE}


app.add_template_filter(lambda t: linkify(t), "linkify")


@app.template_filter("groupby_keep")
def groupby_keep(rows, key):
    """Como groupby pero sin reordenar: los grupos salen en el orden en que aparecen."""
    out = []
    for r in rows:
        k = r.get(key) or ""
        if out and out[-1][0] == k:
            out[-1][1].append(r)
        else:
            out.append((k, [r]))
    return out


@app.template_filter("rate_k")
def rate_k_filter(rate_per_million):
    """Tarifa guardada por 1M de vistas → texto por cada 1.000 vistas ($1.00)."""
    return money((rate_per_million or 0) / 1000)


def min_pay(camp):
    """Lo mínimo que cobra un clip: las vistas mínimas al precio de la campaña."""
    return round((camp.min_views or 0) / 1_000_000 * (camp.rate or 0), 2)


def _es(v, decimals):
    """Número en formato español: 5.000,00"""
    return f"{(v or 0):,.{decimals}f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")


@app.template_filter("money")
def money(v, decimals=2):
    return f"{_es(v, decimals)} {CURRENCY}"


@app.template_filter("earn")
def earn(v, decimals=2):
    """Dinero ganado: verde si hay algo, gris si es 0. Igual en toda la web."""
    from markupsafe import Markup
    cls = "m-earn" if float(v or 0) > 0 else "m-zero"
    return Markup('<span class="{}">{}</span>').format(cls, money(v, decimals))


@app.template_filter("pair_platform")
def pair_platform(p):
    return (p, PLATFORMS.get(p, p))


@app.template_filter("net_short")
def net_short(p):
    """El nombre corto de una red («YouTube», no «YouTube Shorts»), para los botones estrechos."""
    return PLATFORMS.get(p, p).split()[0]


@app.template_filter("iso")
def iso_f(dt):
    """Fecha en UTC para que el navegador la pase a la hora del país de quien mira."""
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else ""


@app.template_filter("amount")
def amount(v):
    return _es(v, 2)


@app.template_filter("num")
def num(v):
    return f"{int(v or 0):,}".replace(",", ".")


@app.template_filter("short")
def short(v):
    v = int(v or 0)
    if v >= 1_000_000:
        return f"{v / 1_000_000:.1f}M".replace(".0M", "M").replace(".", ",")
    if v >= 1_000:
        return f"{v / 1_000:.1f}K".replace(".0K", "K").replace(".", ",")
    return str(v)


@app.template_filter("ago")
def ago(dt):
    if not dt:
        return ""
    secs = max((datetime.utcnow() - dt).total_seconds(), 0)
    if secs < 3600:
        return f"hace {max(1, int(secs // 60))} min"
    if secs < 86400:
        return f"hace {int(secs // 3600)} h"
    return f"hace {int(secs // 86400)} d"


@app.template_filter("seen")
def seen(dt):
    """Última vez que alguien entró en la web: «En línea», «hace 3 h», «Nunca»."""
    if not dt:
        return "Nunca"
    if (datetime.utcnow() - dt).total_seconds() < ONLINE_FOR:
        return "En línea"
    return ago(dt)


@app.template_filter("seen_level")
def seen_level(dt):
    """Color del punto: verde en línea, gris claro hoy, ámbar esta semana, rojo más de 7 días o nunca."""
    if not dt:
        return "off"
    secs = (datetime.utcnow() - dt).total_seconds()
    return "on" if secs < ONLINE_FOR else "day" if secs < 86400 else "week" if secs < 7 * 86400 else "off"


@app.template_filter("checked")
def checked(sub):
    if not sub.checked_at:
        return "Pendiente de primera lectura"
    return "Actualizado " + ago(sub.checked_at)


@app.template_filter("date")
def date(dt):
    return dt.strftime("%d/%m/%Y") if dt else ""


@app.template_filter("datetime")
def datetime_f(dt):
    return dt.strftime("%d/%m/%Y %H:%M") if dt else ""


def active_campaigns():
    """Campañas activas: la destacada primero, después la música y luego el resto, de más nueva a más antigua."""
    camps = Campaign.query.filter_by(status="activa").order_by(Campaign.created_at.desc()).all()
    return sorted(camps, key=lambda c: not c.featured)


# ---------------------------------------------------------------- acceso con Google
def redirect_uri():
    if BASE_URL:
        uri = BASE_URL + url_for("google_callback")
    else:
        uri = url_for("google_callback", _external=True, _scheme="https" if PRODUCTION else None)
    if PRODUCTION and uri.startswith("http://"):          # Google solo acepta https en producción
        uri = "https://" + uri[len("http://"):]
    return uri


def sign_in(email, name, avatar="", sub=None, password_user=None):
    """Abre la sesión. Devuelve la persona, o None si no es del equipo (entonces ni se crea la cuenta ni entra)."""
    email = email.lower()
    user = password_user or (User.query.filter_by(google_sub=sub).first() if sub else None) or User.query.filter_by(email=email).first()
    if not CLIPPERS_ON and not panel_user(user) and not (role_for(email) and password_user is None):
        log.info("Acceso denegado: la cuenta no es del equipo")
        return None
    if not user:
        user = User(email=email, name=(name or email.split("@")[0])[:120])     # los términos se aceptan con la casilla
        db.session.add(user)
        log.info("Nuevo usuario: %s", email)
    if sub and not user.google_sub and user.password_hash:
        user.password_hash = ""      # Google confirma que el correo es suyo: la contraseña puesta por otro deja de valer
    user.google_sub = sub or user.google_sub
    if sub and not user.email_verified_at:
        user.email_verified_at = datetime.utcnow()           # Google ya comprobó que el correo es suyo
    if not user.avatar_ver:                  # si subió su propia foto, no la cambiamos por la de Google
        user.avatar_url = (avatar or user.avatar_url or "")[:500]
    if role_for(email) and password_user is None:   # el admin solo se activa entrando con Google, nunca con contraseña
        user.is_admin, user.admin_role = True, role_for(email)
    db.session.commit()
    if CLIPPERS_ON:
        give_my_demo(user)
    session["_csrf"] = secrets.token_hex(16)      # código de seguridad nuevo en cada inicio de sesión
    session.permanent = True
    login_user(user, remember=True)
    return user


def _gcode_fresh(done):
    """La vuelta de Google repetida solo vale 2 minutos (21 dic, auditoría: antes un código viejo servía de llave)."""
    try:
        return time.time() - int(done.split("|")[1]) <= 120
    except (IndexError, ValueError):
        return False


def safe_next(nxt):
    # 21 dic (auditoría): «/<tabulador>/otra.web» pasaba el filtro y el navegador lo leía como «//otra.web»
    nxt = re.sub(r"[\x00-\x20\x7f]", "", nxt or "")
    return nxt if nxt.startswith("/") and not nxt.startswith("//") and "\\" not in nxt else url_for("index")


TEAM_PATHS = ("/admin", "/claude/")                              # a quien se le caduca la sesión aquí le sale la entrada del equipo


@app.route("/equipo")
def team_login():
    """La entrada del equipo, «ClipProfit Team». La de los clippers es /login."""
    return login(team=True)


@app.route("/login")
def login(team=False):
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    if team or not CLIPPERS_ON or safe_next(request.args.get("next")).startswith(TEAM_PATHS):
        return render_template("entrar.html", google_ready=bool(GOOGLE_CLIENT_ID), dev_login=DEV_LOGIN, mail_ready=mail_ready(),
                               password_login=PASSWORD_LOGIN, form_email=session.pop("form_email", ""))
    mode = "registro" if request.args.get("modo") == "registro" else "entrar"
    return render_template("login.html", google_ready=bool(GOOGLE_CLIENT_ID), dev_login=DEV_LOGIN, mode=mode, mail_ready=mail_ready(),
                           password_login=PASSWORD_LOGIN,
                           form_email=session.pop("form_email", ""), form_name=session.pop("form_name", ""))


EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
SIGNUP_HOUR_MAX = int(os.environ.get("SIGNUP_HOUR_MAX", "30"))   # altas con correo sin confirmar en 1 h, entre todos
RECOVER_HOUR_MAX = 3                                             # correos de «he olvidado mi contraseña» por cuenta y hora
_login_fails = {}


def too_many_fails(key):
    now = time.time()
    tries = [t for t in _login_fails.get(key, []) if now - t < 900]
    _login_fails[key] = tries
    if len(tries) >= 10:
        stat_add(blocked=1)
        return True
    return False


# ---------------------------------------------------------------- correo y «he olvidado mi contraseña»
# Se enciende solo al poner en Railway SMTP_HOST, SMTP_USER, SMTP_PASS y MAIL_FROM (cualquier servicio de correo vale).
# Sin esas variables no se enseña el enlace ni existe la página: nada cambia.
SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587") or 587)
SMTP_USER = os.environ.get("SMTP_USER", "").strip()
SMTP_PASS = os.environ.get("SMTP_PASS", "")
MAIL_FROM = os.environ.get("MAIL_FROM", "").strip()
# Railway (plan Hobby) bloquea el correo normal (SMTP): por eso se usa Resend, que envía por internet normal (HTTPS).
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
RESET_HOURS = 1


def mail_ready():
    return bool((RESEND_API_KEY or SMTP_HOST) and MAIL_FROM)


# Correos (24 nov, Mustapha): Resend, plan gratis = 100 al día y 3.000 al mes. Los avisos dejan sitio a los
# imprescindibles (confirmar el correo, recuperar la contraseña): MAIL_RESERVE al día quedan solo para ellos.
MAIL_DAY_MAX = int(os.environ.get("MAIL_DAY_MAX", "100"))
MAIL_MONTH_MAX = int(os.environ.get("MAIL_MONTH_MAX", "3000"))
MAIL_RESERVE = int(os.environ.get("MAIL_RESERVE", "15"))
MAIL_ESSENTIAL = {"confirmar", "recuperar", "reserva", "agente"}      # «reserva» y «agente»: avisos al equipo


def mail_counts(now=None):
    """Correos enviados (o enviándose) hoy y este mes, en hora UTC como los cuenta Resend."""
    now = now or datetime.utcnow()
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month0 = day0.replace(day=1)
    q = EmailLog.query.filter(EmailLog.status.in_(("ok", "enviando")))
    return q.filter(EmailLog.created_at >= day0).count(), q.filter(EmailLog.created_at >= month0).count()


def mail_room(kind):
    """¿Cabe otro correo de este tipo hoy y este mes?"""
    day, month = mail_counts()
    if kind in MAIL_ESSENTIAL:
        return day < MAIL_DAY_MAX and month < MAIL_MONTH_MAX
    return day < MAIL_DAY_MAX - MAIL_RESERVE and month < MAIL_MONTH_MAX - MAIL_RESERVE * 4


def mail_html(title, paragraphs, button=None, unsub=""):
    """Correo con el aspecto de la web (logo, botón negro, letra limpia). Estilos en línea: los programas de correo no leen CSS."""
    from markupsafe import escape
    ps = "".join(f'<p style="margin:0 0 14px;font-size:15px;line-height:1.55;color:#3b3b40">{escape(p_)}</p>' for p_ in paragraphs)
    btn = (f'<p style="margin:22px 0 6px"><a href="{escape(button[1])}" style="display:inline-block;background:#0e0e0e;color:#fff;'
           f'text-decoration:none;font-weight:600;font-size:15px;padding:12px 22px;border-radius:999px">{escape(button[0])}</a></p>') if button else ""
    foot = (f'<p style="margin:18px 0 0;font-size:12px;color:#686971">¿No quieres estos avisos? '
            f'<a href="{escape(unsub)}" style="color:#686971">Dejar de recibirlos por correo</a>.</p>') if unsub else ""
    return (f'<!doctype html><html lang="es"><body style="margin:0;background:#f6f7f9;font-family:Inter,-apple-system,Segoe UI,Helvetica,Arial,sans-serif">'
            f'<div style="max-width:520px;margin:0 auto;padding:28px 16px">'
            f'<p style="margin:0 0 18px;font-size:17px;font-weight:700;color:#0e0e0e">{escape(APP_NAME)}</p>'
            f'<div style="background:#fff;border:1px solid #e9eaee;border-radius:20px;padding:26px 24px">'
            f'<h1 style="margin:0 0 14px;font-size:22px;line-height:1.25;color:#0e0e0e">{escape(title)}</h1>{ps}{btn}</div>'
            f'<p style="margin:16px 4px 0;font-size:12px;color:#686971">{escape(APP_NAME)} · app.clipprofit.es</p>{foot}</div></body></html>')


def send_mail(to, subject, body, html=None, kind="", user_id=None, unsub=""):
    """Envía un correo sin hacer esperar a la página (en un hilo aparte) y lo apunta en EmailLog.
    Si no cabe en el tope del día o del mes, no se envía y queda apuntado como «tope». Devuelve True si se mandó."""
    if not mail_ready() or not to:
        return False
    t = EmailLog.__table__
    if not mail_room(kind):
        with db.engine.begin() as conn:
            conn.execute(t.insert().values(user_id=user_id, to=to[:255], kind=kind[:30], subject=subject[:200], status="tope",
                                           created_at=datetime.utcnow()))
        return False
    with db.engine.begin() as conn:
        log_id = conn.execute(t.insert().values(user_id=user_id, to=to[:255], kind=kind[:30], subject=subject[:200],
                                                status="enviando", created_at=datetime.utcnow())).inserted_primary_key[0]
        if secrets.randbelow(40) == 0:                       # de vez en cuando, fuera los de hace más de 60 días
            conn.execute(t.delete().where(t.c.created_at < datetime.utcnow() - timedelta(days=60)))

    def done(status, error=""):
        try:
            with app.app_context(), db.engine.begin() as conn:
                conn.execute(t.update().where(t.c.id == log_id).values(status=status, error=str(error)[:300]))
        except Exception:  # noqa: BLE001
            log.warning("No se pudo apuntar el correo %s", log_id, exc_info=True)

    def run():
        import smtplib
        from email.message import EmailMessage
        if RESEND_API_KEY:
            payload = {"from": f"{APP_NAME} <{MAIL_FROM}>", "to": [to], "subject": subject, "text": body}
            if html:
                payload["html"] = html
            if unsub:
                payload["headers"] = {"List-Unsubscribe": f"<{unsub}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
            try:
                r = requests.post("https://api.resend.com/emails", timeout=15,
                                  headers={"Authorization": f"Bearer {RESEND_API_KEY}"}, json=payload)
                if r.status_code >= 300:
                    log.error("Resend no envió el correo (%s): %s", r.status_code, r.text[:300])
                    done("error", f"Resend {r.status_code}: {r.text[:250]}")
                else:
                    done("ok")
            except requests.RequestException as e:
                log.exception("No se pudo enviar el correo por Resend")
                done("error", e)
            return
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = f"{APP_NAME} <{MAIL_FROM}>", to, subject
        msg.set_content(body)
        if html:
            msg.add_alternative(html, subtype="html")
        try:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as smtp:
                smtp.starttls()
                if SMTP_USER:
                    smtp.login(SMTP_USER, SMTP_PASS)
                smtp.send_message(msg)
            done("ok")
        except Exception as e:  # noqa: BLE001
            log.exception("No se pudo enviar el correo")
            done("error", e)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        run()                                                # en las pruebas, al momento
    else:
        threading.Thread(target=run, daemon=True).start()
    return True


def _mail_serializer(salt):
    from itsdangerous import URLSafeTimedSerializer
    return URLSafeTimedSerializer(app.secret_key, salt=salt)


def public_url(path):
    """Dirección completa para un correo: BASE_URL, la de la visita o, si no hay ninguna (tarea de la noche), la de siempre."""
    return (BASE_URL or (request.host_url.rstrip("/") if has_request_context() else "") or "https://app.clipprofit.es") + path


def unsub_url(user):
    return public_url("/baja/" + _mail_serializer("baja-correos").dumps(user.id))     # sin url_for: también desde las tareas de la noche


def mail_ok_for(user):
    """¿Se le pueden mandar avisos por correo? Correo confirmado (o de Google), no lo ha apagado y no está bloqueado."""
    return bool(user and user.email and not user.email_off and not user.is_banned and not is_demo(user)
                and (user.email_verified_at or user.google_sub or not user.password_hash))


def send_confirm_mail(user):
    link = public_url("/confirmar/" + _mail_serializer("confirmar-correo").dumps(user.id))
    first = (user.name or "").split()[0] if user.name else ""
    lines = [f"Hola{(', ' + first) if first else ''}:", "Pulsa el botón para confirmar que este correo es tuyo y empezar a usar "
             f"{APP_NAME}. El enlace vale 2 días.", "Si no te has registrado tú, no hagas nada."]
    return send_mail(user.email, f"Confirma tu correo · {APP_NAME}", "\n\n".join(lines) + f"\n\n{link}",
                     html=mail_html("Confirma tu correo", lines, ("Confirmar mi correo", link)), kind="confirmar", user_id=user.id)


def _reset_serializer():
    from itsdangerous import URLSafeTimedSerializer
    return URLSafeTimedSerializer(app.secret_key, salt="recuperar-clave")


def reset_token(user):
    """Enlace de un solo uso: lleva un trozo de la contraseña cifrada actual, así deja de valer en cuanto se cambia."""
    return _reset_serializer().dumps({"u": user.id, "h": (user.password_hash or "")[-16:]})


def reset_user(token):
    from itsdangerous import BadData
    try:
        data = _reset_serializer().loads(token, max_age=RESET_HOURS * 3600)
    except BadData:
        return None
    user = db.session.get(User, data.get("u") or 0)
    if not user or not user.password_hash or user.is_banned or (user.password_hash or "")[-16:] != data.get("h"):
        return None
    return user


@app.route("/recuperar", methods=["GET", "POST"])
def recover():
    if not mail_ready():
        abort(404)
    if request.method == "POST":
        ip = "r:" + (request.remote_addr or "")
        if too_many_fails(ip):
            flash("Demasiados intentos. Espera unos minutos y vuelve a probar.", "error")
            return redirect(url_for("recover"))
        _login_fails.setdefault(ip, []).append(time.time())
        email = (request.form.get("email") or "").strip().lower()
        user = User.query.filter_by(email=email).first() if email else None
        if user and EmailLog.query.filter(EmailLog.user_id == user.id, EmailLog.kind == "recuperar",
                                          EmailLog.created_at >= datetime.utcnow() - timedelta(hours=1)).count() >= RECOVER_HOUR_MAX:
            user = None                                  # ya se le mandaron varios: no se llena su correo ni se gasta el cupo
        if user and user.password_hash and not user.is_banned:
            link = (BASE_URL or request.host_url.rstrip("/")) + url_for("recover_set", token=reset_token(user))
            lines = [f"Hola, {user.name}:", f"Para poner una contraseña nueva, pulsa el botón. El enlace vale {RESET_HOURS} hora.",
                     "Si no lo has pedido tú, no hagas nada: tu contraseña sigue siendo la misma."]
            send_mail(user.email, f"Cambia tu contraseña de {APP_NAME}", "\n\n".join(lines) + f"\n\n{link}",
                      html=mail_html("Cambia tu contraseña", lines, ("Poner contraseña nueva", link)), kind="recuperar", user_id=user.id)
        # Siempre el mismo mensaje: no se dice si el correo existe o no
        flash("Si ese correo tiene una cuenta con contraseña, te hemos enviado un enlace para cambiarla. Mira también en spam.", "ok")
        return redirect(url_for("login"))
    return render_template("recover_clip.html" if CLIPPERS_ON else "recover.html", step="pedir")


@app.route("/recuperar/<token>", methods=["GET", "POST"])
def recover_set(token):
    if not mail_ready():
        abort(404)
    user = reset_user(token)
    if not user:
        flash("El enlace ha caducado o ya se usó. Pide otro.", "error")
        return redirect(url_for("recover"))
    if request.method == "POST":
        password = request.form.get("password") or ""
        if len(password) < 8:
            flash("La contraseña tiene que tener al menos 8 caracteres.", "error")
            return redirect(url_for("recover_set", token=token))
        user.password_hash = generate_password_hash(password)
        audit("clave_cambiada", user.email)
        db.session.commit()
        flash("Contraseña cambiada. Ya puedes entrar.", "ok")
        return redirect(url_for("login"))
    return render_template("recover_clip.html" if CLIPPERS_ON else "recover.html", step="nueva", token=token)


# Solo Google (Mustapha, 23 nov): correo y contraseña apagados en la web real; PASSWORD_LOGIN=1 en Railway los vuelve a poner.
PASSWORD_LOGIN = os.environ.get("PASSWORD_LOGIN", "0" if PRODUCTION else "1") == "1"


@app.route("/login/correo", methods=["POST"])
def login_email():
    if not PASSWORD_LOGIN:                  # el formulario se sigue viendo (por el diseño), pero se entra con Google
        _flask_flash("Por ahora solo se puede entrar con Google. Pulsa «Continuar con Google».", "error")
        return redirect(url_for("login"))
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""
    ip = request.remote_addr or ""
    if too_many_fails(ip) or too_many_fails("em:" + email):    # por IP y también por cuenta (ataques desde muchas IP)
        flash("Demasiados intentos. Espera unos minutos y vuelve a probar.", "error")
        return redirect(url_for("login"))
    user = User.query.filter_by(email=email).first()
    if not user or not user.password_hash or not check_password_hash(user.password_hash, password):
        _login_fails.setdefault(ip, []).append(time.time())
        _login_fails.setdefault("em:" + email, []).append(time.time())
        session["form_email"] = email[:255]
        if user and not user.password_hash:
            flash("Esa cuenta se creó con Google. Pulsa «Continuar con Google».", "error")
        else:
            flash("Correo o contraseña incorrectos.", "error")
        return redirect(url_for("login"))
    if not sign_in(user.email, user.name, password_user=user):
        _flask_flash(NO_ACCESS_MSG, "error")
        return redirect(url_for("login"))
    return redirect(url_for("index"))


@app.route("/registro", methods=["POST"])
def register():
    if not PASSWORD_LOGIN:                  # el formulario se sigue viendo (por el diseño), pero se entra con Google
        _flask_flash("Por ahora solo se puede entrar con Google. Pulsa «Continuar con Google».", "error")
        return redirect(url_for("login", modo="registro"))
    name = (request.form.get("name") or "").strip()[:120]
    email = (request.form.get("email") or "").strip().lower()[:255]
    password = request.form.get("password") or ""
    back = redirect(url_for("login", modo="registro"))
    session["form_email"], session["form_name"] = email, name
    if too_many_fails("reg:" + (request.remote_addr or "")):
        flash("Has creado varias cuentas seguidas. Inténtalo más tarde.", "error")
        return back
    if not EMAIL_RE.match(email):                       # el nombre ya no se pide aquí: va en «Crea tu perfil» (Mustapha, 24 nov)
        flash("Escribe un correo válido.", "error")
        return back
    if len(password) < 8:
        flash("La contraseña tiene que tener al menos 8 caracteres.", "error")
        return back
    if not request.form.get("acepto"):
        flash(TERMS_NEEDED_MSG, "error")
        return back
    if role_for(email):
        flash("Con este correo se entra con Google.", "error")
        return back
    if User.query.filter_by(email=email).first():
        flash("Ya hay una cuenta con ese correo. Entra con ella.", "error")
        return redirect(url_for("login"))
    if mail_ready() and SIGNUP_HOUR_MAX and User.query.filter(               # auditoría 24 nov: altas en masa (robots) gastarían
            User.password_hash != "", User.email_verified_at.is_(None),       # los 100 correos del día de Resend y nadie más
            User.created_at >= datetime.utcnow() - timedelta(hours=1)).count() >= SIGNUP_HOUR_MAX:   # podría confirmar
        flash("Ahora mismo hay muchas altas. Inténtalo en unos minutos o entra con Google.", "error")
        return back
    user = User(email=email, name=name, password_hash=generate_password_hash(password), accepted_terms_at=datetime.utcnow(),
                terms_version=TERMS_VERSION)
    db.session.add(user)
    db.session.commit()
    _login_fails.setdefault("reg:" + (request.remote_addr or ""), []).append(time.time())
    session.pop("form_email", None)
    session.pop("form_name", None)
    log.info("Nuevo usuario con correo: %s", email)
    sign_in(email, name, password_user=user)
    if mail_ready():                                   # hay que confirmar el correo antes de usar la web
        send_confirm_mail(user)
        return redirect(url_for("confirm_pending"))
    flash("¡Bienvenido! Completa tu perfil para empezar.", "ok")
    return redirect(url_for("onboarding"))


CONFIRM_FREE = {"confirm_pending", "confirm_email", "mail_unsubscribe", "logout", "static", "terms", "privacy", "legal_notice",
                "cookies_page", "health", "browser_error", "notices", None}


def needs_confirm(user):
    """Cuenta con contraseña y correo sin confirmar (solo si el correo está conectado: si no, no se podría confirmar)."""
    return bool(user.password_hash and not user.email_verified_at and not user.google_sub and not user.is_admin and mail_ready())


@app.route("/confirmar-correo", methods=["GET", "POST"])
@login_required
def confirm_pending():
    """Pantalla de espera: «te hemos enviado un enlace». Botón para reenviarlo (como mucho 3 por hora)."""
    if not needs_confirm(current_user):
        return redirect(url_for("index"))
    if request.method == "POST":
        key = f"conf:{current_user.id}"
        tries = [t_ for t_ in _login_fails.get(key, []) if time.time() - t_ < 3600]
        if len(tries) >= 3:
            flash("Ya te hemos enviado varios enlaces. Espera un rato y mira también en spam.", "error")
        else:
            _login_fails[key] = tries + [time.time()]
            send_confirm_mail(current_user)
            flash("Te hemos enviado otro enlace. Mira también en spam.", "ok")
        return redirect(url_for("confirm_pending"))
    return render_template("confirm_clip.html" if clippers_here() else "confirm.html", step="pending")


@app.route("/confirmar/<token>")
def confirm_email(token):
    from itsdangerous import BadData
    try:
        uid = _mail_serializer("confirmar-correo").loads(token, max_age=2 * 86400)
    except BadData:
        uid = None
    user = db.session.get(User, uid) if uid else None
    if not user:
        flash("El enlace ha caducado o no es válido. Entra y pide otro.", "error")
        return redirect(url_for("login"))
    first = not user.email_verified_at
    if first:
        user.email_verified_at = datetime.utcnow()
        audit("correo_confirmado", user.email)
        db.session.commit()
    if first and not current_user.is_authenticated and not user.is_banned:
        # Abierto en otro navegador (el del móvil, el del correo): el enlace demuestra que el correo es suyo, así que
        # entra ya y va a «Crea tu perfil» (Mustapha, 24 nov). Solo la primera vez: un enlace ya usado no abre sesión.
        if not sign_in(user.email, user.name, password_user=user):
            _flask_flash(NO_ACCESS_MSG, "error")
            return redirect(url_for("login"))
        flash("Correo confirmado. ¡Ya puedes empezar!", "ok")
        return redirect(url_for("onboarding") if not user.onboarded_at else url_for("index"))
    if current_user.is_authenticated and current_user.id == user.id:
        flash("Correo confirmado. ¡Ya puedes empezar!", "ok")
        return redirect(url_for("onboarding") if not user.onboarded_at else url_for("index"))
    flash("Correo confirmado. Entra con tu correo y contraseña.", "ok")
    return redirect(url_for("login"))


@app.route("/baja/<token>", methods=["GET", "POST"])
def mail_unsubscribe(token):
    """Enlace de cada aviso por correo: deja de recibirlos con un clic (sin entrar). Los correos de su cuenta siguen."""
    from itsdangerous import BadData
    try:
        uid = _mail_serializer("baja-correos").loads(token)
    except BadData:
        abort(404)
    user = db.session.get(User, uid) or abort(404)
    if not user.email_off:
        user.email_off = True
        audit("baja_correos", user.email)
        db.session.commit()
    if request.method == "POST":                     # «un clic» de Gmail y Outlook (List-Unsubscribe-Post)
        return ("", 204)
    return render_template("confirm_clip.html" if CLIPPERS_ON and not panel_user(user) else "confirm.html", step="baja", mine=current_user.is_authenticated and current_user.id == user.id)


@app.route("/cuenta/correos", methods=["POST"])
@login_required
def mail_prefs():
    """Ajustes → «Avisos por correo»: encender o apagar."""
    current_user.email_off = request.form.get("on") != "1"
    db.session.commit()
    if request.headers.get("X-Requested-With") == "fetch":
        return ("", 204)
    if not clippers_here():                          # se vuelven a poner desde la página de la baja: el equipo no tiene Ajustes de usuario
        flash("Ya no te mandaremos avisos por correo." if current_user.email_off else "Avisos por correo activados.", "ok")
        return redirect(url_for("index"))
    return redirect(url_for("account", _anchor="cuenta"))


@app.route("/login/google")
def login_google():
    if not GOOGLE_CLIENT_ID:
        flash("El acceso con Google aún no está configurado.", "error")
        return redirect(url_for("login"))
    back = urlparse(redirect_uri())
    if back.netloc and request.host.lower() != back.netloc.lower():   # empezar en la misma dirección a la que vuelve Google
        return redirect(f"{back.scheme}://{back.netloc}{request.full_path.rstrip('?')}")
    # El «state» va firmado por la web y caduca en 15 min: así no depende de la cookie (móvil que abre Google en otra
    # ventana, app instalada, doble clic, dos pestañas…), que era lo que hacía fallar el acceso «a veces».
    state = _google_state().dumps({"n": secrets.token_urlsafe(8), "next": request.args.get("next", "")[:300]})
    params = {"client_id": GOOGLE_CLIENT_ID, "redirect_uri": redirect_uri(), "response_type": "code",
              "scope": "openid email profile", "state": state, "prompt": "select_account"}
    return redirect("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params))


def _google_state():
    from itsdangerous import URLSafeTimedSerializer
    return URLSafeTimedSerializer(app.secret_key, salt="google-state")


def _gcode_key(code):
    return "gcode:" + hashlib.sha256(code.encode()).hexdigest()[:24]


@app.route("/auth/google/callback")
def google_callback():
    if request.args.get("error"):
        flash("Has cancelado el inicio de sesión con Google.", "error")
        return redirect(url_for("login"))
    from itsdangerous import BadSignature, SignatureExpired
    try:
        st = _google_state().loads(request.args.get("state", ""), max_age=900)
    except SignatureExpired:
        st = None
        why = "tardó más de 15 minutos en elegir la cuenta"
    except BadSignature:
        st = None
        why = "la vuelta de Google no traía una firma válida"
    gcode = request.args.get("code", "")
    if st is not None and gcode:
        done = get_setting(_gcode_key(gcode), "")              # el navegador repite la vuelta: el código ya se usó bien
        if done and _gcode_fresh(done):
            u = db.session.get(User, int(done.split("|")[0]))
            if u:
                login_user(u, remember=True)
                return redirect(safe_next(st.get("next", "")))
    if st is None or not gcode:
        if current_user.is_authenticated:                      # ya ha entrado: no molestar con un error
            return redirect(url_for("index"))
        code = note_error(f"no se pudo comprobar la vuelta de Google: {why if st is None else 'sin código'}", kind="google",
                          detail=f"host={request.host} base={BASE_URL}")
        _flask_flash(f"No se pudo iniciar sesión. Inténtalo otra vez. (Código {code})", "error")
        return redirect(url_for("login"))
    try:
        token = requests.post("https://oauth2.googleapis.com/token", timeout=15, data={
            "code": request.args["code"], "client_id": GOOGLE_CLIENT_ID, "client_secret": GOOGLE_CLIENT_SECRET,
            "redirect_uri": redirect_uri(), "grant_type": "authorization_code"}).json()
        info = requests.get("https://openidconnect.googleapis.com/v1/userinfo", timeout=15,
                            headers={"Authorization": f"Bearer {token.get('access_token', '')}"}).json()
    except (requests.RequestException, ValueError):
        import traceback
        log.exception("Fallo en el login con Google")
        code = note_error("Google no respondió", traceback.format_exc(), kind="google")
        _flask_flash(f"Google no respondió. Inténtalo otra vez. (Código {code})", "error")
        return redirect(url_for("login"))
    if not info.get("email") and (token or {}).get("error") == "invalid_grant":
        for _ in range(8):                                    # la otra vuelta repetida aún está entrando: esperarla
            time.sleep(0.5)
            db.session.expire_all()
            done = get_setting(_gcode_key(gcode), "")
            if done and _gcode_fresh(done) and (u := db.session.get(User, int(done.split("|")[0]))):
                login_user(u, remember=True)
                return redirect(safe_next(st.get("next", "")))
    if not info.get("email") or not info.get("email_verified"):
        bad = {k: v for k, v in (token or {}).items() if k in ("error", "error_description")}
        code = note_error("Google no dio un correo verificado o rechazó el permiso", kind="google", detail=f"token={bad} info={ {k: info.get(k) for k in ('error', 'email_verified')} } redirect_uri={redirect_uri()}")
        _flask_flash(f"No se pudo iniciar sesión con Google. (Código {code})", "error")
        return redirect(url_for("login"))
    u = sign_in(info["email"], info.get("name", ""), info.get("picture", ""), info.get("sub"))
    if not u:
        _flask_flash(NO_ACCESS_MSG, "error")
        return redirect(url_for("login"))
    try:                                                      # por si el navegador repite esta misma vuelta (2 min)
        set_setting(_gcode_key(gcode), f"{u.id}|{int(time.time())}")
        old = [k for (k,) in db.session.query(Setting.key).filter(Setting.key.like("gcode:%")).limit(500).all()]
        if len(old) > 200:
            Setting.query.filter(Setting.key.in_(old[:-50])).delete(synchronize_session=False)
            g.get("_memo", {}).pop("settings", None)
            db.session.commit()
    except Exception:
        db.session.rollback()
    if CLIPPERS_ON and not u.is_admin and not u.onboarded_at and not u.submissions and not team_keys(u):
        return redirect(url_for("onboarding"))
    return redirect(safe_next(st.get("next", "")))


@app.route("/login/dev", methods=["POST"])
def login_dev():
    if not DEV_LOGIN:
        abort(404)
    if STAGING and not hmac.compare_digest(request.form.get("clave", "").encode(), DEV_LOGIN_KEY.encode()):
        flash("Clave de pruebas incorrecta.", "error")
        return redirect(url_for("login"))
    email = request.form.get("email", "").strip()
    if "@" not in email:
        abort(400)
    if not sign_in(email, email.split("@")[0]):
        _flask_flash(NO_ACCESS_MSG, "error")
        return redirect(url_for("login"))
    return redirect(url_for("index"))


@app.route("/salir")
def logout():
    to = "team_login" if CLIPPERS_ON and panel_nuevo() else "index"      # el equipo vuelve a su entrada; los clippers, a la portada
    session.clear()
    logout_user()        # después de vaciar la sesión: así también borra la cookie de «recordarme»
    resp = redirect(url_for(to))
    resp.delete_cookie(app.config.get("REMEMBER_COOKIE_NAME", "remember_token"))
    return resp


# ---------------------------------------------------------------- páginas públicas
@app.route("/terminos")
def terms():
    return render_template("legal_terms.html")


@app.route("/privacidad")
def privacy():
    return render_template("legal_privacy.html")


LEGAL_FIELDS = {"owner": "Titular (nombre y apellidos o empresa)", "trade_name": "Nombre comercial", "nif": "NIF",
                "address": "Domicilio", "email": "Correo de contacto legal", "registry": "Datos registrales (solo si es empresa)"}
# Titular de la plataforma (29 nov, Mustapha). Se pueden cambiar en Panel técnico → Datos; si un campo se deja vacío, vale este.
LEGAL_DEFAULT = {"owner": "Daxia Normativas, S.L.", "trade_name": "ClipProfit Hispano", "nif": "B99277154",
                 "address": "Calle Pedro María Ric, 21, bajo dcha., 50008 Zaragoza", "email": "marketing@daxia.es",
                 "registry": "Registro Mercantil de Zaragoza, tomo 3772, libro 0, folio 116, hoja Z-50025"}
# Versión de los Términos que acepta cada cuenta nueva con la casilla (se guarda en User.terms_version).
TERMS_VERSION = "2026-12-31"
LEGAL_UPDATED = "31 de diciembre de 2026"


def legal_info():
    """Datos del titular de la web para el aviso legal (los pone Mustapha en el Panel técnico)."""
    def read():
        try:
            d = json.loads(get_setting("legal_info", "") or "{}")
        except ValueError:
            d = {}
        return {k: (d.get(k) or "").strip() or LEGAL_DEFAULT.get(k, "") for k in LEGAL_FIELDS}
    return ttl_cache("legal_info", 60, read)


@app.route("/aviso-legal")
def legal_notice():
    return render_template("legal_notice.html", li=legal_info())


@app.route("/cookies")
def cookies_page():
    return render_template("legal_cookies.html")


@app.route("/admin/ajustes/legal", methods=["POST"])
@admin_required
def admin_legal():
    if not is_tech():
        abort(403)
    data = {k: " ".join((request.form.get(k) or "").split())[:300] for k in LEGAL_FIELDS}
    set_setting("legal_info", json.dumps(data))
    _ttl.pop("legal_info", None)
    audit("datos_legales", ", ".join(k for k, v in data.items() if v) or "vacío")
    db.session.commit()
    flash("Datos del aviso legal guardados.", "ok")
    return redirect(settings_url("datos"))


@app.route("/informe/<token>")
def report(token):
    camp = Campaign.query.filter_by(report_token=token).first() or abort(404)
    if not CLIPPERS_ON and camp.status != DIST_STATUS:
        abort(404)
    st = campaign_stats(camp)
    approved = sorted((s for s in camp.submissions if s.status == "aprobado"), key=lambda s: -(s.views or 0))
    by_platform = {p: {"clips": 0, "views": 0} for p in PLATFORMS}
    for s in approved:
        by_platform[s.platform]["clips"] += 1
        by_platform[s.platform]["views"] += s.views or 0
    best = [(s, public_clip_cover(s)) for s in approved[:3] if (s.views or 0) > 0]   # solo la portada (2 dic, Mustapha)
    if camp.status == DIST_STATUS:
        # 20 dic, Mustapha: «el informe del cliente hazlo también al estilo de la página»: las mismas piezas que la
        # ficha del cliente en el panel nuevo (cifras, gráfica, audiencia y redes, con su periodo), sin menú ni ajustes.
        subs = list(camp.submissions)
        an = campaign_analytics(camp, split=True)
        aud_real, aud_by = audience_real(subs)
        per = dist_period(an, subs)
        best = [(s, public_clip_cover(s)) for s in per["best"]]    # los mejores entre los publicados en el periodo
        resp = Response(render_template(
            "report_plan.html", camp=camp, ver=report_shown(camp), rep_secs=REPORT_SECTIONS, can_edit=can_edit_report(camp), sm=dist_summary(camp), an=an, public_clip_cover=public_clip_cover, per=per, best=best, rx=report_extra(camp, an, subs, per),
            top=approved[:20], vids=report_videos(camp, str(per["dias"]), auto=not any(request.args.get(k) for k in ("dias", "p", "desde"))),
            aud=plan_audience(camp, aud_real), report=True, pn_public=True,
            aud_by=aud_by, net_x=plan_net_extra(camp, subs)))
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        return resp
    resp = Response(render_template("report.html", camp=camp, st=st, top=approved[:20], by_platform=by_platform, best=best,
                                    creators=len({s.user_id for s in approved}), an=campaign_analytics(camp),
                                    dist=camp.status == DIST_STATUS,
                                    aud=plan_audience(camp, audience_for(approved)) if camp.status == DIST_STATUS else audience_for(approved)))
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


@app.route("/informe/<token>/videos")
def report_videos_list(token):
    """La lista de vídeos del informe al cambiar de días en su calendario o al pedir más. Con el enlace del informe basta."""
    camp = Campaign.query.filter_by(report_token=token, status=DIST_STATUS).first() or abort(404)
    if "videos" not in report_shown(camp):
        abort(404)
    skip = min(max(0, request.args.get("desde", 0, type=int)), 10 ** 6)
    resp = Response(render_template("_rep_videos_mas.html", v=report_videos(camp, request.args.get("dias", "30"), skip)))
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


@app.route("/informe/<token>/foto/<int:aid>")
def report_photo(token, aid):
    """Foto de una cuenta para el informe del cliente (se abre sin sesión): solo las cuentas de ese mismo plan."""
    camp = Campaign.query.filter_by(report_token=token).first() or abort(404)
    acc = CampaignAccount.query.filter_by(id=aid, campaign_id=camp.id).first() or abort(404)
    if acc.avatar_ok and acc.avatar_data:
        return image_response((acc.avatar_data, "image/jpeg"))
    data = fetch_image_guarded(acc.avatar_url)
    if not data:
        abort(404)
    return image_response(data)


@app.route("/favicon.ico")
def favicon():
    """Los navegadores piden este icono por su cuenta: sin él, cada visita daba un «no encontrado» que además se apuntaba."""
    r = app.send_static_file("icon-180.png")
    r.headers["Cache-Control"] = "public, max-age=604800"
    return r


@app.route("/salud")
def health():
    db.session.execute(text("SELECT 1"))
    return {"ok": True}


@app.route("/portada/<int:cid>")
def cover(cid):
    camp = db.session.get(Campaign, cid)
    if not camp or not camp.cover_version:
        abort(404)
    size = request.args.get("t", type=int)
    if size in COVER_SIZES:
        key = (cid, camp.cover_version, size)
        data = _cover_cache.get(key)
        if data is None:
            data = resize_cover(camp.cover_data, size)
            if len(_cover_cache) > 300:
                _cover_cache.clear()
            _cover_cache[key] = data
        mime = "image/webp"
    else:
        data, mime = camp.cover_data, camp.cover_mime or "image/jpeg"
    resp = Response(data, mimetype=mime)
    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return resp


COVER_SIZES = (160, 720)          # miniatura de las tarjetas y portada grande (el doble de lo que se ve, para pantallas nítidas)
_cover_cache = {}


def resize_cover(data, size):
    """Versión pequeña de la portada en WebP, para que el móvil no descargue la imagen entera."""
    from PIL import Image
    img = Image.open(io.BytesIO(data), formats=IMG_FORMATS).convert("RGB")
    img.thumbnail((size, size))
    out = io.BytesIO()
    img.save(out, "WEBP", quality=80, method=4)
    return out.getvalue()


# ---------------------------------------------------------------- clipper
@app.route("/")
def index():
    if not current_user.is_authenticated:
        return landing() if CLIPPERS_ON else login()         # la portada de los clippers; la entrada del equipo está en /equipo (31 dic)
    if panel_nuevo():                             # panel nuevo (18 dic): la web es la herramienta de la agencia
        if not current_user.is_admin and team_keys(current_user) and not admin_can("admin_home"):
            return redirect(staff_home_url())     # equipo sin «Resumen»: a su primera sección, no a un 403
        return redirect(url_for("admin_home"))
    return render_template("home.html", **home_data(current_user))


AUTO_FEATURE_DAYS = 10


def auto_featured(cards, now=None):
    """Destacado automático: todas las campañas abiertas con plazas, en carrusel (lo pidió Mustapha: da igual su antigüedad).
    Primero las nuevas y las que acaban de abrir plazas (últimos días, con su etiqueta) y luego el resto, de más nueva a más antigua.
    [(campaña, stats, motivo)]. Si no hay ninguna con plazas, la más nueva."""
    now = now or datetime.utcnow()
    since = now - timedelta(days=AUTO_FEATURE_DAYS)
    out = []
    for c, st in cards:
        if c.full or st.get("exhausted"):
            continue
        opened = c.spots_opened_at if c.spots_opened_at and c.spots_opened_at >= since else None
        new = c.created_at and c.created_at >= since
        why = ""
        if opened or new:
            why = "plazas" if opened and (not new or opened > c.created_at + timedelta(hours=1)) else "nueva"
        fresh = max((d for d in (opened, c.created_at if new else None) if d), default=None)
        out.append((c, st, why, bool(why), fresh or c.created_at or datetime.min))
    out.sort(key=lambda x: (x[3], x[4]), reverse=True)
    if not out and cards:
        c, st = cards[0]
        return [(c, st, "")]
    return [(c, st, why) for c, st, why, _f, _d in out]


@app.route("/campanas")
@login_required
def campaigns_page():
    all_cards = [(c, campaign_stats(c)) for c in active_campaigns()]
    hf = home_feature()
    slides = []
    if hf["mode"] == "campaign":
        featured = next((x for x in all_cards if x[0].id == hf["campaign_id"]), None)
        slides = [(featured[0], featured[1], "")] if featured else []
    elif hf["mode"] == "none":
        featured = None
    else:                                          # automático (también si quedó guardado el antiguo «anuncio») ("auto" o sin elegir): carrusel de nuevas y con plazas recién abiertas
        slides = auto_featured(all_cards)
        featured = (slides[0][0], slides[0][1]) if slides else None
    cat = request.args.get("cat", "")
    cards = [x for x in all_cards if not cat or x[0].category == cat]
    counts = {k: sum(1 for c, _ in all_cards if c.category == k) for k in CATEGORIES}
    my_join = {m.campaign_id: m.status for m in CampaignMember.query.filter_by(user_id=current_user.id).all()}
    cards.sort(key=lambda x: bool(x[0].full and x[0].id not in my_join))   # plazas completas (si no estás dentro) al final
    apply_schedule()
    return render_template("campaigns.html", cards=cards, featured=featured, slides=slides, cat=cat, counts=counts,
                           total=len(all_cards), new_user=not current_user.submissions, my_join=my_join)


BEGINNER_DAYS = 14                 # pasado este tiempo, el banner deja de enseñar la guía para principiantes


def beginner_course():
    """El curso marcado como «Guía para principiantes» (el primero publicado con ese nombre)."""
    return (Course.query.filter(Course.published.is_(True), db.func.lower(Course.title).like("%principiante%"))
            .order_by(Course.position, Course.id).first())


def home_data(u):
    """Todo lo del Inicio: resumen, banner de formación, paso a paso, clips y ranking de la semana."""
    subs = own_subs(u)
    stage = {}
    for s_ in subs:
        k = clip_stage(s_)
        stage[k] = stage.get(k, 0) + 1
    bits = []
    if stage.get("estadisticas"):
        n = stage["estadisticas"]
        bits.append(f"{n} {'clip' if n == 1 else 'clips'} por verificar")
    if stage.get("contando"):
        n = stage["contando"]
        bits.append(f"{n} {'clip' if n == 1 else 'clips'} contando vistas")
    if stage.get("revisar"):
        n = stage["revisar"]
        bits.append(f"{n} en revisión")
    summary = ("Tienes " + ", ".join(bits[:-1]) + (" y " if len(bits) > 1 else "") + bits[-1] + ".") if bits else (
        "Elige una campaña, publica tus clips y cobra por cada vista." if not subs else "Todo al día. Sigue publicando para sumar vistas.")
    # formación: guía para principiantes → siguiente curso → lo que funciona
    guide = beginner_course()
    gp = course_progress(guide, u.id) if guide else None
    # banner de formación: cuánto hay para aprender y cuánto llevas
    pub = [c for c in Course.query.filter_by(published=True).all() if c.visible_lessons]
    prs = [course_progress(c, u.id) for c in pub]
    les_total = sum(p["total"] for p in prs)
    les_done = sum(p["done"] for p in prs)
    learn = {"courses": len(pub), "lessons": les_total, "done": les_done,
             "pct": round(les_done / les_total * 100) if les_total else 0,
             "duration": dur_label(sum(ls.duration or 0 for c in pub for ls in c.visible_lessons))}
    seen_ids = set().union(*[p["done_ids"] for p in prs]) if prs else set()
    all_les = [ls for c in sorted(pub, key=lambda c: (c.position, c.id)) for ls in c.visible_lessons]
    pick = [ls for ls in all_les if ls.id not in seen_ids][:3] or all_les[:3]     # las siguientes que le tocan
    learn["thumbs"] = [{"title": ls.title, "img": lesson_thumb(ls),
                        "dur": f"{ls.duration // 60}:{ls.duration % 60:02d}" if ls.duration else ""} for ls in pick]
    learn_url = url_for("courses")              # el banner lleva a Formación en general, sin marcar ningún curso
    # paso a paso
    wa = get_setting("whatsapp_general", "")
    steps = [{"title": "Únete al grupo de WhatsApp", "text": "Avisos, plazas nuevas y comunidad de clippers.",
              "done": bool(wa and u.wa_joined_at), "btn": "Unirme", "url": url_for("join_whatsapp"), "ext": True,
              "soon": not wa}]                               # sin enlace aún: sale como «Próximamente» y no cuenta
    if guide and gp["total"]:
        steps.append({"title": "Mira la guía para principiantes", "text": "Lo básico para que te aprueben los clips.",
                      "done": gp["finished"], "btn": "Empezar", "url": url_for("courses", destacar=guide.id)})
    else:                                                    # aún no hay guía publicada: lleva a Formación
        any_done = any(course_progress(c, u.id)["finished"] for c in Course.query.filter_by(published=True).all())
        steps.append({"title": "Mira la guía para principiantes", "text": "Lo básico para que te aprueben los clips.",
                      "done": any_done, "btn": "Ver formación", "url": url_for("courses")})
    steps.append({"title": "Aplica a una campaña", "text": "Elige una y pide entrar.",
                  "done": bool(CampaignMember.query.filter_by(user_id=u.id).first()), "btn": "Ver campañas",
                  "url": url_for("campaigns_page")})
    show_steps = not all(st["done"] or st.get("soon") for st in steps)
    # clasificación global: tu puesto (siempre sale) y los primeros
    rank = my_rank(u)
    # tu resumen rápido
    week_ago = datetime.utcnow() - timedelta(days=7)
    money_ = user_money(u)
    quick = {"available": money_["available"], "live": money_["live"],
             "views_week": sum(s_.views or 0 for s_ in subs if s_.created_at >= week_ago and s_.status != "rechazado"),
             "counting": stage.get("contando", 0) + stage.get("revisar", 0), "stats": stage.get("estadisticas", 0)}
    # banner de bienvenida: portadas de campañas activas (primero las que tienen plazas libres)
    live = [c for c in active_campaigns() if not c.exhausted]
    live.sort(key=lambda c: (bool(c.full), not c.cover_version))
    open_n = sum(1 for c in live if not c.full)
    if not bits and open_n:
        summary = (f"{open_n} {'campaña activa' if open_n == 1 else 'campañas activas'} con plazas libres. "
                   "Elige una y empieza a ganar.")
    actives = active_campaigns()
    pot = cents(sum(max(c.remaining or 0, 0) for c in actives))   # lo que queda por repartir (con o sin plazas)
    hero_stats = {"active": len(actives), "open": sum(1 for c in actives if not c.full and not c.exhausted),
                  "best": max([max([c.rate or 0] + [r for _, r in c.platform_rates]) for c in actives] or [0])}
    return {"quick": quick, "hero_camps": live[:3], "pot": pot, "hero_stats": hero_stats,
            "summary": summary, "learn_url": learn_url, "learn": learn, "steps": steps, "show_steps": show_steps,
            "steps_done": sum(1 for st in steps if st["done"]), "wa_general": wa, "week_clips": clips_of_week(8),
            "rank": rank, "rank_top": rank_top(6), "masked": mask_name}


@app.route("/grupo-whatsapp")
@login_required
def join_whatsapp():
    """Abre el grupo general y lo apunta como paso hecho."""
    url = get_setting("whatsapp_general", "")
    if not url:
        return redirect(url_for("index"))
    if not current_user.wa_joined_at:
        current_user.wa_joined_at = datetime.utcnow()
        db.session.commit()
    return redirect(url)


def submit_clip(camp, raw_url):
    """Valida y guarda un clip. Devuelve (ok, mensaje)."""
    if camp.status != "activa" or camp.exhausted:
        return False, "Esta campaña ya no acepta clips."
    today = datetime.utcnow() - timedelta(hours=24)
    if MAX_CLIPS_DAY > 0 and Submission.query.filter(Submission.user_id == current_user.id, Submission.created_at >= today).count() >= MAX_CLIPS_DAY:
        return False, f"Has llegado al límite de {MAX_CLIPS_DAY} clips en 24 horas. Vuelve a intentarlo mañana."
    url = viewcounter.normalize_url(raw_url)
    platform, vid = viewcounter.detect_platform(url), viewcounter.video_id(url)
    if not platform or not vid:
        return False, "Ese enlace no es válido. Pega el enlace directo al vídeo, no al perfil."
    if platform not in camp.platform_list:
        return False, f"Esta campaña no acepta vídeos de {PLATFORMS[platform]}."
    mine = [a.handle for a in campaign_accounts(current_user.id, camp.id, "aceptada", platform)]
    if not mine:
        member = campaign_member(current_user.id, camp.id)
        if not member:
            return False, "Primero solicita entrar en esta campaña."
        if member.status == "pendiente":
            return False, "Tu solicitud para esta campaña aún está en revisión."
        if member.status == "rechazada":
            return False, "No has sido aceptado en esta campaña."
        return False, f"Añade y verifica tu cuenta de {PLATFORMS[platform]} en esta campaña para subir clips desde ella."
    author = viewcounter.tiktok_handle_from_url(url) if platform == "tiktok" else ""
    if author and author not in mine:
        if handle_owner(platform, author, exclude_user_id=current_user.id):
            return False, f"Ese vídeo es de @{author}, una cuenta vinculada a otro clipper."
        return False, f"Ese vídeo es de @{author}, que no es una de tus cuentas aceptadas en esta campaña."
    if Submission.query.filter_by(video_key=f"{platform}:{vid}").first():
        return False, "Ese vídeo ya se envió antes."
    IgnoredClip.query.filter_by(video_key=f"{platform}:{vid}").delete()   # lo había borrado y lo vuelve a añadir a mano
    db.session.add(Submission(user_id=current_user.id, campaign_id=camp.id, url=url, platform=platform,
                              video_key=f"{platform}:{vid}", author=author,
                              review_since=None if camp.min_for(platform) else datetime.utcnow()))
    try:
        db.session.commit()
    except IntegrityError:                         # doble clic o dos pestañas a la vez: el segundo ya no entra (antes, error 500)
        db.session.rollback()
        return False, "Ese vídeo ya se envió antes."
    if any(camp.min_for(p) for p in camp.platform_list):
        return True, "¡Clip enviado! Ya está contando vistas. Lo revisaremos cuando llegue al pago mínimo."
    return True, "¡Clip enviado! Lo revisaremos y empezará a sumar vistas."


@app.route("/mis-clips/automatico", methods=["POST"])
@login_required
def clips_auto():
    """Casilla «Subida automática todos los días a las 3 AM» (Mis clips y cada campaña). Marcada (de serie): la web busca
    sola sus clips nuevos cada noche. Desmarcada: solo cuentan los que el clipper añade por enlace."""
    current_user.clips_manual = not request.form.get("auto")
    db.session.commit()
    flash("Subida automática encendida: buscaremos tus clips nuevos cada noche a las 3:00." if not current_user.clips_manual
          else "Subida automática apagada: solo contarán los clips que añadas por enlace.", "ok")
    return redirect(safe_next(request.form.get("next")))


@app.route("/campana/<int:cid>", methods=["GET", "POST"])
@login_required
def campaign(cid):
    camp = db.session.get(Campaign, cid) or abort(404)
    if camp.status == DIST_STATUS:
        if current_user.is_admin:
            return redirect(url_for("admin_dist", did=cid))
        abort(404)
    if camp.status == "pausada" and not current_user.is_admin:
        abort(404)
    if request.method == "POST":
        ok, msg = submit_clip(camp, request.form.get("url", ""))
        flash(msg, "ok" if ok else "error")
        return redirect(url_for("campaign", cid=cid))
    st = campaign_stats(camp)
    # dentro de una sección del hub (canal o soporte) no se enseñan «Tus clips aquí» ni los vídeos destacados del
    # resumen: no se calculan, para que el cambio de sección sea más rápido
    in_section = bool(request.args.get("canal") or request.args.get("soporte") == "1")
    mine = [] if in_section else (Submission.query.filter_by(campaign_id=camp.id, user_id=current_user.id)
                                  .order_by(Submission.created_at.desc()).all())
    accounts = campaign_accounts(current_user.id, camp.id)
    accepted = [a for a in accounts if a.status == "aceptada"]
    waiting = bool(CampaignWaitlist.query.filter_by(user_id=current_user.id, campaign_id=camp.id).first())
    winners = [] if in_section else (Submission.query.options(joinedload(Submission.user))
                                     .filter(Submission.campaign_id == camp.id, Submission.status == "aprobado", Submission.views > 0)
                                     .order_by(Submission.views.desc()).limit(10).all())
    ctab = request.args.get("tab", "resumen")
    real_member = (not current_user.is_admin and is_campaign_member(current_user, camp)) or is_mod(current_user, camp.id)
    staff_view = current_user.is_admin and request.args.get("hub") == "1"   # el equipo ve la campaña como un clipper de fuera…
    hub = real_member or staff_view                                         # …salvo que pida ver el hub
    sections, chan, posts, liked = [], None, [], set()
    support, extra = None, {}
    if real_member and not current_user.is_admin:
        sup_q = CampMessage.query.filter_by(campaign_id=cid, user_id=current_user.id)
        support = {"unread": sup_q.filter_by(from_staff=True, read_by_user=False).count(), "open": request.args.get("soporte") == "1",
                   "msgs": []}
        if support["open"]:
            support["msgs"] = sup_q.order_by(CampMessage.created_at).all()
            if support["unread"]:
                sup_q.filter_by(from_staff=True, read_by_user=False).update({"read_by_user": True})
                db.session.commit()
                support["unread"] = 0
    if hub:
        sections = campaign_channels(camp)
        chid = request.args.get("canal", type=int)
        if chid:
            chan = next((c for sec in sections for c in sec.live if c.id == chid), None)
            if not chan:
                return redirect(url_for("campaign", cid=cid))
            if chan.kind == "top":
                extra["top"] = top_accounts(camp, request.args.get("red", ""))
            elif chan.kind == "winners":
                extra["viral"] = viral_clips(camp, request.args.get("red", ""), request.args.get("periodo", "30"))
            elif chan.kind == "calls":
                calls_ = Call.query.filter_by(campaign_id=cid).order_by(Call.starts_at).all()
                now_ = datetime.utcnow()
                extra["calls_next"] = [c for c in calls_ if c.ends_at >= now_]
                extra["calls_past"] = [c for c in reversed(calls_) if c.ends_at < now_][:20]
            if chan.kind in ("posts", "rules", "resources", "calls"):
                posts = (Post.query.filter_by(channel_id=chan.id).options(selectinload(Post.likes), selectinload(Post.comments))
                         .order_by(Post.pinned.desc(), Post.created_at.desc()).limit(50).all())
                pub = request.args.get("pub", type=int)
                if pub:                                    # una publicación abierta en su propia página, con todas sus respuestas
                    one = (Post.query.filter_by(id=pub, channel_id=chan.id)
                           .options(selectinload(Post.likes), selectinload(Post.comments).joinedload(PostComment.user)).first())
                    if not one:
                        return redirect(url_for("campaign", cid=cid, canal=chan.id, hub=1 if staff_view else None))
                    posts, extra["thread"] = [one], one
                liked = {lk.post_id for lk in PostLike.query.filter(PostLike.user_id == current_user.id,
                                                                    PostLike.post_id.in_([p_.id for p_ in posts] or [0]))}
    return render_template("campaign.html", camp=camp, st=st, mine=mine, accounts=accounts, accepted=accepted,
                           member=campaign_member(current_user.id, camp.id), join_statuses=JOIN_STATUSES, waiting=waiting,
                           winners=winners, ctab=ctab, hub=hub, sections=sections, chan=chan, posts=posts, liked=liked,
                           mod_ids=campaign_mod_ids(cid) if hub else set(), i_mod=hub and is_mod(current_user, cid),
                           mod_del=hub and mod_can(current_user, cid, "comentarios"),
                           hubq=1 if staff_view else None, staff_view=staff_view, support=support,
                           mod_ids_all=campaign_mod_ids(cid) if support and support["open"] else set(), **extra)


def _camp_nets(camp, with_views=False):
    q = db.session.query(Submission.platform).filter(Submission.campaign_id == camp.id).distinct()
    have = {p for (p,) in q}
    return [p for p in camp.platform_list if p in have]


def top_accounts(camp, red=""):
    """Cuentas de la campaña con más vistas (sin contar clips rechazados), por red. Con su foto de perfil."""
    handle = db.func.lower(Submission.author)
    q = (db.session.query(Submission.platform, handle, db.func.coalesce(db.func.sum(Submission.views), 0),
                          db.func.count(Submission.id), db.func.coalesce(db.func.max(Submission.views), 0),
                          db.func.min(Submission.user_id), db.func.min(Submission.author))
         .filter(Submission.campaign_id == camp.id, Submission.status != "rechazado", Submission.author != "",
                 Submission.author.isnot(None))
         .group_by(Submission.platform, handle))
    nets = [p for p in camp.platform_list if p in {r[0] for r in q.with_entities(Submission.platform).distinct()}]
    if red in nets:
        q = q.filter(Submission.platform == red)
    top = q.order_by(db.func.coalesce(db.func.sum(Submission.views), 0).desc()).limit(15).all()
    accs = {(a.platform, a.handle.lower()): a for a in CampaignAccount.query.filter_by(campaign_id=camp.id, status="aceptada")
            .filter(db.func.lower(CampaignAccount.handle).in_([r[1] for r in top] or [""]))}
    users = {u.id: u for u in User.query.filter(User.id.in_([r[5] for r in top] or [0]))}
    rows = [{"platform": r[0], "handle": r[6], "views": int(r[2] or 0), "clips": r[3], "best": int(r[4] or 0),
             "acc": accs.get((r[0], r[1])), "user": users.get(r[5])} for r in top]
    return {"rows": rows, "nets": nets, "red": red if red in nets else ""}


VIRAL_PERIODS = {"7": ("7 días", 7), "30": ("30 días", 30), "todo": ("Siempre", 0)}


def viral_clips(camp, red="", periodo="30"):
    """Los vídeos con más vistas de la campaña, para ver qué funciona. Filtros: red y periodo."""
    periodo = periodo if periodo in VIRAL_PERIODS else "30"
    days = VIRAL_PERIODS[periodo][1]
    nets = _camp_nets(camp)
    q = (Submission.query.options(joinedload(Submission.campaign))
         .filter(Submission.campaign_id == camp.id, Submission.status != "rechazado", Submission.views > 0))
    if days:
        q = q.filter(db.func.coalesce(Submission.posted_at, Submission.created_at) >= datetime.utcnow() - timedelta(days=days))
    if red in nets:
        q = q.filter(Submission.platform == red)
    return {"clips": q.order_by(Submission.views.desc()).limit(24).all(), "nets": nets, "red": red if red in nets else "",
            "periodo": periodo, "periods": VIRAL_PERIODS}


def _member_post(cid, pid):
    camp = db.session.get(Campaign, cid) or abort(404)
    post_ = db.session.get(Post, pid)
    if not post_ or post_.channel.campaign_id != cid or not is_campaign_member(current_user, camp):
        abort(404)
    return camp, post_


@app.route("/campana/<int:cid>/publicacion/<int:pid>/megusta", methods=["POST"])
@login_required
def post_like(cid, pid):
    camp, post_ = _member_post(cid, pid)
    row = PostLike.query.filter_by(post_id=pid, user_id=current_user.id).first()
    if row:
        db.session.delete(row)
    else:
        db.session.add(PostLike(post_id=pid, user_id=current_user.id))
    db.session.commit()
    if wants_json():
        return {"liked": not row, "count": PostLike.query.filter_by(post_id=pid).count()}
    return redirect(_post_back(cid, post_, f"p{pid}"))


def _post_back(cid, post_, anchor):
    """Después de dar me gusta o comentar: a la publicación abierta si se hizo desde ella, si no al canal."""
    hubq = 1 if current_user.is_admin else None          # el equipo ve el hub con ?hub=1
    if request.form.get("hilo"):
        return url_for("campaign", cid=cid, canal=post_.channel_id, pub=post_.id, hub=hubq, _anchor=anchor)
    return url_for("campaign", cid=cid, canal=post_.channel_id, hub=hubq, _anchor=f"p{post_.id}")


@app.route("/campana/<int:cid>/publicacion/<int:pid>/comentar", methods=["POST"])
@login_required
def post_comment(cid, pid):
    camp, post_ = _member_post(cid, pid)
    body = " ".join((request.form.get("body") or "").split())[:1000]
    if body:
        recent = PostComment.query.filter(PostComment.user_id == current_user.id,
                                          PostComment.created_at >= datetime.utcnow() - timedelta(minutes=10)).count()
        if recent >= 20 and not current_user.is_admin:
            flash("Has escrito muchos comentarios seguidos. Espera un poco.", "error")
        else:
            co = PostComment(post_id=pid, user_id=current_user.id, body=body)
            db.session.add(co)
            db.session.commit()
            return redirect(_post_back(cid, post_, f"c{co.id}"))
    return redirect(_post_back(cid, post_, "responder"))


@app.route("/comentario/<int:coid>/borrar", methods=["POST"])
@login_required
def delete_comment(coid):
    co = db.session.get(PostComment, coid) or abort(404)
    ch = co.post.channel
    if co.user_id != current_user.id and not current_user.is_admin and not mod_can(current_user, ch.campaign_id, "comentarios"):
        abort(403)
    db.session.delete(co)
    db.session.commit()
    nxt = request.form.get("next", "")
    return redirect(safe_next(nxt) if nxt else url_for("campaign", cid=ch.campaign_id, canal=ch.id))


@app.route("/publicacion/<int:pid>/imagen")
@login_required
def post_image(pid):
    p_ = db.session.get(Post, pid)
    if not p_ or not p_.image_mime or not is_campaign_member(current_user, db.session.get(Campaign, p_.channel.campaign_id)):
        abort(404)
    resp = Response(p_.image_data, mimetype=p_.image_mime)
    resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    return resp


@app.route("/campana/<int:cid>/avisame", methods=["POST"])
@login_required
def campaign_waitlist(cid):
    """Apuntarse (o desapuntarse) para que te avisen cuando haya plazas."""
    camp = db.session.get(Campaign, cid) or abort(404)
    row = CampaignWaitlist.query.filter_by(user_id=current_user.id, campaign_id=cid).first()
    if row:
        db.session.delete(row)
        flash("Ya no te avisaremos de esta campaña.", "info")
    elif camp.full and not campaign_member(current_user.id, cid):
        db.session.add(CampaignWaitlist(user_id=current_user.id, campaign_id=cid))
        flash("¡Hecho! Te avisaremos por mensaje cuando haya plazas.", "ok")
    db.session.commit()
    return redirect(url_for("campaign", cid=cid))


@app.route("/campana/<int:cid>/unirme", methods=["POST"])
@login_required
def join_campaign(cid):
    """El clipper pide entrar: solo responde a las preguntas. La cuenta la añade cuando le aceptan."""
    camp = db.session.get(Campaign, cid) or abort(404)
    back = redirect(url_for("campaign", cid=cid))
    if camp.status != "activa" or camp.exhausted:
        flash("Esta campaña ya no acepta clippers nuevos.", "error")
        return back
    if campaign_member(current_user.id, cid):
        flash("Ya enviaste tu solicitud para esta campaña.", "info")
        return back
    if camp.full or (camp.max_members and camp.members_accepted >= camp.max_members):
        flash("Las plazas de esta campaña están completas. Vuelve a mirar más tarde.", "error")
        return back
    answers = []
    for i, q in enumerate(camp.question_list):
        a = (request.form.get(f"q_{i}") or "").strip()[:1500]
        if not a:
            flash("Responde a todas las preguntas para enviar tu solicitud.", "error")
            return back
        answers.append([q, a])
    db.session.add(CampaignMember(user_id=current_user.id, campaign_id=cid,
                                  answers=json.dumps(answers, ensure_ascii=False) if answers else ""))
    try:
        db.session.commit()
    except IntegrityError:                         # doble clic: la solicitud ya estaba
        db.session.rollback()
        flash("Ya enviaste tu solicitud para esta campaña.", "info")
        return back
    notify_phone(f"🙋 {current_user.name} quiere unirse", f"«{camp.song}». Revisa su solicitud.",
                 url_for("admin_home", _anchor="unirse"), tags="raising_hand")
    flash("¡Solicitud enviada! Te avisaremos cuando el equipo la revise.", "ok")
    return back


def campaign_account_problem(camp, platform, handle):
    """¿Por qué no puede el clipper añadir esta cuenta a la campaña? None si puede (y la deja vinculada a su perfil)."""
    cid = camp.id
    if platform not in camp.platform_list:
        return "Elige una red de las que acepta la campaña."
    if not handle:
        return "Escribe el usuario de la cuenta con la que vas a publicar."
    if handle_owner(platform, handle, exclude_user_id=current_user.id):
        return f"La cuenta @{handle} ya está vinculada a otro clipper."
    other = (CampaignAccount.query.filter(CampaignAccount.platform == platform, CampaignAccount.handle == handle,
                                          CampaignAccount.campaign_id != cid, CampaignAccount.status != "rechazada")
             .join(Campaign).filter(Campaign.status != "finalizada").first())
    if other:                                          # cada cuenta es de una sola campaña: todo lo que publica es de ella
        return f"La cuenta @{handle} ya está en la campaña «{other.campaign.song}». Cada cuenta solo puede estar en una campaña."
    existing = CampaignAccount.query.filter_by(campaign_id=cid, platform=platform, handle=handle).first()
    if existing:
        return ("Ya has añadido esa cuenta a esta campaña." if existing.user_id == current_user.id
                else f"La cuenta @{handle} ya está en esta campaña con otro clipper.")
    if len(campaign_accounts(current_user.id, cid)) >= MAX_JOIN_ACCOUNTS:
        return f"Puedes añadir como máximo {MAX_JOIN_ACCOUNTS} cuentas por campaña."
    linked = current_user.handles(platform)
    if handle not in linked:
        if len(linked) >= MAX_HANDLES:
            return f"Ya tienes {MAX_HANDLES} cuentas de {PLATFORMS[platform]} vinculadas. Quita alguna en «Mi cuenta»."
        setattr(current_user, f"{platform}_handles", ",".join(linked + [handle]))
    return None


@app.route("/campana/<int:cid>/cuentas", methods=["POST"])
@login_required
def add_campaign_account(cid):
    """Ya aceptado en la campaña, el clipper añade la cuenta con la que publicará y luego la verifica con su bio."""
    camp = db.session.get(Campaign, cid) or abort(404)
    back = redirect(url_for("campaign", cid=cid))
    member = campaign_member(current_user.id, cid)
    if not member or member.status != "aceptada":
        flash("Podrás añadir tu cuenta cuando te acepten en la campaña.", "error")
        return back
    platform = request.form.get("platform", "")
    handle = viewcounter.clean_handle(request.form.get("handle", ""))
    problem = campaign_account_problem(camp, platform, handle)
    if problem:
        flash(problem, "error")
        return back
    verified = CampaignAccount.query.filter_by(user_id=current_user.id, platform=platform, handle=handle, bio_verified=True).first()
    db.session.add(CampaignAccount(user_id=current_user.id, campaign_id=cid, platform=platform, handle=handle,
                                   status="aceptada" if verified else "pendiente", decided_at=datetime.utcnow() if verified else None,
                                   bio_verified=bool(verified), bio_status="Verificada" if verified else ""))
    db.session.commit()
    if verified:
        flash(f"Cuenta @{handle} añadida. Ya estaba verificada: puedes subir clips desde ella.", "ok")
    else:
        flash(f"Cuenta @{handle} añadida. Pon el código {current_user.bio_code()} en su bio y pulsa «Comprobar».", "ok")
    return back


BIO_WAIT = 90          # segundos entre comprobaciones de la misma cuenta


def check_bio(aid):
    """Lee la bio con Apify y marca la cuenta como verificada si tiene el código. Va en segundo plano."""
    acc = db.session.get(CampaignAccount, aid)
    if not acc:
        return
    code = acc.user.bio_code()
    try:
        bio = viewcounter.fetch_bio(acc.platform, acc.handle)
    except Exception as e:  # noqa: BLE001
        log.warning("No se pudo leer la bio de @%s: %s", acc.handle, e)
        acc.bio_status = "No hemos podido leer tu perfil ahora. Inténtalo en unos minutos."
        db.session.commit()
        return
    if bio is None:
        acc.bio_status = f"No encontramos el perfil @{acc.handle}. Revisa que el usuario esté bien y que el perfil sea público."
    elif code.lower() in bio.lower():
        now = datetime.utcnow()
        others = CampaignAccount.query.filter_by(user_id=acc.user_id, platform=acc.platform, handle=acc.handle).all()
        for a in others:              # la misma cuenta queda verificada en todas sus campañas
            a.bio_verified, a.bio_status = True, "Verificada"
            if a.status == "pendiente":
                a.status, a.decided_at = "aceptada", now
    else:
        acc.bio_status = f"Todavía no vemos el código {code} en la bio de @{acc.handle}. Guárdalo en tu perfil y vuelve a comprobar."
    db.session.commit()


@app.route("/campana/<int:cid>/cuenta/<int:aid>/comprobar", methods=["POST"])
@login_required
def verify_bio(cid, aid):
    acc = db.session.get(CampaignAccount, aid)
    if not acc or acc.user_id != current_user.id or acc.campaign_id != cid:
        abort(404)
    if acc.bio_verified:
        flash("Esa cuenta ya está verificada.", "ok")
        return redirect(url_for("campaign", cid=cid))
    if api_required() and api_ready(acc.platform):
        flash(f"Para verificar esta cuenta, conéctala con {official.LABELS.get(acc.platform, acc.platform)}.", "info")
        return redirect(url_for("campaign", cid=cid))
    if acc.bio_checked_at and (datetime.utcnow() - acc.bio_checked_at).total_seconds() < BIO_WAIT and acc.bio_status == "Comprobando…":
        flash("Ya lo estamos comprobando. Recarga la página en un momento.", "info")
        return redirect(url_for("campaign", cid=cid))
    acc.bio_checked_at, acc.bio_status = datetime.utcnow(), "Comprobando…"
    db.session.commit()
    if not viewcounter.APIFY_TOKEN:
        acc.bio_status = "La comprobación automática no está disponible ahora mismo. Inténtalo de nuevo en un rato."
        db.session.commit()
        return redirect(url_for("campaign", cid=cid))

    def run(app_obj=app, aid=aid):
        with app_obj.test_request_context(base_url=BASE_URL or "http://localhost"):
            try:
                check_bio(aid)
            except Exception:  # noqa: BLE001
                log.exception("Fallo comprobando la bio")
                db.session.rollback()
    threading.Thread(target=run, daemon=True).start()
    return redirect(url_for("campaign", cid=cid))


def account_open_clips(acc):
    """Clips de esa cuenta en la campaña que aún no están cerrados (contando, verificando o en revisión)."""
    q = Submission.query.filter(Submission.user_id == acc.user_id, Submission.campaign_id == acc.campaign_id,
                                Submission.platform == acc.platform, Submission.status == "pendiente")
    return q.filter(db.or_(Submission.author == acc.handle, Submission.author == "", Submission.author.is_(None))).count()


def remove_campaign_account(acc, by_staff=False):
    """Quita la cuenta de la campaña. Devuelve un error si no se puede (tiene clips en marcha)."""
    n = account_open_clips(acc)
    if n and not by_staff:
        return (f"@{acc.handle} tiene {n} {'clip' if n == 1 else 'clips'} en marcha en esta campaña. "
                "Espera a que se aprueben o se rechacen, o escribe a soporte.")
    label = f"@{acc.handle} ({PLATFORMS.get(acc.platform, acc.platform)})"
    audit("cuenta_quitada", f"{acc.user.email} · {label} · «{acc.campaign.song}»" + (" · por el equipo" if by_staff else ""))
    db.session.delete(acc)
    db.session.commit()
    return None


@app.route("/campana/<int:cid>/cuenta/<int:aid>/quitar", methods=["POST"])
@login_required
def remove_account(cid, aid):
    acc = db.session.get(CampaignAccount, aid)
    if not acc or acc.user_id != current_user.id or acc.campaign_id != cid:
        abort(404)
    handle = acc.handle
    err = remove_campaign_account(acc)
    flash(err or f"Has quitado @{handle} de esta campaña. Ya no se buscarán clips nuevos en esa cuenta.", "error" if err else "ok")
    return redirect(url_for("campaign", cid=cid))


@app.route("/campana/<int:cid>/cuenta/<int:aid>/estado")
@login_required
def bio_state(cid, aid):
    """Para que la página sepa sola cuándo ha terminado la comprobación de la bio (sin recargar a mano)."""
    acc = db.session.get(CampaignAccount, aid)
    if not acc or acc.user_id != current_user.id or acc.campaign_id != cid:
        abort(404)
    stuck = acc.bio_checked_at and (datetime.utcnow() - acc.bio_checked_at).total_seconds() > 300
    return {"checking": acc.bio_status == "Comprobando…" and not stuck, "verified": bool(acc.bio_verified)}


CLIP_TABS = {"todos": "Todos", "contando": "Contando vistas", "estadisticas": "Verificar vistas", "revisar": "En revisión", "aprobado": "Aprobados", "rechazado": "Rechazados"}


def clipper_stats(subs):
    approved = [s for s in subs if s.status == "aprobado"]
    return {"views": sum(s.views or 0 for s in subs if s.status != "rechazado"),
            "earned": cents(sum(s.earned or 0 for s in approved)),
            "sent": len(subs), "approved": len(approved),
            "rate": round(len(approved) / len([s for s in subs if s.status in ("aprobado", "rechazado")]) * 100)
            if any(s.status in ("aprobado", "rechazado") for s in subs) else None}


@app.route("/enviar", methods=["GET", "POST"])
@app.route("/mis-clips", methods=["GET", "POST"])
@login_required
def my_clips():
    joined = {a.campaign_id for a in CampaignAccount.query.filter_by(user_id=current_user.id, status="aceptada")}
    joined |= {m.campaign_id for m in CampaignMember.query.filter_by(user_id=current_user.id, status="aceptada")}
    camps = [c for c in active_campaigns() if c.id in joined]
    if request.method == "POST":
        camp = db.session.get(Campaign, request.form.get("campaign_id", type=int) or 0)
        if not camp:
            flash("Elige una campaña.", "error")
        else:
            ok, msg = submit_clip(camp, request.form.get("url", ""))
            flash(msg, "ok" if ok else "error")
        return redirect(url_for("my_clips", c=request.form.get("campaign_id", "")))
    allsubs = sorted(own_subs(current_user), key=lambda s: s.created_at, reverse=True)
    tab = request.args.get("tab", "todos")
    tab = tab if tab in CLIP_TABS else "todos"
    fc = request.args.get("campana", type=int)
    fp = request.args.get("red", "")
    fp = fp if fp in PLATFORMS else ""
    dias, period = clip_period(request.args.get("dias"), allsubs)
    q = " ".join((request.args.get("q") or "").split())[:80]
    orden = request.args.get("orden", "recientes")
    orden = orden if orden in ("recientes", "vistas", "ganado") else "recientes"
    scoped = [s for s in allsubs if (not fc or s.campaign_id == fc) and (not fp or s.platform == fp)]
    an = clipper_analytics(scoped, start=period["start"], end=period["end"])
    ql = q.lower().lstrip("#@")
    subs = [s for s in scoped if (tab == "todos" or clip_stage(s) == tab)
            and (not ql or ql in f"{s.id} {s.url} {s.author or ''} {s.campaign.song} {s.campaign.artist}".lower())]
    if orden == "vistas":
        subs.sort(key=lambda s: -(s.views or 0))
    elif orden == "ganado":
        subs.sort(key=lambda s: -float(s.earned or 0))
    counts = {t: sum(1 for s in scoped if clip_stage(s) == t) for t in CLIP_TABS if t != "todos"}
    counts["todos"] = len(scoped)
    my_camps = sorted({s.campaign for s in allsubs}, key=lambda c: c.song.lower())
    stats_sent = sorted((s for s in allsubs if s.stats_status == "enviado"), key=lambda s: s.stats_at or s.created_at,
                        reverse=True)[:30]
    show_stats = bool(counts.get("estadisticas") or stats_sent or bunny_ready())
    if tab == "estadisticas" and not show_stats:
        return redirect(url_for("my_clips"))
    aud = None                                      # en Mis clips ya no se enseña la audiencia (ubicación, edad, sexo)
    page = max(request.args.get("p", 1, type=int), 1)             # de 50 en 50; filtros y búsqueda van sobre todos
    total = len(subs)
    subs = subs[: page * LIST_PAGE]
    return render_template("submit.html", total=total, more=total > len(subs), page=page, camps=camps, subs=subs, selected=request.args.get("c", type=int), aud=aud,
                           tab=tab, counts=counts, stats=clipper_stats(allsubs), my_camps=my_camps, fc=fc, fp=fp,
                           stats_sent=stats_sent, show_stats=show_stats, now=datetime.utcnow(), an=an, dias=dias,
                           q=q, orden=orden, ranges=CLIP_RANGES, period=period)


def clip_deletable(s):
    """El clipper puede borrar un clip suyo si no ha cobrado nada por él (no aprobado) ni tiene una apelación en curso."""
    return s.status != "aprobado" and s.appeal_status != "pendiente"


@app.route("/mis-clips/<int:sid>/eliminar", methods=["POST"])
@login_required
def delete_clip(sid):
    s = db.session.get(Submission, sid)
    if not s or s.user_id != current_user.id:
        abort(404)
    if not clip_deletable(s):
        flash("Este clip ya está aprobado o tiene una apelación en curso: no se puede borrar. Escribe a soporte si hay un problema.", "error")
        return redirect(request.referrer or url_for("my_clips"))
    if not IgnoredClip.query.filter_by(video_key=s.video_key).first():
        db.session.add(IgnoredClip(user_id=current_user.id, video_key=s.video_key))
    ViewSnapshot.query.filter_by(submission_id=s.id).delete(synchronize_session=False)
    audit("clip_borrado_por_clipper", f"#{s.id} · {s.url} · «{s.campaign.song}»")
    db.session.delete(s)
    db.session.commit()
    flash("Clip eliminado. No volverá a aparecer solo; si te equivocaste, añádelo a mano con su enlace.", "ok")
    return redirect(request.referrer or url_for("my_clips"))


# ---------------------------------------------------------------- ranking
RANK_PERIODS = {"global": ("Siempre", 0), "mes": ("Este mes", 30), "semana": ("Esta semana", 7)}


def mask_name(name):
    """«Ana García López» → «Ana G.» — en el ranking nadie ve el nombre completo de los demás."""
    parts = (name or "Clipper").split()
    return parts[0][:16] + (f" {parts[1][0].upper()}." if len(parts) > 1 and parts[1] else "")


def ranking(period="global", limit=50):
    """Clasificación. «Siempre»: por dinero ganado (la misma del Inicio). «Esta semana» y «Este mes»: por las vistas
    conseguidas DENTRO del periodo (vistas de ahora menos la última lectura anterior al periodo), no por clips enviados."""
    days = RANK_PERIODS.get(period, RANK_PERIODS["global"])[1]
    base_q = (db.session.query(Submission.user_id).join(User, User.id == Submission.user_id)
              .filter(Submission.status == "aprobado", User.is_banned.is_(False), User.is_admin.is_(False)))
    if days:
        since = datetime.utcnow() - timedelta(days=days)
        before = (db.session.query(ViewSnapshot.submission_id.label("sid"), db.func.max(ViewSnapshot.views).label("v0"))
                  .filter(ViewSnapshot.taken_at < since).group_by(ViewSnapshot.submission_id).subquery())
        gained = db.func.sum(db.case((Submission.views > db.func.coalesce(before.c.v0, 0),
                                      Submission.views - db.func.coalesce(before.c.v0, 0)), else_=0))
        q = (base_q.outerjoin(before, before.c.sid == Submission.id)
             .with_entities(Submission.user_id, gained, db.literal(None), db.func.count(Submission.id))
             .group_by(Submission.user_id).having(gained > 0).order_by(gained.desc(), Submission.user_id))
    else:
        q = (base_q.with_entities(Submission.user_id, db.func.sum(Submission.views), db.func.sum(Submission.earned),
                                  db.func.count(Submission.id))
             .group_by(Submission.user_id)                  # por dinero ganado; a igualdad, por vistas
             .order_by(db.func.sum(Submission.earned).desc(), db.func.sum(Submission.views).desc()))
    def load():
        return [tuple(r) for r in q.limit(limit).all()]
    rows = ttl_cache(f"ranking:{period}:{limit}", 120, load)
    users = {u.id: u for u in User.query.filter(User.id.in_([r[0] for r in rows])).all()} if rows else {}
    return [{"pos": i + 1, "user": users[r[0]], "name": mask_name(users[r[0]].name), "views": int(r[1] or 0),
             "earned": cents(r[2]) if r[2] is not None else None, "clips": r[3]} for i, r in enumerate(rows) if r[0] in users]


RANK_GOALS = (1000, 500, 250, 100, 50, 25, 10)      # «te faltan X para el top N»
RANK_FIRE = 10                                        # subir al menos estos puestos de un día a otro lleva fueguito


def rank_table():
    """Clasificación global: (usuario, ganado, vistas) de quien tiene algún clip aprobado, ya en orden. 2 min en caché."""
    def load():
        e, v = db.func.coalesce(db.func.sum(Submission.earned), 0), db.func.coalesce(db.func.sum(Submission.views), 0)
        q = (db.session.query(Submission.user_id, e, v).join(User, User.id == Submission.user_id)
             .filter(Submission.status == "aprobado", User.is_banned.is_(False), User.is_admin.is_(False))
             .group_by(Submission.user_id).order_by(e.desc(), v.desc(), Submission.user_id))
        return [(uid, cents(a), int(b or 0)) for uid, a, b in q]
    return ttl_cache("rank_table", 120, load)


def _clippers_before(uid=None):
    q = db.session.query(db.func.count(User.id)).filter(User.is_banned.is_(False), User.is_admin.is_(False))
    if uid is not None:
        q = q.filter(User.id < uid)
    return int(q.scalar() or 0)


def my_rank(user):
    """Tu puesto en la clasificación global. Sale siempre: quien aún no ha ganado nada va detrás, por orden de llegada."""
    rows = rank_table()
    total = max(ttl_cache("clippers_total", 120, _clippers_before), len(rows), 1)
    idx = next((i for i, r in enumerate(rows) if r[0] == user.id), None)
    if idx is not None:
        pos, earned, views = idx + 1, rows[idx][1], rows[idx][2]
    else:
        ranked_before = sum(1 for r in rows if r[0] < user.id)
        pos, earned, views = len(rows) + 1 + max(0, _clippers_before(user.id) - ranked_before), 0.0, 0
    total = max(total, pos)
    goal = pos - 1 if pos <= 10 else next((g for g in RANK_GOALS if g < pos), 10)
    goal = min(goal, len(rows))                       # nadie por delante con dinero más allá del último de la lista
    target = rows[goal - 1] if goal >= 1 and goal < pos else None
    need = cents(target[1] - earned + 0.01) if target else 0
    up = (user.rank_prev - pos) if user.rank_prev and user.rank_prev > pos else 0
    return {"pos": pos, "total": total, "earned": earned, "views": views, "pct": max(1, round(pos / total * 100)),
            "goal": goal if target else 0, "goal_top": bool(target) and goal >= 10, "need": need,
            "bar": 100 if not target else (min(100, round(earned / target[1] * 100)) if target[1] else 0),
            "up": up, "fire": up >= RANK_FIRE}


def rank_top(n=6):
    rows = rank_table()[:n]
    users = {u.id: u for u in User.query.filter(User.id.in_([r[0] for r in rows] or [0]))}
    return [{"pos": i + 1, "user": users[r[0]], "name": mask_name(users[r[0]].name), "earned": r[1], "views": r[2]}
            for i, r in enumerate(rows) if r[0] in users]


def snapshot_ranks():
    """Tras la lectura diaria: guarda el puesto de cada clipper (y el del día anterior) para enseñar las subidas."""
    _ttl.pop("rank_table", None)                      # con las cifras recién leídas, no las guardadas
    rows = rank_table()
    ranked = {r[0]: i + 1 for i, r in enumerate(rows)}
    rest = [uid for (uid,) in db.session.query(User.id).filter(User.is_banned.is_(False), User.is_admin.is_(False))
            .order_by(User.id) if uid not in ranked]
    pos = dict(ranked)
    for k, uid in enumerate(rest):
        pos[uid] = len(rows) + 1 + k
    db.session.execute(db.update(User).values(rank_prev=User.rank_pos))
    db.session.bulk_update_mappings(User, [{"id": uid, "rank_pos": p_} for uid, p_ in pos.items()])
    db.session.commit()
    return len(pos)


@app.route("/ranking")
@login_required
def ranking_page():
    period = request.args.get("p", "global")             # por defecto, la misma clasificación que enseña el Inicio
    period = period if period in RANK_PERIODS else "global"
    rows = ranking(period)
    me = next((r for r in rows if r["user"].id == current_user.id), None)
    return render_template("ranking.html", rows=rows, period=period, me=me, periods=RANK_PERIODS)


def first_steps(user):
    """Los 4 primeros pasos del clipper, para la tarjeta de bienvenida."""
    members = CampaignMember.query.filter_by(user_id=user.id).all()
    steps = [
        ("Completa tu perfil", bool(user.onboarded_at), url_for("onboarding")),
        ("Únete a una campaña", any(m.status == "aceptada" for m in members), url_for("campaigns_page")),
        ("Sube tu primer clip", bool(user.submissions), url_for("my_clips")),
        ("Conecta Whop para cobrar", bool(user.whop_user_id), url_for("account", _anchor="cobro")),
    ]
    return {"steps": steps, "done": sum(1 for s in steps if s[1])}


def clips_of_week(limit=3):
    """Los clips aprobados con más vistas de los últimos 7 días. Si la semana trae pocos, la tabla se completa con los
    mejores de los últimos 30 días y, si aún faltan, con los mejores de siempre (nunca queda medio vacía)."""
    base = (Submission.query.options(joinedload(Submission.user), joinedload(Submission.campaign))
            .join(Campaign).join(User, User.id == Submission.user_id)
            .filter(Submission.status == "aprobado", User.is_banned.is_(False), User.is_admin.is_(False),
                    Submission.views > 0))                                                   # igual que el ranking
    out, now = [], datetime.utcnow()
    for days in (7, 30, 0):
        q = base.filter(Submission.id.notin_([s.id for s in out] or [0]))
        if days:
            q = q.filter(Submission.created_at >= now - timedelta(days=days))
        out += q.order_by(Submission.views.desc()).limit(limit - len(out)).all()
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- bienvenida (un solo paso, todo obligatorio)
USERNAME_RE = re.compile(r"^[a-z0-9._]{3,24}$")


def clean_username(raw):
    return (raw or "").strip().lstrip("@").lower()


def username_problem(un, uid):
    """Por qué no vale ese @usuario (o None si vale)."""
    if not USERNAME_RE.match(un):
        return "Tu usuario: de 3 a 24 letras, números, punto o guion bajo, sin espacios."
    if User.query.filter(db.func.lower(User.username) == un, User.id != uid).first():
        return f"El usuario @{un} ya está cogido. Prueba otro."
    return None


def suggest_username(u):
    import unicodedata
    base = unicodedata.normalize("NFKD", u.name or "").encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]", "", base)[:18] or "clipper"
    base = base if len(base) >= 3 else base + "clip"
    for i in range(30):
        cand = base if i == 0 else f"{base}{secrets.randbelow(900) + 100}"
        if not username_problem(cand, u.id):
            return cand
    return ""


@app.route("/bienvenida", methods=["GET", "POST"])
@login_required
def onboarding():
    u = current_user
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()[:120]
        un = clean_username(request.form.get("username"))
        c = request.form.get("country", "")
        other = " ".join((request.form.get("country_other") or "").split())[:60]
        file = request.files.get("photo")
        photo = None
        if file and file.filename:
            photo = process_avatar(file)
            if not photo:
                flash("La foto tiene que ser una imagen (JPG, PNG o WEBP).", "error")
                return redirect(url_for("onboarding"))
        if photo:                                # la foto se guarda ya, aunque falte otro dato
            u.avatar_data, u.avatar_ver = photo, (u.avatar_ver or 0) + 1
            u.avatar_url = url_for("avatar", uid=u.id, v=u.avatar_ver)
            db.session.commit()
        problem = ("Escribe tu nombre." if len(name) < 2 else
                   username_problem(un, u.id) or
                   ("Elige tu país." if c not in COUNTRIES else
                    "Escribe en qué país vives." if c == "OT" and len(other) < 2 else
                    TERMS_NEEDED_MSG if needs_terms(u) and not request.form.get("acepto") else None))
        if problem:
            session["onb_form"] = {"name": name, "username": un, "country": c, "country_other": other}
            flash(problem, "error")
            return redirect(url_for("onboarding"))
        u.name, u.username = name, un
        u.country, u.country_other = c, (other if c == "OT" else "")
        if needs_terms(u):
            u.accepted_terms_at, u.terms_version = datetime.utcnow(), TERMS_VERSION
        u.languages = "es"                       # todos publican en español: ya no se pregunta
        u.onboarded_at = datetime.utcnow()       # el cobro (Whop) se conecta luego en «Mi cuenta»
        session.pop("onb_form", None)
        notify_user(u.id, "bienvenida", f"Bienvenido a {APP_NAME}, {name.split()[0]}",
                    "Así empiezas: mira la guía de Formación, elige una campaña y pide unirte.", "/formacion")
        db.session.commit()
        flash("¡Perfil listo! Elige una campaña y pide unirte.", "ok")
        return redirect(url_for("index"))
    form = session.pop("onb_form", None) or {"name": u.name, "username": u.username or suggest_username(u),
                                             "country": u.country, "country_other": u.country_other}
    return render_template("onboarding.html", form=form, ask_terms=needs_terms(u))


def process_avatar(file):
    """Foto de perfil: cuadrada, 256 px, JPEG limpio (sin datos de la cámara)."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        img = Image.open(file.stream, formats=IMG_FORMATS)
        img.verify()
        file.stream.seek(0)
        img = ImageOps.exif_transpose(Image.open(file.stream, formats=IMG_FORMATS)).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) + IMG_BOMB:
        return None
    img = ImageOps.fit(img, (256, 256))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85, optimize=True)
    return out.getvalue()


@app.route("/foto/<int:uid>")
@login_required
def avatar(uid):
    u = db.session.get(User, uid)
    if not u or not u.avatar_data:
        abort(404)
    resp = Response(u.avatar_data, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    return resp


@app.route("/ganancias")
@login_required
def earnings():
    tab = request.args.get("tab", "campanas")
    if tab == "pendiente":                      # los clips en revisión viven en «Mis clips»
        return redirect(url_for("my_clips", tab="revisar"))
    if tab != "retiros":
        tab = "campanas"
    whop_sync([p for p in current_user.payouts if p.status == "procesando"])
    release_stuck_payouts(Payout.query.filter_by(user_id=current_user.id))
    m = user_money(current_user)
    by_camp = {}                                # lo ganado, agrupado por campaña (no clip a clip)
    for s_, a in m["earned_rows"] + m["live_rows"]:
        row = by_camp.setdefault(s_.campaign_id, {"camp": s_.campaign, "clips": 0, "views": 0, "amount": 0.0, "last": s_.created_at})
        row["clips"] += 1
        row["views"] += s_.views or 0
        row["amount"] += a
        row["last"] = max(row["last"], s_.created_at)
    camp_rows = sorted(by_camp.values(), key=lambda r: (r["camp"].status == "finalizada", -r["amount"]))
    payouts = sorted(current_user.payouts, key=lambda p: p.created_at, reverse=True)
    return render_template("earnings.html", m=m, tab=tab, payouts=payouts, camp_rows=camp_rows)


_withdraw_lock = threading.Lock()


@app.route("/ganancias/retirar", methods=["POST"])
@login_required
def withdraw():
    if not CLIPPER_WITHDRAW:
        flash("Ya no hace falta pedir retiros: cuando termina cada campaña, te enviamos lo ganado a tu Whop.", "info")
        return redirect(url_for("earnings"))
    if not current_user.payout_ready:
        flash("Primero conecta tu usuario de Whop en «Mi cuenta».", "error")
        return redirect(url_for("account", _anchor="cobro"))
    with _withdraw_lock:
        lock_row(User, current_user.id)          # dos retiros a la vez del mismo clipper: el segundo espera y ve el primero
        m = user_money(current_user)
        if m["open_payout"] or Payout.query.filter(Payout.user_id == current_user.id,
                                                   Payout.status.in_(PAYOUT_OPEN)).first():
            flash("Ya tienes un retiro en curso. Podrás pedir otro cuando termine.", "error")
            return redirect(url_for("earnings", tab="retiros"))
        if m["available"] < CENT:
            flash("Aún no tienes saldo para retirar. Lo que ganas en una campaña se puede retirar cuando la campaña termina.", "error")
            return redirect(url_for("earnings"))
        if m["available"] < MIN_WITHDRAW:
            flash(f"El retiro mínimo es {money(MIN_WITHDRAW)}.", "error")
            return redirect(url_for("earnings", tab="retiros"))
        asked = (request.form.get("amount") or "").strip()
        amount = cents(parse_float(asked, 0) or 0) if asked else m["available"]
        if amount < 0.01:
            flash("Escribe cuánto quieres retirar.", "error")
            return redirect(url_for("earnings"))
        if amount > m["available"] + 1e-9:
            flash(f"Solo tienes {money(m['available'])} disponibles para retirar.", "error")
            return redirect(url_for("earnings"))
        if amount < MIN_WITHDRAW:
            flash(f"El retiro mínimo es {money(MIN_WITHDRAW)}.", "error")
            return redirect(url_for("earnings"))
        parts, left = [], amount               # se reparte entre los Whop de los creadores, empezando por el que más debe
        for cid, avail in sorted(m["by_creator"].items(), key=lambda kv: -kv[1]):
            take = cents(min(avail, left))
            if take >= max(MIN_WITHDRAW, CENT):
                parts.append((cid, take))
                left = cents(left - take)
            if left < CENT:
                break
        if not parts:
            flash(f"Cada pago por Whop tiene que ser de al menos {money(MIN_WITHDRAW)}. Prueba con una cantidad mayor.", "error")
            return redirect(url_for("earnings"))
        amount = cents(sum(t for _, t in parts))
        created = []
        auto_today = auto_paid_last_day()
        for cid, take in parts:
            auto = (wallet_ready(cid) and (WHOP_AUTO_MAX <= 0 or take <= WHOP_AUTO_MAX)
                    and (WHOP_AUTO_DAILY <= 0 or auto_today + take <= WHOP_AUTO_DAILY))
            if auto:
                auto_today += take
            p = Payout(user_id=current_user.id, creator_id=cid, amount=take, method=current_user.payout_method,
                       status="procesando" if auto else "solicitado",
                       note="" if auto or wallet_ready(cid) else "Esperando a que se conecte el Whop del creador",
                       details=f"@{current_user.whop_username} ({current_user.whop_user_id})")
            db.session.add(p)
            created.append((p, auto))
        db.session.commit()
    log.info("Retiro: user=%s amount=%s partes=%s", current_user.id, amount, len(created))
    results = []
    for p, auto in created:
        if auto:
            results.append(whop_pay(p))
            db.session.commit()
        else:
            results.append("espera")
    paid = cents(sum(p.amount for (p, _), r in zip(created, results) if r == "pagado"))
    waiting = cents(sum(p.amount for (p, _), r in zip(created, results) if r in ("procesando", "espera")))
    failed = cents(sum(p.amount for (p, _), r in zip(created, results) if r == "fallido"))
    if paid:
        notify_phone(f"✅ Pagado por Whop: {money(paid)}", f"{current_user.name} · @{current_user.whop_username}",
                     url_for("admin_payouts"), tags="white_check_mark")
    if any(r == "espera" for r in results):
        notify_phone(f"💸 Retiro de {money(waiting)} esperando", f"{current_user.name}: revisa Retiros en el panel.",
                     url_for("admin_payouts"), tags="money_with_wings")
    msgs = []
    if paid:
        msgs.append(f"¡Listo! Te hemos enviado {money(paid)} a tu cuenta de Whop (@{current_user.whop_username}).")
    processing = cents(sum(p.amount for (p, _), r in zip(created, results) if r == "procesando"))
    held = [p for (p, _), r in zip(created, results) if r == "espera"]
    if processing:
        msgs.append(f"Estamos enviando {money(processing)} a tu cuenta de Whop. Llegará en unos minutos.")
    if any(wallet_ready(p.creator_id) for p in held):
        msgs.append(f"Retiro de {money(sum(p.amount for p in held if wallet_ready(p.creator_id)))} solicitado. "
                    "Por ser una cantidad alta lo revisamos antes de enviarlo a tu Whop.")
    if any(not wallet_ready(p.creator_id) for p in held):
        msgs.append(f"{money(sum(p.amount for p in held if not wallet_ready(p.creator_id)))} quedan reservados para ti: "
                    "te los enviaremos en cuanto el creador de esa campaña conecte su Whop.")
    if failed:
        msgs.append(f"Whop no ha podido enviar {money(failed)}. No se te ha descontado: sigue en tu saldo.")
    flash(" ".join(msgs), "error" if failed and not paid and not waiting else "ok")
    return redirect(url_for("earnings", tab="retiros"))


@app.route("/cuenta/tema", methods=["POST"])
@login_required
def set_theme():
    """Modo oscuro: lo elige cada usuario (Ajustes o menú del perfil) y se guarda en su cuenta."""
    current_user.theme = "dark" if request.form.get("theme") == "dark" else ""
    db.session.commit()
    if request.headers.get("X-Requested-With") == "fetch":
        return ("", 204)
    return redirect(url_for("account", _anchor="cuenta"))


@app.route("/cuenta", methods=["GET", "POST"])
@login_required
def account():
    """Ajustes del clipper: perfil, cobros, notificaciones y cuenta, en una sola página con índice a la izquierda."""
    if request.method == "POST":
        section = request.form.get("section")
        if not CLIPPERS_ON and section != "perfil":               # los cobros y las redes del clipper
            abort(404)
        if section == "perfil":
            u = current_user
            name = (request.form.get("name") or "").strip()[:120]
            if len(name) < 2:
                flash("Escribe tu nombre.", "error")
                return redirect(url_for("account", _anchor="perfil"))
            file = request.files.get("photo")
            if file and file.filename:
                data = process_avatar(file)
                if not data:
                    flash("La foto tiene que ser una imagen (JPG, PNG o WEBP).", "error")
                    return redirect(url_for("account", _anchor="perfil"))
                u.avatar_data, u.avatar_ver = data, (u.avatar_ver or 0) + 1
                u.avatar_url = url_for("avatar", uid=u.id, v=u.avatar_ver)
            c = request.form.get("country", "")
            other = " ".join((request.form.get("country_other") or "").split())[:60]
            if c in COUNTRIES:
                if c == "OT" and len(other) < 2:
                    flash("Escribe en qué país vives.", "error")
                    return redirect(url_for("account", _anchor="perfil"))
                u.country, u.country_other = c, (other if c == "OT" else "")
            un = clean_username(request.form.get("username"))
            if un and un != (u.username or ""):
                problem = username_problem(un, u.id)
                if problem:
                    flash(problem, "error")
                    return redirect(url_for("account", _anchor="perfil"))
                u.username = un
            u.name = name
            db.session.commit()
            flash("Perfil guardado.", "ok")
            return redirect(url_for("account", _anchor="perfil"))
        if section == "cobro_usar":
            method = request.form.get("payout_method", "")
            if method == WHOP_METHOD and current_user.whop_user_id and whop_enabled():
                current_user.payout_method = WHOP_METHOD
            else:
                flash("Primero conecta esa forma de cobro.", "error")
                return redirect(url_for("account", _anchor="cobro"))
            db.session.commit()
            flash(f"Ahora cobrarás por {current_user.payout_label}.", "ok")
            return redirect(url_for("account", _anchor="cobro"))
        if section == "cobro" and request.form.get("payout_method") == WHOP_METHOD:
            username = (request.form.get("whop_username") or "").strip().lstrip("@")
            if "whop.com/" in username:
                username = username.rstrip("/").rsplit("/", 1)[-1].lstrip("@")
            if not whop_enabled():
                flash("El cobro por Whop aún no está activado. De momento puedes cobrar en USDT.", "info")
            elif not WHOP_USERNAME_RE.match(username):
                flash("Escribe tu nombre de usuario de Whop (sin espacios), por ejemplo @tunombre.", "error")
            else:
                uid, uname = whop_find_user(username)
                if not uid:
                    flash(f"No encontramos el usuario @{username} en Whop. Revisa que esté bien escrito: "
                          "lo ves en tu perfil de whop.com.", "error")
                else:
                    set_whop(current_user, uid, uname)
                    db.session.commit()
                    flash(f"Whop conectado: @{uname}. Cuando retires, el dinero llegará al momento a tu saldo de Whop.", "ok")
            return redirect(url_for("account", _anchor="cobro"))
        if section == "cobro":
            flash(PAYOUT_ONLY_WHOP_MSG, "info")
            return redirect(url_for("account", _anchor="cobro"))
        if section == "redes":
            for p in PLATFORMS:
                raw = request.form.get(f"handles_{p}", "")
                handles = []
                for h in raw.replace("\n", ",").replace(" ", ",").split(","):
                    h = viewcounter.clean_handle(h)
                    if h and h not in handles:
                        handles.append(h)
                if len(handles) > MAX_HANDLES:
                    flash(f"Puedes vincular como máximo {MAX_HANDLES} cuentas por red.", "error")
                    return redirect(url_for("account"))
                for h in handles:
                    owner = handle_owner(p, h, exclude_user_id=current_user.id)
                    if owner:
                        flash(f"La cuenta @{h} de {PLATFORMS[p]} ya está vinculada a otro clipper. "
                              f"Si es tuya, escríbenos{(' a ' + SUPPORT_EMAIL) if SUPPORT_EMAIL else ''}.", "error")
                        return redirect(url_for("account"))
                setattr(current_user, f"{p}_handles", ",".join(handles))
            db.session.commit()
            flash("Cuentas guardadas.", "ok")
        return redirect(request.args.get("next") and safe_next(request.args.get("next")) or url_for("account"))
    tokens = ApiToken.query.filter_by(user_id=current_user.id).order_by(ApiToken.platform).all()
    # de qué cliente es cada cuenta: se vuelve a conectar desde él, o se perderían los permisos de contestar y publicar
    client_of = {} if CLIPPERS_ON or not tokens else {
        (p, (h or "").lower()): cid for p, h, cid in db.session.query(CampaignAccount.platform, CampaignAccount.handle, CampaignAccount.campaign_id)
        .join(Campaign, Campaign.id == CampaignAccount.campaign_id).filter(Campaign.status == DIST_STATUS)}
    return render_template("account.html", events=NOTIFY_EVENTS, channels=NOTIFY_CHANNELS, wants=wants, tokens=tokens, client_of=client_of,
                           devices=PushSub.query.filter_by(user_id=current_user.id).count(),
                           push_ready=push_ready(), vapid=VAPID_PUBLIC_KEY, clipper_push=CLIPPER_PUSH)


# ---------------------------------------------------------------- panel de admin
def _per_request(key, fn):
    """Calcula algo una sola vez por petición (la campanita y el menú del panel piden lo mismo varias veces)."""
    if not has_request_context():
        return fn()
    memo = g.setdefault("_memo", {})
    if key not in memo:
        memo[key] = fn()
    return memo[key]


_ttl, _ttl_lock = {}, threading.Lock()
_ttl_busy, _ttl_pool = set(), ThreadPoolExecutor(1, thread_name_prefix="al-dia")      # de uno en uno: que no le quite sitio a las páginas
TTL_STALE = 6 * 3600                                  # hasta cuándo vale lo de antes mientras se recalcula


def ttl_cache(key, seconds, fn, later=None):
    """Guarda un cálculo caro unos segundos (cifras iguales para todos: rankings, totales de campaña…).
    Con miles de usuarios, cada página deja de repetir las mismas sumas. Solo valores sencillos (nunca filas de la base
    de datos). En las pruebas no se guarda nada.
    `later`: el mismo cálculo sin nada de esta petición (ni la sesión de la base de datos ni quién mira). Con él nadie espera:
    al caducar se enseña lo de antes y se recalcula por detrás (29 dic, Mustapha: «quiero todo al instante»)."""
    if app.testing or os.environ.get("PYTEST_CURRENT_TEST"):
        return _per_request(key, fn)
    now = time.time()
    hit = _ttl.get(key)
    if hit and hit[0] > now:
        return hit[1]
    if hit and later and hit[0] + TTL_STALE > now:
        _ttl_refresh(key, seconds, later)
        return hit[1]
    return _ttl_put(key, seconds, fn())


def _ttl_refresh(key, seconds, later):
    """Recalcula por detrás algo que ya ha caducado. Si ya se está haciendo, no se repite."""
    with _ttl_lock:
        if key in _ttl_busy:
            return
        _ttl_busy.add(key)
        was = _ttl.get(key)

    def work():
        try:
            with app.app_context():
                val = later()
            if _ttl.get(key) is was:                  # si mientras tanto se ha tirado o ha cambiado, esto ya no vale
                _ttl_put(key, seconds, val)
        except Exception:  # noqa: BLE001
            log.exception("No se pudo poner al día %s", key)
        finally:
            _ttl_busy.discard(key)
    _ttl_pool.submit(work)


def _ttl_put(key, seconds, val):
    now = time.time()
    with _ttl_lock:
        _ttl[key] = (now + seconds, val)
        if len(_ttl) > 500:                           # limpieza de lo caducado
            for k in [k for k, v in _ttl.items() if v[0] <= now]:
                _ttl.pop(k, None)
    return val


def review_queue(cid=None):
    """Clips pendientes repartidos en «por revisar» y «contando vistas»."""
    if cid is None:
        return _per_request("review_queue", lambda: _review_queue(None))
    return _review_queue(cid)


def _review_queue(cid):
    q = (Submission.query.filter_by(status="pendiente")
         .options(joinedload(Submission.user), joinedload(Submission.campaign)).order_by(Submission.created_at))
    if cid:
        q = q.filter(Submission.campaign_id == cid)
    rev, cnt = [], []
    for s_ in q.all():
        (rev if clip_stage(s_) == "revisar" else cnt).append(s_)
    return rev, cnt


def pending_by_campaign():
    """{campaña: {"clips": por revisar + apelaciones, "requests": solicitudes, "accounts": cuentas sin verificar}}."""
    return _per_request("pending_by_campaign", _pending_by_campaign)


def review_campaign_ids():
    """La campaña de cada clip que está «por revisar», SIN cargar los clips enteros (solo cuatro columnas).
    Misma regla que clip_stage: pendiente, ya llegó al mínimo y, si se piden estadísticas, ya las envió.
    Con miles de clips pendientes, cargar los clips completos en cada pantalla del panel costaba medio segundo."""
    def load():
        camps = {c.id: c for c in Campaign.query.all()}
        ask_stats = bunny_ready()
        out, rule = [], {}                                 # (campaña, red) -> (mínimo, tarifa): se calcula una vez, no por clip
        for cid, plat, views, st in (db.session.query(Submission.campaign_id, Submission.platform, Submission.views,
                                                       Submission.stats_status).filter(Submission.status == "pendiente")):
            camp = camps.get(cid)
            if not camp:
                continue
            if (cid, plat) not in rule:
                rule[(cid, plat)] = (camp.min_for(plat), camp.rate_for(plat))
            low, rate = rule[(cid, plat)]
            if low and (views or 0) / 1_000_000 * rate + 1e-9 < low:
                continue                                   # contando vistas
            if ask_stats and st != "enviado":
                continue                                   # falta el vídeo de estadísticas
            out.append(cid)
        return out
    return _per_request("review_campaign_ids", load)


def _pending_by_campaign():
    out = {}
    for cid_ in review_campaign_ids():
        out.setdefault(cid_, {"clips": 0, "requests": 0, "accounts": 0})["clips"] += 1
    for cid, n in (db.session.query(Submission.campaign_id, db.func.count(Submission.id))
                   .filter(Submission.appeal_status == "pendiente").group_by(Submission.campaign_id)):
        out.setdefault(cid, {"clips": 0, "requests": 0, "accounts": 0})["clips"] += n
    for cid, n in (db.session.query(CampaignMember.campaign_id, db.func.count(CampaignMember.id))
                   .filter(CampaignMember.status == "pendiente").group_by(CampaignMember.campaign_id)):
        out.setdefault(cid, {"clips": 0, "requests": 0, "accounts": 0})["requests"] = n
    for cid, n in (db.session.query(CampaignAccount.campaign_id, db.func.count(CampaignAccount.id))
                   .filter(CampaignAccount.status == "pendiente").group_by(CampaignAccount.campaign_id)):
        out.setdefault(cid, {"clips": 0, "requests": 0, "accounts": 0})["accounts"] = n
    for cid, n in (db.session.query(CampMessage.campaign_id, db.func.count(db.distinct(CampMessage.user_id)))
                   .filter(CampMessage.from_staff.is_(False), CampMessage.read_by_staff.is_(False))
                   .group_by(CampMessage.campaign_id)):
        out.setdefault(cid, {"clips": 0, "requests": 0, "accounts": 0})["support"] = n
    return out


def review_queue_count():
    return ttl_cache("review_count", 15, lambda: len(review_campaign_ids())
                     + Submission.query.filter_by(appeal_status="pendiente").count())


def admin_counts():
    """Números del menú lateral del panel: lo que está esperando a que hagas algo."""
    return _per_request("admin_counts", _admin_counts)


def panel_counts():
    """Los dos números que usa el panel nuevo en todas sus páginas, en una sola pregunta. Lo de la campanita (clips, retiros…) solo se
    calcula donde hay campanita."""
    def load():
        n = lambda model, *cond: db.select(db.func.count()).select_from(model).where(*cond).scalar_subquery()  # noqa: E731
        unread, leads = db.session.execute(db.select(n(Message, Message.from_admin.is_(False), Message.read_by_admin.is_(False)),
                                                     n(CampaignLead, CampaignLead.status == "nueva"))).one()
        return {"unread": int(unread or 0), "leads": int(leads or 0)}
    return _per_request("panel_counts", load)


def _admin_counts():
    def n(model, *cond):                              # cada número, una subconsulta: todos juntos en UNA consulta
        return db.select(db.func.count()).select_from(model).where(*cond).scalar_subquery()
    req, accs, sup, pay, msg, leads = db.session.execute(db.select(
        n(CampaignMember, CampaignMember.status == "pendiente"),
        n(CampaignAccount, CampaignAccount.status == "pendiente"),
        db.select(db.func.count(db.distinct(CampMessage.user_id)))
        .where(CampMessage.from_staff.is_(False), CampMessage.read_by_staff.is_(False)).scalar_subquery(),
        n(Payout, Payout.status.in_(PAYOUT_OPEN)),
        n(Message, Message.from_admin.is_(False), Message.read_by_admin.is_(False)),
        n(CampaignLead, CampaignLead.status == "nueva"))).one()
    req, accs, sup = int(req or 0), int(accs or 0), int(sup or 0)
    clips = review_queue_count()
    return {
        "requests": req,
        "clips": clips,
        "accounts": accs,
        "payouts": int(pay or 0),
        "messages": int(msg or 0),
        "leads": int(leads or 0),
        "creators_alert": 0,
        "support": sup,
        "camps": req + clips + accs + sup,
        "tech": tech_alert_count(),
    }


def daily_series(rows, days=30):
    """[(fecha, valor)] → lista de (día, total) de los últimos `days` días, con ceros donde no hubo nada."""
    today = datetime.utcnow().date()
    totals = {today - timedelta(days=i): 0.0 for i in range(days)}
    for when, value in rows:
        d = when.date() if when else None
        if d in totals:
            totals[d] += value or 0
    return [(d, totals[d]) for d in sorted(totals)]


def views_at(subs, snaps, when):
    """Vistas que tenían los clips en un momento dado (la última lectura anterior; 0 si aún no existían)."""
    total = 0
    for s_ in subs:
        if s_.created_at > when:
            continue
        last = 0
        for t, v in snaps.get(s_.id, ()):
            if t <= when:
                last = v
            else:
                break
        total += last
    return total


def _views_as_of(when):
    """Vistas que sumaban los clips aprobados en un momento dado (la última lectura de cada clip hasta entonces)."""
    last = (db.session.query(ViewSnapshot.submission_id.label("sid"), db.func.max(ViewSnapshot.taken_at).label("mt"))
            .join(Submission, Submission.id == ViewSnapshot.submission_id)
            .filter(Submission.status == "aprobado", Submission.created_at <= when, ViewSnapshot.taken_at <= when)
            .group_by(ViewSnapshot.submission_id).subquery())
    per_clip = (db.session.query(ViewSnapshot.submission_id, db.func.max(ViewSnapshot.views).label("v"))
                .join(last, db.and_(ViewSnapshot.submission_id == last.c.sid, ViewSnapshot.taken_at == last.c.mt))
                .group_by(ViewSnapshot.submission_id).subquery())
    return int(db.session.query(db.func.coalesce(db.func.sum(per_clip.c.v), 0)).scalar() or 0)


def views_week():
    """Vistas conseguidas en los últimos 7 días y el cambio frente a los 7 anteriores."""
    c = int(db.session.query(db.func.coalesce(db.func.sum(Submission.views), 0))
            .filter(Submission.status == "aprobado").scalar() or 0)
    if not Submission.query.filter(Submission.status == "aprobado").first():
        return {"views": 0, "change": None}
    now = datetime.utcnow()
    a, b = _views_as_of(now - timedelta(days=14)), _views_as_of(now - timedelta(days=7))
    this, prev = max(0, c - b), max(0, b - a)
    return {"views": this, "change": round((this - prev) / prev * 100) if prev else None}


def admin_kpis(camps):
    open_payouts = Payout.query.filter(Payout.status.in_(PAYOUT_OPEN)).all()
    return {
        "budget_live": cents(sum(c.budget for c in camps if c.status == "activa")),
        "spent": cents(sum(c.spent or 0 for c in camps)),
        "paid": cents(db.session.query(db.func.coalesce(db.func.sum(Payout.amount), 0)).filter(Payout.status == "pagado").scalar()),
        "open_payouts": cents(sum(p.amount for p in open_payouts)),
        "open_payouts_n": len(open_payouts),
        "week": ttl_cache("views_week", 600, views_week),
        "views": db.session.query(db.func.coalesce(db.func.sum(Submission.views), 0)).filter(Submission.status == "aprobado").scalar() or 0,
        "live_camps": sum(1 for c in camps if c.status == "activa"),
    }


@app.route("/admin")
@admin_required
def admin_home():
    if panel_nuevo():
        return render_template("admin/ag_home.html", **agency_home_data(request.args.get("dias") or request.args.get("p", "30")))
    return admin_home_old()


def admin_home_old():
    camps = Campaign.query.filter(Campaign.status != DIST_STATUS).order_by(Campaign.created_at.desc()).all()
    cards = [(c, campaign_stats(c)) for c in camps]
    nc = admin_counts()
    alerts = []
    names = {c.id: c.song for c in camps}
    for cid_, pd in sorted(pending_by_campaign().items(), key=lambda kv: -(kv[1]["clips"] + kv[1]["requests"])):
        if pd["clips"]:
            alerts.append(("film", f"«{names.get(cid_, '')}»: {pd['clips']} {'clip' if pd['clips'] == 1 else 'clips'} por revisar",
                           url_for("admin_campaign_review", cid=cid_)))
        n = pd["requests"] + pd["accounts"]
        if n:
            alerts.append(("inbox", f"«{names.get(cid_, '')}»: {n} {'solicitud' if n == 1 else 'solicitudes'}",
                           url_for("admin_campaign_requests", cid=cid_)))
        if pd.get("support"):
            alerts.append(("chat", f"«{names.get(cid_, '')}»: {pd['support']} {'consulta' if pd['support'] == 1 else 'consultas'} en soporte",
                           url_for("admin_campaign_support", cid=cid_)))
    if nc["payouts"]:
        alerts.append(("cash", f"{nc['payouts']} {'retiro' if nc['payouts'] == 1 else 'retiros'} en curso", url_for("admin_payouts")))
    failed = Payout.query.filter(Payout.status == "rechazado", Payout.error != "",
                                 Payout.created_at >= datetime.utcnow() - timedelta(days=7)).count()
    if failed:
        alerts.append(("cash", f"{failed} {'pago' if failed == 1 else 'pagos'} que Whop no pudo enviar esta semana", url_for("admin_payouts")))
    for c, st in cards:
        if c.status == "activa" and st["left_pct"] <= 20:
            alerts.append(("flag", f"«{c.song}» está a punto de agotarse: queda el {st['left_pct']}%", url_for("admin_campaign", cid=c.id)))
    if nc["messages"]:
        alerts.append(("chat", f"{nc['messages']} {'mensaje' if nc['messages'] == 1 else 'mensajes'} sin leer", url_for("admin_inbox")))
    if not viewcounter.APIFY_TOKEN:
        alerts.append(("gear", "Falta APIFY_TOKEN: las vistas no se están contando", url_for("admin_settings")))
    live = [(c, st) for c, st in cards if c.status == "activa"]
    pend = pending_by_campaign()
    todo = [(c, pend[c.id]) for c, _st in cards if c.id in pend and any(pend[c.id].get(k) for k in ("clips", "requests", "accounts", "support"))]
    general = [al for al in alerts if not al[1].startswith("«") or "agotarse" in al[1]]
    return render_template("admin/overview.html", **overview_v2(camps, cards, live, todo, general, request.args.get("p", "30")))


ADMIN_METRICS = ("views", "sent", "approved", "spent", "paid", "users")


def views_daily(start, days):
    """Vistas que ganaron los clips aprobados cada día (diferencia entre la última lectura de un día y la del anterior)."""
    since = datetime.combine(start, datetime.min.time())
    base = dict(db.session.query(ViewSnapshot.submission_id, db.func.max(ViewSnapshot.views))
                .join(Submission, Submission.id == ViewSnapshot.submission_id)
                .filter(Submission.status == "aprobado", ViewSnapshot.taken_at < since)
                .group_by(ViewSnapshot.submission_id).all())
    level = {}                                   # clip → {día: vistas más altas leídas ese día}
    for sid, when, v in (ViewSnapshot.query.join(Submission, Submission.id == ViewSnapshot.submission_id)
                         .filter(Submission.status == "aprobado", ViewSnapshot.taken_at >= since)
                         .with_entities(ViewSnapshot.submission_id, ViewSnapshot.taken_at, ViewSnapshot.views)):
        i = (when.date() - start).days
        if 0 <= i < days:
            d = level.setdefault(sid, {})
            d[i] = max(d.get(i, 0), v or 0)
    out = [0.0] * days
    for sid, by_day in level.items():
        prev = base.get(sid) or 0
        for i in range(days):
            if i in by_day:
                cur = max(prev, by_day[i])       # las vistas no bajan: una lectura más baja no resta
                out[i] += cur - prev
                prev = cur
    return [float(v) for v in out]


def views_split(start, days, from_i=0):
    """Como views_daily, pero repartido: vistas por red y día, y vistas por campaña desde el día from_i (para el ranking)."""
    since = datetime.combine(start, datetime.min.time())
    base = dict(db.session.query(ViewSnapshot.submission_id, db.func.max(ViewSnapshot.views))
                .join(Submission, Submission.id == ViewSnapshot.submission_id)
                .filter(Submission.status == "aprobado", ViewSnapshot.taken_at < since)
                .group_by(ViewSnapshot.submission_id).all())
    level, meta = {}, {}
    for sid, when, v, pl, cid in (ViewSnapshot.query.join(Submission, Submission.id == ViewSnapshot.submission_id)
                                  .filter(Submission.status == "aprobado", ViewSnapshot.taken_at >= since)
                                  .with_entities(ViewSnapshot.submission_id, ViewSnapshot.taken_at, ViewSnapshot.views,
                                                 Submission.platform, Submission.campaign_id)):
        i = (when.date() - start).days
        if 0 <= i < days:
            d = level.setdefault(sid, {})
            d[i] = max(d.get(i, 0), v or 0)
            meta[sid] = (pl, cid)
    plat, camp = {}, {}
    for sid, by_day in level.items():
        pl, cid = meta[sid]
        row = plat.setdefault(pl, [0.0] * days)
        prev = base.get(sid) or 0
        for i in range(days):
            if i in by_day:
                cur = max(prev, by_day[i])
                row[i] += cur - prev
                if i >= from_i:
                    camp[cid] = camp.get(cid, 0) + cur - prev
                prev = cur
    return {"plat": plat, "camp": camp}


OVERVIEW_PERIODS = {"7": "Últimos 7 días", "30": "Últimos 30 días", "todo": "Desde siempre"}


def overview_periods(p):
    """Periodo del Resumen: días que se miran y tramos de la gráfica de clips (por días, semanas o meses)."""
    today = datetime.utcnow().date()
    if p == "7":
        days, buckets = 7, [(today - timedelta(days=i), today - timedelta(days=i - 1)) for i in range(6, -1, -1)]
        return days, buckets, "day"
    if p == "todo":
        first = db.session.query(db.func.min(Submission.created_at)).scalar() or datetime.utcnow()
        days = max(30, min(730, (today - first.date()).days + 1))
        months, y, m = [], today.year, today.month
        for _ in range(min(12, days // 28 + 1)):
            a0 = datetime(y, m, 1).date()
            a1 = datetime(y + (m == 12), m % 12 + 1, 1).date()
            months.append((a0, a1))
            y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        return days, months[::-1], "month"
    return 30, [(today - timedelta(days=7 * w + 6), today - timedelta(days=7 * w - 1)) for w in range(5, -1, -1)], "week"


def overview_v2(camps, cards, live, todo, general, p="30"):
    """Datos del Resumen: cuatro cifras con su minigráfica y su cambio frente al periodo anterior, clips por tramo,
    actividad reciente, campañas activas y equipo. Periodo: 7 días, 30 días o desde siempre."""
    p = p if p in OVERVIEW_PERIODS else "30"
    days, buckets, unit = overview_periods(p)
    allt = p == "todo"
    an = admin_analytics(days if allt else days * 2)
    cards_k = []
    for key, label, ico, money_ in (("views", "Vistas", "eye", False), ("spent", "Dinero repartido", "cash", True),
                                    ("sent", "Clips enviados", "film", False), ("users", "Clippers nuevos", "users", False)):
        d = an["series"]["daily"][key]
        cur = d if allt else d[days:]
        now_, prev = sum(cur), (0 if allt else sum(d[:days]))
        if len(cur) > 60:                                   # minigráfica: como mucho 60 puntos
            k_ = -(-len(cur) // 60); cur = [sum(cur[i:i + k_]) for i in range(0, len(cur), k_)]
        cards_k.append({"key": key, "label": label, "icon": ico, "money": money_, "value": now_, "spark": cur if len(cur) > 1 else [0] + cur,
                        "change": round((now_ - prev) / prev * 100, 1) if prev and max(now_, prev) >= 10 else None})   # con menos de 10, el % engaña
    MES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
    weeks = []
    for a0, a1 in buckets:
        q = Submission.query.filter(Submission.created_at >= datetime.combine(a0, datetime.min.time()),
                                    Submission.created_at < datetime.combine(a1, datetime.min.time()))
        label = MES[a0.month - 1] if unit == "month" else f"{a0.day}/{a0.month:02d}"
        weeks.append({"label": label, "sent": q.count(), "ok": q.filter(Submission.status == "aprobado").count(),
                      "ko": q.filter(Submission.status == "rechazado").count()})
    # gráficas del Resumen (Mustapha quiere probarlas todas): vistas y dinero, coste por 1.000, por red, campañas y clippers activos
    dates = [datetime.fromisoformat(x).date() for x in an["series"]["labels"]]
    dv, ds = an["series"]["daily"]["views"], an["series"]["daily"]["spent"]
    span = len(dates)
    split = ttl_cache(f"views_split_{p}_{dates[0]}", 900, lambda: views_split(dates[0], span, 0 if allt else span - days))
    def bsum(arr, a0, a1):
        return sum(v for d_, v in zip(dates, arr) if a0 <= d_ < a1)
    ch_vm, ch_cpm, ch_net, ch_act = [], [], [], []
    for (a0, a1), w in zip(buckets, weeks):
        v_, m_ = bsum(dv, a0, a1), bsum(ds, a0, a1)
        ch_vm.append({"label": w["label"], "views": v_, "money": m_})
        ch_cpm.append({"label": w["label"], "v": round(m_ / v_ * 1000, 2) if v_ >= 1000 else None})
        ch_net.append({"label": w["label"], **{k: bsum(split["plat"].get(k, []), a0, a1) for k in PLATFORMS}})
        ch_act.append({"label": w["label"], "n": db.session.query(db.func.count(db.distinct(Submission.user_id))).filter(
            Submission.created_at >= datetime.combine(a0, datetime.min.time()),
            Submission.created_at < datetime.combine(a1, datetime.min.time())).scalar() or 0})
    rates = [c.rate for c, _st in live if c.rate]
    names = {c.id: c.song for c in Campaign.query.filter(Campaign.id.in_(list(split["camp"]) or [0])).all()}
    top = sorted(((names.get(cid, "?"), v_) for cid, v_ in split["camp"].items() if v_ > 0), key=lambda x: -x[1])[:5]
    charts = {"vm": ch_vm, "cpm": ch_cpm, "cpm_ref": round(sum(rates) / len(rates) / 1000, 2) if rates else None,
              "net": ch_net, "nets": [k for k in PLATFORMS if any(r[k] for r in ch_net)], "top": top, "act": ch_act}
    ev = []
    for s_ in Submission.query.filter(Submission.status == "aprobado", Submission.reviewed_at.isnot(None)).order_by(Submission.reviewed_at.desc()).limit(4):
        ev.append((s_.reviewed_at, "ok", "green", f"Clip aprobado · {s_.views:,} vistas".replace(",", ".")))
    for u in User.query.filter(User.is_admin.is_(False)).order_by(User.created_at.desc()).limit(3):
        ev.append((u.created_at, "users", "violet", f"Nuevo clipper: {u.name}"))
    for p_ in Payout.query.filter(Payout.status == "pagado").order_by(Payout.paid_at.desc()).limit(2):
        ev.append((p_.paid_at, "cash", "green", f"Retiro pagado: {cents(p_.amount):.2f} $".replace(".", ",")))
    for c in Campaign.query.order_by(Campaign.created_at.desc()).limit(2):
        ev.append((c.created_at, "flag", "amber", f"Campaña creada: «{c.song}»"))
    ev = sorted([e for e in ev if e[0]], key=lambda e: e[0], reverse=True)[:5]
    mods = []
    for m in CampaignMod.query.all():
        u = db.session.get(User, m.user_id)
        if u and all(x["u"].id != u.id for x in mods):
            mods.append({"u": u, "camps": CampaignMod.query.filter_by(user_id=u.id).count()})
    for u in User.query.filter_by(is_admin=True).all():
        if all(x["u"].id != u.id for x in mods):
            mods.append({"u": u, "camps": None})
    n_rev = sum(pd.get("clips", 0) for _c, pd in todo)
    n_req = sum(pd.get("requests", 0) + pd.get("accounts", 0) for _c, pd in todo)
    return dict(kc=cards_k, weeks=weeks, ev=ev, live=live, mods=mods[:4], n_rev=n_rev, n_req=n_req, general=general,
                period=p, periods=OVERVIEW_PERIODS, unit=unit, charts=charts)


def admin_analytics(days=30):
    """Las cifras del Resumen, guardadas 2 minutos: con decenas de miles de clips recalcularlas en cada visita costaba
    casi medio segundo. Se devuelve una copia para que nadie cambie lo guardado."""
    import copy
    return copy.deepcopy(ttl_cache(f"admin_analytics_{days}", 120, lambda: _admin_analytics(days)))


def _admin_analytics(days=30):
    """Gráfica del resumen: envíos, aprobados, dinero repartido, pagado y clippers nuevos, día a día (consultas ligeras)."""
    today = datetime.utcnow().date()
    start = today - timedelta(days=days - 1)
    since = datetime.combine(start, datetime.min.time())
    dates = [start + timedelta(days=i) for i in range(days)]
    idx = {d: i for i, d in enumerate(dates)}
    daily = {m: [0.0] * days for m in ADMIN_METRICS}

    def add(metric, when, v=1):
        i = idx.get(when.date()) if when else None
        if i is not None:
            daily[metric][i] += float(v or 0)
    for (when,) in Submission.query.filter(Submission.created_at >= since).with_entities(Submission.created_at):
        add("sent", when)
    for when, earned in (Submission.query.filter(Submission.status == "aprobado", Submission.reviewed_at >= since)
                         .with_entities(Submission.reviewed_at, Submission.earned)):
        add("approved", when)
        add("spent", when, earned)
    for when, amount in (Payout.query.filter(Payout.status == "pagado", Payout.paid_at >= since)
                         .with_entities(Payout.paid_at, Payout.amount)):
        add("paid", when, amount)
    for (when,) in User.query.filter(User.created_at >= since, User.is_admin.is_(False)).with_entities(User.created_at):
        add("users", when)
    daily["views"] = list(ttl_cache(f"views_daily_{days}", 900, lambda: views_daily(start, days)))
    cum = {}
    for m in ADMIN_METRICS:
        run, out = 0.0, []
        for v in daily[m]:
            run += v
            out.append(round(run, 2))
        cum[m] = out
        daily[m] = [round(v, 2) for v in daily[m]]
    totals = {m: cum[m][-1] if cum[m] else 0 for m in ADMIN_METRICS}
    return {"totals": totals, "series": {"labels": [d.isoformat() for d in dates], "cumulative": cum, "daily": daily}}


@app.route("/admin/campanas")
@admin_required
def admin_campaigns():
    camps = Campaign.query.filter(Campaign.status != DIST_STATUS).order_by(Campaign.created_at.desc()).all()
    filt = request.args.get("estado", "")
    filt = filt if filt in ("activa", "pausada", "finalizada") else ""   # se filtra en la página: llegan todas
    return render_template("admin/campaigns.html", cards=[(c, campaign_stats(c)) for c in camps], filt=filt,
                           pend=pending_by_campaign())


@app.route("/admin/solicitudes-clippers")
@admin_required
def admin_requests():
    return requests_page()


def requests_page(cid=None):
    estado = request.args.get("estado", "pendiente")
    estado = estado if estado in ("pendiente", "aceptada", "rechazada") else "pendiente"
    q = (CampaignMember.query.filter_by(status=estado)
         .options(joinedload(CampaignMember.user), joinedload(CampaignMember.campaign)))
    camp, accounts = None, []
    if cid:
        camp = db.session.get(Campaign, cid) or abort(404)
        q = q.filter(CampaignMember.campaign_id == cid)
        accounts = (CampaignAccount.query.filter_by(campaign_id=cid, status="pendiente")
                    .options(joinedload(CampaignAccount.user)).order_by(CampaignAccount.created_at).all())
    joins = q.order_by(CampaignMember.created_at.desc() if estado != "pendiente" else CampaignMember.created_at).limit(300).all()
    invites = (Invite.query.filter_by(campaign_id=cid).options(joinedload(Invite.user))
               .order_by(Invite.used_at.isnot(None), Invite.created_at.desc()).limit(100).all() if cid else [])
    return render_template("admin/requests.html", joins=joins, estado=estado, camp=camp, accounts=accounts,
                           pend=pending_by_campaign().get(cid, {}) if cid else {}, sec="solicitudes", invites=invites)


@app.route("/admin/campana/<int:cid>/solicitudes")
@staff_required(lambda kw: kw.get("cid"))
def admin_campaign_requests(cid):
    return requests_page(cid)


@app.route("/admin/campana/<int:cid>/revisar")
@staff_required(lambda kw: kw.get("cid"))
def admin_campaign_review(cid):
    db.session.get(Campaign, cid) or abort(404)
    return clips_page(cid)


@app.route("/admin/campana/<int:cid>/clippers")
@staff_required(lambda kw: kw.get("cid"))
def admin_campaign_clippers(cid):
    """Los clippers aceptados en la campaña con lo que llevan en ella."""
    camp = db.session.get(Campaign, cid) or abort(404)
    members = (CampaignMember.query.filter_by(campaign_id=cid, status="aceptada")
               .options(joinedload(CampaignMember.user)).all())
    ok = Submission.status == "aprobado"                        # todo en dos consultas, haya 10 clippers o 500
    stats = {uid: {"clips": int(n), "approved": int(ap or 0), "views": int(v or 0), "earned": cents(float(e or 0)), "last": last}
             for uid, n, ap, v, e, last in db.session.query(
                 Submission.user_id, db.func.count(Submission.id), db.func.sum(db.case((ok, 1), else_=0)),
                 db.func.sum(db.case((ok, Submission.views), else_=0)), db.func.sum(db.case((ok, Submission.earned), else_=0)),
                 db.func.max(Submission.created_at)).filter(Submission.campaign_id == cid).group_by(Submission.user_id)}
    accs = {}
    for a_ in CampaignAccount.query.filter_by(campaign_id=cid).order_by(CampaignAccount.created_at).all():
        accs.setdefault(a_.user_id, []).append(a_)
    rows = sorted(((m, stats.get(m.user_id, {"clips": 0, "approved": 0, "views": 0, "earned": 0.0, "last": None}),
                    accs.get(m.user_id, [])) for m in members), key=lambda r: -r[1]["views"])
    q = (request.args.get("q") or "").strip().lower().lstrip("@")
    if q:                                              # la búsqueda mira a todos, no solo a los que se ven
        rows = [r for r in rows if q in (r[0].user.name or "").lower() or q in (r[0].user.email or "").lower()
                or any(q in (a_.handle or "").lower() for a_ in r[2])]
    total = len(rows)
    page = max(request.args.get("p", 1, type=int), 1)
    rows = rows[: page * LIST_PAGE * 2]                # por tandas de 100: con mil clippers la página pesaba más de 1 MB
    mods = CampaignMod.query.filter_by(campaign_id=cid).options(joinedload(CampaignMod.user)).all()
    return render_template("admin/camp_clippers.html", camp=camp, rows=rows, pend=pending_by_campaign().get(cid, {}),
                           sec="clippers", mods=mods, mod_ids={m_.user_id for m_ in mods}, total=total, page=page,
                           more=total > len(rows), q=request.args.get("q", ""))


def mod_pick_user(uid, text):
    """Usuario elegido para hacerlo mod: por la lista (id), o escribiendo su nombre exacto o su correo."""
    if uid:
        u = db.session.get(User, uid)
        if u:
            return u
    t = (text or "").strip()
    if not t:
        return None
    if "@" in t and "." in t.split("@")[-1]:
        return User.query.filter(db.func.lower(User.email) == t.lower()).first()
    rows = User.query.filter(db.func.lower(User.name) == t.lower()).limit(2).all()
    return rows[0] if len(rows) == 1 else None


@app.route("/admin/mods", methods=["GET", "POST"])
@admin_required
def admin_mods():
    """Todos los mods en un sitio: en qué campañas están, qué pueden hacer y cuánto trabajan."""
    if request.method == "POST":
        act = request.form.get("act", "")
        chosen = set(request.form.getlist("perms"))
        perms = [p_ for p_ in MOD_PERMS if p_ in chosen]
        perm_str = ",".join(perms)
        boss = current_user.is_admin                  # las funciones generales solo las da un admin (un mod no se las da a sí mismo)
        general = [k for k in STAFF_PERMS if k in set(request.form.getlist("staff"))] if boss else []
        if act == "anadir":
            u = mod_pick_user(request.form.get("uid", type=int), request.form.get("user") or request.form.get("email") or "")
            cids = [int(x) for x in request.form.getlist("campaigns") if x.isdigit()]
            if not u:
                flash("No encontramos a ese usuario. Elígelo de la lista mientras escribes su nombre.", "error")
            elif u.is_admin:
                flash(f"{u.name} ya es del equipo: puede hacerlo todo.", "info")
            elif u.is_banned:
                flash("No puedes hacer mod a un usuario bloqueado.", "error")
            elif u.id == current_user.id:
                flash("No puedes cambiar tus propios permisos.", "error")
            elif not cids and not general:
                flash("Elige al menos una campaña o una función general.", "error")
            elif cids and not perms:
                flash("Marca al menos un permiso de campaña.", "error")
            else:
                n = 0
                if general:
                    set_staff_perms(u, general)
                for camp in Campaign.query.filter(Campaign.id.in_(cids)).all():
                    row = CampaignMod.query.filter_by(campaign_id=camp.id, user_id=u.id).first()
                    if row:
                        row.perms = perm_str
                        continue
                    db.session.add(CampaignMod(campaign_id=camp.id, user_id=u.id, perms=perm_str))
                    notify_user(u.id, "mod", f"Ahora eres mod de {camp.song}",
                                "Te han dado permisos de moderador en esta campaña. Entra desde la campaña o desde tu menú.",
                                f"/campana/{camp.id}", camp_id=camp.id)
                    n += 1
                audit("mod_añadido", f"{u.email} · {len(cids)} campañas · {perm_str or 'todos'}"
                      + (f" · generales: {','.join(general)}" if general else ""))
                flash(f"{u.name} es mod" + (f" en {n} {'campaña nueva' if n == 1 else 'campañas nuevas'}" if cids else "")
                      + (" con funciones generales" if general else "") + ".", "ok")
        elif act == "general":
            if not boss:
                abort(403)
            u = db.session.get(User, request.form.get("uid", type=int) or 0) or abort(404)
            if u.is_admin or u.id == current_user.id:
                abort(400)
            set_staff_perms(u, general)
            audit("mod_generales", f"{u.email} · {','.join(general) or 'ninguna'}")
            flash(f"Funciones generales de {u.name} guardadas." if general else f"{u.name} ya no tiene funciones generales.", "ok")
        elif act == "permisos":
            row = db.session.get(CampaignMod, request.form.get("mid", type=int) or 0) or abort(404)
            if row.user_id == current_user.id:          # un mod con «Mods de campaña» no se sube los permisos a sí mismo
                abort(403)
            if not perms:
                flash("Marca al menos un permiso (o quita al mod de esa campaña).", "error")
            else:
                row.perms = perm_str
                audit("mod_permisos", f"{row.user.email} · «{row.campaign.song}» · {perm_str or 'todos'}")
                flash(f"Permisos de {row.user.name} en «{row.campaign.song}» guardados.", "ok")
        elif act == "quitar":
            row = db.session.get(CampaignMod, request.form.get("mid", type=int) or 0) or abort(404)
            if row.user_id == current_user.id:
                abort(403)
            audit("mod_quitado", f"{row.user.email} · «{row.campaign.song}»")
            flash(f"{row.user.name} ya no es mod de «{row.campaign.song}».", "ok")
            db.session.delete(row)
        elif act == "quitar_todo":
            uid = request.form.get("uid", type=int) or 0
            if uid == current_user.id:
                abort(403)
            rows = CampaignMod.query.filter_by(user_id=uid).all()
            for row in rows:
                db.session.delete(row)
            u = db.session.get(User, uid)
            if u and boss:
                u.staff_perms = ""
            audit("mod_quitado", f"{u.email if u else uid} · todas las campañas")
            flash("Ya no es mod de nada." if boss else "Ya no es mod de ninguna campaña.", "ok")
        else:
            abort(400)
        db.session.commit()
        return redirect(url_for("admin_mods"))
    rows = CampaignMod.query.options(joinedload(CampaignMod.user), joinedload(CampaignMod.campaign)).all()
    week = datetime.utcnow() - timedelta(days=7)
    mods = {}
    for r in rows:
        if not r.user or not r.campaign:
            continue
        mods.setdefault(r.user_id, {"user": r.user, "rows": []})["rows"].append(r)
    for u in User.query.filter(User.staff_perms.isnot(None), User.staff_perms != "", User.is_admin.is_(False)).all():
        mods.setdefault(u.id, {"user": u, "rows": []})                  # mods solo con funciones generales
    for uid, m in mods.items():
        m["general"] = staff_keys(m["user"])
        acts = dict(db.session.query(AuditLog.action, db.func.count(AuditLog.id))
                    .filter(AuditLog.admin_id == uid, AuditLog.created_at >= week).group_by(AuditLog.action).all())
        m["activity"] = {
            "clips": acts.get("clip_aprobado", 0) + acts.get("clip_rechazado", 0),
            "requests": acts.get("clipper_aceptado", 0) + acts.get("clipper_rechazado", 0),
            "support": CampMessage.query.filter(CampMessage.sender_id == uid, CampMessage.from_staff.is_(True),
                                                CampMessage.created_at >= week).count(),
            "posts": Post.query.filter(Post.author_id == uid, Post.created_at >= week).count(),
        }
        m["recent"] = AuditLog.query.filter_by(admin_id=uid).order_by(AuditLog.created_at.desc()).limit(6).all()
        m["last"] = m["recent"][0].created_at if m["recent"] else None
        m["total"] = sum(m["activity"].values())
    camps = Campaign.query.filter(Campaign.status.notin_(("finalizada", DIST_STATUS))).order_by(Campaign.created_at.desc()).all()
    pick = User.query.filter(User.is_admin.is_(False), User.is_banned.is_(False)).with_entities(User.id, User.name).order_by(User.name).all()
    seen = {}
    for _id, nm in pick:
        seen[(nm or "").lower()] = seen.get((nm or "").lower(), 0) + 1
    pick = [(i, n if seen[(n or "").lower()] == 1 else f"{n} #{i}") for i, n in pick if n]
    return render_template("admin/mods.html", pick=pick, mods=sorted(mods.values(), key=lambda m: m["user"].name.lower()),
                           camps=camps, perms=MOD_PERMS, defaults=MOD_DEFAULT, risky=MOD_RISKY, staff_perms=STAFF_PERMS,
                           boss=current_user.is_admin)


def set_staff_perms(user, keys):
    """Guarda las funciones generales de un mod y, si es la primera vez, le avisa de que ya tiene panel."""
    keys = [k for k in STAFF_PERMS if k in set(keys)]
    had = bool(staff_keys(user))
    user.staff_perms = ",".join(keys)
    if keys and not had:
        names = ", ".join(STAFF_PERMS[k][0] for k in keys)
        notify_user(user.id, "mod", "Ahora tienes acceso al panel del equipo",
                    f"Puedes entrar desde tu menú → «Panel del equipo». Tienes: {names}.", staff_home_url(user))


DIST_PLATFORMS = ("tiktok", "instagram", "youtube", "facebook")
DIST_BACKFILL = (0, 3, 5, 7, 14, 30)       # «Vídeos de antes» de un plan: días antes de añadir cada cuenta que también cuentan


def parse_dist_accounts(text_):
    """«tiktok @cuenta» o un enlace de perfil por línea → [(red, cuenta)]."""
    out = []
    for line in (text_ or "").splitlines():
        line = line.strip()
        if not line:
            continue
        low = line.lower()
        plat = next((p for p in DIST_PLATFORMS if p in low or (p == "youtube" and "youtu" in low)
                     or (p == "facebook" and ("fb.com" in low or "fb.watch" in low))), None)
        m = re.search(r"profile\.php\?id=(\d+)", line)          # página de Facebook sin nombre: facebook.com/profile.php?id=…
        handle = m.group(1) if m else (line.split("?")[0].rstrip("/").split("/")[-1] if "/" in line else line.split()[-1])
        handle = viewcounter.clean_handle(handle)
        if plat and handle and handle not in DIST_PLATFORMS and (plat, handle) not in out:
            out.append((plat, handle))
    return out[:40]


def dist_visible(q):
    """Planes de distribución que puede ver quien mira: los normales y los suyos «solo para mí» (19 dic, Mustapha)."""
    uid = current_user.id if getattr(current_user, "is_authenticated", False) else 0
    return q.filter(db.or_(Campaign.private_to.is_(None), Campaign.private_to == uid))


def drop_social(camp_ids):
    """Al borrar un cliente, fuera también su agente, lo hablado con él, la gente a la que contestó y sus publicaciones."""
    posts = [p.id for p in SocialPost.query.filter(SocialPost.campaign_id.in_(camp_ids or [0]))]
    SocialTarget.query.filter(SocialTarget.post_id.in_(posts or [0])).delete(synchronize_session=False)
    SocialPost.query.filter(SocialPost.id.in_(posts or [0])).delete(synchronize_session=False)      # sus archivos los borra clean_files
    for m in (SocialText, SocialNote, SocialShare, ConnectLink, WebVisit, ClaudeCode, ClaudeLink):
        m.query.filter(m.campaign_id.in_(camp_ids or [0])).delete(synchronize_session=False)
    AutoEvent.query.filter(AutoEvent.campaign_id.in_(camp_ids or [0])).delete(synchronize_session=False)
    SocialTalk.query.filter(SocialTalk.campaign_id.in_(camp_ids or [0])).delete(synchronize_session=False)
    social_faces.forget()
    mine = AutoAgent.query.filter(AutoAgent.campaign_id.in_(camp_ids or [0]))
    AgentMsg.query.filter(AgentMsg.agent_id.in_([a.id for a in mine] or [0])).delete(synchronize_session=False)
    mine.delete(synchronize_session=False)


def dist_plans_q():
    return dist_visible(Campaign.query.filter_by(status=DIST_STATUS))


DIST_IMPORT_DAYS = 30      # al conectar una cuenta de un plan con API se traen sus vídeos de estos días (los de la gráfica)


def purge_dist_orphans():
    """Vídeos de planes de distribución cuya cuenta ya no está en el plan (quitadas antes del 19 dic, cuando quitar una
    cuenta dejaba sus vídeos). Mustapha: «limpia todos los restos». Devuelve cuántos vídeos se borran."""
    gone = []
    for camp in Campaign.query.filter_by(status=DIST_STATUS).all():
        keep = {(a.platform, viewcounter.clean_handle(a.handle)) for a in CampaignAccount.query.filter_by(campaign_id=camp.id)}
        for sid, plat, author in db.session.query(Submission.id, Submission.platform, Submission.author).filter_by(campaign_id=camp.id):
            if (plat, viewcounter.clean_handle(author or "")) not in keep:
                gone.append(sid)
    for k in range(0, len(gone), 500):
        part = gone[k:k + 500]
        ViewSnapshot.query.filter(ViewSnapshot.submission_id.in_(part)).delete(synchronize_session=False)
        AudienceStat.query.filter(AudienceStat.submission_id.in_(part)).delete(synchronize_session=False)
        Submission.query.filter(Submission.id.in_(part)).delete(synchronize_session=False)
    if gone:
        audit("distribucion_restos_borrados", f"{len(gone)} vídeos de cuentas ya quitadas")
    db.session.commit()
    return len(gone)


def dist_api_import(camp_id, platform, handle, tok_id, days=DIST_IMPORT_DAYS):
    """Cuenta de un plan recién conectada con API: todos sus vídeos de los últimos «days» días con sus cifras, y su audiencia.
    Va en segundo plano (puede tardar: Instagram pide las vistas vídeo a vídeo). Gratis: no usa Apify."""
    with app.app_context():
        now = datetime.utcnow()
        acc = CampaignAccount.query.filter_by(campaign_id=camp_id, platform=platform, handle=handle).first()
        tok = db.session.get(ApiToken, tok_id)
        if not acc or not tok or tok.status != "ok":
            return 0
        n = 0
        try:
            if not acc.display_name:
                try:
                    nm = (official.profile(platform, api_access(tok)).get("name") or "")[:200]
                    if nm and nm != handle:
                        acc.display_name = nm
                except official.ApiError:
                    pass
            items = official.videos(platform, api_access(tok), handle, since=now - timedelta(days=days))
            n = _ingest(platform, [acc], items, now, update_existing=True, since_floor=now - timedelta(days=days))
            acc.last_scan_at, tok.last_read_at, tok.error = now, now, ""
            db.session.commit()
            tok.audience_at = None
            save_audience(tok, now)
            audit("cuenta_importada", f"{official.LABELS[platform]} @{handle} · {n} vídeos de {days} días")
            db.session.commit()
        except official.ApiError as e:
            api_failed(tok, e)
            db.session.commit()
            note_error(f"No se pudieron traer los vídeos de @{handle}", detail=str(e)[:600], kind="tarea")
        except Exception as e:  # noqa: BLE001
            log.exception("Fallo trayendo los vídeos de @%s", handle)
            db.session.rollback()
            note_error(f"No se pudieron traer los vídeos de @{handle}", detail=str(e)[:600], kind="tarea")
        finally:
            db.session.remove()
        return n


def dist_api_backfill_all():
    """Una vez (20 dic, Mustapha: «arregla lo de los últimos 30 días de las cuentas ya conectadas»): cada cuenta de un plan
    conectada con API trae sus vídeos de los últimos 30 días, también los que ya estaban en otro plan."""
    with app.app_context():
        todo = []
        for a in CampaignAccount.query.join(Campaign).filter(Campaign.status == DIST_STATUS).all():
            tok = api_token_for(a.platform, a.handle)
            if tok:
                todo.append((a.campaign_id, a.platform, a.handle, tok.id))
        db.session.remove()
    n = 0
    for args in todo:
        n += dist_api_import(*args) or 0
    log.info("Cuentas con API de los planes: %s cuentas, %s vídeos traídos de los últimos 30 días", len(todo), n)
    return n


def dist_import_start(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True, name="importar-cuenta").start()


def dist_add_accounts(camp, pairs, uid=None):
    n = 0
    for p, h in pairs:
        if p not in camp.platform_list:                # planes creados antes de que hubiera Facebook
            camp.platforms = ",".join(camp.platform_list + [p])
        if CampaignAccount.query.filter_by(campaign_id=camp.id, platform=p, handle=h).first():
            continue
        acc = CampaignAccount(user_id=uid or current_user.id, campaign_id=camp.id, platform=p, handle=h, status="aceptada",
                              bio_verified=True, bio_status="Cuenta del cliente", decided_at=datetime.utcnow())
        db.session.add(acc)
        g.setdefault("dist_new", []).append(acc)     # al acabar la página se leen ya sus vídeos de 30 días (dist_scan_after)
        n += 1
    return n


DIST_NEW_PER = 30      # como mucho estos vídeos por cuenta nueva leída con Apify (cada uno se paga: unos 0,07 $ por cuenta)
DIST_SCAN_NEW = os.environ.get("DIST_SCAN_NEW", "0") == "1"   # cuentas normales al momento: apagado hasta que Mustapha lo pida (gasta Apify)
DIST_NEW_DAYS = 30     # 20 dic, Mustapha: una cuenta nueva de un plan trae al momento sus vídeos de los últimos 30 días


@app.after_request
def dist_scan_after(resp):
    """Cuentas añadidas a un plan en esta página: en segundo plano se leen ya sus vídeos de los últimos 30 días,
    sin esperar a la lectura de la noche (las conectadas con API ya lo hacen con dist_api_import)."""
    new = g.pop("dist_new", None)
    if new and resp.status_code < 400 and DIST_SCAN_NEW:
        try:
            ids = [a.id for a in new if a.id]
        except Exception:  # noqa: BLE001
            ids = []
        if ids:
            dist_import_start(dist_scan_accounts, ids)
    return resp


def dist_scan_accounts(ids, days=DIST_NEW_DAYS):
    with app.app_context():
        try:
            added, errors = discover_clips(acc_ids=ids, floor_days=days)
            log.info("Cuentas nuevas de planes leídas: %s vídeos", added)
            for e in errors:
                note_error("Fallo leyendo una cuenta nueva de un plan", detail=str(e)[:600], kind="tarea")
        except Exception as e:  # noqa: BLE001
            db.session.rollback()
            log.exception("Fallo leyendo cuentas nuevas de planes")
            note_error("Fallo leyendo cuentas nuevas de un plan", detail=str(e)[:600], kind="tarea")
        finally:
            db.session.remove()


def dist_summary(camp, days=30, subs=None, accs=None):
    """Lo de un cliente en números. subs y accs: sus vídeos (plan_subs) y sus cuentas (plan_accs), si ya están leídos."""
    since = datetime.utcnow() - timedelta(days=days)
    subs = subs if subs is not None else (db.session.query(Submission.platform, Submission.author, Submission.views, Submission.posted_at, Submission.created_at)
            .filter(Submission.campaign_id == camp.id).all())         # solo lo que se suma: con miles de vídeos se nota
    new = lambda s: (s.posted_at or s.created_at) >= since  # noqa: E731
    recent = [s for s in subs if new(s)]
    accs = accs if accs is not None else plan_accs(camp.id)
    per = {}
    for s in subs:
        r = per.setdefault((s.platform, (s.author or "").lower()), {"views": 0, "clips": 0, "recent": 0, "best": 0})
        r["views"] += s.views or 0
        r["clips"] += 1
        r["best"] = max(r["best"], s.views or 0)
        if new(s):
            r["recent"] += 1
    rows = [{"a": a_, **per.get((a_.platform, a_.handle.lower()), {"views": 0, "clips": 0, "recent": 0, "best": 0}),
             # Facebook solo se lee con la página conectada por la API oficial (no hay lectura con Apify ni yt-dlp)
             "fb_off": a_.platform == "facebook" and api_mode() == "solo"
                       and not api_token_for("facebook", a_.handle)}
            for a_ in accs]
    best = {}                                          # la mejor cuenta de cada red (2 dic: el plan enseña solo esas y «Ver todas»)
    for r in rows:
        k = r["a"].platform
        if k not in best or (r["views"], r["clips"]) > (best[k]["views"], best[k]["clips"]):
            best[k] = r
    top = sorted(best.values(), key=lambda r: -r["views"])
    return {"accounts": rows, "top": top, "views": sum(s.views or 0 for s in subs), "clips": len(subs),
            "recent_views": sum(s.views or 0 for s in recent), "recent_clips": len(recent),
            "posting": sum(1 for r in rows if r["recent"]), "n_accounts": len(accs)}


DIST_DEMO_OTHERS = [("MX", 30), ("AR", 18), ("CO", 17), ("CL", 10), ("US", 10), ("PE", 8), ("VE", 7)]
DIST_DEMO_AGES = {"18-24": 9.0, "25-34": 31.0, "35-44": 32.0, "45-54": 19.0, "55-64": 7.0, "65-": 2.0}
DIST_DEMO_GENDER = {"male": 57.0, "female": 43.0}


def dist_demo_audience(camp, main_pct=89.0, main="ES"):
    """Audiencia de demostración de un plan o una campaña (2 dic, pedido de Fixcal Asesores: 89 % España; se pone desde
    Panel técnico → Datos → «Por campaña»): una fila inventada por cuenta,
    marcada como demo, así sale con la etiqueta «Datos de demostración». Si luego llega la de verdad (API), la sustituye."""
    main_pct = max(1.0, min(99.0, float(main_pct)))
    rest = 100 - main_pct
    country = {main: round(main_pct, 1)}
    for k, w in DIST_DEMO_OTHERS:
        if k != main:
            country[k] = round(rest * w / 100, 1)
    data = json.dumps({"country": country, "age": DIST_DEMO_AGES, "gender": DIST_DEMO_GENDER})
    accs = CampaignAccount.query.filter_by(campaign_id=camp.id).all()
    for a in accs:
        AudienceStat.query.filter_by(platform=a.platform, handle=a.handle, submission_id=None, demo=True).delete()
        if not AudienceStat.query.filter_by(platform=a.platform, handle=a.handle, submission_id=None).first():   # la real, si hay, manda
            db.session.add(AudienceStat(platform=a.platform, handle=a.handle, data=data, demo=True))
    return len(accs)


def purge_demo_audience():
    """21 dic, Mustapha: «quita los datos de demostración por defecto»: borra toda la audiencia inventada."""
    n = AudienceStat.query.filter(AudienceStat.demo.is_(True)).delete(synchronize_session=False)
    db.session.commit()
    return n


def dist_demo_audience_off(camp):
    for a in CampaignAccount.query.filter_by(campaign_id=camp.id).all():
        AudienceStat.query.filter_by(platform=a.platform, handle=a.handle, submission_id=None, demo=True).delete()


def camp_demo_audience_on(camp):
    """¿Tiene puesta la audiencia de demostración (alguna de sus cuentas)?"""
    pairs = {(a.platform, a.handle) for a in CampaignAccount.query.filter_by(campaign_id=camp.id).all()}
    if not pairs:
        return False
    rows = AudienceStat.query.filter(AudienceStat.submission_id.is_(None), AudienceStat.demo.is_(True),
                                     AudienceStat.handle.in_([h for _p, h in pairs])).all()
    return any((r.platform, r.handle) in pairs for r in rows)


def tech_campaign_rows():
    """Panel técnico → Datos → «Por campaña»: campañas activas, pausadas y planes de distribución."""
    camps = (Campaign.query.filter(Campaign.status.in_(("activa", "pausada", DIST_STATUS)))
             .order_by(Campaign.status != DIST_STATUS, Campaign.created_at.desc()).limit(60).all())
    return [{"c": c, "dist": c.status == DIST_STATUS, "demo": camp_demo_audience_on(c)} for c in camps]


@app.route("/admin/campana/<int:cid>/tecnico", methods=["POST"])
@admin_required
def admin_camp_tech(cid):
    """Ajustes que solo toca el técnico por campaña: «Vídeos que cuentan» y audiencia de demostración."""
    if not is_tech():
        abort(403)
    camp = db.session.get(Campaign, cid)
    if not camp:
        abort(404)
    act = request.form.get("act", "")
    name = f"«{camp.song}» · {camp.artist}"
    if act == "atras":
        back = request.form.get("backfill", type=int) or 0
        camp.backfill_days = back if back in DIST_BACKFILL else 0
        audit("campana_videos_antes", f"{name} · {camp.backfill_days} días")
        flash((f"{name}: se cuentan también los vídeos de los {camp.backfill_days} días antes de entrar cada cuenta. "
               "Aparecerán en la próxima lectura.") if camp.backfill_days else f"{name}: solo cuentan los vídeos nuevos.", "ok")
    elif act == "aud_demo":
        pct = request.form.get("pct", type=float) or 89.0
        n = dist_demo_audience(camp, pct)
        audit("campana_audiencia_demo", f"{name} · España {pct:g} %")
        flash(f"{name}: audiencia de demostración puesta (España {pct:g} %, {n} cuentas). Sale con la etiqueta «Datos de demostración»."
              if n else f"{name}: aún no tiene cuentas; añádelas y vuelve a ponerla.", "ok" if n else "error")
    elif act == "aud_demo_off":
        dist_demo_audience_off(camp)
        audit("campana_audiencia_demo_quitada", name)
        flash(f"{name}: audiencia de demostración quitada.", "ok")
    else:
        abort(400)
    db.session.commit()
    return redirect(settings_url("datos"))


@app.route("/admin/distribucion", methods=["GET", "POST"])
@admin_required
def admin_dists():
    """Planes de distribución: cuentas de un cliente que lleva la agencia. Se detectan solos sus vídeos y se ven sus estadísticas."""
    if request.method == "POST" and request.form.get("nuevo") and panel_nuevo():
        return dist_create_new()
    if request.method == "POST":
        client = " ".join((request.form.get("client") or "").split())[:200]
        name = " ".join((request.form.get("name") or "").split())[:200] or "Plan de distribución"
        pairs = parse_dist_accounts(request.form.get("accounts", ""))
        if not client:
            flash("Escribe el nombre del cliente.", "error")
            return redirect(url_for("admin_dists"))
        back = request.form.get("backfill", type=int) or 0
        camp = Campaign(song=name, artist=client, status=DIST_STATUS, budget=0, rate=0, kind="clipping",
                        platforms=",".join(DIST_PLATFORMS), report_token=secrets.token_urlsafe(18),
                        backfill_days=back if back in DIST_BACKFILL else 0,
                        private_to=current_user.id if (request.form.get("privado") and is_tech()) else None)
        db.session.add(camp)
        db.session.flush()
        n = dist_add_accounts(camp, pairs)
        audit("distribucion_creada", f"«{name}» · {client} · {n} cuentas")
        db.session.commit()
        # Redes elegidas «con API»: se conectan una tras otra justo después de crear el plan
        # Redes «con API»: también en el panel de siempre (19 dic, Mustapha: «en el panel de admin agregar por api»)
        nets = [x for x in dict.fromkeys((request.form.get("api_nets") or "").split(",")) if x in official.SCOPES]
        if nets:
            flash(f"Cliente creado. Ahora conecta {official.LABELS[nets[0]]}.", "ok")
            rest = url_for("admin_dist", did=camp.id, conectar=",".join(nets[1:]) or None)
            return redirect(url_for("api_connect", platform=nets[0], cid=camp.id, next=rest))
        flash(f"Plan creado con {n} {'cuenta' if n == 1 else 'cuentas'}. Sus vídeos se leerán solos en la próxima lectura diaria.", "ok")
        return redirect(url_for("admin_dist", did=camp.id))
    plans = dist_plans_q().order_by(Campaign.created_at.desc()).all()
    # 20 dic, Mustapha eligió la lista (opción B): una fila por cliente con redes, cifras, cambio y mini gráfica
    rows = ag_client_rows(ag_account_rows(plans)) if panel_nuevo() else []
    return render_template("admin/dists.html", plans=[(p, None if panel_nuevo() else dist_summary(p)) for p in plans], backfills=DIST_BACKFILL,
                           rows=rows, spark=ag_plan_sparks(plans) if panel_nuevo() else {})


DIST_PLAN_TYPES = {"empezar": ("Para empezar", 12, 360), "recomendado": ("Recomendado", 24, 720),
                   "maximo": ("Máximo alcance", 48, 1440)}           # los de la landing: 3, 6 y 12 canales × 4 redes


_PLAN_KIND = re.compile(r"(?:^| · )(?:Para empezar|Recomendado|Máximo alcance|Personalizado) · ([\d.]+) cuentas · ([\d.]+) vídeos/mes$")


def plan_pick(form):
    """Lo elegido en el selector de plan: (cuentas, vídeos al mes, texto que va en el nombre)."""
    tipo = form.get("tipo", "empezar")
    if tipo == "custom":
        accs = max(1, min(500, form.get("cuentas", type=int) or 1))
        label, vids = "Personalizado", accs * max(1, min(50, form.get("por_dia", type=int) or 1)) * 30
    else:
        label, accs, vids = DIST_PLAN_TYPES.get(tipo, DIST_PLAN_TYPES["empezar"])
    return accs, vids, f"{label} · {accs} cuentas · {vids:,} vídeos/mes".replace(",", ".")


def plan_quota(camp):
    """Lo que tiene contratado un cliente: {accs, vids, day (vídeos al día por cuenta), tipo} o None si no se le ha puesto plan.
    Los clientes de antes del 22 dic lo llevan escrito en el nombre."""
    accs, vids = camp.plan_accounts, camp.plan_videos
    if not (accs and vids):
        m = _PLAN_KIND.search(camp.song or "")
        if not m:
            return None
        accs, vids = (int(x.replace(".", "") or 0) for x in m.groups())
        if not (accs and vids):
            return None
    return {"accs": accs, "vids": vids, "day": vids / (accs * 30),
            "tipo": next((k for k, (_, a, v) in DIST_PLAN_TYPES.items() if (a, v) == (accs, vids)), "custom")}


def plan_state(day, dates, now, since, scan=None):
    """Estado de una cuenta según su plan (22 dic, Mustapha: «que determine si falla o no por el plan»): los vídeos de sus
    últimos 7 días contra los que tocan. Cumple con el 80 %. Se cuenta hasta la última lectura, porque los de después aún no
    se han leído, y una cuenta recién añadida solo responde por los días que lleva."""
    end = scan if scan and now - scan < timedelta(days=3) else now
    days = min(7, (end - since).days)
    if days < 2:
        return ("ok", "Recién añadida"), ""
    need = max(1, round(day * days))
    done = sum(1 for d in dates if end - timedelta(days=days) < d <= now)
    det = f"{done} de {need} {'vídeo' if need == 1 else 'vídeos'} en {days} días"
    if done < need * 0.8 and end is not scan and (scan or not dates):         # sin lectura reciente no se sabe si publica: no es un fallo del cliente
        return ("warn", "Sin leer"), f"Última lectura hace {(now - scan).days} días" if scan else "Aún no se ha leído"
    if not done:
        return ("bad", "Sin publicar"), det
    return (("ok", "Al día") if done >= need * 0.8 else ("warn", "Va atrasada")), det


def dist_create_new():
    """Nuevo cliente en el panel de prueba (20 dic, Mustapha): foto obligatoria, nombre, nombre del plan y tipo de plan
    (los de la landing o uno personalizado: cuentas × vídeos al día × 30). Las cuentas se añaden luego desde la ficha.
    El tipo y sus cifras se guardan en el nombre del plan, que es lo que se ve bajo el nombre del cliente."""
    client = " ".join((request.form.get("client") or "").split())[:200]
    name = " ".join((request.form.get("name") or "").split())[:120]
    file = request.files.get("logo")
    if not client:
        flash("Escribe el nombre del cliente.", "error")
        return redirect(url_for("admin_dists"))
    if not file or not file.filename:
        flash("Pon la foto del cliente: es obligatoria.", "error")
        return redirect(url_for("admin_dists"))
    data = process_cover(file)
    if not data:
        flash("La foto tiene que ser una imagen válida (JPG, PNG o WEBP).", "error")
        return redirect(url_for("admin_dists"))
    accs, vids, kind = plan_pick(request.form)
    camp = Campaign(song=(f"{name} · {kind}" if name else kind)[:200], artist=client, status=DIST_STATUS, budget=0, rate=0,
                    kind="clipping", platforms=",".join(DIST_PLATFORMS), report_token=secrets.token_urlsafe(18),
                    plan_accounts=accs, plan_videos=vids,
                    backfill_days=0, private_to=current_user.id if (request.form.get("privado") and is_tech()) else None)
    camp.cover_data, camp.cover_mime, camp.cover_version = data, "image/webp", 1
    try:
        camp.cover_tint, camp.cover_lqip = _cover_meta(data)
        camp.cover_meta_v = 1
    except Exception:  # noqa: BLE001
        log.exception("No se pudo preparar la miniatura de la foto del cliente")
    db.session.add(camp)
    audit("distribucion_creada", f"«{camp.song}» · {client} · 0 cuentas")
    db.session.commit()
    flash("Cliente creado. Ahora añade sus cuentas.", "ok")
    return redirect(url_for("admin_dist", did=camp.id))


def plan_gained(camp):
    """Visitas ganadas cada día por un cliente y por cada una de sus cuentas, sacadas de la misma serie que su ficha y su
    informe (22 dic, Mustapha: la lista decía 7,4 M y la ficha 7,8 M). `vids`: día en que se publicó cada vídeo."""
    cid = camp.id
    return ttl_cache(f"plan_gained:{cid}", 120, lambda: _plan_gained(camp), later=lambda: _plan_gained(db.session.get(Campaign, cid)))


def _plan_gained(camp):
    an = campaign_analytics(camp, split=True)
    subs = (db.session.query(Submission.platform, Submission.author, Submission.posted_at, Submission.created_at)
            .filter(Submission.campaign_id == camp.id, Submission.status == "aprobado"))
    return {"first": datetime.fromisoformat(an["series"]["labels"][0]).date(), "views": an["series"]["daily"]["views"],
            "accs": {k: v[0] for k, v in (an.get("acc_daily") or {}).items()},
            "vids": [((p, (a or "").lower()), _local(posted or created).date()) for p, a, posted, created in subs]}


def plans_warm():
    """Deja hechas por detrás las cuentas de cada cliente (al arrancar y después de cada lectura), para que nadie sea el primero en esperar."""
    if app.testing or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    for (cid,) in db.session.query(Campaign.id).filter_by(status=DIST_STATUS).all():
        _ttl_refresh(f"plan_gained:{cid}", 120, lambda cid=cid: _plan_gained(db.session.get(Campaign, cid)))


def gained_sum(first, vals, start, end):
    """Suma de una serie diaria que empieza en `first`, entre dos fechas incluidas."""
    a, b = (start - first).days, (end - first).days + 1
    return max(0, sum(vals[max(0, a):max(0, b)]))


def ag_plan_sparks(plans, days=30):
    """{plan: [visitas ganadas en cada uno de los últimos `days` días]} para la mini gráfica de Clientes."""
    today, out = _local().date(), {}
    for p in plans:
        g = plan_gained(p)
        v = [gained_sum(g["first"], g["views"], d, d) for d in (today - timedelta(days=i) for i in range(days - 1, -1, -1))]
        for _ in range(2):                            # los últimos días sin leer todavía no son «cero visitas»
            if any(v) and not v[-1]:
                v.pop()
        # media de 3 días para que la línea no salga en sierra (20 dic, Mustapha: «muchos picos»)
        out[p.id] = [sum(v[max(0, k - 2):k + 1]) / len(v[max(0, k - 2):k + 1]) for k in range(len(v))]
    return out


@app.route("/admin/distribucion/<int:did>", methods=["GET", "POST"])
@admin_required
def admin_dist(did):
    camp = db.session.get(Campaign, did)
    if not camp or camp.status != DIST_STATUS or (camp.private_to and camp.private_to != current_user.id):
        abort(404)
    if request.method == "POST":
        act = request.form.get("act", "")
        if act == "cuentas":
            n = dist_add_accounts(camp, parse_dist_accounts(request.form.get("accounts", "")))
            flash(f"{n} {'cuenta añadida' if n == 1 else 'cuentas añadidas'}." if n else "No había cuentas nuevas (revisa el formato).",
                  "ok" if n else "error")
        elif act == "quitar":
            acc = db.session.get(CampaignAccount, request.form.get("aid", type=int) or 0)
            if not acc or acc.campaign_id != did:
                abort(404)
            # 19 dic, Mustapha: al quitar una cuenta se quitan también sus vídeos y sus vistas del plan
            sids = [x for (x,) in db.session.query(Submission.id).filter(
                Submission.campaign_id == did, Submission.platform == acc.platform,
                db.func.lower(Submission.author) == acc.handle.lower())]
            if sids:
                ViewSnapshot.query.filter(ViewSnapshot.submission_id.in_(sids)).delete(synchronize_session=False)
                AudienceStat.query.filter(AudienceStat.submission_id.in_(sids)).delete(synchronize_session=False)
                Submission.query.filter(Submission.id.in_(sids)).delete(synchronize_session=False)
            audit("distribucion_cuenta_quitada", f"«{camp.song}» · {camp.artist} · @{acc.handle} · {len(sids)} vídeos")
            db.session.delete(acc)
            flash(f"@{acc.handle} quitada del plan, con sus {len(sids)} {'vídeo' if len(sids) == 1 else 'vídeos'} y sus {'visitas' if panel_nuevo() else 'vistas'}.", "ok")
        elif act in ("aud_demo", "aud_demo_off"):
            if not is_tech():
                abort(403)
            if act == "aud_demo":
                pct = request.form.get("pct", type=float) or 89.0
                dist_demo_audience(camp, pct)
                audit("distribucion_audiencia_demo", f"«{camp.song}» · {camp.artist} · España {pct:g} %")
                flash(f"Audiencia de demostración puesta (España {pct:g} %). Sale con la etiqueta «Datos de demostración».", "ok")
            else:
                dist_demo_audience_off(camp)
                flash("Audiencia de demostración quitada.", "ok")
        elif act == "atras":
            back = request.form.get("backfill", type=int) or 0
            camp.backfill_days = back if back in DIST_BACKFILL else 0
            flash((f"Se contarán también los vídeos de los {camp.backfill_days} días antes de añadir cada cuenta. "
                   "Aparecerán en la próxima lectura.") if camp.backfill_days else "Solo se contarán los vídeos nuevos.", "ok")
        elif act == "logo":                               # logo del cliente: sale en el plan y en su informe
            file = request.files.get("logo")
            if request.form.get("quitar"):
                camp.cover_data, camp.cover_version = None, 0
                flash("Logo quitado.", "ok")
            elif file and file.filename:
                data = process_cover(file)
                if not data:
                    flash("El logo tiene que ser una imagen válida (JPG, PNG o WEBP).", "error")
                    return redirect(url_for("admin_dist", did=did))
                camp.cover_data, camp.cover_mime = data, "image/webp"
                camp.cover_version = (camp.cover_version or 0) + 1
                try:
                    camp.cover_tint, camp.cover_lqip = _cover_meta(data)
                    camp.cover_meta_v = camp.cover_version
                except Exception:  # noqa: BLE001
                    log.exception("No se pudo preparar la miniatura del logo")
                flash("Logo guardado.", "ok")
            else:
                flash("Elige una imagen.", "error")
        elif act == "destino":
            # 20 dic, Mustapha: a qué web llevan los enlaces neutros de sus cuentas (se puede dejar vacío: la landing)
            url = (request.form.get("go_url") or "").strip()
            if url and not url.startswith(("http://", "https://")):
                url = "https://" + url
            url = url[:500]
            if url and not _url_ok(url):
                flash("Esa dirección no vale. Escríbela como https://suweb.com", "error")
            else:
                camp.go_url = url
                flash("Guardado: los enlaces de sus cuentas llevan a " + (url or "la landing") + ".", "ok")
        elif act == "go_code":
            # 20 dic, Mustapha: poder cambiar el enlace de cada cuenta (el final: <dominio>/<final>)
            acc = CampaignAccount.query.filter_by(id=request.form.get("aid", type=int), campaign_id=camp.id).first()
            code = (request.form.get("code") or "").strip().lower().strip("/")
            if not acc:
                flash("Esa cuenta ya no está en el plan.", "error")
            elif not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", code):
                flash("El final del enlace: de 2 a 40 letras sin acentos, números o guiones.", "error")
            elif code in ("go", "admin", "static", "api", "login") or CampaignAccount.query.filter(
                    CampaignAccount.go_code == code, CampaignAccount.id != acc.id).first():
                flash(f"«{code}» ya lo usa otro enlace. Prueba con otro.", "error")
            else:
                acc.go_code = code
                flash(f"Enlace de @{acc.handle} cambiado. Pon el nuevo en su bio: el anterior deja de funcionar.", "ok")
        elif act == "nombre":
            camp.song = " ".join((request.form.get("name") or "").split())[:200] or camp.song
            camp.artist = " ".join((request.form.get("client") or "").split())[:200] or camp.artist
            flash("Guardado.", "ok")
        elif act == "plan":                               # 22 dic: cambiar el plan contratado; decide el estado de sus cuentas
            camp.plan_accounts, camp.plan_videos, kind = plan_pick(request.form)
            base = _PLAN_KIND.sub("", camp.song or "")
            camp.song = f"{base[:197 - len(kind)]} · {kind}" if base else kind      # se recorta el nombre, nunca el plan
            audit("distribucion_plan", f"{camp.artist} · {kind}")
            flash(f"Plan guardado: {kind}.", "ok")
        elif act == "informe":                            # 22 dic: qué secciones ve el cliente en su informe
            on = set(request.form.getlist("ver"))
            camp.report_hide = ",".join(k for k, _ in REPORT_SECTIONS if k not in on)
            audit("informe_editado", f"{camp.artist} · {len(on)} secciones")
            back = request.form.get("volver")
            if back == "informe":                         # guardado desde el propio informe: el cambio se ve ahí mismo
                db.session.commit()
                return redirect(url_for("report", token=camp.report_token))
            flash("Informe guardado. El cliente ya lo ve así en su enlace.", "ok")
            if back == "informes":
                db.session.commit()
                return redirect(url_for("admin_ag_reports"))
        elif act == "borrar":
            # 21 dic (auditoría): se piden solo los números; cargando los vídeos enteros, el borrado fallaba siempre con error 500
            sids = [i for (i,) in db.session.query(Submission.id).filter_by(campaign_id=did)]
            if sids:
                ViewSnapshot.query.filter(ViewSnapshot.submission_id.in_(sids)).delete(synchronize_session=False)
                AudienceStat.query.filter(AudienceStat.submission_id.in_(sids)).delete(synchronize_session=False)
            Submission.query.filter_by(campaign_id=did).delete(synchronize_session=False)
            AccountClick.query.filter_by(campaign_id=did).delete(synchronize_session=False)
            CampaignAccount.query.filter_by(campaign_id=did).delete(synchronize_session=False)
            Notice.query.filter_by(campaign_id=did).delete(synchronize_session=False)
            drop_social([did])
            db.session.expire(camp)
            audit("distribucion_borrada", f"«{camp.song}» · {camp.artist}")
            db.session.delete(camp)
            db.session.commit()
            flash("Plan borrado.", "ok")
            return redirect(url_for("admin_dists"))
        else:
            abort(400)
        db.session.commit()
        _ttl.pop(f"plan_gained:{did}", None)
        _ttl.pop(f"plan_an:{did}", None)
        if act in ("go_code", "destino"):            # vuelve a la tarjeta de enlaces, en la red que estaba abierta
            red = request.form.get("red", "")
            return redirect(url_for("admin_dist", did=did, **({"red": red} if red in PLATFORMS else {}), _anchor="enlaces"))
        return redirect(url_for("admin_dist", did=did))
    if not camp.report_token:
        camp.report_token = secrets.token_urlsafe(18)
        db.session.commit()
    report_url = (BASE_URL or request.host_url.rstrip("/")) + url_for("report", token=camp.report_token)
    # 29 dic (auditoría de rendimiento): enteros solo los 60 que se enseñan; del resto, lo que se suma
    clips = Submission.query.filter_by(campaign_id=did).order_by(db.func.coalesce(Submission.posted_at, Submission.created_at).desc(), Submission.id).limit(60).all()
    subs, accs_ = plan_subs(did), plan_accs(did)
    # 20 dic, Mustapha: en el panel de prueba, la audiencia también por red (sexo, edad y país de cada una)
    aud_by, net_x = {}, {}
    if panel_nuevo():                             # 21 dic: solo datos reales de las APIs, con media para las redes sin datos
        aud_real, aud_by = audience_real(subs)
        net_x = plan_net_extra(camp, subs, accs_)
    an = ttl_cache(f"plan_an:{did}", 120, lambda: campaign_analytics(camp), later=lambda: campaign_analytics(db.session.get(Campaign, did)))
    per = dist_period(an, subs) if panel_nuevo() else None
    links, link_groups = [], []
    if per:                                       # 20 dic: el enlace neutro de cada cuenta y sus clics, por red
        gs = go_stats(camp, per["start"], per["end"])
        for a in accs_:
            links.append({"a": a, "url": go_link(a), **gs.get(a.id, {"clicks": 0, "people": 0})})
        links.sort(key=lambda x: -x["clicks"])
        for p in ("tiktok", "instagram", "youtube", "facebook"):
            rows = [l for l in links if l["a"].platform == p]
            if rows:
                link_groups.append({"p": p, "label": official.LABELS.get(p, p.title()), "rows": rows,
                                    "clicks": sum(l["clicks"] for l in rows), "people": sum(l["people"] for l in rows)})
        link_groups.sort(key=lambda g: -g["clicks"])
    return render_template("admin/dist.html", quota=plan_quota(camp), rep_secs=REPORT_SECTIONS, rep_on=report_shown(camp), camp=camp, sm=dist_summary(camp, subs=subs, accs=accs_), an=an, clips=clips, links=links,
                           link_groups=link_groups, go_base=(f"{GO_DOMAIN}/" if GO_DOMAIN else urlparse(BASE_URL or request.host_url).netloc + "/go/"),
                           go_domain=GO_DOMAIN,
                           aud=plan_audience(camp, aud_real if panel_nuevo() else audience_for(subs)), aud_by=aud_by,
                           net_x=net_x, per=per,
                           web=web_cliente.stats(camp, per["start"], per["end"]) if per and camp.web_key else None, web_code=web_cliente.snippet(camp),
                           cc=claude_cliente.panel(camp) if panel_nuevo() else None, web_host=web_cliente.host(camp), web_test=f"{camp.go_url or ''}{'&' if '?' in (camp.go_url or '') else '?'}cp-prueba=1",
                           report_url=report_url, dist=True, backfills=DIST_BACKFILL,
                           pending_api=[x for x in (request.args.get("conectar") or "").split(",") if x in official.SCOPES]
                           if panel_nuevo() else [])


def dist_period(an, subs, raw=None):
    """Periodo de la ficha del plan en el panel de prueba (20 dic, Mustapha: «elegir qué ver: últimos 30 días, 7 días,
    desde siempre y personalizado»). `?p=7|30|todo` o `?desde=AAAA-MM-DD&hasta=AAAA-MM-DD`. Saca de la serie diaria
    las vistas, me gusta y comentarios del periodo, y cuenta los vídeos y las cuentas que publicaron en él."""
    today = _local().date()
    ser = an.get("series") or {"labels": [], "daily": {m: [] for m in METRICS}}
    days = [datetime.fromisoformat(x).date() for x in ser["labels"]]
    first = days[0] if days else today
    asked, raw = raw, raw or request.args.get("dias") or request.args.get("p", "30")
    if not asked and request.args.get("desde") and request.args.get("hasta"):          # enlaces de antes
        raw = f"{request.args['desde']}_{request.args['hasta']}"
    rng = pick_range(raw, first, today)
    start, end, label, p = rng["start"], rng["end"], rng["label"], rng["dias"]
    first = rng["first"]
    idx = [i for i, d in enumerate(days) if start <= d <= end]
    pick = lambda m: [ser["daily"].get(m, [0] * len(days))[i] for i in idx]  # noqa: E731
    views, likes, comments, shares = pick("views"), pick("likes"), pick("comments"), pick("shares")
    when = lambda s: _local(s.posted_at or s.created_at).date()  # noqa: E731
    posted = [s for s in subs if s.status == "aprobado" and start <= when(s) <= end]
    tv = sum(views)
    # Por red, en el mismo periodo que el total (antes el informe mezclaba 30 días arriba y «desde siempre» abajo)
    nd = an.get("net_daily") or {}
    nets = [{"key": k, "name": PLATFORMS[k], "views": max(0, sum(nd[k][i] for i in idx)) if k in nd else 0,
             "clips": sum(1 for s in posted if s.platform == k)} for k in (r["key"] for r in an.get("by_platform") or [])]
    nets.sort(key=lambda r: (-r["views"], -r["clips"]))
    # Los últimos días sin leer todavía no son «cero visitas»: la gráfica del informe acaba en el último día leído
    read = len(views)
    while end >= today - timedelta(days=1) and read > 1 and len(views) - read < 3 and not views[read - 1]:
        read -= 1
    if not any(views):
        read = len(views)
    return {"nets": nets, "read": read, "best": sorted((s for s in posted if s.views), key=lambda s: -s.views)[:4],
            "p": p, "dias": p, "custom": rng["custom"], "label": label, "start": start, "end": end, "first": first, "today": today, "labels": [days[i].isoformat() for i in idx],
            "views": views, "series": {"views": views, "likes": likes, "comments": comments, "shares": shares}, "total": tv, "likes": sum(likes), "comments": sum(comments),
            "eng": ((sum(likes) + sum(comments)) / tv * 100) if tv else 0, "clips": len(posted),
            "active": len({(s.platform, (s.author or "").lower()) for s in posted}),
            "per_clip": (tv / len(posted)) if posted else 0}


# ---------------------------------------------------------------- panel nuevo de la agencia (18 dic, Felipe)
# Felipe deja las campañas con clippers de fuera: la web pasa a ser la herramienta de la agencia. Dos partes:
# clientes (planes de distribución: sus cuentas, estadísticas, avisos e informes) y captación (reservas, tráfico de la
# landing, enlaces cortos y anuncios). Rama panel-nuevo; se pasa a main cuando Mustapha lo diga.
AG_NET = {"tiktok": "TikTok", "instagram": "Instagram", "youtube": "YouTube", "facebook": "Facebook"}
AG_ENDPOINTS = {"admin_ag_accounts", "admin_ag_alerts", "admin_ag_reports", "admin_ag_ads", "admin_agency_demo",
                  "admin_ag_ad", "admin_ag_ads_import", "admin_meta_ads_connect", "admin_meta_ads_back", "admin_meta_ads"}


def pulido_on():
    """¿Está puesto el acabado fino del panel (static/pulido.css y pulido.js)? Se quita en Ajustes y todo vuelve a estar como antes."""
    try:
        return _per_request("pulido", lambda: get_setting("pulido", "1") != "0")
    except Exception:  # noqa: BLE001
        db.session.rollback()
        return False


def pulido_aqui():
    """Solo en el panel nuevo (y en «Tu cuenta» abierta desde él): ni clippers, ni páginas públicas, ni panel antiguo."""
    ep = request.endpoint or ""
    if not (ep.startswith("admin_") or ep == "account") or not current_user.is_authenticated:
        return False
    return bool((current_user.is_admin or team_keys()) and panel_nuevo() and pulido_on())


def panel_nuevo():
    """¿Se enseña el panel nuevo? 20 dic, Mustapha: «el cambiazo»: el panel nuevo pasa a ser el de todos los admins y el
    Equipo. El de siempre queda como «panel antiguo»: solo lo ve el técnico que lo pide desde su perfil, y los mods
    (que trabajan con las pantallas de siempre: clips, retiros, clippers)."""
    if STAGING:
        return True
    try:
        if not (has_request_context() and current_user.is_authenticated):
            return False
        if team_keys():
            return True                                         # el Equipo solo conoce el panel nuevo
        if not current_user.is_admin:
            return False                                        # clippers y mods: lo de siempre
        if not is_tech() or not CLIPPERS_ON:
            return True
        # Se guarda en la base de datos, no en la cookie: con la cookie, una petición que ya estaba en marcha (los avisos
        # se piden cada 20 s) volvía a escribir la sesión de antes y el panel saltaba al otro (18 dic, Mustapha).
        return _per_request("panel_nuevo", lambda: get_setting(f"panel_antiguo:{current_user.id}") != "1")
    except Exception:  # noqa: BLE001
        return False


app.jinja_env.globals["panel_nuevo"] = panel_nuevo   # también en los macros importados sin contexto (admin/_ui.html)


def ag_alert_count():
    return ttl_cache("ag_alerts_n", 120, lambda: sum(1 for a in ag_alerts() if a[0] == "bad")) if panel_nuevo() else 0


def test_panel_only(f):
    """Pantallas que solo existen en el panel de prueba: para cualquier otro (admins de siempre, mods y el técnico con el
    panel de siempre puesto) no existen, ni con el enlace (19 dic, Mustapha: «imposible meterse ni por error»)."""
    @wraps(f)
    def inner(*a, **k):
        if not panel_nuevo():
            abort(404)
        return f(*a, **k)
    return inner


@app.route("/admin/panel-prueba")
@login_required
def admin_panel_test():
    if not is_tech():
        abort(404)
    set_setting(f"panel_antiguo:{current_user.id}", "1" if request.args.get("antiguo") else "")
    return redirect(url_for("admin_home"))


def _pct_change(now, before):
    return None if not before or before < 10 else round((now - before) / before * 100)


def ag_account_rows(plans=None, visits=True):
    """Una fila por cuenta de cliente: visitas ganadas en los últimos 30 días (v30) y en los 30 de antes (p30), último vídeo
    y estado. visits=False se salta las visitas (los avisos no las usan y se cuentan en todas las páginas). El estado lo decide el plan del
    cliente (plan_state). Si aún no tiene plan puesto, lo de antes: 3 días sin publicar o una caída fuerte de visitas."""
    plans = plans if plans is not None else dist_plans_q().all()
    by_id = {p.id: p for p in plans}
    if not by_id:
        return []
    now = datetime.utcnow()
    accs = CampaignAccount.query.filter(CampaignAccount.campaign_id.in_(by_id)).all()
    subs = (Submission.query.filter(Submission.campaign_id.in_(by_id))
            .with_entities(Submission.campaign_id, Submission.platform, Submission.author, Submission.views,
                           Submission.posted_at, Submission.created_at).all())
    agg = {}
    for cid, plat, author, views, posted, created in subs:
        k = (cid, plat, (author or "").lower())
        r = agg.setdefault(k, {"last": None, "wk": 0, "prev": 0})
        at = posted or created
        age = (now - at).days
        if 3 <= age <= 9:                  # vídeos que ya han tenido tiempo de coger vistas: media por vídeo
            r["wk"] += views or 0
            r["wn"] = r.get("wn", 0) + 1
        elif 10 <= age <= 16:
            r["prev"] += views or 0
            r["pn"] = r.get("pn", 0) + 1
        if age < 12:
            r.setdefault("dates", []).append(at)
        r["last"] = max(r["last"], at) if r["last"] else at
    quota, rows = {p.id: plan_quota(p) for p in plans}, []
    gained = {p.id: plan_gained(p) for p in plans} if visits else {}
    end = _local().date()
    start = end - timedelta(days=29)
    for a in accs:
        r = agg.get((a.campaign_id, a.platform, a.handle.lower()), {"last": None, "wk": 0, "prev": 0})
        g, key = gained.get(a.campaign_id), (a.platform, a.handle.lower())
        mine = g["accs"].get(key, []) if g else []
        last = max([x for x in (r["last"], a.last_post_at) if x], default=None)
        days = (now - last).days if last else None
        avg_now = r["wk"] / r["wn"] if r.get("wn") else None
        avg_prev = r["prev"] / r["pn"] if r.get("pn") else None
        low = avg_now is not None and avg_prev and avg_prev >= 300 and avg_now < avg_prev * 0.4
        q, det = quota[a.campaign_id], ""
        if q:
            st, det = plan_state(q["day"], r.get("dates", ()), now, a.created_at, a.last_scan_at)
        elif days is None or days >= 3:
            st = ("warn", "Sin publicar")
        elif low:
            st = ("bad", "Sin visitas")
        else:
            st = ("ok", "Al día")
        rows.append({"a": a, "plan": by_id[a.campaign_id], "v30": gained_sum(g["first"], mine, start, end) if g else 0,
                     "p30": gained_sum(g["first"], mine, start - timedelta(days=30), start - timedelta(days=1)) if g else 0,
                     "n30": sum(1 for k, d in g["vids"] if k == key and start <= d <= end) if g else 0,
                     "last": last, "days": days, "drop": round((1 - avg_now / avg_prev) * 100) if avg_now is not None and avg_prev else 0,
                     "st": st, "det": det, "low": bool(low), "quota": q})
    return sorted(rows, key=lambda x: (-x["v30"]))


def ag_alerts(rows=None):
    """Avisos de las cuentas de los clientes: se quedan sin vistas o llevan días sin publicar."""
    out = []
    for r in rows if rows is not None else ag_account_rows(visits=False):
        a, plan = r["a"], r["plan"]
        if r["st"][1] == "Sin visitas" or (r["quota"] and r["low"]):
            out.append(("bad", f"@{a.handle} se ha quedado sin visitas",
                        f"{AG_NET.get(a.platform, a.platform)} · {plan.artist}: sus vídeos tienen un {r['drop']} % menos de vistas "
                        "que los de la semana anterior. Puede ser un bloqueo de la red.", plan.id))
        if r["st"][1] == "Sin publicar":
            when = f"lleva {r['days']} días sin publicar" if r["days"] is not None else "aún no ha publicado"
            out.append((r["st"][0], f"@{a.handle} {when}", f"{AG_NET.get(a.platform, a.platform)} · {plan.artist}", plan.id))
        elif r["st"][1] == "Sin leer":
            out.append(("warn", f"@{a.handle} no se está leyendo", f"{AG_NET.get(a.platform, a.platform)} · {plan.artist}: {r['det'].lower()}", plan.id))
        elif r["st"][1] == "Va atrasada":
            out.append(("warn", f"@{a.handle} va por detrás de su plan", f"{AG_NET.get(a.platform, a.platform)} · {plan.artist}: {r['det']}", plan.id))
    return sorted(out, key=lambda x: x[0] != "bad")


def ag_client_rows(rows, start=None, end=None):
    """Una fila por cliente con las visitas y los vídeos del periodo (los últimos 30 días si no se dice otro) y el cambio con
    el periodo de antes. Es el total de su ficha: cuenta también los vídeos de cuentas que ya se quitaron."""
    end = end or _local().date()
    start = start or end - timedelta(days=29)
    before = start - timedelta(days=(end - start).days + 1)
    by = {}
    for r in rows:
        c = by.setdefault(r["plan"].id, {"plan": r["plan"], "nets": [], "accs": 0, "v30": 0, "p30": 0, "n30": 0,
                                         "bad": 0, "warn": 0})
        c["accs"] += 1
        if r["a"].platform not in c["nets"]:
            c["nets"].append(r["a"].platform)
        c[r["st"][0]] = c.get(r["st"][0], 0) + 1
    for p in dist_plans_q().all():
        by.setdefault(p.id, {"plan": p, "nets": [], "accs": 0, "v30": 0, "p30": 0, "n30": 0, "bad": 0, "warn": 0})
    out = []
    for c in by.values():
        c["nets"] = [n for n in DIST_PLATFORMS if n in c["nets"]]
        g = plan_gained(c["plan"])
        c["v30"] = gained_sum(g["first"], g["views"], start, end)
        c["p30"] = gained_sum(g["first"], g["views"], before, start - timedelta(days=1))
        c["n30"] = sum(1 for _, d in g["vids"] if start <= d <= end)
        c["ch"] = _pct_change(c["v30"], c["p30"]) if g["first"] <= before else None   # como el informe: solo si se tiene entero
        c["st"] = ("bad", "Revisar") if c["bad"] else ("warn", "Atención") if c["warn"] else ("ok", "Va bien")
        out.append(c)
    return sorted(out, key=lambda c: -c["v30"])


MONTHS_SHORT = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def ag_ads_rows(start=None):
    """Lo de siempre para el Resumen: por campaña, gasto total, visitas y reservas (desde `start`)."""
    st = ads_stats(start.date() if start else date(2000, 1, 1), _local().date())
    return [{"ad": r["ad"], "link": r["link"], "visits": r["visits"], "booked": r["booked"],
             "per_visit": r["per_visit"], "per_book": r["cpl"]} for r in st["rows"]]


AG_PERIODS = {"7": "Últimos 7 días", "30": "Últimos 30 días", "todo": "Desde siempre"}


def pick_range(raw, first, today):
    """Periodo del panel nuevo con el selector de calendario (20 dic, Mustapha: «todos los desplegables de días de esta
    forma»): `?dias=` es un número de CLIP_RANGES (0 = todo el tiempo) o dos fechas «AAAA-MM-DD_AAAA-MM-DD»."""
    first = min(first or today, today)
    try:
        a, b = sorted(datetime.strptime(x, "%Y-%m-%d").date() for x in (raw or "").split("_"))
        a, b = (min(max(d, first), today) for d in (a, b))
        return {"dias": f"{a}_{b}", "start": a, "end": b, "label": f"{a:%d/%m/%Y} – {b:%d/%m/%Y}", "custom": True,
                "first": first, "today": today, "days": (b - a).days + 1}
    except ValueError:
        legacy = {"7": "7", "30": "30", "todo": "0"}
        raw = legacy.get(raw, raw)
        dias = next((d for d in CLIP_RANGES if str(d) == raw), 30)
        start = first if dias == 0 else today - timedelta(days=dias - 1)
        return {"dias": dias, "start": start, "end": today, "label": CLIP_RANGES[dias], "custom": False,
                "first": min(first, start), "today": today, "days": (today - start).days + 1}


def agency_home_data(raw="30"):
    """Resumen del panel nuevo, con la misma estructura que el Resumen de siempre: periodo, cuatro cifras con
    minigráfica y cambio, gráficas por pestañas, avisos, clientes y captación."""
    now = datetime.utcnow()
    tz = ZoneInfo(APP_TZ)
    today = datetime.now(tz).date()
    rows = ag_account_rows()
    plans = {p.id: p for p in dist_plans_q().all()}
    plan_ids = list(plans)
    first = (db.session.query(db.func.min(db.func.coalesce(Submission.posted_at, Submission.created_at)))
             .filter(Submission.campaign_id.in_(plan_ids)).scalar() if plan_ids else None)
    rng = pick_range(raw, _local(first).date() if first else today - timedelta(days=29), today)
    period = rng["dias"]
    today = rng["end"]                                # un rango personalizado puede acabar antes de hoy
    days = max(7, rng["days"]) if period == 0 else rng["days"]
    step = 1 if days <= 31 else 7                     # periodos largos: por semanas
    n = -(-days // step)
    start = today - timedelta(days=n * step - 1)
    labels, edges = [], []
    for k in range(n):
        d0 = start + timedelta(days=k * step)
        edges.append(d0)
        labels.append(f"{d0.day} {MONTHS_SHORT[d0.month - 1]}" if step > 1 or n <= 7 or (n - 1 - k) % 7 == 0 else "")

    def bucket(dt):
        if dt is None:
            return None
        d = (dt.replace(tzinfo=timezone.utc).astimezone(tz)).date()
        k = (d - start).days // step
        return k if 0 <= k < n else None

    def prev_in(dt):
        if dt is None:
            return False
        d = (dt.replace(tzinfo=timezone.utc).astimezone(tz)).date()
        return start - timedelta(days=n * step) <= d < start

    views, vids, visits, books = [0] * n, [0] * n, [0] * n, [0] * n
    pv = pn = pvis = pb = 0
    by_client = {}
    since = datetime.combine(start - timedelta(days=n * step), datetime.min.time()) - timedelta(days=1)
    # 22 dic: las visitas ganadas en el periodo exacto, como en la ficha de cada cliente (antes, las de los vídeos publicados en él)
    lo = rng["start"]
    before = lo - timedelta(days=(today - lo).days + 1)
    for cid, p in plans.items():
        g = plan_gained(p)
        for i, v in enumerate(g["views"]):
            d = g["first"] + timedelta(days=i)
            if lo <= d <= today:
                views[(d - start).days // step] += v
                by_client[cid] = by_client.get(cid, 0) + v
            elif before <= d < lo:
                pv += v
        for _, d in g["vids"]:
            if lo <= d <= today:
                vids[(d - start).days // step] += 1
            elif before <= d < lo:
                pn += 1
    clients = ag_client_rows(rows, lo, today)          # la tabla de clientes, en el mismo periodo que las cifras de arriba
    if period == 0:
        for c in clients:
            c["ch"] = None
    for (at,) in db.session.query(LandingVisit.started_at).filter(LandingVisit.started_at >= since):
        k = bucket(at)
        if k is not None:
            visits[k] += 1
        elif prev_in(at):
            pvis += 1
    for (at,) in db.session.query(CampaignLead.created_at).filter(CampaignLead.created_at >= since, CampaignLead.meet_at.isnot(None)):
        k = bucket(at)
        if k is not None:
            books[k] += 1
        elif prev_in(at):
            pb += 1
    # 20 dic (revisión): lo gastado sale de los días de cada campaña (Meta Ads), en el periodo elegido; antes sumaba el
    # campo a mano de la campaña y salía «0 €» aunque Anuncios mostrara el gasto
    spend_d, ps = [0.0] * n, 0.0
    for d, sp in db.session.query(AdDay.day, AdDay.spend).filter(AdDay.day >= start - timedelta(days=n * step)):
        if start <= d <= today:
            k = (d - start).days // step
            if 0 <= k < n:
                spend_d[k] += sp or 0
        elif d < start:                               # 21 dic (auditoría): lo gastado DESPUÉS del periodo no cuenta como «antes»
            ps += sp or 0
    spend = round(sum(spend_d), 2)
    cmp = period != 0

    def ch(now_v, prev_v):
        return _pct_change(now_v, prev_v) if cmp else None

    kpis = [
        {"key": "views", "icon": "eye", "label": "Visitas de los clientes", "value": sum(views), "change": ch(sum(views), pv), "spark": views},
        {"key": "sent", "icon": "film", "label": "Vídeos publicados", "value": sum(vids), "change": ch(sum(vids), pn), "spark": vids},
        {"key": "users", "icon": "phone", "label": "Llamadas reservadas", "value": sum(books), "change": ch(sum(books), pb), "spark": books},
        {"key": "spent", "icon": "cash", "label": "Gastado en anuncios", "value": spend, "money": True, "change": ch(spend, ps),
         "note": f"{AdCampaign.query.filter_by(active=True).count()} campañas activas", "spark": [round(x) for x in spend_d]},
    ]
    chart = [{"label": labels[k], "views": views[k], "vids": vids[k], "visits": visits[k], "books": books[k],
              "when": (f"{edges[k].day} {MONTHS_SHORT[edges[k].month - 1]}" + (f" – {(edges[k] + timedelta(days=step - 1)).day} {MONTHS_SHORT[(edges[k] + timedelta(days=step - 1)).month - 1]}" if step > 1 else ""))}
             for k in range(n)]
    for _ in range(2):                                # los últimos días sin leer todavía no son «cero visitas» (como en la ficha)
        if step == 1 and today >= datetime.now(tz).date() - timedelta(days=1) and any(views) and len(chart) > 1 and not chart[-1]["views"]:
            chart.pop()
    top = sorted(((c["plan"], by_client.get(c["plan"].id, 0)) for c in clients), key=lambda x: -x[1])
    won = CampaignLead.query.filter(CampaignLead.status == "convertida",
                                    CampaignLead.created_at >= datetime.combine(start, datetime.min.time()),
                                    CampaignLead.created_at < datetime.combine(start + timedelta(days=n * step), datetime.min.time())).count()
    return {"period": period, "rng": rng, "periods": AG_PERIODS, "kpis": kpis, "chart": chart, "top": top, "clients": clients,
            "alerts": ag_alerts(rows), "n_accounts": len(rows), "visits": sum(visits), "books": sum(books),
            "won": won, "spend": spend, "pvis": pvis}


@app.route("/admin/cuentas", methods=["GET", "POST"])
@admin_required
@test_panel_only
def admin_ag_accounts():
    if request.method == "POST":
        # 19 dic, Mustapha: añadir cuentas desde «Cuentas» a un cliente, normales (se escribe el @) o «con API»
        camp = db.session.get(Campaign, request.form.get("did", type=int) or 0)
        if not camp or camp.status != DIST_STATUS or (camp.private_to and camp.private_to != current_user.id):
            flash("Elige el cliente.", "error")
            return redirect(url_for("admin_ag_accounts"))
        n = dist_add_accounts(camp, parse_dist_accounts(request.form.get("accounts", "")))
        if n:
            audit("distribucion_cuentas", f"«{camp.song}» · {camp.artist} · {n} cuentas")
        db.session.commit()
        nets = [x for x in dict.fromkeys((request.form.get("api_nets") or "").split(",")) if x in official.SCOPES]
        if nets:
            if n:
                flash(f"{n} {'cuenta añadida' if n == 1 else 'cuentas añadidas'}. Ahora conecta {official.LABELS[nets[0]]}.", "ok")
            rest = url_for("admin_dist", did=camp.id, conectar=",".join(nets[1:]) or None)
            return redirect(url_for("api_connect", platform=nets[0], cid=camp.id, next=rest))
        flash(f"{n} {'cuenta añadida' if n == 1 else 'cuentas añadidas'} a {camp.artist}." if n
              else "No había cuentas nuevas (revisa lo que has escrito).", "ok" if n else "error")
        return redirect(url_for("admin_ag_accounts"))
    red = request.args.get("red", "")
    rows = ag_account_rows()
    if red in DIST_PLATFORMS:
        rows = [r for r in rows if r["a"].platform == red]
    plans = dist_plans_q().order_by(Campaign.artist).all()
    # 20 dic, Mustapha: elegir si se ven las cuentas de todos los clientes o solo las de uno
    cli = request.args.get("cliente", type=int)
    if cli and any(p.id == cli for p in plans):
        rows = [r for r in rows if r["plan"].id == cli]
    else:
        cli = None
    # con el permiso caducado: se vuelve a conectar desde aquí (antes, en los Ajustes de cada usuario)
    lost = {k for k, ts in page_tokens().items() if api_ready(k[0]) and all(t.status != "ok" for t in ts)}
    return render_template("admin/ag_accounts.html", rows=rows, red=red, nets=AG_NET, plans=plans, cli=cli, lost=lost)


@app.route("/admin/avisos-clientes")
@admin_required
@test_panel_only
def admin_ag_alerts():
    # 20 dic, Mustapha: «eliminar la sección de avisos». El estado de cada cuenta («Sin vistas», «Sin publicar») sigue en Cuentas.
    return redirect(url_for("admin_ag_accounts"))


@app.route("/admin/equipo", methods=["GET", "POST"])
@admin_required
@test_panel_only
def admin_team():
    """Equipo del panel nuevo: personas que entran con su Google y solo ven las secciones marcadas (20 dic, Mustapha)."""
    if request.method == "POST":
        act = request.form.get("act", "")
        keys = [k for k in TEAM_PERMS if k in request.form.getlist("perm")]
        if act == "nuevo":
            email = (request.form.get("email") or "").strip().lower()
            name = " ".join((request.form.get("name") or "").split())[:120]
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 255:
                flash("Pon un correo válido (el de Google con el que va a entrar).", "error")
            elif not keys:
                flash("Marca al menos una sección que pueda ver.", "error")
            else:
                u = User.query.filter_by(email=email).first()
                if u and u.is_admin:
                    flash(f"{email} ya es administrador: ve todo el panel.", "error")
                else:
                    if not u:
                        u = User(email=email, name=(name or email.split("@")[0])[:120])
                        db.session.add(u)
                    elif name:
                        u.name = name
                    u.team_perms = ",".join(keys)
                    audit("equipo_nuevo", f"{email} · {', '.join(keys)}")
                    db.session.commit()
                    flash(f"{u.name} ya está en el equipo. Entra con Google con {email}.", "ok")
        elif act in ("editar", "quitar"):
            u = db.session.get(User, request.form.get("uid", type=int) or 0)
            if u and not u.is_admin:
                if act == "quitar" or not keys:
                    u.team_perms = ""
                    audit("equipo_quitado", u.email)
                    flash(f"{u.name} ya no está en el equipo.", "ok")
                else:
                    u.team_perms = ",".join(keys)
                    audit("equipo_editado", f"{u.email} · {', '.join(keys)}")
                    flash("Permisos guardados.", "ok")
                db.session.commit()
        return redirect(url_for("admin_team"))
    members = User.query.filter(User.team_perms.isnot(None), User.team_perms != "", User.is_admin.is_(False)).order_by(User.name).all()
    owners = User.query.filter_by(is_admin=True).order_by(User.name).limit(30).all()
    return render_template("admin/team.html", members=members, owners=owners, perms=TEAM_PERMS, team_keys=team_keys,
                           now_utc=datetime.utcnow())


@app.route("/admin/informes")
@admin_required
@test_panel_only
def admin_ag_reports():
    plans = dist_plans_q().order_by(Campaign.artist).all()
    changed = False
    for p in plans:
        if not p.report_token:
            p.report_token = secrets.token_urlsafe(18)
            changed = True
    if changed:
        db.session.commit()
    base = BASE_URL or request.host_url.rstrip("/")
    rows = {c["plan"].id: c for c in ag_client_rows(ag_account_rows(plans))}
    return render_template("admin/ag_reports.html", rep_secs=REPORT_SECTIONS, shown=report_shown, can_edit=can_edit_report(), items=[(p, base + url_for("report", token=p.report_token), rows.get(p.id)) for p in plans])


# ---------------------------------------------------------------- anuncios (19 dic: «al siguiente nivel»)
ADS_NETWORKS = ("Meta", "TikTok", "Google", "YouTube")
ADS_SORTS = {"gasto": "spend", "impresiones": "impressions", "clics": "clicks", "ctr": "ctr", "cpc": "cpc",
             "visitas": "visits", "reservas": "booked", "cpl": "cpl", "clientes": "won", "roas": "roas"}


def _div(a, b, k=1):
    return (a / b * k) if b else None


def ads_client_value():
    """Lo que vale un cliente cerrado para la agencia (€), para calcular ingresos y retorno (ROAS). 20 dic, Mustapha: el
    pago es mensual: se apunta lo que paga al mes y cuántos meses se queda de media, y vale la cuota por los meses."""
    month = parse_float(get_setting("ads_client_month", ""), 0) or 0
    if month:
        return month * (parse_float(get_setting("ads_client_months", ""), 0) or 1)
    return parse_float(get_setting("ads_client_value", ""), 0) or 0


def ads_client_plan():
    """(cuota al mes, meses de media) para los formularios; si solo hay el valor de antes, cuenta como un mes."""
    month = parse_float(get_setting("ads_client_month", ""), 0) or 0
    months = parse_float(get_setting("ads_client_months", ""), 0) or 0
    if not month:
        month, months = parse_float(get_setting("ads_client_value", ""), 0) or 0, (1 if get_setting("ads_client_value", "") else 0)
    return month, months


def save_client_value(form):
    month = max(0, parse_float(form.get("month", form.get("value")), 0) or 0)
    months = max(0, min(120, parse_float(form.get("months"), 0) or 0)) or (1 if month else 0)
    set_setting("ads_client_month", str(month))
    set_setting("ads_client_months", str(months))
    set_setting("ads_client_value", str(month * months))
    db.session.commit()
    if month:
        return f"Guardado: cada cliente paga {month:.0f} € al mes y se queda {months:g} meses de media, así que vale {month * months:.0f} €."
    return "Valor de un cliente borrado: no salen ingresos ni retorno."


def ads_days(ad_ids, start, end):
    """{ad_id: {día: (gasto, impresiones, clics)}}. Una campaña sin días usa lo que se apuntaba antes a mano (un total)."""
    out = {i: {} for i in ad_ids}
    if not ad_ids:
        return out
    for r in AdDay.query.filter(AdDay.ad_id.in_(ad_ids), AdDay.day >= start, AdDay.day <= end):
        out[r.ad_id][r.day] = (r.spend or 0, r.impressions or 0, r.clicks or 0)
    have = {a for (a,) in db.session.query(AdDay.ad_id).filter(AdDay.ad_id.in_(ad_ids)).distinct()}
    for ad in AdCampaign.query.filter(AdCampaign.id.in_([i for i in ad_ids if i not in have])):
        d = _local(ad.created_at).date() if ad.created_at else start
        if start <= d <= end and (ad.spend or ad.impressions or ad.clicks):
            out[ad.id][d] = (ad.spend or 0, ad.impressions or 0, ad.clicks or 0)
    return out


def ads_stats(start, end, ad_id=None):
    """Todo lo de Anuncios para un periodo (fechas de España, ambas incluidas): por campaña y en total, cada día y el
    embudo. Visitas y reservas salen del enlace corto de cada campaña; los clientes, de las reservas convertidas."""
    tz = ZoneInfo(APP_TZ)
    t0 = datetime.combine(start, datetime.min.time(), tz).astimezone(timezone.utc).replace(tzinfo=None)
    t1 = datetime.combine(end + timedelta(days=1), datetime.min.time(), tz).astimezone(timezone.utc).replace(tzinfo=None)
    q = AdCampaign.query
    if ad_id:
        q = q.filter_by(id=ad_id)
    ads = q.order_by(AdCampaign.active.desc(), AdCampaign.id).all()
    links = {l.id: l for l in LandingLink.query.filter(LandingLink.id.in_([a.link_id for a in ads if a.link_id]))} if ads else {}
    days = ads_days([a.id for a in ads], start, end)
    ndays = (end - start).days + 1
    cal = [start + timedelta(days=k) for k in range(ndays)]
    # visitas por enlace y día
    link_ids = [a.link_id for a in ads if a.link_id]
    vis = {}
    if link_ids:
        for v in LandingVisit.query.filter(LandingVisit.link_id.in_(link_ids), LandingVisit.started_at >= t0,
                                           LandingVisit.started_at < t1).with_entities(LandingVisit.id, LandingVisit.link_id,
                                                                                       LandingVisit.started_at, LandingVisit.booked):
            vis.setdefault(v.link_id, []).append(v)
    won_by_visit = {}
    vids = [v.id for lst in vis.values() for v in lst if v.booked]
    for k in range(0, len(vids), 900):
        for lead in CampaignLead.query.filter(CampaignLead.visit_id.in_(vids[k:k + 900]), CampaignLead.status == "convertida"):
            won_by_visit[lead.visit_id] = won_by_visit.get(lead.visit_id, 0) + 1
    value = ads_client_value()
    month0 = _local().date().replace(day=1)
    month_spend = {}
    if ads:
        for ad_, sp in (db.session.query(AdDay.ad_id, db.func.sum(AdDay.spend))
                        .filter(AdDay.ad_id.in_([a.id for a in ads]), AdDay.day >= month0).group_by(AdDay.ad_id)):
            month_spend[ad_] = sp or 0
    rows, series = [], {d: [0.0, 0, 0, 0, 0, 0] for d in cal}     # gasto, impresiones, clics, visitas, reservas, clientes
    for ad in ads:
        sp = sum(x[0] for x in days[ad.id].values())
        im = sum(x[1] for x in days[ad.id].values())
        cl = sum(x[2] for x in days[ad.id].values())
        lst = vis.get(ad.link_id, []) if ad.link_id else []
        vi, bo = len(lst), sum(1 for v in lst if v.booked)
        wo = sum(won_by_visit.get(v.id, 0) for v in lst if v.booked)
        for d, x in days[ad.id].items():
            if d in series:
                series[d][0] += x[0]; series[d][1] += x[1]; series[d][2] += x[2]
        for v in lst:
            d = v.started_at.replace(tzinfo=timezone.utc).astimezone(tz).date()
            if d in series:
                series[d][3] += 1
                if v.booked:
                    series[d][4] += 1
                    series[d][5] += won_by_visit.get(v.id, 0)
        rev = wo * value
        bud = ad.budget_month or 0
        ms = month_spend.get(ad.id, 0)
        rows.append({"ad": ad, "link": links.get(ad.link_id), "spend": sp, "impressions": im, "clicks": cl,
                     "visits": vi, "booked": bo, "won": wo, "revenue": rev,
                     "ctr": _div(cl, im, 100), "cpc": _div(sp, cl), "cpm": _div(sp, im, 1000),
                     "per_visit": _div(sp, vi), "cpl": _div(sp, bo), "cpa": _div(sp, wo), "roas": _div(rev, sp) if value else None,
                     "book_rate": _div(bo, vi, 100), "budget": bud, "month_spend": ms,
                     "budget_pct": _div(ms, bud, 100) if bud else None,
                     "daily": [days[ad.id].get(d, (0, 0, 0))[0] for d in cal]})
    tot = {k: sum(r[k] for r in rows) for k in ("spend", "impressions", "clicks", "visits", "booked", "won", "revenue")}
    tot.update(ctr=_div(tot["clicks"], tot["impressions"], 100), cpc=_div(tot["spend"], tot["clicks"]),
               cpm=_div(tot["spend"], tot["impressions"], 1000), per_visit=_div(tot["spend"], tot["visits"]),
               cpl=_div(tot["spend"], tot["booked"]), cpa=_div(tot["spend"], tot["won"]),
               roas=_div(tot["revenue"], tot["spend"]) if value else None, book_rate=_div(tot["booked"], tot["visits"], 100),
               visit_rate=_div(tot["visits"], tot["clicks"], 100))
    step = 1 if ndays <= 45 else 7
    chart = []
    for k in range(0, ndays, step):
        part = cal[k:k + step]
        agg = [sum(series[d][i] for d in part) for i in range(6)]
        d0 = part[0]
        label = f"{d0.day} {MONTHS_SHORT[d0.month - 1]}" if step > 1 or ndays <= 10 or (len(cal) - 1 - k) % 7 == 0 else ""
        when = (f"{d0.day} {MONTHS_SHORT[d0.month - 1]}" if step == 1
                else f"{d0.day} {MONTHS_SHORT[d0.month - 1]} – {part[-1].day} {MONTHS_SHORT[part[-1].month - 1]}")
        chart.append({"label": label, "when": when, "spend": round(agg[0], 2), "impressions": agg[1], "clicks": agg[2],
                      "visits": agg[3], "booked": agg[4], "won": agg[5], "cpl": round(agg[0] / agg[4], 2) if agg[4] else 0})
    funnel = [(k, n, tot[f]) for k, n, f in [("impressions", "Impresiones", "impressions"), ("clicks", "Clics", "clicks"),
                                              ("visits", "Visitas a la landing", "visits"), ("booked", "Llamadas reservadas", "booked"),
                                              ("won", "Clientes", "won")]]
    return {"rows": rows, "tot": tot, "chart": chart, "funnel": funnel, "value": value, "start": start, "end": end,
            "has_clicks": tot["impressions"] > 0}


def ads_alerts(rows):
    """Avisos de Anuncios: presupuesto del mes casi gastado o pasado, y coste por reserva que se dispara."""
    out = []
    eur = lambda v: f"{v:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")
    today = _local().date()
    recent0, prev0 = today - timedelta(days=6), today - timedelta(days=20)
    ids = [r["ad"].id for r in rows if r["ad"].active]
    if ids:
        week = {r["ad"].id: r for r in ads_stats(recent0, today)["rows"]}
        before = {r["ad"].id: r for r in ads_stats(prev0, recent0 - timedelta(days=1))["rows"]}
    for r in rows:
        ad = r["ad"]
        if not ad.active:
            continue
        if r["budget_pct"] is not None and r["budget_pct"] >= 100:
            out.append(("bad", f"{ad.name} se ha pasado del presupuesto del mes",
                        f"Lleva {eur(r['month_spend'])} de {eur(r['budget'])} ({int(r['budget_pct'])} %).", ad.id))
        elif r["budget_pct"] is not None and r["budget_pct"] >= 85:
            out.append(("warn", f"{ad.name} casi ha gastado el presupuesto del mes",
                        f"Lleva {eur(r['month_spend'])} de {eur(r['budget'])} ({int(r['budget_pct'])} %).", ad.id))
        w, b = week.get(ad.id), before.get(ad.id)
        if w and b and w["cpl"] and b["cpl"] and b["booked"] >= 2 and w["cpl"] > b["cpl"] * 1.5:
            out.append(("warn", f"{ad.name}: cada reserva sale más cara",
                        f"Esta semana {eur(w['cpl'])} por reserva; las dos anteriores, {eur(b['cpl'])}.", ad.id))
        if w and w["spend"] >= 20 and not w["booked"]:
            out.append(("warn", f"{ad.name}: gasto sin reservas esta semana",
                        f"{eur(w['spend'])} gastados en 7 días y ninguna llamada reservada.", ad.id))
    return out


def ads_period():
    """Periodo de Anuncios desde `?dias=` (como Tráfico de la landing)."""
    today = _local().date()
    first_day = db.session.query(db.func.min(AdDay.day)).scalar()
    first_ad = db.session.query(db.func.min(AdCampaign.created_at)).scalar()
    first = min([d for d in (first_day, _local(first_ad).date() if first_ad else None) if d] or [today])
    first = max(min(first, today - timedelta(days=29)), today - timedelta(days=729))
    raw = request.args.get("dias", "30")
    try:
        x, y = sorted(datetime.strptime(v, "%Y-%m-%d").date() for v in raw.split("_"))
        start, end = (min(max(d, first), today) for d in (x, y))
        dias = f"{start}_{end}"
    except ValueError:
        dias = next((d for d in CLIP_RANGES if str(d) == raw), 30)
        start, end = (max(first, today - timedelta(days=dias - 1)) if dias else first), today
    return dias, {"first": first, "last": today, "start": start, "end": end}


def _ad_link(name, slug, network):
    """El enlace corto de una campaña de anuncios: el que se escriba, o uno nuevo hecho con el nombre."""
    slug = re.sub(r"[^a-z0-9-]", "", unicodedata.normalize("NFKD", (slug or "")).encode("ascii", "ignore").decode().lower())[:40]
    if not slug:
        return None, ""
    link = LandingLink.query.filter_by(slug=slug).first()
    if link:
        return link, ""
    if slug in SHORT_LINK_RESERVED:
        return None, f"«{slug}» ya lo usa una página de la landing. Elige otro final."
    link = LandingLink(name=f"Anuncio · {name}"[:60], slug=slug,
                       network={"Meta": "Facebook", "Google": "Google"}.get(network, network))
    db.session.add(link)
    db.session.flush()
    return link, ""


def ensure_ad_links():
    """Panel nuevo (20 dic, Mustapha: «en cada anuncio un link diferente»): las campañas que llegan solas de Meta Ads
    reciben su propio enlace corto, para saber qué visitas, reservas y clientes trae cada una (Meta solo cuenta clics)."""
    made = False
    for ad in AdCampaign.query.filter(AdCampaign.link_id.is_(None)).all():
        base = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", ad.name or "").encode("ascii", "ignore").decode().lower()).strip("-")[:24] or "anuncio"
        slug = base if not LandingLink.query.filter_by(slug=base).first() and base not in SHORT_LINK_RESERVED else f"{base}-{ad.id}"
        link, err = _ad_link(ad.name, slug, ad.network)
        if link and not err:
            ad.link_id, made = link.id, True
    if made:
        db.session.commit()


def ad_set_day(ad, day, spend=None, impressions=None, clicks=None, source="mano"):
    row = AdDay.query.filter_by(ad_id=ad.id, day=day).first()
    if not row:
        row = AdDay(ad_id=ad.id, day=day, spend=0, impressions=0, clicks=0)
        db.session.add(row)
    if spend is not None:
        row.spend = round(max(0.0, spend), 2)
    if impressions is not None:
        row.impressions = max(0, int(impressions))
    if clicks is not None:
        row.clicks = max(0, int(clicks))
    row.source = source
    return row


@app.route("/admin/anuncios", methods=["GET", "POST"])
@admin_required
@test_panel_only
def admin_ag_ads():
    if request.method == "POST":
        act = request.form.get("act", "")
        if act == "nueva" and panel_nuevo():                   # 20 dic, Mustapha: solo Meta Ads y todo por la API
            flash("En el panel nuevo los anuncios salen solos de Meta Ads (por la API): no se apuntan a mano.", "error")
            return redirect(url_for("admin_ag_ads"))
        if act == "nueva":
            name = " ".join((request.form.get("name") or "").split())[:120]
            net = request.form.get("network") if request.form.get("network") in ADS_NETWORKS else "Meta"
            if not name:
                flash("Ponle un nombre a la campaña.", "error")
                return redirect(url_for("admin_ag_ads"))
            link, err = _ad_link(name, request.form.get("slug") or name, net)
            if err:
                flash(err, "error")
                return redirect(url_for("admin_ag_ads"))
            ad = AdCampaign(name=name, network=net, link_id=link.id if link else None, spend=0,
                            budget_month=parse_float(request.form.get("budget"), 0) or 0)
            db.session.add(ad)
            db.session.flush()
            sp = parse_float(request.form.get("spend"), 0) or 0
            if sp:
                ad_set_day(ad, _local().date(), spend=sp)
            audit("anuncio_creado", name)
            db.session.commit()
            flash("Campaña de anuncios creada. Usa su enlace corto en el anuncio para saber qué trae.", "ok")
            return redirect(url_for("admin_ag_ad", aid=ad.id))
        if act == "valor":
            flash(save_client_value(request.form), "ok")
        return redirect(url_for("admin_ag_ads", **({"dias": request.args["dias"]} if request.args.get("dias") else {})))
    if panel_nuevo():
        ensure_ad_links()
    dias, period = ads_period()
    st = ads_stats(period["start"], period["end"])
    sort = request.args.get("orden", "gasto")
    key = ADS_SORTS.get(sort, "spend")
    st["rows"].sort(key=lambda r: (not r["ad"].active, -(r[key] or 0) if key != "cpl" and key != "cpc" else (r[key] is None, r[key] or 0)))
    cands = [r for r in st["rows"] if r["booked"] >= 3 and r["cpl"]]
    best = min(cands, key=lambda r: r["cpl"]) if cands else (max(st["rows"], key=lambda r: r["booked"]) if any(r["booked"] for r in st["rows"]) else None)
    return render_template("admin/ag_ads.html", st=st, dias=dias, period=period, ranges=CLIP_RANGES, sort=sort,
                           best=best, client_plan=ads_client_plan(), alerts=ads_alerts(st["rows"]), networks=ADS_NETWORKS,
                           links=LandingLink.query.order_by(LandingLink.name).all(),
                           base=LANDING_URL.split("//")[-1] + "/", meta=meta_ads_state())


@app.route("/admin/anuncios/<int:aid>", methods=["GET", "POST"])
@admin_required
@test_panel_only
def admin_ag_ad(aid):
    ad = db.session.get(AdCampaign, aid) or abort(404)
    if request.method == "POST":
        act = request.form.get("act", "")
        if act in ("dia", "borrar_dia") and panel_nuevo():     # 20 dic, Mustapha: los días los trae Meta Ads, no se tocan a mano
            flash("En el panel nuevo los anuncios salen solos de Meta Ads (por la API): no se apuntan a mano.", "error")
            return redirect(url_for("admin_ag_ad", aid=ad.id))
        if act == "dia":
            try:
                day = datetime.strptime(request.form.get("day") or "", "%Y-%m-%d").date()
            except ValueError:
                flash("Elige el día.", "error")
                return redirect(url_for("admin_ag_ad", aid=aid))
            if day > _local().date():
                flash("No se puede apuntar un día que aún no ha llegado.", "error")
                return redirect(url_for("admin_ag_ad", aid=aid))
            ad_set_day(ad, day, spend=parse_float(request.form.get("spend"), 0) or 0,
                       impressions=int(parse_float(request.form.get("impressions"), 0) or 0),
                       clicks=int(parse_float(request.form.get("clicks"), 0) or 0))
            db.session.commit()
            flash(f"Guardado el {day.day} {MONTHS_SHORT[day.month - 1]}.", "ok")
        elif act == "borrar_dia":
            AdDay.query.filter_by(ad_id=aid, id=request.form.get("did", type=int) or 0).delete()
            db.session.commit()
            flash("Día borrado.", "ok")
        elif act == "ajustes":
            name = " ".join((request.form.get("name") or "").split())[:120]
            if name:
                ad.name = name
            if request.form.get("network") in ADS_NETWORKS:
                ad.network = request.form["network"]
            ad.budget_month = max(0, parse_float(request.form.get("budget"), 0) or 0)
            if (request.form.get("slug") or "").strip():
                link, err = _ad_link(ad.name, request.form.get("slug"), ad.network)
                if err:
                    flash(err, "error")
                    return redirect(url_for("admin_ag_ad", aid=aid))
                ad.link_id = link.id if link else ad.link_id
            ad.external_name = " ".join((request.form.get("external_name") or "").split())[:200]
            db.session.commit()
            flash("Ajustes guardados.", "ok")
        elif act == "pausa":
            ad.active = not ad.active
            db.session.commit()
            flash("Campaña pausada." if not ad.active else "Campaña activada.", "ok")
        elif act == "borrar":
            AdDay.query.filter_by(ad_id=aid).delete()
            audit("anuncio_borrado", ad.name)
            db.session.delete(ad)
            db.session.commit()
            flash("Campaña de anuncios borrada.", "ok")
            return redirect(url_for("admin_ag_ads"))
        return redirect(url_for("admin_ag_ad", aid=aid, **({"dias": request.args["dias"]} if request.args.get("dias") else {})))
    dias, period = ads_period()
    st = ads_stats(period["start"], period["end"], ad_id=aid)
    r = st["rows"][0] if st["rows"] else None
    days = (AdDay.query.filter(AdDay.ad_id == aid, AdDay.day >= period["start"], AdDay.day <= period["end"])
            .order_by(AdDay.day.desc()).all())
    return render_template("admin/ag_ad.html", ad=ad, r=r, st=st, dias=dias, period=period, ranges=CLIP_RANGES,
                           days=days, alerts=ads_alerts(st["rows"]), networks=ADS_NETWORKS,
                           base=LANDING_URL.split("//")[-1] + "/", today=_local().date())


# --- importar el archivo que se descarga de Meta Ads / TikTok Ads
ADS_COLS = {
    "day": ("dia", "fecha", "day", "date", "by day", "inicio del informe", "reporting starts", "fecha de inicio del informe",
            "stat time day", "tiempo"),
    "campaign": ("nombre de la campana", "campaign name", "campana", "campaign", "nombre de campana"),
    "spend": ("importe gastado (eur)", "amount spent (eur)", "importe gastado", "amount spent", "cost", "coste", "gasto",
              "spend", "total cost", "coste total", "importe gastado (usd)", "amount spent (usd)"),
    "impressions": ("impresiones", "impressions"),
    "clicks": ("clics en el enlace", "link clicks", "clics (todos)", "clicks (all)", "clicks (destination)", "clics",
               "clicks", "clics (destino)"),
}


def _plain(t):
    return unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower().strip().strip('"')


def _ads_date(v):
    v = (v or "").strip()[:10]
    for f in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(v, f).date()
        except ValueError:
            continue
    return None


def parse_ads_file(raw, network="Meta"):
    """Lee el archivo exportado de Meta Ads, TikTok Ads o Google Ads (CSV, en español o inglés) y lo junta por
    campaña y día. Devuelve (filas, motivo si no se pudo)."""
    import csv
    import io
    text = None
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            text = raw.decode(enc)
            if "\\x00" not in text:
                break
        except UnicodeDecodeError:
            continue
    if not text:
        return [], "No se pudo leer el archivo. Descárgalo en formato CSV."
    lines = text.splitlines()
    delim = max((";", ",", "\t"), key=lambda d: lines[0].count(d) if lines else 0)
    reader = list(csv.reader(io.StringIO(text), delimiter=delim))
    hdr_i = next((k for k, row in enumerate(reader[:15])
                  if any(_plain(c) in ADS_COLS["campaign"] for c in row) and any(_plain(c) in ADS_COLS["spend"] for c in row)), None)
    if hdr_i is None:
        return [], "No encuentro las columnas «Nombre de la campaña» e «Importe gastado». Exporta el informe por campaña."
    hdr = [_plain(c) for c in reader[hdr_i]]

    def col(kind):
        for name in ADS_COLS[kind]:          # en el orden de preferencia (p. ej. «clics en el enlace» antes que «clics»)
            if name in hdr:
                return hdr.index(name)
        return None
    ci = {k: col(k) for k in ADS_COLS}
    out = {}
    for row in reader[hdr_i + 1:]:
        if not row or ci["campaign"] is None or ci["campaign"] >= len(row):
            continue
        camp = " ".join(row[ci["campaign"]].split())[:200]
        if not camp or _plain(camp) in ("total", "totales", "results", "resultados"):
            continue
        d = _ads_date(row[ci["day"]]) if ci["day"] is not None and ci["day"] < len(row) else None
        get = lambda k: (parse_float(row[ci[k]], 0) or 0) if ci[k] is not None and ci[k] < len(row) else 0
        key = (camp, d)
        a = out.setdefault(key, [0.0, 0, 0])
        a[0] += get("spend"); a[1] += int(get("impressions")); a[2] += int(get("clicks"))
    rows = [{"campaign": k[0], "day": k[1], "spend": v[0], "impressions": v[1], "clicks": v[2]} for k, v in out.items()]
    if not rows:
        return [], "El archivo no tiene filas de campañas."
    return rows, ""


@app.route("/admin/anuncios/importar", methods=["POST"])
@admin_required
@test_panel_only
def admin_ag_ads_import():
    if panel_nuevo():                                          # 20 dic, Mustapha: sin archivos ni datos a mano
        flash("En el panel nuevo los anuncios salen solos de Meta Ads (por la API): no se apuntan a mano.", "error")
        return redirect(url_for("admin_ag_ads"))
    f = request.files.get("archivo")
    net = request.form.get("network") if request.form.get("network") in ADS_NETWORKS else "Meta"
    if not f or not f.filename:
        flash("Elige el archivo que descargaste del administrador de anuncios.", "error")
        return redirect(url_for("admin_ag_ads"))
    raw = f.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        flash("El archivo es demasiado grande (más de 5 MB). Exporta menos fechas.", "error")
        return redirect(url_for("admin_ag_ads"))
    rows, why = parse_ads_file(raw, net)
    if why:
        flash(why, "error")
        return redirect(url_for("admin_ag_ads"))
    today = _local().date()
    ads = AdCampaign.query.all()
    by_name = {}
    for a in ads:
        for nm in (a.external_name, a.name):
            if nm:
                by_name.setdefault(_plain(nm), a)
    new, days_n, no_day = 0, 0, 0
    for r in rows:
        ad = by_name.get(_plain(r["campaign"]))
        if not ad:
            ad = AdCampaign(name=r["campaign"][:120], external_name=r["campaign"], network=net, spend=0)
            db.session.add(ad)
            db.session.flush()
            by_name[_plain(r["campaign"])] = ad
            new += 1
        day = r["day"] or today
        no_day += 0 if r["day"] else 1
        ad_set_day(ad, min(day, today), spend=r["spend"], impressions=r["impressions"], clicks=r["clicks"], source="archivo")
        days_n += 1
    audit("anuncios_importados", f"{f.filename[:80]} · {days_n} filas")
    db.session.commit()
    msg = f"Importado: {days_n} {'día' if days_n == 1 else 'días'} de {len({r['campaign'] for r in rows})} campañas"
    msg += f" ({new} nuevas: ponles su enlace corto)." if new else "."
    if no_day:
        msg += " El archivo no traía el día: se ha apuntado todo hoy. Para verlo día a día, exporta «Desglose: Por día»."
    flash(msg, "ok")
    return redirect(url_for("admin_ag_ads"))


# --- conectar la cuenta de anuncios de Meta (Marketing API, permiso ads_read de la app de Facebook)
META_ADS_SCOPES = ["ads_read", "business_management"]


def meta_ads_state():
    try:
        d = json.loads(get_setting("meta_ads", "") or "{}")
    except ValueError:
        d = {}
    d.pop("token", None)                                  # el permiso nunca sale de aquí hacia una pantalla
    d["ready"] = bool(official.FACEBOOK_APP_ID and official.FACEBOOK_APP_SECRET)
    try:
        d["synced"] = datetime.fromisoformat(d["synced_at"]) if d.get("synced_at") else None
    except ValueError:
        d["synced"] = None
    return d


def _meta_ads_token():
    try:
        d = json.loads(get_setting("meta_ads", "") or "{}")
    except ValueError:
        return "", {}
    return dec(d.get("token") or ""), d


@app.route("/admin/anuncios/meta/conectar")
@admin_required
@test_panel_only
def admin_meta_ads_connect():
    if not (official.FACEBOOK_APP_ID and official.FACEBOOK_APP_SECRET):
        flash("Faltan las claves de la app de Facebook en Railway.", "error")
        return redirect(url_for("admin_ag_ads"))
    state = secrets.token_urlsafe(24)
    session["meta_ads_state"] = state
    return redirect(official._fb_dialog(META_ADS_SCOPES, state, public_url(url_for("admin_meta_ads_back"))))


@app.route("/admin/anuncios/meta/vuelta")
@admin_required
@test_panel_only
def admin_meta_ads_back():
    if not request.args.get("state") or request.args.get("state") != session.pop("meta_ads_state", None):
        flash("La conexión ha caducado. Vuelve a intentarlo.", "error")
        return redirect(url_for("admin_ag_ads"))
    if request.args.get("error") or not request.args.get("code"):
        flash("No se ha conectado la cuenta de anuncios (cancelado en Facebook).", "error")
        return redirect(url_for("admin_ag_ads"))
    try:
        tok = official._fb_user_token(request.args["code"], public_url(url_for("admin_meta_ads_back")))
        accs = official._check(requests.get(f"{official.FB_GRAPH}/me/adaccounts", params={
            "fields": "account_id,name,currency,account_status", "limit": 50, "access_token": tok}, timeout=official.TIMEOUT),
            "Meta Ads").get("data") or []
    except official.ApiError as e:
        code = note_error("Fallo conectando Meta Ads", str(e), kind="aviso", path=request.path)
        flash(f"No se ha podido conectar Meta Ads: {e} (código {code})", "error")
        return redirect(url_for("admin_ag_ads"))
    if not accs:
        flash("Esa cuenta de Facebook no tiene ninguna cuenta publicitaria.", "error")
        return redirect(url_for("admin_ag_ads"))
    d = {"token": enc(tok), "connected_at": datetime.utcnow().isoformat(),
         "expires": (datetime.utcnow() + timedelta(days=60)).date().isoformat(),
         "accounts": [{"id": a.get("account_id"), "name": a.get("name") or a.get("account_id"), "currency": a.get("currency", "")}
                      for a in accs],
         "account": accs[0].get("account_id") if len(accs) == 1 else ""}
    set_setting("meta_ads", json.dumps(d))
    audit("meta_ads_conectado", ", ".join(a["name"] for a in d["accounts"])[:200])
    db.session.commit()
    if d["account"]:
        try:
            n = meta_ads_sync()
            flash(f"Meta Ads conectado: {d['accounts'][0]['name']}. Leídos {n} días de campañas.", "ok")
        except (official.ApiError, requests.RequestException):
            db.session.rollback()
            flash("Meta Ads conectado, pero aún no se han podido leer las campañas. Pulsa «Actualizar» en un rato.", "error")
    else:
        flash("Meta Ads conectado. Elige qué cuenta publicitaria leer.", "ok")
    return redirect(url_for("admin_ag_ads"))


@app.route("/admin/anuncios/meta", methods=["POST"])
@admin_required
@test_panel_only
def admin_meta_ads():
    act = request.form.get("act", "")
    raw = get_setting("meta_ads", "") or "{}"
    try:
        d = json.loads(raw)
    except ValueError:
        d = {}
    if act == "cuenta":
        acc = request.form.get("account", "")
        if acc in {a["id"] for a in d.get("accounts", [])}:
            d["account"] = acc
            set_setting("meta_ads", json.dumps(d))
            db.session.commit()
            try:
                n = meta_ads_sync()
                flash(f"Cuenta elegida. Leídos {n} días de campañas.", "ok")
            except (official.ApiError, requests.RequestException) as e:
                db.session.rollback()
                flash(f"Cuenta elegida, pero no se ha podido leer Meta Ads: {type(e).__name__ if isinstance(e, requests.RequestException) else e}", "error")
    elif act == "leer":
        try:
            n = meta_ads_sync(days=min(max(request.form.get("dias", type=int) or 30, 1), 400))
            flash(f"Meta Ads actualizado: {n} días de campañas.", "ok")
        except official.ApiError as e:
            flash(f"No se ha podido leer Meta Ads: {e}", "error")
        except requests.RequestException as e:
            db.session.rollback()
            flash(f"No se ha podido leer Meta Ads: sin conexión ({type(e).__name__}).", "error")
    elif act == "desconectar":
        set_setting("meta_ads", "")
        audit("meta_ads_desconectado", "")
        db.session.commit()
        flash("Meta Ads desconectado. Lo ya leído se queda.", "ok")
    return redirect(url_for("admin_ag_ads"))


def meta_ads_sync(days=30):
    """Lee de Meta Ads el gasto, las impresiones y los clics de cada campaña y día (los últimos `days` días) y los
    guarda en AdDay. Las campañas de Meta que aún no están en la web se crean (sin enlace corto)."""
    tok, d = _meta_ads_token()
    acc = d.get("account")
    if not tok or not acc:
        return 0
    today = _local().date()
    since = today - timedelta(days=max(1, min(days, 365)) - 1)
    url = f"{official.FB_GRAPH}/act_{acc}/insights"
    params = {"level": "campaign", "time_increment": 1, "limit": 500, "access_token": tok,
              "fields": "campaign_id,campaign_name,spend,impressions,inline_link_clicks,clicks,date_start",
              "time_range": json.dumps({"since": since.isoformat(), "until": today.isoformat()})}
    ads = {a.external_id: a for a in AdCampaign.query.filter(AdCampaign.external_id != "")}
    names = {_plain(a.external_name or a.name): a for a in AdCampaign.query.all()}
    n = 0
    for _ in range(40):
        data = official._check(requests.get(url, params=params, timeout=official.TIMEOUT), "Meta Ads")
        for row in data.get("data") or []:
            cid = str(row.get("campaign_id") or "")
            ad = ads.get(cid) or names.get(_plain(row.get("campaign_name")))
            if not ad:
                ad = AdCampaign(name=(row.get("campaign_name") or cid)[:120], network="Meta", spend=0)
                db.session.add(ad)
                db.session.flush()
            ad.external_id, ad.external_name = cid, (row.get("campaign_name") or ad.external_name)[:200]
            ads[cid] = ad
            day = _ads_date(row.get("date_start"))
            if day:
                ad_set_day(ad, day, spend=parse_float(row.get("spend"), 0) or 0, impressions=int(parse_float(row.get("impressions"), 0) or 0),
                           clicks=int(parse_float(row.get("inline_link_clicks") or row.get("clicks"), 0) or 0), source="meta")
                n += 1
        nxt = (data.get("paging") or {}).get("next")
        if not nxt:
            break
        url, params = nxt, None
    d["synced_at"] = datetime.utcnow().isoformat()
    set_setting("meta_ads", json.dumps(d))
    db.session.commit()
    return n


# ---------------------------------------------------------------- datos de ejemplo del panel nuevo
AG_DEMO = [   # cliente, plan, cuentas (red, @), vistas medias por vídeo, vídeos al día, España %
    ("Fixcal Asesores", "Escala", [("tiktok", "fixcal.clips"), ("instagram", "fixcal.asesoria"), ("youtube", "FixcalShorts"),
                                  ("facebook", "fixcal.fb")], 21000, 3, 89),
    ("Lucía Fitness", "Pro", [("tiktok", "luciafit.daily"), ("instagram", "lucia.rutinas"), ("tiktok", "luciafit.tips")], 17000, 3, 64),
    ("Gaming con Pablo", "Escala", [("tiktok", "gamingpablo.clips"), ("youtube", "PabloHighlights")], 15000, 2, 58),
    ("Ana Cocina", "Básico", [("tiktok", "anacocina.recetas"), ("instagram", "ana.cocina"), ("facebook", "ana.cocina.fb")], 11000, 2, 71),
    ("Marcos Trading", "Pro", [("instagram", "marcostrading.ig"), ("youtube", "MarcosTradingShorts")], 8000, 2, 52),
]


def clear_agency_demo():
    """Quita los datos de ejemplo del panel nuevo (solo en la web de pruebas, donde todo es de ejemplo)."""
    if not STAGING:
        return 0
    old = [c.id for c in Campaign.query.filter_by(status=DIST_STATUS).all()]
    if old:
        sids = [i for (i,) in db.session.query(Submission.id).filter(Submission.campaign_id.in_(old))]
        for chunk in range(0, len(sids), 500):
            part = sids[chunk:chunk + 500]
            ViewSnapshot.query.filter(ViewSnapshot.submission_id.in_(part)).delete(synchronize_session=False)
            AudienceStat.query.filter(AudienceStat.submission_id.in_(part)).delete(synchronize_session=False)
        Submission.query.filter(Submission.campaign_id.in_(old)).delete(synchronize_session=False)
        for a in CampaignAccount.query.filter(CampaignAccount.campaign_id.in_(old)).all():
            AudienceStat.query.filter_by(platform=a.platform, handle=a.handle, submission_id=None).delete()
        CampaignAccount.query.filter(CampaignAccount.campaign_id.in_(old)).delete(synchronize_session=False)
        Notice.query.filter(Notice.campaign_id.in_(old)).delete(synchronize_session=False)
        drop_social(old)
        Campaign.query.filter(Campaign.id.in_(old)).delete(synchronize_session=False)
    for m in (LandingEvent, LandingVisit, AdDay, AdCampaign, LandingLink, CampaignLead, AccountClick):
        m.query.delete()
    set_setting("agency_demo", "quitado")          # que no se vuelva a cargar sola
    db.session.commit()
    return len(old)


def load_agency_demo(seed=18):
    """Borra los datos de ejemplo de antes y crea clientes, cuentas, vídeos con su historia de vistas, audiencia,
    tráfico de la landing, enlaces cortos, reservas y anuncios. Solo en la web de pruebas."""
    import random
    rnd = random.Random(seed)
    admin = User.query.filter(User.is_admin.is_(True)).order_by(User.id).first()
    if not admin:
        return 0
    old = [c.id for c in Campaign.query.filter_by(status=DIST_STATUS).all()]
    if old:
        sids = [i for (i,) in db.session.query(Submission.id).filter(Submission.campaign_id.in_(old))]
        for chunk in range(0, len(sids), 500):
            part = sids[chunk:chunk + 500]
            ViewSnapshot.query.filter(ViewSnapshot.submission_id.in_(part)).delete(synchronize_session=False)
            AudienceStat.query.filter(AudienceStat.submission_id.in_(part)).delete(synchronize_session=False)
        Submission.query.filter(Submission.campaign_id.in_(old)).delete(synchronize_session=False)
        for a in CampaignAccount.query.filter(CampaignAccount.campaign_id.in_(old)).all():
            AudienceStat.query.filter_by(platform=a.platform, handle=a.handle, submission_id=None).delete()
        CampaignAccount.query.filter(CampaignAccount.campaign_id.in_(old)).delete(synchronize_session=False)
        drop_social(old)
        Campaign.query.filter(Campaign.id.in_(old)).delete(synchronize_session=False)
    LandingEvent.query.delete()
    LandingVisit.query.delete()
    AdCampaign.query.delete()
    LandingLink.query.delete()
    CampaignLead.query.delete()
    db.session.flush()
    now = datetime.utcnow()
    snaps = []
    for ci, (client, plan_name, accs, mean, per_day, es) in enumerate(AG_DEMO):
        camp = Campaign(song=f"Plan {plan_name}", artist=client, status=DIST_STATUS, budget=0, rate=0, kind="clipping",
                        platforms=",".join(DIST_PLATFORMS), report_token=secrets.token_urlsafe(18),
                        created_at=now - timedelta(days=62))
        db.session.add(camp)
        db.session.flush()
        for ai, (plat, handle) in enumerate(accs):
            stale = (client, handle) in (("Ana Cocina", "anacocina.recetas"),)
            dropped = (client, handle) in (("Gaming con Pablo", "gamingpablo.clips"),)
            acc = CampaignAccount(user_id=admin.id, campaign_id=camp.id, platform=plat, handle=handle, status="aceptada",
                                  bio_verified=True, bio_status="Cuenta del cliente", decided_at=now - timedelta(days=60),
                                  created_at=now - timedelta(days=60))
            db.session.add(acc)
            for day in range(59, -1, -1):
                if stale and day < 4:
                    continue
                for k in range(max(1, per_day - (ai % 2))):
                    posted = now - timedelta(days=day, hours=rnd.randint(1, 20))
                    if posted > now:
                        continue
                    age = (now - posted).days
                    growth = 1.0 + (59 - day) * 0.012                      # las cuentas crecen con el tiempo
                    final = int(rnd.lognormvariate(0, 0.9) * mean * growth / 1.6)
                    if dropped and day < 10:
                        final = int(final * 0.12)
                    cur = int(final * min(1.0, 0.35 + 0.65 * min(age, 6) / 6))
                    key = f"agdemo-{camp.id}-{ai}-{day}-{k}"
                    sub = Submission(user_id=admin.id, campaign_id=camp.id, platform=plat, video_key=key,
                                     url=f"https://www.{plat}.com/@{handle}/video/{abs(hash(key)) % 10**12}", author=handle,
                                     views=cur, likes=int(cur * rnd.uniform(.04, .09)), comments=int(cur * rnd.uniform(.002, .006)),
                                     shares=int(cur * rnd.uniform(.003, .01)), status="aprobado", posted_at=posted,
                                     created_at=posted + timedelta(hours=2), source="auto", views_updated_at=now,
                                     caption=rnd.choice(["Lo que nadie te cuenta", "3 errores que cometes", "Esto cambió todo",
                                                         "Mira hasta el final", "El truco que funciona", "Parte 2"]))
                    db.session.add(sub)
                    db.session.flush()
                    for d in range(min(age, 30) + 1):              # una lectura por día desde que se publicó (hasta 30 días)
                        f = min(1.0, 0.35 + 0.65 * min(d, 6) / 6)
                        v = int(final * f)
                        snaps.append({"submission_id": sub.id, "views": v, "likes": int(v * .06), "comments": int(v * .004),
                                      "shares": int(v * .006), "taken_at": posted + timedelta(days=d, hours=1)})
            acc.last_post_at = now - timedelta(days=4 if stale else 0, hours=rnd.randint(1, 8))
        db.session.flush()
        dist_demo_audience(camp, es)
        # 21 dic: como si Instagram y YouTube estuvieran conectadas por API (las únicas que dan audiencia); TikTok y
        # Facebook sin datos, para que se vea la estimación con la media de las demás
        for a in CampaignAccount.query.filter_by(campaign_id=camp.id).all():
            for r in AudienceStat.query.filter_by(platform=a.platform, handle=a.handle, submission_id=None, demo=True).all():
                if a.platform in ("instagram", "youtube"):
                    r.demo = False
                else:
                    db.session.delete(r)
    for i in range(0, len(snaps), 2000):
        db.session.bulk_insert_mappings(ViewSnapshot, snaps[i:i + 2000])
    # captación: enlaces, visitas, reservas y anuncios
    links = {}
    for name, slug, net in [("Bio Instagram", "ig", "Instagram"), ("Descripción YouTube", "yt", "YouTube"),
                            ("Bio TikTok", "tiktok", "TikTok"), ("Vídeo YouTube 1", "1", "YouTube"),
                            ("Anuncio · Vídeo testimonio", "meta1", "Facebook"), ("Anuncio · Antes y después", "meta2", "Facebook"),
                            ("Anuncio · Retargeting", "meta3", "Facebook")]:
        links[slug] = LandingLink(name=name, slug=slug, network=net, created_at=now - timedelta(days=40))
        db.session.add(links[slug])
    db.session.flush()
    weights = [("ig", 18), ("yt", 9), ("tiktok", 6), ("1", 4), ("meta1", 22), ("meta2", 16), ("meta3", 7),
               (None, 18)]
    sources_free = [("Google", 6), ("Directo", 8), ("WhatsApp", 3)]
    buttons = ["Agendar llamada", "Ver planes", "Quiero empezar", "Hablar por WhatsApp"]
    sections = ["Portada", "Casos de éxito", "Cómo funciona", "Planes", "Preguntas"]
    visits, events = [], []
    for day in range(30, -1, -1):
        n = int(70 + (30 - day) * 2.2 + rnd.randint(-12, 12))
        for _ in range(n):
            slug = rnd.choices([w[0] for w in weights], [w[1] for w in weights])[0]
            src = links[slug].network if slug else rnd.choices([x[0] for x in sources_free], [x[1] for x in sources_free])[0]
            started = now - timedelta(days=day, minutes=rnd.randint(0, 1439))
            if started > now:
                continue
            secs = int(rnd.lognormvariate(3.6, 0.8))
            scroll = min(100, int(rnd.uniform(10, 100) if secs > 20 else rnd.uniform(5, 40)))
            clicks = 1 if secs > 30 and rnd.random() < .45 else 0
            booked = clicks and rnd.random() < (.05 if slug and slug.startswith("meta") else .03)
            tok = secrets.token_hex(8)
            visits.append(LandingVisit(token=tok, visitor=secrets.token_hex(6), started_at=started,
                                       last_at=started + timedelta(seconds=secs), seconds=secs, scroll=scroll, source=src,
                                       link_id=links[slug].id if slug else None, device=rnd.choice(["Móvil"] * 3 + ["PC"]),
                                       country=rnd.choices(["España", "México", "Argentina", "Colombia"], [70, 14, 8, 8])[0],
                                       browser=rnd.choice(["Chrome", "Safari", "Instagram"]), page="/", clicks=clicks,
                                       booking_opened=bool(clicks), booked=bool(booked)))
    db.session.add_all(visits)
    db.session.flush()
    for v in visits:
        if v.link_id:
            events.append({"visit_id": v.id, "kind": "enlace", "key": next(s_ for s_, l in links.items() if l.id == v.link_id), "at": v.started_at})
        for sec in sections[:max(1, v.scroll // 22)]:
            events.append({"visit_id": v.id, "kind": "seccion", "key": sec, "at": v.started_at})
        if v.clicks:
            events.append({"visit_id": v.id, "kind": "clic", "key": rnd.choices(buttons, [6, 3, 2, 1])[0], "at": v.started_at})
    for i in range(0, len(events), 2000):
        db.session.bulk_insert_mappings(LandingEvent, events[i:i + 2000])
    first = ["Marcos", "Sara", "Dani", "Ana", "Pablo", "Lucas", "Irene", "Hugo", "Clara", "Javier", "Elena", "Sergio",
             "Nuria", "Rubén", "Laura", "Diego", "Marta", "Álvaro", "Paula", "Iván"]
    last = ["Ruiz", "Méndez", "Torres", "Gil", "Soto", "Vega", "Paz", "Ríos", "Núñez", "Ortega", "Ramos", "León", "Vidal", "Castro"]
    for v in [v for v in visits if v.booked]:
        nm = f"{rnd.choice(first)} {rnd.choice(last)}"
        meet = (v.started_at + timedelta(days=rnd.randint(1, 4))).replace(hour=rnd.randint(9, 18), minute=rnd.choice([0, 30]),
                                                                          second=0, microsecond=0)
        past = meet < now
        stt = rnd.choices(["convertida", "contactada", "descartada"], [2, 5, 2])[0] if past else rnd.choice(["nueva", "contactada"])
        db.session.add(CampaignLead(name=nm, email=f"{nm.split()[0].lower()}{rnd.randint(1, 99)}@ejemplo.com",
                                    brand=nm.split()[0] + " Studio", status=stt, meet_at=meet, tz="Europe/Madrid",
                                    budget=rnd.choice(["500–1.000 €/mes", "1.000–2.500 €/mes", "2.500–5.000 €/mes"]),
                                    phone=f"+34 6{rnd.randint(10, 99)} {rnd.randint(100, 999)} {rnd.randint(100, 999)}",
                                    plan=rnd.choice(["Básico", "Pro", "Escala"]), button="Agendar llamada",
                                    created_at=v.started_at, visit_id=v.id))
    AdDay.query.delete()
    AdCampaign.query.delete()
    today = _local(now).date()
    for name, slug, net, per_day, cpm, ctr, budget in [
            ("Creadores · Vídeo testimonio", "meta1", "Meta", 6.5, 7.2, 3.4, 220),
            ("Creadores · Antes y después", "meta2", "Meta", 5.0, 8.1, 3.9, 150),
            ("Retargeting · Visitó la landing", "meta3", "Meta", 2.3, 11.5, 4.6, 60),
            ("TikTok · Clip viral", "", "TikTok", 3.0, 4.2, 0.9, 0)]:
        ad = AdCampaign(name=name, network=net, link_id=links[slug].id if slug else None, spend=0, active=True,
                        budget_month=budget, external_name=name, created_at=now - timedelta(days=30))
        db.session.add(ad)
        db.session.flush()
        for k in range(30 if slug else 12, -1, -1):
            sp = round(per_day * rnd.uniform(.7, 1.3), 2)
            imp = int(sp / cpm * 1000)
            db.session.add(AdDay(ad_id=ad.id, day=today - timedelta(days=k), spend=sp, impressions=imp,
                                 clicks=int(imp * ctr / 100 * rnd.uniform(.8, 1.2)), source="archivo"))
    set_setting("ads_client_value", "600"); set_setting("ads_client_month", "150"); set_setting("ads_client_months", "4")
    # clics de ejemplo en el enlace neutro de cada cuenta (unas cuentas traen bastante más gente que otras)
    AccountClick.query.delete()
    for acc in CampaignAccount.query.join(Campaign).filter(Campaign.status == DIST_STATUS).all():
        acc.go_code = acc.go_code or "".join(rnd.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
        rate = rnd.choice([0.4, 1, 2, 4, 7])
        for day in range(59, -1, -1):
            for k in range(max(0, int(rnd.gauss(rate, rate / 2)))):
                db.session.add(AccountClick(account_id=acc.id, campaign_id=acc.campaign_id, visitor=f"d{day}v{rnd.randint(1, 40)}",
                                            at=now - timedelta(days=day, hours=rnd.randint(0, 20))))
    set_setting("agency_demo", now.isoformat())
    db.session.commit()
    return len(AG_DEMO)


@app.route("/admin/demo-agencia", methods=["POST"])
@admin_required
def admin_agency_demo():
    if not STAGING:
        abort(404)
    n = load_agency_demo()
    flash(f"Datos de ejemplo cargados: {n} clientes con sus cuentas, tráfico, reservas y anuncios.", "ok")
    return redirect(url_for("admin_home"))


@app.route("/conectar/<platform>")
@login_required
def api_connect(platform):
    """Conectar una cuenta con la API oficial: manda a la red a pedir permiso."""
    if platform not in official.SCOPES:
        abort(404)
    # Aunque aún no estén las claves, se manda a la página real de la red (lo pidió Mustapha): sin claves, la red
    # enseña su propio error. Al volver, el aviso de «muy pronto» lo da api_callback.
    nxt = request.args.get("next", "")
    slot = 1
    if platform == "tiktok":
        # 20 dic: varias sandbox de TikTok mientras dura la revisión; con más de una, se pregunta en cuál está la cuenta
        slots = official.tiktok_slots()
        slot = request.args.get("sb", type=int) or 0
        if len(slots) > 1 and slot not in slots:
            args = {k: v for k, v in request.args.items() if k in ("next", "cid", "para")}
            return render_template("tt_sandbox.html", slots=slots, args=args,
                                   back=(safe_next(nxt) if nxt else nets_home()))
        slot = slot if slot in slots else 1
    state = secrets.token_urlsafe(16)
    session["api_state"] = {"s": state, "p": platform, "next": safe_next(nxt) if nxt else "",   # sin «next»: nets_home()
                            "cid": request.args.get("cid", type=int), "sb": slot}   # cid: desde «Añadir cuenta» de una campaña
    plan = db.session.get(Campaign, request.args.get("cid", type=int) or 0)
    # contestar, solo en cuentas de clientes. Publicar, también quien conecta la suya desde «Programar» o ya la tenía así
    own = clippers_here() and (request.args.get("para") == "programar" or clipper_posts.has_permit(current_user.id, platform))
    trial = own and clipper_posts.trying(current_user.id)
    if trial and platform == "tiktok" and all(official.tiktok_keys(official.TT_TEST)):      # el permiso sin aprobar solo existe en la sandbox
        slot = session["api_state"]["sb"] = official.TT_TEST
        session.modified = True
    more = social.connect_extra(platform, plan if plan_can_connect(plan) else None, own=own, trial=trial)
    return redirect(official.auth_url(platform, state, api_redirect(platform), slot=slot, **({"extra": more} if more else {})))


class ConnectError(Exception):
    """No se ha podido conectar una cuenta: el motivo, dicho para quien la conecta, y el color del aviso."""
    def __init__(self, msg, cat="error"):
        super().__init__(msg)
        self.msg, self.cat = msg, cat


def api_came_back(platform, st):
    """Lo que trae la red al volver de dar permiso: (permiso, perfil, número de la cuenta, @). Si algo falla, ConnectError."""
    if platform not in official.SCOPES or st.get("p") != platform or not secrets.compare_digest(st.get("s", ""), request.args.get("state", "")):
        raise ConnectError("La conexión ha caducado. Vuelve a intentarlo.")
    if not api_ready(platform):
        raise ConnectError(f"Muy pronto podrás conectar {official.LABELS[platform]}." + (" Mientras tanto, añade tus cuentas con el código en la bio." if clippers_here() else ""), "info")
    if request.args.get("error") or not request.args.get("code"):
        raise ConnectError("No se ha conectado la cuenta: no se dio permiso.", "info")
    try:
        sb = {"slot": st["sb"]} if (st.get("sb") or 1) > 1 else {}
        tk = official.exchange_code(platform, request.args["code"], api_redirect(platform), **sb)
        granted = set((tk.get("scope") or "").replace(",", " ").split())
        if platform == "youtube" and tk.get("scope") and not set(official.SCOPES["youtube"]) <= granted:
            # Google deja desmarcar cada permiso: sin el de YouTube no podemos ver el canal
            note_error("YouTube: no se marcaron todos los permisos", detail=f"concedidos={sorted(granted)}", kind="aviso")
            raise ConnectError("No se ha conectado YouTube: en la pantalla de Google hay que marcar las casillas de YouTube. "
                               "Vuelve a pulsar «Conectar YouTube» y márcalas todas.", "info")
        prof = official.profile(platform, tk["access"])
    except official.ApiError as e:
        log.warning("Fallo conectando %s: %s", platform, e)
        code = note_error(f"Fallo conectando {official.LABELS[platform]}", detail=str(e)[:600], kind="servidor")
        # los fallos que dependen de quien conecta (sin página de Facebook, sin Instagram unido) se le dicen tal cual
        why = str(e) if str(e).startswith("Instagram: ") else ""
        raise ConnectError((why.replace("Instagram: ", "No se ha conectado Instagram: ", 1) if why else
                            f"No hemos podido conectar tu {official.LABELS[platform]}. Inténtalo de nuevo en un rato.")
                           + (f" (código {code})" if code else "")) from e
    ext_id, handle = str(prof.get("id") or tk.get("open_id") or ""), viewcounter.clean_handle(prof.get("handle") or "")
    if not ext_id and platform == "youtube":
        raise ConnectError("Esa cuenta de Google no tiene canal de YouTube. Conecta la cuenta de Google donde está tu canal.", "info")
    if not ext_id:
        raise ConnectError("La red no nos ha dicho qué cuenta es. Inténtalo de nuevo.")
    return tk, prof, ext_id, handle


@app.route("/conectar/<platform>/vuelta")
def api_callback(platform):
    """Vuelta de la red: guardamos el permiso (cifrado) y, si es una cuenta de campaña, queda verificada."""
    if (session.get("api_state") or {}).get("link"):       # la conecta el propio cliente con su enlace: no tiene sesión en la web
        return social_client.came_back(platform, session.pop("api_state"))
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    st = session.pop("api_state", None) or {}
    back = st.get("next") or nets_home()
    try:
        tk, prof, ext_id, handle = api_came_back(platform, st)
    except ConnectError as e:
        flash(e.msg, e.cat)
        return redirect(back)
    camp = db.session.get(Campaign, st["cid"]) if st.get("cid") else None
    if camp and camp.status == DIST_STATUS:          # plan de distribución: las cuentas del cliente entran conectadas
        if not plan_can_connect(camp):
            abort(403)
        found = [api_found(prof, tk)] + api_found_extra(platform, tk.get("extra") or [], {ext_id})
        if len(found) > 1:                           # 26 dic, Mustapha: «una ventana para elegir qué cuentas meter»
            if api_pick_renew(camp, platform, found):
                session["api_pick"] = api_pick_save(camp, platform, found)
            else:
                flash("Todas las cuentas encontradas ya estaban en el plan. Hemos renovado su permiso.", "ok")
            return redirect(back)
        plan_connect(camp, platform, found)
        return redirect(back)
    tok = _store_api_token(platform, ext_id, handle, prof, tk)
    if not tok:
        flash(f"La cuenta @{handle} ya está conectada por otro clipper. Si es tuya, escríbenos." if clippers_here()
              else f"La cuenta @{handle} ya la ha conectado otra persona.", "error")
        return redirect(back)
    # 19 dic, Mustapha: con un perfil de Facebook se conectan TODAS sus páginas (o todos los Instagram unidos a ellas)
    conns = [(tok, handle)]
    for x in tk.get("extra") or []:
        try:
            px = official.profile(platform, x["access"])
        except official.ApiError as e:
            note_error(f"Fallo conectando otra cuenta de {official.LABELS[platform]}", detail=str(e)[:600], kind="aviso")
            continue
        xid, xh = str(px.get("id") or ""), viewcounter.clean_handle(px.get("handle") or "")
        tx = _store_api_token(platform, xid, xh, px, x) if xid and xh else None
        if tx and all(t_.id != tx.id for t_, _ in conns):
            conns.append((tx, xh))
    added = ""
    if camp:                                           # «Añadir cuenta → Conectar»: la cuenta entra en la campaña ya verificada
        member = campaign_member(current_user.id, camp.id)
        mine = CampaignAccount.query.filter_by(campaign_id=camp.id, platform=platform, handle=handle, user_id=current_user.id).first()
        if member and member.status == "aceptada" and not mine:
            problem = campaign_account_problem(camp, platform, handle)
            if problem:
                db.session.commit()
                flash(f"{official.LABELS[platform]} conectado (@{handle}), pero no se ha añadido a la campaña: {problem}", "error")
                return redirect(back)
            db.session.add(CampaignAccount(user_id=current_user.id, campaign_id=camp.id, platform=platform, handle=handle,
                                           status="pendiente"))
            db.session.flush()
            added = f" Cuenta @{handle} añadida y verificada: ya puedes publicar con ella."
    n = 0
    mine_tok = {h_: t_ for t_, h_ in conns}
    for acc_ in CampaignAccount.query.filter_by(user_id=current_user.id, platform=platform).all():
        t_ = mine_tok.get(viewcounter.clean_handle(acc_.handle))
        if t_:                                                       # la cuenta es suya: verificada sin código en la bio
            acc_.bio_verified, acc_.bio_status = True, "Verificada (conectada)"
            if t_.avatar_url:
                acc_.avatar_url = t_.avatar_url
            if acc_.status == "pendiente":
                acc_.status, acc_.decided_at = "aceptada", datetime.utcnow()
                n += 1
    for _, h_ in conns:
        audit("cuenta_conectada", f"{official.LABELS[platform]} @{h_}")
    if len(conns) > 1:
        handle = ", @".join(h_ for _, h_ in conns)
    db.session.commit()
    flash(f"{official.LABELS[platform]} conectado: @{handle}." + (added or (" Cuenta verificada en tu campaña." if n else "")), "ok")
    if clippers_here() and not st.get("next"):   # conectada desde Ajustes: vuelve ahí con «Ver tus vídeos» de esa cuenta ya abierto
        return redirect(url_for("account", abrir=tok.id, _anchor="redes"))
    return redirect(back)


# ---------- Elegir qué cuentas entran en el plan (26 dic, Mustapha: «para que no se meta todo de una») ----------
# Meta da de golpe todas las páginas (o Instagram) del perfil. Se guardan cifradas y aparte hasta que se elige; lo que no se
# elige se borra sin guardar su permiso. La ventana es templates/admin/_api_pick.html y sale en cualquier página del panel.
API_PICK_MIN = 30          # minutos para elegir


def plan_can_connect(camp):
    return bool(camp and camp.status == DIST_STATUS and admin_can("admin_dist")
                and (not camp.private_to or camp.private_to == current_user.id))


def api_found(prof, tk):
    """Una cuenta encontrada al conectar: lo que se enseña y su permiso."""
    return {"id": str(prof.get("id") or tk.get("open_id") or ""), "handle": viewcounter.clean_handle(prof.get("handle") or ""),
            "name": (prof.get("name") or "")[:200], "avatar": (prof.get("avatar") or "")[:1000], "followers": prof.get("followers"),
            "access": tk.get("access") or "", "refresh": tk.get("refresh") or "", "expires_in": tk.get("expires_in"),
            "scope": tk.get("scope") or ""}


def api_found_extra(platform, extra, seen):
    """Las demás cuentas del mismo perfil de Facebook. Se preguntan varias a la vez: un perfil puede tener 50 páginas."""
    def ask(x):
        try:
            return official.profile(platform, x["access"])
        except Exception as e:  # noqa: BLE001 — una página que falla no impide conectar las demás
            return e
    if not extra:
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        profs = list(pool.map(ask, extra))
    out, seen = [], set(seen)
    for x, px in zip(extra, profs):
        if isinstance(px, Exception):
            note_error(f"Fallo conectando otra cuenta de {official.LABELS[platform]}", detail=str(px)[:600], kind="aviso")
            continue
        f = api_found(px, x)
        if f["id"] and f["handle"] and f["id"] not in seen:
            seen.add(f["id"])
            out.append(f)
    return out


def acc_title(name, handle):
    """Cómo se nombra una cuenta: el @, o el nombre si la red solo da un número (páginas de Facebook)."""
    return name if name and (not handle or handle.isdigit()) else f"@{handle}"


def plan_token(platform, f, uid=None):
    """Guarda el permiso de una cuenta. Si la conectó antes otra persona del equipo, vale el suyo; de fuera, None.
    «uid»: la conecta el propio cliente con su enlace y queda a nombre de quien lo creó; vale siempre el permiso nuevo."""
    tok = _store_api_token(platform, f["id"], f["handle"], f, f, uid)
    if tok:
        return tok
    tok = ApiToken.query.filter_by(platform=platform, ext_id=f["id"]).first()
    if not tok or not tok.user or not admin_can("admin_dist", tok.user):
        return None
    if tok.status != "ok" or uid:                    # el suyo ya no vale: se queda con el nuevo
        tok.user_id = uid or current_user.id
        db.session.flush()
        tok = _store_api_token(platform, f["id"], f["handle"], f, f, uid)
    return tok


def api_pick_inside(camp, platform, found):
    """Ids de las encontradas que ya están en el plan y conectadas con la API."""
    inside = {(a.handle or "").lower() for a in CampaignAccount.query.filter_by(campaign_id=camp.id, platform=platform)}
    have = {t.ext_id for t in ApiToken.query.filter(ApiToken.platform == platform, ApiToken.ext_id.in_([f["id"] for f in found]))}
    return {f["id"] for f in found if f["handle"].lower() in inside and f["id"] in have}


def api_pick_renew(camp, platform, found):
    """A las que ya estaban en el plan se les renueva el permiso sin preguntar. Devuelve cuántas quedan por elegir."""
    inside = api_pick_inside(camp, platform, found)
    for f in found:
        if f["id"] in inside:
            plan_token(platform, f)
    db.session.commit()
    return len(found) - len(inside)


def plan_join(camp, platform, items, uid=None):
    """Mete en un plan las cuentas dadas (api_found) ya conectadas y trae sus vídeos de los últimos 30 días.
    Devuelve (las que han entrado, las que ya tenía otra persona de fuera del equipo)."""
    conns, busy = [], []
    for f in items:
        tok = plan_token(platform, f, uid)
        if tok:
            conns.append((tok, f))
        else:
            busy.append(f)
    if not conns:
        db.session.commit()
        return conns, busy
    dist_add_accounts(camp, [(platform, f["handle"]) for _, f in conns], uid)
    db.session.flush()
    for t_, f in conns:                              # nombre y foto de la red (las páginas de Facebook solo tienen un número)
        acc_ = CampaignAccount.query.filter_by(campaign_id=camp.id, platform=platform, handle=f["handle"]).first()
        if acc_:
            if f["name"] and f["name"] != f["handle"]:
                acc_.display_name = f["name"]
            if t_.avatar_url and not acc_.avatar_ok:
                acc_.avatar_url = t_.avatar_url
        audit("cuenta_conectada", f"{official.LABELS[platform]} {acc_title(f['name'], f['handle'])} · plan {camp.artist}" + (" · con su enlace" if uid else ""))
    todo = [(f["handle"], t_.id) for t_, f in conns]
    db.session.commit()
    # 19 dic, Mustapha: al conectar, traer ya los vídeos de los últimos 30 días con sus cifras y la audiencia
    for h_, tid in todo:
        dist_import_start(dist_api_import, camp.id, platform, h_, tid)
    return conns, busy


def plan_connect(camp, platform, items):
    """plan_join desde el panel: además lo cuenta en un aviso."""
    conns, busy = plan_join(camp, platform, items)
    if busy:
        flash("No se ha añadido " + ", ".join(acc_title(f["name"], f["handle"]) for f in busy) +
              ": ya está conectada por otra persona de fuera del equipo.", "error")
    if not conns:
        return
    names = ", ".join(acc_title(f["name"], f["handle"]) for _, f in conns)
    flash(f"{official.LABELS[platform]} conectado con la API: {names} "
          f"{'añadida' if len(conns) == 1 else f'añadidas ({len(conns)} cuentas)'} a {camp.artist}. "
          f"Estamos trayendo sus vídeos de los últimos {DIST_IMPORT_DAYS} días: recarga en un minuto.", "ok")


def api_pick_clean(now=None):
    """Borra las elecciones que se quedaron sin contestar (llevan permisos cifrados)."""
    limit = ((now or datetime.utcnow()) - timedelta(minutes=API_PICK_MIN)).isoformat()
    for row in Setting.query.filter(Setting.key.like("api_pick:%")).all():
        try:
            old = json.loads(row.value).get("at", "") < limit
        except (ValueError, AttributeError):
            old = True
        if old:
            db.session.delete(row)
    db.session.commit()


def api_pick_save(camp, platform, found):
    api_pick_clean()
    api_pick_drop()
    key = secrets.token_urlsafe(16)
    set_setting(f"api_pick:{key}", json.dumps({"uid": current_user.id, "cid": camp.id, "p": platform,
                                               "at": datetime.utcnow().isoformat(), "enc": enc(json.dumps(found))}))
    return key


def api_pick_drop():
    key = session.pop("api_pick", None)
    if key:
        Setting.query.filter_by(key=f"api_pick:{key}").delete()
        g.get("_memo", {}).pop("settings", None)
        db.session.commit()


def api_pick_load():
    """(plan, red, cuentas) de la elección pendiente de quien mira, o None."""
    key = session.get("api_pick")
    if not key or not current_user.is_authenticated:
        return None
    try:
        d = json.loads(get_setting(f"api_pick:{key}") or "{}")
    except ValueError:
        d = {}
    fresh = d.get("at", "") >= (datetime.utcnow() - timedelta(minutes=API_PICK_MIN)).isoformat()
    camp = db.session.get(Campaign, d["cid"]) if d.get("uid") == current_user.id and fresh else None
    if not plan_can_connect(camp):
        api_pick_drop()
        return None
    try:
        return camp, d["p"], json.loads(dec(d["enc"]) or "[]")
    except ValueError:
        return None


def api_pick_view():
    """Lo que enseña la ventana (nunca los permisos). Las que ya están en el plan con API salen fijas."""
    got = api_pick_load()
    if not got:
        return None
    camp, platform, found = got
    inside = {(a.handle or "").lower() for a in CampaignAccount.query.filter_by(campaign_id=camp.id, platform=platform)}
    with_api, rows = api_pick_inside(camp, platform, found), []
    for f in found:
        state = "api" if f["id"] in with_api else ("normal" if f["handle"].lower() in inside else "nueva")
        rows.append({"id": f["id"], "handle": "" if f["handle"].isdigit() else f["handle"], "name": f["name"] or f["handle"],
                     "avatar": f["avatar"] if (f["avatar"] or "").startswith("https://") else "", "followers": f["followers"],
                     "state": state})
    rows.sort(key=lambda r: (r["state"] == "api", r["name"].lower()))
    return {"camp": camp, "platform": platform, "rows": rows, "free": sum(r["state"] != "api" for r in rows)}


@app.route("/admin/elegir-cuentas", methods=["POST"])
@login_required
def api_pick_done():
    """Respuesta de la ventana: entran solo las marcadas. Cancelar borra todo sin guardar nada."""
    got = api_pick_load()
    if not got:
        api_pick_drop()
        if not admin_can("admin_dist"):
            abort(404)
        if request.form.get("act") != "cancelar":
            flash("La elección de cuentas ha caducado. Vuelve a pulsar «Conectar».", "info")
        return redirect(url_for("admin_dists"))
    camp, platform, found = got
    back = safe_next(request.form.get("next", "")) if request.form.get("next") else url_for("admin_dist", did=camp.id)
    if request.form.get("act") == "cancelar":
        api_pick_drop()
        flash("No se ha añadido ninguna cuenta.", "info")
        return redirect(back)
    ids = set(request.form.getlist("acc"))
    chosen = [f for f in found if f["id"] in ids]
    if not chosen:
        flash("Marca al menos una cuenta.", "info")
        return redirect(back)
    plan_connect(camp, platform, chosen)
    api_pick_drop()
    return redirect(back)


def _store_api_token(platform, ext_id, handle, prof, tk, uid=None):
    """Guarda (cifrado) el permiso de una cuenta conectada. None si esa cuenta ya la conectó otra persona."""
    uid = uid or current_user.id
    tok = ApiToken.query.filter_by(platform=platform, ext_id=ext_id).first()
    if tok and tok.user_id != uid:
        return None
    if not tok:
        tok = ApiToken(user_id=uid, platform=platform, ext_id=ext_id)
        db.session.add(tok)
    tok.handle, tok.avatar_url = handle, (prof.get("avatar") or "")[:1000]
    tok.access_enc, tok.status, tok.error = enc(tk["access"]), "ok", ""
    if tk.get("scope"):
        tok.scopes = tk["scope"][:2000]
    if tk.get("refresh"):
        tok.refresh_enc = enc(tk["refresh"])
    tok.expires_at = datetime.utcnow() + timedelta(seconds=int(tk.get("expires_in") or 3600))
    db.session.flush()
    return tok


@app.route("/cuenta/red/<int:tid>/videos")
@login_required
def net_videos(tid):
    """«Tus vídeos» bajo una cuenta conectada (Ajustes → Redes conectadas): sus últimos vídeos con vistas y la audiencia
    de la cuenta, leídos al momento con la API oficial. Así el clipper ve que leemos bien su cuenta (y es lo que
    enseña el vídeo de demostración que piden Google, TikTok y Meta para aprobar los permisos)."""
    tok = db.session.get(ApiToken, tid)
    if not tok or tok.user_id != current_user.id:
        abort(404)
    vids, aud, info, error = [], {}, {}, ""
    if tok.status != "ok":
        error = "Hay que volver a conectar esta cuenta."
    else:
        try:
            access = api_access(tok)
            vids = sorted(official.videos(tok.platform, access, tok.handle, limit=6),
                          key=lambda v: v.get("posted_at") or datetime.min, reverse=True)[:6]
            aud = official.audience(tok.platform, access, ()).get("account") or {}
            info = official.account_info(tok.platform, access)
        except official.ApiError as e:
            api_failed(tok, e)
            error = f"No hemos podido leer tu {official.LABELS[tok.platform]} ahora mismo. Prueba en un rato."
    countries = [(COUNTRIES.get(k, k), v) for k, v in list((aud.get("country") or {}).items())[:4]]
    gender = [({"female": "Mujeres", "male": "Hombres"}.get(k, "Otro"), v) for k, v in (aud.get("gender") or {}).items() if v]
    ages = [(k.replace("-", "–"), v) for k, v in (aud.get("age") or {}).items() if v]
    if info and not (info.get("link") or "").startswith("https://"):
        info["link"] = ""
    return render_template("_net_videos.html", tok=tok, vids=vids, info=info, error=error, countries=countries, gender=gender, ages=ages,
                           label=official.LABELS[tok.platform])


# ---------------------------------------------------------------- todo lo que se sabe de un clip (desplegable, 28 dic)
# 28 dic, Mustapha: «un desplegable con toda la información de cada clip, una gráfica de cómo ha ido creciendo y toda la
# información que puedas». Sale en la ficha del cliente, en la de cada clipper y en Mis clips; se carga al abrirlo.
CLIP_DETAIL = (("views", "Visitas"), ("likes", "Me gusta"), ("comments", "Comentarios"), ("shares", "Compartidos"))
YT_SOURCES = {"SHORTS": "Pantalla de Shorts", "YT_SEARCH": "Búsqueda de YouTube", "RELATED_VIDEO": "Vídeos sugeridos", "SUBSCRIBER": "Inicio y suscripciones",
              "YT_CHANNEL": "Página del canal", "EXT_URL": "Webs y apps de fuera", "NOTIFICATION": "Notificaciones", "PLAYLIST": "Listas de reproducción",
              "HASHTAGS": "Hashtags", "SOUND_PAGE": "Página del sonido", "ADVERTISING": "Anuncios", "END_SCREEN": "Pantallas finales",
              "NO_LINK_OTHER": "Directo o sin saber", "NO_LINK_EMBEDDED": "Insertado en otra web", "YT_OTHER_PAGE": "Otras páginas de YouTube"}


def clip_or_404(sid):
    """El clip, si quien mira puede ver sus datos: en un plan, quien entra en la ficha del cliente; en una campaña, su dueño
    y quien puede abrir la ficha de los clippers. Para los demás no existe."""
    sub = db.session.get(Submission, sid)
    camp = sub.campaign if sub else None
    if not camp or (camp.private_to and camp.private_to != current_user.id):
        abort(404)
    ok = admin_can("admin_dist") if camp.status == DIST_STATUS else (sub.user_id == current_user.id or admin_can("admin_clipper"))
    if not ok:
        abort(404)
    return sub, camp


def clip_token(sub):
    """La conexión de la cuenta del clip, si quien mira puede ver lo que da: un clipper, solo las cuentas que conectó él."""
    tok = api_token_for(sub.platform, sub.author or "") if api_mode() != "off" else None
    return tok if tok and (tok.user_id == current_user.id or admin_can("admin_dist") or admin_can("admin_clipper")) else None


def clip_next_read(sub, camp, now=None):
    """(cuándo toca leerlo otra vez en UTC, por qué no toca más). Uno de los dos va vacío."""
    now = now or datetime.utcnow()
    if is_fake(sub):
        return None, "Clip de ejemplo"
    if sub.status == "rechazado":
        return None, "Rechazado: ya no se lee"
    if camp.status not in ("activa", DIST_STATUS) or (camp.status != DIST_STATUS and camp.exhausted):
        return None, "La campaña ha terminado"
    nxt = next_scan_utc(now)
    if not nxt:
        return None, ""
    if api_mode() != "off" and api_token_for(sub.platform, sub.author or ""):      # cuenta conectada: todos los días
        return nxt, ""
    for _ in range(READ_STALLED_MAX + 1):
        if read_due(sub, nxt):
            return nxt, ""
        nxt += timedelta(days=1)
    return None, f"Tiene más de {READ_STOP_DAYS} días: ya no se lee"


def _day_es(d, year=False):
    return f"{d.day} {MESES_ES[d.month - 1]}" + (f" {d.year}" if year else "")


@app.template_filter("cuando")
def cuando(dt):
    """Una fecha guardada en UTC, corta y en hora de España: «27 dic, 03:04» (con el año si no es este)."""
    d = _local(dt)
    return f"{_day_es(d, d.year != _local().year)}, {d:%H:%M}"


def _tip_num(v):
    return num(round(v)) if v >= 10 or v == int(v) else f"{v:.1f}".replace(".", ",")


def clip_charts(pts, min_views=0, names=CLIP_DETAIL):
    """Las gráficas del desplegable: por métrica, la acumulada («a») y la diaria («d»), ya con sus trazos y avisos."""
    marks, dashed, out = clipdata.labels(len(pts), 4 if len(pts) > 8 else 5), [p["avg"] for p in pts], {}
    same = len(pts) == 2 and pts[0]["d"] == pts[1]["d"]            # publicado y leído el mismo día
    for key, name in names:
        both = {}
        for mode, field in (("a", "acc"), ("d", "day")):
            vals = [p[field][key] for p in pts]
            peak = max(vals)
            line = min_views if key == "views" and mode == "a" and min_views and min_views <= max(peak, 1) * 4 else 0
            top = clipdata.nice_top(max(peak, line))
            cols = []
            for i, p in enumerate(pts):
                when = _day_es(p["d"]) if p["d"] == p["e"] else f"{_day_es(p['d'])} – {_day_es(p['e'])}"
                if p.get("zero"):
                    when, tip = f"{when} · se publica", [[name, "0", "#3566f0"]]
                elif mode == "a":
                    tip = [[name, num(round(vals[i])), "#3566f0"]] if p["read"] else [["Sin datos nuevos este día", "", "#aab2c0"]]
                    if p["read"] and p["day"][key] and not p["avg"]:
                        tip.append(["Sube", f"+{num(round(p['day'][key]))}", "#aab2c0"])
                elif p["avg"]:
                    tip = [[f"{name} al día", f"≈ {_tip_num(vals[i])}", "#3566f0"]]
                    if p.get("from"):
                        tip.append([f"Media del {_day_es(p['from'])} al {_day_es(p['to'])}", "", "#aab2c0"])
                else:
                    tip = [[name, f"+{num(round(vals[i]))}", "#3566f0"]]
                cols.append({"when": when, "tip": tip, "label": ("Publicado", "Ahora")[i] if same else _day_es(p["e"]) if i in marks else ""})
            both[mode] = {**clipdata.paths(vals, dashed, top), "cols": cols, "ticks": [top * i // 4 for i in range(4, -1, -1)],
                          "min": round(line / top * 100, 2) if line else 0}
        out[key] = both
    return out


def clip_info(sub, camp):
    """Todo lo que se sabe de un clip: crecimiento, lecturas, puesto, dinero (si la campaña paga) y avisos."""
    dist, now = camp.status == DIST_STATUS, datetime.utcnow()
    seen = "visitas" if dist else "vistas"
    names = tuple((k, seen.capitalize() if k == "views" else n) for k, n in CLIP_DETAIL)
    snaps = ViewSnapshot.query.filter_by(submission_id=sub.id).order_by(ViewSnapshot.taken_at, ViewSnapshot.id).all()
    born = sub.posted_at or sub.created_at or now
    cur = {k: getattr(sub, k) or 0 for k, _ in names}
    low = 0 if dist else camp.min_views_for(sub.platform)
    pts = clipdata.growth(_local(born).date(), [(_local(x.taken_at).date(), {k: getattr(x, k) for k, _ in names}) for x in snaps],
                          cur, _local(sub.checked_at).date() if sub.checked_at else None)
    # lecturas, de la más nueva a la más vieja, con lo que subió cada una desde la anterior
    reads, prev = [], 0
    for x in snaps:
        reads.append({"at": x.taken_at, "day": _day_es(_local(x.taken_at)), "views": x.views or 0, "up": (x.views or 0) - prev, "likes": x.likes or 0, "comments": x.comments or 0})
        prev = x.views or 0
    best = max(reads[1:], key=lambda r: r["up"], default=None)
    days = max(1.0, ((sub.checked_at or now) - born).total_seconds() / 86400)
    v = cur["views"]
    # frente a los demás: en un plan, contra los vídeos del plan; en una campaña, contra los del propio clipper
    peers = Submission.query.filter(Submission.campaign_id == camp.id, Submission.status != "rechazado")
    if not dist:
        peers = peers.filter(Submission.user_id == sub.user_id)
    total = peers.count()
    rank = peers.filter(Submission.views > v).count() + 1
    n_acc, avg_acc = (peers.filter(Submission.platform == sub.platform, db.func.lower(Submission.author) == (sub.author or "").lower(), Submission.id != sub.id)
                      .with_entities(db.func.count(Submission.id), db.func.avg(Submission.views)).one())
    nxt, stop = clip_next_read(sub, camp, now)
    a, b = (snaps[-2] if len(snaps) > 1 else None), (snaps[-1] if snaps else None)      # lo que trajo la última lectura
    grow = {k: max(0, (getattr(b, k) or 0) - (getattr(a, k) or 0)) if a and b else 0 for k, _ in names}
    D = {"dist": dist, "seen": seen, "born": born, "added": sub.created_at,
         "has": bool(snaps or v),
         "metrics": [{"key": k, "label": n, "short": {"comments": "Coment.", "shares": "Compart."}.get(k), "total": cur[k], "up": grow[k]} for k, n in names if k == "views" or cur[k] or k != "shares"],
         "checked": sub.checked_at or (snaps[-1].taken_at if snaps else None), "next": nxt, "stop": stop,
         "reads": reads[::-1], "gaps": any(p["avg"] for p in pts), "best": best if best and best["up"] > 0 else None,
         "rate": round((cur["likes"] + cur["comments"] + cur["shares"]) * 100 / v, 1) if v else None, "per_day": round(v / days),
         "rank": rank if v and sub.status != "rechazado" and total > 1 else None, "of": total,
         "vs": round(v / float(avg_acc), 1) if v and n_acc and avg_acc else None, "avg_acc": round(float(avg_acc or 0)), "money": None}
    D["charts"] = clip_charts(pts, low, tuple((m["key"], m["label"]) for m in D["metrics"]))
    if not dist:
        worth, top = raw_earning(sub, camp), camp.max_for(sub.platform)
        goal = low if v < low else (int(math.ceil(top * 1_000_000 / camp.rate_for(sub.platform))) if top and camp.rate_for(sub.platform) else 0)
        D["money"] = {"earned": float(sub.earned or 0) if sub.status == "aprobado" else 0.0, "worth": worth, "rate": camp.rate_for(sub.platform),
                      "min": camp.min_for(sub.platform), "min_views": low, "max": top, "left": max(0, low - v),
                      "goal": goal, "pct": min(100, round(v * 100 / goal, 1)) if goal else None, "to_min": v < low}
    return D


@app.route("/clip/<int:sid>/datos")
@login_required
def clip_data(sid):
    """El desplegable de un clip (turbo-frame que se carga al abrirlo). Solo mira lo que ya está guardado: no gasta nada."""
    sub, camp = clip_or_404(sid)
    tok = clip_token(sub)
    return render_template("_clip_data.html", s=sub, camp=camp, d=clip_info(sub, camp), has_api=bool(tok),
                           net=PLATFORMS.get(sub.platform, sub.platform))


@app.route("/clip/<int:sid>/red")
@login_required
def clip_net(sid):
    """La segunda parte del desplegable: lo que solo sabe la red (alcance, guardados, retención…), leído al momento con la
    API oficial de la cuenta conectada. Es gratis y se guarda 10 minutos. Si falla no se toca la conexión de la cuenta:
    puede ser solo que falte ese permiso, y de avisar de una cuenta caída ya se encarga la lectura diaria."""
    sub, camp = clip_or_404(sid)
    tok = clip_token(sub)
    x = {}
    if tok and sub.platform != "tiktok" and not is_fake(sub):
        vid, plat = vid_of(sub.video_key), sub.platform

        def read():
            try:
                return official.video_extra(plat, api_access(tok), vid)
            except (official.ApiError, requests.RequestException) as e:
                log.warning("Sin datos extra del clip %s (%s): %s", sid, plat, str(e)[:200])
                return {}
        x = ttl_cache(f"clipx:{sid}", 600, read)
    curve = [(a, b) for a, b in x.get("retention") or [] if 0 <= a <= 100]
    ret = None
    if len(curve) > 2:
        top = max(100, int(-(-max(b for _, b in curve) // 20) * 20))
        half = min(curve, key=lambda r: abs(r[0] - 50))[1]
        at = {0: "Empieza", min(range(len(curve)), key=lambda i: abs(curve[i][0] - 50)): "Mitad", len(curve) - 1: "Acaba"}
        ret = {**clipdata.paths([b for _, b in curve], [False] * len(curve), top), "top": top, "half": round(half), "end": round(curve[-1][1]),
               "cols": [{"when": f"En el {round(a)} % del vídeo", "tip": [["Siguen viéndolo", f"{round(b)} %", "#3566f0"]], "label": at.get(i, "")}
                        for i, (a, b) in enumerate(curve)]}
    tot = sum(n for _, n in x.get("sources") or []) or 0
    src = [(YT_SOURCES.get(k, "Otros sitios"), n, round(n * 100 / tot)) for k, n in (x.get("sources") or [])[:6] if n] if tot else []
    aud = AudienceStat.query.filter_by(submission_id=sub.id).first()
    aud = json.loads(aud.data or "{}") if aud and not aud.demo else {}
    who = {"country": [(COUNTRIES.get(k, k), round(p)) for k, p in sorted((aud.get("country") or {}).items(), key=lambda kv: -kv[1])[:5]],
           "age": [(k.replace("-", "–"), round(p)) for k, p in sorted((aud.get("age") or {}).items()) if p >= 1],
           "gender": [({"female": "Mujeres", "male": "Hombres"}.get(k, "Otro"), round(p)) for k, p in (aud.get("gender") or {}).items() if p >= 1]}
    return render_template("_clip_net.html", s=sub, x=x, ret=ret, src=src, who=who, has_api=bool(tok), net=official.LABELS.get(sub.platform, sub.platform),
                           each=round((sub.views or 0) / x["reach"], 1) if x.get("reach") else None)


def nets_home(platform=None):
    """A dónde se vuelve después de conectar o desconectar una cuenta: Ajustes del panel (la lista de esa red) o, a quien no
    abre los Ajustes, su primera pantalla. Con la web de los clippers, sus Ajustes de usuario."""
    if clippers_here():
        return url_for("account", _anchor="redes")
    if not admin_can("admin_settings"):
        return staff_home_url()
    return url_for("admin_settings", red=platform, _anchor=f"red-{platform}" if platform else None)


def drop_token(tok, how=""):
    """Desconecta una cuenta: se borran su permiso y los datos de su audiencia."""
    AudienceStat.query.filter_by(platform=tok.platform, handle=tok.handle, submission_id=None).delete()
    audit("cuenta_desconectada", f"{official.LABELS[tok.platform]} @{tok.handle}{how}")
    clipper_posts.forget(tok)
    db.session.delete(tok)
    db.session.commit()


@app.route("/desconectar/<int:tid>", methods=["POST"])
@login_required
def api_disconnect(tid):
    tok = db.session.get(ApiToken, tid)
    if not tok or (tok.user_id != current_user.id and not current_user.is_admin):
        abort(404)
    platform = tok.platform
    drop_token(tok)
    flash("Cuenta desconectada. Sus datos de audiencia se han borrado; " + ("no se leerá nada de ella hasta que la vuelvas a conectar."
          if api_mode() == "solo" and not clippers_here() else "seguimos contando sus vistas como antes."), "ok")
    return redirect(nets_home(platform))


@app.route("/eliminar-datos")
def data_deletion_page():
    """Página pública que piden Meta, TikTok y Google: cómo borrar tus datos."""
    return render_template("data_deletion.html", code=request.args.get("codigo", ""))


@app.route("/meta/borrar-datos", methods=["POST"])
def meta_data_deletion():
    """Petición de Meta para borrar los datos de una cuenta de Instagram (signed_request firmado con la clave de la app)."""
    import hashlib
    import hmac
    raw = request.form.get("signed_request", "")
    try:
        sig_b64, payload_b64 = raw.split(".", 1)
        pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
        sig = base64.urlsafe_b64decode(pad(sig_b64))
        payload = json.loads(base64.urlsafe_b64decode(pad(payload_b64)))
        good = hmac.new(official.INSTAGRAM_APP_SECRET.encode(), payload_b64.encode(), hashlib.sha256).digest()
        if not official.INSTAGRAM_APP_SECRET or not hmac.compare_digest(sig, good):
            abort(400)
    except (ValueError, TypeError):
        abort(400)
    uid = str(payload.get("user_id", ""))
    code = secrets.token_hex(8)
    for tok in ApiToken.query.filter_by(platform="instagram", ext_id=uid).all():
        AudienceStat.query.filter_by(platform="instagram", handle=tok.handle).delete()
        db.session.delete(tok)
    audit("datos_borrados_meta", f"instagram {uid} · {code}")
    db.session.commit()
    return {"url": (BASE_URL or request.host_url.rstrip("/")) + url_for("data_deletion_page", codigo=code), "confirmation_code": code}


@app.route("/invitacion/<token>")
@login_required
def use_invite(token):
    """Enlace de invitación de un solo uso: entras directo en la campaña, ya aceptado."""
    inv = Invite.query.filter_by(token=token).first()
    if not inv or not inv.campaign or inv.campaign.status == "finalizada":
        flash("Este enlace de invitación no existe o la campaña ya terminó.", "error")
        return redirect(url_for("campaigns_page"))
    camp = inv.campaign
    if inv.used_by and inv.used_by != current_user.id:
        flash("Este enlace de invitación ya se ha usado. Cada enlace sirve para una sola persona: pide uno nuevo al equipo.", "error")
        return redirect(url_for("campaign", cid=camp.id))
    if current_user.is_admin:
        flash("Este enlace es para clippers. Como equipo ya puedes ver la campaña.", "info")
        return redirect(url_for("campaign", cid=camp.id))
    m = campaign_member(current_user.id, camp.id)
    if m and m.status == "aceptada":
        flash(f"Ya estás dentro de «{camp.song}».", "info")
        return redirect(url_for("campaign", cid=camp.id))
    if not inv.used_by:
        inv.used_by, inv.used_at = current_user.id, datetime.utcnow()
    if m:
        m.status, m.decided_at = "aceptada", datetime.utcnow()
    else:
        db.session.add(CampaignMember(user_id=current_user.id, campaign_id=camp.id, status="aceptada", decided_at=datetime.utcnow()))
    audit("invitacion_usada", f"«{camp.song}» · {current_user.email}")
    db.session.commit()
    flash(f"¡Bienvenido a «{camp.song}»! Ahora añade la cuenta con la que vas a publicar y verifícala.", "ok")
    return redirect(url_for("campaign", cid=camp.id))


@app.route("/admin/campana/<int:cid>/invitaciones", methods=["POST"])
@staff_required(lambda kw: kw.get("cid"))
def admin_invites(cid):
    """Crear o borrar enlaces de invitación de un solo uso."""
    camp = db.session.get(Campaign, cid) or abort(404)
    act = request.form.get("act", "")
    if act == "crear":
        n = max(1, min(request.form.get("n", type=int) or 1, 50))
        note = " ".join((request.form.get("note") or "").split())[:120]
        for _ in range(n):
            db.session.add(Invite(campaign_id=cid, token=secrets.token_urlsafe(12), note=note, created_by=current_user.id))
        audit("invitaciones_creadas", f"«{camp.song}» · {n}")
        flash(f"{n} {'enlace creado' if n == 1 else 'enlaces creados'}. Cada uno sirve para una sola persona.", "ok")
    elif act == "borrar":
        inv = db.session.get(Invite, request.form.get("id", type=int) or 0)
        if not inv or inv.campaign_id != cid:
            abort(404)
        db.session.delete(inv)
        flash("Enlace borrado: ya no sirve.", "ok")
    else:
        abort(400)
    db.session.commit()
    return redirect(url_for("admin_campaign_requests", cid=cid, _anchor="invitaciones"))


@app.route("/modero")
@login_required
def modero():
    """Panel «Modero»: todas las campañas que modera esta persona, con lo pendiente de cada una."""
    rows = CampaignMod.query.filter_by(user_id=current_user.id).all()
    if not rows:
        abort(404)
    pend = pending_by_campaign()
    items = []
    for r in rows:
        if not r.campaign:
            continue
        ps = mod_perms(current_user, r.campaign_id)
        pd = pend.get(r.campaign_id, {})
        links = [(perm, label, ep, n) for perm, label, ep, n in (
            ("revisar", "Revisar clips", "admin_campaign_review", pd.get("clips", 0)),
            ("solicitudes", "Solicitudes", "admin_campaign_requests", pd.get("requests", 0) + pd.get("accounts", 0)),
            ("soporte", "Soporte", "admin_campaign_support", pd.get("support", 0)),
            ("canales", "Canales", "admin_campaign_channels", 0),
            ("estadisticas", "Estadísticas", "admin_campaign", 0),
            ("clippers", "Clippers", "admin_campaign_clippers", 0),
            ("editar", "Ajustes", "admin_campaign_form", 0)) if perm in ps]
        items.append({"camp": r.campaign, "links": links, "todo": sum(n for *_x, n in links)})
    items.sort(key=lambda it: (-it["todo"], it["camp"].song.lower()))
    week = datetime.utcnow() - timedelta(days=7)
    acts = dict(db.session.query(AuditLog.action, db.func.count(AuditLog.id))
                .filter(AuditLog.admin_id == current_user.id, AuditLog.created_at >= week).group_by(AuditLog.action).all())
    mine = {"clips": acts.get("clip_aprobado", 0) + acts.get("clip_rechazado", 0),
            "requests": acts.get("clipper_aceptado", 0) + acts.get("clipper_rechazado", 0)}
    return render_template("modero.html", items=items, mine=mine)


@app.route("/campana/<int:cid>/soporte", methods=["POST"])
@login_required
def campaign_support_send(cid):
    """El clipper escribe al equipo de la campaña."""
    camp = db.session.get(Campaign, cid) or abort(404)
    if current_user.is_admin or not is_campaign_member(current_user, camp):
        abort(403)
    body = (request.form.get("body") or "").strip()[:2000]
    if body:
        recent = CampMessage.query.filter(CampMessage.user_id == current_user.id,
                                          CampMessage.created_at >= datetime.utcnow() - timedelta(minutes=10)).count()
        if recent >= 20:
            flash("Has escrito muchos mensajes seguidos. Espera un poco.", "error")
        else:
            db.session.add(CampMessage(campaign_id=cid, user_id=current_user.id, sender_id=current_user.id, body=body,
                                       read_by_user=True))
            for m_ in CampaignMod.query.filter_by(campaign_id=cid).all():
                if m_.user_id != current_user.id and "soporte" in m_.perm_set:
                    notify_user(m_.user_id, "mensaje", f"Soporte de {camp.song}: {current_user.name}", body[:200],
                                url_for("admin_campaign_support", cid=cid, u=current_user.id), camp_id=cid)
            notify_phone(f"Soporte {camp.song}", f"{current_user.name}: {body[:200]}",
                         url_for("admin_campaign_support", cid=cid, u=current_user.id))
            db.session.commit()
    return redirect(url_for("campaign", cid=cid, soporte=1, _anchor="fin"))


@app.route("/admin/campana/<int:cid>/soporte", methods=["GET", "POST"])
@staff_required(lambda kw: kw.get("cid"))
def admin_campaign_support(cid):
    """Bandeja de soporte de la campaña: la ven y responden los admins y los mods de esa campaña."""
    camp = db.session.get(Campaign, cid) or abort(404)
    uid = request.values.get("u", type=int)
    if request.method == "POST":
        body = (request.form.get("body") or "").strip()[:2000]
        u = db.session.get(User, uid or 0)
        if not u or not CampMessage.query.filter_by(campaign_id=cid, user_id=u.id).first():
            abort(404)
        if body:
            db.session.add(CampMessage(campaign_id=cid, user_id=u.id, sender_id=current_user.id, from_staff=True, body=body,
                                       read_by_staff=True))
            CampMessage.query.filter_by(campaign_id=cid, user_id=u.id, from_staff=False).update({"read_by_staff": True})
            notify_user(u.id, "mensaje", f"Respuesta del equipo · {camp.song}", body[:200],
                        url_for("campaign", cid=cid, soporte=1), camp_id=cid)
            db.session.commit()
        return redirect(url_for("admin_campaign_support", cid=cid, u=u.id, _anchor="fin"))
    rows = CampMessage.query.filter_by(campaign_id=cid).order_by(CampMessage.created_at.desc()).all()
    threads, seen = [], set()
    for m_ in rows:
        if m_.user_id in seen:
            continue
        seen.add(m_.user_id)
        unread = sum(1 for x in rows if x.user_id == m_.user_id and not x.from_staff and not x.read_by_staff)
        threads.append({"user": m_.user, "last": m_, "unread": unread})
    msgs, who = [], None
    if uid:
        who = db.session.get(User, uid)
        msgs = sorted((m_ for m_ in rows if m_.user_id == uid), key=lambda m_: m_.created_at)
        if any(not m_.from_staff and not m_.read_by_staff for m_ in msgs):
            CampMessage.query.filter_by(campaign_id=cid, user_id=uid, from_staff=False).update({"read_by_staff": True})
            db.session.commit()
    return render_template("admin/camp_support.html", camp=camp, threads=threads, msgs=msgs, who=who,
                           mod_ids=campaign_mod_ids(cid), pend=pending_by_campaign().get(cid, {}), sec="soporte")


@app.route("/admin/campana/<int:cid>/mods", methods=["POST"])
@admin_required
def admin_campaign_mods(cid):
    """Añadir o quitar moderadores de una campaña (por clipper de la lista o por correo)."""
    camp = db.session.get(Campaign, cid) or abort(404)
    act = request.form.get("act", "")
    uid = request.form.get("uid", type=int)
    email = (request.form.get("email") or "").strip().lower()
    u = db.session.get(User, uid) if uid else (User.query.filter(db.func.lower(User.email) == email).first() if email else None)
    if not u:
        flash("No hay ningún usuario con ese correo. Tiene que haberse registrado antes.", "error")
        return redirect(url_for("admin_mods"))
    row = CampaignMod.query.filter_by(campaign_id=cid, user_id=u.id).first()
    if act == "quitar":
        if row:
            db.session.delete(row)
            audit("mod_quitado", f"{u.email} · «{camp.song}»")
            flash(f"{u.name} ya no es mod de «{camp.song}».", "ok")
    else:
        if u.is_admin:
            flash(f"{u.name} ya es del equipo: puede hacerlo todo.", "info")
        elif u.is_banned:
            flash("No puedes hacer mod a un usuario bloqueado.", "error")
        elif not row:
            db.session.add(CampaignMod(campaign_id=cid, user_id=u.id))
            notify_user(u.id, "mod", f"Ahora eres mod de {camp.song}",
                        "Puedes publicar en los canales, moderar comentarios, revisar clips y aceptar solicitudes.",
                        url_for("admin_campaign_review", cid=cid), camp_id=cid)
            audit("mod_añadido", f"{u.email} · «{camp.song}»")
            flash(f"{u.name} es ahora mod de «{camp.song}».", "ok")
    db.session.commit()
    return redirect(url_for("admin_mods"))


REVIEW_SLA_HOURS = int(os.environ.get("REVIEW_SLA_HOURS", "48"))   # a partir de aquí un clip sale como «atrasado»
REVIEW_FILTERS = {"todos": ("Todos", "grid"), "atrasados": ("Atrasados", "clock"), "avisos": ("Con avisos", "flag"),
                  "tiktok": ("TikTok", "tiktok"), "instagram": ("Instagram", "instagram"),
                  "youtube": ("YouTube", "youtube"), "facebook": ("Facebook", "facebook")}


def waiting_hours(sub):
    since = sub.appeal_at if sub.appeal_status == "pendiente" else (sub.review_since or sub.created_at)
    return (datetime.utcnow() - since).total_seconds() / 3600


def clip_series(subs, days=30):
    """Vistas, me gusta, comentarios y compartidos de cada clip, día a día (acumulado), para la gráfica de la revisión."""
    if not subs:
        return {}
    snaps = {}
    for sn in (ViewSnapshot.query.filter(ViewSnapshot.submission_id.in_([x.id for x in subs]))
               .order_by(ViewSnapshot.taken_at).all()):
        snaps.setdefault(sn.submission_id, []).append(sn)
    today = datetime.utcnow().date()
    out = {}
    for s_ in subs:
        start = max(s_.created_at.date(), today - timedelta(days=days - 1))
        n = (today - start).days + 1
        cur = {"views": s_.views or 0, "likes": s_.likes or 0, "comments": s_.comments or 0, "shares": s_.shares or 0}
        ser = {m: [0] * n for m in cur}
        pts = [(sn.taken_at.date(), sn) for sn in snaps.get(s_.id, [])]
        j, last = 0, {m: 0 for m in cur}
        for i in range(n):
            d = start + timedelta(days=i)
            while j < len(pts) and pts[j][0] <= d:
                sn = pts[j][1]
                last = {"views": sn.views or 0, "likes": sn.likes or 0, "comments": sn.comments or 0, "shares": sn.shares or 0}
                j += 1
            for m in cur:
                ser[m][i] = last[m] if i < n - 1 else cur[m]
        out[s_.id] = {"labels": [(start + timedelta(days=i)).isoformat() for i in range(n)], **ser}
    return out


def clip_growth(subs, hours=24):
    """Lo que ha subido cada clip en las últimas 24 horas (vistas, me gusta, comentarios y compartidos)."""
    out = {s_.id: {"views": 0, "likes": 0, "comments": 0, "shares": 0} for s_ in subs}
    if not subs:
        return out
    since = datetime.utcnow() - timedelta(hours=hours)
    before = {}
    for sn in (ViewSnapshot.query.filter(ViewSnapshot.submission_id.in_([x.id for x in subs]), ViewSnapshot.taken_at <= since)
               .order_by(ViewSnapshot.taken_at).all()):
        before[sn.submission_id] = sn                     # la última lectura de hace más de 24 h
    for s_ in subs:
        old = before.get(s_.id)
        if s_.created_at > since and not old:            # clip de hoy: todo lo que tiene es de las últimas 24 h
            base = {"views": 0, "likes": 0, "comments": 0, "shares": 0}
        elif old:
            base = {"views": old.views or 0, "likes": old.likes or 0, "comments": old.comments or 0, "shares": old.shares or 0}
        else:
            continue
        for m in base:
            out[s_.id][m] = max(0, (getattr(s_, m) or 0) - base[m])
    return out


def bot_check(sub):
    """Texto de la línea «Detección de bots» de cada clip, a partir de sus avisos y su interacción."""
    v = sub.views or 0
    if "subida_rapida" in sub.flag_list:
        return "alerta", "Subida de vistas muy rápida en pocas horas: revisa que no sean vistas compradas."
    if "pocos_likes" in sub.flag_list:
        return "alerta", "Los me gusta no han ido acordes con las visualizaciones: posible actividad de bots."
    if "cuenta_de_otro" in sub.flag_list:
        return "alerta", "El vídeo es de una cuenta vinculada a otro clipper."
    if v >= 5000 and sub.comments is not None and sub.comments == 0:
        return "aviso", "Ningún comentario con muchas vistas: no confirmado como bots, pero conviene mirarlo."
    if v and sub.likes is not None:
        return "ok", f"Interacción normal ({f'{(sub.likes + (sub.comments or 0) + (sub.shares or 0)) / v * 100:.1f}'.replace('.', ',')} %): sin señales de bots."
    return "ok", "Aún sin datos suficientes para analizarlo."


@app.route("/admin/clips")
@admin_required
def admin_clips():
    return clips_page()


def clips_page(camp_id=None):
    cid = camp_id or request.args.get("c", type=int)
    tab = request.args.get("tab", "revisar")
    tab = tab if tab in ("revisar", "contando", "apelaciones", "aprobados", "rechazados") else "revisar"
    f = request.args.get("f", "todos")
    f = f if f in REVIEW_FILTERS else "todos"
    q = (request.args.get("q") or "").strip().lower().lstrip("@")
    rev, cnt = review_queue(cid)
    if acting_as_mod():                               # un mod no ve (ni revisa) sus propios clips
        rev = [s_ for s_ in rev if s_.user_id != current_user.id]
        cnt = [s_ for s_ in cnt if s_.user_id != current_user.id]
    aq = (Submission.query.filter_by(appeal_status="pendiente")
          .options(joinedload(Submission.user), joinedload(Submission.campaign)).order_by(Submission.appeal_at))
    if cid:
        aq = aq.filter(Submission.campaign_id == cid)
    appeals = [s_ for s_ in aq.all() if not (acting_as_mod() and s_.user_id == current_user.id)]
    done = {"aprobados": [], "rechazados": []}
    if tab in done or cid:
        dq = (Submission.query.filter(Submission.status.in_(("aprobado", "rechazado")))
              .options(joinedload(Submission.user), joinedload(Submission.campaign)))
        if cid:
            dq = dq.filter(Submission.campaign_id == cid)
        for s_ in dq.order_by(Submission.id.desc()).limit(500):
            if acting_as_mod() and s_.user_id == current_user.id:
                continue
            done["aprobados" if s_.status == "aprobado" else "rechazados"].append(s_)
    # Los números de las pestañas, siempre (antes Aprobados/Rechazados salían a 0 fuera de su pestaña)
    nq = db.session.query(Submission.status, db.func.count(Submission.id)).filter(Submission.status.in_(("aprobado", "rechazado")))
    if cid:
        nq = nq.filter(Submission.campaign_id == cid)
    if acting_as_mod():
        nq = nq.filter(Submission.user_id != current_user.id)
    n_done = dict(nq.group_by(Submission.status).all())
    rows = {"revisar": rev, "contando": cnt, "apelaciones": appeals, **done}[tab]
    if tab not in done:
        rows = sorted(rows, key=lambda s_: -waiting_hours(s_))        # lo que más espera, primero
    counts = {k: 0 for k in REVIEW_FILTERS}
    for s_ in rows:
        counts["todos"] += 1
        if tab != "contando" and waiting_hours(s_) >= REVIEW_SLA_HOURS:
            counts["atrasados"] += 1
        if s_.flag_list:
            counts["avisos"] += 1
        counts[s_.platform] = counts.get(s_.platform, 0) + 1
    if f == "atrasados":
        rows = [s_ for s_ in rows if waiting_hours(s_) >= REVIEW_SLA_HOURS]
    elif f == "avisos" or request.args.get("avisos"):
        rows = [s_ for s_ in rows if s_.flag_list]
    elif f in PLATFORMS:
        rows = [s_ for s_ in rows if s_.platform == f]
    if q:
        rows = [s_ for s_ in rows if q in (s_.user.name or "").lower() or q in (s_.author or "").lower()
                or q in (s_.user.email or "").lower() or q in (s_.campaign.song or "").lower()]
    page = max(request.args.get("p", 1, type=int), 1)
    per = 12
    total = len(rows)
    shown = rows[: page * per]
    camps = Campaign.query.filter(Campaign.status != DIST_STATUS).order_by(Campaign.created_at.desc()).all() if not acting_as_mod() or admin_can("admin_clips") else []
    camp = db.session.get(Campaign, cid) if cid else None
    return render_template("admin/clips.html", rows=shown, total=total, more=total > len(shown), page=page, tab=tab, f=f,
                           q=request.args.get("q", ""), camps=camps, cid=cid, camp=camp, counts=counts,
                           n={"revisar": len(rev), "contando": len(cnt), "apelaciones": len(appeals),
                              "aprobados": n_done.get("aprobado", 0), "rechazados": n_done.get("rechazado", 0)},
                           growth=clip_growth(shown), players={s_.id: clip_player(s_) for s_ in shown},
                           bots={s_.id: bot_check(s_) for s_ in shown}, hours={s_.id: waiting_hours(s_) for s_ in shown},
                           sla=REVIEW_SLA_HOURS, filters=REVIEW_FILTERS, in_camp=bool(camp_id), bunny_on=bunny_ready(),
                           pend=pending_by_campaign().get(cid, {}) if camp_id else {}, sec="revisar")


@app.route("/admin/retiros")
@admin_required
def admin_payouts():
    whop_sync(Payout.query.filter_by(status="procesando").all())
    release_stuck_payouts()
    open_requests = (Payout.query.filter(Payout.status.in_(PAYOUT_OPEN)).options(joinedload(Payout.user))
                     .order_by(Payout.created_at).all())
    failed = (Payout.query.filter(Payout.status == "rechazado", Payout.error != "").options(joinedload(Payout.user))
              .order_by(Payout.created_at.desc()).limit(10).all())
    history = (Payout.query.filter(Payout.status == "pagado").options(joinedload(Payout.user))
               .order_by(Payout.paid_at.desc()).limit(100).all())
    return render_template("admin/payouts.html", open_requests=open_requests, failed=failed, history=history,
                           to_pay=campaigns_to_pay())


def campaigns_to_pay():
    """Campañas terminadas a las que aún les queda dinero por pagar: [(campaña, por pagar, clippers)]. Dos consultas."""
    earned = dict(((cid_, uid_), float(v)) for cid_, uid_, v in db.session.query(
        Submission.campaign_id, Submission.user_id, db.func.sum(Submission.earned)).join(Campaign)
        .filter(Campaign.status == "finalizada", Submission.status == "aprobado", Submission.earned > 0)
        .group_by(Submission.campaign_id, Submission.user_id))
    sent = dict(((cid_, uid_), float(v)) for cid_, uid_, v in db.session.query(
        Payout.campaign_id, Payout.user_id, db.func.sum(Payout.amount))
        .filter(Payout.campaign_id.isnot(None), Payout.status.in_(PAYOUT_OPEN + ("pagado",)))
        .group_by(Payout.campaign_id, Payout.user_id))
    per = {}
    for (cid_, uid_), v in earned.items():
        left = cents(v - sent.get((cid_, uid_), 0))
        if left >= CENT:
            tot, n = per.get(cid_, (0.0, 0))
            per[cid_] = (cents(tot + left), n + 1)
    camps = {c.id: c for c in Campaign.query.filter(Campaign.id.in_(list(per))).all()} if per else {}
    return sorted([(camps[k], v[0], v[1]) for k, v in per.items() if k in camps], key=lambda x: x[0].ended_at or datetime.min)


def search_info():
    def load(k, d):
        try:
            return json.loads(get_setting(k, "") or d)
        except ValueError:
            return json.loads(d)
    return {"engine": search_engine(), "engines": SEARCH_ENGINES, "installed": viewcounter.ytdlp_available(),
            "stats": load("ytdlp_stats", "{}"), "check": load("ytdlp_check", "{}"), "times": YTDLP_CHECK_AT,
            "test": session.pop("ytdlp_test", None), "apify": apify_summary(), "stats_on": ytdlp_stats_on(),
            "test_all": ytdlp_test_state(),
            "daily_max": apify_daily_max(), "used_today": apify_used_today(), "scan": load("scan_info", "{}"),
            "deferred": load("apify_deferred", "{}")}


def bunny_info():
    q = Submission.query.filter(Submission.platform.in_(("tiktok", "instagram")), Submission.status == "pendiente")
    return {"ready": bunny_ready(), "lib": BUNNY_LIBRARY_ID, "cdn": BUNNY_CDN_HOST,
            "listo": q.filter(Submission.video_status == "listo").count(),
            "subiendo": q.filter(Submission.video_status == "subiendo").count(),
            "error": q.filter(Submission.video_status == "error", Submission.video_guid == "").count(),
            "waiting": len(copy_candidates())}


# ---------------------------------------------------------------- Panel técnico → Salud (24 nov, Mustapha: «muy muy completo»)
# Todo con datos reales de la web. Lo que la web no puede saber (las copias de Railway) se dice tal cual.
TEST_WHOP_APP = "app_Ljk0vbU7F4IBzy"          # la app de prueba del 24 nov, en una cuenta que no es de ClipProfit
TABLE_NAMES = {"view_snapshot": "Lecturas de vistas", "submission": "Clips enviados", "user": "Usuarios", "message": "Mensajes",
               "audit_log": "Actividad", "error_log": "Fallos apuntados", "campaign": "Campañas", "payout": "Retiros",
               "campaign_account": "Cuentas de redes", "notice": "Avisos", "setting": "Ajustes", "camp_message": "Chat de campañas",
               "post": "Publicaciones", "post_comment": "Comentarios", "stat_hour": "Cifras por hora", "campaign_member": "Clippers en campañas",
               "audience_stat": "Audiencias", "api_token": "Conexiones de redes", "lesson_progress": "Progreso de formación"}
SALUD_STATES = ("ok", "warn", "bad", "off")


def _ua_label(ua):
    ua = ua or ""
    nav = ("Edge" if "Edg/" in ua else "Opera" if "OPR/" in ua else "Chrome" if "Chrome/" in ua or "CriOS" in ua
           else "Firefox" if "Firefox/" in ua or "FxiOS" in ua else "Safari" if "Safari/" in ua else "Navegador")
    dev = ("iPhone" if "iPhone" in ua else "iPad" if "iPad" in ua else "Android" if "Android" in ua else "Windows" if "Windows" in ua
           else "Mac" if "Mac OS" in ua else "Linux" if "Linux" in ua else "")
    return f"{nav} en {dev}" if dev else nav


def _mb(n):
    return f"{n / 1048576:,.0f} MB".replace(",", ".") if n >= 10 * 1048576 else f"{n / 1048576:.1f} MB".replace(".", ",")


def _when(dt):
    """«hoy 03:41», «ayer 23:10», «12 nov 09:00» en hora de España."""
    if not dt:
        return "nunca"
    loc, today = _local(dt), _local().date()
    hm = loc.strftime("%H:%M")
    if loc.date() == today:
        return f"hoy {hm}"
    if loc.date() == today - timedelta(days=1):
        return f"ayer {hm}"
    return f"{loc.day} {MESES_ES[loc.month - 1]} {hm}"


def last_read_text():
    """La última lectura para Ajustes, en hora de España y sin restos de la web de los clippers (dinero repartido, «clips»)."""
    raw = get_setting("last_refresh", "")
    when, _, text = raw.partition(" · ")
    try:
        when = _when(datetime.strptime(when, "%d/%m/%Y %H:%M UTC"))
    except ValueError:
        return "Aún no se ha leído ninguna vez"
    if text.startswith("Error inesperado"):
        return f"{when[:1].upper()}{when[1:]} · No se pudo terminar"
    text = re.sub(r" · [^·]*? repartidos\.", ".", text).replace(" clips", " vídeos")
    return f"{when[:1].upper()}{when[1:]} · {text}".rstrip(". ")


def _iso(v):
    try:
        return datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


def _mem():
    """Memoria de este proceso y el límite del contenedor, si se puede leer."""
    rss = limit = None
    try:
        for line in open("/proc/self/status"):
            if line.startswith("VmRSS:"):
                rss = int(line.split()[1]) * 1024
    except OSError:
        pass
    for f in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            v = open(f).read().strip()
            if v.isdigit() and int(v) < 1 << 50:
                limit = int(v)
                break
        except OSError:
            pass
    return rss, limit


def _db_stats():
    t0 = time.perf_counter()
    db.session.execute(text("SELECT 1"))
    ping = (time.perf_counter() - t0) * 1000
    tables = []
    if db.engine.dialect.name == "postgresql":
        size = int(db.session.execute(text("SELECT pg_database_size(current_database())")).scalar() or 0)
        for name, n, b in db.session.execute(text(
                "SELECT relname, n_live_tup, pg_total_relation_size(relid) FROM pg_stat_user_tables ORDER BY 3 DESC")):
            tables.append((name, int(n or 0), int(b or 0)))
        for i, (name, n, b) in enumerate(tables[:6]):      # las 6 que más ocupan: filas exactas (la estadística de Postgres va con retraso)
            if re.fullmatch(r"[a-z_]+", name):
                tables[i] = (name, int(db.session.execute(text(f'SELECT count(*) FROM "{name}"')).scalar() or 0), b)
    else:
        size = int(db.session.execute(text("PRAGMA page_count")).scalar() or 0) * int(db.session.execute(text("PRAGMA page_size")).scalar() or 0)
        for t in db.metadata.sorted_tables:
            tables.append((t.name, int(db.session.execute(db.select(db.func.count()).select_from(t)).scalar() or 0), 0))
        tables.sort(key=lambda r: -r[1])
    try:
        hist = json.loads(get_setting("db_size_hist", "") or "{}")
    except ValueError:
        hist = {}
    today = _local().strftime("%Y-%m-%d")
    if hist.get(today) != size:
        hist[today] = size
        hist = dict(sorted(hist.items())[-60:])
        set_setting("db_size_hist", json.dumps(hist))
        db.session.commit()
    old = [v for d, v in hist.items() if d <= (_local() - timedelta(days=6)).strftime("%Y-%m-%d")]
    growth = size - old[-1] if old else None
    top = [{"name": TABLE_NAMES.get(n, n.replace("_", " ")), "rows": r, "bytes": b} for n, r, b in tables[:6]]
    rest = tables[6:]
    maxb = max([t["bytes"] for t in top] + [1])
    maxr = max([t["rows"] for t in top] + [1])
    for t in top:
        t["pct"] = round(100 * (t["bytes"] / maxb if t["bytes"] else t["rows"] / maxr))
    last_copy = AuditLog.query.filter_by(action="copia_descargada").order_by(AuditLog.created_at.desc()).first()
    return {"ping": ping, "size": size, "size_txt": _mb(size), "tables": top, "n_tables": len(tables),
            "rest": {"n": len(rest), "rows": sum(r[1] for r in rest), "bytes": sum(r[2] for r in rest)},
            "growth": growth, "growth_txt": (("+" if growth >= 0 else "−") + _mb(abs(growth))) if growth is not None else "",
            "last_copy": last_copy.created_at if last_copy else None, "backups_ok": get_setting("backups_ok", ""),
            "backup": backup_last()}


def backup_check():
    """Estado de la copia de la noche para «Lista para abrir»: ok si la última salió bien hace menos de 36 h."""
    if not storage_ready():
        return "bad"
    j, b = job_info("copia"), backup_last()
    if j and not j.get("ok"):
        return "bad"
    if b.get("when") and datetime.utcnow() - b["when"] < timedelta(hours=36):
        return "ok"
    return "warn"


def _hours24():
    """Las últimas 24 horas de StatHour, hora a hora, y los totales."""
    stat_flush()
    now = datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    since = now - timedelta(hours=23)
    rows = {r.hour: r for r in StatHour.query.filter(StatHour.hour >= since).all()}
    hours, tot = [], {k: 0 for k in ("requests", "ms_total", "slow", "errors", "blocked", "csrf", "bots")}
    for i in range(24):
        h = since + timedelta(hours=i)
        r = rows.get(h)
        vals = {k: (getattr(r, k) or 0) if r else 0 for k in tot}
        for k in tot:
            tot[k] += vals[k]
        hours.append({"label": _local(h).strftime("%H h"), "n": vals["requests"], "err": vals["errors"]})
    peak = max(hours, key=lambda x: x["n"])
    mx = max(peak["n"], 1)
    for x in hours:
        x["pct"] = round(100 * x["n"] / mx)
    tot["avg_ms"] = round(tot["ms_total"] / tot["requests"]) if tot["requests"] else None
    return hours, tot, peak


def _visitas(x):
    """Panel de prueba (20 dic, Mustapha: «en vez de vistas, visitas siempre»): cambia la palabra en los textos que se
    enseñan, sin tocar los datos (los nombres internos con «vistas» siguen igual dentro de health_data)."""
    if isinstance(x, str):
        return re.sub(r"\b([Vv])istas\b", lambda m: m.group(1) + "isitas", x)
    if isinstance(x, dict):
        return {k: _visitas(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_visitas(v) for v in x]
    if isinstance(x, tuple):
        return type(x)(*[_visitas(v) for v in x]) if hasattr(x, "_fields") else tuple(_visitas(v) for v in x)
    return x


def health_data():
    now = datetime.utcnow()
    day_ago, week_ago = now - timedelta(hours=24), now - timedelta(days=7)
    local_midnight = _local().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).replace(tzinfo=None)
    D = {"now": now}

    # --- servidor
    hours, tot, peak = _hours24()
    rss, limit = _mem()
    sha = (os.environ.get("RAILWAY_GIT_COMMIT_SHA") or "")[:7]
    up = int(time.time() - _BOOT)
    D["server"] = {"sha": sha or "local", "msg": (os.environ.get("RAILWAY_GIT_COMMIT_MESSAGE") or "").split("\n")[0][:90],
                   "boot": datetime.utcfromtimestamp(_BOOT), "up": f"{up // 86400} d {up % 86400 // 3600} h" if up >= 86400
                   else f"{up // 3600} h {up % 3600 // 60} min" if up >= 3600 else f"{max(1, up // 60)} min",
                   "rss": _mb(rss) if rss else "—", "limit": _mb(limit) if limit else "", "rss_pct": round(100 * rss / limit) if rss and limit else None,
                   "hours": hours, "tot": tot, "peak": peak, "slow": slow_pages()[:3]}
    err_24 = db.session.query(db.func.coalesce(db.func.sum(ErrorLog.times), 0)).filter(
        ErrorLog.kind == "servidor", db.func.coalesce(ErrorLog.last_at, ErrorLog.created_at) >= day_ago).scalar() or 0
    D["server"]["err_24"] = int(err_24)

    # --- base de datos
    D["db"] = _db_stats()

    # --- lectura de vistas
    run = _refresh_run()
    lect = job_info("lectura")
    try:
        yst = json.loads(get_setting("ytdlp_stats", "") or "{}")
    except ValueError:
        yst = {}
    live = Submission.query.filter(Submission.status != "rechazado")
    if not clippers_here():                                     # en el panel del equipo, solo los vídeos de los clientes
        live = live.filter(Submission.campaign_id.in_(db.session.query(Campaign.id).filter(Campaign.status == DIST_STATUS)))
    per = []
    for p, label in PLATFORMS.items():
        q = live.filter(Submission.platform == p)
        n = q.count()
        if n:
            per.append({"label": label, "n": n, "today": q.filter(Submission.checked_at >= local_midnight).count(),
                        "bad": q.filter(Submission.views_error != "").count()})
    bad_clips = sum(x["bad"] for x in per)
    week_items = sum(v["items"] for v in apify_summary()["by"].values())
    h, m = (int(x) for x in REFRESH_AT.split(":")[:2])
    loc = _local()
    passed = loc.hour * 60 + loc.minute >= h * 60 + m + 75
    if not viewcounter.APIFY_TOKEN:
        rs, rmsg = "bad", "Falta la clave de Apify: no se leen vistas"
    elif run["tries"] >= REFRESH_TRIES and not run.get("done"):
        rs, rmsg = "bad", "La lectura de hoy no terminó"
    elif passed and not run.get("done"):
        rs, rmsg = "warn", "La lectura de hoy aún no ha terminado"
    elif bad_clips:
        rs, rmsg = "warn", f"{bad_clips} {'clips' if clippers_here() else 'vídeos'} no se pudieron leer"
    else:
        rs, rmsg = "ok", "Al día"
    D["read"] = {"state": rs, "msg": rmsg, "done": bool(run.get("done")), "tries": run["tries"], "at": REFRESH_AT,
                 "last": get_setting("last_refresh", "Nunca"), "job": lect, "job_at": _iso(lect.get("at")),
                 "used": apify_used_today(), "max": apify_daily_max(), "week_items": week_items, "per": per, "bad": bad_clips,
                 "ytdlp_ok": yst.get("ok", 0), "ytdlp_fail": yst.get("fail", 0), "engine": search_engine()}
    D["read"]["used_pct"] = min(100, round(100 * D["read"]["used"] / D["read"]["max"])) if D["read"]["max"] > 0 else 0

    # --- dinero
    crs = creators_overview() if clippers_here() and creators_on() else []
    last_paid = dict(db.session.query(Payout.creator_id, db.func.max(Payout.paid_at)).filter(Payout.status == "pagado")
                     .group_by(Payout.creator_id).all())
    for r in crs:
        r["last_paid"] = last_paid.get(r["c"].id)
        r["state"] = ("bad" if r["missing"] or (r["owed"] and r["balance"] is None) else
                      "warn" if r["balance"] is not None and r["owed"] and r["balance"] < r["owed"] * 1.2 else "ok")
    main_owed = creator_owed(None)
    main_bal, main_err = whop_balance(None) if clippers_here() and WHOP_API_KEY and whop_company_id() else (None, "")
    pend = Payout.query.filter(Payout.status.in_(("solicitado", "procesando")))
    failed = Payout.query.filter(Payout.error != "", Payout.created_at >= week_ago).count()
    active = Campaign.query.filter(Campaign.status == "activa")
    D["money"] = {"creators": crs, "budget": float(db.session.query(db.func.coalesce(db.func.sum(Campaign.budget), 0))
                                                 .filter(Campaign.status == "activa").scalar() or 0),
                  "spent": float(db.session.query(db.func.coalesce(db.func.sum(Campaign.spent), 0)).scalar() or 0),
                  "pend_n": pend.count(), "pend_sum": float(db.session.query(db.func.coalesce(db.func.sum(Payout.amount), 0))
                                                           .filter(Payout.status.in_(("solicitado", "procesando"))).scalar() or 0),
                  "failed": failed, "main_owed": main_owed, "main_bal": main_bal, "main_err": main_err,
                  "lonely": active.filter(Campaign.creator_id.is_(None)).count(), "active": active.count()}
    short = [r for r in crs if r["missing"]]
    if short:
        ms, mmsg = "bad", (f"A {short[0]['c'].name} le faltan {money(short[0]['missing'])} en Whop" if len(short) == 1
                           else f"A {len(short)} creadores no les llega el saldo de Whop")
    elif failed:
        ms, mmsg = "warn", f"{failed} {'pago fallido' if failed == 1 else 'pagos fallidos'} esta semana"
    elif D["money"]["lonely"]:
        ms, mmsg = "warn", f"{D['money']['lonely']} {'campaña activa' if D['money']['lonely'] == 1 else 'campañas activas'} sin creador"
    else:
        ms, mmsg = "ok", "Todo cuadra"
    D["money"].update(state=ms, msg=mmsg)

    # --- usuarios
    clippers = User.query.filter(User.is_admin.is_(False))
    n_cl = clippers.count()
    with_whop = clippers.filter(db.or_(User.whop_user_id != "", User.whop_username != "")).count()
    regs = [u.created_at for u in User.query.with_entities(User.created_at).filter(User.created_at >= now - timedelta(days=30))]
    by_day = {}
    for c in regs:
        if c:
            k = _local(c).strftime("%Y-%m-%d")
            by_day[k] = by_day.get(k, 0) + 1
    days = [(_local() - timedelta(days=29 - i)).strftime("%Y-%m-%d") for i in range(30)]
    series = [by_day.get(d, 0) for d in days]
    mx = max(series + [1])
    pts = " ".join(f"{round(i * 500 / 29)},{round(64 - 56 * v / mx)}" for i, v in enumerate(series))
    g_fail = db.session.query(db.func.coalesce(db.func.sum(ErrorLog.times), 0)).filter(
        ErrorLog.kind == "google", db.func.coalesce(ErrorLog.last_at, ErrorLog.created_at) >= day_ago).scalar() or 0
    D["users"] = {"today": User.query.filter(User.created_at >= local_midnight).count(),
                  "week": User.query.filter(User.created_at >= week_ago).count(),
                  "online": User.query.filter(User.last_seen_at >= now - timedelta(seconds=ONLINE_FOR)).count(),
                  "active_day": User.query.filter(User.last_seen_at >= day_ago).count(),
                  "clips_today": Submission.query.filter(Submission.created_at >= local_midnight).count(),
                  "no_profile": clippers.filter(User.onboarded_at.is_(None)).count(), "clippers": n_cl,
                  "whop_pct": round(100 * with_whop / n_cl) if n_cl else 0, "google_fail": int(g_fail),
                  "pts": pts, "regs_30": sum(series), "regs_max": max(series)}

    # --- servicios
    mail_day, mail_month = mail_counts() if mail_ready() else (0, 0)
    mail_fail = EmailLog.query.filter(EmailLog.status == "error", EmailLog.created_at >= day_ago).count()
    mail_cap = EmailLog.query.filter(EmailLog.status == "tope", EmailLog.created_at >= day_ago).count()
    D["mail"] = {"ready": mail_ready(), "day": mail_day, "month": mail_month,
                 "last": EmailLog.query.order_by(EmailLog.id.desc()).limit(8).all()}
    yt_ok = viewcounter.ytdlp_available()
    apis_ok = [official.LABELS[p] for p in ("tiktok", "instagram", "youtube", "facebook") if official.configured(p)]
    svc = [
        ("Google (entrar)", ("ok" if not g_fail else "warn") if GOOGLE_CLIENT_ID else "bad",
         (f"Puesto · {g_fail} fallos al entrar en 24 h" if g_fail else "Puesto · sin fallos al entrar en 24 h") if GOOGLE_CLIENT_ID
         else "Falta GOOGLE_CLIENT_ID: nadie puede entrar"),
        ("Whop principal", ("ok" if main_bal is not None else "warn") if WHOP_API_KEY else "bad",
         (f"Responde · saldo {money(main_bal)}" if main_bal is not None else f"No se puede leer el saldo: {main_err or 'sin respuesta'}")
         if WHOP_API_KEY else "Falta WHOP_API_KEY"),
        ("App de Whop (creadores)", ("warn" if WHOP_APP_ID == TEST_WHOP_APP else "ok") if WHOP_APP_API_KEY and WHOP_APP_ID else "bad",
         (f"{sum(1 for r in crs if r['via_app'])} creadores conectados con la app"
          + (" · es la app de prueba: pásala a la cuenta de ClipProfit" if WHOP_APP_ID == TEST_WHOP_APP else ""))
         if WHOP_APP_API_KEY and WHOP_APP_ID else "Falta WHOP_APP_API_KEY o WHOP_APP_ID"),
        ("Conectar con Whop (clippers)", "ok" if WHOP_CLIENT_ID else "off",
         f"Puesto · {with_whop} de {n_cl} clippers con Whop" if WHOP_CLIENT_ID else "Sin WHOP_CLIENT_ID: solo escribiendo el usuario"),
        ("Apify (vistas)", "ok" if viewcounter.APIFY_TOKEN else "bad",
         f"Puesto · {D['read']['used']} de {D['read']['max']} resultados hoy" if viewcounter.APIFY_TOKEN else "Falta APIFY_TOKEN"),
        ("yt-dlp (búsqueda gratis)", ("warn" if yst.get("fail", 0) > yst.get("ok", 0) else "ok") if yt_ok else "warn",
         f"Hoy: {yst.get('ok', 0)} bien, {yst.get('fail', 0)} mal" if yt_ok else "No está instalado en el servidor"),
        ("Bunny (vídeos)", "ok" if bunny_ready() else "off",
         "Puesto · copias de vídeo y formación" if bunny_ready() else "Sin clave: no se copian los vídeos de verificación"),
        ("Correo (Resend)", (("bad" if mail_fail else "warn" if mail_day >= MAIL_DAY_MAX - MAIL_RESERVE else "ok") if mail_ready()
                             else "bad" if PASSWORD_LOGIN else "off"),
         (f"Hoy {mail_day} de {MAIL_DAY_MAX} · este mes {mail_month} de {MAIL_MONTH_MAX}"
          + (f" · {mail_fail} fallidos en 24 h" if mail_fail else "") + (f" · {mail_cap} sin enviar por el tope" if mail_cap else ""))
         if mail_ready() else ("Falta: nadie puede confirmar su correo ni recuperar la contraseña" if PASSWORD_LOGIN
                               else "Sin poner (solo se entra con Google)")),
        ("Sentry (avisos de errores)", "ok" if SENTRY_DSN else "off",
         "Puesto · los fallos también llegan a Sentry" if SENTRY_DSN else "Sin poner: los fallos solo se ven aquí"),
        ("APIs oficiales de redes", "ok" if len(apis_ok) == 4 else "warn" if apis_ok else "off",
         ("Puestas: " + ", ".join(apis_ok)) if apis_ok else "Ninguna todavía (se leen con Apify y yt-dlp)"),
    ]
    D["services"] = [{"name": a, "state": b, "text": c} for a, b, c in svc if clippers_here() or "Whop" not in a]
    must = [x for x in D["services"] if x["name"] in ("Google (entrar)", "Whop principal", "App de Whop (creadores)", "Apify (vistas)")]
    n_ok = sum(1 for x in D["services"] if x["state"] == "ok")

    # --- tareas automáticas
    tick = _iso(get_setting("clock_tick", ""))
    jobs = []
    jobs.append({"name": "Reloj interno", "state": "off" if not tick else "ok" if now - tick < timedelta(minutes=25) else "bad",
                 "info": ("Lleva las tareas de abajo · mira cada 10 min" if tick and now - tick < timedelta(minutes=25)
                          else "¡Parado! Sin él no se hace nada automático" if tick else "Solo funciona en la web real"),
                 "last": tick, "next": "Cada 10 min"})
    for key, name, nxt in (("lectura", "Lectura diaria de vistas y reparto" if clippers_here() else "Lectura diaria de vistas", f"Cada día {REFRESH_AT}"),
                           ("saldos", "Comprobar saldos de los creadores", "Tras la lectura"),
                           ("ytdlp", "Comprobación de yt-dlp", " · ".join(YTDLP_CHECK_AT)),
                           ("historial", "Resumir historial de vistas antiguo", "Una vez por semana")):
        if key == "saldos" and not clippers_here():
            continue
        j = job_info(key)
        jobs.append({"name": name, "state": ("ok" if j.get("ok") else "bad") if j else "off", "info": j.get("info") or "Aún no se ha hecho",
                     "last": _iso(j.get("at")), "secs": j.get("secs"), "next": nxt})
    jc = job_info("copia")
    jobs.append({"name": "Copia de seguridad (Bunny Storage)",
                 "state": ("ok" if jc.get("ok") else "bad") if jc and storage_ready() else "off",
                 "info": (jc.get("info") or "Aún no se ha hecho") if storage_ready() else "Apagado: faltan BUNNY_STORAGE_ZONE y BUNNY_STORAGE_KEY",
                 "last": _iso(jc.get("at")), "secs": jc.get("secs"), "next": f"Cada día {BACKUP_AT}" if storage_ready() else "—"})
    if clippers_here():
        jobs.append({"name": "Copias de vídeo (Bunny)", "state": "ok" if bunny_ready() else "off",
                 "info": "Copia los clips que llegan a revisión" if bunny_ready() else "Apagado: falta la clave", "last": None,
                 "next": "Cada 10 min" if bunny_ready() else "—"})
    D["jobs"] = jobs

    # --- seguridad
    admins = User.query.filter(User.is_admin.is_(True)).order_by(User.admin_seen_at.desc().nullslast()).all()
    D["security"] = {"tot": tot, "admins": [{"u": u, "role": ADMIN_ROLES.get(u.admin_role or "owner", "Dueño"), "tech": is_tech(u)}
                                            for u in admins],
                     "mods": db.session.query(db.func.count(db.distinct(CampaignMod.user_id))).scalar() or 0,
                     "seen": [{"u": u, "at": u.admin_seen_at, "dev": _ua_label(u.admin_seen_ua)} for u in admins if u.admin_seen_at][:6],
                     "admins_day": sum(1 for u in admins if u.admin_seen_at and u.admin_seen_at >= day_ago)}

    # --- lista para abrir
    li_ = legal_info()
    host = urlparse(BASE_URL or request.host_url).hostname or ""
    demo_users = User.query.filter(User.email.like(f"%{DEMO_DOMAIN}")).count()
    demo_subs = Submission.query.filter(db.or_(Submission.my_demo.is_(True),
                                               Submission.user.has(User.email.like(f"%{DEMO_DOMAIN}")))).count()
    last_read = _iso(get_setting("last_refresh_at", ""))
    chk = [
        ("ok" if (BASE_URL or "").startswith("https://") and not host.endswith(("railway.app", "localhost")) else "bad",
         "Dominio propio con HTTPS", host or "Sin BASE_URL", "", ""),
        ("ok" if GOOGLE_CLIENT_ID else "bad", "Entrar con Google", "Puesto" if GOOGLE_CLIENT_ID else "Falta GOOGLE_CLIENT_ID en Railway", "", ""),
        ("ok" if TECH_EMAILS else "bad", "Panel técnico solo para ti",
         "TECH_EMAILS puesto" if TECH_EMAILS else "Ahora lo ven todos los dueños: pon tu correo en TECH_EMAILS (Railway)", "", ""),
        ("ok" if viewcounter.APIFY_TOKEN and last_read and now - last_read < timedelta(hours=30) else "bad",
         "Clave de Apify y lectura diaria",
         (f"Última lectura: {_when(last_read)}" if last_read else "Aún no se ha leído ninguna vez") if viewcounter.APIFY_TOKEN
         else "Falta APIFY_TOKEN en Railway", "", ""),
        ("ok" if WHOP_API_KEY and whop_company_id() else "bad", "Whop principal conectado",
         "Puesto" if WHOP_API_KEY else "Falta WHOP_API_KEY", "", ""),
        ("ok" if WHOP_APP_API_KEY and WHOP_APP_ID and WHOP_APP_ID != TEST_WHOP_APP else "bad",
         "App de Whop en la cuenta de ClipProfit",
         "Puesta" if WHOP_APP_API_KEY and WHOP_APP_ID != TEST_WHOP_APP else
         "Ahora es la app de prueba, en una cuenta que no es vuestra" if WHOP_APP_ID == TEST_WHOP_APP else "Falta la app", "", ""),
        ("ok" if li_["owner"] and li_["nif"] and li_["address"] else "bad", "Datos legales del titular",
         "Puestos" if li_["owner"] and li_["nif"] and li_["address"] else "Faltan nombre, NIF y domicilio de Felipe",
         "Arreglar", "#datos"),
        ("ok" if not demo_users and not demo_subs else "bad", "Datos de demostración borrados",
         "No queda nada de prueba" if not demo_users and not demo_subs else
         f"Quedan {demo_users} clippers y {demo_subs} clips de prueba", "Ir a Datos", "#datos"),
        ("ok" if not D["money"]["lonely"] else "warn", "Todas las campañas activas con creador",
         "Todas tienen quien las pague" if not D["money"]["lonely"] else
         f"{D['money']['lonely']} {'campaña activa' if D['money']['lonely'] == 1 else 'campañas activas'} sin creador",
         "Ver campañas", url_for("admin_campaigns")),
        (backup_check(),
         "Copia de seguridad cada noche (Bunny)",
         ("Última: " + _local(D["db"]["backup"]["when"]).strftime("%d/%m %H:%M") + " · " + _mb(D["db"]["backup"]["size"])
          if D["db"]["backup"].get("when") else "Conectada; la primera se hace esta noche")
         if storage_ready() else "Falta crear la Storage Zone en Bunny y poner sus 2 variables en Railway",
         "Hacer copia ahora" if storage_ready() else "", "backup_now" if storage_ready() else ""),
        ("ok" if mail_ready() else ("bad" if PASSWORD_LOGIN else "warn"), "Correo conectado (Resend)",
         "Puesto: confirmar el correo, recuperar contraseña y avisos" if mail_ready() else
         "Falta RESEND_API_KEY y MAIL_FROM en Railway, y verificar clipprofit.es en Resend", "", ""),
        ("ok" if SENTRY_DSN else "warn", "Aviso de errores por correo (Sentry)",
         "Puesto" if SENTRY_DSN else "Opcional: los fallos ya se apuntan aquí, pero no te llega aviso", "", ""),
        ("ok" if bunny_ready() else "warn", "Vídeos de verificación (Bunny)",
         "Puesto" if bunny_ready() else "Sin Bunny los vídeos de estadísticas no se guardan", "", ""),
    ]
    old = () if clippers_here() else ("Whop principal conectado", "App de Whop en la cuenta de ClipProfit", "Datos de demostración borrados",
                                  "Todas las campañas activas con creador", "Vídeos de verificación (Bunny)")
    D["checklist"] = [{"state": a, "title": b, "text": c, "link": d, "url": e} for a, b, c, d, e in chk if b not in old]
    D["check_ok"] = sum(1 for x in D["checklist"] if x["state"] == "ok")

    # --- semáforo y resumen de arriba
    web_s = "bad" if err_24 > 5 else "warn" if err_24 or (tot["avg_ms"] or 0) > 800 else "ok"
    lights = [
        {"name": "Web", "state": web_s, "big": "Funciona" if web_s == "ok" else f"{err_24} fallos" if err_24 else "Lenta",
         "text": (f"{tot['avg_ms']} ms de media" if tot["avg_ms"] is not None else "Sin visitas aún") + f" · {err_24} fallos en 24 h"},
        {"name": "Base de datos", "state": "ok" if D["db"]["ping"] < 200 else "warn", "big": D["db"]["size_txt"],
         "text": f"Responde en {D['db']['ping']:.0f} ms · {D['db']['n_tables']} tablas"},
        {"name": "Lectura de visitas" if panel_nuevo() else "Lectura de vistas", "state": rs, "big": _when(D["read"]["job_at"]) if D["read"]["job_at"] else "Sin leer",
         "text": rmsg},
        {"name": "Pagos", "state": ms, "big": "Bien" if ms == "ok" else "Revisar", "text": mmsg},
        {"name": "Servicios", "state": "bad" if any(x["state"] == "bad" for x in must) else "ok" if n_ok == len(D["services"]) else "warn",
         "big": f"{n_ok} de {len(D['services'])}",
         "text": " · ".join(t for t in (f"{sum(1 for x in D['services'] if x['state'] == 'bad')} con fallo" if any(x["state"] == "bad" for x in D["services"]) else "",
                                         f"{sum(1 for x in D['services'] if x['state'] in ('warn', 'off'))} sin poner o a medias"
                                         if any(x["state"] in ("warn", "off") for x in D["services"]) else "") if t) or "Todos bien"},
    ]
    if not clippers_here():
        lights = [x for x in lights if x["name"] != "Pagos"]
    D["lights"] = lights
    issues = [f"{x['name']}: {x['text']}" for x in lights if x["state"] in ("warn", "bad")]
    worst = "bad" if any(x["state"] == "bad" for x in lights) else "warn" if issues else "ok"
    D["hero"] = {"state": worst, "title": "Todo funciona" if not issues else
                 (f"Todo funciona, con {len(issues)} {'cosa' if len(issues) == 1 else 'cosas'} que mirar" if worst == "warn"
                  else f"Hay {len(issues)} {'problema' if len(issues) == 1 else 'problemas'} que arreglar"),
                 "text": " · ".join(issues) or "Nada que mirar ahora mismo."}
    return D


@app.route("/admin/salud/copias", methods=["POST"])
@admin_required
def admin_backups_ok():
    """Mustapha confirma que activó las copias diarias en Railway (la web no puede comprobarlo)."""
    if not is_tech():
        abort(403)
    set_setting("backups_ok", _local().strftime("%d/%m/%Y"))
    audit("copias_railway_confirmadas", "")
    db.session.commit()
    flash("Apuntado: copias diarias activadas en Railway.", "ok")
    return redirect(settings_url("salud"))


def settings_url(anchor):
    """Ajustes, en la pestaña de la que se viene: si se estaba en el Panel técnico, se vuelve a él."""
    tech = is_tech() and "tecnico=1" in (urlparse(request.referrer or "").query or "")
    return url_for("admin_settings", tecnico=1 if tech else None, _anchor=("apis" if anchor == "conexiones" else anchor) if tech else anchor)


@app.route("/admin/ajustes")
@admin_required
def admin_settings(app_test=None):
    # el Panel técnico (salud, errores, copias, notas) solo lo abre el técnico y no sale en ningún menú (30 dic): /admin/ajustes?tecnico=1
    if panel_nuevo() and (STAGING or not (is_tech() and request.args.get("tecnico") == "1")):
        return ag_settings()
    whop = {"key": bool(WHOP_API_KEY), "company": whop_company_id() if WHOP_API_KEY else "",
            "error": _whop_company.get("error", ""), "from_env": bool(WHOP_COMPANY_ID)}
    base = BASE_URL or request.host_url.rstrip("/")
    apis = [{"key": p, "label": official.LABELS[p], "ok": official.configured(p), "env": official.ENV_NEEDED[p],
             "scopes": official.scopes_for(p), "redirect": base + url_for("api_callback", platform=p),
             "n": ApiToken.query.filter_by(platform=p, status="ok").count(),
             "bad": ApiToken.query.filter_by(platform=p).filter(ApiToken.status != "ok").count()} for p in ("tiktok", "instagram", "youtube", "facebook")]
    api_info = {"mode": api_mode(), "modes": API_MODES, "apis": apis, "deletion": base + url_for("data_deletion_page"),
                "meta_deletion": base + url_for("meta_data_deletion"), "privacy": base + url_for("privacy"), "terms": base + url_for("terms")}
    host = urlparse(base).hostname or ""
    api_info.update(base=base, host=host, https=base.startswith("https://"), own_domain=not host.endswith(("railway.app", "localhost")) and host != "127.0.0.1",
                    support_email=SUPPORT_EMAIL, verify=site_verify())
    return render_template("admin/settings.html", whop=whop, last_refresh=get_setting("last_refresh", "Nunca"), allow_wipe=ALLOW_WIPE,
                           api_info=api_info, bunny_info=bunny_info(), search=search_info(), bunny_report=bunny_report(),
                           alerts=_visitas(tech_alerts()) if panel_nuevo() else tech_alerts(), creators_on=creators_on(), tech_set=bool(TECH_EMAILS),
                           has_token=bool(viewcounter.APIFY_TOKEN), has_app_key=bool(WHOP_APP_API_KEY), app_test=app_test,
                           demo_n=User.query.filter(User.email.like(f"%{DEMO_DOMAIN}")).count(),
                           my_demo_n=Submission.query.filter_by(user_id=current_user.id, my_demo=True).count(),
                           tu=test_users_summary(),
                           admins_data=[(u, my_real_summary(u), Submission.query.filter_by(user_id=u.id, my_demo=True).count())
                                        for u in User.query.filter_by(is_admin=True).order_by(User.name).limit(30)],
                           demo_skip=my_demo_skip(), my_demo_on=get_setting("my_demo_all") == "1",
                           notes=TechNote.query.order_by(TechNote.done, TechNote.created_at.desc()).limit(300).all(),
                           camp_tech=tech_campaign_rows(), backfills=DIST_BACKFILL,
                           H=_visitas(health_data()) if panel_nuevo() else health_data())


@app.route("/admin/notas", methods=["POST"])
@admin_required
def admin_notes():
    if not admin_can("admin_notes"):
        abort(403)
    act, nid = request.form.get("act", ""), request.form.get("nid", type=int) or 0
    if act == "nueva":
        text = (request.form.get("text") or "").strip()[:5000]
        if text:
            db.session.add(TechNote(text=text))
    elif act in ("hecha", "pendiente", "borrar", "editar"):
        n = db.session.get(TechNote, nid) or abort(404)
        if act == "borrar":
            db.session.delete(n)
        elif act == "editar":
            n.text = (request.form.get("text") or "").strip()[:5000] or n.text
        else:
            n.done = act == "hecha"
    db.session.commit()
    return redirect(settings_url("notas"))


@app.route("/admin/busqueda/<accion>", methods=["POST"])
@admin_required
def admin_search(accion):
    if not is_tech():
        abort(403)
    if accion == "motor":
        v = request.form.get("engine", "")
        if v not in SEARCH_ENGINES:
            abort(400)
        set_setting("search_engine", v)
        audit("motor_busqueda", v)
        db.session.commit()
        flash(f"Búsqueda de clips: {SEARCH_ENGINES[v]}.", "ok")
    elif accion == "probar":
        platform = request.form.get("platform", "tiktok")
        handle = viewcounter.clean_handle(request.form.get("handle", ""))
        if platform not in viewcounter.YTDLP_PLATFORMS + ("instagram",) or not handle:
            flash("Pon una cuenta de TikTok, YouTube o Instagram.", "error")
        elif not viewcounter.ytdlp_available():
            flash("yt-dlp no está instalado en el servidor.", "error")
        else:
            t0 = time.time()
            try:
                items = viewcounter.ytdlp_profile_videos(platform, handle)
                session["ytdlp_test"] = ytdlp_test_rows(platform, handle, items, round(time.time() - t0, 1))
                flash(f"yt-dlp encontró {len(items)} vídeos de @{handle} en {round(time.time() - t0, 1)} s.", "ok")
            except Exception as e:  # noqa: BLE001
                session["ytdlp_test"] = {"handle": handle, "platform": platform, "error": str(e)[:400]}
                flash(f"yt-dlp falló con @{handle}.", "error")
    elif accion == "probar_redes":
        handles = [(p, viewcounter.clean_handle(request.form.get(p, ""))) for p in YTDLP_TEST_NETS]
        handles = [(p, h) for p, h in handles if h]
        if not handles:
            flash("Pon al menos una cuenta.", "error")
        elif not viewcounter.ytdlp_available():
            flash("yt-dlp no está instalado en el servidor.", "error")
        else:
            run_ytdlp_tests(handles)
            flash("Probando yt-dlp… el resultado sale aquí en unos segundos.", "ok")
    elif accion == "ahorro":
        set_setting("ytdlp_use_stats", "on" if request.form.get("ytdlp_stats") else "off")
        try:
            top = max(0, int(request.form.get("apify_daily_max", "") or APIFY_DAILY_MAX))
        except ValueError:
            top = APIFY_DAILY_MAX
        set_setting("apify_daily_max", str(top))
        audit("ahorro_apify", f"cifras de yt-dlp: {'sí' if request.form.get('ytdlp_stats') else 'no'} · tope diario: {top}")
        db.session.commit()
        flash("Guardado.", "ok")
    elif accion == "comprobar":
        res = ytdlp_check()
        flash(f"Comprobación hecha: {res['ok']} de {res['accounts']} cuentas leídas · {len(res['issues'])} cosas raras.", "ok")
    elif accion == "borrar_registro":
        set_setting("apify_log", "[]")
        db.session.commit()
        flash("Registro de Apify vaciado.", "ok")
    else:
        abort(404)
    return redirect(settings_url("lectura"))


@app.route("/admin/bunny/<accion>", methods=["POST"])
@admin_required
def admin_bunny(accion):
    if accion == "reintentar":                         # desde Revisar: un clip
        sub = db.get_or_404(Submission, request.form.get("sid", type=int))
        if sub.video_guid:
            flash("Ese clip ya tiene copia.", "ok")
        else:
            sub.video_tries, sub.video_error = 0, ""
            db.session.commit()
            ok, msg = bunny_test()
            if not ok:
                flash(msg, "error")
            else:
                _, rep_ = copy_videos_now(ids=[sub.id])
                flash(rep_[0][1].capitalize() if rep_ else "Este clip aún no está en revisión: no se copia.",
                      "ok" if sub.video_guid else "error")
        return redirect(request.referrer or url_for("admin_clips"))
    if not is_tech():
        abort(403)
    ok, msg = bunny_test()
    if accion == "probar":
        flash(msg, "ok" if ok else "error")
    elif accion == "copiar":
        if not ok:
            flash(msg, "error")
        else:
            Submission.query.filter(Submission.video_guid == "", Submission.status == "pendiente").update(
                {"video_tries": 0}, synchronize_session=False)
            db.session.commit()
            if not copy_candidates():
                flash("No hay clips en revisión sin copia (los que están en «Contando» no se copian).", "ok")
            elif (bunny_report() or {}).get("running"):
                flash("Ya hay una copia en marcha. Recarga en un minuto para ver el resultado.", "info")
            else:
                copy_videos_background(limit=15)
                flash("Copiando en segundo plano: recarga esta página en un minuto para ver el resultado.", "ok")
    else:
        abort(404)
    return redirect(settings_url("videos"))


@app.route("/admin/ajustes/apis", methods=["POST"])
@admin_required
def admin_api_mode():
    if not is_tech():
        abort(403)
    mode = request.form.get("mode", "off")
    if mode not in API_MODES:
        abort(400)
    set_setting("api_mode", mode)
    audit("apis_oficiales", mode)
    db.session.commit()
    flash(f"APIs oficiales: {API_MODES[mode]}.", "ok")
    return redirect(settings_url("conexiones" if panel_nuevo() else "apis"))


# ---- Verificación del dominio que piden Google, Meta y TikTok al solicitar sus APIs
_VERIFY_CODE = re.compile(r"[A-Za-z0-9_-]{6,120}")


def _verify_code(raw):
    """Acepta el código suelto o la etiqueta <meta …> entera pegada tal cual; devuelve solo el código."""
    raw = (raw or "").strip()
    m = re.search(r'content\s*=\s*["\']([^"\']+)["\']', raw)
    code = (m.group(1) if m else raw).strip()
    return code if _VERIFY_CODE.fullmatch(code) else ""


def site_verify():
    """Códigos de verificación del dominio guardados en el Panel técnico (se leen una vez cada pocos minutos)."""
    def read():
        try:
            return json.loads(get_setting("site_verify", "") or "{}")
        except ValueError:
            return {}
    return ttl_cache("site_verify", 60, read)


@app.route("/admin/ajustes/verificacion", methods=["POST"])
@admin_required
def admin_site_verify():
    if not is_tech():
        abort(403)
    f = request.form
    tk_name = re.sub(r"\.txt$", "", (f.get("tiktok_file") or "").strip().rsplit("/", 1)[-1])
    tk_name = tk_name if re.fullmatch(r"tiktok[A-Za-z0-9_-]{4,80}", tk_name) else ""
    tk_body = (f.get("tiktok_body") or "").strip()[:300]
    if not re.fullmatch(r"[A-Za-z0-9_=. -]{6,300}", tk_body):
        tk_body = ""
    g_file = re.sub(r"\.html$", "", (f.get("google_file") or "").strip().rsplit("/", 1)[-1])
    data = {"google": _verify_code(f.get("google")), "meta": _verify_code(f.get("meta")),
            "google_file": g_file if re.fullmatch(r"google[a-f0-9]{8,40}", g_file) else "",
            "tiktok_file": tk_name if tk_body else "", "tiktok_body": tk_body if tk_name else ""}
    set_setting("site_verify", json.dumps(data))
    _ttl.pop("site_verify", None)
    audit("verificacion_dominio", ", ".join(k for k, v in data.items() if v) or "vacío")
    db.session.commit()
    bad = [n for n, k in (("Google", "google"), ("Meta", "meta")) if (f.get(k) or "").strip() and not data[k]]
    if (f.get("tiktok_file") or f.get("tiktok_body") or "").strip() and not data["tiktok_file"]:
        bad.append("TikTok")
    if bad:
        flash("No he podido leer el código de " + ", ".join(bad) + ". Pégalo tal cual te lo da la red.", "error")
    else:
        flash("Verificación del dominio guardada. Ya puedes pulsar «Verificar» en la red.", "ok")
    return redirect(settings_url("apis"))


# Archivos de verificación de TikTok fijos (además del que se guarda en el Panel técnico).
TIKTOK_VERIFY_FIXED = {"VEEbIr4SflrzrQPTjuQO1ON8zVUi9Wt7": "tiktok-developers-site-verification=VEEbIr4SflrzrQPTjuQO1ON8zVUi9Wt7"}


@app.route("/tiktok<code>.txt")
def tiktok_verify_file(code):
    if code in TIKTOK_VERIFY_FIXED:
        return Response(TIKTOK_VERIFY_FIXED[code], mimetype="text/plain")
    v = site_verify()
    if not v.get("tiktok_file") or v["tiktok_file"] != "tiktok" + code:
        abort(404)
    return Response(v.get("tiktok_body", ""), mimetype="text/plain")


@app.route("/google<code>.html")
def google_verify_file(code):
    v = site_verify()
    if not v.get("google_file") or v["google_file"] != "google" + code:
        abort(404)
    return Response(f"google-site-verification: google{code}.html", mimetype="text/html")


DEMO_NAMES = ["Lucía Fernández", "Mateo Rodríguez", "Valentina Gómez", "Hugo Martín", "Camila Torres", "Leo Sánchez",
              "Sofía Ramírez", "Daniel Ruiz", "Martina López", "Pablo Navarro", "Isabella Castro", "Álvaro Moreno",
              "Emma Herrera", "Diego Vargas", "Julia Ortega", "Thiago Medina", "Paula Romero", "Bruno Silva",
              "Carla Molina", "Adrián Rojas", "Lola Delgado", "Gael Morales", "Noa Jiménez", "Iker Peña", "Elena Ríos"]
DEMO_COUNTRIES = ["ES", "ES", "ES", "MX", "MX", "AR", "CO", "CL", "PE", "ES", "MX", "ES", "AR", "CO", "ES",
                  "AR", "ES", "UY", "ES", "CL", "ES", "MX", "ES", "ES", "VE"]
DEMO_ANSWERS = [   # (palabra de la pregunta, respuestas posibles): cada respuesta encaja con su pregunta
    ("tiempo", ["Llevo un año haciendo clips de streamers", "Unos 6 meses", "Empecé este verano, pero subo todos los días"]),
    ("enlace", ["https://www.tiktok.com/@miscuts/video/7301234567890", "Mi mejor clip tiene 1,2M: https://www.tiktok.com/@clipsdiarios/video/7309876543210"]),
    ("día", ["3 al día", "Entre 2 y 4", "5 o más si hay directo largo"]),
    ("redes", ["TikTok e Instagram", "TikTok, Instagram y YouTube Shorts", "Sobre todo TikTok"]),
]


def demo_answers(questions, r):
    out = []
    for q in questions:
        opts = next((a for k, a in DEMO_ANSWERS if k in q.lower()), ["Sí, sin problema"])
        out.append([q, r.choice(opts)])
    return json.dumps(out, ensure_ascii=False)


def _demo_avatar(name, seed):
    """Foto de perfil inventada: degradado de color con la inicial (sin fotos de personas reales)."""
    from PIL import Image, ImageDraw
    import colorsys
    import random as rnd
    r = rnd.Random(seed)
    h = r.random()
    c1 = tuple(int(x * 255) for x in colorsys.hsv_to_rgb(h, .55, .95))
    c2 = tuple(int(x * 255) for x in colorsys.hsv_to_rgb((h + .12) % 1, .75, .65))
    img = Image.new("RGB", (256, 256))
    d = ImageDraw.Draw(img)
    for y in range(256):
        t = y / 255
        d.line([(0, y), (256, y)], fill=tuple(int(c1[i] * (1 - t) + c2[i] * t) for i in range(3)))
    try:
        from PIL import ImageFont
        font = ImageFont.load_default(size=120)
    except (TypeError, OSError):
        font = None
    d.text((128, 128), name[:1].upper(), fill="white", anchor="mm", font=font)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    return out.getvalue()


def load_demo(days=30, seed=7):
    """Llena la web con clippers y estadísticas de demostración de los últimos días. Se quita con remove_demo()."""
    import random as rnd
    r = rnd.Random(seed)
    now = datetime.utcnow()
    camps = [c for c in Campaign.query.order_by(Campaign.id).all() if c.status != "finalizada" and not c.exhausted]
    if not camps:
        return "No hay campañas activas con presupuesto: crea alguna antes."
    users = []
    for i, name in enumerate(DEMO_NAMES):
        handle = viewcounter.clean_handle(name.split()[0] + "." + name.split()[1][:4] + str(r.randint(1, 99)))
        handle = handle.encode("ascii", "ignore").decode() or f"clipper{i}"
        u = User(email=f"demo{i + 1}{DEMO_DOMAIN}", name=name, country=DEMO_COUNTRIES[i % len(DEMO_COUNTRIES)],
                 languages="es", created_at=now - timedelta(days=days + r.randint(1, 15), hours=r.randint(0, 23)),
                 onboarded_at=now - timedelta(days=days), accepted_terms_at=now - timedelta(days=days), terms_version=TERMS_VERSION,
                 last_seen_at=now - timedelta(hours=r.randint(1, 70)), tiktok_handles=handle,
                 instagram_handles=handle if r.random() < .6 else "", youtube_handles=handle if r.random() < .35 else "",
                 trusted=r.random() < .2)
        db.session.add(u)
        db.session.flush()
        u.avatar_data, u.avatar_ver = _demo_avatar(name, i), 1
        u.avatar_url = f"/foto/{u.id}?v=1"
        users.append((u, handle, 0.4 + r.random() * 2.2))        # cada uno con su «talento»
    db.session.flush()
    plan = []                                                  # (sub, vistas finales)
    n = 0
    for u, handle, skill in users:
        mine = r.sample(camps, k=min(len(camps), r.randint(1, 3)))
        for c in mine:
            joined = now - timedelta(days=days - r.randint(0, 6), hours=r.randint(0, 23))
            db.session.add(CampaignMember(user_id=u.id, campaign_id=c.id, status="aceptada", created_at=joined,
                                          decided_at=joined + timedelta(hours=r.randint(1, 20)),
                                          answers=demo_answers(c.question_list, r)))
            plats = [p for p in c.platform_list if u.handles(p)] or c.platform_list[:1]
            for p in plats:
                db.session.add(CampaignAccount(user_id=u.id, campaign_id=c.id, platform=p, handle=handle, status="aceptada",
                                               bio_verified=True, bio_status="Verificada", created_at=joined, decided_at=joined))
            for _ in range(r.randint(2, 7)):
                created = joined + timedelta(hours=r.randint(6, max(7, int((now - joined).total_seconds() // 3600) - 2)))
                if created > now - timedelta(hours=3):
                    created = now - timedelta(hours=r.randint(3, 40))
                p = r.choice(plats)
                n += 1
                vid = str(7400000000000000000 + seed * 100000 + n) if p == "tiktok" else f"DEMO{seed}x{n}"
                url = {"tiktok": f"https://www.tiktok.com/@{handle}/video/{vid}",
                       "instagram": f"https://www.instagram.com/reel/{vid}/",
                       "youtube": f"https://www.youtube.com/shorts/{vid}"}[p]
                age = (now - created).total_seconds() / 86400
                viral = r.random() < .08
                final = int(r.lognormvariate(9.6, 1.1) * skill * (8 if viral else 1) * min(1, .35 + age / 6))
                minv = c.min_views_for(p)
                if minv and final < minv and age >= 2 and r.random() < .75:       # la mayoría de los antiguos llegan al mínimo
                    final = int(minv * r.uniform(1.1, 5))
                s_ = Submission(user_id=u.id, campaign_id=c.id, url=url, platform=p, video_key=f"{p}:{vid}", author=handle,
                                created_at=created, posted_at=created - timedelta(minutes=r.randint(5, 300)), views=final)
                db.session.add(s_)
                plan.append((s_, final, created))
    db.session.flush()
    caps = {c.id: (c.spent or 0) + c.remaining * .55 for c in camps}   # no gastar más del 55 % de lo que queda
    # Historial día a día (curva que sube rápido al principio y se va frenando)
    for s_, _, created in plan:
        final = s_.views or 0
        age_h = max(1, (now - created).total_seconds() / 3600)
        speed = r.uniform(18, 60)
        t = created
        while True:
            t += timedelta(hours=r.choice((6, 12, 24)))
            if t >= now:
                break
            h = (t - created).total_seconds() / 3600
            frac = (1 - math.exp(-h / speed)) / (1 - math.exp(-age_h / speed))
            v = int(final * min(1, frac))
            db.session.add(ViewSnapshot(submission_id=s_.id, views=v, likes=int(v * .062), comments=int(v * .004),
                                        shares=int(v * .006), taken_at=t))
        s_.likes, s_.comments, s_.shares = int(final * r.uniform(.04, .09)), int(final * r.uniform(.002, .006)), int(final * r.uniform(.003, .01))
        s_.views_updated_at = s_.checked_at = now - timedelta(hours=r.randint(1, 5))
    db.session.flush()
    # Estados: los que llegaron al mínimo y llevan tiempo, casi todos aprobados; algunos rechazados; el resto, en curso
    reasons = ["reglas", "menciones", "audio", "calidad", "duplicado"]
    for s_, _, created in sorted(plan, key=lambda x: x[2]):
        c = s_.campaign
        old = (now - created).days >= 2
        if not reached_min(s_, c):
            if old and r.random() < .25:
                s_.status, s_.reject_code = "rechazado", "caducado"
                s_.reject_reason = reject_text("caducado", "No llegó al pago mínimo a tiempo.")
            continue
        if old and r.random() < .1:
            code = r.choice(reasons)
            s_.status, s_.reject_code, s_.reject_reason = "rechazado", code, reject_text(code)
            s_.reviewed_at = created + timedelta(hours=r.randint(5, 30))
            if r.random() < .3:
                s_.appeal_text, s_.appeal_status = "Creo que sí cumple, puse la mención en la descripción.", "pendiente"
                s_.appeal_at = s_.reviewed_at + timedelta(hours=3)
        elif (old or r.random() < .4) and (c.spent or 0) + raw_earning(s_, c) <= caps[c.id]:
            s_.status, s_.reviewed_at = "aprobado", created + timedelta(hours=r.randint(4, 30))
            accrue(s_)
    # Unos cuantos que quieren entrar en una campaña (para la bandeja de solicitudes)
    for u, _, _ in r.sample(users, k=min(4, len(users))):
        free = [c for c in camps if not campaign_member(u.id, c.id)]
        if free:
            c = r.choice(free)
            db.session.add(CampaignMember(user_id=u.id, campaign_id=c.id, status="pendiente",
                                          created_at=now - timedelta(hours=r.randint(2, 30)),
                                          answers=demo_answers(c.question_list, r)))
            db.session.flush()
    # Algún mensaje de soporte y progreso en la formación
    for u, _, _ in r.sample(users, k=min(3, len(users))):
        db.session.add(Message(user_id=u.id, from_admin=False, sender_id=u.id, read_by_admin=False, read_by_user=True,
                               body=r.choice(["¿Cuándo se actualizan las vistas de mi último clip?",
                                              "Hola, ¿puedo subir el mismo clip a Instagram?",
                                              "¿Cuánto tarda en llegar el retiro a Whop?"]),
                               created_at=now - timedelta(hours=r.randint(1, 20))))
    lessons = [ls for c in Course.query.filter_by(published=True).all() for ls in c.visible_lessons]
    for u, _, _ in users:
        for ls in lessons[:r.randint(0, len(lessons))]:
            db.session.add(LessonProgress(user_id=u.id, lesson_id=ls.id, completed_at=now - timedelta(days=r.randint(0, days))))
    db.session.flush()
    all_ids = [c.id for c in Campaign.query.filter(Campaign.status.in_(("activa", "pausada", DIST_STATUS)))]
    real = (Submission.query.filter(Submission.campaign_id.in_(all_ids or [0]), Submission.status != "rechazado")
            .filter(~Submission.id.in_(db.session.query(AudienceStat.submission_id).filter(AudienceStat.submission_id.isnot(None))))
            .all())
    demo_audience(real, r)                 # audiencia de demostración para todos los clips de las campañas (también los reales)
    load_demo_hub(camps, [u for u, _h, _s in users], r, now)
    db.session.commit()
    total = len(plan)
    return f"Demo cargada: {len(users)} clippers y {total} clips de los últimos {days} días."


DEMO_COUNTRY_MIX = [("ES", 42), ("MX", 18), ("AR", 10), ("CO", 8), ("CL", 6), ("US", 5), ("PE", 4), ("VE", 3)]
DEMO_AGES = [("13-17", 14), ("18-24", 38), ("25-34", 28), ("35-44", 12), ("45-54", 5), ("55-64", 2), ("65-", 1)]


def demo_audience(subs, r):
    """Audiencia inventada para los clips de la demo (así se ve cómo queda el apartado con datos)."""
    def mix(base, spread):
        vals = [(k, max(0.5, w * r.uniform(1 - spread, 1 + spread))) for k, w in base]
        tot = sum(v for _k, v in vals)
        return {k: round(v * 100 / tot, 1) for k, v in sorted(vals, key=lambda kv: -kv[1])}
    for s_ in subs:
        fem = r.uniform(38, 64)
        AudienceStat.query.filter_by(submission_id=s_.id, demo=True).delete()
        db.session.add(AudienceStat(platform=s_.platform, handle=s_.author or "", submission_id=s_.id, demo=True,
                                    data=json.dumps({"country": mix(DEMO_COUNTRY_MIX, .45), "age": mix(DEMO_AGES, .35),
                                                     "gender": {"female": round(fem, 1), "male": round(100 - fem, 1)}})))


DEMO_POSTS = {
    "Anuncios": [("📌 ¡Bienvenidos a la campaña! Leed las normas antes de publicar y usad el sonido oficial en TikTok. "
                  "Cualquier duda, por el canal de soporte.", True),
                 ("🚀 Hemos subido el pago por 1.000 vistas en Instagram esta semana. ¡A por ello!", False),
                 ("⏰ Recordatorio: los clips se detectan solos cada día a las 03:00. No hace falta subirlos a mano.", False)],
    "Ideas virales": [("💡 Empezad con la frase más fuerte en los primeros 2 segundos: el gancho es lo que más retiene.", True),
                      ("🔥 Los clips de 15-25 s con subtítulos grandes están funcionando el doble que los largos.", False),
                      ("🎯 Probad el formato «reacción + momento clave»: los 3 vídeos más vistos de la semana lo usan.", False)],
}
DEMO_COMMENTS = ["¡Genial, gracias!", "¿Vale también para YouTube Shorts?", "Lo pruebo hoy mismo 🔥", "Top, esto funciona",
                 "¿Cuántos clips al día recomendáis?", "Gracias por el aviso 🙌"]
DEMO_RULES = ("1. Publica solo en las cuentas verificadas de la campaña.\n2. Usa el sonido oficial y menciona al creador.\n"
              "3. Nada de contenido resubido de otros clippers ni vistas compradas.\n4. Mínimo 10 segundos, formato vertical.\n"
              "5. Los hashtags obligatorios van en la descripción.")
DEMO_MATS = ("folder | Vídeos en bruto | https://drive.google.com/drive/folders/demo | Todo el material sin editar para recortar\n"
             "music | Sonido oficial | https://www.tiktok.com/music/demo | Úsalo en todos los clips de TikTok\n"
             "doc | Guía de estilo | https://docs.google.com/document/d/demo | Subtítulos, colores y tipografía\n"
             "play | Ejemplos que funcionan | https://www.tiktok.com/@demo | Los clips con más vistas de la campaña")


def load_demo_hub(camps, users, r, now):
    """Contenido de demostración en el hub de cada campaña: publicaciones con me gusta y comentarios, llamadas,
    recursos y normas (solo donde estaban vacíos). Se quita con remove_demo()."""
    restore = json.loads(get_setting("demo_hub_restore", "") or "{}")
    for c in camps:
        sections = campaign_channels(c)
        if not c.materials:
            restore.setdefault(str(c.id), {})["materials"] = ""
            c.materials = DEMO_MATS
        if not (c.rules or "").strip() and not c.rules_text:
            restore.setdefault(str(c.id), {})["rules"] = ""
            c.rules = DEMO_RULES
        for ch in [x for s in sections for x in s.live]:
            if ch.kind == "calls":
                madrid = ZoneInfo(APP_TZ)
                nxt = (datetime.now(madrid) + timedelta(days=2)).replace(hour=19, minute=0, second=0, microsecond=0)
                db.session.add(Call(campaign_id=c.id, title="Directo: cómo llegar al mínimo de vistas", demo=True,
                                    starts_at=nxt.astimezone(timezone.utc).replace(tzinfo=None), minutes=60,
                                    link="https://meet.google.com/demo-llamada", notes="Repasamos los clips que mejor funcionan y resolvemos dudas."))
                db.session.add(Call(campaign_id=c.id, title="Bienvenida a la campaña", demo=True, minutes=45,
                                    starts_at=now - timedelta(days=r.randint(4, 9), hours=2),
                                    recording_url="https://www.youtube.com/watch?v=demo"))
            elif ch.kind in ("posts", "rules", "resources"):
                texts = DEMO_POSTS.get(ch.name) or ([("👋 Pasad por aquí para estar al día de todo lo de " + c.song + ".", False)]
                                                    if ch.kind == "posts" else [])
                for k, (body, pin) in enumerate(texts):
                    p_ = Post(channel_id=ch.id, author_id=None, body=body, pinned=pin, demo=True,
                              created_at=now - timedelta(days=k * 3 + r.randint(0, 2), hours=r.randint(0, 20)))
                    db.session.add(p_)
                    db.session.flush()
                    for u in r.sample(users, k=min(len(users), r.randint(3, 12))):
                        db.session.add(PostLike(post_id=p_.id, user_id=u.id))
                    for u in r.sample(users, k=min(len(users), r.randint(0, 3))):
                        db.session.add(PostComment(post_id=p_.id, user_id=u.id, body=r.choice(DEMO_COMMENTS),
                                                   created_at=p_.created_at + timedelta(hours=r.randint(1, 30))))
    for acc in CampaignAccount.query.join(User, User.id == CampaignAccount.user_id).filter(User.email.like(f"%{DEMO_DOMAIN}")):
        if not acc.avatar_url and acc.user.avatar_url:
            acc.avatar_url = acc.user.avatar_url      # foto en «Cuentas TOP»
    set_setting("demo_hub_restore", json.dumps(restore))


def remove_demo_hub():
    pids = [p.id for p in Post.query.filter_by(demo=True)]
    if pids:
        PostLike.query.filter(PostLike.post_id.in_(pids)).delete(synchronize_session=False)
        PostComment.query.filter(PostComment.post_id.in_(pids)).delete(synchronize_session=False)
        Post.query.filter(Post.id.in_(pids)).delete(synchronize_session=False)
    Call.query.filter_by(demo=True).delete(synchronize_session=False)
    AudienceStat.query.filter_by(demo=True).delete(synchronize_session=False)
    for cid, vals in json.loads(get_setting("demo_hub_restore", "") or "{}").items():
        c = db.session.get(Campaign, int(cid))
        if c:
            for k, v in vals.items():
                setattr(c, k, v)
    set_setting("demo_hub_restore", "")


def remove_demo():
    remove_demo_hub()
    demo = User.query.filter(User.email.like(f"%{DEMO_DOMAIN}")).all()
    for u in demo:
        delete_user_account(u)
    db.session.commit()
    return len(demo)


MY_DEMO_NOTICES = [("clip", "Clip aprobado", "Tu clip ya cuenta para el pago."),
                   ("clip", "¡Tu clip va muy bien!", "Ha pasado las 100.000 vistas."),
                   ("campana", "Te han aceptado en la campaña", "Ya puedes subir clips."),
                   ("clip", "Clip rechazado", "No cumplía las reglas de la campaña.")]


def load_my_demo(user, days=21, seed=11):
    """Demo personal: llena la cuenta del admin como si fuera un clipper (campañas, cuentas, clips, vistas y avisos).
    Va marcada aparte (my_demo) y no se mezcla con los clippers de demostración de la plataforma."""
    import random as rnd
    r = rnd.Random(seed)                  # la misma semilla para todos: cada admin ve la misma demo (Mustapha, 24 nov)
    now = datetime.utcnow()
    camps = [c for c in Campaign.query.order_by(Campaign.id).all() if c.status != "finalizada" and not c.exhausted]
    if not camps:
        return "No hay campañas activas con presupuesto: crea alguna antes."
    base = (user.name or "admin").split()[0]
    handle = (viewcounter.clean_handle(base + ".demo").encode("ascii", "ignore").decode() or "admin.demo") + str(user.id)
    plan, n = [], 0
    for c in r.sample(camps, k=min(len(camps), 3)):
        joined = now - timedelta(days=days - r.randint(0, 4), hours=r.randint(0, 23))
        if not campaign_member(user.id, c.id):
            db.session.add(CampaignMember(user_id=user.id, campaign_id=c.id, status="aceptada", created_at=joined,
                                          decided_at=joined + timedelta(hours=r.randint(1, 12)), my_demo=True,
                                          answers=demo_answers(c.question_list, r)))
        plats = c.platform_list[:2] or ["tiktok"]
        for p in plats:
            if not CampaignAccount.query.filter_by(campaign_id=c.id, platform=p, handle=handle).first():
                db.session.add(CampaignAccount(user_id=user.id, campaign_id=c.id, platform=p, handle=handle, status="aceptada",
                                               bio_verified=True, bio_status="Verificada", created_at=joined,
                                               decided_at=joined, my_demo=True))
        for _ in range(r.randint(5, 9)):
            created = joined + timedelta(hours=r.randint(6, max(7, int((now - joined).total_seconds() // 3600) - 2)))
            p = r.choice(plats)
            n += 1
            vid = str(7500000000000000000 + user.id * 100000 + n) if p == "tiktok" else f"MYDEMO{user.id}x{n}"
            url = {"tiktok": f"https://www.tiktok.com/@{handle}/video/{vid}",
                   "instagram": f"https://www.instagram.com/reel/{vid}/",
                   "youtube": f"https://www.youtube.com/shorts/{vid}",
                   "facebook": f"https://www.facebook.com/reel/{vid}"}.get(p, f"https://www.tiktok.com/@{handle}/video/{vid}")
            age = (now - created).total_seconds() / 86400
            final = int(r.lognormvariate(9.8, 1.1) * (6 if r.random() < .12 else 1) * min(1, .35 + age / 6))
            minv = c.min_views_for(p)
            if minv and final < minv and age >= 2 and r.random() < .7:
                final = int(minv * r.uniform(1.1, 5))
            s_ = Submission(user_id=user.id, campaign_id=c.id, url=url, platform=p, video_key=f"{p}:mydemo{user.id}x{n}",
                            author=handle, created_at=created, posted_at=created - timedelta(minutes=r.randint(5, 300)),
                            views=final, my_demo=True)
            db.session.add(s_)
            plan.append((s_, created))
    db.session.flush()
    for s_, created in plan:                                   # historial de vistas (sube rápido y se frena)
        final, age_h, speed, t = s_.views or 0, max(1, (now - created).total_seconds() / 3600), r.uniform(18, 60), created
        while True:
            t += timedelta(hours=r.choice((6, 12, 24)))
            if t >= now:
                break
            frac = (1 - math.exp(-(t - created).total_seconds() / 3600 / speed)) / (1 - math.exp(-age_h / speed))
            v = int(final * min(1, frac))
            db.session.add(ViewSnapshot(submission_id=s_.id, views=v, likes=int(v * .062), comments=int(v * .004),
                                        shares=int(v * .006), taken_at=t))
        s_.likes, s_.comments, s_.shares = int(final * r.uniform(.04, .09)), int(final * r.uniform(.002, .006)), int(final * r.uniform(.003, .01))
        s_.views_updated_at = s_.checked_at = now - timedelta(hours=r.randint(1, 5))
    caps = {c.id: (c.spent or 0) + c.remaining * .25 for c in camps}    # como mucho, el 25 % de lo que queda en cada campaña
    for s_, created in sorted(plan, key=lambda x: x[1]):
        c, old = s_.campaign, (now - created).days >= 2
        if not reached_min(s_, c):
            if old and r.random() < .3:
                s_.status, s_.reject_code = "rechazado", "caducado"
                s_.reject_reason = reject_text("caducado", "No llegó al pago mínimo a tiempo.")
            continue
        if old and r.random() < .12:
            s_.status, s_.reject_code, s_.reject_reason = "rechazado", "reglas", reject_text("reglas")
            s_.reviewed_at = created + timedelta(hours=r.randint(5, 30))
        elif (old or r.random() < .4) and (c.spent or 0) + raw_earning(s_, c) <= caps[c.id]:
            s_.status, s_.reviewed_at = "aprobado", created + timedelta(hours=r.randint(4, 30))
            accrue(s_)
    for i, (kind, title, body) in enumerate(MY_DEMO_NOTICES):
        db.session.add(Notice(user_id=user.id, kind=kind, title=title, body=body, url="/mis-clips", read=i > 1,
                              created_at=now - timedelta(hours=3 + i * 9), my_demo=True))
    demo_audience([s_ for s_, _ in plan], r)
    db.session.commit()
    return f"Tu demo como clipper está cargada: {len(plan)} clips en {len({s_.campaign_id for s_, _ in plan})} campañas."


def remove_my_demo(user):
    """Quita solo la demo personal del admin. Lo que ganaron sus clips vuelve al presupuesto de cada campaña."""
    subs = Submission.query.filter_by(user_id=user.id, my_demo=True).all()
    for s_ in subs:
        if s_.earned and s_.campaign:
            camp = lock_row(Campaign, s_.campaign_id)
            camp.spent = max(0.0, cents((camp.spent or 0) - s_.earned))
    ids = [s_.id for s_ in subs]
    if ids:
        ViewSnapshot.query.filter(ViewSnapshot.submission_id.in_(ids)).delete(synchronize_session=False)
        AudienceStat.query.filter(AudienceStat.submission_id.in_(ids)).delete(synchronize_session=False)
        Submission.query.filter(Submission.id.in_(ids)).delete(synchronize_session=False)
    for model in (CampaignAccount, CampaignMember, Notice):
        model.query.filter_by(user_id=user.id, my_demo=True).delete(synchronize_session=False)
    db.session.commit()
    return len(ids)


def _not_demo(col):
    return db.func.coalesce(col, False) == False  # noqa: E712  (las filas antiguas pueden tener la marca vacía)


def my_real_data(user):
    """Lo REAL del admin como clipper (26 nov, Mustapha: «borrar toda mi información real»): consultas por tabla.
    Fuera quedan la demo (`my_demo`), los planes de distribución (sus cuentas y clips se guardan a nombre del admin que
    los añade, pero son del cliente) y todo lo que hizo como equipo (mensajes a clippers, revisiones, publicaciones)."""
    dist = db.select(Campaign.id).where(Campaign.status == DIST_STATUS)
    dist_accs = db.select(CampaignAccount.handle).where(CampaignAccount.campaign_id.in_(dist), CampaignAccount.handle.isnot(None))
    return {
        "subs": Submission.query.filter(Submission.user_id == user.id, _not_demo(Submission.my_demo),
                                        Submission.campaign_id.notin_(dist)),
        "accounts": CampaignAccount.query.filter(CampaignAccount.user_id == user.id, _not_demo(CampaignAccount.my_demo),
                                                 CampaignAccount.campaign_id.notin_(dist)),
        "members": CampaignMember.query.filter(CampaignMember.user_id == user.id, _not_demo(CampaignMember.my_demo),
                                               CampaignMember.campaign_id.notin_(dist)),
        "waitlist": CampaignWaitlist.query.filter_by(user_id=user.id),
        "payouts": Payout.query.filter_by(user_id=user.id),
        "messages": Message.query.filter_by(user_id=user.id),
        "camp_messages": CampMessage.query.filter_by(user_id=user.id),
        "notices": Notice.query.filter(Notice.user_id == user.id, _not_demo(Notice.my_demo)),
        "lessons": LessonProgress.query.filter_by(user_id=user.id),
        "ignored": IgnoredClip.query.filter_by(user_id=user.id),
        "tokens": ApiToken.query.filter(ApiToken.user_id == user.id, ApiToken.handle.notin_(dist_accs)),
    }


def my_real_summary(user):
    q = my_real_data(user)
    n = {k: v.count() for k, v in q.items()}
    n["handles"] = sum(len(user.handles(p_)) for p_ in PLATFORMS if hasattr(user, f"{p_}_handles"))   # las que salen en Clippers
    paid = q["payouts"].filter(Payout.status == "pagado")
    words = [(n["subs"], "clip", "clips"), (n["accounts"], "cuenta de red social", "cuentas de redes sociales"),
             (n["members"] + n["waitlist"], "campaña", "campañas"), (n["payouts"], "cobro", "cobros"),
             (n["messages"] + n["camp_messages"], "mensaje de soporte", "mensajes de soporte"), (n["notices"], "aviso", "avisos"),
             (n["tokens"], "red conectada", "redes conectadas"), (n["lessons"], "lección vista", "lecciones vistas"),
             (n["ignored"], "clip ignorado", "clips ignorados"), (n["handles"], "cuenta en el perfil", "cuentas en el perfil")]
    parts = [f"{k} {one if k == 1 else many}" for k, one, many in words if k]
    text = (", ".join(parts[:-1]) + " y " + parts[-1]) if len(parts) > 1 else "".join(parts)
    return {**n, "text": text,
            "earned": cents(q["subs"].with_entities(db.func.coalesce(db.func.sum(Submission.earned), 0)).scalar() or 0),
            "paid": cents(paid.with_entities(db.func.coalesce(db.func.sum(Payout.amount), 0)).scalar() or 0),
            "busy": q["payouts"].filter(Payout.status.in_(("solicitado", "procesando"))).count(),
            "total": sum(n.values())}


def delete_my_real_data(user):
    """Borra lo real del admin como clipper y deja su cuenta, su perfil, su Whop y la demo. Devuelve el resumen de antes.
    Lo que ganaron sus clips vuelve al presupuesto de cada campaña, salvo si ya cobró algo de verdad: entonces se queda
    como gastado (si volviera, el creador lo pagaría dos veces)."""
    info = my_real_summary(user)
    if info["busy"]:
        raise ValueError("Tienes un cobro en marcha. Espera a que termine (pagado o rechazado) y vuelve a probar.")
    q = my_real_data(user)
    subs = q["subs"].all()
    if not info["paid"]:
        for s_ in subs:
            if s_.earned and s_.campaign:
                camp = lock_row(Campaign, s_.campaign_id)
                camp.spent = max(0.0, cents((camp.spent or 0) - s_.earned))
    ids = [s_.id for s_ in subs]
    if ids:
        ViewSnapshot.query.filter(ViewSnapshot.submission_id.in_(ids)).delete(synchronize_session=False)
        AudienceStat.query.filter(AudienceStat.submission_id.in_(ids)).delete(synchronize_session=False)
        Submission.query.filter(Submission.id.in_(ids)).delete(synchronize_session=False)
    for m in q["members"].all():           # si la demo usa esa campaña, la entrada pasa a ser de la demo (se quita con ella)
        if (Submission.query.filter_by(user_id=user.id, campaign_id=m.campaign_id, my_demo=True).first()
                or CampaignAccount.query.filter_by(user_id=user.id, campaign_id=m.campaign_id, my_demo=True).first()):
            m.my_demo = True
        else:
            db.session.delete(m)
    keep_payment_history(user, q["payouts"].all())
    for key in ("accounts", "waitlist", "payouts", "messages", "camp_messages", "notices", "lessons", "ignored", "tokens"):
        for row in q[key].all():
            db.session.delete(row)
    for p_ in PLATFORMS:                       # las cuentas guardadas en su perfil (las de la lista de Clippers)
        if hasattr(user, f"{p_}_handles"):
            setattr(user, f"{p_}_handles", "")
    return info


def test_users():
    """Usuarios reales (no de demostración) que no son administradores: los que se han registrado para probar la web."""
    return (User.query.filter(User.is_admin.is_(False), ~User.email.like(f"%{DEMO_DOMAIN}"))
            .order_by(User.created_at.desc()).all())


def test_users_summary(limit=50):
    """Para el Panel técnico: cuántos usuarios reales hay y los últimos, con sus clips contados en la base de datos.
    (Antes se cargaban todos y sus clips uno a uno: con 10.000 usuarios el Panel técnico tardaba 20 s.)"""
    q = User.query.filter(User.is_admin.is_(False), ~User.email.like(f"%{DEMO_DOMAIN}"))
    n_clips = (db.session.query(Submission.user_id, db.func.count(Submission.id).label("n"))
               .group_by(Submission.user_id).subquery())
    rows = (q.outerjoin(n_clips, n_clips.c.user_id == User.id).add_columns(db.func.coalesce(n_clips.c.n, 0))
            .order_by(User.created_at.desc()).limit(limit).all())
    return {"n": q.count(), "rows": [(u, n) for u, n in rows if not role_for(u.email)]}


@app.route("/admin/ajustes/borrar-mis-datos", methods=["POST"])
@admin_required
def admin_delete_my_data():
    """Solo el técnico. Borra lo real como clipper de una cuenta de ADMIN (la suya u otra suya que antes fue clipper,
    26 nov: «NO SE ELIMINÓ NADA» porque los clips eran de otra cuenta de admin). A un clipper normal se le borra la
    cuenta entera desde su ficha. No hace falta ALLOW_WIPE: no toca a ningún clipper."""
    if not is_tech():
        abort(403)
    target = db.session.get(User, request.form.get("uid", type=int) or current_user.id)
    if not target or not target.is_admin:
        flash("Eso solo vale para cuentas de administrador.", "error")
        return redirect(settings_url("datos"))
    if (request.form.get("confirm") or "").strip().upper() != "ELIMINAR":
        flash("Para borrar los datos, escribe ELIMINAR en la casilla.", "error")
        return redirect(settings_url("datos"))
    try:
        info = delete_my_real_data(target)
    except ValueError as e:
        db.session.rollback()
        flash(str(e), "error")
        return redirect(settings_url("datos"))
    audit("mis_datos_borrados", f"{target.email} · {info['subs']} clips · {info['accounts']} cuentas · {info['members']} campañas · "
                                f"{info['payouts']} cobros · {info['messages'] + info['camp_messages']} mensajes")
    db.session.commit()
    who = "tus datos reales" if target.id == current_user.id else f"los datos reales de {target.name}"
    flash(f"Listo: se han borrado {who} como clipper ({info['text'] or 'nada'}). La cuenta de admin, el perfil, el Whop y la demo "
          "siguen igual.", "ok")
    return redirect(settings_url("datos"))


@app.route("/admin/ajustes/borrar-usuarios", methods=["POST"])
@admin_required
def admin_delete_test_users():
    """Borra de una vez todos los usuarios reales de prueba con todo lo suyo. Los de demostración y los admins se quedan."""
    if (current_user.admin_role or "owner") != "owner" or not is_tech():
        abort(403)
    if not ALLOW_WIPE:                    # con clippers reales esto borraría a todos y lo que se les debe: igual que «Borrar datos»
        flash("Borrar usuarios está desactivado en la web real. Para activarlo un momento, añade ALLOW_WIPE=1 en Railway.", "error")
        return redirect(settings_url("datos"))
    if (request.form.get("confirm") or "").strip().upper() != "ELIMINAR":
        flash("Para borrar los usuarios, escribe ELIMINAR en la casilla.", "error")
        return redirect(settings_url("datos"))
    users = [u for u in test_users() if not role_for(u.email)]      # por si alguien es admin y aún no ha vuelto a entrar
    for u in users:
        delete_user_account(u)
    audit("usuarios_prueba_borrados", f"{len(users)} usuarios")
    db.session.commit()
    flash(f"Se han borrado {len(users)} usuarios con todos sus datos. Los de demostración y los administradores siguen igual.", "ok")
    return redirect(settings_url("datos"))


def has_my_demo(user):
    return bool(Submission.query.filter_by(user_id=user.id, my_demo=True).first())


def my_demo_skip():
    """Admins a los que el técnico les quitó la demo uno a uno (26 nov): no la vuelven a recibir."""
    return {int(x) for x in (get_setting("my_demo_skip", "") or "").split(",") if x.strip().isdigit()}


def give_my_demo(user):
    """Si la demo de los administradores está puesta, el admin que entra por primera vez también la recibe."""
    if user.is_admin and get_setting("my_demo_all") == "1" and not has_my_demo(user) and user.id not in my_demo_skip():
        try:
            load_my_demo(user)
        except Exception:  # noqa: BLE001
            db.session.rollback()
            log.warning("No se pudo cargar la demo del admin %s", user.id, exc_info=True)


@app.route("/admin/ajustes/mi-demo", methods=["POST"])
@admin_required
def admin_my_demo():
    """Demo como clipper para TODOS los administradores a la vez, con los mismos datos (Mustapha, 24 nov)."""
    admins = User.query.filter_by(is_admin=True).order_by(User.id).all()
    accion, skip = request.form.get("accion"), my_demo_skip()
    if accion in ("quitar_uno", "poner_uno"):          # a un admin concreto (26 nov, Mustapha)
        target = db.session.get(User, request.form.get("uid", type=int) or 0)
        if not target or not target.is_admin:
            abort(404)
        if accion == "quitar_uno":
            n = remove_my_demo(target)
            skip.add(target.id)
            msg = f"Demo quitada a {target.name} ({n} clips). No la volverá a recibir."
        else:
            skip.discard(target.id)
            if get_setting("my_demo_all") == "1" and not has_my_demo(target):
                load_my_demo(target)
            msg = f"{target.name} vuelve a tener la demo."
        set_setting("my_demo_skip", ",".join(str(i) for i in sorted(skip)))
        audit("mi_demo_" + ("quitada" if accion == "quitar_uno" else "cargada"), f"{target.email}")
        db.session.commit()
        flash(msg, "ok")
        return redirect(settings_url("datos"))
    if accion == "quitar":
        n = sum(remove_my_demo(u) for u in admins)
        set_setting("my_demo_all", "")
        audit("mi_demo_quitada", f"{n} clips · {len(admins)} admins")
        db.session.commit()
        flash(f"Demo como clipper quitada a todos los administradores ({n} clips). La demo de la plataforma y lo real siguen igual.", "ok")
    else:
        todo = [u for u in admins if not has_my_demo(u) and u.id not in skip]
        msg = ""
        for u in todo:
            msg = load_my_demo(u)
        set_setting("my_demo_all", "1")
        audit("mi_demo_cargada", f"{len(todo)} admins · {msg}")
        db.session.commit()
        if todo and msg.startswith("No hay"):
            flash(msg, "error")
        else:
            flash(f"Demo como clipper cargada a {len(admins)} {'administrador' if len(admins) == 1 else 'administradores'}, "
                  "con los mismos datos. Los que entren por primera vez también la tendrán.", "ok")
    return redirect(settings_url("datos"))


@app.route("/admin/ajustes/demo", methods=["POST"])
@admin_required
def admin_demo():
    if request.form.get("accion") == "quitar":
        n = remove_demo()
        audit("demo_quitada", f"{n} clippers")
        db.session.commit()
        flash(f"Datos de demostración quitados ({n} clippers). Lo real sigue igual.", "ok")
    else:
        if User.query.filter(User.email.like(f"%{DEMO_DOMAIN}")).first():
            flash("Ya hay datos de demostración. Quítalos primero si quieres volver a cargarlos.", "error")
        else:
            msg = load_demo()
            audit("demo_cargada", msg)
            db.session.commit()
            flash(msg, "ok")
    return redirect(settings_url("datos"))


def owed_total():
    """Lo que la plataforma aún tiene que pagar a los clippers por Whop (ganado en clips aprobados − ya enviado)."""
    earned = (db.session.query(db.func.coalesce(db.func.sum(Submission.earned), 0))
              .filter(Submission.status == "aprobado").scalar() or 0)
    sent = (db.session.query(db.func.coalesce(db.func.sum(Payout.amount), 0))
            .filter(Payout.status.in_(("pagado", "procesando"))).scalar() or 0)
    return cents(float(earned) - float(sent))


def tech_alerts():
    """Avisos técnicos para el panel técnico: [(nivel, título, texto)]. Nivel: error · aviso."""
    out = []
    if clippers_here() and creators_on():
        try:
            short = json.loads(get_setting("creators_short_list", "[]") or "[]")
        except ValueError:
            short = []
        if short:
            out.append(("error", "A algún creador no le llega el saldo de Whop", " · ".join(short[:5]) +
                        ". Sus retiros se quedan esperando hasta que meta saldo."))
    lonely = Campaign.query.filter(Campaign.status == "activa", Campaign.creator_id.is_(None)).count() if clippers_here() else 0
    if lonely:
        out.append(("aviso", f"{lonely} {'campaña activa' if lonely == 1 else 'campañas activas'} sin creador",
                    "Se pagarían desde la cuenta principal. En cada campaña, elige en «Paga desde el Whop de» qué creador paga."))
    try:
        day = datetime.utcnow() - timedelta(hours=24)
        n_err = (ErrorLog.query.filter(db.func.coalesce(ErrorLog.last_at, ErrorLog.created_at) >= day,
                                       ErrorLog.kind.in_(("servidor", "tarea", "navegador", "google"))).count())
        if n_err:
            out.append(("error", f"Fallos en las últimas 24 h: {n_err}",
                        "Mira qué pasó en «Ver los últimos», en «Buscar un error por su código», aquí arriba."))
    except Exception:
        db.session.rollback()
    slow = slow_pages()
    if slow:
        ep, n, worst = slow[0]
        out.append(("aviso", f"Páginas lentas en las últimas 24 h: {sum(r[1] for r in slow)}",
                    f"La que más: «{ep}», {n} {'vez' if n == 1 else 'veces'}, hasta {worst / 1000:.1f} s".replace(".", ",")
                    + (f". También: {', '.join(r[0] for r in slow[1:4])}." if len(slow) > 1 else ".")))
    if PRODUCTION and not SENTRY_DSN:
        out.append(("aviso", "Sin aviso automático de errores", "Crea una cuenta gratuita en Sentry y pon su dirección en la variable SENTRY_DSN de Railway: cada fallo te llegará con página, usuario y línea."))
    if PRODUCTION and not mail_ready():
        out.append(("aviso", "Sin correo: no se puede recuperar la contraseña", "Pon RESEND_API_KEY y MAIL_FROM en Railway (Railway no deja enviar correo normal en el plan Hobby) y aparecerá «He olvidado mi contraseña» en el acceso."))
    if not viewcounter.APIFY_TOKEN:
        out.append(("error", "Falta la clave de Apify", "Sin APIFY_TOKEN no se leen las vistas de los clips."))
    li_ = legal_info()
    if not (li_["owner"] and li_["nif"] and li_["address"]):
        out.append(("aviso", "Faltan los datos del aviso legal", "En España la web tiene que decir quién es el titular (nombre, NIF y domicilio). Ponlos en Panel técnico → Datos."))
    if not clippers_here():
        pass                                                    # al equipo no se le paga nada por Whop
    elif not WHOP_API_KEY:
        out.append(("error", "Falta la clave de Whop", "Sin WHOP_API_KEY los clippers no pueden cobrar."))
    elif whop_company_id():
        bal, err = whop_balance(None)
        owed = owed_total()
        if bal is not None and bal + CENT < owed:
            out.append(("error", "Pendiente de saldo en Whop",
                        f"Tu Whop tiene {money(bal)} y se deben {money(owed)} a los clippers. Faltan {money(cents(owed - bal))}: "
                        "los retiros esperarán hasta que recargues."))
        elif bal is None and err:
            out.append(("aviso", "No se puede leer el saldo de Whop", err))
    last = get_setting("last_refresh_at", "")
    try:
        late = 26 if REFRESH_AT else (REFRESH_HOURS * 2 + 1 if REFRESH_HOURS else 0)
        if late and last and datetime.utcnow() - datetime.fromisoformat(last) > timedelta(hours=late):
            out.append(("aviso", "Las vistas llevan tiempo sin actualizarse", f"Última lectura: {get_setting('last_refresh', '—')}"))
    except ValueError:
        pass
    try:
        dfr = json.loads(get_setting("apify_deferred", "") or "{}")
    except ValueError:
        dfr = {}
    if dfr.get("n") and dfr.get("day") == _local().strftime("%Y-%m-%d"):
        out.append(("aviso", "Tope diario de Apify alcanzado",
                    f"Hoy quedaron {dfr['n']} clips sin leer (se leen mañana, los más atrasados primero). "
                    "Si pasa a menudo, sube el tope en Panel técnico → Búsqueda de clips, o conecta las APIs oficiales."))
    run = _refresh_run()
    if run["tries"] >= REFRESH_TRIES and not run.get("done"):
        out.append(("error", "La lectura diaria de hoy no ha terminado",
                    f"Se intentó {REFRESH_TRIES} veces y no se completó: hoy no se han leído vistas ni repartido dinero. "
                    "Pulsa «Actualizar vistas ahora» y, si vuelve a fallar, mira los logs de Railway."))
    if search_engine() == "ytdlp":
        try:
            st = json.loads(get_setting("ytdlp_stats", "{}") or "{}")
        except ValueError:
            st = {}
        if st.get("fail") and st.get("fail", 0) >= max(1, st.get("ok", 0)):
            out.append(("aviso", "yt-dlp está fallando hoy",
                        f"{st['fail']} cuentas no se pudieron leer con yt-dlp (se buscaron con Apify). "
                        f"Puede que TikTok/YouTube estén bloqueando el servidor. Último error: {(st.get('errors') or ['—'])[0]}"))
    bad = Submission.query.filter(Submission.views_error != "", Submission.status != "rechazado").count()
    if bad:
        out.append(("aviso", f"{bad} clips sin poder leer sus vistas", "Puede ser un vídeo borrado o privado, o un fallo de Apify. Míralos en «Clips por revisar»."))
    failed = Payout.query.filter(Payout.error != "", Payout.created_at >= datetime.utcnow() - timedelta(days=7)).count()
    if failed:
        out.append(("aviso", f"{failed} pagos de Whop fallidos esta semana", "El motivo está en Retiros → «Últimos pagos que Whop no pudo enviar»."))
    if not VAPID_PUBLIC_KEY and CLIPPER_PUSH:
        out.append(("aviso", "Avisos al móvil sin activar", "Falta la clave de avisos en Railway."))
    if not bunny_ready():
        out.append(("aviso", "Vídeos sin activar (Bunny)", "Faltan BUNNY_LIBRARY_ID y BUNNY_API_KEY: la formación y la vista previa de los clips usan el reproductor de cada red."))
    if not TECH_EMAILS:
        out.append(("aviso", "Panel técnico abierto a todos los dueños", "Pon tu correo en la variable TECH_EMAILS de Railway para que solo lo veas tú."))
    return out


def tech_alert_count():
    try:                                             # 2 min guardado: tech_alerts pregunta a Whop su saldo y, si Whop va lento,
        return (ttl_cache("tech_alert_count", 120,   # cada página del panel esperaba (auditoría 24 nov)
                          lambda: sum(1 for lvl, _, _ in tech_alerts() if lvl == "error")) if is_tech() else 0)
    except Exception:  # noqa: BLE001
        return 0


def _whop_state():
    from itsdangerous import URLSafeTimedSerializer
    return URLSafeTimedSerializer(app.secret_key, salt="whop-connect")


def whop_redirect_uri():
    return (BASE_URL or request.url_root.rstrip("/")) + "/auth/whop/callback"


@app.route("/cobros/whop/conectar")
@login_required
def whop_connect():
    """«Conectar con Whop»: el clipper entra en su Whop y autoriza; así no se puede equivocar de cuenta."""
    if not WHOP_CLIENT_ID:
        flash("Aún no se puede conectar con el botón: escribe tu usuario de Whop.", "error")
        return redirect(url_for("account", _anchor="cobro"))
    import base64
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    session["whop_pkce"] = verifier
    state = _whop_state().dumps({"u": current_user.id, "n": secrets.token_urlsafe(8)})
    params = {"response_type": "code", "client_id": WHOP_CLIENT_ID, "redirect_uri": whop_redirect_uri(),
              "scope": "openid profile", "state": state, "nonce": secrets.token_urlsafe(12),
              "code_challenge": challenge, "code_challenge_method": "S256"}
    return redirect("https://api.whop.com/oauth/authorize?" + urlencode(params))


@app.route("/auth/whop/callback")
@login_required
def whop_callback():
    from itsdangerous import BadSignature
    back = redirect(url_for("account", _anchor="cobro"))
    if request.args.get("error"):
        _flask_flash("Has cancelado la conexión con Whop.", "error")
        return back
    try:
        st = _whop_state().loads(request.args.get("state", ""), max_age=900)
    except BadSignature:
        st = None
    verifier = session.pop("whop_pkce", "")
    if not st or st.get("u") != current_user.id or not verifier or not request.args.get("code"):
        code = note_error("no se pudo comprobar la vuelta de Whop (conectar cuenta)", kind="aviso",
                          detail=f"state={'ok' if st else 'mal'} verifier={'sí' if verifier else 'no'}")
        _flask_flash(f"No se pudo conectar con Whop. Inténtalo otra vez. (Código {code})", "error")
        return back
    body = {"grant_type": "authorization_code", "code": request.args["code"], "redirect_uri": whop_redirect_uri(),
            "client_id": WHOP_CLIENT_ID, "code_verifier": verifier}
    if WHOP_CLIENT_SECRET:
        body["client_secret"] = WHOP_CLIENT_SECRET
    try:
        tok = requests.post("https://api.whop.com/oauth/token", json=body, timeout=15).json()
        info = requests.get("https://api.whop.com/oauth/userinfo", timeout=15,
                            headers={"Authorization": f"Bearer {tok.get('access_token', '')}"}).json()
    except (requests.RequestException, ValueError):
        import traceback
        code = note_error("Whop no respondió al conectar la cuenta", traceback.format_exc(), kind="aviso")
        _flask_flash(f"Whop no respondió. Inténtalo otra vez. (Código {code})", "error")
        return back
    uid, uname = str(info.get("sub") or ""), str(info.get("preferred_username") or "").lstrip("@")
    if not uid.startswith("user_"):
        code = note_error("Whop no devolvió la cuenta al conectar", f"token={ {k: tok.get(k) for k in ('error', 'error_description')} }",
                          kind="aviso")
        _flask_flash(f"No se pudo conectar con Whop. Inténtalo otra vez. (Código {code})", "error")
        return back
    set_whop(current_user, uid, uname or uid)
    db.session.commit()
    audit("whop_conectado", f"@{current_user.whop_username} ({uid})")
    _flask_flash(f"Whop conectado: @{current_user.whop_username}. Cuando retires, el dinero te llegará al momento.", "ok")
    return back


@app.route("/admin/ajustes/probar-app-whop", methods=["POST"])
@admin_required
def admin_whop_app_test():
    """Prueba de la opción 2: pagar con la clave de la APP desde el saldo de la empresa del creador que la instaló."""
    if not WHOP_APP_API_KEY:
        flash("Falta WHOP_APP_API_KEY en las variables de Railway.", "error")
        return redirect(settings_url("pagos"))
    biz = (request.form.get("company") or "").strip()
    username = (request.form.get("username") or "").strip().lstrip("@")
    amount = parse_float(request.form.get("amount"), 0) or 0
    if not biz.startswith("biz_") or not re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", username) or not (0 < amount <= 5):
        flash("Pon el código biz_ de la empresa, un usuario de Whop y una cantidad entre 0,01 y 5 $.", "error")
        return redirect(settings_url("pagos"))
    auth = {"Authorization": f"Bearer {WHOP_APP_API_KEY}"}
    steps = []
    ok, code, data = whop_call("GET", f"/users/{username}", headers=auth)
    steps.append(("1. Buscar al usuario que recibe", ok, code, data))
    user_id = str(data.get("id", "")) if ok and isinstance(data, dict) else ""
    if user_id.startswith("user_"):
        key = f"apptest-{secrets.token_hex(8)}"
        body = {"type": "balance", "amount": round(amount, 2), "currency": "usd", "origin_id": biz,
                "destination_id": user_id, "notes": f"Prueba app · {APP_NAME}"[:50], "idempotence_key": key}
        ok2, code2, data2 = whop_call("POST", "/transfers", json=body, headers={**auth, "Idempotency-Key": key})
        steps.append(("2. Enviar el pago desde la empresa del creador", ok2, code2, data2))
        success = ok2 and str((data2 or {}).get("status", "")).lower() != "failed"
    else:
        success = False
    audit("Prueba app de Whop", f"{biz} → @{username} {amount} $ · {'OK' if success else 'falló'}")
    db.session.commit()
    result = {"success": success, "steps": [(t, o, c, json.dumps(d, ensure_ascii=False, indent=2)[:3000]) for t, o, c, d in steps],
              "company": biz, "username": username, "amount": amount}
    return admin_settings(app_test=result)


def process_cover(file):
    """Valida la imagen y la vuelve a guardar limpia (sin datos ocultos) y a un tamaño razonable."""
    from PIL import Image, UnidentifiedImageError
    try:
        img = Image.open(file.stream, formats=IMG_FORMATS)
        img.verify()
        file.stream.seek(0)
        img = Image.open(file.stream, formats=IMG_FORMATS)
        img = img.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) + IMG_BOMB:
        return None
    img.thumbnail((1200, 1200))
    out = io.BytesIO()
    img.save(out, "WEBP", quality=82, method=6)        # WebP: pesa mucho menos que JPG con la misma calidad
    return out.getvalue()


def _campaign_from_form(camp):
    camp.song = request.form.get("song", "").strip()[:200]
    camp.artist = request.form.get("artist", "").strip()[:200]
    if "apply_form_url" in request.form:
        fu = (request.form.get("apply_form_url") or "").strip()[:500]
        camp.apply_form_url = fu if fu.startswith("https://") else ""
    mat_text = request.form.get("materials", "")
    if "mat_url" in request.form:                      # editor de recursos: icono, nombre, enlace y descripción
        lines = []
        for ico, name, url, desc in zip(request.form.getlist("mat_icon"), request.form.getlist("mat_name"),
                                        request.form.getlist("mat_url"), request.form.getlist("mat_desc")):
            clean = lambda t: " ".join((t or "").replace("|", "/").split())  # noqa: E731
            url = clean(url)
            if not url.startswith(("https://", "http://")):
                continue
            ico = ico if ico in RESOURCE_ICONS else "link"
            lines.append(f"{ico} | {clean(name)[:80]} | {url[:400]} | {clean(desc)[:200]}".rstrip(" |"))
        mat_text = "\n".join(lines[:12])
    if "cover_url" in request.form:                    # (antes se podía pegar un enlace; ahora solo se sube la imagen)
        cover_url = request.form.get("cover_url", "").strip()[:500]
        camp.cover_url = cover_url if cover_url.startswith("https://") else ""
    mats = []
    for line in mat_text.splitlines()[:12]:
        if any(p.strip().startswith(("https://", "http://")) for p in line.split("|")) and len(line) <= 800:
            mats.append(line.strip())
    camp.materials = "\n".join(mats)
    camp.sound_url = ""          # el enlace antiguo pasa a la lista de materiales
    camp.rules = request.form.get("rules", "").strip()[:8000]
    if "stats_form" in request.form:
        camp.stats_note = (request.form.get("stats_note") or "").strip()[:300]
    camp.rules_required = ""      # ahora todo va en un solo campo
    camp.rules_forbidden = ""
    qs = [q.strip()[:300] for q in (request.form.get("join_questions") or "").splitlines() if q.strip()]
    camp.join_questions = "\n".join(qs[:MAX_QUESTIONS])
    chosen = [p for p in PLATFORMS if request.form.get(f"pf_{p}")] or ["tiktok"]
    per = {p: parse_float(request.form.get(f"rate_k_{p}")) for p in PLATFORMS}
    if any(per[p] for p in chosen):                     # un pago distinto por cada red (por cada 1.000 vistas)
        for p in PLATFORMS:
            v = per[p] if p in chosen else None
            setattr(camp, f"rate_{p}", round(v * 1000, 4) if v and v > 0 else None)
        camp.rate = max((getattr(camp, f"rate_{p}") or 0) for p in chosen)
        for p in chosen:                                # una red sin precio cobra lo mismo que la que más paga
            if not getattr(camp, f"rate_{p}"):
                setattr(camp, f"rate_{p}", camp.rate)
    else:
        if request.form.get("rate_k") is not None:      # un único pago para todas las redes
            camp.rate = round((parse_float(request.form.get("rate_k"), 0) or 0) * 1000, 4)
        else:
            camp.rate = parse_float(request.form.get("rate"), 0) or 0
        for p in PLATFORMS:
            setattr(camp, f"rate_{p}", None)
    camp.budget = parse_float(request.form.get("budget"), 0) or 0
    if request.form.get("min_pay") is not None:         # y el pago mínimo por clip en dinero
        mp = parse_float(request.form.get("min_pay"), 0) or 0
        camp.min_views = int(math.ceil(mp * 1_000_000 / camp.rate)) if mp > 0 and camp.rate > 0 else 0
    else:
        camp.min_views = max(int(parse_float(request.form.get("min_views"), 0) or 0), 0)
    max_pv = parse_float(request.form.get("max_per_video"))
    camp.max_per_video = max_pv if max_pv and max_pv > 0 else None
    if any(request.form.get(f"min_k_{p}") is not None for p in PLATFORMS):   # mínimo y máximo de cada red
        for p in PLATFORMS:
            on = p in chosen
            mn = parse_float(request.form.get(f"min_k_{p}"))
            mx = parse_float(request.form.get(f"max_k_{p}"))
            setattr(camp, f"min_{p}", round(mn, 2) if on and mn and mn > 0 else (0.0 if on else None))
            setattr(camp, f"max_{p}", round(mx, 2) if on and mx and mx > 0 else (0.0 if on else None))
        camp.min_views, camp.max_per_video = 0, None   # ya no se usa el general
    else:
        for p in PLATFORMS:
            setattr(camp, f"min_{p}", None)
            setattr(camp, f"max_{p}", None)
    camp.platforms = ",".join(p for p in PLATFORMS if request.form.get(f"pf_{p}")) or "tiktok"
    if "creator_id" in request.form:                   # «Paga desde el Whop de» (se perdió el 3 nov; vuelve el 24 nov)
        crid = request.form.get("creator_id", type=int)
        camp.creator_id = crid if crid and db.session.get(Creator, crid) else None
    status = request.form.get("status", "activa")
    status = status if status in ("activa", "pausada", "finalizada") else "activa"
    if REQUIRE_CREATOR and status == "activa" and not camp.creator_id and (not camp.id or camp.status != "activa"):
        return NO_CREATOR_MSG
    if status == "finalizada" and camp.id and camp.status != "finalizada":
        close_campaign(camp, current_user.id)          # al cerrarla, los clippers ya pueden retirar
    camp.status = status
    if not request.form.get("wizard"):                 # el formulario antiguo traía estas casillas
        camp.featured = bool(request.form.get("featured"))
        was_full, camp.full = camp.full, bool(request.form.get("full"))
        if was_full and not camp.full:
            camp.spots_opened_at = datetime.utcnow()
    if request.form.get("wizard"):                     # opciones del asistente de campaña
        camp.kind, camp.category = "clipping", "streamer"
        camp.max_members = max(int(parse_float(request.form.get("max_members"), 0) or 0), 0)
        if not camp.low_budget:
            camp.low_alert_sent = False
    file = request.files.get("cover_file")
    if file and file.filename:
        data = process_cover(file)
        if not data:
            return "La portada tiene que ser una imagen válida (JPG, PNG o WEBP)."
        camp.cover_data, camp.cover_mime = data, "image/webp"
        camp.cover_version = (camp.cover_version or 0) + 1
        try:
            camp.cover_tint, camp.cover_lqip = _cover_meta(data)
            camp.cover_meta_v = camp.cover_version
        except Exception:  # noqa: BLE001
            log.exception("No se pudo preparar la miniatura de la portada")
    if request.form.get("remove_cover"):
        camp.cover_data, camp.cover_version = None, 0
    if not (camp.song and camp.artist and camp.rate > 0 and camp.budget > 0):
        return "Faltan datos: nombre, creador, pago por cada 1.000 vistas y presupuesto."
    if camp.budget < (camp.spent or 0):
        return f"El presupuesto no puede ser menor que lo ya repartido ({money(camp.spent)})."
    for p in camp.platform_list:
        if camp.max_for(p) and camp.min_for(p) > camp.max_for(p):
            return f"En {PLATFORMS[p]} el pago mínimo por clip no puede ser mayor que el máximo."
    return None


@app.route("/admin/campana/nueva", methods=["GET", "POST"])
@app.route("/admin/campana/<int:cid>/editar", methods=["GET", "POST"])
@staff_required(lambda kw: kw.get("cid"))
def admin_campaign_form(cid=None):
    camp = db.session.get(Campaign, cid) if cid else Campaign(platforms="tiktok,instagram,youtube", status="activa",
                                                              category="streamer", spent=0.0)
    lead = db.session.get(CampaignLead, request.args.get("solicitud", type=int) or 0) if not cid else None
    if lead and request.method == "GET":       # crear campaña a partir de una solicitud
        camp.song, camp.artist = "", lead.brand
        camp.sound_url = lead.link if lead.link.startswith(("https://", "http://")) else ""
    if cid and not camp:
        abort(404)
    as_mod = bool(cid) and acting_as_mod()
    keep = {}
    if as_mod:                                  # lo que el mod no puede cambiar se queda como estaba, mande lo que mande
        locked = ["featured", "creator_id", "category", "kind"]
        if not mod_can(current_user, cid, "dinero"):
            locked += [c.name for c in Campaign.__table__.columns
                       if c.name.startswith(("rate", "min_", "max_")) and c.name != "max_members"]
            locked += ["budget", "spent", "platforms", "bonus_per_clip", "earn_days", "expire_days"]
        if not mod_can(current_user, cid, "estado"):
            locked += ["status", "ended_at"]
        keep = {k: getattr(camp, k) for k in locked if hasattr(camp, k)}
    if request.method == "POST":
        error = _campaign_from_form(camp)
        for k, v in keep.items():
            setattr(camp, k, v)
        if not error:
            if camp.status == "activa" and camp.exhausted and cid:
                return_msg = "Guardada, pero sigue sin presupuesto libre: súbelo para reactivarla."
                camp.status = "finalizada"
            else:
                return_msg = "Campaña guardada."
                if camp.status != "finalizada":
                    camp.ended_at = None
            if not camp.report_token:
                camp.report_token = secrets.token_urlsafe(18)
            if not cid:
                db.session.add(camp)
            db.session.flush()
            if camp.featured:
                Campaign.query.filter(Campaign.id != camp.id).update({"featured": False})
            from_lead = db.session.get(CampaignLead, request.args.get("solicitud", type=int) or 0) if not cid else None
            if from_lead:
                lead_set_status(from_lead, "convertida")
            if not cid and camp.status == "activa":
                announce_campaign(camp)
            audit("campaña_creada" if not cid else "campaña_editada",
                  f"#{camp.id} {camp.song} · {money(camp.rate, 0)}/1M · presupuesto {money(camp.budget, 0)} · {camp.status}")
            db.session.commit()
            if from_lead:
                ghl_send_now(from_lead)
            flash(return_msg, "ok")
            return redirect(url_for("admin_campaign", cid=camp.id))
        db.session.rollback()
        flash(error, "error")
        if cid:
            camp = db.session.get(Campaign, cid)
    return render_template("admin/campaign_form.html", camp=camp, editing=bool(cid), creators=Creator.query.order_by(Creator.name).all(),
                           can={k: perm_ok(cid, k) for k in ("dinero", "estado", "csv")} if cid else {"dinero": True, "estado": True, "csv": True},
                           pend=pending_by_campaign().get(cid, {}) if cid else {}, sec="ajustes")


def home_feature():
    """Qué sale en el bloque grande del Inicio: una campaña, un anuncio general o nada ("" = la campaña más nueva)."""
    try:
        d = json.loads(get_setting("home_feature", "") or "{}")
    except ValueError:
        d = {}
    return {"mode": d.get("mode", ""), "campaign_id": d.get("campaign_id"), "title": d.get("title", ""),
            "body": d.get("body", ""), "btn_text": d.get("btn_text", ""), "btn_url": d.get("btn_url", ""),
            "image_v": d.get("image_v", 0)}


WA_GROUP_RE = re.compile(r"^https://chat\.whatsapp\.com/[A-Za-z0-9]+/?(\?[\w=&.-]*)?$")


@app.route("/admin/destacado", methods=["GET", "POST"])
@admin_required
def admin_featured():
    hf = home_feature()
    act = request.form.get("act") if request.method == "POST" else ""
    if act == "tiles":                                 # imágenes de la portada pública: enlaces de vídeos
        known = {t.url for t in LandingTile.query.all()}
        links = [viewcounter.normalize_url(l.strip(), resolve=False) for l in (request.form.get("links") or "").split()
                 if l.strip().startswith("http")]
        bad = [l for l in links if not viewcounter.detect_platform(l)]
        new = [l for l in dict.fromkeys(links) if l not in known and l not in bad][:40]
        for l in new:
            db.session.add(LandingTile(url=l[:500]))
        db.session.commit()
        if new:
            threading.Thread(target=load_landing_tiles, daemon=True).start()
        flash((f"Añadidos {len(new)} vídeos: sus portadas tardan unos segundos en salir. Recarga en un momento."
               if new else "No había enlaces nuevos.") + (f" No se reconocen {len(bad)} enlaces." if bad else ""),
              "ok" if new else "error")
        return redirect(url_for("admin_featured", _anchor="portada"))
    if act in ("tile_del", "tile_retry"):
        t = db.session.get(LandingTile, request.form.get("tid", type=int) or 0) or abort(404)
        if act == "tile_del":
            db.session.delete(t)
        else:
            t.status, t.error = "cargando", ""
        db.session.commit()
        _ttl.pop("landing_wall", None)
        if act == "tile_retry":
            threading.Thread(target=load_landing_tiles, daemon=True).start()
        return redirect(url_for("admin_featured", _anchor="portada"))
    if request.method == "POST" and request.form.get("act") == "whatsapp":
        url = (request.form.get("whatsapp_url") or "").strip()[:300]
        if url and not WA_GROUP_RE.match(url):
            flash("Pega un enlace de grupo de WhatsApp (empieza por https://chat.whatsapp.com/…).", "error")
            return redirect(url_for("admin_featured"))
        set_setting("whatsapp_general", url)
        audit("whatsapp_general", url or "quitado")
        db.session.commit()
        flash("Grupo general de WhatsApp guardado." if url else "Grupo general de WhatsApp quitado.", "ok")
        return redirect(url_for("admin_featured"))
    if request.method == "POST":
        mode = request.form.get("mode", "")
        if mode not in ("auto", "campaign", "none", ""):
            abort(400)
        new = dict(hf, mode=mode)
        if mode == "campaign":
            cid = request.form.get("campaign_id", type=int)
            camp = db.session.get(Campaign, cid or 0)
            if not camp:
                flash("Elige una campaña.", "error")
                return redirect(url_for("admin_featured"))
            new["campaign_id"] = camp.id
            Campaign.query.update({"featured": False})
            camp.featured = True
        elif mode == "announce":
            new["title"] = (request.form.get("title") or "").strip()[:120]
            new["body"] = (request.form.get("body") or "").strip()[:600]
            new["btn_text"] = (request.form.get("btn_text") or "").strip()[:40]
            url = (request.form.get("btn_url") or "").strip()[:300]
            new["btn_url"] = url if url.startswith(("https://", "/")) and not url.startswith("//") else ""
            if not new["title"]:
                flash("Escribe el título del anuncio.", "error")
                return redirect(url_for("admin_featured"))
            f = request.files.get("image")
            if f and f.filename:
                data = process_cover(f)
                if not data:
                    flash("La imagen tiene que ser JPG, PNG o WEBP.", "error")
                    return redirect(url_for("admin_featured"))
                set_setting("home_feature_img", base64.b64encode(data).decode())
                new["image_v"] = int(new.get("image_v") or 0) + 1
            if request.form.get("remove_image"):
                set_setting("home_feature_img", "")
                new["image_v"] = 0
            if request.form.get("notify"):
                n = 0
                for u in User.query.filter(User.is_admin.is_(False), User.is_banned.is_(False)).all():
                    notify_user(u.id, "destacado", new["title"], new["body"][:200], "/")
                    n += 1
                flash(f"Avisados {n} clippers por la campanita.", "ok")
        else:
            Campaign.query.update({"featured": False})
        set_setting("home_feature", json.dumps(new, ensure_ascii=False))
        audit("destacado_cambiado", f"{mode or 'automático'} · {new.get('title') or new.get('campaign_id') or ''}")
        db.session.commit()
        flash("Inicio actualizado.", "ok")
        return redirect(url_for("admin_featured"))
    camps = Campaign.query.filter(Campaign.status.notin_(("finalizada", DIST_STATUS))).order_by(Campaign.created_at.desc()).all()
    return render_template("admin/featured.html", hf=hf, camps=camps, wa_general=get_setting("whatsapp_general", ""),
                           tiles=LandingTile.query.order_by(LandingTile.id).all())


@app.route("/destacado/imagen")
@login_required
def home_feature_image():
    raw = get_setting("home_feature_img", "")
    if not raw:
        abort(404)
    resp = Response(base64.b64decode(raw), mimetype="image/webp")
    resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    return resp


COPY_SKIP = {"id", "spent", "report_token", "web_key", "web_seen", "created_at", "ended_at", "status", "featured", "full", "low_alert_sent"}


@app.route("/admin/campana/<int:cid>/duplicar", methods=["POST"])
@admin_required
def admin_campaign_duplicate(cid):
    """Copia una campaña (sin clips ni dinero gastado) y la deja pausada para revisarla."""
    src = db.session.get(Campaign, cid) or abort(404)
    camp = Campaign(status="pausada", spent=0.0, report_token=secrets.token_urlsafe(18))
    for col in Campaign.__table__.columns:
        if col.name not in COPY_SKIP:
            setattr(camp, col.name, getattr(src, col.name))
    camp.song = (src.song + " (copia)")[:200]
    db.session.add(camp)
    db.session.flush()
    audit("campaña_duplicada", f"#{src.id} → #{camp.id}")
    db.session.commit()
    flash("Campaña duplicada. Está pausada: revisa los datos y actívala.", "ok")
    return redirect(url_for("admin_campaign_form", cid=camp.id))


@app.route("/admin/campana/<int:cid>/estado", methods=["POST"])
@staff_required(lambda kw: kw.get("cid"))
def admin_campaign_state(cid):
    """Botones rápidos: pausar, reanudar o añadir presupuesto."""
    camp = lock_row(Campaign, cid) or abort(404)
    accion = request.form.get("accion", "")
    if not perm_ok(cid, "dinero" if accion == "presupuesto" else "estado"):
        abort(403)
    if accion == "pausar" and camp.status == "activa":
        camp.status = "pausada"
        flash("Campaña pausada: ya no se ve ni acepta clips.", "ok")
    elif accion == "reanudar" and camp.status == "pausada":
        if REQUIRE_CREATOR and not camp.creator_id:
            flash(NO_CREATOR_MSG, "error")
            return redirect(url_for("admin_campaign", cid=cid))
        if camp.exhausted:
            flash("No tiene presupuesto libre. Añade presupuesto primero.", "error")
            return redirect(url_for("admin_campaign", cid=cid))
        camp.status = "activa"
        flash("Campaña activa otra vez.", "ok")
    elif accion == "reabrir" and camp.status == "finalizada":
        # Seguir una campaña terminada (25 nov, Mustapha), esté pagada o no: lo ya ganado se queda tal cual y lo que
        # falte por pagar se paga cuando vuelva a terminar (Pagos solo resta lo ya enviado).
        if not perm_ok(cid, "dinero") and parse_float(request.form.get("amount"), 0):
            abort(403)
        if REQUIRE_CREATOR and not camp.creator_id:
            flash(NO_CREATOR_MSG, "error")
            return redirect(url_for("admin_campaign", cid=cid))
        extra = parse_float(request.form.get("amount"), 0) or 0
        if extra > 0:
            camp.budget = cents((camp.budget or 0) + extra)
        if camp.exhausted:
            flash(f"No le queda presupuesto ({money(camp.spent)} de {money(camp.budget)} repartidos). "
                  "Escribe cuánto añadir para reabrirla.", "error")
            return redirect(url_for("admin_campaign", cid=cid))
        camp.status, camp.ended_at, camp.low_alert_sent = "activa", None, False
        n = 0
        if request.form.get("avisar"):
            uids = {m.user_id for m in CampaignMember.query.filter_by(campaign_id=cid, status="aceptada")}
            for uid in uids:
                notify_user(uid, "mensaje", f"{camp.song} vuelve a estar abierta",
                            "Puedes seguir publicando. Lo que ya ganaste sigue guardado y se paga cuando termine.",
                            f"/campana/{cid}", camp_id=cid)
            n = len(uids)
        flash("Campaña abierta otra vez: vuelve a aceptar clips y se leen sus vistas cada noche."
              + (f" Añadidos {money(extra)} de presupuesto." if extra > 0 else "")
              + (f" Avisados {n} {'clipper' if n == 1 else 'clippers'}." if n else ""), "ok")
    elif accion == "plazas":
        camp.full = not camp.full
        if not camp.full:
            camp.spots_opened_at = datetime.utcnow()
            n = notify_waitlist(camp, current_user.id)
            flash("Plazas abiertas." + (f" Hemos avisado a {n} {'clipper' if n == 1 else 'clippers'} que esperaban." if n else ""), "ok")
        else:
            flash("Plazas completas: ya no se aceptan solicitudes nuevas.", "ok")
    elif accion == "presupuesto":
        extra = parse_float(request.form.get("amount"), 0) or 0
        if extra <= 0:
            flash("Escribe cuánto presupuesto quieres añadir.", "error")
            return redirect(url_for("admin_campaign", cid=cid))
        camp.budget = cents((camp.budget or 0) + extra)
        if not camp.low_budget:
            camp.low_alert_sent = False
        if camp.status == "finalizada" and not camp.ended_at:
            camp.status = "activa"
        flash(f"Añadidos {money(extra)}. Presupuesto total: {money(camp.budget)}.", "ok")
    else:
        abort(400)
    audit("campaña_" + accion, f"#{camp.id} {camp.song}"
          + (f" · +{request.form.get('amount')}" if accion in ("presupuesto", "reabrir") and request.form.get("amount") else ""))
    db.session.commit()
    return redirect(url_for("admin_campaign", cid=cid))


def campaign_hook(camp):
    """Frase para vender una campaña: «Gana tu parte de 5.000 $. Convierte 500.000 vistas en 100 $.»"""
    parts = []
    if camp.budget:
        parts.append(f"Gana tu parte de {money(camp.budget, 0)}.")
    if camp.rate:
        target = 100
        views = int(round(target / camp.rate * 1_000_000, -3))
        if views:
            parts.append(f"Convierte {num(views)} vistas en {money(target, 0)}.")
    return " ".join(parts) or "Entra y pide unirte."


def announce_campaign(camp):
    """Aviso de campaña nueva a los clippers que pueden entrar (país permitido): a la campanita y, si está activo, al móvil."""
    hook = campaign_hook(camp)
    q = User.query.filter(User.is_admin.is_(False), User.is_banned.is_(False))
    n = 0
    for u in q.all():
        if camp.country_list and u.country and u.country not in camp.country_list:
            continue
        notify_user(u.id, "campana_nueva", f"Nueva campaña de {camp.artist}", hook, f"/campana/{camp.id or ''}", camp_id=camp.id)
        n += 1
    return n


@app.route("/admin/campana/<int:cid>/canales", methods=["GET", "POST"])
@staff_required(lambda kw: kw.get("cid"))
def admin_campaign_channels(cid):
    """Canales de la campaña: secciones, canales, publicaciones y el grupo de WhatsApp."""
    camp = db.session.get(Campaign, cid) or abort(404)
    sections = campaign_channels(camp)
    chans = {c.id: c for sec in sections for c in sec.live}
    secs = {sec.id: sec for sec in sections}
    chid = request.args.get("canal", type=int) or request.form.get("canal", type=int)
    if request.method == "POST":
        act = request.form.get("act", "")
        name = " ".join((request.form.get("name") or "").split())[:60]
        emoji = (request.form.get("emoji") or "").strip()[:8]
        back = lambda c=None: redirect(url_for("admin_campaign_channels", cid=cid, canal=c or chid or None))  # noqa: E731
        if acting_as_mod() and not mod_can(current_user, cid, "canales" if act in MOD_CHANNEL_ACTS else "gestionar_canales"):
            abort(403)
        if act == "whatsapp":
            url = (request.form.get("whatsapp_url") or "").strip()[:300]
            if url and not WA_GROUP_RE.match(url):
                flash("Pega un enlace de grupo de WhatsApp (empieza por https://chat.whatsapp.com/…).", "error")
                return back()
            camp.whatsapp_url = url
            flash("Grupo de WhatsApp guardado." if url else "Grupo de WhatsApp quitado.", "ok")
        elif act == "seccion_nueva" and name:
            db.session.add(ChannelSection(campaign_id=cid, title=name[:80], position=len(sections)))
        elif act == "deshacer":                       # vuelve lo que se acaba de borrar
            kind_, oid = request.form.get("what", ""), request.form.get("id", type=int) or 0
            obj = db.session.get(ChannelSection if kind_ == "seccion" else Channel, oid)
            if not obj or obj.campaign_id != cid:
                abort(404)
            obj.deleted_at = None
            db.session.commit()
            flash(f"«{obj.title if kind_ == 'seccion' else obj.name}» ha vuelto.", "ok")
            return back(oid if kind_ == "canal" else None)
        elif act == "restaurar_todo":                 # todo lo borrado de esta campaña vuelve a su sitio
            n = 0
            for s in campaign_channels(camp, deleted=True):
                for c in s.channels:
                    if c.deleted_at:
                        c.deleted_at, n = None, n + 1
                if s.deleted_at:
                    s.deleted_at, n = None, n + 1
            audit("canales_restaurados", f"«{camp.song}» · {n}")
            flash("Se han restaurado todas las secciones y canales borrados." if n else "No había nada borrado.", "ok")
        elif act == "orden":                          # arrastrar en «Estructura del hub»: «sec:canal,canal;sec:…»
            for si, part in enumerate((request.form.get("orden") or "").split(";")):
                sid, _, rest = part.partition(":")
                sec = secs.get(int(sid)) if sid.isdigit() else None
                if not sec:
                    continue
                sec.position = si
                for ci, x in enumerate(rest.split(",")):
                    ch = chans.get(int(x)) if x.isdigit() else None
                    if ch:
                        ch.section_id, ch.position = sec.id, ci
            db.session.commit()
            return back()
        elif act.startswith("seccion_"):
            sec = secs.get(request.form.get("section", type=int)) or abort(404)
            if act == "seccion_nombre" and name:
                sec.title = name[:80]
            elif act == "seccion_borrar":
                sec.deleted_at = datetime.utcnow()
                db.session.commit()
                session["undo"] = {"cid": cid, "what": "seccion", "id": sec.id, "label": f"Sección «{sec.title}» borrada"}
                return back()
            elif act in ("seccion_subir", "seccion_bajar"):
                _move(ChannelSection, sec, sections, "subir" if act == "seccion_subir" else "bajar")
        elif act == "canal_nuevo" and name:
            sec = secs.get(request.form.get("section", type=int)) or abort(404)
            kind_ = request.form.get("kind", "posts")
            ch = Channel(campaign_id=cid, section_id=sec.id, name=name, emoji=emoji or "#", position=len(sec.channels),
                         kind=kind_ if kind_ in CHANNEL_KINDS else "posts")
            db.session.add(ch)
            db.session.commit()
            return back(ch.id)
        elif act.startswith("canal_"):
            ch = chans.get(request.form.get("channel", type=int)) or abort(404)
            if act == "canal_editar" and name:
                ch.name, ch.emoji = name, emoji or ch.emoji
            elif act == "canal_borrar":
                ch.deleted_at = datetime.utcnow()
                db.session.commit()
                session["undo"] = {"cid": cid, "what": "canal", "id": ch.id, "label": f"Canal «{ch.name}» borrado"}
                return redirect(url_for("admin_campaign_channels", cid=cid))
            elif act in ("canal_subir", "canal_bajar"):
                _move(Channel, ch, ch.section.live, "subir" if act == "canal_subir" else "bajar")
            elif act == "canal_mover":                # a otra sección, al final
                to = secs.get(request.form.get("section", type=int)) or abort(404)
                if to.id != ch.section_id:
                    ch.section_id, ch.position = to.id, len(to.live)
                    flash(f"«{ch.name}» está ahora en «{to.title}».", "ok")
        elif act in ("llamada_nueva", "llamada_editar", "llamada_borrar"):
            ch = chans.get(chid) or abort(404)
            call = None
            if act != "llamada_nueva":
                call = db.session.get(Call, request.form.get("call", type=int) or 0)
                if not call or call.campaign_id != cid:
                    abort(404)
            if act == "llamada_borrar":
                db.session.delete(call)
                flash("Llamada borrada.", "ok")
            else:
                title = " ".join((request.form.get("title") or "").split())[:120]
                when = parse_madrid(request.form.get("date", ""), request.form.get("time", ""))
                link = (request.form.get("link") or "").strip()[:500]
                rec = (request.form.get("recording_url") or "").strip()[:500]
                bad = [u for u in (link, rec) if u and not u.startswith("https://")]
                if not title or not when or bad:
                    flash("Pon un título, el día y la hora. Los enlaces tienen que empezar por https://.", "error")
                    return back()
                if call is None:
                    call = Call(campaign_id=cid, author_id=current_user.id, title=title, starts_at=when)
                    db.session.add(call)
                elif call.starts_at != when:
                    call.reminded = False                 # si cambia la hora, se vuelve a avisar
                call.title, call.starts_at = title, when
                call.minutes = max(15, min(request.form.get("minutes", type=int) or 60, 300))
                call.notes = (request.form.get("notes") or "").strip()[:600]
                call.link, call.recording_url = link, rec
                n = 0
                if act == "llamada_nueva" and request.form.get("notify"):
                    for m in CampaignMember.query.filter_by(campaign_id=cid, status="aceptada").all():
                        notify_user(m.user_id, "llamada", f"Nueva llamada en {camp.song}",
                                    f"{title} · {when_madrid(when)} (hora de España). Te avisamos 30 min antes.",
                                    url_for("campaign", cid=cid, canal=ch.id))
                        n += 1
                audit("llamada_guardada", f"«{camp.song}» · {title}")
                flash("Llamada guardada." + (f" Avisados {n} clippers." if n else ""), "ok")
        elif act == "publicar":
            ch = chans.get(chid) or abort(404)
            body = (request.form.get("body") or "").strip()[:8000]
            img, mime = None, ""
            f = request.files.get("image")
            if f and f.filename:
                img = process_photo(f)
                if not img:
                    flash("La imagen tiene que ser JPG, PNG o WEBP.", "error")
                    return back()
                mime = "image/jpeg"
            if not body and not img:
                flash("Escribe algo o añade una imagen.", "error")
                return back()
            post_ = Post(channel_id=ch.id, author_id=current_user.id, body=body, image_data=img, image_mime=mime,
                         pinned=bool(request.form.get("fijar")))
            db.session.add(post_)
            db.session.flush()
            n = 0
            if request.form.get("notify"):
                for m in CampaignMember.query.filter_by(campaign_id=cid, status="aceptada").all():
                    notify_user(m.user_id, "anuncio", f"{ch.name} · {camp.song}", body[:200] or "Nueva imagen",
                                url_for("campaign", cid=cid, canal=ch.id))
                    n += 1
            audit("publicacion_canal", f"«{camp.song}» · {ch.name}")
            flash("Publicado." + (f" Avisados {n} clippers." if n else ""), "ok")
        elif act in ("post_editar", "post_borrar", "post_fijar"):
            post_ = db.session.get(Post, request.form.get("post", type=int) or 0)
            if not post_ or post_.channel_id not in chans:
                abort(404)
            if act == "post_borrar":
                db.session.delete(post_)
            elif act == "post_fijar":
                post_.pinned = not post_.pinned
            else:
                post_.body, post_.edited_at = (request.form.get("body") or "").strip()[:8000], datetime.utcnow()
        else:
            abort(400)
        db.session.commit()
        return back()
    chan = chans.get(chid) or (next(iter(chans.values()), None))
    posts = (Post.query.filter_by(channel_id=chan.id).options(selectinload(Post.likes), selectinload(Post.comments))
             .order_by(Post.pinned.desc(), Post.created_at.desc()).limit(100).all()) if chan else []
    calls = (Call.query.filter_by(campaign_id=cid).order_by(Call.starts_at.desc()).all()
             if chan and chan.kind == "calls" else [])
    n_deleted = sum(1 for s in campaign_channels(camp, deleted=True) for x in [s, *s.channels] if x.deleted_at)
    new_sec = secs.get(request.args.get("nuevo", type=int) or 0)     # «+ Canal»: elegir el tipo en la parte derecha
    vista = "ajustes" if request.args.get("vista") == "ajustes" and not acting_as_mod() else ""
    return render_template("admin/channels.html", camp=camp, sections=sections, chan=chan, posts=posts, mod_ids=campaign_mod_ids(cid),
                           pend=pending_by_campaign().get(cid, {}), sec="canales", calls=calls, n_deleted=n_deleted,
                           channel_kinds=CHANNEL_KINDS, kind_info=CHANNEL_KIND_INFO, new_sec=new_sec, vista=vista)


@app.route("/admin/campana/<int:cid>/contenido", methods=["POST"])
@admin_required
def admin_campaign_content(cid):
    """Anuncios e ideas de la campaña, que se van añadiendo uno a uno."""
    camp = db.session.get(Campaign, cid) or abort(404)
    accion = request.form.get("accion", "")
    text_ = " ".join((request.form.get("text") or "").split())
    i = request.form.get("i", type=int)
    if accion == "anuncio" and text_:
        line = f"{datetime.utcnow().strftime('%d/%m/%Y')} | {text_[:600]}"
        camp.announcements = "\n".join([x for x in (camp.announcements or "").splitlines() if x.strip()] + [line])
        ids = [m.user_id for m in CampaignMember.query.filter_by(campaign_id=camp.id, status="aceptada")]
        for uid in ids:
            notify_user(uid, "anuncio", f"Anuncio en «{camp.song}»", text_[:200], url_for("campaign", cid=camp.id, tab="anuncios"))
        flash(f"Anuncio publicado. Lo verán {len(ids)} {'clipper' if len(ids) == 1 else 'clippers'}.", "ok")
    elif accion == "idea" and text_:
        camp.ideas = "\n".join(camp.idea_list + [text_[:300]])
        flash("Idea añadida.", "ok")
    elif accion in ("borrar_anuncio", "borrar_idea") and i is not None:
        field = "announcements" if accion == "borrar_anuncio" else "ideas"
        lines = [x for x in (getattr(camp, field) or "").splitlines() if x.strip()]
        if 0 <= i < len(lines):
            lines.pop(i)
            setattr(camp, field, "\n".join(lines))
    else:
        abort(400)
    db.session.commit()
    return redirect(url_for("admin_campaign", cid=cid))


# ---------------------------------------------------------------- creadores (pagan desde su propio Whop)
def creator_owed(creator_id):
    """Lo que el Whop de un creador todavía tiene que pagar: lo ganado en sus campañas menos lo ya enviado."""
    earned = (db.session.query(db.func.coalesce(db.func.sum(Submission.earned), 0))
              .join(Campaign, Submission.campaign_id == Campaign.id)
              .filter(Submission.status == "aprobado", Campaign.creator_id == creator_id).scalar() or 0)
    sent = (db.session.query(db.func.coalesce(db.func.sum(Payout.amount), 0))
            .filter(Payout.creator_id == creator_id, Payout.status.in_(("pagado", "procesando"))).scalar() or 0)
    return cents(float(earned) - float(sent))


def creators_overview():
    """Estado de cada creador: si su Whop está conectado, su saldo y si le alcanza para lo que debe."""
    rows, short = [], 0
    for c in Creator.query.order_by(Creator.name).all():
        key = creator_key(c)
        via_app = not key and bool(c.company_id and WHOP_APP_API_KEY)     # instaló la app de ClipProfit: sin clave
        company = creator_company_id(c) if key else (c.company_id if via_app else "")
        balance, err = whop_balance(c.id) if (key or via_app) and company else (None, "")
        owed = creator_owed(c.id)
        missing = cents(owed - balance) if balance is not None and balance + CENT < owed else 0
        short += 1 if missing else 0
        rows.append({"c": c, "has_key": bool(key), "via_app": via_app, "company": company, "balance": balance, "error": err or
                     (_creator_company.get(c.key_var, {}).get("error", "") if key and not company else ""),
                     "owed": owed, "missing": missing, "campaigns": len(c.campaigns),
                     "live": sum(1 for x in c.campaigns if x.status == "activa")})
    set_setting("creators_short", str(short))
    return rows


@app.route("/admin/creadores")
@admin_required
def admin_creators():
    env_keys = sorted(k for k in os.environ if CREATOR_KEY_RE.match(k))
    return render_template("admin/creators.html", rows=creators_overview(), env_keys=env_keys, app_key=bool(WHOP_APP_API_KEY),
                           install_url=f"https://whop.com/apps/{WHOP_APP_ID}/install" if WHOP_APP_ID else "",
                           main_ready=bool(WHOP_API_KEY and whop_company_id()), main_owed=creator_owed(None))


@app.route("/admin/creadores/nuevo", methods=["GET", "POST"])
@app.route("/admin/creadores/<int:crid>", methods=["GET", "POST"])
@admin_required
def admin_creator_form(crid=None):
    c = db.session.get(Creator, crid) if crid else Creator(name="")
    if crid and not c:
        abort(404)
    if request.method == "POST":
        if request.form.get("action") == "borrar" and c.id:
            if c.campaigns:
                flash("No se puede borrar: tiene campañas. Cambia antes el creador de esas campañas.", "error")
                return redirect(url_for("admin_creator_form", crid=c.id))
            audit("creador_borrado", c.name)
            db.session.delete(c)
            db.session.commit()
            flash("Creador borrado.", "ok")
            return redirect(url_for("admin_creators"))
        name = (request.form.get("name") or "").strip()[:120]
        key_var = (request.form.get("key_var") or "").strip().upper()
        company = (request.form.get("company_id") or "").strip()
        if not name:
            flash("Escribe el nombre del creador.", "error")
        elif key_var and not CREATOR_KEY_RE.match(key_var):
            flash("El nombre de la variable tiene que empezar por WHOP_KEY_ y llevar solo letras, números y _ (p. ej. WHOP_KEY_PABLO).", "error")
        elif company and not re.fullmatch(r"biz_[A-Za-z0-9]{6,30}", company):
            flash("El código de empresa tiene que empezar por biz_.", "error")
        else:
            changed_key = c.key_var != key_var
            c.name, c.key_var, c.company_id = name, key_var, company
            c.contact = (request.form.get("contact") or "").strip()[:255]
            c.notes = (request.form.get("notes") or "").strip()[:2000]
            if not c.id:
                db.session.add(c)
            if changed_key:
                _creator_company.pop(key_var, None)
            audit("creador_guardado", f"{c.name} · {key_var or 'sin clave'}")
            db.session.commit()
            flash("Creador guardado." + ("" if not key_var or os.environ.get(key_var) else
                  f" Falta añadir la variable {key_var} en Railway con su clave de Whop."), "ok")
            return redirect(url_for("admin_creators"))
    env_keys = sorted(k for k in os.environ if CREATOR_KEY_RE.match(k))
    return render_template("admin/creator_form.html", c=c, env_keys=env_keys, app_key=bool(WHOP_APP_API_KEY),
                           install_url=f"https://whop.com/apps/{WHOP_APP_ID}/install" if WHOP_APP_ID else "")


@app.route("/admin/campana/<int:cid>")
@staff_required(lambda kw: kw.get("cid"))
def admin_campaign(cid):
    camp = db.session.get(Campaign, cid) or abort(404)
    if not camp.report_token:
        camp.report_token = secrets.token_urlsafe(18)
        db.session.commit()
    st = campaign_stats(camp)
    report_url = (BASE_URL or request.host_url.rstrip("/")) + url_for("report", token=camp.report_token)
    can = {k: perm_ok(cid, k) for k in ("estadisticas", "informe", "dinero", "estado")}
    shortfall = None
    if not acting_as_mod() and camp.status == "activa" and wallet_ready(camp.creator_id):
        bal, _ = whop_balance(camp.creator_id)
        owed = creator_owed(camp.creator_id)
        if bal is not None and bal + CENT < owed:
            shortfall = {"balance": bal, "owed": owed, "missing": cents(owed - bal)}
    aud = audience_for([s for s in camp.submissions if s.status == "aprobado"]) if can["estadisticas"] else {}
    return render_template("admin/campaign.html", camp=camp, st=st, report_url=report_url, can=can, aud=aud,
                           an=ttl_cache(f"analytics:{camp.id}", 300, lambda: campaign_analytics(camp)) if can["estadisticas"] else None, shortfall=shortfall, pend=pending_by_campaign().get(cid, {}), sec="resumen")


@app.route("/admin/campana/<int:cid>/clips.csv")
@staff_required(lambda kw: kw.get("cid"))
def admin_campaign_csv(cid):
    camp = db.session.get(Campaign, cid) or abort(404)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["fecha", "clipper", "email", "red", "cuenta", "enlace", "vistas", "likes", "estado", "ganado", "avisos"])
    for s in sorted(camp.submissions, key=lambda s: s.created_at):
        w.writerow([csv_safe(x) for x in [s.created_at.strftime("%Y-%m-%d %H:%M"), s.user.name, s.user.email, PLATFORMS[s.platform],
                    s.author, s.url, s.views or 0, s.likes if s.likes is not None else "", s.status,
                    f"{cents(s.earned):.2f}", " / ".join(FLAG_LABELS.get(f, f) for f in s.flag_list)]])
    return Response("﻿" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=campana-{camp.id}-clips.csv"})


def _back():
    if request.referrer:
        return redirect(request.referrer)
    mod_cid = getattr(g, "mod_cid", None)
    return redirect(url_for("admin_campaign_review", cid=mod_cid) if mod_cid else url_for("admin_clips"))


def tell_clipper(user_id, body):
    db.session.add(Message(user_id=user_id, from_admin=True, sender_id=current_user.id if current_user.is_authenticated else None,
                           body=body, read_by_admin=True, read_by_user=False))


@app.route("/admin/envio/<int:sid>/<accion>", methods=["POST"])
@staff_required(_sub_camp)
def admin_review(sid, accion):
    if accion == "visitas":                       # corregir vistas a mano: ya no existe (Mustapha no lo quiere en ninguna parte)
        abort(404)
    sub = db.session.get(Submission, sid) or abort(404)
    camp = sub.campaign
    if acting_as_mod():
        if sub.user_id == current_user.id:
            flash("No puedes revisar tus propios clips: los revisa otra persona del equipo.", "error")
            return _back()
        need = "verificar" if accion == "pedir_estadisticas" else "revisar"
        if not mod_can(current_user, sub.campaign_id, need):
            abort(403)
    nxt = request.form.get("next", "")
    if accion == "aprobar":
        if not account_verified(sub):
            if not sub.author:
                flash("Aún no sabemos de qué cuenta es este vídeo: se sabrá en la próxima lectura de vistas. "
                      "Hasta entonces no se puede aprobar.", "error")
            else:
                flash(f"No puedes aprobar este clip: la cuenta @{sub.author} de {sub.user.name} aún no está verificada. "
                      "Verifícala desde su chat.", "error")
            return _back()
        if needs_stats(sub):
            flash("Aún no puedes aprobarlo: falta que el clipper verifique las vistas.", "error")
            return _back()
        approve_sub(sub)
        if camp.exhausted and not sub.earned:
            flash("Aprobado, pero la campaña ya no tiene presupuesto: este clip no suma dinero.", "error")
    elif accion == "rechazar":
        code = request.form.get("code", "")
        message = request.form.get("reason", "").strip()
        if code not in REJECT_REASONS:
            code = "otro"
        if code == "otro" and not message:
            flash("Elige un motivo o escribe por qué lo rechazas: el clipper lo verá.", "error")
            return _back()
        removed = reject_sub(sub, code, message)
        if removed:
            flash(f"Clip rechazado. Se han retirado {money(removed)} de sus ganancias.", "ok")
    elif accion == "quitar_avisos":
        sub.flags = ""
        audit("avisos_quitados", f"#{sub.id}")
    elif accion == "pedir_estadisticas":
        if sub.status != "pendiente":
            abort(400)
        reason = (request.form.get("reason") or "").strip()[:300]
        sub.stats_status, sub.stats_asked_at, sub.stats_reason = "pedido", datetime.utcnow(), reason
        notify_user(sub.user_id, "estadisticas", f"Te pedimos otra grabación · {camp.song}",
                    (reason or "La verificación de vistas no es válida.") + f" Tienes {STATS_HOURS} h para subir otra.",
                    "/mis-clips?tab=estadisticas", camp_id=camp.id)
        audit("estadisticas_pedidas", f"#{sub.id} · {reason}")
        flash("Le hemos pedido otra grabación al clipper.", "ok")
    elif accion in ("apelacion_aceptar", "apelacion_rechazar"):
        if sub.appeal_status != "pendiente":
            abort(400)
        reply = request.form.get("reply", "").strip()[:500]
        if accion == "apelacion_aceptar":
            sub.appeal_status, sub.status, sub.reject_reason, sub.reject_code = "aceptada", "pendiente", "", ""
            if needs_stats(sub):                       # vuelve a tener su plazo para subir las estadísticas
                sub.stats_asked_at, sub.stats_status = datetime.utcnow(), "pedido"
            tell_clipper(sub.user_id, f"Hemos revisado tu apelación del clip en «{camp.song}» y te damos la razón: "
                                      "vuelve a estar en revisión." + (f" {reply}" if reply else ""))
            if clip_stage(sub) == "revisar" and account_verified(sub) and request.form.get("approve"):
                approve_sub(sub)
        else:
            sub.appeal_status = "rechazada"
            tell_clipper(sub.user_id, f"Hemos revisado tu apelación del clip en «{camp.song}» y mantenemos el rechazo."
                                      + (f" {reply}" if reply else ""))
        audit("apelacion_" + accion.split("_")[1][:-1] + "da", f"#{sub.id} de {sub.user.email}")
    else:
        abort(400)
    db.session.commit()
    if nxt.startswith("/admin/"):
        return redirect(nxt)
    return _back()


@app.route("/admin/clips/lote", methods=["POST"])
@staff_required(_bulk_camp)
def admin_review_bulk():
    """Aprobar o rechazar varios clips a la vez."""
    ids = [int(x) for x in request.form.getlist("ids") if x.isdigit()][:200]
    accion = request.form.get("accion", "")
    code = request.form.get("code", "")
    message = request.form.get("reason", "").strip()
    if not ids:
        flash("Marca al menos un clip.", "error")
        return _back()
    if accion == "rechazar" and (code not in REJECT_REASONS or (code == "otro" and not message)):
        flash("Elige el motivo del rechazo.", "error")
        return _back()
    done = skipped = 0
    for sub in Submission.query.filter(Submission.id.in_(ids)).all():
        if (sub.status != "pendiente" or (acting_as_mod() and sub.user_id == current_user.id)
                or sub.campaign.private_to not in (None, current_user.id)):
            skipped += 1
        elif accion == "aprobar":
            if account_verified(sub) and not needs_stats(sub):
                approve_sub(sub)
                done += 1
            else:
                skipped += 1
        elif accion == "rechazar":
            reject_sub(sub, code, message)
            done += 1
        else:
            abort(400)
        db.session.flush()
    db.session.commit()
    verb = "aprobados" if accion == "aprobar" else "rechazados"
    flash(f"{done} clips {verb}." + (f" {skipped} no se pudieron (cuenta sin verificar o ya revisados)." if skipped else ""),
          "ok" if done else "error")
    return _back()


@app.route("/clip/<int:sid>/apelar", methods=["POST"])
@login_required
def appeal_clip(sid):
    """El clipper pide que revisemos otra vez un clip rechazado (una sola vez por clip)."""
    sub = db.session.get(Submission, sid)
    if not sub or sub.user_id != current_user.id:
        abort(404)
    back = redirect(request.referrer or url_for("my_clips"))
    text_ = request.form.get("text", "").strip()[:1000]
    if sub.status != "rechazado" or sub.appeal_status:
        flash("Este clip ya no se puede apelar.", "error")
        return back
    if sub.reject_code == "caducado":
        flash("Los clips que no llegaron al mínimo a tiempo no se pueden apelar.", "error")
        return back
    if len(text_) < 10:
        flash("Explica en una frase por qué crees que el clip cumple las reglas.", "error")
        return back
    sub.appeal_text, sub.appeal_status, sub.appeal_at = text_, "pendiente", datetime.utcnow()
    db.session.commit()
    notify_phone(f"⚖️ Apelación de {current_user.name}", f"«{sub.campaign.song}»: {text_[:120]}",
                 url_for("admin_clips", tab="apelaciones"), tags="scales")
    flash("Apelación enviada. La revisaremos y te contestaremos por el chat.", "ok")
    return back


def ag_settings():
    """Ajustes del panel nuevo (20 dic, Mustapha: «simplificar y ampliar»): sin información técnica ni errores. Dos
    partes: Conexiones (cómo van las APIs de cada red y Meta Ads) y Datos (datos de ejemplo, retocar clientes y su
    audiencia, aviso legal y copia de seguridad)."""
    import copy
    toks = [t for ts in page_tokens().values() for t in ts]
    n_accs = dict(db.session.query(CampaignAccount.platform, db.func.count(CampaignAccount.id)).join(Campaign)
                  .filter(Campaign.status == DIST_STATUS).group_by(CampaignAccount.platform).all())
    nets = [{"key": p, "label": official.LABELS[p], "ready": official.configured(p),
             "n": sum(t.platform == p and t.status == "ok" for t in toks), "bad": sum(t.platform == p and t.status != "ok" for t in toks),
             "accs": n_accs.get(p, 0)} for p in ("tiktok", "instagram", "youtube", "facebook")]
    # las cuentas conectadas, una a una, para poder quitarlas (30 dic: antes estaban en los Ajustes de cada usuario, /cuenta).
    # Se vuelven a conectar desde su cliente: así piden también los permisos de contestar y publicar.
    client_of = {(p, (h or "").lower()): c for p, h, c in db.session.query(CampaignAccount.platform, CampaignAccount.handle, Campaign)
                 .join(Campaign, Campaign.id == CampaignAccount.campaign_id).filter(Campaign.status == DIST_STATUS)}
    for n in nets:
        mine = [{"t": t, "c": client_of.get((t.platform, (t.handle or "").lower()))} for t in toks if t.platform == n["key"]]
        n["list"] = sorted((x for x in mine if not (x["c"] and x["c"].private_to and x["c"].private_to != current_user.id)),   # «solo lo veo yo»
                           key=lambda x: (x["t"].status == "ok", x["c"] is None, (x["t"].handle or "").lower()))
    plans, auds = Campaign.query.filter_by(status=DIST_STATUS).order_by(Campaign.artist).all(), {}
    for c in plans:
        read = lambda cid=c.id: audience_for(plan_subs(cid))  # noqa: E731
        a = plan_audience(c, copy.deepcopy(ttl_cache(f"plan_aud:{c.id}", 600, read, later=read))) or {}
        auds[c.id] = {"gender": a.get("gender") or {}, "age": a.get("age") or {}, "country": a.get("country") or {},
                      "fixed": bool(get_setting(f"aud_fix:{c.id}", ""))}
    # 20 dic, Mustapha: Ajustes como una sola lista larga de cosas útiles, sin secciones
    return render_template("admin/ag_settings.html", nets=nets, mode=api_mode(), meta=meta_ads_state(), plans=plans, ghl=ghl_info(),
                           auds=auds, ages=AUD_AGES, countries=COUNTRIES, last_refresh=last_read_text(),
                           client_value=ads_client_value(), client_plan=ads_client_plan(),
                           go_default=get_setting("go_default", ""), go_domain=GO_DOMAIN, landing_host=urlparse(LANDING_URL).netloc,
                           team_n=User.query.filter(User.team_perms != "", User.team_perms.isnot(None), User.is_admin.is_(False)).count(),
                           soc={"on": social.asks(), "need": {n: [x.rsplit("/", 1)[-1] for x in social.social_api.extra_scopes(n)] for n in social.ASK}},
                           pub={"on": social.publish_on(), "need": {n: [x.rsplit("/", 1)[-1] for x in social.social_publish.scopes(n)] for n in social.NETS}},
                           trial=clipper_posts.trial_mail(),
                           ia=social_ia.info(),
                           demo_on=STAGING and Campaign.query.filter_by(status=DIST_STATUS).count() > 0,
                           can_demo=STAGING, refresh_at=REFRESH_AT)


@app.route("/admin/ajustes/datos", methods=["POST"])
@admin_required
@test_panel_only
def admin_ag_data():
    """Ajustes → Datos del panel nuevo: retocar el nombre, el plan y la audiencia de un cliente, y poner o quitar los
    datos de ejemplo (solo en la web de pruebas: en la real no hay datos inventados que quitar)."""
    act = request.form.get("act", "")
    if act == "valor":
        flash(save_client_value(request.form), "ok")
        return redirect(url_for("admin_settings"))
    if act == "go_default":
        url = (request.form.get("url") or "").strip()
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url
        url = url[:500]
        if url and not _url_ok(url):
            flash("Esa dirección no vale. Escríbela como https://suweb.com", "error")
        else:
            set_setting("go_default", url)
            db.session.commit()
            flash("Guardado: los enlaces de las cuentas sin web propia llevan a " + (url or "tu landing") + ".", "ok")
        return redirect(url_for("admin_settings"))
    if act == "pulido":                                     # 29 dic: el acabado fino del panel se puede quitar y poner
        on = request.form.get("on") == "1"
        set_setting("pulido", "1" if on else "0")
        audit("acabado_panel", "encendido" if on else "apagado")
        db.session.commit()
        flash("Acabado nuevo puesto en todo el panel." if on else "Listo: el panel vuelve a estar como antes.", "ok")
        return redirect(url_for("admin_settings"))
    if act == "permisos":                                   # 28 dic: a qué redes se les pide también permiso para contestar
        on = [n for n in social.ASK if n in request.form.getlist("red")]
        set_setting("social_perms", ",".join(on))
        audit("permisos_contestar", ", ".join(on) or "ninguna")
        db.session.commit()
        flash("Guardado. Las cuentas que ya estaban conectadas hay que volver a conectarlas para que den el permiso nuevo." if on
              else "Guardado: al conectar solo se pide permiso para leer.", "ok")
        return redirect(url_for("admin_settings", _anchor="contestar"))
    if act == "publicar":                                   # 29 dic: en qué redes se puede publicar desde el panel (nace apagado)
        on = [n for n in social.NETS if n in request.form.getlist("red")]
        set_setting("social_publicar", ",".join(on))
        audit("permisos_publicar", ", ".join(on) or "ninguna")
        db.session.commit()
        flash("Guardado. Las cuentas que ya estaban conectadas hay que volver a conectarlas para que den el permiso de publicar." if on
              else "Guardado: desde el panel no se publica nada.", "ok")
        return redirect(url_for("admin_settings", _anchor="publicar"))
    if act == "prueba":                                     # 31 dic: una cuenta de clipper que ve «Programar» encendido, para el vídeo de las revisiones
        mail = request.form.get("correo", "").strip().lower()
        who = User.query.filter(db.func.lower(User.email) == mail).first() if mail else None
        if mail and not who:
            flash("Ese correo no tiene cuenta en la web: entra antes con él.", "error")
            return redirect(url_for("admin_settings", _anchor="publicar"))
        set_setting("programar_prueba", str(who.id) if who else "")
        audit("programar_prueba", f"#{who.id}" if who else "ninguna")
        db.session.commit()
        flash("Guardado: solo esa cuenta puede programar." if who else "Guardado: ya no hay cuenta de prueba.", "ok")
        return redirect(url_for("admin_settings", _anchor="publicar"))
    if act == "ia":                                         # qué IA escribe las respuestas y cuánto puede gastar al día
        social_ia.save(request.form)
        audit("ia_respuestas", f"{social_ia.model()['model']} · {social_ia.cap():g} $ al día")
        db.session.commit()
        flash("Guardado.", "ok")
        return redirect(url_for("admin_settings", _anchor="contestar"))
    if act == "ejemplo" and STAGING:
        if request.form.get("accion") == "quitar":
            n = clear_agency_demo()
            flash(f"Datos de ejemplo quitados ({n} clientes).", "ok")
        else:
            n = load_agency_demo()
            flash(f"Datos de ejemplo cargados: {n} clientes con sus cuentas, tráfico, reservas y anuncios.", "ok")
        return redirect(settings_url("datos"))
    camp = db.session.get(Campaign, request.form.get("cid", type=int) or 0)
    if not camp or camp.status != DIST_STATUS:
        abort(404)
    if act == "cliente":
        camp.artist = " ".join((request.form.get("client") or "").split())[:200] or camp.artist
        camp.song = " ".join((request.form.get("plan") or "").split())[:200] or camp.song
        flash(f"{camp.artist}: guardado.", "ok")
    elif act == "audiencia":
        def num(v):
            try:
                return max(0.0, min(100.0, round(float(str(v).replace(",", ".").replace("%", "").strip()), 1)))
            except ValueError:
                return None
        fix = {}
        men = num(request.form.get("men", ""))
        if men is not None:
            fix["gender"] = {"male": men, "female": round(100 - men, 1)}
        ages = {k: num(request.form.get(f"age_{k}", "")) for k in AUD_AGES}
        ages = {k: v for k, v in ages.items() if v}
        if ages:
            fix["age"] = ages
        ctry = {}
        for code, v in zip(request.form.getlist("c_code"), request.form.getlist("c_pct")):
            code, v = (code or "").strip().upper(), num(v)
            if code in COUNTRIES and v:
                ctry[code] = v
        if ctry:
            fix["country"] = ctry
        set_setting(f"aud_fix:{camp.id}", json.dumps(fix) if fix else "")
        flash(f"Audiencia de {camp.artist} guardada. Sale así en su ficha y en su informe.", "ok")
    elif act == "audiencia_real":
        set_setting(f"aud_fix:{camp.id}", "")
        flash(f"{camp.artist} vuelve a la audiencia real de sus cuentas.", "ok")
    db.session.commit()
    return redirect(settings_url("datos"))


@app.route("/admin/actualizar-visitas", methods=["POST"])
@admin_required
def admin_refresh():
    only = request.form.get("red") or None
    if only and only not in PLATFORMS:
        abort(400)
    refresh_in_background(only)
    flash(f"Actualizando {PLATFORMS[only]} en segundo plano. Recarga en unos minutos." if only
          else "Actualizando vistas en segundo plano. Recarga en unos minutos.", "ok")
    return redirect(settings_url("lectura"))


@app.route("/admin/probar-apify", methods=["GET", "POST"])
@admin_required
def admin_probe():
    result = None
    if request.method == "POST":
        result = viewcounter.probe(request.form.get("url", ""))
    return render_template("admin/probe.html", result=result, has_token=bool(viewcounter.APIFY_TOKEN))


@app.route("/admin/campana/<int:cid>/cerrar", methods=["POST"])
@staff_required(lambda kw: kw.get("cid"))
def admin_campaign_close(cid):
    camp = db.session.get(Campaign, cid) or abort(404)
    if camp.status == "finalizada":
        flash("La campaña ya estaba cerrada.", "info")
    else:
        close_campaign(camp, current_user.id)
        audit("campaña_cerrada", f"#{camp.id} {camp.song} · repartido {money(camp.spent)}")
        db.session.commit()
        if CLIPPER_WITHDRAW:
            flash("Campaña cerrada. Los clippers ya pueden retirar lo que ganaron y les hemos avisado por el chat.", "ok")
        else:
            flash("Campaña cerrada y clippers avisados. Revisa y paga en la pestaña «Pagos».", "ok")
            return redirect(url_for("admin_campaign_pay", cid=cid) if admin_can("admin_campaign_pay") else url_for("admin_campaign", cid=cid))
    return redirect(url_for("admin_campaign", cid=cid))


@app.route("/admin/clipper/<int:uid>")
@admin_required
def admin_clipper(uid):
    user = db.session.get(User, uid) or abort(404)
    m = user_money(user)
    subs = sorted(own_subs(user), key=lambda s: s.created_at, reverse=True)
    accounts = CampaignAccount.query.filter_by(user_id=uid).order_by(CampaignAccount.created_at).all()
    per_camp = {}
    for mb in CampaignMember.query.filter_by(user_id=uid).order_by(CampaignMember.created_at).all():
        per_camp[mb.campaign_id] = {"camp": mb.campaign, "member": mb, "accounts": [], "answers": mb.answer_list,
                                    "clips": 0, "views": 0, "earned": 0.0, "pending": 0}
    for a in accounts:
        row = per_camp.setdefault(a.campaign_id, {"camp": a.campaign, "member": None, "accounts": [], "answers": [], "clips": 0,
                                                 "views": 0, "earned": 0.0, "pending": 0})
        row["accounts"].append(a)
    for s in subs:
        row = per_camp.setdefault(s.campaign_id, {"camp": s.campaign, "member": None, "accounts": [], "answers": [], "clips": 0,
                                                 "views": 0, "earned": 0.0, "pending": 0})
        if s.status == "aprobado":
            row["clips"] += 1
            row["views"] += s.views or 0
            row["earned"] = cents(row["earned"] + (s.earned or 0))
        elif s.status == "pendiente":
            row["pending"] += 1
    payouts = sorted(user.payouts, key=lambda p: p.created_at, reverse=True)
    views = sum(s.views or 0 for s in subs if s.status == "aprobado")
    return render_template("admin/clipper.html", user=user, m=m, subs=subs, camps=list(per_camp.values()),
                           payouts=payouts, views=views, join_statuses=JOIN_STATUSES, member_statuses=MEMBER_STATUSES,
                           unread=Message.query.filter_by(user_id=uid, from_admin=False, read_by_admin=False).count())


def whop_call(method, path, api_key=None, **kw):
    """Llama a la API de Whop y devuelve (ok, código, datos). Sin `api_key`, usa la clave principal (WHOP_API_KEY)."""
    headers = {"Authorization": f"Bearer {api_key or WHOP_API_KEY}", "Content-Type": "application/json"}
    headers.update(kw.pop("headers", {}))
    try:
        r = requests.request(method, f"{WHOP_API}{path}", headers=headers, timeout=30, **kw)
    except requests.RequestException as e:
        return False, 0, {"error": f"No se pudo conectar con Whop: {e}"}
    try:
        data = r.json()
    except ValueError:
        data = {"respuesta": r.text[:2000]}
    return r.ok, r.status_code, data


_whop_company = {"id": "", "tried": 0.0, "error": ""}


def whop_company_id():
    """El biz_ de la empresa: el de Railway, o si no está, se lo preguntamos a Whop con la clave."""
    if WHOP_COMPANY_ID:
        return WHOP_COMPANY_ID
    if not _whop_company["id"] and WHOP_API_KEY and time.time() - _whop_company["tried"] > 60:
        _whop_company["tried"] = time.time()
        ok, code, data = whop_call("GET", "/accounts/me")
        cid = str((data or {}).get("id", "")) if isinstance(data, dict) else ""
        if ok and cid.startswith("biz_"):
            _whop_company["id"] = cid
            log.info("Whop: empresa detectada %s", cid)
        else:
            _whop_company["error"] = f"Whop respondió {code}: {str(data)[:300]}"
            log.warning("Whop: no se pudo saber la empresa (%s) %s", code, str(data)[:200])
    return _whop_company["id"]


CREATOR_KEY_RE = re.compile(r"^WHOP_KEY_[A-Z0-9_]{1,40}$")
_creator_company = {}          # nombre de variable → {"id", "tried", "error"}
_balance_cache = {}            # (clave de cartera) → (momento, saldo o None, error)


def creator_key(creator):
    """La clave de Whop de un creador, leída de su variable de Railway (nunca de la base de datos)."""
    if not creator or not CREATOR_KEY_RE.match(creator.key_var or ""):
        return ""
    return os.environ.get(creator.key_var, "").strip()


def creator_company_id(creator):
    """El biz_ de la empresa del creador: el que se escribió en su ficha o el que Whop dice con su clave."""
    if creator.company_id:
        return creator.company_id
    key = creator_key(creator)
    if not key:
        return ""
    st = _creator_company.setdefault(creator.key_var, {"id": "", "tried": 0.0, "error": ""})
    if not st["id"] and time.time() - st["tried"] > 60:
        st["tried"] = time.time()
        ok, code, data = whop_call("GET", "/accounts/me", api_key=key)
        cid = str((data or {}).get("id", "")) if isinstance(data, dict) else ""
        if ok and cid.startswith("biz_"):
            st["id"], st["error"] = cid, ""
        else:
            st["error"] = ("No se pudo conectar con Whop. Se vuelve a intentar en un minuto." if code == 0 else
                           "Whop no acepta la clave: revisa que esté bien copiada en Railway y que tenga los permisos."
                           if code in (401, 403) else f"Whop respondió {code}.")
            log.warning("Whop: no se pudo saber la empresa del creador %s (%s) %s", creator.id, code, str(data)[:200])
    return st["id"]


def wallet(creator_id):
    """(clave, empresa, nombre) del Whop del que sale el dinero de un creador; sin creador = la cuenta principal."""
    if creator_id and creators_on():
        c = db.session.get(Creator, creator_id)
        if c:
            key = creator_key(c)
            if not key and c.company_id and WHOP_APP_API_KEY:     # sin clave: instaló la app de ClipProfit en su Whop
                return WHOP_APP_API_KEY, c.company_id, c.name
            return key, creator_company_id(c), c.name
        return "", "", "Creador borrado"
    return WHOP_API_KEY, (whop_company_id() if WHOP_API_KEY else ""), "Cuenta principal"


def wallet_ready(creator_id):
    key, company, _ = wallet(creator_id)
    return bool(key and company)


def whop_balance(creator_id):
    """Saldo en dólares del Whop de un creador (o de la cuenta principal). None si no se puede leer. Guarda 2 minutos."""
    key, company, _ = wallet(creator_id)
    if not key or not company:
        return None, "Whop no conectado"
    hit = _balance_cache.get((creator_id, company))
    if hit and time.time() - hit[0] < 120:
        return hit[1], hit[2]
    ok, code, data = whop_call("GET", f"/ledger_accounts/{company}", api_key=key)
    value, err = None, ""
    if ok and isinstance(data, dict):
        for b in data.get("balances") or []:
            if str(b.get("currency", "")).lower() == "usd":
                value = parse_float(b.get("balance"), None)
        if value is None and isinstance(data.get("treasury_balance"), dict):
            value = parse_float(data["treasury_balance"].get("balance_usd"), None)
    else:
        err = (f"Whop respondió {code}. Para ver el saldo, la clave necesita los permisos "
               "«company:balance:read» y «payout:account:read».") if code in (401, 403) else f"Whop respondió {code}"
    _balance_cache[(creator_id, company)] = (time.time(), value, err)
    return value, err


def whop_enabled():
    """¿Se puede pagar por Whop? Con la cuenta principal o con el Whop de algún creador."""
    if WHOP_API_KEY and whop_company_id():
        return True
    return creators_on() and any(creator_key(c) or (c.company_id and WHOP_APP_API_KEY) for c in Creator.query.all())


def whop_lookup_key():
    """Clave con la que buscar usuarios de Whop: la principal o, si no hay, la de cualquier creador conectado."""
    if WHOP_API_KEY:
        return WHOP_API_KEY
    return next((k for k in (creator_key(c) for c in Creator.query.all()) if k), "")


def whop_find_user(username):
    """Busca un usuario de Whop por su nombre de usuario. Devuelve (id, username) o (None, None)."""
    ok, code, data = whop_call("GET", f"/users/{username}", api_key=whop_lookup_key())
    if ok and isinstance(data, dict) and str(data.get("id", "")).startswith("user_"):
        return data["id"], (data.get("username") or username)
    log.warning("Whop: usuario %s no encontrado (%s) %s", username, code, str(data)[:300])
    return None, None


WHOP_FAIL_NOTE = "No se pudo enviar por Whop. El dinero ha vuelto a tu saldo."
WHOP_WAIT_NOTE = "Whop no ha respondido: lo volvemos a intentar (sin pagarte dos veces)."
OLD_WHOP_FAIL_NOTE = "Pago automático pendiente de revisar"


def release_stuck_payouts(query=None):
    """Retiros por Whop que fallaron con la versión anterior: se cancelan y el dinero vuelve al clipper."""
    q = query if query is not None else Payout.query
    stuck = q.filter(Payout.status == "solicitado", Payout.method == WHOP_METHOD, Payout.note == OLD_WHOP_FAIL_NOTE).all()
    for p in stuck:
        p.status, p.note = "rechazado", WHOP_FAIL_NOTE
    if stuck:
        db.session.commit()


# ---------------------------------------------------------------- pagar una campaña de una vez
PAY_RED_FLAGS = ("subida_rapida", "pocos_likes", "cuenta_de_otro", "cuenta_no_declarada")


def campaign_pay_rows(camp):
    """Lo que se debe a cada clipper de esta campaña y las comprobaciones antes de pagarle.
    Cada fila: user, clips, views, earned (ganado aquí), paid (ya enviado o enviándose), owed (lo que falta), checks
    [(nivel, texto)], level (red · orange · ok), can_pay y last_error (si el último pago falló)."""
    subs = (Submission.query.filter(Submission.campaign_id == camp.id, Submission.status == "aprobado")
            .options(joinedload(Submission.user)).all())
    by_user = {}
    for s_ in subs:
        by_user.setdefault(s_.user_id, []).append(s_)
    if not by_user:
        return []
    payouts = Payout.query.filter(Payout.campaign_id == camp.id).order_by(Payout.created_at).all()
    sent, last_fail = {}, {}
    for p_ in payouts:
        if p_.status in PAYOUT_OPEN + ("pagado",):
            sent[p_.user_id] = sent.get(p_.user_id, 0) + p_.amount
        elif p_.status == "rechazado":
            last_fail[p_.user_id] = p_
        if p_.status == "pagado":
            last_fail.pop(p_.user_id, None)
    peaks = dict(db.session.query(ViewSnapshot.submission_id, db.func.max(ViewSnapshot.views))
                 .filter(ViewSnapshot.submission_id.in_([s_.id for s_ in subs])).group_by(ViewSnapshot.submission_id).all())
    whops = {}
    for uid_, wid in db.session.query(User.id, User.whop_user_id).filter(User.whop_user_id.isnot(None), User.whop_user_id != ""):
        whops.setdefault(wid, []).append(uid_)
    key = camp.creator_id if creators_on() else None
    rows = []
    for uid, us in by_user.items():
        u = us[0].user
        earned = cents(sum(x.earned or 0 for x in us))
        paid = cents(sent.get(uid, 0))
        owed = cents(earned - paid)
        if owed >= CENT and camp.status == "finalizada":   # nunca más de lo que tiene libre en el Whop de este creador
            owed = min(owed, cents(user_money(u)["by_creator"].get(key, 0)))
        checks = []
        bad = [x for x in us if set(x.flag_list) & set(PAY_RED_FLAGS)]
        if bad:
            names = sorted({FLAG_LABELS.get(f, f) for x in bad for f in x.flag_list if f in PAY_RED_FLAGS})
            checks.append(("red", f"{len(bad)} {'clip' if len(bad) == 1 else 'clips'} con alerta: {', '.join(names).lower()}"))
        over = [x for x in us if (x.earned or 0) > raw_earning(x, camp) + CENT]
        if over:
            checks.append(("red", f"Cobra más de lo que dan sus vistas en {len(over)} {'clip' if len(over) == 1 else 'clips'}"))
        others = [i for i in whops.get(u.whop_user_id, []) if i != uid] if u.whop_user_id else []
        if others:
            names = ", ".join(n for (n,) in db.session.query(User.name).filter(User.id.in_(others)).limit(3))
            checks.append(("red", f"Su Whop también lo usa: {names}"))
        if u.is_banned:
            checks.append(("red", "Está bloqueado"))
        if u.whop_changed_at and datetime.utcnow() - u.whop_changed_at < timedelta(days=WHOP_CHANGE_DAYS):
            d = (datetime.utcnow() - u.whop_changed_at).days
            checks.append(("orange", f"Cambió su Whop {'hoy' if d == 0 else 'ayer' if d == 1 else f'hace {d} días'}: "
                                     "confirma con él que sigue siendo su cuenta"))
        drop = [x for x in us if peaks.get(x.id) and (x.views or 0) < peaks[x.id] * 0.7 and peaks[x.id] - (x.views or 0) >= 1000]
        if drop:
            checks.append(("orange", f"Las vistas bajaron en {len(drop)} {'clip' if len(drop) == 1 else 'clips'} "
                                     "(¿vídeo borrado o puesto en privado?)"))
        first = min(x.created_at for x in us)
        if u.created_at and first and (first - u.created_at) < timedelta(days=2):
            checks.append(("orange", "Cuenta nueva: se registró justo antes de enviar clips"))
        rows.append({"user": u, "clips": len(us), "views": sum(x.views or 0 for x in us), "earned": earned, "paid": paid,
                     "owed": max(owed, 0.0), "checks": checks, "last_error": last_fail.get(uid)})
    owed_list = sorted(r["owed"] for r in rows if r["owed"] >= CENT)
    median = owed_list[len(owed_list) // 2] if owed_list else 0
    for r in rows:
        if len(owed_list) >= 5 and r["owed"] >= 50 and r["owed"] > median * 5:
            r["checks"].append(("orange", f"Gana mucho más que la media de la campaña ({money(median)})"))
        if r["owed"] >= CENT and not r["user"].whop_user_id:
            r["checks"].append(("grey", "Sin Whop conectado: su dinero queda guardado"))
        lv = [c[0] for c in r["checks"]]
        r["level"] = "red" if "red" in lv else "orange" if "orange" in lv else "ok"
        r["can_pay"] = (r["owed"] >= MIN_WITHDRAW and bool(r["user"].whop_user_id) and not r["user"].is_banned)
    order = {"red": 0, "orange": 1, "ok": 2}
    return sorted(rows, key=lambda r: (r["owed"] < CENT, order[r["level"]], -r["owed"]))


def run_campaign_payouts(ids):
    """Envía por Whop, de uno en uno, los pagos que se acaban de poner en cola. Seguro de repetir (idempotencia)."""
    for pid in ids:
        p_ = db.session.get(Payout, pid)
        if not p_ or p_.status != "solicitado":
            continue
        try:
            whop_pay(p_)
        except Exception as e:  # noqa: BLE001        # no sabemos si salió: se queda en cola (misma clave al reintentar)
            log.exception("Fallo pagando el pago #%s", pid)
            db.session.rollback()
            p_ = db.session.get(Payout, pid)
            p_.status, p_.note, p_.error = "solicitado", WHOP_WAIT_NOTE, str(e)[:400]
        db.session.commit()


@app.route("/admin/campana/<int:cid>/pagar", methods=["GET", "POST"])
@admin_required
def admin_campaign_pay(cid):
    """Pagos de la campaña (24 nov, Mustapha): al terminar, revisar a cada clipper y pagar a todos con un clic."""
    camp = db.session.get(Campaign, cid) or abort(404)
    if request.method == "POST":
        act = request.form.get("act", "")
        if act == "seguir":                               # pagos que se quedaron en cola (la web se reinició o Whop no respondió)
            queued = [p_.id for p_ in Payout.query.filter_by(campaign_id=cid, status="solicitado").all()]
            Payout.query.filter(Payout.id.in_(queued or [0])).update({"error": ""}, synchronize_session=False)
            db.session.commit()
            _start_payouts(queued)
            flash("Reanudando los pagos en cola.", "ok")
            return redirect(url_for("admin_campaign_pay", cid=cid))
        if camp.status != "finalizada":
            flash("Solo se paga una campaña terminada. Termínala primero (Ajustes → Finalizar).", "error")
            return redirect(url_for("admin_campaign_pay", cid=cid))
        chosen = {int(x) for x in request.form.getlist("uids") if x.isdigit()}
        with _withdraw_lock:
            lock_row(Campaign, cid)                       # dos clics a la vez: el segundo ya ve los pagos del primero
            rows = [r for r in campaign_pay_rows(camp) if r["user"].id in chosen and r["can_pay"]]
            total = cents(sum(r["owed"] for r in rows))
            if not rows:
                flash("No hay nada que pagar a los clippers marcados.", "error")
                return redirect(url_for("admin_campaign_pay", cid=cid))
            if not wallet_ready(camp.creator_id):
                flash("El Whop que paga esta campaña no está conectado. Conéctalo antes de pagar.", "error")
                return redirect(url_for("admin_campaign_pay", cid=cid))
            bal, _ = whop_balance(camp.creator_id)
            if bal is not None and bal + CENT < total:
                flash(f"El Whop que paga esta campaña tiene {money(bal)} y hacen falta {money(total)}. "
                      f"Faltan {money(cents(total - bal))}: no se ha pagado a nadie.", "error")
                return redirect(url_for("admin_campaign_pay", cid=cid))
            ids = []
            for r in rows:
                u = r["user"]
                p_ = Payout(user_id=u.id, creator_id=camp.creator_id if creators_on() else None, campaign_id=cid,
                            amount=r["owed"], method=WHOP_METHOD, status="solicitado", note="En cola para enviar",
                            details=f"@{u.whop_username} ({u.whop_user_id})")
                db.session.add(p_)
                db.session.flush()
                ids.append(p_.id)
            audit("campana_pagada", f"«{camp.song}» · {len(ids)} clippers · {money(total)}")
            db.session.commit()
        _start_payouts(ids)
        flash(f"Pagando {money(total)} a {len(ids)} {'clipper' if len(ids) == 1 else 'clippers'}. "
              "Esta página se actualiza sola hasta que terminen.", "ok")
        return redirect(url_for("admin_campaign_pay", cid=cid))
    whop_sync(Payout.query.filter_by(campaign_id=cid, status="procesando").all())
    rows = campaign_pay_rows(camp)
    queued = Payout.query.filter_by(campaign_id=cid, status="solicitado", error="").count()
    stuck = Payout.query.filter(Payout.campaign_id == cid, Payout.status == "solicitado", Payout.error != "").count()
    done = (Payout.query.filter(Payout.campaign_id == cid, Payout.status.in_(("pagado", "procesando")))
            .options(joinedload(Payout.user)).order_by(Payout.created_at.desc()).limit(200).all())
    bal = None
    if camp.status == "finalizada" and wallet_ready(camp.creator_id):
        bal, _ = whop_balance(camp.creator_id)
    return render_template("admin/camp_pay.html", camp=camp, rows=rows, queued=queued, stuck=stuck, done=done, bal=bal,
                           pend=pending_by_campaign().get(cid, {}), sec="pagos",
                           owed=cents(sum(r["owed"] for r in rows)),
                           ready=cents(sum(r["owed"] for r in rows if r["can_pay"] and r["level"] != "red")),
                           paid=cents(sum(r["paid"] for r in rows)))


def _start_payouts(ids):
    if not ids:
        return
    if os.environ.get("PYTEST_CURRENT_TEST"):
        run_campaign_payouts(ids)
        return

    def go():
        with app.app_context():
            run_campaign_payouts(ids)
    threading.Thread(target=go, daemon=True, name="pagos-campana").start()


def _whop_apply(payout, ok, code, data):
    """Actualiza el retiro según la respuesta de Whop. Devuelve 'pagado', 'procesando' o 'fallido'."""
    data = data if isinstance(data, dict) else {}
    status = str(data.get("status") or "").lower()
    if data.get("id"):
        payout.ext_id = str(data["id"])[:80]
    if ok and status not in ("failed", "processing", "pending", "created"):
        payout.status, payout.paid_at = "pagado", datetime.utcnow()
        payout.note = f"Enviado a tu Whop · {payout.ext_id}"[:255]
        camp_ = db.session.get(Campaign, payout.campaign_id) if payout.campaign_id else None
        notify_user(payout.user_id, "retiro", f"Pago de «{camp_.song}» enviado" if camp_ else "Retiro enviado",
                    f"{money(payout.amount)} ya están en tu Whop.", "/ganancias?tab=retiros")
        return "pagado"
    if ok and status != "failed":
        payout.status, payout.note = "procesando", "Enviando a tu cuenta de Whop"
        return "procesando"
    err = data.get("error")
    reason = data.get("failure_reason") or data.get("message") or (err.get("message") if isinstance(err, dict) else err)
    if not ok and (code == 0 or code == 429 or code >= 500):
        # Auditoría 24 nov: sin respuesta clara de Whop (se cortó la conexión, tardó demasiado o falló Whop por dentro)
        # NO sabemos si el dinero salió. Antes se cancelaba y el dinero «volvía» al clipper: al pagarle otra vez salía un
        # pago nuevo (con otra clave) y podía cobrar dos veces. Ahora se queda en cola y se reintenta con la MISMA clave:
        # si el primero sí llegó, Whop no lo repite.
        payout.status, payout.note = "solicitado", WHOP_WAIT_NOTE
        payout.error = f"Whop {code}: {reason or str(data)[:300]}"[:400]
        log.error("Whop: sin respuesta clara al pagar #%s (%s): queda en cola para reintentar", payout.id, code)
        return "espera"
    payout.status, payout.note = "rechazado", WHOP_FAIL_NOTE      # se cancela solo: el dinero vuelve a su saldo
    payout.error = f"Whop {code}: {reason or str(data)[:300]}"[:400]
    log.error("Whop: fallo al pagar el retiro #%s (%s) %s", payout.id, code, str(data)[:500])
    notify_phone(f"⚠️ Falló un pago por Whop ({money(payout.amount)})",
                 f"{payout.user.name}: {str(reason or code)[:150]}. El dinero ha vuelto a su saldo.",
                 url_for("admin_clippers") if has_request_context() else "", tags="warning")
    return "fallido"


def auto_paid_last_day():
    """Lo que ha salido (o está saliendo) por Whop en las últimas 24 h: para el tope diario de pagos automáticos."""
    since = datetime.utcnow() - timedelta(hours=24)
    total = db.session.query(db.func.coalesce(db.func.sum(Payout.amount), 0)).filter(
        Payout.method == WHOP_METHOD, Payout.status.in_(("procesando", "pagado")), Payout.created_at >= since).scalar()
    return cents(total or 0)


def whop_pay(payout):
    """Manda el retiro al saldo de Whop del clipper, desde el Whop del creador que paga esas campañas.
    Es seguro repetirlo: la clave de idempotencia evita pagar dos veces."""
    api_key, company, _ = wallet(payout.creator_id)
    if not api_key or not company:                    # seguro que no salió nada: se cancela (código -1, no «sin respuesta»)
        return _whop_apply(payout, False, -1, {"error": "El Whop de este creador no está conectado"})
    key = f"{APP_NAME.lower().replace(' ', '')}-payout-{payout.id}"
    body = {"type": "balance", "amount": round(payout.amount, 2), "currency": "usd", "origin_id": company,
            "destination_id": payout.user.whop_user_id, "notes": f"Retiro #{payout.id} · {APP_NAME}"[:50],
            "idempotence_key": key, "metadata": {"payout_id": str(payout.id)}}
    ok, code, data = whop_call("POST", "/transfers", api_key=api_key, json=body, headers={"Idempotency-Key": key})
    result = _whop_apply(payout, ok, code, data)
    log.info("Whop: retiro #%s → %s (%s)", payout.id, result, code)
    return result


def whop_sync(payouts):
    """Consulta en Whop los retiros que seguían «procesando»."""
    changed = False
    for p in payouts:
        if p.status != "procesando" or not p.ext_id:
            continue
        api_key, _, _ = wallet(p.creator_id)
        if not api_key:
            continue
        ok, code, data = whop_call("GET", f"/transfers/{p.ext_id}", api_key=api_key)
        if ok:
            _whop_apply(p, ok, code, data)
            changed = True
    if changed:
        db.session.commit()


BACKUP_SKIP = {("campaign", "cover_data"), ("message", "image_data"), ("course", "cover_data"), ("social_post", "cover"), ("social_file", "mini"), ("movil_shot", "data")}    # imágenes: pesan mucho y no son datos de negocio


@app.route("/admin/copia-de-seguridad.json")
@admin_required
def admin_backup():
    """Copia de todos los datos (sin imágenes) en un archivo JSON, para guardarla fuera de Railway."""
    buf = io.StringIO()
    n = write_backup(buf)
    audit("copia_descargada", f"{n} filas")
    db.session.commit()
    name = f"copia-{APP_NAME.lower().replace(' ', '-')}-{datetime.utcnow():%Y%m%d-%H%M}.json"
    return Response(buf.getvalue(), mimetype="application/json",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


def _backup_val(v):
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(v)).decode()
    if v is not None and not isinstance(v, (int, float, str, bool)):
        return str(v)
    return v


def write_backup(fh):
    """Escribe la copia (JSON: {app, created_at, tables: {tabla: [filas]}}) fila a fila, sin cargarla entera en memoria.
    Devuelve cuántas filas lleva. Las imágenes (BACKUP_SKIP) no van: pesan mucho y no son datos del negocio."""
    total = 0
    fh.write(json.dumps({"app": APP_NAME, "created_at": datetime.utcnow().isoformat() + "Z"})[:-1] + ', "tables": {')
    with db.engine.connect() as conn:
        for i, table in enumerate(db.metadata.sorted_tables):
            cols = [c for c in table.columns if (table.name, c.name) not in BACKUP_SKIP]
            fh.write(("," if i else "") + json.dumps(table.name) + ":[")
            res = conn.execution_options(stream_results=True, yield_per=500).execute(db.select(*cols))
            for n, r in enumerate(res):
                fh.write(("," if n else "") + json.dumps({c.name: _backup_val(v) for c, v in zip(cols, r)}, ensure_ascii=False))
                total += 1
            fh.write("]")
    fh.write("}}")
    return total


def restore_backup(data):
    """Vuelve a meter una copia en una base de datos VACÍA (la web recién creada). Devuelve cuántas filas metió."""
    from sqlalchemy import Date, DateTime, LargeBinary
    tables = data.get("tables") or {}
    with db.engine.begin() as conn:
        for table in db.metadata.sorted_tables:
            if tables.get(table.name) and conn.execute(db.select(db.func.count()).select_from(table)).scalar():
                raise RuntimeError(f"La tabla «{table.name}» no está vacía: la copia solo se mete en una base de datos nueva.")
    total = 0
    with db.engine.begin() as conn:
        for table in db.metadata.sorted_tables:
            rows = tables.get(table.name) or []
            kinds = {c.name: c.type for c in table.columns}
            batch = []
            for row in rows:
                clean = {}
                for k, v in row.items():
                    t_ = kinds.get(k)
                    if t_ is None:
                        continue                                  # columna que ya no existe
                    if v is not None and isinstance(t_, DateTime):
                        v = datetime.fromisoformat(v.replace("Z", ""))
                    elif v is not None and isinstance(t_, Date):
                        v = datetime.fromisoformat(v).date()
                    elif v is not None and isinstance(t_, LargeBinary):
                        v = base64.b64decode(v)
                    clean[k] = v
                batch.append(clean)
                if len(batch) >= 500:
                    conn.execute(table.insert(), batch)
                    total, batch = total + len(batch), []
            if batch:
                conn.execute(table.insert(), batch)
                total += len(batch)
        if db.engine.dialect.name == "postgresql":           # que los números nuevos sigan después de los de la copia
            for table in db.metadata.sorted_tables:
                if "id" in table.columns and tables.get(table.name):
                    conn.execute(text(f"SELECT setval(pg_get_serial_sequence('\"{table.name}\"', 'id'), "
                                      f"(SELECT COALESCE(MAX(id), 1) FROM \"{table.name}\"))"))
    return total


@app.cli.command("restaurar-copia")
def restore_backup_cmd():
    """flask --app app restaurar-copia < copia.json(.gz): mete una copia en una base de datos vacía."""
    import gzip
    raw = sys.stdin.buffer.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    with app.app_context():
        db.create_all()
        print(f"Copia restaurada: {restore_backup(json.loads(raw))} filas.")


# Copia de cada noche fuera de Railway (24 nov, Mustapha): Railway solo programa copias en el plan Pro, así que la web
# guarda la suya en Bunny Storage. Variables: BUNNY_STORAGE_ZONE (nombre de la zona) y BUNNY_STORAGE_KEY (su contraseña,
# pestaña «FTP & API Access»); BUNNY_STORAGE_HOST solo si la zona no está en Falkenstein (p. ej. uk.storage.bunnycdn.com).
BUNNY_STORAGE_ZONE = os.environ.get("BUNNY_STORAGE_ZONE", "").strip()
BUNNY_STORAGE_KEY = os.environ.get("BUNNY_STORAGE_KEY", "").strip()
BUNNY_STORAGE_HOST = (os.environ.get("BUNNY_STORAGE_HOST", "").strip().removeprefix("https://").split("/")[0]
                      or "storage.bunnycdn.com")          # aunque peguen la dirección entera de Bunny, solo vale el host
BACKUP_AT = os.environ.get("BACKUP_AT", "04:30")          # hora de España, después de la lectura de las 03:00
BACKUP_KEEP_DAYS = 14                                     # las de cada día, 2 semanas
BACKUP_KEEP_MONTHS = 6                                    # y la del día 1 de cada mes, medio año


def storage_ready():
    return bool(BUNNY_STORAGE_ZONE and BUNNY_STORAGE_KEY)


def _storage_url(path=""):
    return f"https://{BUNNY_STORAGE_HOST}/{BUNNY_STORAGE_ZONE}/copias/{path}"


def backup_state():
    try:
        return json.loads(get_setting("backup_run", "") or "{}")
    except ValueError:
        return {}


def backup_due(now=None):
    """¿Toca la copia? Una al día a partir de BACKUP_AT; si falla, otro intento a la hora (hasta 3)."""
    if not storage_ready():
        return False
    loc = _local(now)
    if loc.strftime("%H:%M") < BACKUP_AT:
        return False
    st = backup_state()
    day = loc.strftime("%Y-%m-%d")
    if st.get("day") != day:
        return True
    if st.get("ok") or st.get("tries", 0) >= 3:
        return False
    last = st.get("at")
    return not last or datetime.utcnow() - datetime.fromisoformat(last) > timedelta(minutes=60)


def run_offsite_backup(now=None):
    """Hace la copia, la sube comprimida a Bunny Storage (copias/copia-AAAA-MM-DD.json.gz) y borra las viejas."""
    import gzip
    import tempfile
    t0 = datetime.utcnow()
    day = _local(now).strftime("%Y-%m-%d")
    st = backup_state()
    tries = (st.get("tries", 0) if st.get("day") == day else 0) + 1
    set_setting("backup_run", json.dumps({"day": day, "tries": tries, "at": t0.isoformat(timespec="seconds"), "ok": False}))
    db.session.commit()
    name = f"copia-{day}.json.gz"
    try:
        with tempfile.TemporaryFile() as tmp:
            gz = gzip.GzipFile(fileobj=tmp, mode="wb")
            txt = io.TextIOWrapper(gz, encoding="utf-8")
            rows = write_backup(txt)
            txt.flush()
            txt.detach()
            gz.close()
            size = tmp.tell()
            tmp.seek(0)
            r = requests.put(_storage_url(name), data=tmp, timeout=600,
                             headers={"AccessKey": BUNNY_STORAGE_KEY, "Content-Type": "application/octet-stream"})
        if r.status_code == 401:
            raise RuntimeError("Bunny rechaza la contraseña (401): revisa BUNNY_STORAGE_KEY (la de la Storage Zone, no la de vídeos)")
        if r.status_code == 404:
            raise RuntimeError("Bunny no encuentra la zona (404): revisa BUNNY_STORAGE_ZONE y, si no está en Falkenstein, BUNNY_STORAGE_HOST")
        if r.status_code >= 300:
            raise RuntimeError(f"Bunny Storage respondió {r.status_code}: {r.text[:150]}")
        gone = prune_offsite_backups(_local(now).date())
    except Exception as e:  # noqa: BLE001
        log.error("No se pudo hacer la copia de seguridad: %s", e)
        job_mark("copia", False, str(e)[:250], started=t0)
        db.session.commit()
        return False
    set_setting("backup_run", json.dumps({"day": day, "tries": tries, "at": t0.isoformat(timespec="seconds"), "ok": True}))
    set_setting("backup_last", json.dumps({"at": datetime.utcnow().isoformat(timespec="seconds"), "name": name,
                                           "size": size, "rows": rows}))
    job_mark("copia", True, f"{name} · {_mb(size)} · {rows:,} filas".replace(",", ".")
             + (f" · {gone} antiguas borradas" if gone else ""), started=t0)
    db.session.commit()
    return True


def prune_offsite_backups(today):
    """Borra de Bunny las copias de más de 14 días, salvo la del día 1 de cada mes (esas, 6 meses)."""
    r = requests.get(_storage_url(), headers={"AccessKey": BUNNY_STORAGE_KEY, "Accept": "application/json"}, timeout=30)
    if r.status_code != 200:
        return 0
    gone = 0
    for o in r.json() or []:
        m = re.match(r"copia-(\d{4})-(\d{2})-(\d{2})\.json\.gz$", o.get("ObjectName") or "")
        if not m:
            continue
        d = datetime(int(m[1]), int(m[2]), int(m[3])).date()
        age = (today - d).days
        if age < BACKUP_KEEP_DAYS or (d.day == 1 and age < 31 * BACKUP_KEEP_MONTHS):
            continue
        if requests.delete(_storage_url(m[0]), headers={"AccessKey": BUNNY_STORAGE_KEY}, timeout=30).status_code < 300:
            gone += 1
    return gone


def backup_last():
    try:
        b = json.loads(get_setting("backup_last", "") or "{}")
    except ValueError:
        return {}
    if b.get("at"):
        b["when"] = datetime.fromisoformat(b["at"])
    return b


@app.route("/admin/copia-ahora", methods=["POST"])
@admin_required
def admin_backup_now():
    """Botón del Panel técnico: hace la copia a Bunny en este momento (en segundo plano: no hace esperar a la página)."""
    if not storage_ready():
        flash("Falta conectar Bunny Storage: pon BUNNY_STORAGE_ZONE y BUNNY_STORAGE_KEY en Railway.", "error")
        return redirect(settings_url("salud"))
    audit("copia_manual", "")
    db.session.commit()

    def go():
        with app.app_context():
            set_setting("backup_run", "")
            db.session.commit()
            run_offsite_backup()
    if os.environ.get("PYTEST_CURRENT_TEST"):
        go()
    else:
        threading.Thread(target=go, daemon=True).start()
    flash("Haciendo la copia. En un minuto verás el resultado aquí, en «Tareas automáticas».", "ok")
    return redirect(settings_url("salud"))


@app.route("/admin/borrar-datos", methods=["POST"])
@admin_required
def admin_wipe():
    """Borra todos los datos de prueba (campañas, clips, retiros, mensajes, clippers…). Solo quedan los admins."""
    if not ALLOW_WIPE:
        flash("Borrar datos está desactivado en la web real. Para activarlo, añade ALLOW_WIPE=1 en Railway.", "error")
        return redirect(settings_url("datos"))
    if (request.form.get("confirm") or "").strip().upper() != "BORRAR":
        flash("Para borrar todo, escribe BORRAR en la casilla.", "error")
        return redirect(settings_url("datos"))
    admin_ids = [u.id for u in User.query.filter_by(is_admin=True).all()]
    if current_user.id not in admin_ids:
        admin_ids.append(current_user.id)
    keep_campaigns = request.form.get("mode") == "keep_campaigns"
    models = (ViewSnapshot, Submission, Payout, CampaignAccount, CampaignMember, CampaignWaitlist, Message, CampaignLead,
              Notice, PushSub, LessonProgress, PostComment, PostLike, Post, Channel, ChannelSection, CampaignMod, CampMessage, IgnoredClip, Invite, Call, AudienceStat, ApiToken,
              Campaign, Creator,
              AuditLog, Setting)
    for model in models:
        if keep_campaigns and model in (Campaign, Creator, Post, Channel, ChannelSection, Invite, Call):
            continue
        model.query.delete(synchronize_session=False)
    if keep_campaigns:      # las campañas se quedan como nuevas: sin nada repartido
        for c in Campaign.query.all():
            c.spent = 0.0
    for m in (ClaudeLink, MovilPhone, MovilTask, MovilCopy, MovilLock, MovilShot):
        m.query.filter(~m.user_id.in_(admin_ids)).delete(synchronize_session=False)
    User.query.filter(~User.id.in_(admin_ids)).delete(synchronize_session=False)
    for u in User.query.all():   # los admins se quedan, pero sin cuentas ni datos de cobro de prueba
        u.payout_method = u.payout_details = u.whop_user_id = u.whop_username = ""
        for p in PLATFORMS:
            setattr(u, f"{p}_handles", "")
    db.session.commit()
    log.warning("Datos de prueba borrados por %s", current_user.email)
    flash("Listo: se han borrado los clips, retiros, mensajes, solicitudes y clippers de prueba. Las campañas se quedan." if keep_campaigns
          else "Listo: se han borrado todas las campañas, clips, retiros, mensajes y clippers de prueba.", "ok")
    return redirect(url_for("admin_home"))


@app.route("/admin/buscar")
@admin_required
def admin_find():
    """Buscador del panel: clippers (nombre, correo, @cuenta), campañas y clips por número."""
    q = request.args.get("q", "").strip()[:80]
    term = q.lstrip("@#").lower()
    users, camps, accs, clip = [], [], [], None
    if len(term) >= 2 or term.isdigit():
        like = f"%{term}%"
        if term.isdigit() and len(term) < 10:
            clip = db.session.get(Submission, int(term))
            if clip and clip.campaign.private_to not in (None, current_user.id):
                clip = None
        # 21 dic (auditoría): quien no puede abrir la ficha de un clipper (Equipo con «Clientes» o «Cuentas») no ve
        # usuarios, correos ni clips en el buscador; y las cuentas de un plan «solo lo veo yo» no salen a los demás
        people_ok = clippers_here() and admin_can("admin_clipper")
        if not people_ok:
            clip = None
        else:
            users = (User.query.filter(db.or_(db.func.lower(User.email).like(like), db.func.lower(User.name).like(like)))
                     .order_by(User.name).limit(12).all())
        seen = {u.id for u in users}
        if people_ok:
            accs = [a for a in (CampaignAccount.query.join(Campaign, Campaign.id == CampaignAccount.campaign_id)
                                .filter(db.func.lower(CampaignAccount.handle).like(like),
                                        db.or_(Campaign.private_to.is_(None), Campaign.private_to == current_user.id))
                                .options(joinedload(CampaignAccount.user), joinedload(CampaignAccount.campaign))
                                .order_by(CampaignAccount.handle).limit(24).all()) if a.user_id not in seen][:12]
        if admin_can("admin_campaign") or admin_can("admin_dists"):
            by_acc = [] if clippers_here() else [cid for (cid,) in db.session.query(CampaignAccount.campaign_id)      # por la @ de una de sus cuentas
                                             .filter(db.func.lower(CampaignAccount.handle).like(like)).distinct().limit(50)]
            q_ = Campaign.query.filter(db.or_(db.func.lower(Campaign.song).like(like), db.func.lower(Campaign.artist).like(like),
                                              Campaign.id.in_(by_acc)))
            camps = (dist_visible(q_ if clippers_here() else q_.filter(Campaign.status == DIST_STATUS))
                     .order_by(Campaign.created_at.desc()).limit(12).all())
    total = len(users) + len(camps) + len(accs) + (1 if clip else 0)
    people = {u.id for u in users} | {a.user_id for a in accs}
    if not clip and not camps and len(people) == 1:           # todo lleva a la misma persona: directo a su ficha
        return redirect(url_for("admin_clipper", uid=people.pop()))
    if not clip and not people and len(camps) == 1:
        return redirect(camp_admin_url(camps[0]))
    return render_template("admin/search.html", q=q, users=users, camps=camps, accs=accs, clip=clip, total=total)


def camp_admin_url(camp):
    return url_for("admin_dist", did=camp.id) if camp.status == DIST_STATUS else url_for("admin_campaign", cid=camp.id)


@app.route("/admin/clippers", methods=["GET", "POST"])
@admin_required
def admin_clippers():
    if request.method == "POST":
        if not admin_can("admin_payouts"):          # auditoría 24 nov: ver clippers no basta para pagar o marcar retiros
            abort(403)
        payout = db.session.get(Payout, request.form.get("payout_id", type=int) or 0) or abort(404)
        if payout.status != "solicitado":
            flash("Ese retiro ya estaba gestionado.", "error")
            return redirect(url_for("admin_payouts"))
        note = request.form.get("note", "").strip()[:255]
        if request.form.get("action") == "whop":
            if payout.method != WHOP_METHOD or not payout.user.whop_user_id or not wallet_ready(payout.creator_id):
                flash("Este retiro no se puede pagar por Whop: el Whop de su creador no está conectado.", "error")
                return redirect(url_for("admin_payouts"))
            payout.status = "procesando"
            db.session.commit()
            result = whop_pay(payout)
            audit("retiro_whop", f"#{payout.id} {money(payout.amount)} a {payout.user.email} · {result} · {payout.ext_id}")
            db.session.commit()
            flash({"pagado": f"Enviado {money(payout.amount)} a @{payout.user.whop_username} por Whop.",
                   "procesando": "Whop está procesando el pago. Se actualizará solo.",
                   "espera": "Whop no ha respondido. El retiro sigue pendiente: vuelve a pulsar «Pagar con Whop» en un rato "
                             "(si el primero llegó, Whop no lo repite)."}.get(
                result, f"Whop no ha aceptado el pago ({payout.error}). El dinero ha vuelto al saldo del clipper."),
                "ok" if result != "fallido" else "error")
            return redirect(url_for("admin_payouts"))
        if request.form.get("action") == "pagar":
            payout.status, payout.paid_at, payout.note = "pagado", datetime.utcnow(), note
            audit("retiro_pagado", f"#{payout.id} {money(payout.amount)} a {payout.user.email} · {payout.method} · {note}")
            notify_user(payout.user_id, "retiro", "Retiro pagado", f"Te hemos pagado {money(payout.amount)}.", "/ganancias?tab=retiros")
            flash(f"Retiro de {money(payout.amount)} marcado como pagado.", "ok")
        elif request.form.get("action") == "rechazar":
            payout.status, payout.note = "rechazado", note or "Rechazado"
            audit("retiro_rechazado", f"#{payout.id} {money(payout.amount)} de {payout.user.email} · {payout.note}")
            flash("Retiro rechazado. El dinero vuelve a su saldo disponible.", "ok")
        db.session.commit()
        return redirect(url_for("admin_payouts"))
    q = request.args.get("q", "").strip().lower()
    # Con miles de clippers: se ordena, se busca y se cuenta en la base de datos, y solo se calculan los 50 que se ven
    agg = (db.session.query(Submission.user_id.label("uid"),
                            db.func.coalesce(db.func.sum(db.case((Submission.status == "aprobado", Submission.earned), else_=0)), 0).label("e"),
                            db.func.count(Submission.id).label("n"))
           .filter(Submission.campaign_id.notin_(db.select(Campaign.id).where(Campaign.status == DIST_STATUS)))   # el plan es del cliente
           .group_by(Submission.user_id).subquery())
    base = db.session.query(User, db.func.coalesce(agg.c.n, 0)).outerjoin(agg, agg.c.uid == User.id)
    if q:
        like = f"%{q}%"
        base = base.filter(db.or_(db.func.lower(User.email).like(like), db.func.lower(User.name).like(like),
                                  *[db.func.lower(getattr(User, f"{p}_handles")).like(like) for p in PLATFORMS
                                    if hasattr(User, f"{p}_handles")]))
    order = request.args.get("orden", "ganado")
    if order == "actividad":                       # los que entraron hace menos, primero; los que nunca, al final
        base = base.order_by(User.last_seen_at.desc().nullslast(), User.created_at.desc())
    else:
        base = base.order_by(db.func.coalesce(agg.c.e, 0).desc(), User.created_at.desc())
    page = max(request.args.get("p", 1, type=int), 1)             # de 50 en 50 (la búsqueda y el orden van sobre todos)
    total = base.count()
    page_rows = base.limit(page * LIST_PAGE).all()
    if page_rows:                                  # clips (con su campaña) y retiros de los que se ven, en 3 consultas (antes 2 por fila)
        User.query.filter(User.id.in_([u.id for u, _ in page_rows])).options(
            selectinload(User.submissions).joinedload(Submission.campaign), selectinload(User.payouts)).all()
    rows = [(u, user_money(u), n) for u, n in page_rows]
    now = datetime.utcnow()
    seen = db.session.query(db.func.count(User.id)).filter(User.is_admin.is_(False))
    activity = {"online": seen.filter(User.last_seen_at >= now - timedelta(seconds=ONLINE_FOR)).scalar(),
                "day": seen.filter(User.last_seen_at >= now - timedelta(days=1)).scalar(),
                "idle": seen.filter(db.or_(User.last_seen_at.is_(None), User.last_seen_at < now - timedelta(days=7))).scalar()}
    return render_template("admin/clippers.html", rows=rows, q=q, order=order, activity=activity,
                           total=total, more=total > len(rows), page=page)


LIST_PAGE = 50               # filas por tanda en las listas largas («Ver más»)


PAYMENTS_KEEP_YEARS = 6        # historial de pagos de cuentas borradas: bloqueado este tiempo (art. 30 Código de Comercio)
LEADS_KEEP_DAYS = 365           # reservas de llamada de creadores: se borran solas al año (política de privacidad)
AUDIT_KEEP_YEARS = 2            # registro de actividad del equipo (puede llevar correos): 2 años (política de privacidad)


def keep_payment_history(user, payouts=None):
    """Antes de borrar la cuenta o los cobros de alguien, guarda su historial de pagos bloqueado (solo lo ve el técnico en
    Actividad) durante PAYMENTS_KEEP_YEARS años, por obligaciones contables y fiscales (29 nov, política de privacidad)."""
    rows = payouts if payouts is not None else Payout.query.filter_by(user_id=user.id).all()
    rows = [p_ for p_ in rows if p_.status in ("pagado", "procesando", "solicitado")]
    if not rows:
        return
    head = f"{user.name} · {user.email} · Whop @{user.whop_username or '-'} ({user.whop_user_id or '-'}) · "
    items = [f"{(p_.paid_at or p_.created_at):%Y-%m-%d} {cents(p_.amount):.2f} {p_.status} camp#{p_.campaign_id or '-'}"
             + (f" ref {p_.ext_id}" if p_.ext_id else "") for p_ in rows]
    chunk = []
    for it in items + [None]:                       # el registro admite 500 letras: en varias entradas si hace falta
        if it is None or len(head) + len("; ".join(chunk + [it])) > 480:
            if chunk:
                audit("pagos_conservados", head + "; ".join(chunk))
            chunk = []
        if it is not None:
            chunk.append(it)


def purge_old_records(now=None):
    """Plazos de la política de privacidad: reservas de llamada a los LEADS_KEEP_DAYS días, el registro de actividad a los
    AUDIT_KEEP_YEARS años y el historial de pagos guardado de cuentas borradas a los PAYMENTS_KEEP_YEARS años."""
    now = now or datetime.utcnow()
    n = CampaignLead.query.filter(CampaignLead.created_at < now - timedelta(days=LEADS_KEEP_DAYS)).delete(synchronize_session=False)
    n += AuditLog.query.filter(AuditLog.action == "pagos_conservados",
                               AuditLog.created_at < now - timedelta(days=365 * PAYMENTS_KEEP_YEARS + 2)).delete(synchronize_session=False)
    n += AuditLog.query.filter(AuditLog.action != "pagos_conservados",          # registro de actividad del equipo: 2 años
                               AuditLog.created_at < now - timedelta(days=365 * AUDIT_KEEP_YEARS + 1)).delete(synchronize_session=False)
    n += social_auto.forget_people(now)                                        # quién comentó: a los 90 días queda solo el número
    api_pick_clean(now)                                                        # cuentas de Meta que se quedaron sin elegir
    old = now - timedelta(days=LANDING_KEEP_DAYS)                              # visitas de la landing: 13 meses
    ids = [i for (i,) in db.session.query(LandingVisit.id).filter(LandingVisit.started_at < old)]
    for a in range(0, len(ids), 1000):
        LandingEvent.query.filter(LandingEvent.visit_id.in_(ids[a:a + 1000])).delete(synchronize_session=False)
    n += LandingEvent.query.filter(LandingEvent.at < old).delete(synchronize_session=False)
    n += LandingVisit.query.filter(LandingVisit.started_at < old).delete(synchronize_session=False)
    n += web_cliente.forget(now)                                               # y las que llegan a la web de un cliente
    n += movil_equipo.forget(now)                                              # lo hablado con los móviles: un año
    db.session.commit()
    return n


def delete_user_account(user):
    """Borra un clipper y todo lo suyo. Lo que ganó vuelve al presupuesto de cada campaña. Su historial de pagos queda
    guardado aparte y bloqueado (keep_payment_history)."""
    keep_payment_history(user)
    subs = Submission.query.filter_by(user_id=user.id).all()
    for s in subs:
        if s.earned and s.campaign:
            camp = lock_row(Campaign, s.campaign_id)
            camp.spent = max(0.0, cents((camp.spent or 0) - s.earned))
    sub_ids = [s.id for s in subs]
    if sub_ids:
        ViewSnapshot.query.filter(ViewSnapshot.submission_id.in_(sub_ids)).delete(synchronize_session=False)
        AudienceStat.query.filter(AudienceStat.submission_id.in_(sub_ids)).delete(synchronize_session=False)
    for model in (Submission, Payout, CampaignAccount, CampaignMember, CampaignWaitlist, Message, Notice, PushSub, LessonProgress,
                  PostComment, PostLike, CampaignMod, CampMessage, IgnoredClip, ApiToken, ClipperPost, ClaudeLink, MovilPhone, MovilTask, MovilCopy, MovilLock, MovilShot):
        model.query.filter_by(user_id=user.id).delete(synchronize_session=False)
    CampMessage.query.filter_by(sender_id=user.id).update({"sender_id": None}, synchronize_session=False)
    Post.query.filter_by(author_id=user.id).update({"author_id": None}, synchronize_session=False)
    Message.query.filter_by(sender_id=user.id).update({"sender_id": None}, synchronize_session=False)
    AuditLog.query.filter_by(admin_id=user.id).update({"admin_id": None}, synchronize_session=False)
    Invite.query.filter_by(used_by=user.id).update({"used_by": None}, synchronize_session=False)
    Invite.query.filter_by(created_by=user.id).update({"created_by": None}, synchronize_session=False)
    Call.query.filter_by(author_id=user.id).update({"author_id": None}, synchronize_session=False)
    db.session.delete(user)


@app.route("/admin/clipper/<int:uid>/<accion>", methods=["POST"])
@admin_required
def admin_ban(uid, accion):
    user = db.session.get(User, uid) or abort(404)
    if user.is_admin:
        flash("No puedes bloquear ni eliminar a un administrador.", "error")
    elif accion == "eliminar":
        if (request.form.get("confirm") or "").strip().upper() != "ELIMINAR":
            flash("Para eliminar la cuenta, escribe ELIMINAR en la casilla.", "error")
            return redirect(url_for("admin_clipper", uid=uid))
        delete_user_account(user)
        audit("clipper_eliminado", user.email)
        db.session.commit()
        flash(f"La cuenta de {user.name} se ha eliminado con todos sus datos.", "ok")
        return redirect(url_for("admin_clippers"))
    elif accion == "bloquear":
        user.is_banned, user.ban_reason = True, request.form.get("reason", "").strip()[:255] or "Incumplimiento de los términos"
        audit("clipper_bloqueado", f"{user.email} · {user.ban_reason}")
        flash(f"{user.name} ha sido bloqueado.", "ok")
    elif accion == "desbloquear":
        user.is_banned, user.ban_reason = False, ""
        audit("clipper_desbloqueado", user.email)
        flash(f"{user.name} vuelve a tener acceso.", "ok")
    elif accion == "confianza":
        user.trusted = not user.trusted
        audit("clipper_confianza", f"{user.email} · {'sí' if user.trusted else 'no'}")
        flash(f"{user.name} {'ahora es de confianza: en las campañas que lo permitan sus clips se aprueban solos' if user.trusted else 'ya no es de confianza'}.", "ok")
    else:
        abort(400)
    db.session.commit()
    return redirect(request.referrer or url_for("admin_clippers"))


@app.route("/admin/retiros.csv")
@admin_required
def admin_payouts_csv():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "fecha", "clipper", "email", "metodo", "datos", "importe", "estado", "pagado", "nota"])
    for p in Payout.query.order_by(Payout.created_at.desc()).all():
        w.writerow([csv_safe(x) for x in [p.id, p.created_at.strftime("%Y-%m-%d %H:%M"), p.user.name, p.user.email, p.method,
                    p.details, f"{p.amount:.2f}", p.status, p.paid_at.strftime("%Y-%m-%d %H:%M") if p.paid_at else "", p.note]])
    return Response("﻿" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=retiros.csv"})


AUDIT_GROUPS = {  # grupo: (nombre, prefijos de la acción)
    "clips": ("Clips", ("clip_", "apelacion_", "vistas_", "estadisticas_")),
    "dinero": ("Dinero", ("retiro_",)),
    "clippers": ("Clippers y mods", ("clipper_", "cuenta_", "solicitud_", "mod_")),
    "campanas": ("Campañas", ("campaña_", "campana_")),
    "contenido": ("Contenido y avisos", ("curso_", "creador_", "publicacion_", "destacado_", "aviso", "whatsapp_")),
    "sistema": ("Sistema", ("demo_", "mi_demo_", "copia_", "equipo_")),
}


def audit_group(action):
    for k, (_n, pref) in AUDIT_GROUPS.items():
        if action.startswith(pref):
            return k
    return "sistema"


@app.route("/admin/actividad")
@admin_required
def admin_activity():
    logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(300).all()
    grupo = request.args.get("grupo", "")
    counts = {k: 0 for k in AUDIT_GROUPS}
    for l in logs:
        counts[audit_group(l.action)] += 1
    if grupo in AUDIT_GROUPS:
        logs = [l for l in logs if audit_group(l.action) == grupo]
    return render_template("admin/activity.html", logs=logs, grupo=grupo, counts=counts, groups=AUDIT_GROUPS,
                           total=sum(counts.values()), audit_group=audit_group)


@app.route("/admin/actividad/<int:lid>/borrar", methods=["POST"])
@admin_required
def admin_activity_delete(lid):
    entry = db.session.get(AuditLog, lid) or abort(404)
    db.session.delete(entry)
    db.session.commit()
    flash("Registro borrado.", "ok")
    return redirect(url_for("admin_activity"))


# ---------------------------------------------------------------- chat de soporte
MAX_MESSAGE_LEN = 2000
MAX_MESSAGES_HOUR = int(os.environ.get("MAX_MESSAGES_HOUR", "30"))


def unread_messages():
    """Mensajes sin leer para el usuario actual (para el aviso del menú)."""
    if not clippers_here() or not current_user.is_authenticated:      # el chat de soporte era de los clippers
        return 0
    if current_user.is_admin:
        return panel_counts()["unread"]
    uid = current_user.id
    return _per_request("unread_user", lambda: Message.query.filter_by(user_id=uid, from_admin=True, read_by_user=False).count())


def notify_phone(title, message, path="", tags="speech_balloon"):
    """Manda un aviso al móvil del admin (app ntfy). Va en segundo plano: nunca frena ni rompe la web.
    Apagado (PHONE_ALERTS): los avisos se ven en el panel (campanita y Panel técnico), no llegan al móvil."""
    if not PHONE_ALERTS or not NTFY_TOPIC:
        return
    base = BASE_URL or (request.host_url.rstrip("/") if request else "")
    payload = {"topic": NTFY_TOPIC, "title": title[:120], "message": message[:400], "tags": [tags]}
    if path and base:
        payload["click"] = base + path

    def send():
        try:
            requests.post(NTFY_SERVER, json=payload, timeout=8)
        except Exception as e:                              # sin conexión o ntfy caído: solo se anota
            log.warning("No se pudo enviar el aviso al móvil: %s", e)
    threading.Thread(target=send, daemon=True).start()


NOTIFY_EVENTS = {
    "clip_aprobado": "Cuando aprobamos un clip tuyo",
    "clip_rechazado": "Cuando rechazamos un clip tuyo",
    "campana_nueva": "Cuando sale una campaña nueva",
    "plazas": "Cuando se abren plazas en una campaña que esperas",
    "retiro": "Cuando te llega un retiro",
    "anuncio": "Anuncios de tus campañas",
    "llamada": "Llamadas de tus campañas (y 30 min antes de empezar)",
    "mensaje": "Mensajes y avisos del equipo",
}
WHATSAPP_ENABLED = False          # WhatsApp en pausa hasta hablarlo con el cliente (el código se queda listo)
NOTIFY_CHANNELS = {"push": "En este móvil u ordenador"}


CLIPPER_PUSH = False              # avisos al móvil de los clippers: quitados (a ellos les llega todo a la campanita)
PHONE_ALERTS = False              # avisos al móvil del equipo (ntfy): quitados también


def push_ready():
    return CLIPPER_PUSH and bool(VAPID_PRIVATE_KEY and VAPID_PUBLIC_KEY)


def whatsapp_ready():
    return WHATSAPP_ENABLED and bool(WHATSAPP_TOKEN and WHATSAPP_PHONE_ID)


def wants(user, event, channel):
    return f"{event}.{channel}" not in (user.notify_off or "").split(",")


def whatsapp_send(phone, text):
    """Mensaje por la API oficial de WhatsApp (Meta). Usa una plantilla aprobada con un solo hueco {{1}}."""
    text = " ".join((text or "").split())[:1000]           # WhatsApp no deja saltos de línea en los huecos
    r = requests.post(f"https://graph.facebook.com/v21.0/{WHATSAPP_PHONE_ID}/messages", timeout=12,
                      headers={"Authorization": f"Bearer {WHATSAPP_TOKEN}"},
                      json={"messaging_product": "whatsapp", "to": phone.lstrip("+"), "type": "template",
                            "template": {"name": WHATSAPP_TEMPLATE, "language": {"code": WHATSAPP_LANG},
                                         "components": [{"type": "body", "parameters": [{"type": "text", "text": text}]}]}})
    return r.status_code


def _deliver(user_id, event, title, body, url):
    """Envía un aviso por los canales que el clipper tiene encendidos. Va en segundo plano."""
    with app.app_context():
        u = db.session.get(User, user_id)
        if not u or u.is_banned:
            return
        if push_ready() and wants(u, event, "push"):
            for sub in PushSub.query.filter_by(user_id=u.id).all():
                try:
                    code = webpush.send({"endpoint": sub.endpoint, "p256dh": sub.p256dh, "auth": sub.auth},
                                        {"title": title, "body": body, "url": url}, VAPID_PRIVATE_KEY,
                                        subject=f"mailto:{SUPPORT_EMAIL or 'soporte@clipprofit.app'}")
                    if code in (404, 410):                  # el navegador ya no existe o quitó el permiso
                        db.session.delete(sub)
                except Exception as e:  # noqa: BLE001
                    log.warning("Aviso push no enviado: %s", e)
            db.session.commit()
        if whatsapp_ready() and u.whatsapp and wants(u, event, "whatsapp"):
            try:
                code = whatsapp_send(u.whatsapp, f"{title}. {body}")
                if code >= 400:
                    log.warning("WhatsApp respondió %s al avisar a %s", code, u.id)
            except Exception as e:  # noqa: BLE001
                log.warning("WhatsApp no enviado: %s", e)


def _spawn(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


# Avisos automáticos (admin → Avisos → «Automáticos», 24 nov, Mustapha): cada uno se enciende o apaga para todos.
# (clave, grupo, nombre, qué le llega al clipper, cuándo, encendido por defecto). Los que ya existían vienen encendidos;
# los nuevos, apagados, para que Mustapha elija. Los mensajes del equipo (soporte, avisos a mano) no se tocan aquí.
AUTO_NOTICES = [
    ("clip_nuevo", "Clips", "Clip detectado", "«Clip detectado en <campaña>: hemos añadido solo tu nuevo vídeo»", "Cuando la lectura encuentra un vídeo nuevo en su cuenta", True),
    ("minimo_cerca", "Clips", "Clip cerca del mínimo", "«Tu clip está a punto de cobrar: le falta poco para el mínimo»", "Una vez por clip, al llegar al 80 % del pago mínimo", False),
    ("estadisticas", "Clips", "Pedir la grabación de estadísticas", "«Verifica las vistas de tu clip: tienes 72 h»", "Cuando un clip llega al mínimo. Si lo apagas, el clipper no se entera del plazo y el clip se rechaza solo", True),
    ("clip_aprobado", "Clips", "Clip aprobado", "«Tu clip de <campaña> está aprobado»", "Cuando un admin o mod lo aprueba", True),
    ("clip_rechazado", "Clips", "Clip rechazado", "«Clip rechazado en <campaña>» con el motivo", "Cuando un admin o mod lo rechaza", True),
    ("campana_nueva", "Campañas", "Campaña nueva", "«Nueva campaña de <creador>» con lo que se puede ganar", "Al crear una campaña activa", True),
    ("plazas", "Campañas", "Plazas abiertas", "«Hay plazas en <campaña>»", "A quien pulsó «Avísame» cuando se reabren plazas", True),
    ("presupuesto_bajo", "Campañas", "Queda poco presupuesto", "«A <campaña> le queda poco dinero: sube tus clips ya»", "Una vez, cuando queda el 20 % del presupuesto. A los clippers de esa campaña", False),
    ("campana_fin", "Campañas", "Campaña terminada", "«<campaña> ha terminado: has ganado X $ y te lo enviamos a tu Whop»", "Al cerrarse la campaña, a quien ganó dinero en ella (además del mensaje del chat)", False),
    ("anuncio", "Campañas", "Anuncios de la campaña", "«<canal> · <campaña>» con el texto del anuncio", "Cuando el equipo publica en un canal de anuncios", True),
    ("llamada", "Campañas", "Llamadas", "«Nueva llamada en <campaña>» y «La llamada empieza en 30 min»", "Al programar una llamada y 30 min antes", True),
    ("retiro", "Dinero", "Pago enviado", "«Pago de <campaña> enviado: X $ ya están en tu Whop»", "Cuando Whop envía un pago", True),
    ("conexion", "Cuenta", "Volver a conectar una red", "«Vuelve a conectar tu TikTok»", "Cuando caduca el permiso de una red conectada por la web", True),
    ("mod", "Cuenta", "Nombrado mod", "«Ahora eres mod de <campaña>»", "Cuando le hacen mod de una campaña", True),
    ("bienvenida", "Cuenta", "Bienvenida", "«Bienvenido a ClipProfit: así empiezas» con enlace a Formación", "Al terminar «Crea tu perfil»", False),
    ("inactividad", "Actividad", "No ha publicado en 24 h", "«@cuenta no ha subido ningún clip en 24 h. Quedan X $ por repartir»", "Cada día tras la lectura, a cuentas activas que no publicaron (no a cuentas paradas)", False),
]
AUTO_KEYS = {k for k, *_ in AUTO_NOTICES}


def auto_notices():
    """{clave: encendido} con lo guardado por Mustapha y, si no, lo de por defecto."""
    try:
        saved = json.loads(get_setting("auto_notices", "") or "{}")
    except ValueError:
        saved = {}
    return {k: bool(saved.get(k, d)) for k, _g, _n, _t, _w, d in AUTO_NOTICES}


def auto_on(event):
    return event not in AUTO_KEYS or auto_notices().get(event, True)


# Qué avisos van también por correo (casilla «Correo»). Con el plan gratis de Resend (100 al día) solo lo importante.
AUTO_MAIL_DEFAULT = {"estadisticas": True, "retiro": True, "campana_fin": True}


def auto_mail():
    try:
        saved = json.loads(get_setting("auto_mail", "") or "{}")
    except ValueError:
        saved = {}
    return {k: bool(saved.get(k, AUTO_MAIL_DEFAULT.get(k, False))) for k in AUTO_KEYS}


def mail_on(event):
    return event in AUTO_KEYS and auto_mail().get(event, False)


def send_notice_mail(user, event, title, body, path=""):
    """El mismo aviso de la campanita, por correo, con botón a la web y enlace para darse de baja."""
    first = (user.name or "").split()[0] if user.name else ""
    lines = [f"Hola{(', ' + first) if first else ''}:", body]
    link = public_url(path or "/")
    unsub = unsub_url(user)
    return send_mail(user.email, title, "\n\n".join(lines) + f"\n\n{link}\n\nDejar de recibir avisos por correo: {unsub}",
                     html=mail_html(title, lines, ("Abrir " + APP_NAME, link), unsub=unsub), kind=event, user_id=user.id, unsub=unsub)


def notify_user(user_id, event, title, body, path="", bell=True, camp_id=None):
    """Aviso personal a un clipper: siempre en su campanita y, si lo tiene activado, en su móvil."""
    bell_ok = auto_on(event)                       # casillas de admin → Avisos → «Automáticos»
    mail_ok = mail_on(event) and mail_ready()
    if not bell_ok and not mail_ok:
        return
    u = db.session.get(User, user_id)
    if not u or is_demo(u) or (not CLIPPERS_ON and not panel_user(u)):      # a los antiguos clippers no se les escribe
        return
    if mail_ok and mail_ok_for(u):
        try:
            send_notice_mail(u, event, title, body, path)
        except Exception:  # noqa: BLE001
            log.exception("No se pudo preparar el aviso por correo")
    if not bell_ok:
        return
    if bell:                                       # los mensajes del chat ya salen en la campanita por su cuenta
        if camp_id is None:
            m_ = re.match(r"^/campana/(\d+)", path or "")
            camp_id = int(m_.group(1)) if m_ else None
        db.session.add(Notice(user_id=user_id, kind=event, title=title[:120], body=body[:400], url=(path or "")[:300],
                              campaign_id=camp_id))
    if not push_ready():
        return
    base = BASE_URL or (request.host_url.rstrip("/") if has_request_context() else "")
    _spawn(_deliver, user_id, event, title[:80], body[:300], (base + path) if path else base)


def notice_data():
    """Aviso de mensajes nuevos para el usuario actual: cuántos hay, de quién y el último texto."""
    n = unread_messages()
    if not n:
        return {"unread": 0}
    if current_user.is_admin:
        last = (Message.query.filter_by(from_admin=False, read_by_admin=False).order_by(Message.id.desc()).first())
        who, url = last.user.name, url_for("admin_chat", uid=last.user_id)
        title = f"{n} mensaje{'s' if n > 1 else ''} nuevo{'s' if n > 1 else ''}" if n > 1 else f"Mensaje de {who}"
    else:
        last = (Message.query.filter_by(user_id=current_user.id, from_admin=True, read_by_user=False)
                .order_by(Message.id.desc()).first())
        who, url = f"Equipo {APP_NAME}", url_for("support")
        title = f"Equipo {APP_NAME} te ha escrito" if n == 1 else f"Tienes {n} mensajes del equipo {APP_NAME}"
    text_ = last.body or ("Foto" if last.image_mime else "")
    body = text_ if len(text_) <= 140 else text_[:137].rstrip() + "…"
    return {"unread": n, "id": last.id, "title": title, "who": who, "body": body, "url": url,
            "ago": ago(last.created_at)}


# ---------------------------------------------------------------- formación (cursos con vídeo)
def bunny_ready():
    return bool(BUNNY_LIBRARY_ID and BUNNY_API_KEY)


def bunny_call(method, path, **kw):
    r = requests.request(method, f"https://video.bunnycdn.com/library/{BUNNY_LIBRARY_ID}{path}", timeout=20,
                         headers={"AccessKey": BUNNY_API_KEY, "accept": "application/json"}, **kw)
    try:
        data = r.json()
    except ValueError:
        data = {}
    return r.status_code < 300, r.status_code, data


def lesson_embed(lesson):
    """Reproductor de la lección: Bunny (subido desde el panel), YouTube o Vimeo."""
    if lesson.video_guid and BUNNY_LIBRARY_ID:
        url = f"https://iframe.mediadelivery.net/embed/{BUNNY_LIBRARY_ID}/{lesson.video_guid}?autoplay=false&preload=true&responsive=true"
        if BUNNY_TOKEN_KEY:
            exp = int(time.time()) + 6 * 3600
            tok = hashlib.sha256(f"{BUNNY_TOKEN_KEY}{lesson.video_guid}{exp}".encode()).hexdigest()
            url += f"&token={tok}&expires={exp}"
        return url
    u = lesson.video_url or ""
    if "youtu" in u:
        vid = viewcounter.video_id(u)
        origin = (BASE_URL or (request.host_url if has_request_context() else "")).rstrip("/")
        return f"https://www.youtube-nocookie.com/embed/{vid}?enablejsapi=1&rel=0&origin={quote(origin, safe='')}" if vid else ""
    m = re.search(r"vimeo\.com/(?:video/)?(\d+)", u)
    if m:
        return f"https://player.vimeo.com/video/{m.group(1)}?dnt=1"      # sin cookies de seguimiento de Vimeo
    return ""


def lesson_thumb(lesson):
    """Miniatura de la lección: la de Bunny o la de YouTube. Vacío = se pinta una gris con el icono de play."""
    if lesson.video_guid and BUNNY_CDN_HOST and lesson.video_status in ("", "listo"):
        return f"https://{BUNNY_CDN_HOST}/{lesson.video_guid}/thumbnail.jpg"
    u = lesson.video_url or ""
    if "youtu" in u:
        vid = viewcounter.video_id(u)
        return f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg" if vid else ""
    return ""


def my_available():
    """Saldo que el clipper puede retirar ya (para el menú de perfil). Una vez por petición."""
    if not current_user.is_authenticated or current_user.is_admin:
        return 0
    uid = current_user.id

    def load():                                       # dos sumas en la base de datos (antes cargaba todos sus clips)
        closed = (db.session.query(db.func.coalesce(db.func.sum(Submission.earned), 0)).join(Campaign)
                  .filter(Submission.user_id == uid, Submission.status == "aprobado", Campaign.status == "finalizada").scalar())
        out = (db.session.query(db.func.coalesce(db.func.sum(Payout.amount), 0))
               .filter(Payout.user_id == uid, Payout.status.in_(PAYOUT_OPEN + ("pagado",))).scalar())
        return max(cents(cents(closed) - cents(out)), 0.0)
    return _per_request("my_available", load)


def pop_undo():
    """«Deshacer» del último borrado (canales): solo se enseña una vez, en el aviso flotante."""
    return session.pop("undo", None) if has_request_context() and not preloading() else None


def public_clip_cover(s):
    """Portada de un clip para páginas sin sesión (informe del creador): copia de Bunny, la de YouTube o la guardada."""
    if s.video_guid and BUNNY_CDN_HOST and s.video_status == "listo":
        return f"https://{BUNNY_CDN_HOST}/{s.video_guid}/thumbnail.jpg"
    if s.platform == "youtube":
        vid = vid_of(s.video_key)
        if vid:
            return f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
    if s.thumb_ok:
        return url_for("landing_cover", sid=s.id)
    return cover_src(s.campaign, 720) or ""


def clip_thumb(s):
    """Portada de un clip: la copia en Bunny, la de YouTube o la que dio Apify. Vacío = se pinta la portada de la campaña."""
    if s.video_guid and BUNNY_CDN_HOST and s.video_status == "listo":
        return f"https://{BUNNY_CDN_HOST}/{s.video_guid}/thumbnail.jpg"
    if s.platform == "youtube":
        vid = vid_of(s.video_key)
        if vid:
            return f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
    if s.id and (s.platform == "tiktok" or s.thumb_ok):  # portada guardada o, en TikTok, pedida fresca
        return url_for("clip_cover", sid=s.id)
    return s.thumb_url or ""


_tt_cover_cache, _cover_lock = {}, threading.Lock()
_img_cache = {}                                    # url -> (caduca, bytes, tipo): imágenes de redes servidas desde aquí
COVER_DIAG = {}                                    # último intento, para la prueba del Panel técnico
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0 Safari/537.36")


def tiktok_cover(url):
    """Portada actual de un vídeo de TikTok con su oEmbed público (gratis, sin clave). Se guarda 6 horas."""
    now = time.time()
    hit = _tt_cover_cache.get(url)
    if hit and hit[0] > now:
        return hit[1]
    thumb = ""
    if has_request_context() and not _outside.acquire(blocking=False):      # ya hay dos preguntando fuera: en la próxima visita
        return ""
    try:
        r = requests.get("https://www.tiktok.com/oembed", params={"url": url}, timeout=6,
                         headers={"User-Agent": BROWSER_UA, "Accept": "application/json"})
        COVER_DIAG["oembed"] = r.status_code
        if r.ok:
            j = r.json() or {}
            thumb = j.get("thumbnail_url") or ""
            if not thumb:
                COVER_DIAG["oembed_msg"] = str(j.get("status_msg") or j.get("message") or j.get("code") or "")[:80]
    except Exception as e:  # noqa: BLE001
        COVER_DIAG["oembed"] = type(e).__name__
    finally:
        if has_request_context():
            _outside.release()
    with _cover_lock:
        _tt_cover_cache[url] = (now + (6 * 3600 if thumb else 900), thumb)
        if len(_tt_cover_cache) > 4000:
            for k in [k for k, v in _tt_cover_cache.items() if v[0] <= now] or list(_tt_cover_cache)[:1000]:
                _tt_cover_cache.pop(k, None)
    return thumb


def shrink_image(raw, size):
    """Imagen pequeña en JPEG (portada 240x320 o foto 96x96) para guardarla en la base de datos sin ocupar casi nada."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        img = ImageOps.fit(Image.open(io.BytesIO(raw), formats=IMG_FORMATS).convert("RGB"), size)
    except (UnidentifiedImageError, OSError, ValueError) + IMG_BOMB:
        return None
    out = io.BytesIO()
    img.save(out, "JPEG", quality=80, optimize=True)
    return out.getvalue()


_keep_fails = []                                   # fallos recientes al guardar imágenes: si fallan seguidas, se para un rato


def keep_image(obj, kind, url, size):
    """Descarga y guarda la portada (kind="thumb") o la foto (kind="avatar") mientras el enlace de la red aún vale.
    Si fallan 8 seguidas en 10 minutos, deja de intentarlo un rato para no alargar la lectura diaria."""
    now = time.time()
    _keep_fails[:] = [t for t in _keep_fails if now - t < 600]
    if len(_keep_fails) >= 8:
        return False
    data = fetch_image(url)
    small = shrink_image(data[0], size) if data else None
    if not small:
        _keep_fails.append(now)
    else:
        _keep_fails.clear()
    if small:
        setattr(obj, kind + "_data", small)
        setattr(obj, kind + "_ok", True)
    return bool(small)


def public_host(url):
    """¿La dirección apunta a internet? (no a la red interna de Railway, a localhost ni a IPs privadas). Auditoría 24 nov:
    las direcciones de portadas y fotos vienen de datos de terceros; así nadie puede usar la web para mirar dentro."""
    import ipaddress
    try:
        u = urlparse(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower().rstrip(".")
    if u.scheme not in ("http", "https") or not host or host == "localhost" or host.endswith((".internal", ".local", ".localhost")):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        pass
    # 21 dic (auditoría): un nombre también puede apuntar dentro (127.0.0.1.nip.io, 2130706433, 0x7f.1): se mira a dónde va
    if re.fullmatch(r"(0x[0-9a-f]+|\d+)(\.(0x[0-9a-f]+|\d+))*", host):
        return False                                 # una IP escrita «rara» (número entero, hexadecimal): nunca es una red
    import socket
    try:
        infos = socket.getaddrinfo(host, None)
    except (OSError, UnicodeError):
        return True                                  # no existe: la descarga fallará sola
    try:
        return all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)
    except ValueError:
        return False


def fetch_image(url):
    """Descarga una imagen de una red (sin decir desde qué web se pide) y la guarda 6 horas. Así no la bloquean ni caduca a medias."""
    if not url or not url.startswith("http") or not public_host(url):
        return None
    now = time.time()
    hit = _img_cache.get(url)
    if hit and hit[0] > now:
        return hit[1:] if hit[1] else None
    data = None
    try:
        r, hops = None, 0
        while hops < 4:                              # las redirecciones se siguen a mano para comprobar cada salto
            r = requests.get(url, timeout=8, headers={"User-Agent": BROWSER_UA, "Accept": "image/*"}, allow_redirects=False)
            nxt = r.headers.get("Location") if r.is_redirect else None
            if not nxt:
                break
            url, hops = requests.compat.urljoin(url, nxt), hops + 1
            if not public_host(url):
                raise ValueError("redirección a una dirección interna")
        COVER_DIAG["img"] = r.status_code
        ct = (r.headers.get("Content-Type") or "").split(";")[0]
        if r.ok and ct.startswith("image/") and len(r.content) < 3_000_000:
            data = (r.content, ct)
    except Exception as e:  # noqa: BLE001
        COVER_DIAG["img"] = type(e).__name__
    with _cover_lock:
        _img_cache[url] = (now + (6 * 3600 if data else 900),) + (data or (None, None))
        if len(_img_cache) > 600:                  # como mucho unas 600 imágenes en memoria por proceso
            for k in sorted(_img_cache, key=lambda k: _img_cache[k][0])[:200]:
                _img_cache.pop(k, None)
    return data


_outside = threading.BoundedSemaphore(2)             # descargas de imágenes de fuera que se permiten a la vez dentro de la web


def fetch_image_guarded(url):
    """Como fetch_image, pero sin dejar que las redes lentas ocupen los hilos de la web: si ya hay dos descargas en
    marcha, no espera (devuelve None y la pantalla enseña la imagen de la campaña; la lectura nocturna la guardará)."""
    if not url or not _outside.acquire(blocking=False):
        return None
    try:
        return fetch_image(url)
    finally:
        _outside.release()


def image_response(data, days=0.25):
    """Una imagen servida desde aquí. `days`: cuánto la guarda el navegador de quien la ve."""
    body, ct = data
    if ct not in ("image/jpeg", "image/png", "image/webp", "image/gif", "image/avif"):
        ct = "application/octet-stream"                      # un SVG de fuera no se sirve como imagen desde esta web
    resp = Response(body, mimetype=ct)
    resp.headers["Cache-Control"] = f"private, max-age={int(days * 86400)}"
    return resp


@app.route("/portada-inicio/<int:tid>")
def landing_tile_img(tid):
    t = db.session.get(LandingTile, tid)
    if not t or t.status != "ok" or not t.thumb_data:
        abort(404)
    resp = Response(t.thumb_data, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


LANDING_TILE_SIZE = (360, 640)
_tiles_lock = threading.Lock()


def load_landing_tiles():
    """Saca la portada (y las vistas) de cada enlace pendiente. Gratis con yt-dlp; si falla y hay Apify, con Apify
    (1 resultado por enlace). Va en un hilo aparte para no hacer esperar al admin."""
    if not _tiles_lock.acquire(blocking=False):
        return
    try:
        with app.app_context():
            for t in LandingTile.query.filter_by(status="cargando").order_by(LandingTile.id).all():
                thumb, views, err = "", None, ""
                try:
                    got = viewcounter.ytdlp_video_cover(t.url)
                    thumb, views = got["thumb"], got["views"]
                except Exception as exc:  # noqa: BLE001
                    err = str(exc)[:160]
                if not thumb and viewcounter.APIFY_TOKEN:
                    try:
                        plat = viewcounter.detect_platform(t.url)
                        found = viewcounter.info_by_id(plat, viewcounter.fetch_items(plat, [viewcounter.normalize_url(t.url)]))
                        item = found.get(viewcounter.video_id(viewcounter.normalize_url(t.url))) or {}
                        thumb, views = item.get("thumb") or "", item.get("views") if views is None else views
                    except Exception as exc:  # noqa: BLE001
                        err = err or str(exc)[:160]
                data = fetch_image(thumb) if thumb else None
                small = shrink_image(data[0], LANDING_TILE_SIZE) if data else None
                if small:
                    t.thumb_data, t.status, t.views, t.error = small, "ok", views, ""
                else:
                    t.status, t.error = "error", (err or "No se pudo sacar la portada de este enlace.")[:200]
                db.session.commit()
            _ttl.pop("landing_wall", None)
    finally:
        _tiles_lock.release()


@app.route("/portada-clip/<int:sid>")
def landing_cover(sid):
    """Portada de un clip para la página pública: solo de clips aprobados (vídeos ya públicos en las redes) y solo la
    que está guardada en la base de datos. No pide nada a las redes desde aquí."""
    s = db.session.get(Submission, sid)
    if not s or s.status != "aprobado" or not (s.thumb_ok and s.thumb_data):
        abort(404)
    resp = Response(s.thumb_data, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.route("/clip/<int:sid>/portada")
@login_required
def clip_cover(sid):
    """Portada del clip servida desde la web: la fresca de TikTok y, si no, la que dio Apify. Si no hay, 404 (sale la de la campaña)."""
    # Un calendario pide decenas a la vez: solo se lee la foto, y el navegador la guarda un mes (la portada de un vídeo no cambia)
    row = db.session.query(Submission.thumb_ok, Submission.thumb_data).filter(Submission.id == sid).first() or abort(404)
    if row.thumb_ok and row.thumb_data:
        return image_response((row.thumb_data, "image/jpeg"), days=30)
    s = db.session.get(Submission, sid) or abort(404)
    for u in ((tiktok_cover(s.url) if s.platform == "tiktok" else ""), s.thumb_url):
        data = fetch_image_guarded(u)
        if data:
            if not s.thumb_ok:                             # se guarda ya: la próxima vez sale de la base de datos
                small = shrink_image(data[0], (240, 320))
                if small:
                    s.thumb_data, s.thumb_ok = small, True
                    db.session.commit()
            return image_response(data)
    abort(404)


@app.route("/cuenta-red/<int:aid>/foto")
@login_required
def account_photo(aid):
    """Foto de perfil de una cuenta de red, servida desde la web (las de TikTok e Instagram no se dejan enlazar y caducan)."""
    acc = db.session.get(CampaignAccount, aid) or abort(404)
    if acc.avatar_ok and acc.avatar_data:
        return image_response((acc.avatar_data, "image/jpeg"), days=1)
    data = fetch_image_guarded(acc.avatar_url)
    if not data:
        abort(404)
    return image_response(data)


@app.route("/admin/probar-portadas")
@admin_required
def admin_probe_covers():
    """Panel técnico: prueba con el último clip de TikTok si llegan la portada y la foto de la cuenta."""
    if not is_tech():
        abort(403)
    s = Submission.query.filter_by(platform="tiktok").order_by(Submission.id.desc()).first()
    if not s:
        flash("No hay clips de TikTok para probar.", "error")
        return redirect(settings_url("lectura"))
    COVER_DIAG.clear()
    _tt_cover_cache.pop(s.url, None)
    th = tiktok_cover(s.url)
    if th:
        _img_cache.pop(th, None)
    img = fetch_image(th) if th else None
    accs = CampaignAccount.query.filter_by(campaign_id=s.campaign_id, platform="tiktok").all()
    with_photo = sum(1 for a in accs if a.avatar_url)
    saved = sum(1 for a in accs if a.avatar_ok)
    n_thumbs = Submission.query.filter_by(thumb_ok=True).count()
    msg = COVER_DIAG.get("oembed_msg")
    flash(f"Clip #{s.id}: TikTok respondió {COVER_DIAG.get('oembed', '—')}{' (' + msg + ')' if msg else ''} · portada {'sí' if th else 'no'}"
          f" · imagen {'descargada' if img else 'no descargada'} ({COVER_DIAG.get('img', '—')})"
          f" · cuentas de TikTok con enlace de foto: {with_photo} de {len(accs)}, con foto guardada: {saved}"
          f" · portadas guardadas en toda la web: {n_thumbs}.", "success" if img else "error")
    return redirect(settings_url("lectura"))


def dur_label(secs):
    """1 h 34 min · 57 min · 3:52 (lecciones)."""
    secs = int(secs or 0)
    if secs >= 3600:
        return f"{secs // 3600} h {secs % 3600 // 60} min"
    return f"{max(secs // 60, 1)} min" if secs else ""


def course_progress(course, user_id):
    ids = [ls.id for ls in course.visible_lessons]
    done = {p.lesson_id for p in LessonProgress.query.filter(LessonProgress.user_id == user_id,
                                                             LessonProgress.lesson_id.in_(ids or [0]),
                                                             LessonProgress.completed_at.isnot(None))}
    nxt = next((ls for ls in course.visible_lessons if ls.id not in done), None)
    chapters = sum(1 for ch in course.chapters if any(ls.published for ls in ch.lessons))
    return {"total": len(ids), "done": len(done), "pct": round(len(done) / len(ids) * 100) if ids else 0,
            "next": nxt or (course.visible_lessons[0] if ids else None), "done_ids": done, "finished": bool(ids) and not nxt,
            "chapters": chapters, "duration": dur_label(sum(ls.duration or 0 for ls in course.visible_lessons))}


@app.route("/formacion")
@login_required
def courses():
    rows = [(c, course_progress(c, current_user.id)) for c in
            Course.query.filter_by(published=True).order_by(Course.position, Course.id).all()]
    return render_template("courses.html", rows=[r for r in rows if r[1]["total"]], hl=request.args.get("destacar", type=int))


@app.route("/formacion/<int:cid>")
@login_required
def course(cid):
    c = db.session.get(Course, cid)
    if not c or (not c.published and not current_user.is_admin):
        abort(404)
    pr = course_progress(c, current_user.id)
    order = c.visible_lessons if not current_user.is_admin else c.lessons
    if not order:
        flash("Este curso aún no tiene lecciones.", "info")
        return redirect(url_for("courses"))
    # como en Whop: entras directamente donde lo dejaste (la última lección empezada y sin acabar, o la siguiente sin ver)
    ids = [ls.id for ls in order]
    last = (LessonProgress.query.filter(LessonProgress.user_id == current_user.id, LessonProgress.lesson_id.in_(ids),
                                        LessonProgress.completed_at.is_(None))
            .order_by(LessonProgress.updated_at.desc()).first())
    target = db.session.get(Lesson, last.lesson_id) if last else (pr["next"] if pr["next"] in order else order[0])
    return redirect(url_for("lesson", lid=target.id))


@app.route("/formacion/<int:cid>/portada")
def course_cover(cid):
    c = db.session.get(Course, cid)
    if not c or not c.cover_version:
        abort(404)
    resp = Response(c.cover_data, mimetype="image/webp")
    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return resp


@app.route("/formacion/leccion/<int:lid>")
@login_required
def lesson(lid):
    ls = db.session.get(Lesson, lid)
    if not ls or ((not ls.published or not ls.chapter.course.published) and not current_user.is_admin):
        abort(404)
    c = ls.chapter.course
    order = c.visible_lessons if not current_user.is_admin else c.lessons
    i = order.index(ls) if ls in order else 0
    pr = course_progress(c, current_user.id)
    mine = LessonProgress.query.filter_by(user_id=current_user.id, lesson_id=ls.id).first()
    rows = {r.lesson_id: r for r in LessonProgress.query.filter(LessonProgress.user_id == current_user.id,
                                                                  LessonProgress.lesson_id.in_([x.id for x in order] or [0]))}
    seen = {x.id: (100 if rows.get(x.id) and rows[x.id].completed_at else watch_pct(rows.get(x.id), x.duration)) for x in order}
    return render_template("lesson.html", ls=ls, c=c, pr=pr, embed=lesson_embed(ls), mine=mine, thumb=lesson_thumb, seen=seen,
                           prev_=order[i - 1] if i > 0 else None, next_=order[i + 1] if i < len(order) - 1 else None)


WATCH_DONE = 0.9          # la lección cuenta como vista al ver de verdad el 90 % del vídeo (saltar al final no vale)
WATCH_MAX_SPEED = 2.2     # como mucho se pueden ver así de rápido (vídeo a 2x + margen); más rápido = no se cuenta


def parse_ranges(text_, limit):
    """"0-120,300-410" → [(0, 120), (300, 410)], unidos y dentro de [0, limit]."""
    out = []
    for part in (text_ or "").split(",")[:400]:
        a, _, b = part.partition("-")
        try:
            a, b = max(int(float(a)), 0), min(int(float(b)), limit)
        except ValueError:
            continue
        if b > a:
            out.append((a, b))
    out.sort()
    merged = []
    for a, b in out:
        if merged and a <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def ranges_total(rs):
    return sum(b - a for a, b in rs)


def watch_pct(row, duration):
    if not row or not duration:
        return 0
    return min(round(ranges_total(parse_ranges(row.watched, duration)) / duration * 100), 100)


@app.route("/formacion/leccion/<int:lid>/progreso", methods=["POST"])
@login_required
def lesson_progress(lid):
    """Guarda lo que se ha visto de verdad del vídeo y marca la lección como vista sola al llegar al 90 %.
    Las lecciones sin vídeo (texto o archivo) se marcan al abrirlas un rato (done=1)."""
    ls = db.session.get(Lesson, lid) or abort(404)
    row = LessonProgress.query.filter_by(user_id=current_user.id, lesson_id=ls.id).first()
    now = datetime.utcnow()
    if not row:
        row = LessonProgress(user_id=current_user.id, lesson_id=ls.id, watched="", updated_at=now - timedelta(seconds=30))
        db.session.add(row)
    secs = request.form.get("seconds", type=int)
    if secs is not None and secs >= 0:
        row.seconds = min(secs, 24 * 3600)
    has_video = bool(lesson_embed(ls))
    duration = ls.duration or 0
    if has_video and not duration:                              # YouTube / Vimeo: la duración la dice el reproductor
        duration = min(max(request.form.get("duration", type=int) or 0, 0), 6 * 3600)
    if has_video and duration and request.form.get("ranges"):
        old = parse_ranges(row.watched, duration)
        new = parse_ranges((row.watched or "") + "," + request.form["ranges"], duration)
        gained = ranges_total(new) - ranges_total(old)
        elapsed = (now - (row.updated_at or now)).total_seconds()
        if gained <= elapsed * WATCH_MAX_SPEED + 15:            # no se puede «ver» más rápido de lo que pasa el tiempo
            row.watched = ",".join(f"{a}-{b}" for a, b in new)
        if not row.completed_at and ranges_total(parse_ranges(row.watched, duration)) >= duration * WATCH_DONE:
            row.completed_at = now
    elif not has_video and request.form.get("done") == "1" and not row.completed_at:
        row.completed_at = now
    row.updated_at = now
    db.session.commit()
    pct = 100 if row.completed_at else watch_pct(row, duration)
    if wants_json():
        return {"ok": True, "done": bool(row.completed_at), "pct": pct}
    return redirect(url_for("lesson", lid=ls.id))


@app.route("/formacion/leccion/<int:lid>/archivo")
@login_required
def lesson_file(lid):
    ls = db.session.get(Lesson, lid)
    if not ls or not ls.file_name or ((not ls.published or not ls.chapter.course.published) and not current_user.is_admin):
        abort(404)
    resp = Response(ls.file_data or b"", mimetype=ls.file_mime or "application/octet-stream")
    safe = re.sub(r"[^A-Za-z0-9._ -]", "_", ls.file_name)[:120] or "archivo"
    resp.headers["Content-Disposition"] = f'attachment; filename="{safe}"'
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


# ---- panel
def _move(model, item, siblings, direction):
    siblings = list(siblings)
    for n, x in enumerate(siblings):
        x.position = n
    i = siblings.index(item)
    j = i - 1 if direction == "subir" else i + 1
    if 0 <= j < len(siblings):
        siblings[i].position, siblings[j].position = siblings[j].position, siblings[i].position


@app.route("/admin/formacion", methods=["GET", "POST"])
@admin_required
def admin_courses():
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()[:160]
        if not title:
            flash("Escribe el nombre del curso.", "error")
            return redirect(url_for("admin_courses"))
        c = Course(title=title, position=Course.query.count())
        db.session.add(c)
        db.session.flush()
        db.session.add(Chapter(course_id=c.id, title="Capítulo 1", position=0))
        audit("curso_creado", title)
        db.session.commit()
        return redirect(url_for("admin_course", cid=c.id))
    rows = []
    for c in Course.query.order_by(Course.position, Course.id).all():
        ids = [ls.id for ls in c.lessons]
        learners = (db.session.query(db.func.count(db.distinct(LessonProgress.user_id)))
                    .filter(LessonProgress.lesson_id.in_(ids or [0])).scalar() or 0)
        completed = (LessonProgress.query.filter(LessonProgress.lesson_id.in_(ids or [0]),
                                                 LessonProgress.completed_at.isnot(None)).count())
        rows.append({"c": c, "lessons": len(ids), "learners": learners,
                     "avg": round(completed / (learners * len(ids)) * 100) if learners and ids else 0})
    return render_template("admin/courses.html", rows=rows, bunny=bunny_ready())


@app.route("/admin/formacion/<int:cid>", methods=["GET", "POST"])
@admin_required
def admin_course(cid):
    c = db.session.get(Course, cid) or abort(404)
    if request.method == "POST":
        act = request.form.get("act", "")
        if act == "guardar":
            c.title = (request.form.get("title") or c.title).strip()[:160] or c.title
            c.description = (request.form.get("description") or "").strip()[:4000]
            c.published = bool(request.form.get("published"))
            f = request.files.get("cover_file")
            if f and f.filename:
                data = process_cover(f)
                if not data:
                    flash("La portada tiene que ser una imagen (JPG, PNG o WEBP).", "error")
                    return redirect(url_for("admin_course", cid=c.id))
                c.cover_data, c.cover_version = data, (c.cover_version or 0) + 1
            elif request.form.get("remove_cover"):
                c.cover_data, c.cover_version = None, 0
            flash("Curso guardado.", "ok")
        elif act == "capitulo":
            db.session.add(Chapter(course_id=c.id, title=(request.form.get("title") or "Capítulo nuevo").strip()[:160],
                                   position=len(c.chapters)))
        elif act in ("cap_subir", "cap_bajar", "cap_borrar", "cap_nombre"):
            ch = db.session.get(Chapter, request.form.get("chapter", type=int) or 0)
            if not ch or ch.course_id != c.id:
                abort(404)
            if act == "cap_borrar":
                db.session.delete(ch)
            elif act == "cap_nombre":
                ch.title = (request.form.get("title") or ch.title).strip()[:160] or ch.title
            else:
                _move(Chapter, ch, c.chapters, "subir" if act == "cap_subir" else "bajar")
        elif act == "leccion":
            ch = db.session.get(Chapter, request.form.get("chapter", type=int) or 0)
            if not ch or ch.course_id != c.id:
                abort(404)
            ls = Lesson(chapter_id=ch.id, title=(request.form.get("title") or "Lección nueva").strip()[:160],
                        position=len(ch.lessons))
            db.session.add(ls)
            db.session.commit()
            return redirect(url_for("admin_lesson", lid=ls.id))
        elif act in ("les_subir", "les_bajar"):
            ls = db.session.get(Lesson, request.form.get("lesson", type=int) or 0)
            if not ls or ls.chapter.course_id != c.id:
                abort(404)
            _move(Lesson, ls, ls.chapter.lessons, "subir" if act == "les_subir" else "bajar")
        elif act == "borrar":
            audit("curso_borrado", c.title)
            db.session.delete(c)
            db.session.commit()
            flash("Curso borrado.", "ok")
            return redirect(url_for("admin_courses"))
        else:
            abort(400)
        db.session.commit()
        return redirect(url_for("admin_course", cid=c.id))
    stats = {ls.id: LessonProgress.query.filter(LessonProgress.lesson_id == ls.id,
                                                LessonProgress.completed_at.isnot(None)).count() for ls in c.lessons}
    return render_template("admin/course.html", c=c, stats=stats)


ALLOWED_FILES = {".pdf", ".zip", ".png", ".jpg", ".jpeg", ".txt", ".docx", ".xlsx", ".pptx", ".mp3", ".srt"}


@app.route("/admin/formacion/leccion/<int:lid>", methods=["GET", "POST"])
@admin_required
def admin_lesson(lid):
    ls = db.session.get(Lesson, lid) or abort(404)
    if request.method == "POST":
        act = request.form.get("act", "guardar")
        if act == "borrar":
            cid = ls.chapter.course_id
            if ls.video_guid and bunny_ready():
                try:
                    bunny_call("DELETE", f"/videos/{ls.video_guid}")
                except requests.RequestException:
                    log.warning("No se pudo borrar el vídeo de Bunny %s", ls.video_guid)
            db.session.delete(ls)
            db.session.commit()
            flash("Lección borrada.", "ok")
            return redirect(url_for("admin_course", cid=cid))
        if act == "quitar_video":
            ls.video_guid, ls.video_status, ls.duration = "", "", 0
        elif act == "quitar_archivo":
            ls.file_name, ls.file_mime, ls.file_data = "", "", None
        else:
            ls.title = (request.form.get("title") or ls.title).strip()[:160] or ls.title
            ls.body = (request.form.get("body") or "").strip()[:20000]
            url = (request.form.get("video_url") or "").strip()[:500]
            ls.video_url = url if url.startswith("https://") else ""
            ls.published = bool(request.form.get("published"))
            ch = request.form.get("chapter", type=int)
            if ch and ch != ls.chapter_id:
                target = db.session.get(Chapter, ch)
                if target and target.course_id == ls.chapter.course_id:
                    ls.chapter_id, ls.position = target.id, len(target.lessons)
            f = request.files.get("file")
            if f and f.filename:
                ext = os.path.splitext(f.filename.lower())[1]
                if ext not in ALLOWED_FILES:
                    flash("Ese tipo de archivo no se puede subir. Usa PDF, ZIP, imagen, texto u Office.", "error")
                    return redirect(url_for("admin_lesson", lid=ls.id))
                ls.file_data, ls.file_name = f.read(), os.path.basename(f.filename)[:160]
                ls.file_mime = (f.mimetype or "application/octet-stream")[:80]
        db.session.commit()
        flash("Lección guardada.", "ok")
        return redirect(url_for("admin_lesson", lid=ls.id))
    return render_template("admin/lesson.html", ls=ls, c=ls.chapter.course, bunny=bunny_ready(), embed=lesson_embed(ls))


@app.route("/admin/formacion/leccion/<int:lid>/video", methods=["POST"])
@admin_required
def admin_lesson_video(lid):
    """Prepara la subida directa del navegador a Bunny: crea el vídeo y da una firma que caduca en 2 horas."""
    ls = db.session.get(Lesson, lid) or abort(404)
    if not bunny_ready():
        return {"ok": False, "error": "Faltan BUNNY_LIBRARY_ID y BUNNY_API_KEY en Railway."}, 400
    try:
        ok, code, data = bunny_call("POST", "/videos", json={"title": f"{ls.chapter.course.title} · {ls.title}"[:200]})
    except requests.RequestException:
        return {"ok": False, "error": "Bunny no responde. Inténtalo en un momento."}, 502
    if not ok or not data.get("guid"):
        return {"ok": False, "error": f"Bunny respondió {code}. Revisa la clave y la biblioteca."}, 502
    old = ls.video_guid
    ls.video_guid, ls.video_status, ls.duration = data["guid"], "subiendo", 0
    db.session.commit()
    if old:
        try:
            bunny_call("DELETE", f"/videos/{old}")
        except requests.RequestException:
            pass
    exp = int(time.time()) + 2 * 3600
    sig = hashlib.sha256(f"{BUNNY_LIBRARY_ID}{BUNNY_API_KEY}{exp}{ls.video_guid}".encode()).hexdigest()
    return {"ok": True, "guid": ls.video_guid, "library": BUNNY_LIBRARY_ID, "expire": exp, "signature": sig,
            "endpoint": "https://video.bunnycdn.com/tusupload"}


@app.route("/mis-clips/<int:sid>/estadisticas", methods=["POST"])
@login_required
def stats_video_prepare(sid):
    """El clipper sube la grabación de sus estadísticas directo a Bunny (como en la formación)."""
    sub = db.session.get(Submission, sid)
    if not sub or sub.user_id != current_user.id:
        abort(404)
    if not needs_stats(sub) and sub.stats_status != "subiendo":
        return {"ok": False, "error": "Este clip ya no necesita el vídeo."}, 400
    if not bunny_ready():
        return {"ok": False, "error": "La subida de vídeos no está disponible ahora mismo."}, 503
    try:
        ok, code, data = bunny_call("POST", "/videos", json={"title": f"Estadísticas clip {sub.id} · {sub.campaign.song}"[:200]})
    except requests.RequestException:
        return {"ok": False, "error": "El servidor de vídeos no responde. Inténtalo en un momento."}, 502
    if not ok or not data.get("guid"):
        log.warning("Bunny no creó el vídeo de estadísticas (%s)", code)
        return {"ok": False, "error": "No se pudo preparar la subida. Inténtalo en un momento."}, 502
    old = sub.stats_guid
    sub.stats_guid, sub.stats_status = data["guid"], "subiendo"
    db.session.commit()
    if old:
        try:
            bunny_call("DELETE", f"/videos/{old}")
        except requests.RequestException:
            pass
    exp = int(time.time()) + 2 * 3600
    sig = hashlib.sha256(f"{BUNNY_LIBRARY_ID}{BUNNY_API_KEY}{exp}{sub.stats_guid}".encode()).hexdigest()
    return {"ok": True, "guid": sub.stats_guid, "library": BUNNY_LIBRARY_ID, "expire": exp, "signature": sig,
            "endpoint": "https://video.bunnycdn.com/tusupload", "max": STATS_MAX_MB * 1024 * 1024}


@app.route("/mis-clips/<int:sid>/estadisticas/listo", methods=["POST"])
@login_required
def stats_video_done(sid):
    sub = db.session.get(Submission, sid)
    if not sub or sub.user_id != current_user.id or not sub.stats_guid:
        abort(404)
    if sub.stats_status != "enviado":
        sub.stats_status, sub.stats_at, sub.stats_reason = "enviado", datetime.utcnow(), ""
        audit("estadisticas_enviadas", f"#{sub.id} de {current_user.email}")
        db.session.commit()
    if wants_json():
        return {"ok": True}
    flash("Verificación enviada. Ya está en revisión.", "ok")
    return redirect(url_for("my_clips", tab="estadisticas"))


def stats_embed(sub):
    if sub.stats_guid and BUNNY_LIBRARY_ID:
        return f"https://iframe.mediadelivery.net/embed/{BUNNY_LIBRARY_ID}/{sub.stats_guid}?autoplay=false&preload=false&responsive=true"
    return ""


BUNNY_STATUS = {0: "subiendo", 1: "subiendo", 2: "procesando", 3: "procesando", 4: "listo", 5: "error", 6: "error"}


@app.route("/admin/formacion/leccion/<int:lid>/video/estado")
@admin_required
def admin_lesson_video_status(lid):
    ls = db.session.get(Lesson, lid) or abort(404)
    if not ls.video_guid or not bunny_ready():
        return {"status": ls.video_status or ""}
    try:
        ok, _, data = bunny_call("GET", f"/videos/{ls.video_guid}")
    except requests.RequestException:
        return {"status": ls.video_status}
    if ok:
        ls.video_status = BUNNY_STATUS.get(data.get("status"), ls.video_status)
        ls.duration = int(data.get("length") or ls.duration or 0)
        db.session.commit()
    return {"status": ls.video_status, "duration": ls.duration}


@app.route("/sw.js")
def service_worker():
    """Programa del navegador que muestra los avisos aunque la web esté cerrada."""
    resp = app.send_static_file("sw.js")
    resp.headers["Content-Type"] = "application/javascript; charset=utf-8"
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@app.route("/notificaciones", methods=["GET", "POST"])
@login_required
def notification_settings():
    u = current_user
    if not CLIPPER_PUSH:
        return redirect(url_for("account"))
    if request.method == "POST":
        off = [f"{e}.{c}" for e in NOTIFY_EVENTS for c in NOTIFY_CHANNELS if not request.form.get(f"{e}.{c}")]
        u.notify_off = ",".join(off)[:400]
        if "whatsapp" in request.form:
            wa = re.sub(r"[^\d+]", "", request.form.get("whatsapp", ""))[:20]
            if wa and not re.match(r"^\+?\d{8,15}$", wa):
                flash("Escribe tu WhatsApp con el prefijo del país, por ejemplo +34 600 000 000.", "error")
                return redirect(url_for("notification_settings"))
            u.whatsapp = wa
        db.session.commit()
        if wants_json():
            return {"ok": True}
        flash("Avisos guardados.", "ok")
        return redirect(url_for("account", _anchor="notificaciones"))
    return redirect(url_for("account", _anchor="notificaciones"))


@app.route("/push/suscribir", methods=["POST"])
@login_required
def push_subscribe():
    if not CLIPPER_PUSH:
        abort(404)
    endpoint = (request.form.get("endpoint") or "").strip()
    p256dh, auth = (request.form.get("p256dh") or "").strip(), (request.form.get("auth") or "").strip()
    if not endpoint.startswith("https://") or len(endpoint) > 800 or not p256dh or not auth or len(p256dh) > 200 or len(auth) > 60:
        return {"ok": False}, 400
    row = PushSub.query.filter_by(endpoint=endpoint).first()
    if row:
        row.user_id, row.p256dh, row.auth = current_user.id, p256dh, auth
    else:
        if PushSub.query.filter_by(user_id=current_user.id).count() >= 10:
            db.session.delete(PushSub.query.filter_by(user_id=current_user.id).order_by(PushSub.created_at).first())
        db.session.add(PushSub(user_id=current_user.id, endpoint=endpoint, p256dh=p256dh, auth=auth))
    db.session.commit()
    return {"ok": True}


@app.route("/push/quitar", methods=["POST"])
@login_required
def push_unsubscribe():
    PushSub.query.filter_by(user_id=current_user.id, endpoint=(request.form.get("endpoint") or "").strip()).delete()
    db.session.commit()
    return {"ok": True}


def render_for(text_, user):
    """Personaliza un aviso: {nombre} → el nombre del clipper."""
    first = (user.name or "").split()[0] if user.name else ""
    return text_.replace("{nombre}", first).replace("{Nombre}", first)


@app.route("/admin/avisos", methods=["GET", "POST"])
@admin_required
def admin_notify():
    """Avisos a clippers: se eligen de una lista con filtros (mejores, peores, inactivos…), se ve cómo quedará
    y llegan como mensaje a su chat de soporte (y a la campanita / móvil)."""
    camps = Campaign.query.filter(Campaign.status != DIST_STATUS).order_by(Campaign.created_at.desc()).all()
    if request.method == "POST":
        ids = [int(x) for x in request.form.getlist("uids") if x.isdigit()][:5000]
        body = (request.form.get("body") or "").strip()[:1000]
        title = (request.form.get("title") or "").strip()[:80] or "Mensaje del equipo"
        if len(body) < 3:
            flash("Escribe el mensaje.", "error")
            return redirect(url_for("admin_notify"))
        if not ids:
            flash("Elige al menos un clipper de la lista.", "error")
            return redirect(url_for("admin_notify"))
        users = User.query.filter(User.id.in_(ids), User.is_admin.is_(False), User.is_banned.is_(False)).all()
        for u in users:                            # solo al chat de soporte (la campanita lo enseña sola como mensaje)
            text_ = render_for(body, u)
            db.session.add(Message(user_id=u.id, from_admin=True, sender_id=current_user.id, body=text_,
                                   read_by_admin=True, read_by_user=False))
            notify_user(u.id, "mensaje", title, text_, "/soporte", bell=False)
        audit("aviso_enviado", f"{len(users)} clippers · {body[:60]}")
        db.session.commit()
        flash(f"Mensaje enviado a {len(users)} {'clipper' if len(users) == 1 else 'clippers'}.", "ok" if users else "error")
        return redirect(url_for("admin_notify"))
    return render_template("admin/notify.html", camps=camps, push_ready=push_ready(),
                           devices=PushSub.query.count(), people=notify_people(),
                           auto=AUTO_NOTICES, auto_state=auto_notices(), mail_state=auto_mail(), mail_ready=mail_ready(),
                           mail_day=mail_counts()[0] if mail_ready() else 0, MAIL_DAY_MAX=MAIL_DAY_MAX)


@app.route("/admin/avisos/automaticos", methods=["POST"])
@admin_required
def admin_auto_notices():
    """Avisos → «Automáticos»: qué mensajes manda la web sola (una casilla por tipo)."""
    if not admin_can("admin_notify"):
        abort(403)
    state = {k: bool(request.form.get(k)) for k in AUTO_KEYS}
    mail = {k: bool(request.form.get("mail_" + k)) for k in AUTO_KEYS}
    set_setting("auto_notices", json.dumps(state))
    set_setting("auto_mail", json.dumps(mail))
    audit("avisos_automaticos", "campanita: " + (", ".join(k for k, v in state.items() if v) or "ninguno")
          + " · correo: " + (", ".join(k for k, v in mail.items() if v) or "ninguno"))
    db.session.commit()
    if request.headers.get("X-Requested-With") == "fetch":
        return ("", 204)
    flash("Avisos automáticos guardados.", "ok")
    return redirect(url_for("admin_notify", _anchor="automaticos"))


def notify_people():
    """Clippers para la lista de avisos, con lo justo para filtrarlos: vistas y dinero de 30 días, último clip y campañas."""
    since = datetime.utcnow() - timedelta(days=30)
    users = User.query.filter(User.is_admin.is_(False), User.is_banned.is_(False)).order_by(User.created_at.desc()).all()
    stats = {uid: (int(v or 0), float(e or 0), n) for uid, v, e, n in (
        db.session.query(Submission.user_id, db.func.sum(Submission.views),
                         db.func.sum(db.case((Submission.status == "aprobado", Submission.earned), else_=0)),
                         db.func.count(Submission.id))
        .filter(Submission.created_at >= since).group_by(Submission.user_id))}
    last = dict(db.session.query(Submission.user_id, db.func.max(Submission.created_at)).group_by(Submission.user_id).all())
    camps = {}
    for uid, cid in db.session.query(CampaignMember.user_id, CampaignMember.campaign_id).filter(CampaignMember.status == "aceptada"):
        camps.setdefault(uid, []).append(cid)
    now = datetime.utcnow()
    out = []
    for u in users:
        v, e, n = stats.get(u.id, (0, 0.0, 0))
        lc = last.get(u.id)
        out.append({"u": u, "views": v, "earned": round(e, 2), "clips": n, "last": lc,
                    "idle": (now - lc).days if lc else None, "camps": camps.get(u.id, []),
                    "new": (now - (u.created_at or now)).days <= 14})
    active = [p for p in out if p["camps"]]                    # los que están en alguna campaña
    for p in sorted(active, key=lambda p: (-p["earned"], -p["views"]))[:max(5, len(active) // 5)]:
        if p["earned"] > 0 or p["views"] > 0:
            p["best"] = True
    for p in sorted(active, key=lambda p: (p["views"], p["clips"]))[:max(5, len(active) // 5)]:
        if not p.get("best"):
            p["worst"] = True
    for p in out:                                              # actividad: para los filtros de la lista
        i = p["idle"]
        p["act"] = "never" if i is None else "week" if i < 7 else "idle30" if i >= 30 else "idle7"
        p["inactive"] = bool(p["camps"]) and (i is None or i >= 7)
    return sorted(out, key=lambda p: (-p["earned"], -p["views"]))


@app.route("/admin/ajustes/claves-avisos", methods=["POST"])
@admin_required
def admin_vapid_keys():
    """Genera un par de claves para los avisos (no se guarda: se enseña una vez para pegarla en Railway)."""
    priv, pub = webpush.new_vapid_keys()
    return render_template("admin/vapid.html", priv=priv, pub=pub)


BELL_ICONS = {"clip_nuevo": "film", "inactividad": "clock", "mod": "users", "estadisticas": "film", "clip_aprobado": "ok", "clip_rechazado": "x", "campana_nueva": "flag", "plazas": "users", "retiro": "cash",
              "mensaje": "chat", "anuncio": "megaphone", "destacado": "megaphone", "llamada": "bell", "publicacion": "cal"}


def _bell_img(camp):
    """Miniatura de la portada para un aviso (vacío si la campaña no tiene o ya no existe)."""
    return cover_src(camp, 160) if camp else ""


def bell_data():
    """Lo que sale en la campanita: lista de avisos y cuántos hay sin leer."""
    if not current_user.is_authenticated:
        return {"rows": [], "unread": 0}
    items = []
    if current_user.is_admin:
        nc = admin_counts()
        camps_ = {c.id: c for c in Campaign.query.all()}
        names = {k: c.song for k, c in camps_.items()}
        for cid_, pd in pending_by_campaign().items():
            if pd["clips"] and admin_can("admin_campaign_review"):
                items.append({"id": None, "icon": "film", "title": f"{pd['clips']} {'clip' if pd['clips'] == 1 else 'clips'} por revisar",
                              "body": names.get(cid_, ""), "url": url_for("admin_campaign_review", cid=cid_), "ago": "", "unread": True,
                              "img": _bell_img(camps_.get(cid_)), "group": "Por hacer"})
            n = pd["requests"] + pd["accounts"]
            if n and admin_can("admin_campaign_requests"):
                items.append({"id": None, "icon": "inbox", "title": f"{n} {'solicitud' if n == 1 else 'solicitudes'}",
                              "body": names.get(cid_, ""), "url": url_for("admin_campaign_requests", cid=cid_), "ago": "", "unread": True,
                              "img": _bell_img(camps_.get(cid_)), "group": "Por hacer"})
            if pd.get("support") and admin_can("admin_campaign_support"):
                items.append({"id": None, "icon": "chat", "title": f"{pd['support']} {'consulta' if pd['support'] == 1 else 'consultas'} en soporte",
                              "body": names.get(cid_, ""), "url": url_for("admin_campaign_support", cid=cid_), "ago": "", "unread": True,
                              "img": _bell_img(camps_.get(cid_)), "group": "Por hacer"})
        for n, ico, one, many, ep in [
                (nc["payouts"], "cash", "retiro en curso", "retiros en curso", "admin_payouts"),
                (nc["messages"], "chat", "mensaje sin leer", "mensajes sin leer", "admin_inbox"),
                (nc["leads"], "megaphone", "creador interesado", "creadores interesados", "admin_leads")]:
            if n > 0 and admin_can(ep):
                items.append({"id": None, "icon": ico, "title": f"{n} {one if n == 1 else many}", "body": "", "url": url_for(ep),
                              "ago": "", "unread": True, "img": "", "group": "Por hacer"})
        return {"rows": items, "unread": len(items)}
    msgs = unread_messages()
    if msgs:
        items.append({"id": None, "icon": "chat", "title": f"{msgs} mensaje{'s' if msgs > 1 else ''} del equipo", "body": "",
                      "url": url_for("support"), "ago": "", "unread": True, "img": "", "group": "Hoy"})
    rows = Notice.query.filter_by(user_id=current_user.id).order_by(Notice.created_at.desc()).limit(30).all()
    cids = {n.campaign_id for n in rows if n.campaign_id}
    camps_ = {c.id: c for c in Campaign.query.filter(Campaign.id.in_(cids))} if cids else {}
    tz = ZoneInfo(os.environ.get("APP_TZ", "Europe/Madrid"))
    local = lambda dt: dt.replace(tzinfo=timezone.utc).astimezone(tz).date()  # noqa: E731
    today = local(datetime.utcnow())
    for n in rows:
        d = (today - local(n.created_at)).days
        group = "Hoy" if d <= 0 else "Ayer" if d == 1 else "Esta semana" if d < 7 else "Anteriores"
        items.append({"id": n.id, "icon": BELL_ICONS.get(n.kind, "bell"), "title": n.title, "body": n.body,
                      "url": url_for("open_notice", nid=n.id), "ago": ago(n.created_at), "unread": not n.read,
                      "img": _bell_img(camps_.get(n.campaign_id)), "group": group})
    unread = Notice.query.filter_by(user_id=current_user.id, read=False).count() + (1 if msgs else 0)
    return {"rows": items, "unread": unread}


@app.route("/avisos/<int:nid>")
@login_required
def open_notice(nid):
    n = db.session.get(Notice, nid)
    if not n or n.user_id != current_user.id:
        abort(404)
    if not n.read:
        n.read = True
        db.session.commit()
    return redirect(safe_next(n.url or "/"))         # (safe_next también corta «/\\otra-web»)


@app.route("/avisos/leer", methods=["POST"])
@login_required
def read_notices():
    Notice.query.filter_by(user_id=current_user.id, read=False).update({"read": True})
    db.session.commit()
    if wants_json():
        return {"ok": True}
    return redirect(request.referrer or url_for("index"))


@app.route("/avisos")
@login_required
def notices():
    d = notice_data()
    if not request.args.get("sin"):                      # el panel nuevo no tiene campanita: no se cuenta nada para ella
        d["bell"] = bell_data()["unread"]
    return d


AGENT_ROLES = {"owner": "Responsable", "reviewer": "Revisor", "support": "Soporte"}


def agent_info(u):
    """Quién responde en el chat de soporte (lo ve el clipper): nombre, foto y puesto."""
    if not u:
        return {"name": f"Equipo {APP_NAME}", "role": "Soporte", "avatar": "", "initial": APP_NAME[:1]}
    return {"name": (u.name or "").split()[0] or f"Equipo {APP_NAME}", "role": AGENT_ROLES.get(u.admin_role or "owner", "Soporte"),
            "avatar": u.avatar_url or "", "initial": u.initial}


def support_team():
    """Los que contestan el soporte (para la cabecera del chat): primero soporte, luego el resto.
    El técnico (quien ve el Panel técnico) no sale: no es del equipo del cliente."""
    order = {"support": 0, "owner": 1, "reviewer": 2}
    admins = [u for u in User.query.filter_by(is_admin=True).all() if (u.admin_role or "owner") in ("support", "owner")
              and (u.email or "").lower() not in TECH_EMAILS]
    return [agent_info(u) for u in sorted(admins, key=lambda u: order.get(u.admin_role or "owner", 9))[:3]]


def message_json(m, viewer_is_admin):
    mine = m.from_admin == viewer_is_admin
    who = f"Equipo {APP_NAME}" if m.from_admin else m.user.name
    agent = agent_info(m.sender) if m.from_admin and not viewer_is_admin else None
    if agent:
        who = f"{agent['name']} · {agent['role']}"
    return {"id": m.id, "body": m.body, "mine": mine, "agent": agent,
            "image": url_for("chat_image", mid=m.id) if m.image_mime else "", "who": who if not mine else "Tú",
            "from_admin": m.from_admin, "ago": ago(m.created_at), "at": m.created_at.strftime("%d/%m/%Y %H:%M")}


def wants_json():
    return request.headers.get("X-Requested-With") == "fetch"


def process_photo(file):
    """Foto del chat: se comprueba que sea una imagen y se guarda limpia y a un tamaño razonable."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        img = Image.open(file.stream, formats=IMG_FORMATS)
        img.verify()
        file.stream.seek(0)
        img = ImageOps.exif_transpose(Image.open(file.stream, formats=IMG_FORMATS)).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) + IMG_BOMB:
        return None
    img.thumbnail((1600, 1600))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82, optimize=True)
    return out.getvalue()


def post_message(owner_id, from_admin):
    body = (request.form.get("body") or "").strip()
    file = request.files.get("image")
    photo = None
    if file and file.filename:
        photo = process_photo(file)
        if not photo:
            return None, "Esa foto no se puede abrir. Prueba con una captura en JPG o PNG."
    if not body and not photo:
        return None, "Escribe un mensaje."
    if len(body) > MAX_MESSAGE_LEN:
        return None, f"El mensaje es demasiado largo (máximo {MAX_MESSAGE_LEN} caracteres)."
    if not from_admin:
        hour_ago = datetime.utcnow() - timedelta(hours=1)
        sent = Message.query.filter(Message.user_id == owner_id, Message.from_admin.is_(False),
                                    Message.created_at >= hour_ago).count()
        if sent >= MAX_MESSAGES_HOUR:
            return None, "Has enviado muchos mensajes seguidos. Espera un poco y vuelve a escribir."
    m = Message(user_id=owner_id, from_admin=from_admin, sender_id=current_user.id, body=body,
                read_by_admin=from_admin, read_by_user=not from_admin)
    if photo:
        m.image_data, m.image_mime = photo, "image/jpeg"
    db.session.add(m)
    db.session.commit()
    if not from_admin:
        notify_phone(f"💬 {current_user.name}", body or "📷 Ha enviado una foto", url_for("admin_chat", uid=owner_id))
    else:
        notify_user(owner_id, "mensaje", "Mensaje del equipo", body[:200] or "Te hemos enviado una foto", "/soporte", bell=False)
    return m, None


def conversation(owner_id, after=0):
    q = Message.query.filter(Message.user_id == owner_id)
    if after:
        q = q.filter(Message.id > after)
    return q.order_by(Message.id).all()


def mark_read(owner_id, by_admin):
    if by_admin:
        Message.query.filter_by(user_id=owner_id, from_admin=False, read_by_admin=False).update({"read_by_admin": True})
    else:
        Message.query.filter_by(user_id=owner_id, from_admin=True, read_by_user=False).update({"read_by_user": True})
    db.session.commit()


@app.route("/soporte", methods=["GET", "POST"])
@login_required
def support():
    if request.method == "POST":
        m, error = post_message(current_user.id, from_admin=False)
        if wants_json():
            return ({"ok": True, "message": message_json(m, False)} if m else ({"ok": False, "error": error}, 400))
        if error:
            flash(error, "error")
        return redirect(url_for("support"))
    msgs = conversation(current_user.id)
    mark_read(current_user.id, by_admin=False)
    prefill = ""
    return render_template("support.html", msgs=msgs, prefill=prefill, team=support_team(), agent_info=agent_info)


@app.route("/soporte/mini")
@login_required
def support_mini():
    """La conversación de soporte sola, para la ventanita del botón flotante."""
    msgs = conversation(current_user.id)
    mark_read(current_user.id, by_admin=False)
    return render_template("_support_mini.html", msgs=msgs, prefill="", team=support_team(), agent_info=agent_info)



@app.route("/chat/foto/<int:mid>")
@login_required
def chat_image(mid):
    m = db.session.get(Message, mid)
    if not m or not m.image_mime or (m.user_id != current_user.id and not admin_can("admin_chat")):   # también mods con «Mensajes»
        abort(404)
    resp = Response(m.image_data, mimetype=m.image_mime)
    resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    return resp


@app.route("/soporte/mensajes")
@login_required
def support_poll():
    msgs = conversation(current_user.id, request.args.get("after", type=int) or 0)
    mark_read(current_user.id, by_admin=False)
    return {"messages": [message_json(m, False) for m in msgs]}


@app.route("/admin/mensajes")
@admin_required
def admin_inbox():
    last_ids = (db.session.query(Message.user_id, db.func.max(Message.id))
                .group_by(Message.user_id).all())
    unread = dict(db.session.query(Message.user_id, db.func.count(Message.id))
                  .filter(Message.from_admin.is_(False), Message.read_by_admin.is_(False))
                  .group_by(Message.user_id).all())
    threads = []
    for uid, mid in last_ids:
        last = db.session.get(Message, mid)
        threads.append({"user": last.user, "last": last, "unread": unread.get(uid, 0)})
    threads.sort(key=lambda t: (t["unread"] == 0, -t["last"].id))
    return render_template("admin/inbox.html", threads=threads)


@app.route("/admin/mensajes/<int:uid>", methods=["GET", "POST"])
@admin_required
def admin_chat(uid):
    user = db.session.get(User, uid) or abort(404)
    if request.method == "POST":
        m, error = post_message(user.id, from_admin=True)
        if m:
            mark_read(user.id, by_admin=True)       # si respondes, lo anterior queda leído
        if wants_json():
            return ({"ok": True, "message": message_json(m, True)} if m else ({"ok": False, "error": error}, 400))
        if error:
            flash(error, "error")
        return redirect(url_for("admin_chat", uid=uid))
    msgs = conversation(user.id)
    mark_read(user.id, by_admin=True)
    accounts = CampaignAccount.query.filter_by(user_id=user.id).order_by(CampaignAccount.created_at.desc()).all()
    members = CampaignMember.query.filter_by(user_id=user.id).order_by(CampaignMember.created_at.desc()).all()
    return render_template("admin/chat.html", user=user, msgs=msgs, m=user_money(user), accounts=accounts,
                           members=members, member_statuses=MEMBER_STATUSES,
                           join_statuses=JOIN_STATUSES)


@app.route("/admin/mensajes/<int:uid>/nuevos")
@admin_required
def admin_chat_poll(uid):
    db.session.get(User, uid) or abort(404)
    msgs = conversation(uid, request.args.get("after", type=int) or 0)
    mark_read(uid, by_admin=True)
    return {"messages": [message_json(m, True) for m in msgs]}


@app.route("/admin/cuenta-campana/<int:aid>/<accion>", methods=["POST"])
@staff_required(_account_camp)
def admin_campaign_account(aid, accion):
    acc = db.session.get(CampaignAccount, aid) or abort(404)
    if accion == "quitar":
        cid_, name, handle = acc.campaign_id, acc.user.name, acc.handle
        n = account_open_clips(acc)
        remove_campaign_account(acc, by_staff=True)
        flash(f"@{handle} de {name} quitada de la campaña." + (f" Sus {n} clips en marcha siguen ahí, pero ya no podrás aprobarlos si no vuelve a añadir la cuenta." if n else ""), "ok")
        return redirect(request.referrer or url_for("admin_campaign_clippers", cid=cid_))
    if accion not in ("aceptar", "rechazar"):
        abort(400)
    label = f"@{acc.handle} ({PLATFORMS.get(acc.platform, acc.platform)})"
    acc.status = "aceptada" if accion == "aceptar" else "rechazada"
    acc.decided_at = datetime.utcnow()
    if accion == "aceptar":
        note = f"¡Te hemos aceptado en «{acc.campaign.song}» con {label}! Ya puedes subir tus vídeos desde la página de la campaña."
    else:
        note = (f"No hemos podido aceptar {label} en «{acc.campaign.song}». "
                "Si crees que es un error, respóndenos por aquí.")
    db.session.add(Message(user_id=acc.user_id, from_admin=True, sender_id=current_user.id, body=note,
                           read_by_admin=True, read_by_user=False))
    audit("clipper_" + ("aceptado" if accion == "aceptar" else "rechazado"),
          f"{acc.user.email} · {label} · «{acc.campaign.song}»")
    db.session.commit()
    flash(f"{acc.user.name} {'aceptado' if accion == 'aceptar' else 'rechazado'} en «{acc.campaign.song}».", "ok")
    return redirect(request.referrer or url_for("admin_campaign_requests", cid=acc.campaign_id))


@app.route("/admin/solicitud/<int:mid>/<accion>", methods=["POST"])
@staff_required(_member_camp)
def admin_campaign_member(mid, accion):
    """Aceptar o rechazar la solicitud de un clipper para entrar en una campaña."""
    mb = db.session.get(CampaignMember, mid) or abort(404)
    if accion not in ("aceptar", "rechazar"):
        abort(400)
    mb.status = "aceptada" if accion == "aceptar" else "rechazada"
    mb.decided_at = datetime.utcnow()
    camp_ = mb.campaign
    if accion == "aceptar" and camp_.max_members:
        db.session.flush()
        if camp_.members_accepted >= camp_.max_members and not camp_.full:
            camp_.full = True
            flash(f"Se han llenado las {camp_.max_members} plazas: la campaña pasa a «plazas completas».", "info")
    if accion == "aceptar":
        note = (f"¡Te hemos aceptado en «{mb.campaign.song}»! Entra en la campaña, añade la cuenta con la que vas a publicar "
                "y verifícala con el código en su bio. En cuanto esté verificada podrás subir tus clips.")
    else:
        note = f"Esta vez no hemos podido aceptarte en «{mb.campaign.song}». Gracias por tu interés."
    db.session.add(Message(user_id=mb.user_id, from_admin=True, sender_id=current_user.id, body=note,
                           read_by_admin=True, read_by_user=False))
    audit("clipper_" + ("aceptado" if accion == "aceptar" else "rechazado"), f"{mb.user.email} · «{mb.campaign.song}»")
    db.session.commit()
    flash(f"{mb.user.name} {'aceptado' if accion == 'aceptar' else 'rechazado'} en «{mb.campaign.song}».", "ok")
    return redirect(request.referrer or url_for("admin_campaign_requests", cid=mb.campaign_id))


# ---------------------------------------------------------------- portada y solicitudes de campaña
BUDGETS = ["Menos de $500", "$500 – $2.000", "$2.000 – $10.000", "Más de $10.000", "Aún no lo sé"]
_LEAD_NEW = {"asistio": "Asistió", "seguimiento": "En seguimiento", "no_asistio": "No asistió", "cancelada": "Cancelada"}   # 25 dic
LEAD_SHORT = {"nueva": "Nueva", "contactada": "Contactada", **_LEAD_NEW, "convertida": "Cliente", "descartada": "Descartado"}   # panel nuevo
LEAD_STATUSES = {"nueva": "Nueva", "contactada": "Contactada", **_LEAD_NEW, "convertida": "Campaña creada", "descartada": "Descartada"}
LEAD_FREE = ("descartada", "cancelada")          # estas ya no ocupan su hora en el calendario


def landing_context():
    camps = active_campaigns()
    active = User.query.filter(User.last_seen_at >= datetime.utcnow() - timedelta(days=7)).count()
    if active >= 50:
        live_text = f"En vivo · {active:,} clippers activos".replace(",", ".")
    elif camps:
        live_text = f"En vivo · {len(camps)} {'campaña activa' if len(camps) == 1 else 'campañas activas'}"
    else:
        live_text = "Nuevas campañas cada semana"
    stats = {   # solo datos reales; la plantilla oculta los que estén a cero
        "views": db.session.query(db.func.coalesce(db.func.sum(Submission.views), 0)).filter(Submission.status == "aprobado").scalar() or 0,
        "paid": cents(db.session.query(db.func.coalesce(db.func.sum(Payout.amount), 0)).filter(Payout.status == "pagado").scalar()),
        "campaigns": len(camps),
    }
    return {"live_text": live_text, "showcase": [(c, campaign_stats(c)) for c in camps[:6]], "stats": stats,
            "wall": landing_wall()}


def landing_wall(n=24):
    """Portadas para las columnas de la portada pública: clips aprobados con su portada ya guardada, de más vistas a
    menos (solo enlaces internos: aquí nunca se sale a buscar nada fuera). Si hay pocas, se completan con las portadas
    de las campañas activas. [(url, vistas o None)]"""
    def load():
        picked = (db.session.query(LandingTile.id, LandingTile.views).filter(LandingTile.status == "ok")
                  .order_by(LandingTile.id).all())
        if picked:            # las imágenes que ya se eligieron a mano siguen saliendo (Mustapha, 24 nov: quitar el
            return [(url_for("landing_tile_img", tid=tid), views) for tid, views in picked]   # apartado no era quitarlas)
        rows = (db.session.query(Submission.id, Submission.views)
                .filter(Submission.status == "aprobado", Submission.thumb_ok.is_(True))
                .order_by(Submission.views.desc()).limit(n).all())
        out = [(url_for("landing_cover", sid=sid), views) for sid, views in rows]
        if len(out) < 8:
            out += [(cover_src(c, 480), None) for c in active_campaigns() if c.cover_version][: 8 - len(out)]
        return out
    return ttl_cache("landing_wall", 600, load)


def landing():
    return render_template("landing.html", **landing_context())


@app.route("/empezar")
def start():
    rol = request.args.get("rol")
    if rol == "campana":
        return redirect(url_for("launch"))
    if rol == "clipper":
        return redirect(url_for("index") if current_user.is_authenticated else url_for("login"))
    return redirect(url_for("index"))


LANDING_ORIGINS = {o.strip().rstrip("/") for o in os.environ.get(
    "LANDING_ORIGINS", "https://clipprofit.es,https://www.clipprofit.es").split(",") if o.strip()}


def save_lead(form, ip):
    """Guarda un creador interesado. Devuelve el texto del error, o None si ha ido bien."""
    recent = CampaignLead.query.filter(CampaignLead.ip == ip,
                                       CampaignLead.created_at >= datetime.utcnow() - timedelta(hours=1)).count()
    if not form.get("name") or not form.get("brand"):
        return "Escribe tu nombre y el de tu canal."
    email = form.get("email", "")
    if "@" not in email or "." not in email.split("@")[-1]:
        return "Escribe un correo válido para poder responderte."
    if recent >= 5:
        return "Has enviado varias solicitudes seguidas. Inténtalo más tarde."
    budget = form.get("budget", "")
    extra = [f"{k}: {v}" for k, v in form.get("extra", {}).items() if v]
    message = "\n".join(filter(None, [form.get("message", ""), *extra]))
    db.session.add(CampaignLead(
        name=form["name"][:120], email=email[:255].lower(), brand=form["brand"][:200], category="streamer",
        budget=budget[:40], link=form.get("link", "")[:500], message=message[:3000], ip=ip))
    db.session.commit()
    log.info("Nuevo creador interesado: %s", form["brand"][:60])
    return None


@app.route("/api/creador-interesado", methods=["POST", "OPTIONS"])
def landing_lead():
    """Recibe el formulario de la landing (clipprofit.es) y lo guarda en «Creadores interesados».
    Solo admite llamadas desde la landing (LANDING_ORIGINS); sin JavaScript, vuelve a la landing con ?enviado=1."""
    origin = (request.headers.get("Origin") or "").rstrip("/")
    allowed = origin in LANDING_ORIGINS

    def answer(body, code=200):
        resp = jsonify(body) if body is not None else Response(status=204)
        if body is not None:
            resp.status_code = code
        if allowed:
            resp.headers["Access-Control-Allow-Origin"] = origin
            resp.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
            resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
            resp.headers["Vary"] = "Origin"
        return resp

    if request.method == "OPTIONS":
        return answer(None)
    if origin and not allowed:
        return answer({"ok": False, "error": "Origen no permitido."}, 403)
    data = request.get_json(silent=True) if request.is_json else request.form
    data = data if hasattr(data, "get") else {}              # una lista o un texto suelto ya no dan error 500
    get = lambda k: " ".join(str(data.get(k) or "").split()) if k != "message" else str(data.get(k) or "").strip()
    known = ("name", "email", "brand", "budget", "link", "message", "website")
    form = {k: get(k) for k in known if k != "website"}
    form["extra"] = {str(k)[:40]: " ".join(str(v).split())[:300] for k, v in list(data.items())[:20]
                     if k not in known and k != "_csrf" and str(v).strip()}
    if str(data.get("website") or "").strip():               # campo trampa: solo lo rellenan los bots
        return answer({"ok": True})
    error = save_lead(form, (request.remote_addr or "")[:64])
    if not request.is_json and not origin:                    # formulario normal sin JavaScript
        back = (request.referrer or "https://clipprofit.es").split("?")[0]
        return redirect(back + ("?enviado=1" if not error else "?error=1"))
    return answer({"ok": not error, "error": error}, 400 if error else 200)


# ---------------------------------------------------------------- reservar llamada (sustituye a Calendly en la landing)
BOOK_DEFAULT = {"days": [0, 1, 2, 3, 4], "start": "10:00", "end": "20:00", "slot": 30, "ahead": 3, "horizon": 14}
WEEKDAYS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]


def book_cfg():
    try:
        cfg = {**BOOK_DEFAULT, **json.loads(get_setting("booking", "") or "{}")}
        # Un horario guardado mal (hora 25:00, día 12) tumbaba /reservar: si no cuadra, vale el de siempre
        assert _HM_OK.fullmatch(cfg["start"]) and _HM_OK.fullmatch(cfg["end"]) and all(d in range(7) for d in cfg["days"])
    except (ValueError, AssertionError, TypeError, KeyError):
        cfg = dict(BOOK_DEFAULT)
    return cfg


_HM_OK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def _hm(s):
    h, m = (s or "0:0").split(":")
    return int(h) * 60 + int(m)


def book_slots(now=None):
    """Huecos libres (UTC, sin zona) según el horario de «Creadores interesados» (hora de España)."""
    cfg, tz = book_cfg(), ZoneInfo(APP_TZ)
    now = (now or datetime.utcnow()).replace(tzinfo=timezone.utc)
    first = now + timedelta(hours=cfg["ahead"])
    taken = {l.meet_at for l in CampaignLead.query.filter(CampaignLead.meet_at >= now.replace(tzinfo=None),
                                                         CampaignLead.status.notin_(LEAD_FREE)).all()}
    out, today = [], now.astimezone(tz).date()
    for d in range(cfg["horizon"] + 1):
        day = today + timedelta(days=d)
        if day.weekday() not in cfg["days"]:
            continue
        m = _hm(cfg["start"])
        while m + cfg["slot"] <= _hm(cfg["end"]):
            at = datetime(day.year, day.month, day.day, m // 60, m % 60, tzinfo=tz).astimezone(timezone.utc)
            if at >= first and at.replace(tzinfo=None) not in taken:
                out.append(at.replace(tzinfo=None))
            m += cfg["slot"]
    return out


# ---------------------------------------------------------------- Tráfico de la landing (12 dic, Mustapha)
# La landing (clipprofit.es) carga /cp.js, que manda aquí lo que pasa en cada visita. Sin cookies y sin guardar la IP.
LANDING_URL = os.environ.get("LANDING_URL", "https://clipprofit.es").rstrip("/")
LANDING_KEEP_DAYS = 400                       # las visitas se borran a los 13 meses (privacidad)
_BOT_UA = re.compile(r"bot|crawl|spider|slurp|headless|lighthouse|preview|facebookexternalhit|python|curl|wget", re.I)
_traffic_hits = {}
TRAFFIC_SOURCES = [                            # (trozo del dominio de procedencia, nombre que se enseña)
    ("google.", "Google"), ("bing.", "Bing"), ("duckduckgo.", "DuckDuckGo"), ("yahoo.", "Yahoo"),
    ("instagram.", "Instagram"), ("tiktok.", "TikTok"), ("facebook.", "Facebook"), ("fb.", "Facebook"),
    ("youtube.", "YouTube"), ("youtu.be", "YouTube"), ("t.co", "X"), ("x.com", "X"), ("twitter.", "X"),
    ("whatsapp.", "WhatsApp"), ("wa.me", "WhatsApp"), ("linkedin.", "LinkedIn"), ("lnkd.in", "LinkedIn"),
    ("telegram.", "Telegram"), ("t.me", "Telegram"), ("linktr.ee", "Linktree"), ("chatgpt.", "ChatGPT")]
SEARCH_SOURCES = {"Google", "Bing", "DuckDuckGo", "Yahoo"}
TRAFFIC_NETWORKS = ["Instagram", "TikTok", "YouTube", "Facebook", "WhatsApp", "X", "LinkedIn", "Telegram", "Correo", "Otra"]


def guess_network(text):
    """Red de un enlace por su nombre («Bio Instagram» → Instagram)."""
    t = (text or "").lower()
    for key, net in (("insta", "Instagram"), ("ig", "Instagram"), ("tiktok", "TikTok"), ("tik tok", "TikTok"),
                     ("youtube", "YouTube"), ("yt", "YouTube"), ("facebook", "Facebook"), ("fb", "Facebook"),
                     ("whatsapp", "WhatsApp"), ("wa", "WhatsApp"), ("twitter", "X"), ("linkedin", "LinkedIn"),
                     ("telegram", "Telegram"), ("correo", "Correo"), ("mail", "Correo"), ("newsletter", "Correo")):
        if re.search(rf"(^|[^a-z]){re.escape(key)}([^a-z]|$)", t) or (len(key) > 3 and key in t):
            return net
    return "Otra"


def source_network(source, link_net=None):
    """Red a la que se suma una visita en «Por red»."""
    if link_net:
        return "Otras webs" if link_net == "Otra" else link_net
    name = (source or "Directo").replace(" (app)", "")
    if name in {x for _, x in TRAFFIC_SOURCES} - SEARCH_SOURCES - {"Linktree", "ChatGPT"}:
        return name
    if name == "Google":
        return "Google"
    if name in SEARCH_SOURCES:
        return "Otros buscadores"
    if name == "Directo":
        return "Directo"
    own = name.lower().split("/")[0].removeprefix("www.") == LANDING_URL.split("//")[-1].lower().removeprefix("www.")
    if own or "." not in name:                       # «clipprofit.es/ig» o «Ig» (utm_source): también son Instagram
        net = guess_network(name.split("/", 1)[1] if own and "/" in name else "" if own else name)
        return net if net != "Otra" else "Directo" if own else "Otras webs"
    return "Otras webs"


def _traffic_allowed(ip, limit=600):
    """Como mucho 600 avisos por hora y dirección (una visita normal manda unos 20)."""
    now = time.time()
    hits = [t for t in _traffic_hits.get(ip, []) if now - t < 3600]
    if len(_traffic_hits) > 5000:
        _traffic_hits.clear()
    _traffic_hits[ip] = hits + [now]
    return len(hits) < limit


def _visitor_hash(ip, ua):
    """Mismo número para la misma persona durante un día; al día siguiente la clave cambia y ya no se puede relacionar."""
    today = _local().strftime("%Y-%m-%d")
    try:
        st = json.loads(get_setting("traffic_salt", "") or "{}")
    except ValueError:
        st = {}
    if st.get("day") != today:
        st = {"day": today, "salt": secrets.token_hex(16)}
        set_setting("traffic_salt", json.dumps(st))
    return hashlib.sha256(f"{st['salt']}|{ip}|{ua}".encode()).hexdigest()[:16]


def traffic_browser(ua):
    ua = ua or ""
    for needle, name in (("Instagram", "Instagram (app)"), ("FBAN", "Facebook (app)"), ("FBAV", "Facebook (app)"),
                         ("musical_ly", "TikTok (app)"), ("Bytedance", "TikTok (app)"), ("WhatsApp", "WhatsApp"),
                         ("Edg/", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung"), ("Firefox", "Firefox"),
                         ("CriOS", "Chrome"), ("Chrome", "Chrome"), ("Safari", "Safari")):
        if needle in ua:
            return name
    return "Otro"


def traffic_device(ua, width):
    ua = ua or ""
    if "iPad" in ua or "Tablet" in ua or (width and 600 <= width < 1024 and "Mobi" not in ua):
        return "Tablet"
    if "Mobi" in ua or "Android" in ua or "iPhone" in ua or (width and width < 600):
        return "Móvil"
    return "PC"


def traffic_source(referrer, url, ua):
    """De dónde viene la visita: enlace propio (?ref=), utm_source, la web de procedencia o «Directo»."""
    from urllib.parse import urlparse, parse_qs
    q = parse_qs(urlparse(url or "").query)
    ref = (q.get("ref") or [""])[0].strip().lower()[:40]
    if ref:
        link = LandingLink.query.filter_by(slug=ref).first()
        if link:
            return link.name[:60], link.id
    utm = (q.get("utm_source") or [""])[0].strip()[:60]
    host = (urlparse(referrer or "").hostname or "").lower()
    if host and not host.endswith("clipprofit.es"):
        for needle, name in TRAFFIC_SOURCES:
            if needle in host:
                return name, None
        return host.removeprefix("www.")[:60], None
    if utm:
        return utm.capitalize(), None
    browser = traffic_browser(ua)
    if browser.endswith("(app)"):
        return browser.split(" ")[0], None          # el navegador de Instagram o TikTok no dice de dónde viene
    return "Directo", None


@app.route("/cp.js")
def traffic_script():
    """El trocito que la landing carga (<script src="https://app.clipprofit.es/cp.js" defer>)."""
    resp = send_from_directory(app.static_folder, "cp-stats.js", mimetype="application/javascript", max_age=300)
    resp.headers["Access-Control-Allow-Origin"] = "*"
    return resp


@app.route("/api/landing", methods=["POST", "OPTIONS"])
def traffic_event():
    """Avisos de la landing: start (entra), ping (tiempo y hasta dónde bajó), clic, seccion, cal (abre el calendario),
    reserva (termina de reservar). Solo desde LANDING_ORIGINS."""
    origin = (request.headers.get("Origin") or "").rstrip("/")
    allowed = origin in LANDING_ORIGINS

    def answer(code=204):
        resp = Response(status=code)
        if allowed:
            resp.headers["Access-Control-Allow-Origin"] = origin
            resp.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
            resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
            resp.headers["Vary"] = "Origin"
        return resp

    if request.method == "OPTIONS":
        return answer()
    if not allowed:
        return answer(403)
    ua = request.headers.get("User-Agent", "")[:400]
    ip = (request.remote_addr or "")[:64]             # 21 dic (auditoría): la de ProxyFix; la cabecera la escribe quien llama
    if _BOT_UA.search(ua) or not _traffic_allowed(ip):
        return answer()
    data = request.get_json(force=True, silent=True) or {}
    if not isinstance(data, dict):
        data = {}
    kind, token = str(data.get("t") or ""), str(data.get("v") or "")[:32]
    if not re.fullmatch(r"[A-Za-z0-9]{8,32}", token):
        return answer(400)
    now = datetime.utcnow()
    visit = LandingVisit.query.filter_by(token=token).first()
    try:
        if kind == "start":
            if visit:
                return answer()
            prev = str(data.get("p") or "")[:32]
            pv = LandingVisit.query.filter_by(token=prev).first() if re.fullmatch(r"[A-Za-z0-9]{8,32}", prev) else None
            if pv and now - pv.started_at < timedelta(hours=12):    # otra página de la misma visita: sigue siendo ella
                pv.token, pv.last_at = token, now
                db.session.commit()
                return answer()
            source, link_id = traffic_source(str(data.get("r") or "")[:500], str(data.get("u") or "")[:500], ua)
            try:
                width = int(data.get("w") or 0)
            except (TypeError, ValueError):
                width = 0
            tz = clean_tz(str(data.get("tz") or ""))
            from urllib.parse import urlparse
            db.session.add(LandingVisit(
                token=token, visitor=_visitor_hash(ip, ua), started_at=now, last_at=now, source=source, link_id=link_id,
                auto_code=social_auto.code_in(str(data.get("u") or "")[:500]),
                device=traffic_device(ua, width), country=(tz_place(tz) or "Desconocido")[:40], browser=traffic_browser(ua),
                page=(urlparse(str(data.get("u") or "")).path or "/")[:120]))
            db.session.commit()
            return answer()
        if not visit or now - visit.started_at > timedelta(hours=12):
            return answer()
        visit.last_at = now
        if kind == "ping":
            try:
                visit.seconds = max(visit.seconds or 0, min(int(data.get("s") or 0), 4 * 3600))
                visit.scroll = max(visit.scroll or 0, min(int(data.get("d") or 0), 100))
            except (TypeError, ValueError):
                pass
        elif kind in ("clic", "seccion") and LandingEvent.query.filter_by(visit_id=visit.id).count() < 300:
            key = " ".join(str(data.get("k") or "").split())[:80]
            if key and not (kind == "seccion" and LandingEvent.query.filter_by(visit_id=visit.id, kind="seccion", key=key).first()):
                db.session.add(LandingEvent(visit_id=visit.id, kind=kind, key=key, at=now))
                if kind == "clic":
                    visit.clicks = (visit.clicks or 0) + 1
                    plan = " ".join(str(data.get("p") or "").split())[:80]
                    if plan:
                        db.session.add(LandingEvent(visit_id=visit.id, kind="plan", key=plan, at=now))
        elif kind == "cal":
            visit.booking_opened = True
        elif kind == "reserva":
            visit.booking_opened = visit.booked = True
        db.session.commit()
    except Exception:  # noqa: BLE001
        db.session.rollback()
        log.exception("No se pudo guardar un aviso de la landing")
    return answer()


def note_calendar_open():
    """Cada vez que la landing abre el calendario de /reservar se apunta (Tráfico de la landing → «Abrieron el
    calendario»), aunque esa página de la landing no tenga el contador (cp.js). Se sabe por la página de procedencia."""
    from urllib.parse import urlparse
    ref = urlparse(request.headers.get("Referer") or "")
    if f"{ref.scheme}://{ref.netloc}" not in LANDING_ORIGINS or _BOT_UA.search(request.headers.get("User-Agent", "")):
        return
    try:
        db.session.add(LandingEvent(kind="calendario", key=(ref.path or "/")[:80]))
        db.session.commit()
    except Exception:  # noqa: BLE001
        db.session.rollback()


# Enlaces cortos (18 dic, Felipe: «clipprofit.es/ig», «clipprofit.es/yt», «clipprofit.es/1»): en la landing
# (Hostinger) un .htaccess manda clipprofit.es/<final> a /l/<final> si no es un archivo o una página que ya existe.
# Estos finales no se dejan usar porque son (o pueden ser) páginas de la landing.
SHORT_LINK_RESERVED = {
    "agendar", "index", "inicio", "gracias", "reservar", "privacidad", "terminos", "cookies", "aviso-legal", "legal",
    "eliminar-datos", "contacto", "precios", "planes", "blog", "admin", "api", "l", "cp", "app", "www", "assets", "css",
    "js", "img", "images", "imagenes", "fonts", "static", "favicon", "robots", "sitemap", "wp-admin", "wp-login",
    "cgi-bin", "public-html", "well-known", "404", "casos-de-estudio", "equipo-distribucion", "plan-personalizado",
    "vsl", "vsl-preview-casos", "og", "apple-touch-icon", "campana-masiva",
}


def go_link(acc):
    """El enlace neutro de una cuenta (lo crea la primera vez). Con GO_DOMAIN puesto, https://<dominio>/<código>; hasta
    entonces, el de esta web: /go/<código>."""
    if not acc.go_code:
        for _ in range(20):
            code = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
            if not CampaignAccount.query.filter_by(go_code=code).first():
                acc.go_code = code
                break
        db.session.commit()
    return f"https://{GO_DOMAIN}/{acc.go_code}" if GO_DOMAIN else (BASE_URL or request.host_url.rstrip("/")) + f"/go/{acc.go_code}"


def go_target(camp, acc):
    """A dónde lleva el enlace: la web del cliente (o la landing si no tiene), con de qué red y cuenta viene."""
    base = (camp.go_url if camp and camp.go_url else get_setting("go_default", "") or LANDING_URL) or LANDING_URL
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}utm_source={acc.platform}&utm_medium=bio&utm_content={quote(acc.handle)}"


@app.route("/go/<code>")
def go_redirect(code):
    acc = CampaignAccount.query.filter_by(go_code=(code or "").lower()[:40]).first() if code else None
    if not acc:
        return redirect(LANDING_URL)
    ua = request.headers.get("User-Agent", "")
    if not _BOT_UA.search(ua) and not re.search(r"whatsapp|telegram|discord|slack|twitter|skype", ua, re.I):
        ip = (request.remote_addr or "")[:64]         # la que pone Railway (ProxyFix), no la que diga quien llama
        if _traffic_allowed("go:" + ip, 60):              # 21 dic (auditoría): un bucle ya no infla los clics ni llena la tabla
            day = datetime.utcnow().date().isoformat()
            vis = hashlib.sha256(f"{app.secret_key}|{day}|{ip}|{ua[:300]}".encode()).hexdigest()[:16]
            db.session.add(AccountClick(account_id=acc.id, campaign_id=acc.campaign_id, visitor=vis))
            db.session.commit()
    return redirect(go_target(acc.campaign, acc))


def go_stats(camp, start, end):
    """Clics del enlace de cada cuenta de un cliente entre dos días (hora de España): clics y personas."""
    tz = ZoneInfo(APP_TZ)
    a = datetime.combine(start, datetime.min.time()).replace(tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
    b = datetime.combine(end + timedelta(days=1), datetime.min.time()).replace(tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
    rows = (db.session.query(AccountClick.account_id, db.func.count(AccountClick.id), db.func.count(db.distinct(AccountClick.visitor)))
            .filter(AccountClick.campaign_id == camp.id, AccountClick.at >= a, AccountClick.at < b)
            .group_by(AccountClick.account_id).all())
    return {aid: {"clicks": n, "people": u} for aid, n, u in rows}


@app.route("/l/<slug>")
def traffic_link(slug):
    """Enlace con contador: suma un clic y lleva a la landing con ?ref=<slug> (así la visita sabe de qué enlace viene)."""
    link = LandingLink.query.filter_by(slug=slug.lower()[:40]).first()
    if not link:
        return redirect(LANDING_URL)
    if not _BOT_UA.search(request.headers.get("User-Agent", "")) and _traffic_allowed("l:" + (request.remote_addr or ""), 60):
        db.session.add(LandingEvent(kind="enlace", key=link.slug))
        db.session.commit()
    return redirect(f"{LANDING_URL}/?ref={link.slug}")


def _pct(a, b):
    return round(100.0 * a / b, 1) if b else 0.0


def landing_stats(start, end, now=None):
    """Todo lo de «Tráfico de la landing» entre dos días (hora de España, ambos incluidos)."""
    from collections import Counter, defaultdict
    now = now or datetime.utcnow()
    tz = ZoneInfo(APP_TZ)
    local = lambda d: d.replace(tzinfo=timezone.utc).astimezone(tz)
    a = datetime.combine(start, datetime.min.time()).replace(tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
    b = datetime.combine(end + timedelta(days=1), datetime.min.time()).replace(tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
    cols = (LandingVisit.id, LandingVisit.visitor, LandingVisit.started_at, LandingVisit.seconds, LandingVisit.scroll,
            LandingVisit.source, LandingVisit.link_id, LandingVisit.device, LandingVisit.country, LandingVisit.browser,
            LandingVisit.clicks, LandingVisit.booking_opened, LandingVisit.booked)
    rows = (db.session.query(*cols).filter(LandingVisit.started_at >= a, LandingVisit.started_at < b).all())
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    idx = {d: i for i, d in enumerate(days)}
    vis_day, visits_day, book_day = [set() for _ in days], [0] * len(days), [0] * len(days)
    deep_day = [0] * len(days)
    heat = [[0] * 24 for _ in range(7)]
    by_source = defaultdict(lambda: {"visits": 0, "secs": 0, "clicked": 0, "booked": 0})
    by_link = defaultdict(lambda: {"visits": 0, "secs": 0, "clicked": 0, "booked": 0})
    by_net = defaultdict(lambda: {"visits": 0, "secs": 0, "clicked": 0, "booked": 0, "link": 0})
    net_from = defaultdict(Counter)
    link_net = {i: n for i, n in db.session.query(LandingLink.id, LandingLink.network)}
    dev, ctry, brw = Counter(), Counter(), Counter()
    secs_total = nothing = deep = clicked = opened = booked_v = 0
    scroll_b = {25: 0, 50: 0, 75: 0, 100: 0}
    for r in rows:
        t = local(r.started_at)
        i = idx.get(t.date())
        if i is None:
            continue
        vis_day[i].add(r.visitor)
        visits_day[i] += 1
        heat[t.weekday()][t.hour] += 1
        secs_total += r.seconds or 0
        sc = r.scroll or 0
        for k in scroll_b:
            if sc >= (95 if k == 100 else k):
                scroll_b[k] += 1
        if not r.clicks and sc < 25 and (r.seconds or 0) < 10:
            nothing += 1
        deep += sc >= 50
        deep_day[i] += sc >= 50
        clicked += bool(r.clicks)
        opened += bool(r.booking_opened or r.booked)
        booked_v += bool(r.booked)
        net = source_network(r.source, (link_net.get(r.link_id) or "Otra") if r.link_id else None)
        by_net[net]["link"] += bool(r.link_id)
        net_from[net][r.source or "Directo"] += 1
        for bucket in [by_source[r.source or "Directo"], by_net[net]] + ([by_link[r.link_id]] if r.link_id else []):
            bucket["visits"] += 1
            bucket["secs"] += r.seconds or 0
            bucket["clicked"] += bool(r.clicks)
            bucket["booked"] += bool(r.booked)
        dev[r.device or "PC"] += 1
        ctry[r.country or "Desconocido"] += 1
        brw[r.browser or "Otro"] += 1
    n = sum(visits_day)
    visitors = sum(len(x) for x in vis_day)
    leads = (CampaignLead.query.with_entities(CampaignLead.created_at, CampaignLead.button, CampaignLead.plan)
             .filter(CampaignLead.meet_at.isnot(None), CampaignLead.created_at >= a, CampaignLead.created_at < b).all())
    for lc, _, _ in leads:
        i = idx.get(local(lc).date())
        if i is not None:
            book_day[i] += 1
    bookings = sum(book_day)
    ev = (db.session.query(LandingEvent.kind, LandingEvent.key, db.func.count(LandingEvent.id))
          .filter(LandingEvent.at >= a, LandingEvent.at < b).group_by(LandingEvent.kind, LandingEvent.key).all())
    evc = defaultdict(Counter)
    for kind, key, c in ev:
        evc[kind][key] += c
    lead_btn = Counter(l.button for l in leads if l.button)
    lead_plan = Counter(l.plan for l in leads if l.plan)
    buttons = [{"name": k, "clicks": evc["clic"][k], "bookings": lead_btn.get(k, 0), "conv": _pct(lead_btn.get(k, 0), evc["clic"][k])}
               for k in set(evc["clic"]) | set(lead_btn)]
    buttons.sort(key=lambda x: (-x["clicks"], -x["bookings"]))
    plans = [{"name": k, "clicks": evc["plan"][k], "bookings": lead_plan.get(k, 0)} for k in set(evc["plan"]) | set(lead_plan)]
    plans.sort(key=lambda x: (-x["clicks"], -x["bookings"]))
    links = []
    for link in LandingLink.query.order_by(LandingLink.created_at).all():
        d = by_link.get(link.id, {"visits": 0, "secs": 0, "clicked": 0, "booked": 0})
        links.append({"id": link.id, "name": link.name, "slug": link.slug, "network": link.network or "Otra",
                      "section": link.section or "", "clicks": evc["enlace"][link.slug],
                      "visits": d["visits"], "avg": round(d["secs"] / d["visits"]) if d["visits"] else 0,
                      "clicked": d["clicked"], "booked": d["booked"]})
    link_names = {l["name"] for l in links}
    sources = []
    for name, d in by_source.items():
        kind = ("Vuestro enlace" if name in link_names else "Buscador" if name in SEARCH_SOURCES
                else "Directo" if name == "Directo" else "Red social" if name in {x for _, x in TRAFFIC_SOURCES} | {"Instagram", "TikTok"}
                else "Otra web")
        sources.append({"name": name, "kind": kind, "visits": d["visits"], "pct": _pct(d["visits"], n),
                        "avg": round(d["secs"] / d["visits"]) if d["visits"] else 0, "booked": d["booked"]})
    sources.sort(key=lambda x: -x["visits"])
    networks = sorted(({"name": k, "visits": d["visits"], "pct": _pct(d["visits"], n), "from_links": d["link"],
                        "secs": d["secs"], "from": net_from[k].most_common(),
                        "avg": round(d["secs"] / d["visits"]) if d["visits"] else 0, "clicked": d["clicked"],
                        "booked": d["booked"], "conv": _pct(d["booked"], d["visits"])} for k, d in by_net.items()),
                      key=lambda x: (x["name"] == "Directo", -x["visits"]))
    sections = sorted(({"name": k, "visits": c, "pct": _pct(c, n)} for k, c in evc["seccion"].items()), key=lambda x: -x["visits"])
    heat_max = max([max(r) for r in heat] + [0])
    live = LandingVisit.query.filter(LandingVisit.last_at >= now - timedelta(seconds=45)).count()
    cum = lambda xs: [sum(xs[:i + 1]) for i in range(len(xs))]
    daily = {"visitors": [len(x) for x in vis_day], "visits": visits_day, "bookings": book_day, "deep": deep_day}
    top = lambda c: [{"name": k, "n": v, "pct": _pct(v, n)} for k, v in c.most_common(6)]
    return {
        "visitors": visitors, "visits": n, "deep": deep, "avg_secs": round(secs_total / n) if n else 0, "nothing_pct": _pct(nothing, n),
        "bookings": bookings, "conv": _pct(bookings, visitors), "live": live,
        "series": {"labels": [d.isoformat() for d in days], "daily": daily, "cumulative": {k: cum(v) for k, v in daily.items()}},
        "totals": {"visitors": visitors, "visits": n, "bookings": bookings},
        # Reservaron: como poco las reservas de verdad del periodo (alguna puede no venir de una visita contada:
        # enlace directo a /reservar o una página de la landing sin el contador)
        "funnel": [("Entraron en la página", n), ("Bajaron hasta la mitad", deep), ("Pulsaron un botón", clicked),
                   ("Abrieron el calendario", max(opened, booked_v, bookings, sum(evc["calendario"].values()))),
                   ("Reservaron", max(booked_v, bookings))],
        "abandoned": max(0, max(opened, sum(evc["calendario"].values())) - max(booked_v, bookings)),
        "scroll": [(k, scroll_b[k], _pct(scroll_b[k], n)) for k in (25, 50, 75, 100)],
        "links": links, "sources": sources, "networks": networks, "buttons": buttons, "plans": plans, "sections": sections,
        "devices": top(dev), "countries": top(ctry), "browsers": top(brw),
        "heat": heat, "heat_max": heat_max, "link_clicks": sum(l["clicks"] for l in links),
    }


_BTN_KINDS = [                                 # qué es cada botón de la landing, por su texto (el primero que encaje)
    ("cookies", re.compile(r"^(aceptar|rechazar)( todas?| todo| cookies)?$|cookie|^configurar$", re.I)),
    ("flechas", re.compile(r"^(siguiente|anterior|atrás|volver)$|^[←→‹›]", re.I)),
    ("video", re.compile(r"reproducir|pausar|silenci|sonido|pantalla completa", re.I)),
    ("reservar", re.compile(r"agenda|reserv|llamada|\bplan(es)?\b|equipo de|empezar|contratar|whatsapp", re.I))]


def traffic_view(st):
    """22 dic, Mustapha: las tablas de Tráfico, resumidas. Los buscadores juntos; los botones según para qué sirven (los de
    «agendar llamada» sumados; cookies, flechas y vídeo aparte) y los planes por reservas."""
    nets, bus = [], {"name": "Buscadores", "visits": 0, "secs": 0, "clicked": 0, "booked": 0, "from": []}
    for r in st["networks"]:
        if r["name"] in ("Google", "Otros buscadores"):
            for k in ("visits", "secs", "clicked", "booked", "from"):
                bus[k] = bus[k] + r[k]
        else:
            nets.append(dict(r))
    if bus["visits"]:
        nets.append(bus)
    for r in nets:
        r["pct"], r["conv"] = _pct(r["visits"], st["visits"]), _pct(r["booked"], r["visits"])
        r["avg"] = round(r["secs"] / r["visits"]) if r["visits"] else 0
    nets.sort(key=lambda r: -r["visits"])
    groups = {k: {} for k in ("reservar", "pagina", "video", "flechas", "cookies")}
    for b in st["buttons"]:
        kind = next((k for k, rx in _BTN_KINDS if rx.search(b["name"])), "pagina")
        name = "Agendar llamada" if re.match(r"(agendar?|reservar?)\b.*\bllamada\b", b["name"], re.I) else b["name"]
        d = groups[kind].setdefault(name, {"name": name, "clicks": 0, "bookings": 0})
        d["clicks"] += b["clicks"]
        d["bookings"] += b["bookings"]
    btn = {k: sorted(g.values(), key=lambda x: (-x["clicks"], -x["bookings"])) for k, g in groups.items()}
    yes = sum(b["clicks"] for b in btn["cookies"] if b["name"].lower().startswith("aceptar"))
    no = sum(b["clicks"] for b in btn["cookies"] if b["name"].lower().startswith("rechazar"))
    plans = []
    for p in st["plans"]:
        m = re.match(r"(.+?)\s*\((.+)\)$", p["name"])
        plans.append({"base": m[1] if m else p["name"], "opt": m[2] if m else "", "clicks": p["clicks"], "bookings": p["bookings"]})
    plans.sort(key=lambda p: (-p["bookings"], -p["clicks"]))
    booked = {p["base"] for p in plans if p["bookings"]}
    several = {p["base"] for p in plans if p["opt"]}
    for p in plans:                                  # con un solo plan reservado basta la opción («3 canales»)
        opt = p["opt"] or ("Sin decir cuál" if p["base"] in several else "")
        p["name"] = opt if opt and len({x["base"] for x in plans}) == 1 else ", ".join(x for x in (p["base"], opt[:1].lower() + opt[1:]) if x)
    return {"nets": nets, "btn": btn, "video": sum(b["clicks"] for b in btn["video"]), "arrows": sum(b["clicks"] for b in btn["flechas"]),
            "cookies_ok": _pct(yes, yes + no) if yes + no else None, "plans": plans, "plan_total": sum(p["bookings"] for p in plans),
            "plan_only": next(iter(booked)) if len(booked) == 1 else ""}


def landing_before(start, end):
    """Visitantes, los que bajan hasta la mitad y reservas de cada día del periodo anterior (la línea de puntos de
    Tráfico). None si en ese periodo aún no se contaban las visitas."""
    n = (end - start).days + 1
    ini = start - timedelta(days=n)
    tz = ZoneInfo(APP_TZ)
    utc = lambda d: datetime.combine(d, datetime.min.time()).replace(tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)  # noqa: E731
    day = lambda t: (_local(t).date() - ini).days  # noqa: E731
    first = db.session.query(db.func.min(LandingVisit.started_at)).scalar()
    if not first or first >= utc(ini + timedelta(days=1)):
        return None                                  # a medias: la línea saldría a cero y parecería que antes no entraba nadie
    vis, deep, book = [set() for _ in range(n)], [0] * n, [0] * n
    for v, at, sc in db.session.query(LandingVisit.visitor, LandingVisit.started_at, LandingVisit.scroll).filter(
            LandingVisit.started_at >= utc(ini), LandingVisit.started_at < utc(start)):
        i = day(at)
        if 0 <= i < n:
            vis[i].add(v)
            deep[i] += (sc or 0) >= 50
    for (at,) in db.session.query(CampaignLead.created_at).filter(
            CampaignLead.meet_at.isnot(None), CampaignLead.created_at >= utc(ini), CampaignLead.created_at < utc(start)):
        i = day(at)
        if 0 <= i < n:
            book[i] += 1
    return {"visitors": [len(x) for x in vis], "deep": deep, "bookings": book}


def fmt_secs(s):
    s = int(s or 0)
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


app.jinja_env.filters["secs"] = fmt_secs


def link_section_names():
    """Secciones de los enlaces, en el orden en que se crearon (22 dic, Mustapha). Se guardan aparte para que exista una vacía."""
    try:
        return [str(x) for x in json.loads(get_setting("link_sections", "[]") or "[]")]
    except (ValueError, TypeError):
        return []


def link_sections(links):
    """Enlaces repartidos en sus secciones, con lo que suma cada una; al final, los que no tienen."""
    names = link_section_names()
    out = [{"name": k, "links": [l for l in links if l["section"] == k]} for k in names]
    rest = [l for l in links if l["section"] not in names]
    if rest or not names:
        out.append({"name": "", "links": rest})
    for s in out:
        s.update({k: sum(l[k] for l in s["links"]) for k in ("clicks", "visits", "booked")})
    return out


def link_section_action(act, form):
    """Crear, renombrar o quitar una sección y mover un enlace. Quitar una sección nunca borra sus enlaces."""
    names, old = link_section_names(), form.get("section", "")
    if act == "mover":
        link = db.session.get(LandingLink, form.get("link_id", type=int) or 0) or abort(404)
        link.section = old if old in names else ""
        db.session.commit()
        return flash(f"«{link.name}» está ahora en «{link.section}»." if link.section else f"«{link.name}» ya no está en ninguna sección.", "ok")
    if act != "seccion" and old not in names:
        abort(404)
    if act == "seccion_borrar":
        names.remove(old)
        LandingLink.query.filter_by(section=old).update({"section": ""}, synchronize_session=False)
        msg = f"Sección «{old}» quitada. Sus enlaces siguen funcionando."
    else:
        new = " ".join(form.get("name", "").split())[:40]
        if not new:
            return flash("Ponle un nombre a la sección.", "error")
        if new.lower() in [x.lower() for x in names if act == "seccion" or x != old]:
            return flash(f"Ya hay una sección «{new}».", "error")
        if act == "seccion":
            if len(names) >= 30:
                return flash("Como mucho 30 secciones.", "error")
            names.append(new)
            msg = f"Sección «{new}» creada."
        else:
            names[names.index(old)] = new
            LandingLink.query.filter_by(section=old).update({"section": new}, synchronize_session=False)
            msg = f"La sección se llama ahora «{new}»."
    set_setting("link_sections", json.dumps(names, ensure_ascii=False))
    db.session.commit()
    flash(msg, "ok")


@app.route("/admin/trafico", methods=["GET", "POST"])
@admin_required
def admin_traffic():
    if request.method == "POST":
        if request.form.get("accion") == "borrar":
            link = db.session.get(LandingLink, request.form.get("link_id", type=int) or 0) or abort(404)
            audit("enlace_borrado", link.name)
            AdCampaign.query.filter_by(link_id=link.id).update({"link_id": None}, synchronize_session=False)
            db.session.delete(link)
            db.session.commit()
            flash("Enlace borrado. Sus visitas siguen contando con su nombre.", "ok")
            return redirect(url_for("admin_traffic"))
        if request.form.get("accion") in ("mover", "seccion", "seccion_nombre", "seccion_borrar"):
            link_section_action(request.form["accion"], request.form)
            return redirect(url_for("admin_traffic", _anchor="enlaces"))
        name = " ".join(request.form.get("name", "").split())[:60]
        slug = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", request.form.get("slug") or name)
                      .encode("ascii", "ignore").decode().lower()).strip("-")[:40]
        if not name or not slug:
            flash("Ponle un nombre al enlace.", "error")
        elif slug in SHORT_LINK_RESERVED:
            flash(f"«{slug}» ya lo usa una página de la landing. Elige otro final.", "error")
        elif LandingLink.query.filter_by(slug=slug).first():
            flash("Ya hay un enlace con esa dirección. Elige otra.", "error")
        else:
            net, sect = request.form.get("network", ""), request.form.get("section", "")
            db.session.add(LandingLink(name=name, slug=slug, section=sect if sect in link_section_names() else "", network=net if net in TRAFFIC_NETWORKS else guess_network(name)))
            audit("enlace_creado", f"{name} → {LANDING_URL}/{slug}")
            db.session.commit()
            flash(f"Enlace creado: {LANDING_URL.split('//')[-1]}/{slug}. Cópialo y úsalo en vez de clipprofit.es.", "ok")
        return redirect(url_for("admin_traffic"))
    today = _local().date()
    first = (db.session.query(db.func.min(LandingVisit.started_at)).scalar() or datetime.utcnow()).date()
    raw = request.args.get("dias", "30")
    first = max(min(first, today - timedelta(days=29)), today - timedelta(days=364))
    try:
        x, y = sorted(datetime.strptime(v, "%Y-%m-%d").date() for v in raw.split("_"))
        start, end = (min(max(d, first), today) for d in (x, y))
        dias = f"{start}_{end}"
    except ValueError:
        dias = next((d for d in CLIP_RANGES if str(d) == raw), 30)
        start, end = (max(first, today - timedelta(days=dias - 1)) if dias else first), today
    st = landing_stats(start, end)
    prev = landing_before(start, end) if panel_nuevo() and dias != 0 else None
    return render_template("admin/ag_traffic.html" if panel_nuevo() else "admin/traffic.html", st=st, tv=traffic_view(st) if panel_nuevo() else None,
                           secs_=link_sections(st["links"]), sec_names=link_section_names(), prev=prev, dias=dias, ranges=CLIP_RANGES,
                           period={"first": first, "last": today, "start": start, "end": end},
                           link_base=LANDING_URL + "/", weekdays=WEEKDAYS, networks=TRAFFIC_NETWORKS)


BOOK_FRAME_ORIGINS = LANDING_ORIGINS | {o.strip().rstrip("/") for o in os.environ.get(
    "BOOK_FRAME_EXTRA", "https://cool-pavlova-5ecc27.netlify.app").split(",") if o.strip()}   # la de Netlify, solo para pruebas


def _framable(resp):
    """Solo /reservar: la landing (clipprofit.es y la copia de pruebas) puede meterla dentro de la suya.
    Funciona sin sesión (no usa cookies), así que da igual que el navegador las bloquee dentro del iframe."""
    anc = " ".join(sorted(BOOK_FRAME_ORIGINS))
    resp.headers["Content-Security-Policy"] = CSP.replace("frame-ancestors 'none'", f"frame-ancestors 'self' {anc}")
    g._framable = True                              # sin «X-Frame-Options: DENY» (ver security_headers)
    return resp


BOOK_PER_PERSON = 2        # llamadas futuras por correo o teléfono
BOOK_HOUR_MAX = 30         # reservas por hora entre todos (lo normal son unas pocas al día)


@app.route("/reservar", methods=["GET", "POST"])
def book_call():
    form, error, done = {}, None, None
    if request.method == "POST":
        form = {k: " ".join((request.form.get(k) or "").split()) for k in ("name", "phone", "email", "brand", "budget", "link", "at",
                                                                          "plan", "boton")}
        form["message"] = (request.form.get("message") or "").strip()[:3000]
        # Lo que el creador ya rellenó en la landing y no tiene casilla propia (llega como x_<pregunta>)
        form["extra"] = [(k[2:].replace("_", " ")[:60], " ".join(v.split())[:500]) for k, v in request.form.items()
                         if k.startswith("x_") and v.strip()][:20]
        if request.form.get("website"):                       # campo trampa: solo lo rellenan los bots
            return _framable(Response(render_template("book.html", slots=[], form={}, done=datetime.utcnow(), error=None, book_minutes=30)))
        ip = (request.remote_addr or "")[:64]
        recent = CampaignLead.query.filter(CampaignLead.ip == ip,
                                           CampaignLead.created_at >= datetime.utcnow() - timedelta(hours=1)).count()
        digits = re.sub(r"\D", "", form["phone"])
        try:
            at = datetime.strptime(form["at"], "%Y-%m-%dT%H:%M")
        except ValueError:
            at = None
        if not at or at not in book_slots():
            error = "Esa hora ya no está libre. Elige otra."
        elif len(form["name"]) < 2:
            error = "Escribe tu nombre."
        elif not 8 <= len(digits) <= 15:
            error = "Escribe tu WhatsApp con el prefijo del país (por ejemplo, +34 600 000 000)."
        elif "@" not in form["email"] or "." not in form["email"].split("@")[-1]:
            error = "Escribe un correo válido."
        elif recent >= 5:
            error = "Has hecho varias reservas seguidas. Inténtalo más tarde."
        # 21 dic (auditoría): que nadie llene el calendario con reservas falsas desde varias direcciones
        elif (CampaignLead.query.filter(CampaignLead.meet_at >= datetime.utcnow(), CampaignLead.status.notin_(LEAD_FREE),
                                         db.or_(CampaignLead.email == form["email"][:255].lower(),
                                                CampaignLead.phone.like(f"%{digits[-9:]}"))).count() >= BOOK_PER_PERSON):
            error = "Ya tienes una llamada reservada. Si necesitas cambiarla, escríbenos."
        elif CampaignLead.query.filter(CampaignLead.created_at >= datetime.utcnow() - timedelta(hours=1)).count() >= BOOK_HOUR_MAX:
            error = "Ahora mismo no podemos apuntar más reservas. Inténtalo en un rato."
        if not error:
            phone = ("+" if form["phone"].startswith("+") or len(digits) > 9 else "") + digits
            link = form["link"] or (form["brand"] if "." in form["brand"] else "")
            message = "\n".join(filter(None, [form["message"]] + [f"{k}: {v}" for k, v in form["extra"]]))
            db.session.add(CampaignLead(tz=clean_tz(request.form.get("tz")), name=form["name"][:120], email=form["email"][:255].lower(),
                                        brand=(form["brand"] or form["name"])[:200], category="streamer",
                                        budget=form["budget"][:40], link=link[:500], message=message[:3000],
                                        phone=phone[:30], meet_at=at, ip=ip, plan=form["plan"][:80], button=form["boton"][:80]))
            token = (request.form.get("visita") or "")[:32]
            if re.fullmatch(r"[A-Za-z0-9]{8,32}", token):     # la visita de la landing que acabó en reserva
                LandingVisit.query.filter_by(token=token).update({"booked": True, "booking_opened": True},
                                                                synchronize_session=False)
                v_ = LandingVisit.query.filter_by(token=token).first()
                lead_ = CampaignLead.query.filter_by(meet_at=at).order_by(CampaignLead.id.desc()).first() if v_ else None
                if lead_:
                    lead_.visit_id = v_.id                   # así se sabe qué anuncio trajo cada cliente
                    social_auto.booked(v_.auto_code, lead_.id)      # y de qué reel vino, si fue por un mensaje automático
            db.session.commit()
            log.info("Llamada reservada: %s", form["name"][:60])
            try:
                notify_team_booking(CampaignLead.query.filter_by(meet_at=at).order_by(CampaignLead.id.desc()).first())
            except Exception:  # noqa: BLE001
                log.exception("No se pudo avisar por correo de la reserva")
            done = at
    if request.method == "GET":
        note_calendar_open()
    if request.method == "GET":                               # la landing puede decir el plan y el botón en la dirección
        form = {"plan": " ".join((request.args.get("plan") or "").split())[:80],
                "boton": " ".join((request.args.get("boton") or "").split())[:80]}
    slots = [] if done else [x.strftime("%Y-%m-%dT%H:%M") for x in book_slots()]
    return _framable(Response(render_template("book.html", slots=slots, form=form, done=done, error=error,
                                              origins=" ".join(sorted(BOOK_FRAME_ORIGINS)),
                                              book_minutes=book_cfg()["slot"]),
                              status=400 if error else 200))


@app.route("/lanzar-campana", methods=["GET", "POST"])
def launch():
    form = {}
    if request.method == "POST":
        form = {k: (request.form.get(k) or "").strip() for k in ("name", "email", "brand", "category", "budget", "link", "message")}
        if request.form.get("website"):                       # campo trampa: solo lo rellenan los bots
            return redirect(url_for("launch_thanks"))
        ip = (request.remote_addr or "")[:64]          # ProxyFix ya la toma del proxy de Railway
        if form["budget"] not in BUDGETS:
            form["budget"] = ""
        error = save_lead(form, ip)
        if error:
            flash(error, "error")
        else:
            notify_phone(f"🎬 Nueva campaña: {form['brand']}", f"{form['name']} · {form['email']} · {form['budget'] or 'sin presupuesto'}",
                         url_for("admin_leads"), tags="moneybag")
            return redirect(url_for("launch_thanks"))
    return render_template("launch.html", form=form, budgets=BUDGETS)


@app.route("/lanzar-campana/gracias")
def launch_thanks():
    return render_template("launch_thanks.html")


_LEAD_LABELS = (("nombre de tu empresa", "Empresa"), ("tamaño", "Tamaño"), ("rol", "Rol"), ("sector", "Sector"),
                ("inviertes en marketing", "Marketing al mes"))


def lead_facts(lead):
    """Lo que respondió al reservar (en «message», una línea «pregunta: respuesta» por casilla), como ficha: [(etiqueta,
    respuesta, pregunta entera)] y aparte el texto libre. Lo que la ficha ya enseña (empresa, presupuesto…) no se repite."""
    flat = lambda v: re.sub(r"\s+", "", v or "").lower()  # noqa: E731
    shown = {flat(v) for v in (lead.brand or lead.name, lead.budget, lead.phone, lead.email, lead.link, lead.plan) if v}
    facts, text_ = [], []
    for line in (lead.message or "").splitlines():
        q, sep, a = line.partition(": ")
        q, a = q.strip(" ¿?"), a.strip()
        if not sep or not a or not q or len(q) > 60 or "//" in q:
            text_.append(line)
        elif flat(a) not in shown:
            words = q.lower()
            facts.append((next((t for k, t in _LEAD_LABELS if re.search(rf"\b{k}\b", words)), q[:1].upper() + q[1:]), a, q))
    return facts, "\n".join(text_).strip()


def lead_groups(leads, now=None):
    """Reservas del panel nuevo por la fecha de su llamada: las que vienen, las que ya pasaron y siguen como «Nueva»
    (nadie ha apuntado qué pasó), las que no tienen hora y las anteriores. Solo los grupos con alguna."""
    now = now or datetime.utcnow()
    dur = timedelta(minutes=book_cfg()["slot"])
    out = {"Próximas": [], "Falta apuntar qué pasó": [], "Sin hora de llamada": [], "Anteriores": []}
    for l in leads:
        if not l.meet_at:
            out["Sin hora de llamada"].append(l)
        elif l.meet_at + dur >= now:
            out["Próximas"].append(l)
        else:
            out["Falta apuntar qué pasó" if l.status == "nueva" else "Anteriores"].append(l)
    out["Próximas"].sort(key=lambda l: l.meet_at)
    for k in ("Falta apuntar qué pasó", "Anteriores"):
        out[k].sort(key=lambda l: l.meet_at, reverse=True)
    return [(k, v) for k, v in out.items() if v]


@app.route("/admin/solicitudes", methods=["GET", "POST"])
@admin_required
def admin_leads():
    if request.method == "POST":
        lead = db.session.get(CampaignLead, request.form.get("lead_id", type=int) or 0) or abort(404)
        status = request.form.get("status", "")
        if status == "borrar":
            audit("solicitud_borrada", f"#{lead.id} {lead.name}")
            db.session.delete(lead)
            db.session.commit()
            flash("Reserva borrada.", "ok")
            return redirect(url_for("admin_leads"))
        if status in LEAD_STATUSES:
            lead_set_status(lead, status)
            audit("solicitud_actualizada", f"#{lead.id} {lead.brand} → {LEAD_STATUSES[status]}")
            db.session.commit()
            ghl_send_now(lead)
        return redirect(url_for("admin_leads", ver=lead.id) if panel_nuevo() else url_for("admin_leads"))
    leads = CampaignLead.query.order_by(CampaignLead.created_at.desc()).all()
    if panel_nuevo():
        groups = lead_groups(leads)
        flat = [l for _, ls in groups for l in ls]
        ver = request.args.get("ver", type=int)
        sel = next((l.id for l in flat if l.id == ver), flat[0].id if flat else None)
        return render_template("admin/ag_leads.html", groups=groups, sel=sel, statuses=LEAD_SHORT, cfg=book_cfg(),
                               weekdays=WEEKDAYS, lead_times=lead_times, lead_facts=lead_facts, today=_local().date(),
                               counts={k: sum(l.status == k for l in leads) for k in LEAD_SHORT})
    leads.sort(key=lambda l: l.status != "nueva")
    from collections import Counter
    by_plan = Counter(l.plan or "Sin plan" for l in leads if l.meet_at).most_common()
    by_button = Counter(l.button or "Sin indicar" for l in leads if l.meet_at).most_common()
    return render_template("admin/leads.html", leads=leads, statuses=LEAD_STATUSES, cfg=book_cfg(), weekdays=WEEKDAYS,
                           by_plan=by_plan, by_button=by_button,
                           madrid=lambda d: d.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(APP_TZ)), lead_times=lead_times)


# ---------------------------------------------------------------- GoHighLevel (25 dic, Felipe): Reservas en los dos sentidos
# Panel → GoHighLevel: cada estado es una etiqueta en la ficha del contacto (con ella saltan sus correos) y, si la reserva
# tiene cita allí, los tres que existen en una cita se ponen también en la cita. «Nueva» y «Contactada» no se mandan.
GHL_OUT = {"asistio": ("clipprofit-asistio", "showed"), "seguimiento": ("clipprofit-en-seguimiento", ""),
           "no_asistio": ("clipprofit-no-asistio", "noshow"), "cancelada": ("clipprofit-cancelada", "cancelled"),
           "convertida": ("clipprofit-cliente", ""), "descartada": ("clipprofit-descartado", "")}
GHL_APPT_IN = {"showed": "asistio", "noshow": "no_asistio", "cancelled": "cancelada", "canceled": "cancelada"}
GHL_WORDS = {"nueva": "nueva", "contactada": "contactada", "contactado": "contactada", "asistio": "asistio",
             "enseguimiento": "seguimiento", "seguimiento": "seguimiento", "noasistio": "no_asistio", "cancelada": "cancelada",
             "cancelado": "cancelada", "cliente": "convertida", "descartado": "descartada", "descartada": "descartada"}
# Lo que GoHighLevel manda siempre y ya tiene su sitio (o no dice nada): el resto sale en la ficha como pregunta y respuesta
GHL_KNOWN = {"contact_id", "contactid", "first_name", "last_name", "full_name", "name", "email", "phone", "tags", "address1", "city",
             "state", "country", "timezone", "date_created", "postal_code", "company_name", "website", "date_of_birth",
             "contact_source", "full_address", "contact_type", "gclid", "estado", "appointment_id", "start_time", "id"}
_ghl_lock = threading.Lock()


def ghl_on():
    return bool(ghl.TOKEN) and not STAGING


def ghl_hook_url():
    """El enlace privado que se pone en GoHighLevel. La primera vez se crea su parte secreta, que se queda guardada."""
    tok = get_setting("ghl_hook", "")
    if not tok:
        tok = secrets.token_urlsafe(32)
        set_setting("ghl_hook", tok)
    return public_url("/conexion/gohighlevel/" + tok)


def ghl_info():
    last = get_setting("ghl_last_in", "")
    return {"url": ghl_hook_url(), "on": ghl_on(), "last": datetime.fromisoformat(last) if last else None}


def lead_set_status(lead, status):
    """Cambia el estado desde el panel y, si toca, lo deja pendiente de enviar (se manda con ghl_send_now tras guardar)."""
    again = lead.status == status and lead.ghl_state == "ok"
    if lead.status != status:
        lead.status, lead.status_at = status, datetime.utcnow()
    if again:
        return
    lead.ghl_state, lead.ghl_note = ("pendiente" if ghl_on() and status in GHL_OUT else ""), ""


def ghl_send_now(lead):
    """Envía en segundo plano; se espera un momento para que la página ya diga si ha llegado."""
    if lead.ghl_state == "pendiente":
        t = threading.Thread(target=ghl_send, args=(lead.id,), daemon=True, name="gohighlevel")
        t.start()
        t.join(5)
        db.session.expire_all()


def ghl_send(lid):
    with _ghl_lock, app.app_context():
        for _ in range(5):                               # si lo cambian mientras se envía, se manda también el último
            lead = db.session.get(CampaignLead, lid)
            if not lead or lead.ghl_state != "pendiente" or lead.status not in GHL_OUT:
                return
            status, contact, appt = lead.status, lead.ghl_contact_id or "", lead.ghl_appt_id or ""
            email, phone, since = lead.email, lead.phone, lead.status_at
            tag, appt_status = GHL_OUT[status]
            if appt and appt_status:
                lead.ghl_appt = appt_status              # antes de enviar: su aviso de vuelta ya no cambia nada
            db.session.commit()                          # sin la base de datos ocupada mientras se espera a su web
            state, note = "ok", ""
            try:
                contact = contact or ghl.find_contact(email, phone)
                if contact:
                    ghl.set_tag(contact, tag, [t for t, _a in GHL_OUT.values() if t != tag])
                    if appt and appt_status:
                        ghl.set_appointment(appt, appt_status)
                else:
                    state = "sin_ficha"
            except ghl.GhlError as e:
                old = not since or datetime.utcnow() - since > timedelta(hours=24)
                state, note = ("pendiente" if e.retry and not old else "error"), str(e)[:200]
                log.warning("GoHighLevel: no se pudo enviar el estado de la reserva #%s: %s", lid, e)
            except Exception as e:  # noqa: BLE001
                state, note = "error", type(e).__name__
                log.exception("GoHighLevel: fallo enviando la reserva #%s", lid)
            db.session.expire_all()
            lead = db.session.get(CampaignLead, lid)
            if not lead:
                return
            lead.ghl_contact_id = contact or lead.ghl_contact_id
            if lead.status == status:
                lead.ghl_state, lead.ghl_note = state, note
                db.session.commit()
                return
            db.session.commit()


def ghl_retry():
    """Los que se quedaron a medias por un fallo de paso (cada 10 min, con la tarea de fondo)."""
    if ghl_on():
        for (lid,) in db.session.query(CampaignLead.id).filter_by(ghl_state="pendiente").limit(50).all():
            ghl_send(lid)


def _ghl_word(v):
    v = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", v)


def _ghl_text(v, n):
    if isinstance(v, (list, tuple)):
        v = ", ".join(str(x) for x in v if isinstance(x, (str, int, float)))
    return " ".join(str(v).split())[:n] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


def _ghl_time(raw, tz):
    """La hora de la cita (viene sin zona, en la del calendario) en UTC; None si no se entiende."""
    try:
        d = datetime.fromisoformat(str(raw or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if not d.tzinfo:
        d = d.replace(tzinfo=ZoneInfo(tz or APP_TZ))
    return d.astimezone(timezone.utc).replace(tzinfo=None, second=0, microsecond=0)


def ghl_receive(d):
    """Un aviso de GoHighLevel: crea la reserva o pone al día la que ya está. Devuelve (reserva, «nueva»/«actualizada»), o
    (None, motivo) si no dice de quién es."""
    extra = d.get("customData") if isinstance(d.get("customData"), dict) else {}
    cal = d.get("calendar") if isinstance(d.get("calendar"), dict) else {}

    def get(*keys, n=200):
        return next((t for src in (extra, d) for k in keys if (t := _ghl_text(src.get(k), n))), "")
    contact, email, phone = get("contact_id", "contactId", n=64), get("email", n=255).lower(), get("phone", n=30)
    name = get("full_name", "name", n=120) or " ".join(filter(None, [get("first_name"), get("last_name")]))[:120]
    if not (contact or email or phone):
        return None, "falta contact_id, email o phone"
    appt = _ghl_text(cal.get("appointmentId"), 64) or get("appointment_id", n=64)
    cal_tz = clean_tz(_ghl_text(cal.get("selectedTimezone"), 64))
    raw = _ghl_text(cal.get("startTime"), 40) or get("start_time", n=40)
    at = _ghl_time(raw, cal_tz)
    if raw and not at:
        log.warning("GoHighLevel: hora de cita que no se entiende: %s", raw)
    appt_st = _ghl_word(cal.get("appoinmentStatus") or cal.get("appointmentStatus") or cal.get("status"))   # así lo escriben ellos
    digits = re.sub(r"\D", "", phone)[-9:]
    who = [c for c in (CampaignLead.ghl_contact_id == contact if contact else None,
                       db.func.lower(CampaignLead.email) == email if email else None,
                       CampaignLead.phone.like(f"%{digits}") if len(digits) == 9 else None) if c is not None]
    lead = CampaignLead.query.filter_by(ghl_appt_id=appt).first() if appt else None
    if not lead:
        mine = CampaignLead.query.filter(db.or_(*who)).order_by(CampaignLead.id.desc()).limit(50).all()
        if appt or at:                                   # una cita: la misma hora, o una reserva suya aún sin hora
            free = [l for l in mine if not l.ghl_appt_id or not appt]
            lead = next((l for l in free if at and l.meet_at == at), None) or next((l for l in free if not l.meet_at), None)
        else:                                            # solo datos de la persona: su última reserva
            lead = mine[0] if mine else None
    new = lead is None
    if new:
        lead = CampaignLead(name=name or email or phone or "Sin nombre", email=email, brand="", category="streamer", status="nueva",
                            button="GoHighLevel")
        db.session.add(lead)
    ours = lead.button == "GoHighLevel"                  # la que se hizo en la landing conserva lo que escribió la persona
    company, site = get("company_name"), get("website", n=500)
    for field, val in (("name", name), ("email", email), ("phone", phone), ("brand", company), ("link", site),
                       ("tz", clean_tz(get("timezone", n=64)) or cal_tz)):
        if val and (ours or not getattr(lead, field)):
            setattr(lead, field, val)
    lead.brand = lead.brand or lead.name
    lead.ghl_contact_id, lead.ghl_appt_id = contact or lead.ghl_contact_id or "", appt or lead.ghl_appt_id or ""
    if ours or not lead.message:
        facts, seen = [("Origen", get("contact_source"))], set()
        for src in (extra, d):
            for k, v in src.items():
                q = " ".join(str(k).replace("_", " ").split())[:60]
                if str(k).lower() not in GHL_KNOWN and q.lower() not in seen:
                    seen.add(q.lower())
                    facts.append((q[:1].upper() + q[1:], _ghl_text(v, 500)))
        lines = [f"{q}: {v}" for q, v in facts if v][:25]
        if lines:
            lead.message = "\n".join(lines)[:3000]
    if at:
        lead.meet_at = at
    # El estado. Lo que se acaba de marcar en el panel manda: su aviso de vuelta llega unos segundos después
    want, word = "", get("estado", n=40)
    if word:
        want = GHL_WORDS.get(_ghl_word(word), "")
        if not want:
            log.warning("GoHighLevel: estado que no se conoce: %s", word)
    elif appt_st and appt_st != lead.ghl_appt:           # solo si ha cambiado allí: un aviso repetido no pisa el del panel
        want = GHL_APPT_IN.get(appt_st, "")
        if appt_st in ("new", "confirmed") and lead.status in ("cancelada", "no_asistio"):
            want = "nueva"                               # ha vuelto a quedar
    if appt_st:
        lead.ghl_appt = appt_st[:20]
    fresh = lead.status_at and datetime.utcnow() - lead.status_at < timedelta(minutes=2)
    if want and want != lead.status and not fresh:
        lead.status, lead.ghl_state, lead.ghl_note = want, "", ""
    return lead, "nueva" if new else "actualizada"


@app.route("/conexion/gohighlevel/<token>", methods=["POST"])
def ghl_hook(token):
    """Enlace privado: GoHighLevel deja aquí las reservas y sus cambios (acción «Webhook» de sus automatizaciones)."""
    mine = get_setting("ghl_hook", "")
    if not mine or not secrets.compare_digest(token.encode(), mine.encode()):
        abort(404)
    if (request.content_length or 0) > 100_000:
        return {"ok": False, "error": "demasiado grande"}, 413
    d = request.get_json(silent=True)
    if d is None:
        d = request.form.to_dict()
    if not isinstance(d, dict):
        return {"ok": False, "error": "formato no válido"}, 400
    if db.engine.dialect.name == "postgresql":           # de uno en uno: dos avisos a la vez no crean dos reservas
        db.session.execute(text("SELECT pg_advisory_xact_lock(251225)"))
    lead, what = ghl_receive(d)
    if not lead:
        db.session.rollback()
        return {"ok": False, "error": what}, 400
    db.session.flush()
    social_auto.booked(social_auto.code_in(json.dumps(d, ensure_ascii=False)), lead.id)      # la reserva trae el código de su enlace
    audit("solicitud_gohighlevel", f"#{lead.id} {lead.brand} {what} · {LEAD_SHORT.get(lead.status, lead.status)}")
    lid, status = lead.id, LEAD_SHORT.get(lead.status, lead.status)
    db.session.commit()
    set_setting("ghl_last_in", datetime.utcnow().isoformat(timespec="seconds"))
    return {"ok": True, "reserva": lid, "resultado": what, "estado": status}


_js_errs = {}


@app.route("/api/error-navegador", methods=["POST"])
def browser_error():
    """Fallos de JavaScript en el navegador de cualquiera (los manda app.js solo). Como mucho 20 por hora y dirección."""
    ip, now = (request.remote_addr or "")[:64], time.time()
    hits = [t for t in _js_errs.get(ip, []) if now - t < 3600]
    if len(hits) >= 20:
        stat_add(blocked=1)
        return "", 204
    _js_errs[ip] = hits + [now]
    if len(_js_errs) > 5000:
        _js_errs.clear()
    d = request.get_json(silent=True) or {}
    if not isinstance(d, dict):
        d = {}
    msg = " ".join(str(d.get("msg") or "").split())[:180]
    if not msg or "ResizeObserver" in msg or "Script error" == msg.strip("."):
        return "", 204
    detail = (f"página={str(d.get('page') or '')[:300]}\narchivo={str(d.get('src') or '')[:300]}:{d.get('line')}:{d.get('col')}\n"
              f"navegador={request.headers.get('User-Agent', '')[:300]}\n\n{str(d.get('stack') or '')[:4000]}")
    page = urlparse(str(d.get("page") or "")).path[:300]
    note_error(msg, detail, kind="navegador", path=page)
    return "", 204


@app.route("/admin/errores")
@admin_required
def admin_errors():
    if not admin_can("admin_errors"):
        abort(403)
    q = (request.args.get("codigo") or "").strip().upper().lstrip("#")
    tipo = request.args.get("tipo", "")
    base = ErrorLog.query
    if q:
        base = base.filter(ErrorLog.code == q)
    elif tipo in ERROR_KINDS:
        base = base.filter(ErrorLog.kind == tipo)
    rows = base.order_by(db.func.coalesce(ErrorLog.last_at, ErrorLog.created_at).desc()).limit(200).all()
    day = datetime.utcnow() - timedelta(hours=24)
    counts = dict(db.session.query(ErrorLog.kind, db.func.count()).filter(
        db.func.coalesce(ErrorLog.last_at, ErrorLog.created_at) >= day).group_by(ErrorLog.kind).all())
    users = {u.id: u for u in User.query.filter(User.id.in_({r.user_id for r in rows if r.user_id} or {0})).all()}
    return render_template("admin/errors.html", rows=rows, q=q, users=users, tipo=tipo, kinds=ERROR_KINDS, counts=counts)


@app.route("/admin/solicitudes/<int:lid>/whatsapp")
@admin_required
def admin_lead_whatsapp(lid):
    """Abre WhatsApp con el creador y la marca como contactada (así deja de contar en el menú)."""
    lead = db.session.get(CampaignLead, lid) or abort(404)
    if lead.status == "nueva":
        lead.status = "contactada"
        db.session.commit()
    when = lead_times(lead)
    if when:                                         # con la hora en SU zona (25 nov, Mustapha)
        d = when["theirs"] or when["spain"]
        text = (f"Hola {lead.name}, soy de {APP_NAME}. Te paso el enlace de nuestra llamada del {WEEKDAYS_ES[d.weekday()]} "
                f"{d.day}/{d.month} a las {d.strftime('%H:%M')}{' (tu hora)' if when['theirs'] else ' (hora de España)'}: ")
    else:
        text = f"Hola {lead.name}, soy de {APP_NAME}. Te paso el enlace de nuestra llamada: "
    digits = re.sub(r"\D", "", lead.phone or "")
    return redirect(f"https://wa.me/{digits}?text={quote(text)}")


# País de la zona horaria del navegador (25 nov, Mustapha: «¿la web detecta de qué país es?»). La zona sale del
# dispositivo del creador, no de su IP: es la que tiene configurada su móvil u ordenador.
TZ_COUNTRY = {
    "Europe/Madrid": "España", "Atlantic/Canary": "España (Canarias)", "Africa/Ceuta": "España",
    "America/Mexico_City": "México", "America/Monterrey": "México", "America/Merida": "México", "America/Cancun": "México",
    "America/Tijuana": "México", "America/Chihuahua": "México", "America/Hermosillo": "México", "America/Mazatlan": "México",
    "America/Matamoros": "México", "America/Bahia_Banderas": "México", "America/Ciudad_Juarez": "México",
    "America/Bogota": "Colombia", "America/Lima": "Perú", "America/Santiago": "Chile", "America/Punta_Arenas": "Chile",
    "America/Caracas": "Venezuela", "America/Guayaquil": "Ecuador", "America/La_Paz": "Bolivia", "America/Asuncion": "Paraguay",
    "America/Montevideo": "Uruguay", "America/Guatemala": "Guatemala", "America/El_Salvador": "El Salvador",
    "America/Tegucigalpa": "Honduras", "America/Managua": "Nicaragua", "America/Costa_Rica": "Costa Rica",
    "America/Panama": "Panamá", "America/Havana": "Cuba", "America/Santo_Domingo": "República Dominicana",
    "America/Puerto_Rico": "Puerto Rico", "Europe/Lisbon": "Portugal", "Europe/London": "Reino Unido", "Europe/Paris": "Francia",
    "Europe/Berlin": "Alemania", "Europe/Rome": "Italia", "Europe/Brussels": "Bélgica", "Europe/Amsterdam": "Países Bajos",
    "Europe/Zurich": "Suiza", "Europe/Andorra": "Andorra", "Africa/Casablanca": "Marruecos", "America/Sao_Paulo": "Brasil",
    "America/New_York": "Estados Unidos (Este)", "America/Chicago": "Estados Unidos (Centro)",
    "America/Denver": "Estados Unidos (Montaña)", "America/Phoenix": "Estados Unidos (Arizona)",
    "America/Los_Angeles": "Estados Unidos (Pacífico)", "America/Toronto": "Canadá", "America/Vancouver": "Canadá",
}
WEEKDAYS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def clean_tz(raw):
    """Zona horaria que manda el navegador, solo si existe de verdad (si no, vacía)."""
    raw = (raw or "").strip()[:64]
    if not raw or not re.fullmatch(r"[A-Za-z_]+(?:/[A-Za-z0-9_+-]+){0,2}", raw):
        return ""
    try:
        ZoneInfo(raw)
    except Exception:  # noqa: BLE001
        return ""
    return raw


def tz_place(tz):
    """«México», «Argentina»… o la ciudad de la zona si no está en la lista («Kiev»)."""
    if not tz:
        return ""
    if tz.startswith("America/Argentina/") or tz == "America/Buenos_Aires":
        return "Argentina"
    return TZ_COUNTRY.get(tz) or tz.rsplit("/", 1)[-1].replace("_", " ")


def lead_times(lead):
    """La hora de la llamada en España y, si el creador es de otra zona, en la suya: {spain, theirs, place, same}."""
    if not lead.meet_at:
        return None
    at = lead.meet_at.replace(tzinfo=timezone.utc)
    spain = at.astimezone(ZoneInfo(APP_TZ))
    theirs, place = None, tz_place(lead.tz)
    if lead.tz and lead.tz not in ("Europe/Madrid", "Africa/Ceuta"):
        t = at.astimezone(ZoneInfo(lead.tz))
        if t.utcoffset() != spain.utcoffset():
            theirs = t
    return {"spain": spain, "theirs": theirs, "place": place,
            "same": bool(lead.tz) and theirs is None and lead.tz not in ("Europe/Madrid", "Africa/Ceuta")}


def notify_team_booking(lead):
    """Llamada reservada: un correo a cada admin que ve «Creadores interesados», a su propio correo (29 nov, Mustapha).
    Va por Resend como los demás correos (en segundo plano y dentro del tope del día). Devuelve a cuántos se mandó."""
    if not lead or not mail_ready():
        return 0
    w = lead_times(lead)
    sp = w["spain"]
    when = f"{WEEKDAYS_ES[sp.weekday()]} {sp.day}/{sp.month} a las {sp:%H:%M} (hora de España)"
    if w["theirs"]:
        th = w["theirs"]
        when += f"; para el creador, {th:%H:%M}" + (f" del {th.day}/{th.month}" if th.date() != sp.date() else "") + f", hora de {w['place']}"
    elif w["place"]:
        when += f"; el creador está en {w['place']}"
    who = lead.name + (f" ({lead.brand})" if lead.brand and lead.brand != lead.name else "")
    lines = [f"{who} ha reservado una llamada.", f"Cuándo: {when}.", f"WhatsApp: {lead.phone or '—'}", f"Correo: {lead.email or '—'}"]
    lines += [x for x in (f"Presupuesto: {lead.budget}" if lead.budget else "", f"Enlace: {lead.link}" if lead.link else "",
                          f"Plan: {lead.plan}" if lead.plan else "", f"Botón: {lead.button}" if lead.button else "") if x]
    link = public_url("/admin/solicitudes")
    subject = " ".join(f"Llamada reservada: {who[:60]} · {sp.day}/{sp.month} {sp:%H:%M}".split())
    body = "\n".join(lines + ["", "Envíale el enlace de la llamada por WhatsApp desde el panel: " + link])
    html = mail_html("Nueva llamada reservada", lines, ("Abrir Creadores interesados", link))
    sent = 0
    for u in User.query.filter_by(is_admin=True).order_by(User.id).all():
        if u.email and not is_demo(u) and admin_can("admin_leads", u):
            sent += bool(send_mail(u.email, subject, body, html=html, kind="reserva", user_id=u.id))
    return sent


@app.route("/admin/solicitudes/horario", methods=["POST"])
@admin_required
def admin_book_hours():
    f = request.form
    try:
        start, end = f.get("start", ""), f.get("end", "")
        cfg = {"days": sorted({int(d) for d in f.getlist("days") if d in tuple("0123456")}), "start": start, "end": end,
               "slot": int(f.get("slot", 30)), "ahead": int(f.get("ahead", 3)), "horizon": int(f.get("horizon", 14))}
        assert _HM_OK.fullmatch(start) and _HM_OK.fullmatch(end) and _hm(start) < _hm(end)
        assert cfg["slot"] in (15, 20, 30, 45, 60) and 0 <= cfg["ahead"] <= 72 and 1 <= cfg["horizon"] <= 60 and cfg["days"]
    except (ValueError, AssertionError):
        flash("Revisa el horario: elige al menos un día y una hora de fin posterior a la de inicio.", "error")
        return redirect(url_for("admin_leads"))
    audit("horario_llamadas", json.dumps(cfg))        # antes de guardar: set_setting confirma y el apunte se quedaba fuera
    set_setting("booking", json.dumps(cfg))
    db.session.commit()
    flash("Horario de llamadas guardado.", "ok")
    return redirect(url_for("admin_leads"))


def new_leads():
    if not current_user.is_authenticated or not current_user.is_admin:
        return 0
    return CampaignLead.query.filter_by(status="nueva").count()


# ---------------------------------------------------------------- tarea programada
@app.route("/cron/actualizar")
def cron_refresh():
    if not CRON_SECRET or not secrets.compare_digest(request.args.get("key", "").encode(), CRON_SECRET.encode()):
        abort(403)
    whop_sync(Payout.query.filter_by(status="procesando").all())
    if refresh_pending():                    # la lectura de pago solo una vez al día, aunque el aviso externo llame más
        def run():
            with app.app_context():
                run_daily_refresh()
        threading.Thread(target=run, daemon=True).start()
        return "ok"
    return "ok (ya se leyó hoy)"


sys.modules.setdefault("app", sys.modules[__name__])       # con «python app.py» el módulo se llama __main__
import social  # noqa: E402 — cuentas conectadas de los clientes: necesita que app.py esté entero
import social_ia  # noqa: E402 — la IA que escribe las respuestas
import social_auto  # noqa: E402 — el motor de los agentes que contestan, y de qué reel viene cada persona
import social_agent  # noqa: E402,F401 — cómo aprende cada agente, el chat con él y su pantalla
import social_faces  # noqa: E402 — las fotos de perfil de quien escribe
import social_inbox  # noqa: E402,F401 — «Mensajes»: todos los comentarios y privados, y contestar a mano o con IA
import social_posts  # noqa: E402,F401 — «Publicaciones»: crear publicaciones y lo que las publica a su hora
import clipper_posts  # noqa: E402 — «Programar» de los clippers: cada uno, sus vídeos en sus cuentas
import social_client  # noqa: E402 — el cliente conecta sus cuentas con un enlace, sin entrar en la web
import social_plan  # noqa: E402,F401 — «Publicaciones»: el calendario, las ideas, las listas automáticas, el perfil y el calendario del cliente
import web_cliente  # noqa: E402 — qué vídeo trae clientes: el código que va en la web de cada cliente
import claude_cliente  # noqa: E402 — el Claude de cada cliente: su código y lo que puede preguntar
import movil_equipo  # noqa: E402 — los móviles compartidos, lo que se ha hecho con ellos y las manos que se le dan al Claude de cada uno
import claude_mcp  # noqa: E402,F401 — el conector con Claude: conectarse, lo que puede hacer y su pantalla
import movil_web  # noqa: E402,F401 — «Móviles»: manejar un Android por USB desde el navegador


if __name__ == "__main__":
    app.run(debug=not PRODUCTION, port=int(os.environ.get("PORT", 5000)))


with app.app_context():                 # al arrancar, cuando ya está todo definido
    rename_beginner_course()
