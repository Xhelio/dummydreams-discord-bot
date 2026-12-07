"""Shared imports for the admin blueprint modules.

The package keeps one import surface so each route module can pull in
exactly the names it uses. ``__all__`` marks them as intentional
re-exports for Ruff.
"""

from flask import Blueprint, render_template_string, request, redirect, jsonify
from urllib.parse import quote_plus
import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
import pytz
from datetime import datetime, timedelta
from db import (
    get_db_connection, 
    get_all_host_names, 
    get_activity_logs,
    export_activity_logs, 
    clear_activity_logs, 
    get_active_hosts,
    get_setting,
    set_setting,
    get_json_list_setting,
    get_recent_gift_activities,
    get_channel_display_name,
    sync_valid_hosts,
    get_coin_integrity,
    recalculate_coin_totals,
    test_gift_log_write,
    backfill_gift_logs_from_daily,
    get_all_verification_status,
    save_verification_status,
    delete_verification_status,
    record_verification_method,
    log_activity_event,
    get_analytics_summary,
    get_analytics_sessions,
    get_analytics_session_breakdown,
    get_analytics_timeseries,
    get_analytics_host_engagement_timeseries,
    get_analytics_gift_by_host,
    get_analytics_gift_by_account,
    get_analytics_top_gift_items,
    get_analytics_viewer_ranking,
    get_analytics_viewer_host_spend,
    get_analytics_host_options,
    get_analytics_account_options,
    get_analytics_date_bounds,
    get_timeline_data,
    get_timeline_sessions_for_date,
    get_timeline_daily_summary,
)
from runtime_status import get_live_snapshot, clear_all_live
from verification import fetch_tiktok_display_name
from observer import request_tiktok_reconnect
from db import reset_live_state
from styles import BASE_CSS, NAV_HTML, AUTO_REFRESH_JS
from runtime import bot_gateway

__all__ = [
    "AUTO_REFRESH_JS",
    "BASE_CSS",
    "Blueprint",
    "Future",
    "NAV_HTML",
    "ThreadPoolExecutor",
    "backfill_gift_logs_from_daily",
    "bot_gateway",
    "clear_activity_logs",
    "clear_all_live",
    "datetime",
    "delete_verification_status",
    "export_activity_logs",
    "fetch_tiktok_display_name",
    "get_active_hosts",
    "get_activity_logs",
    "get_all_host_names",
    "get_all_verification_status",
    "get_analytics_account_options",
    "get_analytics_date_bounds",
    "get_analytics_gift_by_account",
    "get_analytics_gift_by_host",
    "get_analytics_host_engagement_timeseries",
    "get_analytics_host_options",
    "get_analytics_session_breakdown",
    "get_analytics_sessions",
    "get_analytics_summary",
    "get_analytics_timeseries",
    "get_analytics_top_gift_items",
    "get_analytics_viewer_host_spend",
    "get_analytics_viewer_ranking",
    "get_channel_display_name",
    "get_coin_integrity",
    "get_db_connection",
    "get_json_list_setting",
    "get_live_snapshot",
    "get_recent_gift_activities",
    "get_setting",
    "get_timeline_daily_summary",
    "get_timeline_data",
    "get_timeline_sessions_for_date",
    "jsonify",
    "log_activity_event",
    "os",
    "pytz",
    "quote_plus",
    "recalculate_coin_totals",
    "record_verification_method",
    "redirect",
    "render_template_string",
    "request",
    "request_tiktok_reconnect",
    "reset_live_state",
    "save_verification_status",
    "set_setting",
    "sync_valid_hosts",
    "test_gift_log_write",
    "threading",
    "time",
    "timedelta",
]
