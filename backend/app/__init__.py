"""
Main Flask application factory
"""

from flask import Flask
from flask_cors import CORS
from flask_socketio import SocketIO
from .api import api_bp

def create_app(config=None):
    """Create and configure Flask application"""
    app = Flask(__name__)
    
    # Configuration
    app.config['SECRET_KEY'] = 'your-secret-key-change-in-production'
    if config:
        app.config.update(config)
    
    # Enable CORS
    CORS(app, origins=["http://localhost:3000", "http://localhost:5000"])
    
    # Initialize SocketIO for real-time communication
    socketio = SocketIO(app, cors_allowed_origins="*")
    
    # Register blueprints
    app.register_blueprint(api_bp)
    
    # Store socketio reference on app for use in routes
    app.socketio = socketio
    
    return app, socketio
