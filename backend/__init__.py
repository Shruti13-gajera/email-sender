from flask import Flask
from flask_cors import CORS
import logging
from backend.services.warmup_service import WarmupService
from backend.blueprints.api import api_bp

def create_app():
    app = Flask(__name__)
    CORS(app)
    
    # Configure Logging
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger(__name__)
    
    # Register Blueprints
    app.register_blueprint(api_bp, url_prefix="/api")
    
    # Backwards compatibility for some routes 
    app.register_blueprint(api_bp, name="api_compat") 

    @app.route("/")
    def index():
        return {"status": "Backend API is running", "version": "1.0.0"}

    return app
