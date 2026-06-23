#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image


VIDEO_EXTENSIONS = {".mp4", ".avi", ".mkv", ".mov", ".flv", ".wmv", ".m4v", ".mpg", ".mpeg", ".3gp", ".webm"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
FFMPEG_PATH: str | None = None


def natural_sort_key(value: str) -> list[object]:
    import re

    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value)]


def find_ffmpeg() -> str | None:
    global FFMPEG_PATH
    if FFMPEG_PATH is not None:
        return FFMPEG_PATH

    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True, timeout=3)
        FFMPEG_PATH = "ffmpeg"
        return FFMPEG_PATH
    except Exception:
        pass

    if sys.platform == "win32":
        candidates = [
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files (x86)\ffmpeg\bin\ffmpeg.exe",
            r"C:\ffmpeg\bin\ffmpeg.exe",
            r"C:\ProgramData\chocolatey\bin\ffmpeg.exe",
        ]
        for candidate in candidates:
            if Path(candidate).is_file():
                FFMPEG_PATH = candidate
                return FFMPEG_PATH

    return None


def extract_screenshots(video_path: str | Path, interval_seconds: int, output_dir: str | Path | None = None) -> bool:
    ffmpeg_path = find_ffmpeg()
    if not ffmpeg_path:
        print("错误: 找不到 ffmpeg")
        return False

    video_path = Path(video_path)
    if not video_path.exists():
        print(f"错误: 视频文件不存在: {video_path}")
        return False

    if output_dir is None:
        output_dir = video_path.parent / video_path.stem
    else:
        output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    temp_dir = Path(tempfile.mkdtemp(prefix="ffmpeg_screenshots_"))
    temp_output_pattern = str(temp_dir / "screenshot_%04d.png")
    temp_video_path = temp_dir / f"input_video{video_path.suffix}"

    try:
        try:
            os.link(str(video_path), str(temp_video_path))
        except Exception:
            shutil.copy2(str(video_path), str(temp_video_path))

        cmd = [
            ffmpeg_path,
            "-i",
            str(temp_video_path),
            "-vf",
            f"fps=1/{interval_seconds}",
            "-q:v",
            "2",
            temp_output_pattern,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore")
        if result.returncode != 0:
            print(result.stderr)
            return False

        for image in sorted(temp_dir.glob("screenshot_*.png"), key=lambda item: natural_sort_key(item.name)):
            shutil.move(str(image), str(output_dir / image.name))
        return True
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def get_image_files(folder_path: str | Path) -> list[Path]:
    folder = Path(folder_path)
    files = [path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS]
    return sorted(files, key=lambda item: natural_sort_key(item.name))


def calculate_hash(image_path: Path, hash_size: int = 16):
    try:
        img = Image.open(image_path)
        return imagehash.dhash(img, hash_size=hash_size)
    except Exception as exc:
        print(f"处理图片 {image_path.name} 时出错: {exc}")
        return None


def calculate_pixel_difference(img_path1: Path, img_path2: Path) -> float:
    try:
        img1 = Image.open(img_path1).convert("L")
        img2 = Image.open(img_path2).convert("L")
        if img1.size != img2.size:
            img2 = img2.resize(img1.size)
        arr1 = np.array(img1, dtype=float)
        arr2 = np.array(img2, dtype=float)
        diff = np.abs(arr1 - arr2)
        diff_pixels = np.sum(diff > 10)
        total_pixels = arr1.size
        return (diff_pixels / total_pixels) * 100
    except Exception as exc:
        print(f"计算像素差异时出错: {exc}")
        return 0.0


def remove_similar_images(
    input_folder: str | Path,
    output_folder: str | Path | None = None,
    threshold: int = 20,
    hash_size: int = 16,
    pixel_diff_threshold: float = 2.0,
) -> tuple[int, int]:
    input_path = Path(input_folder)
    output_path = Path(output_folder) if output_folder is not None else Path(str(input_path) + "_filtered")
    output_path.mkdir(parents=True, exist_ok=True)

    image_files = get_image_files(input_path)
    if not image_files:
        return 0, 0

    hashes = [calculate_hash(image_path, hash_size) for image_path in image_files]
    kept_images = []
    removed_count = 0
    last_kept_index = 0

    if hashes[0] is not None:
        kept_images.append(image_files[0])

    for index in range(1, len(image_files)):
        current_hash = hashes[index]
        if current_hash is None:
            removed_count += 1
            continue

        last_kept_hash = hashes[last_kept_index]
        hash_distance = current_hash - last_kept_hash
        should_keep = False

        if hash_distance >= threshold:
            should_keep = True
        elif hash_distance >= threshold * 0.5:
            pixel_diff = calculate_pixel_difference(image_files[last_kept_index], image_files[index])
            if pixel_diff >= pixel_diff_threshold:
                should_keep = True

        if should_keep:
            kept_images.append(image_files[index])
            last_kept_index = index
        else:
            removed_count += 1

    for image_path in kept_images:
        shutil.copy2(str(image_path), str(output_path / image_path.name))

    return len(kept_images), removed_count


def discover_dataset_dirs(source_root: Path) -> list[Path]:
    if not source_root.exists():
        return []
    datasets = []
    for child in source_root.iterdir():
        if child.is_dir() and child.name.startswith("dataset_") and not child.name.endswith("_filtered"):
            datasets.append(child)
    return sorted(datasets, key=lambda item: natural_sort_key(item.name))


def find_dataset_video(dataset_dir: Path) -> Path | None:
    videos = [path for path in dataset_dir.iterdir() if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS]
    videos.sort(key=lambda item: natural_sort_key(item.name))
    return videos[0] if videos else None


def process_dataset_batch(
    source_root: Path,
    interval_seconds: int,
    enable_dedup: bool,
    dedup_threshold: int,
    hash_size: int,
    pixel_diff_threshold: float,
) -> int:
    dataset_dirs = discover_dataset_dirs(source_root)
    if not dataset_dirs:
        print(f"未在 {source_root} 下找到任何 dataset_* 文件夹")
        return 1

    summary: list[dict[str, object]] = []
    for dataset_dir in dataset_dirs:
        dataset_name = dataset_dir.name
        video_file = find_dataset_video(dataset_dir)
        if video_file is None:
            print(f"[{dataset_name}] 跳过: 未找到视频文件")
            summary.append({"dataset": dataset_name, "status": "skipped", "reason": "missing_video"})
            continue

        raw_output_dir = source_root / f"{dataset_name}_screenshots_raw"
        filtered_output_dir = source_root / f"{dataset_name}_filtered"
        shutil.rmtree(raw_output_dir, ignore_errors=True)
        shutil.rmtree(filtered_output_dir, ignore_errors=True)

        print(f"[{dataset_name}] 提取截图: {video_file.name}")
        success = extract_screenshots(video_file, interval_seconds, output_dir=raw_output_dir)
        if not success:
            print(f"[{dataset_name}] 失败: 截图提取失败")
            summary.append({"dataset": dataset_name, "status": "failed", "reason": "extract_failed"})
            continue

        raw_count = len(list(raw_output_dir.glob("screenshot_*.png")))
        kept_count = raw_count
        removed_count = 0

        if enable_dedup:
            kept_count, removed_count = remove_similar_images(
                raw_output_dir,
                output_folder=filtered_output_dir,
                threshold=dedup_threshold,
                hash_size=hash_size,
                pixel_diff_threshold=pixel_diff_threshold,
            )
            shutil.rmtree(raw_output_dir, ignore_errors=True)
        else:
            shutil.move(str(raw_output_dir), str(filtered_output_dir))

        summary.append(
            {
                "dataset": dataset_name,
                "status": "success",
                "video_file": str(video_file),
                "output_dir": str(filtered_output_dir),
                "raw_screenshots": raw_count,
                "kept_screenshots": kept_count,
                "removed_screenshots": removed_count,
            }
        )
        print(f"[{dataset_name}] 完成: 保留 {kept_count} 张, 移除 {removed_count} 张")

    summary_path = source_root / "dataset_screenshot_batch_summary.json"
    summary_path.write_text(
        json.dumps({"source_root": str(source_root), "datasets": summary}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    success_count = sum(1 for item in summary if item["status"] == "success")
    print(f"批量截图完成: {success_count}/{len(summary)} 个数据集成功")
    print(f"汇总文件: {summary_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Batch video screenshot extraction for dataset folders.")
    parser.add_argument("--source-root", default="source_materials")
    parser.add_argument("--interval", type=int, default=3)
    parser.add_argument("--no-dedup", action="store_true")
    parser.add_argument("--dedup-threshold", type=int, default=35)
    parser.add_argument("--hash-size", type=int, default=16)
    parser.add_argument("--pixel-diff-threshold", type=float, default=1.5)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return process_dataset_batch(
        source_root=Path(args.source_root).resolve(),
        interval_seconds=args.interval,
        enable_dedup=not args.no_dedup,
        dedup_threshold=args.dedup_threshold,
        hash_size=args.hash_size,
        pixel_diff_threshold=args.pixel_diff_threshold,
    )


if __name__ == "__main__":
    raise SystemExit(main())
