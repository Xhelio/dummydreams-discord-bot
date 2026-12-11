"""Tests for the /admin and !admin commands that show registered admin roles."""
import main
from types import SimpleNamespace


class _FakeRole:
    def __init__(self, role_id: int, name: str = None):
        self.id = role_id
        self.name = name if name else f"role-{role_id}"


class _FakeGuild:
    def __init__(self, guild_id: int, guild_name: str = None, role_ids=None):
        self.id = guild_id
        self.name = guild_name if guild_name else f"Guild-{guild_id}"
        self._roles = {rid: _FakeRole(rid) for rid in (role_ids or [])}

    def get_role(self, role_id):
        return self._roles.get(role_id)


def _make_mock_bot(guilds):
    """Create a mock bot object with get_guild method."""
    guild_dict = {g.id: g for g in guilds}
    return SimpleNamespace(
        guilds=guilds,
        get_guild=lambda gid: guild_dict.get(gid),
    )


def test_build_admin_roles_message_shows_no_roles_when_not_configured(monkeypatch):
    """When no admin roles are configured, the message should indicate that."""
    monkeypatch.setattr(main, "get_admin_role_ids", lambda guild_id=None: [])
    monkeypatch.setattr(main, "bot", _make_mock_bot([]))

    msg = main._build_admin_roles_message()
    assert "🛡️ **Registered Admin Roles**" in msg
    assert "Tidak ada admin role yang terdaftar" in msg


def test_build_admin_roles_message_shows_global_roles(monkeypatch):
    """Global admin roles should be displayed."""
    monkeypatch.setattr(main, "get_admin_role_ids", lambda guild_id=None: [111, 222])
    monkeypatch.setattr(main, "bot", _make_mock_bot([_FakeGuild(999, "Test Guild", [111])]))

    msg = main._build_admin_roles_message()
    assert "🛡️ **Registered Admin Roles**" in msg
    assert "Global Admin Roles" in msg
    assert "role-111" in msg


def test_build_admin_roles_message_shows_per_guild_roles(monkeypatch):
    """Per-guild admin roles should be displayed with guild name."""
    def mock_get_admin_role_ids(guild_id=None):
        if guild_id == 111:
            return [333, 444]  # Roles in guild 111
        return []

    guild1 = _FakeGuild(111, "Server A", [333, 444, 555])
    monkeypatch.setattr(main, "get_admin_role_ids", mock_get_admin_role_ids)
    monkeypatch.setattr(main, "bot", _make_mock_bot([guild1]))

    msg = main._build_admin_roles_message()
    assert "🛡️ **Registered Admin Roles**" in msg
    assert "**Server A** (ID: `111`)" in msg
    assert "role-333" in msg or "ID: `333`" in msg


def test_build_admin_roles_message_shows_role_summary(monkeypatch):
    """The message should include a summary count of unique roles."""
    monkeypatch.setattr(main, "get_admin_role_ids", lambda guild_id=None: [111, 222])
    monkeypatch.setattr(main, "bot", _make_mock_bot([]))

    msg = main._build_admin_roles_message()
    assert "📊 **Ringkasan**" in msg
    assert "2 role unik terdaftar" in msg


def test_build_admin_roles_message_dedupes_roles(monkeypatch):
    """Same role ID in multiple guilds should be counted once in summary."""
    def mock_get_admin_role_ids(guild_id=None):
        if guild_id == 111:
            return [111]  # Same role ID as global
        return []

    guild1 = _FakeGuild(111, "Server A", [111])
    monkeypatch.setattr(main, "get_admin_role_ids", mock_get_admin_role_ids)
    monkeypatch.setattr(main, "bot", _make_mock_bot([guild1]))

    msg = main._build_admin_roles_message()
    # Role 111 appears in both global and guild 111, should count as 1 unique
    assert "1 role unik terdaftar" in msg


def test_is_admin_member_with_configured_role(monkeypatch):
    """Member with configured admin role should be recognized as admin."""
    def mock_get_admin_role_ids(guild_id=None):
        return [111]

    class _FakeMember:
        def __init__(self, role_ids):
            self.roles = [_FakeRole(rid) for rid in role_ids]
            self.guild = _FakeGuild(111, "Test", [111])
            self.guild_permissions = SimpleNamespace(administrator=False)

    # Create a minimal fake discord module for the isinstance check
    class _FakeDiscordModule:
        class Member:
            pass

    monkeypatch.setattr(main, "discord", _FakeDiscordModule())
    monkeypatch.setattr(main, "get_admin_role_ids", mock_get_admin_role_ids)
    member = _FakeMember([111])
    # Make isinstance work by making member a subclass or using duck typing
    # The actual check is `isinstance(member, discord.Member)`, so we need member to be an instance
    member.__class__ = _FakeDiscordModule.Member

    assert main.is_admin_member(member) is True


def test_is_admin_member_without_configured_role_falls_back_to_administrator(monkeypatch):
    """When no roles configured but member has Administrator permission."""
    def mock_get_admin_role_ids(guild_id=None):
        return []  # No roles configured

    class _FakeMember:
        def __init__(self):
            self.roles = []  # No admin roles
            self.guild = _FakeGuild(111, "Test", [])
            self.guild_permissions = SimpleNamespace(administrator=True)

    monkeypatch.setattr(main, "get_admin_role_ids", mock_get_admin_role_ids)
    member = _FakeMember()

    assert main.is_admin_member(member) is True