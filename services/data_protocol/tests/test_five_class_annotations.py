"""Session descriptors retain legacy reads and accept the five-class protocol."""

import unittest
from uuid import uuid4

from data_protocol.annotations import validate_annotations


class FiveClassAnnotationsTests(unittest.TestCase):
    def descriptor(self, classes):
        calibration = [str(uuid4()) for _ in range(classes * 3)]
        test = [str(uuid4()) for _ in range(classes * 2)]
        return {
            "segments": [],
            "session": {
                "id": str(uuid4()),
                "participant_key": "P01",
                "status": "completed",
                "budget": 3,
                "test_repetitions": 2,
                "recording_ids": calibration + test,
                "calibration_recording_ids": calibration,
                "test_recording_ids": test,
                "placement_note": "Unchanged A1-A4",
            },
        }

    def test_completed_five_class_and_legacy_sessions(self):
        for classes in (3, 5):
            with self.subTest(classes=classes):
                value = self.descriptor(classes)
                self.assertEqual(validate_annotations(value, 6000), value)

    def test_over_budget_and_incomplete_sessions_are_rejected(self):
        for classes in (4, 6):
            with self.subTest(classes=classes), self.assertRaises(ValueError):
                validate_annotations(self.descriptor(classes), 6000)
