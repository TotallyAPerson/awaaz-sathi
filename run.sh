#!/bin/sh
cd "$(dirname "$0")"
[ -f .env ] || cp .env.example .env
python3 -m pip install -q -r requirements.txt
python3 app.py
