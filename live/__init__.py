"""Live observation package.

This package provides a domain-organized facade over the existing ``observer.py``.
All functions are implemented in ``observer.py`` and re-exported here grouped by domain.
"""

from observer import (
    # Intro text extraction & caching
    _extract_live_intro_text,
    _collect_intro_texts_from_room_info,
    _cache_live_intro_text,
    clear_cached_live_intro,
    _get_cached_live_intro_text,
    get_current_live_hosts,
    is_any_host_live,
    
    # Room probing & priority targets
    probe_priority_targets_once,
    probe_room_live,
    
    # Connection slot management
    get_max_concurrent_observer_connections,
    get_connection_slot_snapshot,
    acquire_observer_connection_slot,
    release_observer_connection_slot,
    
    # Gift event recording
    _record_gift_event_db,
    
    # Observer lifecycle
    start_single_observer,
    request_tiktok_reconnect,
    
    # Runner
    run_all_observers,
    
    # Utilities
    _log_gift_timing,
    _safe_preview,
    _extract_comment_username,
    _exception_chain_types,
    _apply_sign_api_key,
)

__all__ = [
    # Intro
    '_extract_live_intro_text', '_collect_intro_texts_from_room_info',
    '_cache_live_intro_text', 'clear_cached_live_intro',
    '_get_cached_live_intro_text', 'get_current_live_hosts', 'is_any_host_live',
    # Probe
    'probe_priority_targets_once', 'probe_room_live',
    # Connection
    'get_max_concurrent_observer_connections', 'get_connection_slot_snapshot',
    'acquire_observer_connection_slot', 'release_observer_connection_slot',
    # Gift
    '_record_gift_event_db',
    # Observer
    'start_single_observer', 'request_tiktok_reconnect',
    # Runner
    'run_all_observers',
    # Utilities
    '_log_gift_timing', '_safe_preview', '_extract_comment_username',
    '_exception_chain_types', '_apply_sign_api_key',
]
