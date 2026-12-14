import main


def test_explicit_host_wins_over_fresh_host():
    assert (
        main.resolve_live_announcement_host("Janneth", "Host", "Jeremy Jean")
        == "Janneth"
    )


def test_fresh_host_from_current_live_is_used_during_refresh():
    assert (
        main.resolve_live_announcement_host(None, "Yuca", "George Vilora") == "Yuca"
    )


def test_previous_live_host_is_not_reused_when_current_live_is_unknown():
    # Regression: a new live without its own LiveIntro yet used to be refreshed
    # with the previous live's persisted host ("Biu"). The refresh lookup is
    # fresh_only, so it returns the neutral placeholder and the announcement
    # must stay "Host" instead of showing a stale name.
    assert (
        main.resolve_live_announcement_host(None, "Host", "Jeremy Jean") == "Host"
    )


def test_account_name_is_last_resort_before_placeholder():
    assert main.resolve_live_announcement_host(None, None, "Jeremy Jean") == "Jeremy Jean"
    assert main.resolve_live_announcement_host(None, None, None) == "Host"
