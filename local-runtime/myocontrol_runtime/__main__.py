import argparse
from contextlib import redirect_stdout
import json
import sys
import threading

from .engine import Engine
from .acquisition.discovery import scan_sensors


def main():
    parser = argparse.ArgumentParser(description="MyoControl private stdio runtime")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--pretrained-dir")
    args = parser.parse_args()
    output = sys.stdout
    lock = threading.Lock()

    def write(value):
        line = json.dumps(value, allow_nan=False, separators=(",", ":"))
        with lock:
            output.write(line + "\n")
            output.flush()

    def emit(event, data):
        write({"event": event, "data": data})

    with redirect_stdout(sys.stderr):
        engine = Engine(args.data_dir, emit, pretrained_dir=args.pretrained_dir)

        def discover_sensors():
            engine.require_idle()
            return scan_sensors()

        commands = {
            "scan_sensors": discover_sensors,
            "status": engine.status,
            "start_capture": engine.start_capture,
            "start_live_recognition": engine.start_live_recognition,
            "start_live_recording": engine.start_live_recording,
            "stop_live_recording": engine.stop_live_recording,
            "list_recording_drafts": engine.list_recording_drafts,
            "save_recording_draft": engine.save_recording_draft,
            "discard_recording_draft": engine.discard_recording_draft,
            "start_replay": engine.start_replay,
            "stop": engine.stop,
            "pause": engine.pause,
            "resume": engine.resume,
            "recordings": engine.recordings,
            "import_recording": engine.import_recording,
            "export_recording": engine.store.export,
            "load_model": engine.load_model,
            "list_pretrained_models": engine.list_pretrained_models,
            "use_rest_reference": engine.use_rest_reference,
            "clear_rest_reference": engine.clear_rest_reference,
            "use_pretrained_model": engine.use_pretrained_model,
            "clear_model": engine.clear_model,
            "train_personal_model": engine.train_personal_model,
            "research_library": engine.research_library,
            "research_page": engine.research_page,
            "recording_page": engine.recording_page,
            "evaluate_research_model": engine.evaluate_research_model,
            "import_research_package": engine.import_research_package,
            "export_research_package": engine.export_research_package,
            "split_recording": engine.split_recording,
            "prepare_demo": engine.prepare_demo,
            "create_research_dataset": engine.create_research_dataset,
            "run_research": engine.run_research,
            "use_research_model": engine.use_research_model,
            "research_detail": engine.research_detail,
            "recording_detail": engine.recording_detail,
            "session_detail": engine.session_detail,
            "export_research_bundle": engine.export_research_bundle,
            "queue_research_upload": engine.queue_research_upload,
            "start_guided_calibration": engine.start_guided_calibration,
            "guided_calibration_status": engine.guided_calibration_status,
            "review_guided_repetition": engine.review_guided_repetition,
            "list_cloud_recordings": engine.list_cloud_recordings,
            "download_cloud_recording": engine.download_cloud_recording,
            "cloud_login": engine.cloud_login,
            "cloud_logout": engine.cloud_logout,
            "cloud_restore": lambda credentials: engine.sync.configure(credentials),
            "sync_status": engine.sync.status,
            "queue_upload": engine.queue_upload,
            "retry_sync": lambda: engine.sync.configure(engine.sync.credentials),
        }
        try:
            emit("ready", {"protocol": 1})
            for line in sys.stdin:
                request = None
                try:
                    if len(line) > 65536:
                        raise ValueError("Runtime command is too large")
                    request = json.loads(line)
                    if (
                        not isinstance(request, dict)
                        or not isinstance(request.get("id"), str)
                        or len(request["id"]) > 64
                    ):
                        raise ValueError("Invalid runtime request")
                    method = request.get("method")
                    if method == "shutdown":
                        engine.close()
                        write({"id": request["id"], "result": {"closed": True}})
                        break
                    if method not in commands or not isinstance(
                        request.get("params", {}), dict
                    ):
                        raise ValueError("Unknown runtime command")
                    result = commands[method](**request.get("params", {}))
                    write({"id": request["id"], "result": result})
                except (ValueError, TypeError, KeyError, OSError) as error:
                    write(
                        {
                            "id": (
                                request.get("id") if isinstance(request, dict) else None
                            ),
                            "error": {"message": str(error)[:300]},
                        }
                    )
                except Exception as error:
                    from .sync.client import CloudError

                    message = (
                        str(error)
                        if isinstance(error, CloudError)
                        else "Local operation failed; the recording remains on this device"
                    )
                    write(
                        {
                            "id": (
                                request.get("id") if isinstance(request, dict) else None
                            ),
                            "error": {"message": message[:300]},
                        }
                    )
        finally:
            engine.close()


if __name__ == "__main__":
    main()
