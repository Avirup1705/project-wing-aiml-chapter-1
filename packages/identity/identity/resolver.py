"""Identity resolution module.

Owner: A4
"""

from typing import Any, Callable, Dict, Protocol, Tuple

from identity.persistent_resolver import PersistentIdentityResolver


class IdentityResolver(Protocol):
    """Protocol for mapping surface-specific external IDs to internal canonical user IDs."""

    def resolve_user(self, surface: str, external_id: str) -> str:
        """Resolve a surface + external identifier into a canonical user ID."""
        ...


class InMemoryIdentityResolver:
    """In-memory stub implementation of IdentityResolver with fallback mapping."""

    def __init__(self, initial_mappings: Dict[Tuple[str, str], str] | None = None) -> None:
        # Key: (surface, external_id) -> canonical_user_id
        self._mappings = (
            initial_mappings
            if initial_mappings is not None
            else {
                ("cli", "local-user"): "usr-dev-001",
                ("telegram", "12345678"): "usr-dev-001",
                ("slack", "U123456"): "usr-dev-001",
            }
        )

    def resolve_user(self, surface: str, external_id: str) -> str:
        # Validate surface and external ID
        if not isinstance(surface, str) or not surface.strip():
            raise ValueError("Surface cannot be empty")

        if not isinstance(external_id, str) or not external_id.strip():
            raise ValueError("External ID cannot be empty")

        # Normalize surface and external ID
        normalized_surface = surface.strip().lower()
        normalized_external_id = external_id.strip()

        # Create mapping key
        key = (normalized_surface, normalized_external_id)

        # Return existing canonical user ID if available
        if key in self._mappings:
            return self._mappings[key]

        # TODO (A4 Identity Owner): Implement persistent mapping, OAuth/SSO linking,
        # or directory lookups.

        # Generate deterministic fallback canonical ID
        canonical_id = f"usr-{normalized_surface}-{normalized_external_id}"
        self._mappings[key] = canonical_id

        return canonical_id

    def register_mapping(self, surface: str, external_id: str, canonical_user_id: str) -> None:
        """Register a known mapping for testing or seeding."""

        # Validate surface, external ID and canonical user ID
        if not isinstance(surface, str) or not surface.strip():
            raise ValueError("Surface cannot be empty")

        if not isinstance(external_id, str) or not external_id.strip():
            raise ValueError("External ID cannot be empty")

        if not isinstance(canonical_user_id, str) or not canonical_user_id.strip():
            raise ValueError("Canonical user ID cannot be empty")

        # Normalize mapping values
        normalized_surface = surface.strip().lower()
        normalized_external_id = external_id.strip()
        normalized_canonical_id = canonical_user_id.strip()

        # Register the mapping
        self._mappings[(normalized_surface, normalized_external_id)] = normalized_canonical_id


class IdentityResolverRegistry:
    """Registry allowing identity resolver backends to be configured and selected."""

    _registry: Dict[str, Callable[..., IdentityResolver]] = {}

    @classmethod
    def register(cls, name: str, factory: Callable[..., IdentityResolver]) -> None:
        cls._registry[name.lower()] = factory

    @classmethod
    def get(cls, name: str, **kwargs: Any) -> IdentityResolver:
        lowered = name.lower()
        if lowered not in cls._registry:
            raise KeyError(
                f"IdentityResolver '{name}' not found in registry. Registered: {list(cls._registry.keys())}"
            )
        return cls._registry[lowered](**kwargs)

    @classmethod
    def reset(cls) -> None:
        cls._registry.clear()

    @classmethod
    def register_defaults(cls) -> None:
        cls.register("in_memory", lambda **kwargs: InMemoryIdentityResolver(**kwargs))
        cls.register("default", lambda **kwargs: InMemoryIdentityResolver(**kwargs))
        cls.register("unset", lambda **kwargs: InMemoryIdentityResolver(**kwargs))
        cls.register("persistent", lambda **kw: PersistentIdentityResolver(**kw))
