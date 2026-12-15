#!/bin/sh
cd "$(dirname "$0")"
exec python3 -m streamlit run app.py "$@"
