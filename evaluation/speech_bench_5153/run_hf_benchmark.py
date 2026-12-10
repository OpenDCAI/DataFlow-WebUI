"""Download a current HF benchmark subset, run the speech pipeline, and report CER/WER."""

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sys
import tarfile


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SCHEMA = "source-asr-reference-v1"
POLICIES = {
    **{name: ("full_audio", "preserve") for name in (
        "aishell1", "childmandarin_test", "kespeech_mandarin", "kespeech_dialect",
        "librispeech_test-clean", "librispeech_test-other",
    )},
    **{name: ("full_audio", "pauses") for name in (
        "aishell4", "magicdata_ramc", "seniortalk_test",
    )},
    **{name: ("target", "pauses") for name in (
        "alimeeting_near", "ami_official_test",
    )},
}
SCORE_FIELDS = ("substitutions", "deletions", "insertions", "errors", "reference_units")


def read_jsonl(path):
    with Path(path).open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at {path}:{line_number}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"Expected a JSON object at {path}:{line_number}")
            yield row


def write_jsonl(path, rows):
    content = "".join(
        json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows
    )
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(content)


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_relative(value, label):
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError(f"Invalid {label} path")
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise ValueError(f"Unsafe {label} path")
    return path


def validate_release(record):
    if record.get("schema_version") != SCHEMA:
        raise ValueError(f"Expected current HF schema {SCHEMA}")

    for field in ("record_id", "unit_id", "dataset", "language", "config_id"):
        if not isinstance(record.get(field), str) or not record[field]:
            raise ValueError(f"Missing or invalid {field} in HF benchmark record")

    audio = record.get("audio")
    preprocessing = record.get("preprocessing")
    if not isinstance(audio, dict) or not isinstance(preprocessing, dict):
        raise ValueError("HF record must contain audio and preprocessing objects")
    if not isinstance(audio.get("audio_id"), str) or not audio["audio_id"]:
        raise ValueError("Missing audio_id in HF benchmark record")
    audio_path = safe_relative(audio.get("path"), "audio")
    if (type(audio.get("frames")) is not int or audio["frames"] <= 0
            or type(audio.get("sample_rate")) is not int or audio["sample_rate"] <= 0
            or type(audio.get("channels")) is not int or audio["channels"] <= 0):
        raise ValueError("Invalid audio dimensions in HF benchmark record")
    if not isinstance(audio.get("sha256"), str) or len(audio["sha256"]) != 64:
        raise ValueError("Invalid audio SHA-256 in HF benchmark record")
    try:
        bytes.fromhex(audio["sha256"])
    except ValueError as exc:
        raise ValueError("Audio SHA-256 must be hexadecimal") from exc
    if (preprocessing.get("source_start_sample") != 0
            or preprocessing.get("source_end_sample") != audio["frames"]):
        raise ValueError("Only complete source audio files are supported")
    if (preprocessing.get("normalized_sample_rate") != 16000
            or preprocessing.get("source_sample_rate") != audio["sample_rate"]):
        raise ValueError("Unsupported audio sample-rate metadata")
    if type(preprocessing.get("normalized_frames")) is not int:
        raise ValueError("Missing normalized frame count")
    if not isinstance(preprocessing.get("normalized_wav_sha256"), str):
        raise ValueError("Missing normalized audio SHA-256")
    if record.get("time_base", {}).get("samples") != "normalized_input_16k":
        raise ValueError("Unsupported benchmark sample time base")
    if not isinstance(record.get("references"), list):
        raise ValueError("HF record must contain a references list")
    if any(not isinstance(reference, dict) for reference in record["references"]):
        raise ValueError("Every reference must be a JSON object")
    return record, audio_path


def select_records(asr_path, dataset, record_ids=None, limit=None):
    if dataset not in POLICIES:
        raise ValueError(f"No benchmark input policy is defined for dataset {dataset!r}")

    requested = set(record_ids or [])
    selected = []
    seen_ids = set()
    available_ids = set()
    for record in read_jsonl(asr_path):
        if record.get("dataset") != dataset:
            continue
        record, _ = validate_release(record)
        record_id = record["record_id"]
        if record_id in seen_ids:
            raise ValueError(f"Duplicate record_id in HF manifest: {record_id}")
        seen_ids.add(record_id)
        available_ids.add(record_id)
        if not requested or record_id in requested:
            selected.append(record)

    missing = requested - available_ids
    if missing:
        raise ValueError(f"Requested record_id not found: {sorted(missing)}")
    if limit is not None:
        selected = selected[:limit]
    if not selected:
        raise ValueError("No benchmark records match the selected dataset and IDs")
    if requested and len(selected) != len(requested):
        raise ValueError("Not every requested record_id was selected")

    languages = {record["language"] for record in selected}
    if len(languages) != 1:
        raise ValueError("Select records in one language per pipeline run")
    return selected, languages.pop()


def find_archives(index_path, records):
    audio_ids = {record["audio"]["audio_id"] for record in records}
    locations = {}
    for row in read_jsonl(index_path):
        audio_id = row.get("audio_id")
        if audio_id not in audio_ids:
            continue
        if audio_id in locations:
            raise ValueError(f"Duplicate audio_id in archive index: {audio_id}")
        locations[audio_id] = {
            "archive": str(safe_relative(row.get("archive"), "archive")),
            "member_path": str(safe_relative(row.get("member_path"), "archive member")),
        }

    missing = audio_ids - locations.keys()
    if missing:
        raise ValueError(f"Archive index is missing {len(missing)} selected audio item(s)")
    for record in records:
        if record["audio"]["path"] != locations[record["audio"]["audio_id"]]["member_path"]:
            raise ValueError("HF ASR manifest path disagrees with archive index")
    return locations


def download_metadata(repo_id, revision, filename, cache_dir):
    from huggingface_hub import hf_hub_download

    safe_relative(filename, "metadata")
    downloaded = hf_hub_download(
        repo_id=repo_id,
        filename=filename,
        repo_type="dataset",
        revision=revision,
        cache_dir=str(cache_dir),
    )
    return Path(downloaded)


def extract_audio(records, locations, run_dir, repo_id=None, revision=None,
                  local_package_root=None):
    if local_package_root is None:
        from huggingface_hub import hf_hub_download
    audio_root = run_dir / "audio_root"
    audio_root.mkdir(parents=True, exist_ok=True)
    archive_members = defaultdict(list)
    for record in records:
        location = locations[record["audio"]["audio_id"]]
        archive_members[location["archive"]].append((record, location["member_path"]))

    for archive_name, members in archive_members.items():
        if local_package_root is not None:
            package_root = Path(local_package_root).resolve()
            archive_file = package_root.joinpath(*safe_relative(archive_name, "archive").parts)
            if not archive_file.resolve().is_relative_to(package_root):
                raise ValueError("Local archive path escapes the package directory")
            if not archive_file.is_file():
                raise FileNotFoundError(archive_file)
        else:
            archive_file = hf_hub_download(
                repo_id=repo_id,
                filename=archive_name,
                repo_type="dataset",
                revision=revision,
                cache_dir=str(run_dir / "hf_cache"),
            )
        with tarfile.open(archive_file, mode="r:*") as archive:
            for record, member_name in members:
                try:
                    member = archive.getmember(member_name)
                except KeyError as exc:
                    raise ValueError(f"Audio member not found in archive: {member_name}") from exc
                if not member.isfile():
                    raise ValueError(f"Archive member is not a regular file: {member_name}")

                member_path = safe_relative(member_name, "archive member")
                destination = audio_root.joinpath(*member_path.parts)
                if not destination.resolve().is_relative_to(audio_root.resolve()):
                    raise ValueError("Archive member escapes the extraction directory")
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    raise FileExistsError(f"Refusing to overwrite extracted audio: {destination}")

                source = archive.extractfile(member)
                if source is None:
                    raise ValueError(f"Cannot read archive member: {member_name}")
                digest = hashlib.sha256()
                with source, destination.open("xb") as output:
                    for chunk in iter(lambda: source.read(4 * 1024 * 1024), b""):
                        output.write(chunk)
                        digest.update(chunk)
                if digest.hexdigest() != record["audio"]["sha256"]:
                    destination.unlink()
                    raise ValueError(f"Audio SHA-256 mismatch: {member_name}")
    return audio_root


def make_pipeline_record(record, audio_path, split):
    record, _ = validate_release(record)
    dataset = record["dataset"]
    scope, segmentation = POLICIES[dataset]
    audio = record["audio"]
    preprocessing = record["preprocessing"]

    channel_operation = preprocessing.get("channel_operation")
    channel_index = preprocessing.get("channel_index")
    if channel_operation == "mono" and audio["channels"] == 1:
        channel_config = {"mode": "select", "indices": [0]}
    elif (channel_operation == "select_channel" and type(channel_index) is int
            and 0 <= channel_index < audio["channels"]):
        channel_config = {"mode": "select", "indices": [channel_index]}
    elif channel_operation == "ffmpeg_downmix":
        channel_config = {"mode": "mix", "indices": None}
    else:
        raise ValueError(f"Unsupported channel metadata: {channel_operation}/{channel_index}")

    references = []
    reference_ids = set()
    for reference in record["references"]:
        reference_id = reference.get("reference_id")
        start = reference.get("start_sample")
        end = reference.get("end_sample")
        text = reference.get("text")
        if not isinstance(reference_id, str) or not reference_id or reference_id in reference_ids:
            raise ValueError("Reference IDs must be unique nonempty strings")
        if (type(start) is not int or type(end) is not int
                or not 0 <= start < end <= preprocessing["normalized_frames"]):
            raise ValueError(f"Invalid reference interval: {reference_id}")
        if not isinstance(text, str):
            raise ValueError(f"Invalid reference text: {reference_id}")
        reference_ids.add(reference_id)
        references.append({
            "reference_id": reference_id,
            "start_seconds": start / 16000,
            "end_seconds": end / 16000,
            "text": text,
        })

    source_record = {
        "dataset": dataset,
        "recording_id": record["record_id"],
        "delivery_record_id": record["record_id"],
        "delivery_config_id": record["config_id"],
        "unit_id": record["unit_id"],
        "language": record["language"],
        "split": split,
        "audio_path": str(Path(audio_path).resolve()),
        "channel_config": channel_config,
        "recognition_scope": {"mode": scope},
        "segmentation": segmentation,
        "evaluation": "reference",
        "references": references,
        "scene": record.get("scene"),
        "reference_origin": record.get("reference_origin"),
    }
    return {"source_record": source_record}


def build_pipeline_input(records, audio_root, split, output_path):
    rows = []
    root = audio_root.resolve()
    for record in records:
        record, relative_audio = validate_release(record)
        audio_path = (root / Path(*relative_audio.parts)).resolve()
        if root not in audio_path.parents:
            raise ValueError("Audio path resolves outside the extraction directory")
        if not audio_path.is_file():
            raise FileNotFoundError(audio_path)
        rows.append(make_pipeline_record(record, audio_path, split))
    write_jsonl(output_path, rows)
    return rows


def checked_counts(scores, variant, metric):
    try:
        values = scores[variant][metric]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"Pipeline output is missing {variant} {metric} counts") from exc
    if any(type(values.get(name)) is not int or values[name] < 0 for name in SCORE_FIELDS):
        raise ValueError("Pipeline returned invalid scoring counts")
    if values["errors"] != values["substitutions"] + values["deletions"] + values["insertions"]:
        raise ValueError("Pipeline S/D/I counts do not sum to errors")
    return {name: values[name] for name in SCORE_FIELDS}


def rate(counts):
    units = counts["reference_units"]
    return counts["errors"] / units if units else (0.0 if counts["errors"] == 0 else None)


def format_rate(value):
    return "N/A" if value is None else f"{value * 100:.2f}%"


def collect_scores(rows, result_key):
    recordings = []
    totals = {
        variant: {metric: defaultdict(int) for metric in ("cer", "wer")}
        for variant in ("basic", "normalized")
    }
    for row in rows:
        result = row.get(result_key)
        if not isinstance(result, dict) or not isinstance(result.get("scores"), dict):
            raise ValueError("Pipeline output is missing recording-level scores")
        scores = result["scores"]
        item = {
            "dataset": result.get("dataset"),
            "recording_id": result.get("recording_id"),
            "language": result.get("language"),
            "score_scope": scores.get("scope"),
            "rule_version": scores.get("rule_version"),
        }
        for variant in totals:
            item[variant] = {}
            for metric in totals[variant]:
                counts = checked_counts(scores, variant, metric)
                item[variant][metric] = {**counts, "rate": rate(counts)}
                for name, value in counts.items():
                    totals[variant][metric][name] += value
        recordings.append(item)

    if not recordings:
        raise ValueError("Pipeline returned no scored records")
    summary = {"recordings": len(recordings), "metrics": {}}
    for variant, metrics in totals.items():
        summary["metrics"][variant] = {}
        for metric, counts in metrics.items():
            values = dict(counts)
            values["rate"] = rate(values)
            summary["metrics"][variant][metric] = values
    return recordings, summary


def run(args):
    if not os.environ.get("DF_ASR_API_URL") or not os.environ.get("DF_ASR_API_KEY"):
        raise RuntimeError("Set DF_ASR_API_URL and DF_ASR_API_KEY before running ASR")

    local_package_root = args.local_package_root.resolve() if args.local_package_root else None
    if local_package_root is None:
        try:
            from huggingface_hub import HfApi
        except ImportError as exc:
            raise RuntimeError("Install huggingface_hub to download the HF benchmark") from exc

    run_dir = args.output_dir.resolve()
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    run_dir.mkdir(mode=0o700, exist_ok=False)

    if local_package_root is not None:
        asr_manifest = local_package_root / args.asr_file
        archive_index = local_package_root / args.archive_index_file
        if not asr_manifest.is_file() or not archive_index.is_file():
            raise FileNotFoundError("Local package must contain the selected ASR and archive index files")
        revision = "local"
    else:
        repository = HfApi().repo_info(
            args.repo_id, repo_type="dataset", revision=args.revision
        )
        if args.require_private and repository.private is not True:
            raise ValueError("The selected Hugging Face repository is not private")
        revision = repository.sha
        asr_manifest = download_metadata(
            args.repo_id, revision, args.asr_file, run_dir / "hf_cache"
        )
        archive_index = download_metadata(
            args.repo_id, revision, args.archive_index_file, run_dir / "hf_cache"
        )
    records, language = select_records(
        asr_manifest, args.dataset, args.record_id, args.limit
    )
    locations = find_archives(archive_index, records)
    audio_root = extract_audio(
        records,
        locations,
        run_dir,
        repo_id=args.repo_id,
        revision=None if revision == "local" else revision,
        local_package_root=local_package_root,
    )

    input_path = run_dir / "inputs" / "benchmark.jsonl"
    input_rows = build_pipeline_input(records, audio_root, args.split, input_path)
    if len(input_rows) != len(records):
        raise ValueError("The prepared pipeline input count differs from the selection")

    from dataflow.statics.pipelines.api_pipelines.core_speech_benchmark_pipeline import (
        SpeechBenchmarkPipeline,
    )

    pipeline = SpeechBenchmarkPipeline(base_dir=run_dir)
    # Configure the shared serving before the pipeline makes any ASR requests.
    serving = pipeline.asr_serving
    serving.language = language
    serving.model_name = args.model_name
    serving.response_protocol = args.response_protocol
    serving.supports_repetition_penalty = args.response_protocol == "qwen"
    final_storage = pipeline.forward()
    result_rows = final_storage.read("dict")
    result_key = getattr(pipeline, "result_key", "speech_result")
    per_recording, totals = collect_scores(result_rows, result_key)
    if len(per_recording) != len(records):
        raise ValueError("Pipeline result count differs from the selected HF records")

    summary = {
        "repo_id": args.repo_id or "local package",
        "requested_revision": args.revision,
        "resolved_revision": revision,
        "dataset": args.dataset,
        "split": args.split,
        "model_name": args.model_name,
        "response_protocol": args.response_protocol,
        "language": language,
        "run_label": args.run_label,
        "record_ids": [item["recording_id"] for item in per_recording],
        "pipeline_output_dir": str(pipeline.out),
        **totals,
    }
    for row in per_recording:
        row["run_label"] = args.run_label
    write_jsonl(run_dir / "cer_per_recording.jsonl", per_recording)
    summary_path = run_dir / "cer_summary.json"
    with summary_path.open("x", encoding="utf-8") as stream:
        json.dump(summary, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")

    print(f"Benchmark completed: {len(per_recording)} recording(s)")
    for variant in ("basic", "normalized"):
        cer = summary["metrics"][variant]["cer"]["rate"]
        wer = summary["metrics"][variant]["wer"]["rate"]
        print(f"{variant.capitalize()} CER: {format_rate(cer)} | WER: {format_rate(wer)}")
    print(f"Per-recording results: {run_dir / 'cer_per_recording.jsonl'}")
    print(f"Summary: {summary_path}")


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("Must be a positive integer")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-id", help="HF dataset repository, owner/name")
    parser.add_argument("--local-package-root", type=Path,
                        help="Use a local current-schema package instead of downloading from HF")
    parser.add_argument("--revision", default="main")
    parser.add_argument("--asr-file", default="asr.jsonl")
    parser.add_argument("--archive-index-file", default="audio_archive_index.jsonl")
    parser.add_argument("--dataset", required=True, choices=sorted(POLICIES))
    parser.add_argument("--split", default="test", choices=("test", "development"))
    parser.add_argument("--record-id", action="append", help="Select exact ID; may be repeated")
    parser.add_argument("--limit", type=positive_int, help="Run only the first N selected records")
    parser.add_argument("--output-dir", type=Path, required=True, help="Must not already exist")
    parser.add_argument("--run-label", required=True, help="Human-readable model/config label")
    parser.add_argument("--model-name", default="Qwen3-ASR-1.7B",
                        help="Model name accepted by the configured ASR endpoint")
    parser.add_argument("--response-protocol", choices=("plain", "qwen"), default="qwen",
                        help="qwen strips ASR prefixes and enables repetition-penalty retries")
    parser.add_argument("--require-private", action="store_true")
    args = parser.parse_args()
    if bool(args.repo_id) == bool(args.local_package_root):
        parser.error("Specify exactly one of --repo-id or --local-package-root")
    if args.require_private and args.local_package_root:
        parser.error("--require-private applies only when downloading from Hugging Face")
    if args.record_id and args.limit:
        parser.error("--record-id and --limit cannot be used together")
    run(args)


if __name__ == "__main__":
    main()
