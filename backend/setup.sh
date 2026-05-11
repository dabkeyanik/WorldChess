#!/bin/bash
# Setup script for World Chess backend

echo "Setting up World Chess Backend..."

# Create virtual environment
python -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

echo "Backend setup complete!"
echo "To start the server, run: source venv/bin/activate && python run.py"
