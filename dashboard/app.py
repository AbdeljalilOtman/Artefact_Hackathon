"""BikeOps dashboard (Streamlit). Reads only data/published/current.json and the run it points to (interface I4).

Placeholder until milestone M8: shows whether a publication exists.
"""

import json

import streamlit as st

from common.settings import load_settings

settings = load_settings()
st.set_page_config(page_title="BikeOps", layout="wide")
st.title("BikeOps — Citi Bike operations")
st.caption("Which station problems should we address first to help the most riders?")

current = settings.published_dir / "current.json"
if current.exists():
    meta = json.loads(current.read_text())
    st.success(f"Publication {meta['run_id']} — published {meta['published_at_utc']}")
else:
    st.info("No publication yet: the scheduler hasn't published gold tables (interface I4).")
