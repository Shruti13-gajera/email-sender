from flask import Flask
from flask_cors import CORS
import logging
from backend.services.warmup_service import WarmupService
from backend.blueprints.api import api_bp

def create_app():
    app = Flask(__name__)
    CORS(app)
    
    # Configure Logging
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        datefmt='%H:%M:%S'
    )
    
    # Silence verbose library loggers
    logging.getLogger('werkzeug').setLevel(logging.WARNING)
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
    
    logger = logging.getLogger(__name__)
    logger.info("Engine initialized and ready.")
    
    # Register Blueprints
    app.register_blueprint(api_bp, url_prefix="/api")
    
    # Backwards compatibility for some routes 
    app.register_blueprint(api_bp, name="api_compat") 

    @app.route("/")
    def index():
        return {"status": "Backend API is running", "version": "1.0.0"}

    from backend.config import TRACKING_BASE_URL
    print(f"\n🚀 Backend is running at http://127.0.0.1:5000")
    print(f"📡 Tracking URL: {TRACKING_BASE_URL}\n")
    return app
