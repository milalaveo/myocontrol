"""Bounded, authenticated retrieval of saved original recordings."""

from datetime import datetime, timezone
import math
from urllib.parse import quote
from uuid import UUID, uuid5

from .client import CloudClient
from ..research.annotations import validate_annotations
from ..signals import canonical, signal_digest, validate_samples

MAX_DOWNLOAD_SAMPLES = 1_000_000


class CloudLibrary:
    def __init__(self, store, research):
        self.store = store
        self.research = research
        with store.connect() as connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS cloud_recording_cache (
                operator_id TEXT NOT NULL, cloud_id TEXT NOT NULL,
                recording_id TEXT NOT NULL REFERENCES recordings(id),
                PRIMARY KEY(operator_id,cloud_id))""")

    def is_downloaded(self, operator_id, recording_id):
        with self.store.connect() as connection:
            return (
                connection.execute(
                    "SELECT 1 FROM cloud_recording_cache WHERE operator_id=? AND recording_id=?",
                    (operator_id, recording_id),
                ).fetchone()
                is not None
            )

    @staticmethod
    def client(credentials):
        if not credentials:
            raise ValueError("Sign in under Cloud sync to browse workspace recordings")
        UUID(credentials["operator_id"])
        expires = datetime.fromisoformat(
            credentials["expires_at"].replace("Z", "+00:00")
        )
        if expires <= datetime.now(timezone.utc):
            raise ValueError("Your session expired; sign in again")
        return CloudClient(credentials["base"], credentials["token"])

    def list(self, credentials, offset=0):
        if type(offset) is not int or not 0 <= offset <= 1_000_000:
            raise ValueError("Invalid library page")
        response = self.client(credentials).call(
            "GET", f"/cloud/v1/recordings/library?limit=25&offset={offset}"
        )
        if (
            not isinstance(response, dict)
            or not isinstance(response.get("items"), list)
            or len(response["items"]) > 25
        ):
            raise ValueError("The workspace returned an invalid recording library")
        return response

    def download(self, credentials, recording_id):
        if (
            not isinstance(recording_id, str)
            or not 1 <= len(recording_id) <= 120
            or "/" in recording_id
        ):
            raise ValueError("Invalid workspace recording identity")
        client = self.client(credentials)
        owner = credentials["operator_id"]
        path = "/cloud/v1/recordings/library/" + quote(recording_id, safe="")
        detail = client.call("GET", path)
        if not isinstance(detail, dict) or detail.get("id") != recording_id:
            raise ValueError("The workspace returned a different recording")
        count = detail.get("original_sample_count")
        capture_status = detail.get("original_recording_status")
        if capture_status not in {None, "completed", "stopped"}:
            raise ValueError("Unknown original capture status")
        if (
            detail.get("completeness") != "complete"
            or type(count) is not int
            or not 1 <= count <= MAX_DOWNLOAD_SAMPLES
        ):
            raise ValueError(
                "Download requires a complete recording of at most one million samples"
            )
        original_annotations = validate_annotations(
            detail.get("original_annotations"),
            count,
            recording_id,
            detail.get("source_participant_key"),
        )
        with self.store.connect() as connection:
            cached = connection.execute(
                "SELECT recording_id FROM cloud_recording_cache WHERE operator_id=? AND cloud_id=?",
                (owner, recording_id),
            ).fetchone()
        if cached:
            row = self.store.get(cached["recording_id"])
            if row["status"] not in {"completed", "stopped"} or row[
                "sha256"
            ] != detail.get("original_sha256"):
                raise ValueError("The cached recording failed its integrity check")
            if (capture_status == "stopped" and row["status"] != "stopped") or (
                row["purpose"] == "calibration" and capture_status != "completed"
            ):
                raise ValueError(
                    "Cached recording completion does not match its source"
                )
            if (
                signal_digest(row["metadata"], self.store.chunks(row["id"]))
                != row["sha256"]
            ):
                raise ValueError("The cached recording samples are corrupted")
            from ..four_channel import require_four_channel

            require_four_channel(row["metadata"])
            return row
        rate = detail.get("sample_rate_hz")
        channels = detail.get("channel_map")
        if (
            isinstance(rate, bool)
            or not isinstance(rate, (int, float))
            or not math.isfinite(rate)
            or not 1 <= rate <= 100000
            or not isinstance(channels, list)
            or not 1 <= len(channels) <= 6
            or any(
                type(channel) is not int or not 0 <= channel <= 11
                for channel in channels
            )
            or len(set(channels)) != len(channels)
        ):
            raise ValueError("The workspace returned invalid signal settings")
        metadata = {"sample_rate_hz": float(rate), "channel_map": channels}
        for key in ("units", "source_name", "source_version", "source_kind"):
            value = detail.get(key)
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= 120:
                raise ValueError("The workspace returned incomplete source metadata")
            metadata[key] = value
        if metadata["source_kind"] not in {"synthetic", "dataset", "device"}:
            raise ValueError("Unknown recording source kind")
        from ..four_channel import require_four_channel

        require_four_channel(metadata)
        segments = detail.get("segments", [])
        if not isinstance(segments, list) or len(segments) > 10000:
            raise ValueError("The workspace returned too many label intervals")
        previous_end = 0
        labels_contiguous = True
        annotations = []
        for index, segment in enumerate(segments):
            start, end = segment.get("start_sample"), segment.get("end_sample")
            code = segment.get("gesture_code")
            if (
                type(start) is not int
                or type(end) is not int
                or not previous_end <= start < end <= count
                or not isinstance(code, str)
                or not 1 <= len(code) <= 100
            ):
                raise ValueError(
                    "The workspace returned invalid or overlapping gesture labels"
                )
            labels_contiguous = labels_contiguous and start == previous_end
            previous_end = end
            annotations.append(
                {
                    "gesture": code,
                    "start_sample": start,
                    "end_sample": end,
                    "repetition": index + 1,
                    "role": "research",
                }
            )
        if original_annotations is not None:
            annotations = original_annotations["segments"]
            previous_end, labels_contiguous = 0, True
            for segment in annotations:
                labels_contiguous = (
                    labels_contiguous and segment["start_sample"] == previous_end
                )
                previous_end = segment["end_sample"]
        classes = {segment["gesture"] for segment in annotations}
        labelled = len(classes) == 1 and labels_contiguous and previous_end == count
        gesture = next(iter(classes)) if labelled else None
        eligible = capture_status == "completed" and gesture in {
            "rest",
            "fist",
            "finger_spread",
            "wrist_flexion",
            "wrist_extension",
        }
        identifier = self.store.create(
            metadata,
            detail.get("source_participant_key"),
            "calibration" if eligible else "research",
            gesture if eligible else None,
        )
        try:
            start = 0
            while start < count:
                window = client.call(
                    "GET", path + f"/signal?start_sample={start}&limit=10000"
                )
                if not isinstance(window, dict):
                    raise ValueError("Invalid signal window")
                values = validate_samples(window.get("samples"), len(channels))
                end = start + len(values)
                if (
                    window.get("recording_id") != recording_id
                    or window.get("start_sample") != start
                    or window.get("end_sample") != end
                    or len(values) > 10000
                    or end > count
                    or window.get("next_start_sample") != (end if end < count else None)
                    or any(window.get(key) != value for key, value in metadata.items())
                ):
                    raise ValueError(
                        "The workspace returned discontinuous or incompatible samples"
                    )
                self.store.append(identifier, start, values)
                start = end
            if signal_digest(metadata, self.store.chunks(identifier)) != detail.get(
                "original_sha256"
            ):
                raise ValueError(
                    "Downloaded samples failed the original recording checksum"
                )
            row = self.store.finish(
                identifier,
                capture_status or "completed",
                (
                    "Downloaded from workspace"
                    if capture_status
                    else "Downloaded signal; original capture completion is unknown, research use only"
                ),
            )
            annotation = {"id": identifier, "segments": annotations}
            descriptor = (
                original_annotations.get("session") if original_annotations else None
            )
            if descriptor:
                session_id = str(
                    uuid5(UUID(owner), "cloud-session:" + descriptor["id"])
                )
                annotation["session_id"] = session_id
                try:
                    previous_session = self.research.registry.get(
                        "sessions", session_id
                    )
                except ValueError:
                    previous_session = None
                if (
                    previous_session is not None
                    and previous_session.get("original_descriptor") != descriptor
                ):
                    raise ValueError(
                        "Workspace session membership conflicts with previous downloads"
                    )
            if annotations or descriptor:
                self.research.registry.put("annotations", annotation)
            with self.store.connect() as connection:
                connection.execute(
                    "INSERT INTO cloud_recording_cache VALUES (?,?,?)",
                    (owner, recording_id, identifier),
                )
                connection.execute(
                    "UPDATE recordings SET operator_id=? WHERE id=?",
                    (owner, identifier),
                )
            if descriptor:
                self._refresh_session(owner, session_id, descriptor)
            return row
        except Exception:
            self.store.finish(
                identifier,
                "failed",
                "Workspace download incomplete; retry from the library",
            )
            raise

    def _refresh_session(self, owner, session_id, descriptor):
        with self.store.connect() as connection:
            mapping = {
                row["cloud_id"]: row["recording_id"]
                for row in connection.execute(
                    "SELECT cloud_id,recording_id FROM cloud_recording_cache WHERE operator_id=?",
                    (owner,),
                )
            }
        missing = [
            identifier
            for identifier in descriptor["recording_ids"]
            if identifier not in mapping
        ]
        session = {
            "id": session_id,
            "name": "Workspace session ? " + descriptor["participant_key"],
            "participant_key": descriptor["participant_key"],
            "status": "partial" if missing else descriptor["status"],
            "original_status": descriptor["status"],
            "membership_status": "partial" if missing else "complete",
            "missing_recording_ids": missing,
            "original_descriptor": descriptor,
            "placement_note": descriptor["placement_note"],
            "budget": descriptor["budget"],
            "test_repetitions": descriptor["test_repetitions"],
            "protocol_version": "cloud-guided-membership-v1",
            "display_note": "Separate recording clocks; acquisition gaps are unknown",
            **{
                key: [
                    mapping[identifier]
                    for identifier in descriptor[key]
                    if identifier in mapping
                ]
                for key in (
                    "recording_ids",
                    "calibration_recording_ids",
                    "test_recording_ids",
                )
            },
        }
        self.research.registry.put("sessions", session, replace=True)
