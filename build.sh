#!/usr/bin/env bash
# Render build step: install packages and collect static files.
# Database migrations run in render.yaml's preDeployCommand.
set -o errexit

pip install --upgrade pip
pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py check --deploy --fail-level WARNING
