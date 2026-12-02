"""Gunicorn entry point for the existing Render service."""
import os

from flask import Flask

db_path = os.environ.get("DB_PATH", "/var/data/market.db")
if os.environ.get("RENDER") == "true" and not (
    os.path.ismount(os.path.dirname(db_path))
    and os.environ.get("SECRET_KEY")
    and os.environ.get("ADMIN_PASSWORD")
):
    application = Flask(__name__)

    @application.get("/")
    def setup_pending():
        return "横浜磯子生花市場の注文サイトは準備中です。", 503
else:
    from app import app as application
