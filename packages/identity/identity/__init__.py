"""Identity package: user mapping."""

from identity.persistent_resolver import PersistentIdentityResolver
from identity.resolver import (
    IdentityResolver,
    IdentityResolverRegistry,
    InMemoryIdentityResolver,
)

__all__ = [
    "IdentityResolver",
    "IdentityResolverRegistry",
    "InMemoryIdentityResolver",
    "PersistentIdentityResolver",
]
