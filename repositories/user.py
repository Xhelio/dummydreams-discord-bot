"""User mapping and verification repository."""

from db import (
    is_user_already_claimed, get_user_mapping, bind_user_mapping,
    create_pending_verification, get_pending_verification,
    get_pending_live_usernames, find_pending_live_verification,
    find_pending_live_greeting, cancel_pending_verification,
    save_verification_status, delete_verification_status,
    record_verification_method, get_all_verification_status,
    get_all_user_coin_totals, is_tiktok_user_in_db,
)

__all__ = [
    'is_user_already_claimed', 'get_user_mapping', 'bind_user_mapping',
    'create_pending_verification', 'get_pending_verification',
    'get_pending_live_usernames', 'find_pending_live_verification',
    'find_pending_live_greeting', 'cancel_pending_verification',
    'save_verification_status', 'delete_verification_status',
    'record_verification_method', 'get_all_verification_status',
    'get_all_user_coin_totals', 'is_tiktok_user_in_db',
]
