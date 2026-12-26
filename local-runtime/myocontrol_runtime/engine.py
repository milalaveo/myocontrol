from .four_channel import require_four_channel
import platform
import json
import threading
import time
import uuid

from .acquisition.bitalino_source import BitalinoSource
from .calibration.selection import summarize
from .recognition.selection import ModelSelection
from .recognition.classifier import Classifier
from .recognition.pretrained import PretrainedCatalog
from .signals import DEFAULT_CHANNELS, read_signal, signal_digest, validate_samples
from .storage.store import Store
from .sync.client import CloudClient, CloudError
from .sync.worker import SyncWorker
from .research.service import ResearchService
from .research.guided import GuidedCalibration


class Engine:
    def __init__(
        self, directory, emit, source_factory=BitalinoSource, pretrained_dir=None
    ):
        self.store = Store(directory)
        self.emit = emit
        self.source_factory = source_factory
        self.sync = SyncWorker(self.store, emit)
        self.research = ResearchService(self.store)
        self.research.registry.recover_interrupted()
        self.sync.research = self.research
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.thread = None
        self.rest_reference = None
        self.classifier = None
        self.live_recording_id = None
        self.live_recording_offset = 0
        self.live_context = None
        self.model_selection = ModelSelection(self.store.directory)
        self.pretrained = PretrainedCatalog(pretrained_dir)
        self.state = {
            "state": "idle",
            "mode": None,
            "recording_id": None,
            "sample_count": 0,
            "command": "neutral",
            "message": "Ready",
            "recognition": "No model selected",
            "recording_draft_id": None,
            "recording_active": False,
        }
        self.guided = GuidedCalibration(self)

        try:
            self.classifier = self.model_selection.restore()
            if self.classifier:
                self.research.register_model_artifact(
                    self.classifier.body, self.classifier.name
                )
                self.state["recognition"] = (
                    "Experimental normalized DB2 model restored; BITalino accuracy is unvalidated"
                    if self.classifier.experimental
                    else "Saved model loaded; input compatibility is checked at session start"
                )
        except Exception:
            self.state["recognition"] = (
                "Saved model could not be loaded. Import it again or use Clear model."
            )

    def status(self):
        with self.lock:
            guided = self.guided.status()
            state = dict(self.state)
            if (
                self.guided.active
                and guided
                and guided["status"] == "running"
                and state["state"] in {"idle", "failed"}
            ):
                state.update(
                    state="connecting", mode="calibration", message=guided["message"]
                )
            return {
                **state,
                "guided_session": guided,
                "model": self.classifier.summary() if self.classifier else None,
                "rest_reference": (
                    {
                        key: self.rest_reference[key]
                        for key in (
                            "id",
                            "recording_id",
                            "participant_key",
                            "setup_id",
                            "device",
                            "hand",
                            "windows",
                        )
                    }
                    if self.rest_reference
                    else None
                ),
                "cloud": self.sync.status(),
                "platform": platform.system(),
            }

    def publish(self, **values):
        with self.lock:
            self.state.update(values)
            status = self.status()
        self.emit("status", status)
        return status

    def require_idle(self):
        if self.guided.active and threading.current_thread() is not self.guided.thread:
            raise ValueError("Stop the guided calibration session first")
        if self.thread and self.thread.is_alive():
            raise ValueError("Stop the current session first")

    def import_recording(self, path, participant_key=None):
        self.require_idle()
        metadata, samples, body = read_signal(path, include_document=True)
        participant = participant_key or body.get("participant_key", "local-import")
        purpose, gesture = body.get("purpose", "research"), body.get("gesture")
        if gesture is not None and gesture not in {
            "rest",
            "fist",
            "finger_spread",
            "wrist_flexion",
            "wrist_extension",
        }:
            raise ValueError("Imported gesture is not in the supported vocabulary")
        terminal = body.get("status", "completed")
        if terminal not in {"completed", "stopped", "failed", "interrupted"}:
            raise ValueError("Only finalized recordings can be imported")
        digest = signal_digest(metadata, [samples])
        if body.get("original_sha256") and body["original_sha256"] != digest:
            original_metadata = {**metadata, "sample_rate_hz": body["sample_rate_hz"]}
            original_samples = body["samples"]
            original_digest = signal_digest(original_metadata, [original_samples])
            if body["original_sha256"] != original_digest:
                raise ValueError(
                    "Imported recording failed its original signal checksum"
                )
            metadata, samples, digest = (
                original_metadata,
                original_samples,
                original_digest,
            )
        identifier = None
        previous = None
        if body.get("recording_id") is not None:
            try:
                identifier = str(uuid.UUID(body["recording_id"]))
            except (ValueError, TypeError, AttributeError):
                raise ValueError("Invalid original recording identity") from None
            try:
                previous = self.store.get(identifier)
            except ValueError:
                previous = None
            if previous:
                if previous["is_draft"]:
                    raise ValueError(
                        "Save or discard the existing recording draft before importing its identity"
                    )
                if (
                    previous["sha256"] != digest
                    or previous["metadata"] != metadata
                    or previous["participant_key"] != participant
                    or previous["gesture"] != gesture
                    or previous["purpose"] != purpose
                    or previous["status"] != terminal
                ):
                    raise ValueError(
                        "Original recording identity conflicts with an existing local recording"
                    )
        segments = body.get("segments", [])
        if not isinstance(segments, list) or len(segments) > 10000:
            raise ValueError("Invalid recording annotation list")
        validated_segments = []
        last_end = 0
        for segment in segments:
            if not isinstance(segment, dict):
                raise ValueError("Invalid recording annotation")
            start, end = segment.get("start_sample"), segment.get("end_sample")
            if (
                type(start) is not int
                or type(end) is not int
                or start < last_end
                or end <= start
                or end > len(samples)
                or segment.get("gesture")
                not in {
                    "rest",
                    "fist",
                    "finger_spread",
                    "wrist_flexion",
                    "wrist_extension",
                }
            ):
                raise ValueError(
                    "Imported annotations must be ordered, disjoint and inside the recording"
                )
            validated_segments.append(
                {
                    key: segment[key]
                    for key in (
                        "gesture",
                        "start_sample",
                        "end_sample",
                        "role",
                        "repetition",
                    )
                    if key in segment
                }
            )
            last_end = end
        if (
            gesture is not None
            and validated_segments
            and (
                validated_segments[0]["start_sample"] != 0
                or validated_segments[-1]["end_sample"] != len(samples)
                or any(segment["gesture"] != gesture for segment in validated_segments)
                or any(
                    left["end_sample"] != right["start_sample"]
                    for left, right in zip(validated_segments, validated_segments[1:])
                )
            )
        ):
            raise ValueError(
                "Whole-recording gesture disagrees with its annotation intervals"
            )
        if body.get("session_id") is not None:
            try:
                uuid.UUID(body["session_id"])
            except (ValueError, TypeError, AttributeError):
                raise ValueError("Invalid source session identity") from None
        if previous:
            try:
                annotation = self.research.registry.get("annotations", identifier)
            except ValueError:
                annotation = {"segments": []}
            if (
                "segments" in body
                and validated_segments != annotation.get("segments", [])
            ) or (
                body.get("session_id") is not None
                and body["session_id"] != annotation.get("session_id")
            ):
                raise ValueError(
                    "Original recording annotations conflict with the saved identity"
                )
            return previous
        identifier = self.store.create(
            metadata, participant, purpose, gesture, recording_id=identifier
        )
        for start in range(0, len(samples), 1000):
            self.store.append(identifier, start, samples[start : start + 1000])
        row = self.store.finish(identifier, terminal, "Imported recording")
        if validated_segments or gesture:
            self.research.registry.put(
                "annotations",
                {
                    "id": identifier,
                    "original_recording_id": body.get(
                        "original_recording_id", body.get("recording_id", identifier)
                    ),
                    "original_participant_key": body.get(
                        "original_participant_key",
                        body.get("participant_key", participant),
                    ),
                    "segments": validated_segments
                    or [
                        {
                            "gesture": gesture,
                            "start_sample": 0,
                            "end_sample": len(samples),
                            "role": purpose,
                            "repetition": 1,
                        }
                    ],
                    **(
                        {"session_id": body["session_id"]}
                        if isinstance(body.get("session_id"), str)
                        else {}
                    ),
                },
            )
        self.emit("recordings", {})
        return row

    def load_model(self, path, name=None):
        self.require_idle()
        classifier = Classifier(path)
        self.research.register_model_artifact(classifier.body, name or classifier.name)
        self.classifier = self.model_selection.import_model(path, name=name)
        if self.rest_reference and self.classifier.requires_rest:
            self.classifier.set_rest(self.rest_reference["baseline"])
        self.publish(
            recognition=(
                "Experimental normalized DB2 model loaded; BITalino accuracy is unvalidated"
                if self.classifier.experimental
                else "Model loaded; input compatibility is checked at session start"
            )
        )
        self.emit("research", {})
        return self.classifier.summary()

    def clear_rest_reference(self):
        self.require_idle()
        self.rest_reference = None
        if self.classifier:
            self.classifier.rest_baseline = None
        self.publish()
        return {"rest_ready": False}

    def use_rest_reference(
        self, recording_id, participant_key, setup_id, address, hand="right"
    ):
        self.require_idle()
        from .recognition.rest import bind

        self.rest_reference = bind(
            self.research, recording_id, participant_key, setup_id, address, hand
        )
        if self.classifier:
            self.classifier.set_rest(self.rest_reference["baseline"])
        self.publish()
        return self.rest_reference

    def list_pretrained_models(self):
        return self.pretrained.list()

    def use_pretrained_model(self, catalog_id):
        self.require_idle()
        path, name = self.pretrained.select(self.research, catalog_id)
        return self.load_model(path, name=name)

    def train_personal_model(self, recording_ids):
        self.require_idle()
        from .calibration.training import train_personal

        path, assessment = train_personal(self.store, recording_ids)
        self.research.register_model_artifact(
            json.loads(path.read_text(encoding="utf-8")), path.name, local_training=True
        )
        self.load_model(path)
        return {"model": self.classifier.summary(), "assessment": assessment}

    def research_library(self):
        return self.research.library()

    def prepare_demo(self):
        raise ValueError(
            "Legacy demo sources are archived; train DB2 four-channel packages"
        )
        self.require_idle()
        library = self.research.prepare_demo()
        self.emit("recordings", {})
        self.emit("research", {})
        return library

    def create_research_dataset(
        self, name, calibration_recording_ids, test_recording_ids
    ):
        self.require_idle()
        dataset = self.research.create_dataset(
            name, calibration_recording_ids, test_recording_ids
        )
        self.emit("research", {})
        return dataset

    def run_research(
        self,
        dataset_id,
        condition="target_only",
        budget=1,
        name=None,
        family="lda",
        source_model_id=None,
    ):
        self.require_idle()
        if source_model_id:
            source = self.research.registry.get("models", source_model_id)
            if source["artifact"]["feature_config"].get("version") in {
                "time-domain-4ch-dc-common-rms-v1",
                "relative-log-rms-4ch-v1",
            }:
                from .research.db2_service import run

                result = run(
                    self.research,
                    dataset_id,
                    source_model_id,
                    condition,
                    budget,
                    name,
                    self.rest_reference,
                )
                self.emit("research", {})
                return result
        try:
            return self.research.run(
                dataset_id, condition, budget, name, family, source_model_id
            )
        finally:
            self.emit("research", {})

    def use_research_model(self, model_id):
        model = self.research.registry.get("models", model_id)
        return self.load_model(self.research.model_path(model_id), name=model["name"])

    def research_detail(self, collection, id):
        return self.research.registry.get(collection, id)

    def research_page(self, collection, limit=50, offset=0, search=""):
        page = self.research.registry.page(collection, limit, offset, search)
        if collection == "models":
            for model in page["items"]:
                model["source_model_eligible"] = self.research.source_eligible(model)
        return page

    def recording_page(self, limit=50, offset=0, search=""):
        page = self.store.page(limit, offset, search)
        for row in page["items"]:
            try:
                annotation = self.research.registry.get("annotations", row["id"])
                row["session_id"] = annotation.get("session_id")
                row["dataset_role"] = (
                    annotation.get("segments", [{}])[0].get("role")
                    if annotation.get("segments")
                    else None
                )
            except ValueError:
                row["session_id"], row["dataset_role"] = None, None
        return page

    def evaluate_research_model(self, dataset_id, model_id, name=None):
        self.require_idle()
        model = self.research.registry.get("models", model_id)
        if model["feature_contract"].get("version") in {
            "time-domain-4ch-dc-common-rms-v1",
            "relative-log-rms-4ch-v1",
        }:
            from .research.db2_service import evaluate_saved

            result = evaluate_saved(
                self.research, dataset_id, model_id, name, self.rest_reference
            )
            self.emit("research", {})
            return result
        try:
            return self.research.evaluate(dataset_id, model_id, name)
        finally:
            self.emit("research", {})

    def import_research_package(self, path):
        self.require_idle()
        model = self.research.import_package(path)
        self.emit("research", {})
        return model

    def export_research_package(self, model_id, path):
        return self.research.export_package(model_id, path)

    def split_recording(self, recording_id):
        self.require_idle()
        rows = self.research.split_recording(recording_id)
        self.emit("recordings", {})
        return {"recordings": rows}

    def recording_detail(self, recording_id, max_points=1000):
        return self.research.recording_detail(recording_id, max_points)

    def session_detail(self, session_id, max_points_per_recording=250):
        return self.research.session_detail(session_id, max_points_per_recording)

    def export_research_bundle(self, identifier):
        return self.research.export_bundle(identifier)

    def queue_research_upload(self, identifier):
        credentials = self.sync.credentials
        if not credentials:
            raise ValueError(
                "Sign in to bind this publication to your operator account"
            )
        bundle = self.research.export_bundle(identifier)
        if any(
            m.get("artifact", {}).get("feature_config", {}).get("version")
            in {"relative-log-rms-4ch-v1", "time-domain-4ch-dc-common-rms-v1"}
            for m in bundle.get("models", [])
        ):
            raise ValueError(
                "DB2 four-channel packages are local-only; server publication contract is not supported"
            )
        # Queue the evaluation run, which includes all fitting and parent dependencies.
        run_id = (
            bundle["results"][0]["run_id"]
            if bundle["results"]
            else bundle["publication_id"]
        )
        self.research.registry.queue_publication(run_id, credentials["operator_id"])
        self.sync.wake.set()
        return self.sync.status()

    def start_guided_calibration(
        self,
        address,
        participant_key,
        budget=1,
        test_repetitions=2,
        channels=None,
        duration_seconds=6,
        rest_seconds=3,
        prepare_seconds=3,
        placement_note="",
        review_each_repetition=False,
        test_only=False,
    ):
        return self.guided.start(
            address,
            participant_key,
            budget,
            test_repetitions,
            channels,
            duration_seconds,
            rest_seconds,
            prepare_seconds,
            placement_note,
            review_each_repetition=review_each_repetition,
            test_only=test_only,
        )

    def review_guided_repetition(self, recording_id, action):
        return self.guided.review(recording_id, action)

    def guided_calibration_status(self):
        return self.guided.status()

    def list_cloud_recordings(self, offset=0):
        from .sync.library import CloudLibrary

        self.require_idle()
        if not self.sync.credentials:
            raise ValueError("Sign in to browse workspace recordings")
        return CloudLibrary(self.store, self.research).list(
            self.sync.credentials, offset
        )

    def download_cloud_recording(self, recording_id):
        from .sync.library import CloudLibrary

        self.require_idle()
        if not self.sync.credentials:
            raise ValueError("Sign in to download a workspace recording")
        result = CloudLibrary(self.store, self.research).download(
            self.sync.credentials, recording_id
        )
        self.emit("recordings", {})
        return result

    def clear_model(self):
        self.require_idle()
        self.model_selection.clear()
        self.classifier = None
        return self.publish(command="neutral", recognition="No model selected")

    def prepare_recognition(self, metadata):
        if self.classifier:
            try:
                self.classifier.prepare(metadata)
                if self.classifier.experimental:
                    return True, (
                        "Experimental normalized DB2 model; BITalino accuracy is unvalidated"
                    )
                return True, "Compatible feature contract"
            except ValueError as error:
                return False, str(error)
        return False, "No model selected"

    def start_capture(
        self,
        address,
        participant_key,
        sample_rate_hz=1000,
        channels=None,
        duration_seconds=10,
        purpose="research",
        gesture=None,
        draft=True,
    ):
        return self._start_device_session(
            address,
            participant_key,
            sample_rate_hz,
            channels,
            duration_seconds,
            purpose,
            gesture,
            draft=draft,
            live=False,
        )

    def start_live_recognition(
        self,
        address,
        participant_key,
        sample_rate_hz=1000,
        channels=None,
        duration_seconds=None,
    ):
        return self._start_device_session(
            address,
            participant_key,
            sample_rate_hz,
            channels,
            duration_seconds,
            "research",
            None,
            draft=False,
            live=True,
        )

    def _start_device_session(
        self,
        address,
        participant_key,
        sample_rate_hz,
        channels,
        duration_seconds,
        purpose,
        gesture,
        *,
        draft,
        live
    ):
        self.require_idle()
        if type(draft) is not bool:
            raise ValueError("Draft flag must be boolean")
        if (
            not isinstance(participant_key, str)
            or not 1 <= len(participant_key.strip()) <= 100
        ):
            raise ValueError("Enter a participant pseudonym (1-100 characters)")
        channels = list(DEFAULT_CHANNELS) if channels is None else channels
        if not (live and duration_seconds is None) and (
            type(duration_seconds) not in {int, float}
            or not 1 <= duration_seconds <= 1800
        ):
            raise ValueError(
                "Session duration must be 1-1800 seconds, or omitted for live recognition"
            )
        require_four_channel(
            dict(
                sample_rate_hz=sample_rate_hz,
                channel_map=channels,
                units="ADC counts",
                source_kind="device",
            )
        )
        source = self.source_factory(address, sample_rate_hz, channels)
        metadata = {
            "sample_rate_hz": float(sample_rate_hz),
            "channel_map": source.channels,
            "source_kind": "device",
            "source_name": "BITalino",
            "source_version": "bitalino-python-1.2.6",
            "units": "ADC counts",
        }
        if live and self.classifier and self.classifier.requires_rest:
            reference = self.rest_reference
            if (
                not reference
                or reference["participant_key"] != participant_key
                or reference["device"] != address.strip()
            ):
                self.classifier.rest_baseline = None
                raise ValueError(
                    "Bind a fresh separate rest reference for this participant and device/setup"
                )
            self.classifier.set_rest(reference["baseline"])
        if live:
            compatible, message = self.prepare_recognition(metadata)
            if not compatible:
                raise ValueError(
                    "Live recognition requires a compatible selected model: " + message
                )
        identifier = (
            None
            if live
            else self.store.create(
                metadata, participant_key, purpose, gesture, draft=draft
            )
        )
        with self.lock:
            self.live_context = (
                {"metadata": metadata, "participant_key": participant_key.strip()}
                if live
                else None
            )
            self.live_recording_id = None
            self.live_recording_offset = 0
        self.stop_event.clear()
        self.pause_event.clear()
        self.publish(
            state="connecting",
            mode="live" if live else "capture",
            recording_id=identifier,
            recording_draft_id=identifier if draft else None,
            recording_active=identifier is not None,
            sample_count=0,
            command="neutral",
            message="Connecting to BITalino",
            metadata=metadata,
        )
        self.thread = threading.Thread(
            target=self.capture,
            args=(source, identifier, metadata, duration_seconds, live),
            name="live-recognition" if live else "acquisition",
            daemon=True,
        )
        self.thread.start()
        return self.status()

    def start_live_recording(self):
        with self.lock:
            if (
                self.state["mode"] != "live"
                or self.state["state"] != "running"
                or self.stop_event.is_set()
                or not self.live_context
            ):
                raise ValueError("Start live recognition before recording its signals")
            if self.live_recording_id is not None:
                raise ValueError("Live session recording is already active")
            identifier = self.store.create(
                self.live_context["metadata"],
                self.live_context["participant_key"],
                draft=True,
            )
            self.live_recording_id, self.live_recording_offset = identifier, 0
            self.state.update(
                recording_id=identifier,
                recording_draft_id=identifier,
                recording_active=True,
            )
        self.emit("status", self.status())
        self.emit("drafts", {})
        return {"recording_id": identifier}

    def _finish_live_recording(self, status, reason, require_active=False):
        with self.lock:
            identifier = self.live_recording_id
            if identifier is None:
                if require_active:
                    raise ValueError("No live session recording is active")
                return None
            self.live_recording_id = None
            self.live_recording_offset = 0
            self.state.update(
                recording_id=None, recording_draft_id=identifier, recording_active=False
            )
        row = self.store.finish(identifier, status, reason)
        self.emit("drafts", {})
        self.emit("status", self.status())
        return row

    def stop_live_recording(self):
        return self._finish_live_recording(
            "stopped",
            "Operator stopped live session recording; recognition continues",
            require_active=True,
        )

    def list_recording_drafts(self, limit=50, offset=0):
        return self.store.drafts(limit, offset)

    def save_recording_draft(self, recording_id, name=None):
        row = self.store.save_draft(recording_id, name)
        with self.lock:
            if (
                self.state["recording_draft_id"] == recording_id
                and not self.state["recording_active"]
            ):
                self.state["recording_draft_id"] = None
        self.emit("status", self.status())
        self.emit("drafts", {})
        self.emit("recordings", {})
        return row

    def discard_recording_draft(self, recording_id):
        result = self.store.discard_draft(recording_id)
        with self.lock:
            if (
                self.state["recording_draft_id"] == recording_id
                and not self.state["recording_active"]
            ):
                self.state["recording_draft_id"] = None
                if self.state["recording_id"] == recording_id:
                    self.state["recording_id"] = None
        self.emit("status", self.status())
        self.emit("drafts", {})
        return result

    def preview(self, identifier, start, metadata, samples, recognition):
        stride = max(1, len(samples) // 100)
        self.emit(
            "signal",
            {
                "recording_id": identifier,
                "start_sample": start,
                "sample_stride": stride,
                "sample_rate_hz": metadata["sample_rate_hz"],
                "channel_map": metadata["channel_map"],
                "samples": samples[::stride],
                "sample_count": start + len(samples),
            },
        )
        if (
            recognition
            and not self.stop_event.is_set()
            and not self.pause_event.is_set()
        ):
            for prediction in self.classifier.feed(samples):
                if self.stop_event.is_set() or self.pause_event.is_set():
                    break
                self.emit("prediction", {"recording_id": identifier, **prediction})

    def capture(self, source, identifier, metadata, duration, live=False):
        status, reason = "completed", "Requested duration completed"
        offset = 0
        try:
            source.open()
            recognition, message = (
                self.prepare_recognition(metadata)
                if live
                else (False, "Signal recording only")
            )
            if live and not recognition:
                raise ValueError(message)
            self.publish(
                state="running",
                message=(
                    "Live recognition from BITalino"
                    if live
                    else "Recording signals from BITalino"
                ),
                recognition=message,
            )
            target_count = (
                None
                if duration is None
                else round(duration * metadata["sample_rate_hz"])
            )
            while not self.stop_event.is_set() and (
                target_count is None or offset < target_count
            ):
                samples = validate_samples(source.read(), len(metadata["channel_map"]))
                if target_count is not None:
                    samples = samples[: target_count - offset]
                event_identifier = identifier
                if live:
                    with self.lock:
                        event_identifier = self.live_recording_id
                        if event_identifier is not None:
                            self.store.append(
                                event_identifier, self.live_recording_offset, samples
                            )
                            self.live_recording_offset += len(samples)
                else:
                    self.store.append(identifier, offset, samples)
                # Preview sample indices always describe the acquisition stream clock;
                # saved live snippets have independent clocks beginning at zero.
                self.preview(
                    None if live else event_identifier,
                    offset,
                    metadata,
                    samples,
                    recognition,
                )
                offset += len(samples)
                with self.lock:
                    self.state["sample_count"] = offset
            if self.stop_event.is_set():
                status, reason = "stopped", "Operator stopped acquisition"
        except Exception as error:
            status, reason = "failed", str(error)[:300]
        finally:
            try:
                source.close()
            except Exception:
                status, reason = (
                    "failed",
                    "Device could not be closed cleanly; reconnect explicitly",
                )
            try:
                if live:
                    self._finish_live_recording(status, reason)
                else:
                    self.store.finish(identifier, status, reason)
            except Exception:
                status, reason = (
                    "failed",
                    "Local storage could not finalize the recording; restart to recover stored samples",
                )
            with self.lock:
                self.live_context = None
            self.publish(
                state="failed" if status == "failed" else "idle",
                command="neutral",
                message=reason,
                sample_count=offset,
                recording_active=False,
            )
            self.emit("drafts", {})
            self.emit("recordings", {})

    def start_replay(self, recording_id):
        self.require_idle()
        row = self.store.require_saved(recording_id)
        require_four_channel(row["metadata"])
        if self.classifier and self.classifier.requires_rest:
            if (
                not self.rest_reference
                or self.rest_reference["participant_key"] != row["participant_key"]
            ):
                raise ValueError(
                    "Bind a compatible separate rest reference before replay"
                )
            self.classifier.set_rest(self.rest_reference["baseline"])
        if not row["sample_count"]:
            raise ValueError("The recording contains no samples")
        self.stop_event.clear()
        self.pause_event.clear()
        recognition, message = self.prepare_recognition(row["metadata"])
        self.publish(
            state="running",
            mode="replay",
            recording_id=recording_id,
            recording_active=False,
            recording_draft_id=None,
            sample_count=0,
            command="neutral",
            message="Replaying local recording",
            metadata=row["metadata"],
            recognition=message,
        )
        self.thread = threading.Thread(
            target=self.replay,
            args=(row, recognition),
            name="recording-replay",
            daemon=True,
        )
        self.thread.start()
        return self.status()

    def replay(self, row, recognition):
        require_four_channel(row["metadata"])
        offset = 0
        step = max(1, round(row["metadata"]["sample_rate_hz"] / 10))
        try:
            for chunk in self.store.chunks(row["id"]):
                for start in range(0, len(chunk), step):
                    while self.pause_event.is_set() and not self.stop_event.is_set():
                        self.stop_event.wait(0.05)
                    if self.stop_event.is_set():
                        return
                    samples = chunk[start : start + step]
                    self.preview(
                        row["id"], offset, row["metadata"], samples, recognition
                    )
                    offset += len(samples)
                    with self.lock:
                        self.state["sample_count"] = offset
                    if self.stop_event.wait(
                        len(samples) / row["metadata"]["sample_rate_hz"]
                    ):
                        return
        except Exception as error:
            self.publish(state="failed", command="neutral", message=str(error)[:300])
            return
        finally:
            if self.state["state"] != "failed":
                self.publish(
                    state="idle",
                    command="neutral",
                    message=(
                        "Replay stopped"
                        if self.stop_event.is_set()
                        else "Replay completed"
                    ),
                    sample_count=offset,
                )

    def stop(self):
        with self.lock:
            self.guided.cancelled.set()
            self.stop_event.set()
            self.pause_event.clear()
        if self.thread and self.thread.is_alive():
            self.publish(
                state="stopping", command="neutral", message="Stopping local session"
            )
            self.thread.join(4)
        if self.guided.active and threading.current_thread() is not self.guided.thread:
            self.guided.thread.join(4)
        return self.status()

    def pause(self):
        if self.state["mode"] != "replay" or self.state["state"] != "running":
            raise ValueError("Only running replay can be paused")
        self.pause_event.set()
        return self.publish(state="paused", command="neutral", message="Replay paused")

    def resume(self):
        if self.state["state"] != "paused":
            raise ValueError("Replay is not paused")
        self.pause_event.clear()
        return self.publish(state="running", message="Replaying local recording")

    def recordings(self):
        rows = self.store.list()
        for row in rows:
            try:
                annotation = self.research.registry.get("annotations", row["id"])
                row["session_id"] = annotation.get("session_id")
                row["dataset_role"] = (
                    annotation.get("segments", [{}])[0].get("role")
                    if annotation.get("segments")
                    else None
                )
            except ValueError:
                row["session_id"], row["dataset_role"] = None, None
        return {"items": rows, "calibration": summarize(rows)}

    def cloud_login(self, base, email, password):
        if (
            not isinstance(email, str)
            or not 3 <= len(email) <= 320
            or not isinstance(password, str)
            or not 1 <= len(password) <= 1024
        ):
            raise ValueError("Enter a valid email and password")
        web = CloudClient(base)
        access = web.call(
            "POST", "/auth/v1/sessions", {"email": email, "password": password}
        )
        web.token = access["access_token"]
        try:
            issued = web.call(
                "POST",
                "/auth/v1/clients",
                {
                    "kind": "desktop",
                    "name": "MyoControl Desktop",
                    "platform": platform.system() + "-" + platform.machine(),
                },
            )
        finally:
            try:
                web.call("DELETE", "/auth/v1/sessions/current")
            except CloudError:
                pass
        credentials = {
            "base": base,
            "token": issued["access_token"],
            "operator_id": access["operator"]["id"],
            "display_name": access["operator"]["display_name"],
            "client_id": issued["client_id"],
            "expires_at": issued["expires_at"],
        }
        self.sync.configure(credentials)
        self.emit("cloud", {"state": "connected"})
        return credentials

    def cloud_logout(self):
        credentials = self.sync.credentials
        if credentials:
            try:
                CloudClient(credentials["base"], credentials["token"]).call(
                    "DELETE", "/auth/v1/sessions/current"
                )
            except CloudError as error:
                if error.status != 401:
                    raise
        self.sync.configure(None)
        self.emit("cloud", {"state": "disconnected"})
        return {"connected": False}

    def queue_upload(self, recording_id):
        from .sync.library import CloudLibrary

        credentials = self.sync.credentials
        if not credentials:
            raise ValueError("Sign in to bind this upload to your operator account")
        if CloudLibrary(self.store, self.research).is_downloaded(
            credentials["operator_id"], recording_id
        ):
            return self.sync.status()
        self.store.queue(recording_id, credentials["operator_id"])
        self.sync.wake.set()
        return self.sync.status()

    def close(self):
        self.stop()
        self.sync.close()
