"""Local, explicitly activated rest references, separate from model weights."""

import uuid
from ..four_channel import require_four_channel
from ..processing.four_channel import rest_reference
from ..signals import signal_digest
from ..storage.store import now


def bind(service, recording_id, participant_key, setup_id, address, hand):
    if not isinstance(setup_id, str) or not 1 <= len(setup_id.strip()) <= 100:
        raise ValueError("Enter an electrode setup identifier")
    if (
        hand not in {"left", "right"}
        or not isinstance(address, str)
        or not address.strip()
    ):
        raise ValueError("Specify hand and paired device")
    row = service.store.require_saved(recording_id)
    require_four_channel(row["metadata"], units={"ADC counts"})
    if (
        row["metadata"]["source_kind"] != "device"
        or row["status"] != "completed"
        or row["participant_key"] != participant_key
        or row["gesture"] is not None
    ):
        raise ValueError(
            "Choose a completed, separate unlabelled rest recording for this participant"
        )
    try:
        annotation = service.registry.get("annotations", recording_id)
    except ValueError:
        annotation = {}
    if annotation.get("segments"):
        raise ValueError(
            "Labelled calibration/test trials cannot supply the separate rest reference"
        )
    chunks = list(service.store.chunks(recording_id))
    if signal_digest(row["metadata"], chunks) != row["sha256"]:
        raise ValueError("Rest recording checksum mismatch")
    baseline = rest_reference([sample for chunk in chunks for sample in chunk])
    reference = dict(
        id=str(uuid.uuid4()),
        recording_id=recording_id,
        recording_sha256=row["sha256"],
        participant_key=participant_key,
        setup_id=setup_id.strip(),
        device=address.strip(),
        hand=hand,
        channel_map=[0, 1, 2, 3],
        sample_rate_hz=1000,
        units="ADC counts",
        version="rest-reference-10s-v1",
        baseline=baseline.tolist(),
        windows=89,
        created_at=now(),
    )
    # Kept outside portable source packages and never automatically activated after restart.
    from ..calibration.training import atomic_json

    atomic_json(service.store.directory / "rest-reference.json", reference)
    return reference
