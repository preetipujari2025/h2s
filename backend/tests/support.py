"""Test support: seed once per class, give each test its own fast copy.

The demo dataset is large (36,000 consumption rows), so rebuilding it in every
test is the main cost of the suite. The class-level template is seeded once;
each test receives an exact copy through SQLite's C-level backup API, so tests
stay isolated without paying the seed cost again.
"""

import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.generator import seed_database


def _memory_engine():
    return create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )


def _copy_database(source_engine, target_engine):
    source = source_engine.raw_connection()
    target = target_engine.raw_connection()
    try:
        source.driver_connection.backup(target.driver_connection)
        target.driver_connection.commit()
    finally:
        source.close()
        target.close()


class SeededDatabaseTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template_engine = _memory_engine()
        Base.metadata.create_all(bind=cls.template_engine)
        with sessionmaker(bind=cls.template_engine, future=True)() as db:
            seed_database(db)

    @classmethod
    def tearDownClass(cls):
        cls.template_engine.dispose()

    def setUp(self):
        self.engine = _memory_engine()
        _copy_database(self.template_engine, self.engine)
        self.Session = sessionmaker(bind=self.engine, future=True)
        self.db = self.Session()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        self.db.close()
        self.engine.dispose()
