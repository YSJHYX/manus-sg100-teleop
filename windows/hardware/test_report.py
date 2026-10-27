"""Synthetic report fixtures; no SDK, serial or glove required."""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

import numpy as np

from fixed_retarget_constrained import HandModel
from report_constrained import analyze, latest_control_csv


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root/"logs").mkdir()
        (root/"model").mkdir()
        model_path = root/"model/right_native.json"
        shutil.copyfile(Path(__file__).parent/"model/right_native.json", model_path)
        model = HandModel(json.loads(model_path.read_text()))
        q_deg = [50, -80, 15]+[0]*8
        tip = model.tips(np.deg2rad(q_deg))[0]["thumb"]
        metadata = {"source_session": "testsession", "config_fingerprint": "profile",
                    "thumb_ik": {"model_file": "model/right_native.json"}}
        csv_path = root/"logs/right_constrained_1.csv"
        csv_path.with_suffix(".json").write_text(json.dumps(metadata))
        header = {"event": "session", "session": "testsession", "config_fingerprint": "profile",
                  "model_sha256": hashlib.sha256(model_path.read_bytes()).hexdigest()}
        solution = {"event": "solution", "packet_sent": True, "packet_seq": 1,
                    "target_m": (tip+np.array([.005, 0, 0])).tolist(),
                    "fit_error_mm": .2, "pinch_finger": "index"}
        sender = root/"logs/constrained_sender_1.jsonl"

        def write_sender():
            sender.write_text(json.dumps(header)+"\n"+json.dumps(solution)+"\n")

        write_sender()
        with csv_path.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["phase", "input_seq"]+[f"J{i}_target" for i in range(1, 12)])
            for phase, seq in [("startup_hold", 1), ("j2_baseline", 1), ("following", 1), ("following", 2)]:
                writer.writerow([phase, seq]+q_deg)
        trace = root/"logs/right_constrained_1_feedback_trace.csv"
        trace.write_text("feedback_seq,callback_wall_s\n")
        os.utime(trace, ns=(csv_path.stat().st_mtime_ns+1_000_000,)*2)
        assert latest_control_csv(root) == csv_path
        result = analyze(csv_path, root)
        assert result["following_rows"] == 2 and result["matched_rows"] == 1
        assert result["unmatched_following_rows"] == 1
        assert abs(result["commanded_tip_error_mm"]["median"]-5) < 1e-8
        for field in ("config_fingerprint", "model_sha256"):
            original = header[field]
            header[field] = "wrong"
            write_sender()
            try:
                analyze(csv_path, root)
            except ValueError:
                pass
            else:
                raise AssertionError(f"Accepted mismatched {field}")
            header[field] = original
        write_sender()
        sender.write_text(sender.read_text()+"{partial")
        assert analyze(csv_path, root)["sender_unparseable_lines"] == 1
        csv_path.unlink()
        try:
            latest_control_csv(root)
        except ValueError:
            pass
        else:
            raise AssertionError("Feedback trace selected as control log")
    print("PASS: report selection excludes feedback trace; phase/packet matching; 5mm FK; fingerprints/model hash; partial-line count")


if __name__ == "__main__":
    main()
