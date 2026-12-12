import unittest
from unittest.mock import MagicMock, patch

from backend import db


INDEXES = {'ix_jobs_title_trgm', 'ix_jobs_company_trgm', 'ix_jobs_skills_trgm', 'ix_jobs_vi_search'}


class DatabaseStartupTests(unittest.TestCase):
    def initialize(self, existing_indexes, extension_exists=True, dialect='postgresql'):
        engine = MagicMock()
        engine.dialect.name = dialect
        connection = engine.begin.return_value.__enter__.return_value
        connection.scalar.return_value = extension_exists
        connection.scalars.return_value = existing_indexes
        inspector = MagicMock()
        inspector.get_columns.return_value = [
            {'name': name} for name in (
                'market', 'last_verified_at', 'validation_status', 'last_attempt_at',
                'last_success_at', 'next_retry_at', 'last_result', 'last_error',
                'last_synced', 'failure_count', 'crawl_cursor', 'sample_signature', 'published_at'
            )
        ]
        with patch.object(db, 'engine', engine), patch.object(db, 'inspect', return_value=inspector), \
                patch.object(db.Base.metadata, 'create_all'):
            db.init_db()
        return connection

    def test_existing_postgres_indexes_do_not_request_ddl_locks(self):
        connection = self.initialize(INDEXES)
        connection.execute.assert_not_called()

    def test_missing_index_is_still_created(self):
        connection = self.initialize(INDEXES - {'ix_jobs_company_trgm'})
        statements = [str(call.args[0]) for call in connection.execute.call_args_list]
        self.assertEqual(statements, [
            'CREATE INDEX IF NOT EXISTS ix_jobs_company_trgm ON job_postings USING gin (company gin_trgm_ops)'
        ])

    def test_missing_extension_is_still_created(self):
        connection = self.initialize(INDEXES, extension_exists=False)
        self.assertEqual(str(connection.execute.call_args.args[0]), 'CREATE EXTENSION IF NOT EXISTS pg_trgm')

    def test_sqlite_does_not_query_postgres_catalogs(self):
        connection = self.initialize(set(), dialect='sqlite')
        connection.scalar.assert_not_called()
        connection.scalars.assert_not_called()
        connection.execute.assert_not_called()


if __name__ == '__main__':
    unittest.main()
