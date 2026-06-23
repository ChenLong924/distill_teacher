from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path
from typing import Any

from reading_distillation.config import PipelineConfig
from reading_distillation.pipeline import DistillationPipeline
from reading_distillation.utils import natural_sort_key, write_json


DATASET_PREFIX = "dataset_"
FILTERED_SUFFIX = "_filtered"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Reading distillation pipeline")
    parser.add_argument("--config", default="distillation_project.json", help="Path to pipeline config JSON")
    subparsers = parser.add_subparsers(dest="command", required=False)

    subparsers.add_parser("extract", help="Run ingestion and intermediate artifact generation")
    subparsers.add_parser("build", help="Build final manifest and markdown from artifacts")
    subparsers.add_parser("distill", help="Run extract + build")
    subparsers.add_parser("extract-all", help="Run extraction for every dataset under source_materials")
    subparsers.add_parser("build-all", help="Build outputs for every dataset under source_materials")
    subparsers.add_parser("distill-all", help="Run extract + build for every dataset under source_materials")
    subparsers.add_parser("list-datasets", help="List detected dataset folders")
    subparsers.add_parser("init-config", help="Write a starter config if missing")
    return parser


def load_config(config_path: Path) -> PipelineConfig:
    if config_path.exists():
        return PipelineConfig.from_file(config_path)
    config = PipelineConfig()
    config.save(config_path)
    return config


def _relpath(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path.resolve())


def discover_dataset_dirs(source_root: Path) -> list[Path]:
    if not source_root.exists():
        return []
    datasets = []
    for child in source_root.iterdir():
        if not child.is_dir():
            continue
        if not child.name.startswith(DATASET_PREFIX):
            continue
        if child.name.endswith(FILTERED_SUFFIX):
            continue
        datasets.append(child)
    return sorted(datasets, key=lambda item: natural_sort_key(item.name))


def dataset_video_file(dataset_dir: Path) -> Path | None:
    videos = sorted(dataset_dir.glob("*.mp4"), key=lambda item: natural_sort_key(item.name))
    return videos[0] if videos else None


def build_dataset_config(base_config: PipelineConfig, root: Path, dataset_dir: Path) -> PipelineConfig:
    dataset_name = dataset_dir.name
    video_file = dataset_video_file(dataset_dir)
    frames_dir = dataset_dir.parent / f"{dataset_name}{FILTERED_SUFFIX}"
    return replace(
        base_config,
        project_id=dataset_name,
        source_dir=_relpath(dataset_dir, root),
        pages_glob="*.jpg",
        video_file=_relpath(video_file, root) if video_file else "",
        frames_dir=_relpath(frames_dir, root),
        artifacts_dir=_relpath(Path(base_config.artifacts_dir) / dataset_name, root),
        output_dir=_relpath(Path(base_config.output_dir) / dataset_name, root),
        cache_dir=_relpath(Path(base_config.cache_dir) / dataset_name, root),
        working_dir=_relpath(Path(base_config.working_dir) / dataset_name, root),
    )


def run_single_command(command: str, config: PipelineConfig, root: Path) -> dict[str, Any]:
    pipeline = DistillationPipeline(config, root)
    if command == "extract":
        pipeline.extract()
        return {
            "status": "success",
            "artifacts_dir": str(pipeline.config.artifacts_dir),
            "output_dir": str(pipeline.config.output_dir),
        }
    if command == "build":
        pipeline.build()
        return {
            "status": "success",
            "artifacts_dir": str(pipeline.config.artifacts_dir),
            "output_dir": str(pipeline.config.output_dir),
        }
    if command == "distill":
        pipeline.distill()
        return {
            "status": "success",
            "artifacts_dir": str(pipeline.config.artifacts_dir),
            "output_dir": str(pipeline.config.output_dir),
        }
    raise ValueError(f"Unsupported single command: {command}")


def run_batch_command(command: str, base_config: PipelineConfig, root: Path) -> list[dict[str, Any]]:
    source_root = (root / base_config.source_dir).resolve()
    datasets = discover_dataset_dirs(source_root)
    if not datasets:
        raise SystemExit(f"No dataset folders found under: {source_root}")

    results: list[dict[str, Any]] = []
    for dataset_dir in datasets:
        dataset_name = dataset_dir.name
        dataset_config = build_dataset_config(base_config, root, dataset_dir)
        print(f"[{dataset_name}] {command} ...")
        try:
            outcome = run_single_command(command, dataset_config, root)
            pages = sorted(dataset_dir.glob("*.jpg"), key=lambda item: natural_sort_key(item.name))
            results.append(
                {
                    "dataset": dataset_name,
                    "status": "success",
                    "page_count": len(pages),
                    "video_file": dataset_config.video_file,
                    "frames_dir": dataset_config.frames_dir,
                    "artifacts_dir": dataset_config.artifacts_dir,
                    "output_dir": dataset_config.output_dir,
                    **outcome,
                }
            )
            print(f"[{dataset_name}] done")
        except Exception as exc:
            results.append(
                {
                    "dataset": dataset_name,
                    "status": "failed",
                    "error": str(exc),
                    "video_file": dataset_config.video_file,
                    "frames_dir": dataset_config.frames_dir,
                    "artifacts_dir": dataset_config.artifacts_dir,
                    "output_dir": dataset_config.output_dir,
                }
            )
            print(f"[{dataset_name}] failed: {exc}")

    batch_index = {
        "project_id": base_config.project_id,
        "command": command,
        "source_root": _relpath(source_root, root),
        "datasets": results,
    }
    write_json((root / base_config.output_dir) / "batch_index.json", batch_index)
    return results


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    root = Path.cwd()
    config_path = (root / args.config).resolve()
    command = args.command or "distill-all"

    if command == "init-config":
        if config_path.exists():
            print(f"Config already exists: {config_path}")
            return 0
        PipelineConfig().save(config_path)
        print(f"Wrote starter config: {config_path}")
        return 0

    config = load_config(config_path)

    if command == "list-datasets":
        source_root = (root / config.source_dir).resolve()
        datasets = discover_dataset_dirs(source_root)
        if not datasets:
            print(f"No dataset folders found under: {source_root}")
            return 0
        for dataset_dir in datasets:
            print(dataset_dir.name)
        return 0

    if command in {"extract", "build", "distill"}:
        outcome = run_single_command(command, config, root)
        print(f"Artifacts written to: {outcome['artifacts_dir']}")
        print(f"Output written to: {outcome['output_dir']}")
        return 0

    if command in {"extract-all", "build-all", "distill-all"}:
        single_command = command.replace("-all", "")
        results = run_batch_command(single_command, config, root)
        success_count = sum(1 for item in results if item["status"] == "success")
        print(f"Completed {single_command} for {success_count}/{len(results)} datasets")
        print(f"Batch index written to: {(root / config.output_dir / 'batch_index.json').resolve()}")
        return 0

    parser.error(f"Unsupported command: {command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
