import pytest

from identity.resolver import InMemoryIdentityResolver


def test_default_mappings() -> None:
    # Check default user mappings
    resolver = InMemoryIdentityResolver()

    assert resolver.resolve_user("cli", "local-user") == "usr-dev-001"
    assert resolver.resolve_user("telegram", "12345678") == "usr-dev-001"


def test_empty_initial_mappings() -> None:
    # Check that an empty mapping does not load default mappings
    resolver = InMemoryIdentityResolver({})

    assert resolver.resolve_user("telegram", "123") == "usr-telegram-123"


def test_surface_normalization() -> None:
    # Check that surface names are normalized
    resolver = InMemoryIdentityResolver()

    assert resolver.resolve_user(" TELEGRAM ", "12345678") == "usr-dev-001"


def test_unknown_user_fallback() -> None:
    # Check deterministic fallback for unknown users
    resolver = InMemoryIdentityResolver()

    first = resolver.resolve_user("web", "user123")
    second = resolver.resolve_user("web", "user123")

    assert first == second
    assert first == "usr-web-user123"


def test_register_mapping() -> None:
    # Check registration of a new user mapping
    resolver = InMemoryIdentityResolver()

    resolver.register_mapping("web", "user123", "usr-001")

    assert resolver.resolve_user("web", "user123") == "usr-001"


@pytest.mark.parametrize(
    "surface, external_id",
    [
        ("", "123"),
        ("telegram", ""),
        ("   ", "123"),
        ("telegram", "   "),
    ],
)
def test_invalid_user_details(surface: str, external_id: str) -> None:
    # Check validation of invalid user details
    resolver = InMemoryIdentityResolver()

    with pytest.raises(ValueError):
        resolver.resolve_user(surface, external_id)


def test_invalid_registration() -> None:
    # Check validation of invalid mapping registration
    resolver = InMemoryIdentityResolver()

    with pytest.raises(ValueError):
        resolver.register_mapping("", "123", "usr-001")

    with pytest.raises(ValueError):
        resolver.register_mapping("telegram", "123", "")
