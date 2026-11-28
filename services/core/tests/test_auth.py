import uuid

import pytest
from sentinel.auth.passwords import hash_password, needs_rehash, verify_password
from sentinel.auth.rbac import Permission, has_permission, require_permissions
from sentinel.auth.service import InvalidCredentialsError, _hash_token, authenticate
from sentinel.crypto.envelope import Envelope, EnvelopeError
from sentinel.storage.database import User, UserRole


def _user(role: UserRole, active: bool = True) -> User:
    return User(
        id=uuid.uuid4(),
        username="u",
        password_hash="x",
        role=role,
        is_active=active,
    )


def test_password_hash_roundtrip():
    h = hash_password("correct horse battery staple")
    assert verify_password("correct horse battery staple", h)
    assert not verify_password("wrong", h)
    assert h != "correct horse battery staple"


def test_password_needs_rehash_returns_bool():
    assert isinstance(needs_rehash(hash_password("pw")), bool)


@pytest.mark.asyncio
async def test_authenticate_with_password_only():
    from unittest.mock import AsyncMock, MagicMock

    user = _user(UserRole.ADMIN)
    user.password_hash = hash_password("correct password")
    user.failed_logins = 0
    result = MagicMock()
    result.scalar_one_or_none.return_value = user
    session = AsyncMock()
    session.execute.return_value = result
    session.add = MagicMock()

    authenticated, user_session, token = await authenticate(
        session, user.username, "correct password"
    )

    assert authenticated is user
    assert user_session.user_id == user.id
    assert user_session.token_hash == _hash_token(token)
    assert user.failed_logins == 0
    session.add.assert_called_once_with(user_session)


@pytest.mark.asyncio
async def test_authenticate_rejects_wrong_password():
    from unittest.mock import AsyncMock, MagicMock

    user = _user(UserRole.ADMIN)
    user.password_hash = hash_password("correct password")
    user.failed_logins = 0
    result = MagicMock()
    result.scalar_one_or_none.return_value = user
    session = AsyncMock()
    session.execute.return_value = result

    with pytest.raises(InvalidCredentialsError):
        await authenticate(session, user.username, "wrong password")

    assert user.failed_logins == 1


@pytest.mark.asyncio
async def test_bootstrap_admin_hashes_password():
    from unittest.mock import AsyncMock, MagicMock

    from sentinel.auth.service import bootstrap_admin

    result = MagicMock()
    result.scalars.return_value.first.return_value = None
    result.scalar_one_or_none.return_value = None
    session = AsyncMock()
    session.execute.return_value = result
    session.add = MagicMock()
    user = await bootstrap_admin(session, "initial-admin", "initial-password")

    assert user.username == "initial-admin"
    assert user.role == UserRole.ADMIN
    assert verify_password("initial-password", user.password_hash)
    assert user.password_hash != "initial-password"
    assert user.must_change_password
    assert "pg_advisory_xact_lock" in str(session.execute.call_args_list[0].args[0])


@pytest.mark.asyncio
async def test_bootstrap_admin_preserves_existing_admin():
    from unittest.mock import AsyncMock, MagicMock

    from sentinel.auth.service import bootstrap_admin

    user = _user(UserRole.ADMIN)
    result = MagicMock()
    result.scalars.return_value.first.return_value = user
    session = AsyncMock()
    session.execute.return_value = result
    session.add = MagicMock()

    assert await bootstrap_admin(session, "another-admin", "another-password") is None
    assert user.username == "u"
    assert user.password_hash == "x"
    session.add.assert_not_called()
    session.flush.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("username,password", [("", "pw"), ("admin", ""), ("admin", "  ")])
async def test_bootstrap_admin_rejects_blank_credentials(username, password):
    from unittest.mock import AsyncMock, MagicMock

    from sentinel.auth.service import AuthError, bootstrap_admin

    result = MagicMock()
    result.scalars.return_value.first.return_value = None
    session = AsyncMock()
    session.execute.return_value = result
    with pytest.raises(AuthError, match="must be nonblank"):
        await bootstrap_admin(session, username, password)
    session.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_bootstrap_admin_does_not_promote_existing_username():
    from unittest.mock import AsyncMock, MagicMock

    from sentinel.auth.service import AuthError, bootstrap_admin

    result = MagicMock()
    result.scalars.return_value.first.return_value = None
    result.scalar_one_or_none.return_value = _user(UserRole.ANALYST)
    session = AsyncMock()
    session.execute.return_value = result
    with pytest.raises(AuthError, match="username already exists"):
        await bootstrap_admin(session, "u", "initial-password")
    session.flush.assert_not_awaited()


def test_bootstrap_cli_uses_admin_config(monkeypatch):
    from unittest.mock import AsyncMock

    from sentinel.cli import main as cli
    from sentinel.core.config import SentinelConfig

    config = SentinelConfig(admin_username="configured-admin", admin_password="configured-password")
    bootstrap = AsyncMock(return_value=0)
    monkeypatch.setattr(cli, "load_config", lambda: config)
    monkeypatch.setattr(cli, "configure_logging", lambda _: None)
    monkeypatch.setattr(cli, "_bootstrap_admin", bootstrap)
    monkeypatch.setattr("sys.argv", ["sentinel", "bootstrap-admin"])
    assert cli.main() == 0
    bootstrap.assert_awaited_once_with(config, "configured-admin", "configured-password")
    bootstrap.reset_mock()
    monkeypatch.setattr(
        "sys.argv",
        [
            "sentinel",
            "bootstrap-admin",
            "--username",
            "override",
            "--password",
            "override-password",
        ],
    )
    assert cli.main() == 0
    bootstrap.assert_awaited_once_with(config, "override", "override-password")


def test_admin_config_env_overrides_dotenv(monkeypatch, tmp_path):
    from sentinel.core.config import load_config

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("ADMIN_USERNAME=file-admin\nADMIN_PASSWORD=file-password\n")
    monkeypatch.delenv("ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    config = load_config()
    assert config.admin_username == "file-admin"
    assert config.admin_password.get_secret_value() == "file-password"
    assert "file-password" not in repr(config)
    assert "admin_password" not in config.model_dump()
    monkeypatch.setenv("ADMIN_USERNAME", "env-admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "env-password")
    config = load_config()
    assert config.admin_username == "env-admin"
    assert config.admin_password.get_secret_value() == "env-password"
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    assert load_config().admin_password.get_secret_value() == ""


def test_envelope_roundtrip():
    env = Envelope("test-master-key")
    token = env.encrypt("super secret session string")
    assert token != "super secret session string"
    assert env.decrypt(token).decode() == "super secret session string"


def test_envelope_wrong_key_fails():
    env1 = Envelope("key-one")
    env2 = Envelope("key-two")
    token = env1.encrypt("secret")
    with pytest.raises(EnvelopeError):
        env2.decrypt(token)


def test_envelope_tampered_fails():
    import base64

    env = Envelope("k")
    token = env.encrypt("secret")
    blob = bytearray(base64.urlsafe_b64decode(token))
    blob[-1] ^= 0xFF
    with pytest.raises(EnvelopeError):
        env.decrypt(base64.urlsafe_b64encode(bytes(blob)).decode())


def test_rbac_admin_has_all():
    admin = _user(UserRole.ADMIN)
    for perm in Permission:
        assert has_permission(admin, perm)


def test_rbac_analyst_cannot_manage():
    analyst = _user(UserRole.ANALYST)
    assert not has_permission(analyst, Permission.SESSION_MANAGE)
    assert not has_permission(analyst, Permission.RUN_START)
    assert has_permission(analyst, Permission.TARGET_VIEW)


def test_rbac_auditor_read_only():
    auditor = _user(UserRole.AUDITOR)
    assert has_permission(auditor, Permission.TARGET_VIEW)
    assert has_permission(auditor, Permission.RUN_VIEW)
    assert not has_permission(auditor, Permission.RUN_START)
    assert not has_permission(auditor, Permission.SESSION_MANAGE)


def test_rbac_inactive_user_denied():
    admin = _user(UserRole.ADMIN, active=False)
    assert not has_permission(admin, Permission.TARGET_VIEW)


def test_require_permissions_all():
    inv = _user(UserRole.INVESTIGATOR)
    assert require_permissions(inv, [Permission.RUN_START, Permission.HANDLE_LIST_MANAGE])
    assert not require_permissions(inv, [Permission.RUN_START, Permission.SESSION_MANAGE])


def test_token_hash_deterministic():
    assert _hash_token("abc") == _hash_token("abc")
    assert _hash_token("abc") != _hash_token("abd")
