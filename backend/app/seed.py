"""Seed command: python -m app.seed [--seed 42]"""

import argparse

from . import models  # noqa: F401  (register models with Base)
from .database import Base, SessionLocal, engine
from .generator import scenario_report, seed_database


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Rebuild the MediSync AI simulated database."
    )
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        counts = seed_database(db, seed=args.seed)

        print("MediSync AI database seeded:")
        for table, count in counts.items():
            print("  {:<22} {}".format(table, count))

        print()
        print("Scenario table - seeded demo pairs:")
        for line in scenario_report(db):
            print(line)


if __name__ == "__main__":
    main()
