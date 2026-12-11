#!/bin/sh
# Build the warehouse on first start (downloads the public dataset), then serve the dashboard.
set -e
if [ ! -f "${ITSI_DB_PATH:-/app/data/warehouse/itsi.duckdb}" ]; then
  echo "Warehouse not found - running pipeline (download, ingest, dbt build, export, insights)"
  itsi run
fi
exec streamlit run dashboard/app.py --server.address=0.0.0.0 --server.port=8501 \
  --server.headless=true --browser.gatherUsageStats=false
