"""Ordered five-class Exercise B protocol; physical inputs remain A1–A4."""

CLASSES = ["rest", "fist", "finger_spread", "wrist_flexion", "wrist_extension"]
LEGACY_CLASSES = CLASSES[:3]
DB2_LABELS = {
    0: "rest",
    6: "fist",
    5: "finger_spread",
    13: "wrist_flexion",
    14: "wrist_extension",
}
