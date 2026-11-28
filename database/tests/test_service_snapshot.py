"""Keep the distributed snapshot portable and aligned with immutable migrations."""
import hashlib
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ServiceSnapshotTests(unittest.TestCase):
    def test_snapshot_has_no_source_ownership_or_privileges(self):
        source = (ROOT / 'database/service_schema.sql').read_text(encoding='utf-8')
        self.assertNotRegex(source, r'(?im)^.*\bOWNER TO\b')
        self.assertNotRegex(source, r'(?im)^(?:GRANT|REVOKE|ALTER DEFAULT PRIVILEGES)\b')
        self.assertNotIn('workflow_review', source)
        inserts = re.findall(r'(?m)^INSERT INTO ([^\s(]+)', source)
        self.assertTrue(inserts)
        self.assertEqual(set(inserts), {'public.service_schema_migrations'})
        self.assertNotRegex(source, r'(?im)^COPY\b')

    def test_snapshot_records_every_current_migration_checksum(self):
        source = (ROOT / 'database/service_schema.sql').read_text(encoding='utf-8')
        rows = re.findall(r"VALUES \('([^']+)',\s*'([^']+)',\s*'([0-9a-f]{64})',", source)
        actual = {(service, name): checksum for service, name, checksum in rows}
        expected = {}
        for service in ('identity', 'data_protocol', 'ml_experiments', 'recognition'):
            for path in (ROOT / 'services' / service / 'migrations').glob('*.sql'):
                normalized = path.read_text(encoding='utf-8').replace('\r\n', '\n')
                expected[service, path.name] = hashlib.sha256(normalized.encode()).hexdigest()
        self.assertEqual(actual, expected)
        self.assertEqual(len(rows), len(expected))
