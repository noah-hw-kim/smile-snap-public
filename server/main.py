import json
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s:%(name)s:%(message)s",
)
logging.getLogger().setLevel(logging.INFO)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routers import users, entries, screenshots, auth, admin
from mangum import Mangum
import firebase_admin
from firebase_admin import credentials
from config import settings
from services.generation_services import handle_sqs_event

logger = logging.getLogger(__name__)

# ── Firebase init ──────────────────────────────────────────────────────────────
# On Lambda there is no GCP metadata server, so ADC (ApplicationDefault) won't work.
# We load the service account JSON from the GCP_SERVICE_ACCOUNT_JSON env var instead.
logger.info("Initializing Firebase with service account credentials")
service_account_info = json.loads(settings.GCP_SERVICE_ACCOUNT_JSON)
cred = credentials.Certificate(service_account_info)
firebase_admin.initialize_app(cred)

# ── App ────────────────────────────────────────────────────────────────────────
app = FastAPI(redirect_slashes=False)

# ── CORS ───────────────────────────────────────────────────────────────────────
origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ────────────────────────────────────────────────────────────────────
app.include_router(users.router)
app.include_router(entries.router)
app.include_router(screenshots.router)
app.include_router(auth.router)
app.include_router(admin.router)

@app.get("/")
def read_root():
    return {"message": "Welcome to the API!"}

# ── Lambda handler ─────────────────────────────────────────────────────────────
# One function serves both HTTP (Function URL, via Mangum) and the SQS generation queue.
# Mangum must wrap the app AFTER all routers are registered; it rejects SQS events,
# so those are dispatched to the worker first.
_http_handler = Mangum(app)


def handler(event, context):
    records = event.get("Records") or []
    if records and records[0].get("eventSource") == "aws:sqs":
        return handle_sqs_event(event)
    return _http_handler(event, context)