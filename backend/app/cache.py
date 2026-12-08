"""Small in-process cache for read-heavy demo computations.

The overview page asks for the same stockout and expiry calculations through
several endpoints. The file-backed demo database uses a global version that a
write bumps. Simulation copies opt in with an engine-local version, so their
writes never disturb live reads. Other in-memory databases (the test suite)
bypass it so every test sees its own state.
"""

VERSION = 0


def is_file_database(db) -> bool:
    bind = db.get_bind()
    url = getattr(bind, "url", None)
    if url is None or url.get_backend_name() != "sqlite":
        return False
    return bool(url.database) and url.database != ":memory:"


def _engine(db):
    return db.get_bind()


def bump(db=None) -> None:
    """Invalidate cached reads after a write.

    The main file database uses one global version. A simulation copy opts in
    with its own engine-level version so its writes never disturb live reads.
    """
    global VERSION
    if db is None:
        VERSION += 1
        return
    engine = _engine(db)
    if is_file_database(db):
        VERSION += 1
    elif getattr(engine, "_medisync_cache_enabled", False):
        engine._medisync_cache_version += 1


def database_token(db):
    engine = _engine(db)
    token = getattr(engine, "_medisync_cache_token", None)
    if token is None:
        token = object()
        engine._medisync_cache_token = token
    return token


def cache_key(db, *parts):
    engine = _engine(db)
    if is_file_database(db):
        version = VERSION
    elif getattr(engine, "_medisync_cache_enabled", False):
        version = engine._medisync_cache_version
    else:
        return None
    return (database_token(db), version) + parts
