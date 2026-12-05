import main


class _Perms:
    def __init__(self, administrator: bool):
        self.administrator = administrator


class _Role:
    def __init__(self, role_id: int):
        self.id = role_id
        self.name = f"role-{role_id}"


class _Guild:
    def __init__(self, role_ids):
        self._roles = {rid: _Role(rid) for rid in role_ids}

    def get_role(self, role_id):
        return self._roles.get(role_id)


class _FakeDiscord:
    """Stand-in for the ``discord`` module so isinstance checks work without it."""

    class Member:
        pass


def _make_member(member_role_ids, guild_role_ids, admin):
    member = _FakeDiscord.Member()
    member.roles = [_Role(rid) for rid in member_role_ids]
    member.guild = _Guild(guild_role_ids)
    member.guild_permissions = _Perms(admin)
    return member


def _patch(monkeypatch, role_ids):
    monkeypatch.setattr(main, "discord", _FakeDiscord)
    # is_admin_member now looks up the guild-scoped admin roles, so the stub
    # must accept the optional guild_id argument.
    monkeypatch.setattr(main, "get_admin_role_ids", lambda guild_id=None: list(role_ids))


def test_configured_admin_role_in_guild_allows_that_role(monkeypatch):
    _patch(monkeypatch, [111])
    member = _make_member([111], [111, 222], admin=False)
    assert main.is_admin_member(member) is True


def test_configured_admin_role_in_guild_denies_other_members(monkeypatch):
    _patch(monkeypatch, [111])
    member = _make_member([222], [111, 222], admin=False)
    assert main.is_admin_member(member) is False


def test_administrator_fallback_when_configured_roles_absent_from_guild(monkeypatch):
    # The configured role belongs to another server; the new server's admin has
    # the Administrator permission, so they should be accepted.
    _patch(monkeypatch, [111, 222])
    member = _make_member([], [333], admin=True)
    assert main.is_admin_member(member) is True


def test_no_admin_fallback_without_administrator_permission(monkeypatch):
    _patch(monkeypatch, [111, 222])
    member = _make_member([], [333], admin=False)
    assert main.is_admin_member(member) is False


def test_no_configured_roles_falls_back_to_administrator(monkeypatch):
    _patch(monkeypatch, [])
    assert main.is_admin_member(_make_member([], [], admin=True)) is True
    assert main.is_admin_member(_make_member([], [], admin=False)) is False


def test_none_member_is_rejected(monkeypatch):
    _patch(monkeypatch, [111])
    assert main.is_admin_member(None) is False
