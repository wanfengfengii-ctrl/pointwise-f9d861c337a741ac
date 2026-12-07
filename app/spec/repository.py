from dataclasses import replace
import json

from .profiles import DEFAULT_PROFILES, SeamProfile, parse_profile


class CatalogStore:
    def __init__(self, database):
        self.database = database
        database.initialize(
            'CREATE TABLE IF NOT EXISTS profiles ('
            'name TEXT NOT NULL, revision INTEGER NOT NULL, overlap TEXT NOT NULL, '
            'margin TEXT NOT NULL, PRIMARY KEY (name, revision))',
            'CREATE TABLE IF NOT EXISTS editions (edition_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL)',
        )

    def install_defaults(self) -> None:
        with self.database.write() as connection:
            for profile in DEFAULT_PROFILES:
                connection.execute(
                    'INSERT INTO profiles VALUES (?, ?, ?, ?) '
                    'ON CONFLICT(name, revision) DO NOTHING',
                    (profile.name, profile.revision, str(profile.overlap), str(profile.margin)),
                )

    def put_profile(self, data: object) -> SeamProfile:
        candidate = parse_profile(data)
        with self.database.write() as connection:
            current = self.snapshot_profiles(connection, [candidate.name]).get(candidate.name)
            if current is not None:
                candidate = replace(candidate, revision=current.revision + 1)
            connection.execute(
                'INSERT INTO profiles VALUES (?, ?, ?, ?)',
                (candidate.name, candidate.revision, str(candidate.overlap), str(candidate.margin)),
            )
        return candidate

    def snapshot_profiles(self, connection, names) -> dict[str, SeamProfile]:
        result = {}
        for name in names:
            row = connection.execute(
                'SELECT name, revision, overlap, margin FROM profiles '
                'WHERE name = ? ORDER BY revision DESC LIMIT 1', (name,),
            ).fetchone()
            if row is not None:
                result[name] = SeamProfile(row[0], row[1], int(row[2]), int(row[3]))
        return result

    def save_edition(self, connection, edition: dict) -> None:
        connection.execute(
            'INSERT INTO editions VALUES (?, ?)',
            (edition['edition_id'], json.dumps(edition)),
        )

    def get_edition(self, edition_id: str) -> dict | None:
        with self.database.read() as connection:
            row = connection.execute(
                'SELECT snapshot FROM editions WHERE edition_id = ?', (edition_id,),
            ).fetchone()
        return json.loads(row[0]) if row else None
