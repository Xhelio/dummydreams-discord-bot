"""Database repositories package - facade over db.py.

This package provides a domain-organized interface to the database layer.
All functions are implemented in ``db.py`` and re-exported here grouped by domain.
"""

from db import (
    # Core
    get_db_connection, get_database_backend, init_db, write_transaction,
    check_database_health, is_transient_db_error,
    # Settings
    get_setting, set_setting, queue_setting, get_bool_setting,
    get_int_list_setting, get_json_list_setting, get_guild_setting,
    set_guild_setting, queue_guild_setting, get_guild_setting_exact,
    get_guild_int_list, get_announcement_channel_ids, is_feature_enabled,
    get_tier_settings, warm_settings_cache, invalidate_settings_cache,
    # Hosts
    get_all_host_names, get_all_hosts, get_observable_hosts,
    get_host_connect_mode, get_active_hosts, sync_valid_hosts,
    set_host_priority, VALID_TARGET_ACCOUNTS,
    get_host_aliases, add_host_alias, delete_host_alias,
    invalidate_host_alias_cache, repair_host_aliases,
    detect_host_from_welcome_message, live_host_detected_at,
    detect_host_match_from_welcome_message,
    host_belongs_to_current_live, get_current_host_for_account,
    set_current_host_for_account, touch_current_host_detection,
    get_channel_display_name,
    # Gift
    get_gift_event_summary, record_gift_event_transaction,
    log_gift_transaction, test_gift_log_write,
    backfill_gift_logs_from_daily, recalculate_coin_totals,
    save_gift_data, save_daily_gift_data, get_daily_top_supporters,
    get_monthly_top_supporters, get_coin_integrity, get_coin_period_totals,
    get_last_gift_for_tiktok, get_user_channel_spent, get_user_today_spent,
    get_user_total_spent, get_discord_id_from_tiktok,
    get_recent_gift_activities,
    # User
    is_user_already_claimed, get_user_mapping, bind_user_mapping,
    create_pending_verification, get_pending_verification,
    get_pending_live_usernames, find_pending_live_verification,
    find_pending_live_greeting, cancel_pending_verification,
    save_verification_status, delete_verification_status,
    record_verification_method, get_all_verification_status,
    get_all_user_coin_totals,
    is_tiktok_user_in_db,
    # Tier
    get_role_tiers, add_role_tier, update_role_tier, delete_role_tier,
    tier_reset_due, mark_tier_reset_done,
    # Analytics
    get_analytics_date_bounds, get_analytics_summary, get_analytics_sessions,
    get_analytics_session_breakdown, get_analytics_timeseries,
    get_analytics_host_engagement_timeseries, get_analytics_top_gift_items,
    get_analytics_gift_by_host, get_analytics_gift_by_account,
    get_analytics_viewer_ranking, get_analytics_viewer_host_spend,
    get_analytics_host_options, get_analytics_account_options,
    # Live
    suspend_open_live_sessions, close_all_open_live_sessions,
    reset_live_state, get_active_live_announcement,
    get_active_live_announcements_for_account, save_active_live_announcement,
    update_active_live_announcement_host, delete_active_live_announcement,
    get_all_active_live_announcements, get_scheduled_host_name,
    get_open_live_session_id, update_live_session_host, touch_live_session,
    add_live_session_paused_seconds, start_live_session, end_live_session,
    # Activity
    log_activity_event, log_technical_event, get_activity_logs,
    export_activity_logs, clear_activity_logs, prune_activity_logs,
    # Timeline
    get_timeline_data, get_timeline_sessions_for_date,
    get_timeline_daily_summary,
)

__all__ = [
    # core
    'get_db_connection', 'get_database_backend', 'init_db', 'write_transaction',
    'check_database_health', 'is_transient_db_error',
    # settings
    'get_setting', 'set_setting', 'queue_setting', 'get_bool_setting',
    'get_int_list_setting', 'get_json_list_setting', 'get_guild_setting',
    'set_guild_setting', 'queue_guild_setting', 'get_guild_setting_exact',
    'get_guild_int_list', 'get_announcement_channel_ids', 'is_feature_enabled',
    'get_tier_settings', 'warm_settings_cache', 'invalidate_settings_cache',
    # hosts
    'get_all_host_names', 'get_all_hosts', 'get_observable_hosts',
    'get_host_connect_mode', 'get_active_hosts', 'sync_valid_hosts',
    'set_host_priority', 'VALID_TARGET_ACCOUNTS',
    'get_host_aliases', 'add_host_alias', 'delete_host_alias',
    'invalidate_host_alias_cache', 'repair_host_aliases',
    'detect_host_from_welcome_message', 'live_host_detected_at',
    'detect_host_match_from_welcome_message',
    'host_belongs_to_current_live', 'get_current_host_for_account',
    'set_current_host_for_account', 'touch_current_host_detection',
    'get_channel_display_name',
    # gift
    'get_gift_event_summary', 'record_gift_event_transaction',
    'log_gift_transaction', 'test_gift_log_write',
    'backfill_gift_logs_from_daily', 'recalculate_coin_totals',
    'save_gift_data', 'save_daily_gift_data', 'get_daily_top_supporters',
    'get_monthly_top_supporters', 'get_coin_integrity', 'get_coin_period_totals',
    'get_last_gift_for_tiktok', 'get_user_channel_spent', 'get_user_today_spent',
    'get_user_total_spent', 'get_discord_id_from_tiktok',
    'get_recent_gift_activities',
    # user
    'is_user_already_claimed', 'get_user_mapping', 'bind_user_mapping',
    'create_pending_verification', 'get_pending_verification',
    'get_pending_live_usernames', 'find_pending_live_verification',
    'find_pending_live_greeting', 'cancel_pending_verification',
    'save_verification_status', 'delete_verification_status',
    'record_verification_method', 'get_all_verification_status',
    'get_all_user_coin_totals',
    'is_tiktok_user_in_db',
    # tier
    'get_role_tiers', 'add_role_tier', 'update_role_tier', 'delete_role_tier',
    'tier_reset_due', 'mark_tier_reset_done',
    # analytics
    'get_analytics_date_bounds', 'get_analytics_summary', 'get_analytics_sessions',
    'get_analytics_session_breakdown', 'get_analytics_timeseries',
    'get_analytics_host_engagement_timeseries', 'get_analytics_top_gift_items',
    'get_analytics_gift_by_host', 'get_analytics_gift_by_account',
    'get_analytics_viewer_ranking', 'get_analytics_viewer_host_spend',
    'get_analytics_host_options', 'get_analytics_account_options',
    # live
    'suspend_open_live_sessions', 'close_all_open_live_sessions',
    'reset_live_state', 'get_active_live_announcement',
    'get_active_live_announcements_for_account', 'save_active_live_announcement',
    'update_active_live_announcement_host', 'delete_active_live_announcement',
    'get_all_active_live_announcements', 'get_scheduled_host_name',
    'get_open_live_session_id', 'update_live_session_host', 'touch_live_session',
    'add_live_session_paused_seconds', 'start_live_session', 'end_live_session',
    # activity
    'log_activity_event', 'log_technical_event', 'get_activity_logs',
    'export_activity_logs', 'clear_activity_logs', 'prune_activity_logs',
    # timeline
    'get_timeline_data', 'get_timeline_sessions_for_date',
    'get_timeline_daily_summary',
]
