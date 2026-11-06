"""Offline model-error report; does not open MANUS or a serial port."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np


def summary(values):
    if not values:
        return None
    a = np.asarray(values, dtype=float)
    return {"count": len(values), "median": float(np.median(a)),
            "p95": float(np.percentile(a, 95)), "max": float(a.max())}


def session_header(path):
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                value = json.loads(line)
                return value if value.get("event") == "session" else None
    return None


def latest_control_csv(root):
    files = [path for path in (Path(root)/"logs").glob("right_constrained_*.csv")
             if not path.name.endswith("_feedback_trace.csv")]
    if not files:
        raise ValueError("No right_constrained_*.csv control logs found")
    return max(files, key=lambda path: path.stat().st_mtime_ns)


def analyze(csv_path, root, sender_path=None):
    """Return statistics for exact source packet matches in following phase."""
    from fixed_retarget_constrained import HandModel

    csv_path, root = Path(csv_path), Path(root)
    metadata = json.loads(csv_path.with_suffix(".json").read_text(encoding="utf-8-sig"))
    session = metadata["source_session"]
    candidates = [Path(sender_path)] if sender_path else list((root/"logs").glob("constrained_sender_*.jsonl"))
    matches = []
    for path in candidates:
        header = session_header(path)
        if header and header.get("session") == session:
            matches.append((path, header))
    if len(matches) != 1:
        raise ValueError(f"Need exactly one matching sender session {session}; found {len(matches)}")
    sender_path, header = matches[0]
    if header.get("config_fingerprint") != metadata["config_fingerprint"]:
        raise ValueError("Sender and receiver config fingerprints differ; refusing model comparison")
    model_path = root/metadata["thumb_ik"]["model_file"]
    model_bytes = model_path.read_bytes()
    model_hash = hashlib.sha256(model_bytes).hexdigest()
    if header.get("model_sha256") != model_hash:
        raise ValueError("Current model differs from sender model hash; use the recording's exact model")
    model = HandModel(json.loads(model_bytes))
    solutions = {}
    skipped_partial_lines = 0
    with sender_path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                skipped_partial_lines += 1
                continue
            if item.get("event") == "solution" and item.get("packet_sent") is True:
                sequence = item.get("packet_seq")
                if type(sequence) is not int or sequence <= 0:
                    raise ValueError("Invalid sender packet sequence")
                if sequence in solutions:
                    raise ValueError(f"Duplicate sender packet sequence {sequence}")
                solutions[sequence] = item
    all_rows = following = unmatched = 0
    errors, sender_fits, gaps = [], [], []
    unique_packets = set()
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"phase", "input_seq"} | {f"J{i}_target" for i in range(1, 12)}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("CSV lacks phase/input_seq/target columns; use the constrained controller log")
        for row in reader:
            all_rows += 1
            if row["phase"] != "following":
                continue
            following += 1
            sequence = int(row["input_seq"])
            item = solutions.get(sequence)
            if item is None:
                unmatched += 1
                continue
            q = np.deg2rad([float(row[f"J{i}_target"]) for i in range(1, 12)])
            target = np.asarray(item["target_m"], dtype=float)
            fit = float(item["fit_error_mm"])
            if target.shape != (3,) or not np.isfinite(q).all() or not np.isfinite(target).all() or not np.isfinite(fit) or fit < 0:
                raise ValueError(f"Invalid geometry in matched packet {sequence}")
            tips, _ = model.tips(q)
            errors.append(float(np.linalg.norm(tips["thumb"]-target)*1000))
            sender_fits.append(fit)
            finger = item.get("pinch_finger")
            if finger in ("index", "middle", "ring"):
                gaps.append(float(np.linalg.norm(tips["thumb"]-tips[finger])*1000))
            unique_packets.add(sequence)
    return {
        "csv": str(csv_path), "sender_log": str(sender_path), "source_session": session,
        "config_fingerprint": metadata["config_fingerprint"], "model_sha256": model_hash,
        "semantics": "MODEL ESTIMATES ONLY, not physical fingertip error. Exact packet match; following phase only. Command FK uses all 11 post-smoothing/slew target angles.",
        "rows_total": all_rows, "following_rows": following,
        "matched_rows": len(errors), "unmatched_following_rows": unmatched,
        "matched_unique_source_packets": len(unique_packets), "sender_unparseable_lines": skipped_partial_lines,
        "commanded_tip_error_mm": summary(errors),
        "sender_ik_fit_mm_on_matched_rows": summary(sender_fits),
        "commanded_thumb_to_selected_finger_gap_mm": summary(gaps),
        "gap_note": "Center/landmark distance in model, not surface clearance; includes free-motion rows and configured pinch gap. Repeated source packets count once per receiver row."
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--sender", type=Path)
    args = parser.parse_args()
    csv_path = args.csv
    try:
        if csv_path is None:
            csv_path = latest_control_csv(args.project)
        result = analyze(csv_path, args.project, args.sender)
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit("REPORT NOT COMPUTED: " + str(error)) from error
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
