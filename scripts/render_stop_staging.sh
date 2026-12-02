#!/usr/bin/env bash
# Stop the Render staging service (dummydreams-test) using the Render API.
# Usage: ./scripts/render_stop_staging.sh
#
# The Render API token is read from:
#   1. /root/.render_api_key (file with single line containing the token)
#   2. $RENDER_API_KEY environment variable (preferred)
# If neither is present, the script exits with an error.

set -euo pipefail

# Detect token
RENDER_TOKEN=""
if [[ -f /root/.render_api_key ]]; then
    RENDER_TOKEN=$(cat /root/.render_api_key | tr -d '[:space:]')
    echo "[INFO] Using token from /root/.render_api_key"
elif [[ -n "${RENDER_API_KEY:-}" ]]; then
    RENDER_TOKEN="$RENDER_API_KEY"
    echo "[INFO] Using token from $RENDER_API_KEY"
else
    echo "[ERROR] Render API token not found. Please set it in /root/.render_api_key or $RENDER_API_KEY."
    exit 1
fi

API_BASE="https://api.render.com/v1"

# List services to find the staging service ID
echo "[INFO] Fetching services..."
SERVICES_JSON=$(curl -s -H "Authorization: Bearer $RENDER_TOKEN" "$API_BASE/services")
SERVICE_ID=$(echo "$SERVICES_JSON" | jq -r '.services[] | select(.name == "dummydreams-test") | .id')

if [[ -z "$SERVICE_ID" || "$SERVICE_ID" == "null" ]]; then
    echo "[ERROR] Could not find a service named 'dummydreams-test'."
    echo "[DEBUG] Available services:"
    echo "$SERVICES_JSON" | jq -r '.services[].name' 2>/dev/null || echo "$SERVICES_JSON"
    exit 1
fi

echo "[INFO] Found staging service: dummydreams-test (ID: $SERVICE_ID)"

# Stop the service
echo "[INFO] Stopping service..."
STOP_RESPONSE=$(curl -s -X POST -H "Authorization: Bearer $RENDER_TOKEN" "$API_BASE/services/$SERVICE_ID/stop")
echo "$STOP_RESPONSE" | jq '.' || echo "$STOP_RESPONSE"

# Verify status (optional)
echo "[INFO] Verifying new status..."
STATUS_RESPONSE=$(curl -s -H "Authorization: Bearer $RENDER_TOKEN" "$API_BASE/services/$SERVICE_ID")
echo "$STATUS_RESPONSE" | jq -r '.state, .service.name'
