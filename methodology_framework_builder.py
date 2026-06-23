from __future__ import annotations

import argparse
import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib import request

from reading_distillation.cache import JsonCache, stable_json_hash
from reading_distillation.config import PipelineConfig
from reading_distillation.model_io import extract_json_object
from reading_distillation.utils import ensure_dir, natural_sort_key, read_json, write_json, write_text


DEFAULT_METHOD_SOURCE = "读划定比_通用方法论.md"
DEFAULT_OUTPUT_ROOT = "methodology_output"
DEFAULT_TEACHER_SYSTEM_DIR = "teacher_system"
DEFAULT_MASTER_SYSTEM_DIR = "_teacher_system_master"
MIN_QUESTION_CONFIDENCE = 0.65
MIN_EXPLANATION_CONFIDENCE = 0.6

SKILL_MASTER_FILE = "skill_master.md"
METHODOLOGY_LIBRARY_FILE = "methodology_library.md"
TEACHER_EXECUTION_FILE = "teacher_execution_library.md"
STYLE_LIBRARY_FILE = "style_expression_library.md"
ORAL_STYLE_LIBRARY_FILE = "signature_oral_expression_library.md"
TEACHER_EXECUTION_STRUCTURED_FILE = "teacher_execution_library.json"
STYLE_STRUCTURED_FILE = "style_expression_library.json"
ORAL_STYLE_STRUCTURED_FILE = "signature_oral_expression_library.json"
EVALUATION_SET_FILE = "evaluation_set.json"
INDEX_FILE = "teacher_system_index.json"
ACTION_ANALYSIS_DATASET_FILE = "teacher_action_analysis_dataset.json"
ACTION_TEXT_LIBRARY_FILE = "teacher_action_text_library.md"

LEGACY_FLOW_STYLE_KEY = "老师讲解流程及风格表达摘要"
ACTION_ANALYSIS_KEYS = [
    "读",
    "划",
    "定",
    "比",
    "其他知识拓展",
    "老师讲解流程",
    "特色口语表达风格",
]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build a reading-comprehension AI teacher system package.")
    parser.add_argument("--config", default="distillation_project.json")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--single", action="store_true")
    parser.add_argument("--manifest", default="distilled_output/project_manifest.json")
    parser.add_argument("--sequential", default="artifacts/sequential_alignment.json")
    parser.add_argument("--question-align", default="artifacts/question_alignment.json")
    parser.add_argument("--distilled-md", default="distilled_output/distilled_output.md")
    parser.add_argument("--methodology-source", default=DEFAULT_METHOD_SOURCE)
    parser.add_argument("--artifacts-root", default="artifacts")
    parser.add_argument("--distilled-root", default="distilled_output")
    parser.add_argument("--methodology-root", default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--teacher-system-dir", default=DEFAULT_TEACHER_SYSTEM_DIR)
    parser.add_argument("--master-system-dir", default=DEFAULT_MASTER_SYSTEM_DIR)
    parser.add_argument("--per-dataset", action="store_true")
    parser.add_argument("--restore-copy", action="store_true")
    parser.add_argument("--force", action="store_true")

    # Keep legacy flags accepted so existing calls do not fail.
    parser.add_argument("--source-base", default=DEFAULT_METHOD_SOURCE)
    parser.add_argument("--output", default="")
    parser.add_argument("--iteration-output", default="")
    return parser


def load_config(config_path: Path) -> PipelineConfig:
    return PipelineConfig.from_file(config_path) if config_path.exists() else PipelineConfig()


def read_text_flex(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def slice_text(text: str, limit: int = 1000) -> str:
    clean = " ".join(str(text or "").split())
    return clean if len(clean) <= limit else clean[: limit - 3] + "..."


def sanitize_text(text: str, limit: int = 1200) -> str:
    return slice_text(text, limit)


def quote_bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items if item)


def split_flow_and_style(values: list[str]) -> tuple[list[str], list[str]]:
    flow_markers = ("先", "再", "然后", "最后", "顺序", "定位", "排", "缩段", "推进", "流程")
    style_markers = ("口语", "反问", "比喻", "提醒", "表扬", "安抚", "语气", "开场", "节奏", "追问")
    flow: list[str] = []
    style: list[str] = []
    for value in values:
        target = style if any(marker in value for marker in style_markers) else flow
        if any(marker in value for marker in flow_markers):
            target = flow if target is flow else target
        if value not in target:
            target.append(value)
    return flow, style


def normalize_action_analysis(payload: dict[str, Any] | None) -> dict[str, list[str]]:
    payload = payload or {}
    normalized: dict[str, list[str]] = {}
    for key in ACTION_ANALYSIS_KEYS:
        value = payload.get(key, [])
        if isinstance(value, str):
            value = [value] if value.strip() else []
        if not isinstance(value, list):
            value = []
        seen: set[str] = set()
        cleaned: list[str] = []
        for item in value:
            text = sanitize_text(str(item).strip(), 400)
            if text and text not in seen:
                cleaned.append(text)
                seen.add(text)
        normalized[key] = cleaned
    legacy_values = payload.get(LEGACY_FLOW_STYLE_KEY, [])
    if isinstance(legacy_values, str):
        legacy_values = [legacy_values] if legacy_values.strip() else []
    if isinstance(legacy_values, list) and legacy_values:
        flow_values, style_values = split_flow_and_style(
            [sanitize_text(str(item).strip(), 400) for item in legacy_values if str(item).strip()]
        )
        for item in flow_values:
            if item and item not in normalized["老师讲解流程"]:
                normalized["老师讲解流程"].append(item)
        for item in style_values:
            if item and item not in normalized["特色口语表达风格"]:
                normalized["特色口语表达风格"].append(item)
    return normalized


def build_action_analysis_prompt() -> str:
    return (
        "你要做的是教学动作拆解，不是改写讲解。"
        "请严格把老师动作拆进七类：读、划、定、比、其他知识拓展、老师讲解流程、特色口语表达风格。"
        "定义如下："
        "读=老师此时在读什么内容、看什么位置、带学生确认什么问题；"
        "划=老师此时画了什么词、抓了什么关键词、提示了什么同义替换；"
        "定=老师此时把答案定到哪一段、哪一句、哪一块证据范围；"
        "比=老师此时拿哪些选项和哪些原文信息在对比，怎么排除干扰；"
        "其他知识拓展=不属于读划定比，但老师确实额外讲了的词义解释、背景补充、生活化比喻、课堂延展；"
        "老师讲解流程=概括这段讲解的推进顺序和教学动作，比如先安抚再抓词、先定位再排项、先缩段再锁句；"
        "特色口语表达风格=概括这段讲解里老师有个人辨识度的口头表达、反问、提醒、比喻、鼓励、语气习惯。"
        "规则："
        "1. 读、划、定、比、其他知识拓展这五类必须结合老师动作和内容对象来写，不能只写抽象标签。"
        "2. 优先写成：老师做了什么动作 + 对着什么内容/词/句/选项 + 起了什么作用。"
        "3. 如果老师明确提到了某个词、题干、段落、选项、转折词、句子，要尽量写出来。"
        "4. 每类返回字符串数组。"
        "5. 老师讲解流程 返回 1 到 4 条高度概括的流程总结；特色口语表达风格 返回 1 到 6 条老师确实说过或高度贴近原话的风格总结。"
        "6. 如果某类没有，就严格返回空数组。"
        "7. 不要把一句话重复分到多类，除非它本身同时明确完成两个动作。"
        "8. 输出必须是 JSON，只包含 读、划、定、比、其他知识拓展、老师讲解流程、特色口语表达风格 七个键。"
        "9. 不要虚构老师没有说过的具体词；如果无法确定老师具体画了哪个词，就不要编造。"
        "10. 允许根据题目文本、选项、页文、讲解切片来辅助判断老师当时看的是什么，但动作必须以老师讲解文本为主。"
    )


def analyze_teacher_actions(
    *,
    api_key: str,
    base_url: str,
    model: str,
    temperature: float,
    cache: JsonCache,
    dataset_name: str,
    page_id: str,
    question: dict[str, Any],
    page_text: str,
    explanation: str,
    clip_text: str,
    methodology_text: str,
) -> dict[str, list[str]]:
    cache_key = stable_json_hash(
        {
            "mode": "teacher_action_analysis_v3",
            "dataset": dataset_name,
            "page_id": page_id,
            "question_id": question.get("question_id", ""),
            "question_text": question.get("question_text", ""),
            "options": question.get("options", []),
            "page_text": sanitize_text(page_text, 1800),
            "teacher_explanation_text": sanitize_text(explanation, 3200),
            "clip_text": sanitize_text(clip_text, 3200),
            "methodology_reference": sanitize_text(methodology_text, 3200),
        }
    )
    cached = cache.get("teacher_action_analysis", cache_key)
    if cached is not None:
        return normalize_action_analysis(cached)

    if not explanation.strip() and not clip_text.strip():
        result = normalize_action_analysis({})
        cache.set("teacher_action_analysis", cache_key, result)
        return result

    payload = {
        "dataset": dataset_name,
        "page_id": page_id,
        "question_id": question.get("question_id", ""),
        "question_text": question.get("question_text", ""),
        "options": question.get("options", []),
        "page_text": sanitize_text(page_text, 1800),
        "teacher_explanation_text": sanitize_text(explanation, 3200),
        "clip_text": sanitize_text(clip_text, 3200),
        "methodology_reference": sanitize_text(methodology_text, 3200),
        "target_schema": {
            "读": ["string"],
            "划": ["string"],
            "定": ["string"],
            "比": ["string"],
            "其他知识拓展": ["string"],
            "老师讲解流程": ["string"],
            "特色口语表达风格": ["string"],
        },
    }
    result = deepseek_json_request(
        api_key=api_key,
        base_url=base_url,
        model=model,
        temperature=temperature,
        system_prompt=build_action_analysis_prompt(),
        user_payload=payload,
    )
    normalized = normalize_action_analysis(result)
    cache.set("teacher_action_analysis", cache_key, normalized)
    return normalized


def build_action_record(
    *,
    dataset_name: str,
    page: dict[str, Any],
    question: dict[str, Any],
    alignment: dict[str, Any],
    clip: dict[str, Any],
    action_analysis: dict[str, list[str]],
) -> dict[str, Any]:
    return {
        "dataset": dataset_name,
        "page_id": page.get("page_id", ""),
        "question_id": question.get("question_id", ""),
        "question_no": question.get("question_no"),
        "question_text": sanitize_text(question.get("question_text", ""), 400),
        "options": [sanitize_text(opt, 180) for opt in question.get("options", []) if sanitize_text(opt, 180)],
        "page_text_excerpt": sanitize_text(page.get("page_text", ""), 1200),
        "teacher_explanation_text": sanitize_text(alignment.get("teacher_explanation_text", ""), 2600),
        "aligned_segment_refs": alignment.get("aligned_segment_refs", []),
        "clip_text_excerpt": sanitize_text(clip.get("audio_text", ""), 2200),
        "clip_segment_refs": clip.get("segment_refs", []),
        "clip_start_time": clip.get("start_time"),
        "clip_end_time": clip.get("end_time"),
        "action_analysis": action_analysis,
    }


def summarize_action_records(action_records: list[dict[str, Any]]) -> dict[str, Any]:
    category_counts = {key: 0 for key in ACTION_ANALYSIS_KEYS}
    sample_map: dict[str, list[str]] = {key: [] for key in category_counts}
    for record in action_records:
        analysis = record.get("action_analysis", {})
        for key in category_counts:
            values = analysis.get(key, [])
            if values:
                category_counts[key] += 1
            for value in values:
                if len(sample_map[key]) >= 8:
                    break
                if value not in sample_map[key]:
                    sample_map[key].append(value)
    return {
        "question_count": len(action_records),
        "category_coverage": category_counts,
        "sample_patterns": sample_map,
    }


def build_action_text_library_markdown(version: str, action_summary: dict[str, Any], action_records: list[dict[str, Any]]) -> str:
    lines = [
        f"# 老师动作文本证据库 {version}",
        "",
        "## 说明",
        "这份库按逐题动作解析沉淀老师在讲题时真实做过的动作与对应文本证据。",
        "它不是抽象方法论，而是老师在具体题目里如何读、划、定、比，以及如何补知识、怎样推进讲解流程、怎样说出老师味道。",
        "",
        "## 覆盖概览",
        f"- 题目数：{action_summary.get('question_count', 0)}",
    ]
    coverage = action_summary.get("category_coverage", {})
    for key in ACTION_ANALYSIS_KEYS:
        lines.append(f"- {key}：{coverage.get(key, 0)} 题出现")
    lines.extend(["", "## 分类样例"])
    sample_patterns = action_summary.get("sample_patterns", {})
    for key in ACTION_ANALYSIS_KEYS:
        lines.append(f"### {key}")
        values = sample_patterns.get(key, [])
        if values:
            lines.extend(f"- {value}" for value in values)
        else:
            lines.append("- 无")
        lines.append("")
    lines.extend(["## 逐题索引"])
    for record in action_records:
        lines.append(
            f"### {record.get('dataset', '')} / {record.get('page_id', '')} / {record.get('question_id', '')}"
        )
        lines.append(f"- 题干：{record.get('question_text', '')}")
        for key in ACTION_ANALYSIS_KEYS:
            values = record.get("action_analysis", {}).get(key, [])
            if values:
                lines.append(f"- {key}：{'；'.join(values[:3])}")
            else:
                lines.append(f"- {key}：无")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def load_precomputed_action_records(action_dataset_path: Path) -> list[dict[str, Any]]:
    if not action_dataset_path.exists():
        return []
    payload = read_json(action_dataset_path, default={}) or {}
    items = payload.get("items", [])
    return items if isinstance(items, list) else []


def build_action_record_lookup(action_records: list[dict[str, Any]]) -> dict[tuple[str, str, str], dict[str, Any]]:
    lookup: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in action_records:
        key = (
            str(item.get("dataset", "")),
            str(item.get("page_id", "")),
            str(item.get("question_id", "")),
        )
        if all(key):
            lookup[key] = item
    return lookup


def detect_current_version(system_dir: Path) -> str | None:
    index_path = system_dir / INDEX_FILE
    if not index_path.exists():
        return None
    payload = read_json(index_path, default={}) or {}
    version = payload.get("version")
    return version if isinstance(version, str) and version.startswith("V") else None


def detect_next_version(system_dir: Path) -> str:
    current = detect_current_version(system_dir)
    return "V1" if current is None else f"V{int(current[1:]) + 1}"


def backup_existing_package(system_dir: Path) -> Path | None:
    if not system_dir.exists():
        return None
    version = detect_current_version(system_dir) or "V0"
    backup_dir = system_dir.parent / f"{system_dir.name}_{version}"
    if backup_dir.exists():
        shutil.rmtree(backup_dir)
    shutil.copytree(system_dir, backup_dir)
    return backup_dir


def copy_methodology_library(source_path: Path, target_path: Path) -> None:
    ensure_dir(target_path.parent)
    shutil.copyfile(source_path, target_path)


def filter_question(question: dict[str, Any], alignment: dict[str, Any]) -> bool:
    q_conf = float(question.get("confidence") or question.get("question_confidence") or 0)
    a_conf = float(alignment.get("confidence") or alignment.get("teacher_explanation_confidence") or 0)
    explanation = alignment.get("teacher_explanation_text") or alignment.get("teacher_explanation_excerpt") or ""
    if q_conf < MIN_QUESTION_CONFIDENCE:
        return False
    if explanation and a_conf < MIN_EXPLANATION_CONFIDENCE:
        return False
    return True


def collect_evidence_bundle(
    manifest: dict[str, Any],
    sequential_alignment: dict[str, Any],
    question_alignment: dict[str, Any],
    page_video_alignment: dict[str, Any],
    distilled_markdown: str,
    methodology_text: str,
    *,
    dataset_name: str,
    action_record_lookup: dict[tuple[str, str, str], dict[str, Any]],
) -> dict[str, Any]:
    alignment_map: dict[str, dict[str, Any]] = {}
    for page in question_alignment.get("pages", []):
        for item in page.get("question_alignments", []):
            alignment_map[item.get("question_id", "")] = {
                "teacher_explanation_text": sanitize_text(item.get("teacher_explanation_text", ""), 2200),
                "aligned_segment_refs": item.get("aligned_segment_refs", []),
                "confidence": item.get("confidence", 0),
                "evidence": item.get("evidence", []),
            }

    clip_map: dict[str, dict[str, Any]] = {}
    for page in page_video_alignment.get("pages", []):
        for clip in page.get("clips", []):
            qid = clip.get("question_id")
            if qid:
                clip_map[qid] = clip

    ordered_explanations: list[dict[str, Any]] = []
    for item in sequential_alignment.get("ordered_explanations", []):
        excerpt = sanitize_text(item.get("explanation_text", ""), 2200)
        if not excerpt or float(item.get("confidence") or 0) < MIN_EXPLANATION_CONFIDENCE:
            continue
        ordered_explanations.append(
            {
                "order_index": item.get("order_index"),
                "page_id": item.get("page_id"),
                "question_id": item.get("question_id"),
                "question_no": item.get("question_no"),
                "start_time": item.get("start_time"),
                "end_time": item.get("end_time"),
                "confidence": item.get("confidence", 0),
                "evidence": item.get("evidence", []),
                "explanation_excerpt": excerpt,
            }
        )

    pages_payload: list[dict[str, Any]] = []
    evaluation_candidates: list[dict[str, Any]] = []
    action_records: list[dict[str, Any]] = []
    kept_questions = 0
    dropped_questions = 0
    for page in manifest.get("pages", []):
        questions_payload: list[dict[str, Any]] = []
        for question in page.get("questions", []):
            alignment = alignment_map.get(question.get("question_id", ""), {})
            clip = clip_map.get(question.get("question_id", ""), {})
            if not filter_question(question, alignment):
                dropped_questions += 1
                continue
            kept_questions += 1
            action_record = action_record_lookup.get(
                (dataset_name, str(page.get("page_id", "")), str(question.get("question_id", ""))),
                {},
            )
            action_analysis = normalize_action_analysis(action_record.get("action_analysis"))
            item = {
                "question_id": question.get("question_id"),
                "question_no": question.get("question_no"),
                "question_text": sanitize_text(question.get("question_text", ""), 400),
                "options": [opt for opt in (sanitize_text(v, 200) for v in question.get("options", [])) if opt],
                "student_answer": question.get("student_answer"),
                "teacher_answer": question.get("teacher_answer"),
                "is_correct": question.get("is_correct"),
                "question_confidence": question.get("confidence", 0),
                "teacher_explanation_confidence": alignment.get("confidence", 0),
                "teacher_explanation_excerpt": alignment.get("teacher_explanation_text", ""),
                "aligned_segment_refs": alignment.get("aligned_segment_refs", []),
                "alignment_evidence": alignment.get("evidence", []),
                "action_analysis": action_analysis,
            }
            questions_payload.append(item)
            action_records.append(
                action_record
                if action_record
                else build_action_record(
                    dataset_name=dataset_name,
                    page=page,
                    question=question,
                    alignment=alignment,
                    clip=clip,
                    action_analysis=action_analysis,
                )
            )
            if item["teacher_explanation_excerpt"]:
                evaluation_candidates.append(
                    {
                        "page_id": page.get("page_id"),
                        **item,
                    }
                )
        pages_payload.append(
            {
                "page_id": page.get("page_id"),
                "page_summary": sanitize_text(page.get("page_text", ""), 1200),
                "video_excerpt_text": sanitize_text(page.get("video_excerpt_text", ""), 1600),
                "questions": questions_payload,
            }
        )

    methodology_lines = [line.strip() for line in methodology_text.splitlines() if line.strip()]

    return {
        "system_goal": "Build a reading comprehension AI teacher system package.",
        "constraints": {
            "methodology_library_is_fixed": True,
            "methodology_library_must_equal_source_document": True,
            "do_not_rewrite_methodology_principles": True,
            "only_distill_skill_execution_style_and_evaluation": True,
        },
        "evidence_summary": {
            "page_count": len(pages_payload),
            "kept_questions": kept_questions,
            "dropped_questions": dropped_questions,
            "ordered_explanations": len(ordered_explanations),
            "evaluation_candidates": len(evaluation_candidates),
        },
        "methodology_reference": {
            "source_role": "fixed_ground_truth",
            "core_outline_preview": methodology_lines[:24],
            "full_text_excerpt": sanitize_text(methodology_text, 5000),
        },
        "pages": pages_payload,
        "ordered_explanations": ordered_explanations,
        "evaluation_candidates": evaluation_candidates[:20],
        "question_action_analyses": action_records,
        "action_analysis_summary": summarize_action_records(action_records),
        "distilled_markdown_excerpt": sanitize_text(distilled_markdown, 4000),
        "sequential_notes": sequential_alignment.get("notes", []),
    }


def load_dataset_evidence(
    *,
    manifest_path: Path,
    sequential_path: Path,
    question_align_path: Path,
    page_video_alignment_path: Path,
    distilled_md_path: Path,
    methodology_text: str,
    dataset_name: str,
    action_record_lookup: dict[tuple[str, str, str], dict[str, Any]],
) -> dict[str, Any]:
    manifest = read_json(manifest_path, default={}) or {}
    sequential_alignment = read_json(sequential_path, default={}) or {}
    question_alignment = read_json(question_align_path, default={}) or {}
    page_video_alignment = read_json(page_video_alignment_path, default={}) or {}
    distilled_markdown = read_text_flex(distilled_md_path)
    bundle = collect_evidence_bundle(
        manifest,
        sequential_alignment,
        question_alignment,
        page_video_alignment,
        distilled_markdown,
        methodology_text,
        dataset_name=dataset_name,
        action_record_lookup=action_record_lookup,
    )
    bundle["dataset_name"] = dataset_name
    return bundle


def merge_evidence_bundles(evidence_bundles: list[dict[str, Any]], methodology_text: str) -> dict[str, Any]:
    methodology_lines = [line.strip() for line in methodology_text.splitlines() if line.strip()]
    merged_pages: list[dict[str, Any]] = []
    merged_explanations: list[dict[str, Any]] = []
    merged_candidates: list[dict[str, Any]] = []
    merged_notes: list[str] = []
    merged_action_records: list[dict[str, Any]] = []
    dataset_summaries: list[dict[str, Any]] = []

    kept_questions = 0
    dropped_questions = 0
    ordered_explanations = 0
    candidate_count = 0

    for bundle in evidence_bundles:
        dataset_name = bundle.get("dataset_name", "unknown")
        summary = bundle.get("evidence_summary", {})
        dataset_summaries.append({"dataset": dataset_name, **summary})
        kept_questions += int(summary.get("kept_questions", 0))
        dropped_questions += int(summary.get("dropped_questions", 0))
        ordered_explanations += int(summary.get("ordered_explanations", 0))
        candidate_count += int(summary.get("evaluation_candidates", 0))

        for page in bundle.get("pages", []):
            merged_pages.append({"dataset": dataset_name, **page})
        for explanation in bundle.get("ordered_explanations", []):
            merged_explanations.append({"dataset": dataset_name, **explanation})
        for item in bundle.get("evaluation_candidates", []):
            merged_candidates.append({"dataset": dataset_name, **item})
        for item in bundle.get("question_action_analyses", []):
            merged_action_records.append(item)
        for note in bundle.get("sequential_notes", []):
            tagged_note = f"[{dataset_name}] {note}"
            if tagged_note not in merged_notes:
                merged_notes.append(tagged_note)

    merged_explanations.sort(
        key=lambda item: (
            natural_sort_key(str(item.get("dataset", ""))),
            int(item.get("order_index") or 0),
        )
    )

    return {
        "system_goal": "Build a reading comprehension AI teacher system package from multi-lesson evidence of the same teacher.",
        "constraints": {
            "methodology_library_is_fixed": True,
            "methodology_library_must_equal_source_document": True,
            "do_not_rewrite_methodology_principles": True,
            "only_distill_skill_execution_style_and_evaluation": True,
            "datasets_belong_to_same_teacher": True,
        },
        "evidence_summary": {
            "dataset_count": len(evidence_bundles),
            "page_count": len(merged_pages),
            "kept_questions": kept_questions,
            "dropped_questions": dropped_questions,
            "ordered_explanations": ordered_explanations,
            "evaluation_candidates": candidate_count,
        },
        "dataset_summaries": dataset_summaries,
        "methodology_reference": {
            "source_role": "fixed_ground_truth",
            "core_outline_preview": methodology_lines[:24],
            "full_text_excerpt": sanitize_text(methodology_text, 5000),
        },
        "pages": merged_pages,
        "ordered_explanations": merged_explanations,
        "evaluation_candidates": merged_candidates[:48],
        "question_action_analyses": merged_action_records,
        "action_analysis_summary": summarize_action_records(merged_action_records),
        "distilled_markdown_excerpt": sanitize_text(
            "\n\n".join(
                f"[{bundle.get('dataset_name', 'unknown')}]\n{bundle.get('distilled_markdown_excerpt', '')}"
                for bundle in evidence_bundles
            ),
            12000,
        ),
        "sequential_notes": merged_notes,
    }


def collect_teacher_signals(evidence_bundle: dict[str, Any]) -> dict[str, list[str]]:
    explanations = evidence_bundle.get("ordered_explanations", [])
    text_blob = "\n".join(str(item.get("explanation_excerpt", "")) for item in explanations)
    action_records = evidence_bundle.get("question_action_analyses", [])
    action_blob = "\n".join(
        "\n".join(
            str(value)
            for key in ACTION_ANALYSIS_KEYS
            for value in record.get("action_analysis", {}).get(key, [])
        )
        for record in action_records
    )
    combined_blob = f"{text_blob}\n{action_blob}"

    openings: list[str] = []
    if "Hi Aria" in combined_blob:
        openings.append("会先点学生名字开场，比如“Hi Aria”。")
    if "Hi lemon" in combined_blob:
        openings.append("会先点学生名字开场，比如“Hi lemon”。")
    if "第一步先读标题" in combined_blob or "第一步先看大标题" in combined_blob:
        openings.append("开场先交代顺序，先看标题，再看题干，再回原文。")
    if "顺序是一模一样的" in combined_blob or "顺序不变" in combined_blob:
        openings.append("会先稳住学生，告诉他这部分和前面顺序一样，不用慌。")

    execution = []
    if "一题对应一段" in combined_blob:
        execution.append("Part 3 默认按“一题对应一段”推进，先缩段，再进原文。")
    if "favorite" in combined_blob:
        execution.append("看到 `like most` 这类问法，会主动提醒同义替换，比如想到 `favorite`。")
    if "I couldn't believe" in combined_blob or "不敢相信" in combined_blob:
        execution.append("看到情绪词或情绪表达，会把它当成定位信号。")
    if "but后面" in combined_blob or "but 后面" in combined_blob or "but，说明前面" in combined_blob:
        execution.append("看到 `but` 会立刻提醒：后面才是重点，前面往往能排。")
    if "原词复现" in combined_blob:
        execution.append("会专门提醒“原词复现往往有陷阱”，不能看到原词就选。")
    if "强干扰" in combined_blob or "弱干扰" in combined_blob:
        execution.append("会把选项拆成正确项、强干扰项、弱干扰项来讲。")
    if "看好这句话" in combined_blob:
        execution.append("遇到关键句会直接按住学生：看好这句话，这里最关键。")
    if "先安抚" in action_blob:
        execution.append("流程上常先安抚学生，再把读题顺序交代清楚。")

    style = []
    if "你人挺好的" in combined_blob or "你人很好" in combined_blob:
        style.append("讲 `but` 时会用生活化比喻，比如“你人挺好的，但我不喜欢你”。")
    if "大多数人都喜欢吃蛋糕" in combined_blob:
        style.append("讲过度推理时会用类比，比如“大家都喜欢吃蛋糕，我不一定喜欢”。")
    if "你做的很棒" in combined_blob or "画的非常棒" in combined_blob:
        style.append("会及时表扬学生，尤其表扬关键词画得对。")
    if "你觉得谁更符合" in combined_blob or "A和C你觉得谁更符合" in combined_blob:
        style.append("不是直接报答案，会先追问学生判断。")
    if "这题太友好了" in combined_blob:
        style.append("遇到技巧型题，会直接告诉学生这题友好、可以快做。")
    if "这道题比较难" in combined_blob or "这题有难度" in combined_blob:
        style.append("遇到难题会先打预告，告诉学生这题要慢一点。")
    for record in action_records:
        for item in record.get("action_analysis", {}).get("特色口语表达风格", [])[:3]:
            if item not in style:
                style.append(item)
            if len(style) >= 12:
                break

    return {
        "openings": openings,
        "execution": execution,
        "style": style,
    }


def build_style_high_frequency_section(signals: dict[str, list[str]]) -> str:
    items = [*signals.get("execution", []), *signals.get("style", [])]
    lines = ["## 当前老师高频特点", ""]
    if items:
        lines.extend(f"- {item}" for item in items)
    else:
        lines.append("- 当前老师的高频风格特点需要结合逐题动作证据继续补充。")
    return "\n".join(lines).strip() + "\n"


def append_style_high_frequency_section(style_markdown: str, evidence_bundle: dict[str, Any]) -> str:
    content = style_markdown.strip()
    marker = "## 当前老师高频特点"
    if marker in content:
        content = content.split(marker, 1)[0].rstrip()
    section = build_style_high_frequency_section(collect_teacher_signals(evidence_bundle))
    return content + "\n\n" + section + "\n"


def build_teacher_execution_markdown(*, version: str, evidence_bundle: dict[str, Any]) -> str:
    signals = collect_teacher_signals(evidence_bundle)
    lines = [
        f"# 教师执行库 {version}",
        "",
        "这份库不讲空方法，只讲这位老师在题目里到底怎么带学生做。",
        "重点看老师怎样读题、划词、定位、比选项、补知识、收结论。",
        "",
        "## 1. 开场怎么带",
        "- 先稳学生，再进题，不是一上来就报答案。",
        "- 常先交代顺序：先看标题，再看题干，再回原文。",
        "- 如果是 Part 3，会直接提醒：这一部分通常一题对应一段，可以先缩段。",
        f"{quote_bullets(signals['openings'])}" if signals["openings"] else "- 开场先把学生情绪稳住，再说明这一题怎么推。",
        "",
        "## 2. 读题怎么读",
        "- 不只是把题干念一遍，而是会顺手翻成一句学生听得懂的话。",
        "- 读题时就先判断题型：细节题、态度题、主旨题，还是人物观点题。",
        "- 如果题干自带强定位词，比如情绪词、比较级、专有名词，会当场点出来。",
        "- 如果题目问“谁说了什么”“作者暗示了什么”这类，通常会提醒学生整段读。",
        "",
        "## 3. 划词怎么划",
        "- 优先划不容易替换的词：人名、地名、数字、年份、大写字母、专有名词。",
        "- 如果没有明显专名，就抓动作、对象、情绪词、比较词。",
        "- 划词不是越多越好，而是够定位就行。",
        "- 划完会马上口头确认：这个词画得对，这里就是后面定位的抓手。",
        "",
        "## 4. 定位怎么定",
        "- Part 3 默认按题文同序推进，先缩段，再进句。",
        "- 找到关键词以后不会立刻停住，而是继续看前后句是不是解释、原因、结果、转折。",
        "- 看到 `but`、让步、转折，会直接提醒学生后面更重要。",
        "- 看到情绪表达，会把它当成证据入口，比如 `surprised` 对应 `I couldn't believe`。",
        "",
        "## 5. 比选项怎么比",
        "- 不是凭第一感觉选，而是一个选项一个选项地比。",
        "- 会先排弱干扰：原文根本没提，或者方向完全不沾边。",
        "- 再拆强干扰：看起来很像，但主体、动作、范围、情绪、逻辑有一个地方错了。",
        "- 经常明确区分：这是正确项、这是强干扰、这是弱干扰。",
        "- 讲正确项时，也会顺手解释另外两个为什么不对。",
        "",
        "## 6. 常用执行动作",
        "- 看到 `like most` 会主动联想同义替换，比如 `favorite`。",
        "- 看到 `surprised` 会主动去找 `I couldn't believe` 这类表达。",
        "- 看到原词复现，不会马上选，反而会提醒学生小心陷阱。",
        "- 遇到关键句会直接按住：看好这句话，这里最关键。",
        "",
        "## 7. 生词和拓展怎么带",
        "- 不会把课讲成词典课，而是结合上下文顺手解释。",
        "- 遇到不认识的词，会先告诉学生“不认识也没关系”，再带着往下推。",
        "- 会做少量必要拓展，但拓展永远服务于做题，不会跑偏。",
        "",
        "## 8. 结论怎么收",
        "- 结论一般是：答案是什么，证据在哪，别的为什么不对。",
        "- 讲完题通常会顺手回扣方法，告诉学生这题是怎么找到的。",
        "- 目标不是这题做对一次，而是下次还能复用同样的做题动作。",
        "",
        "## 9. 执行要求",
        "- 主体说明一律用中文。",
        "- 英文只保留在题干关键词、原文证据词、同义替换词、必要知识点术语里。",
        "- 不要写英文栏目名，不要写英文方法说明句。",
    ]
    return "\n".join(line for line in lines if line is not None) + "\n"


def build_style_expression_markdown(*, version: str, evidence_bundle: dict[str, Any]) -> str:
    signals = collect_teacher_signals(evidence_bundle)
    lines = [
        f"# 风格表达库 {version}",
        "",
        "这份库讲的是这位老师怎么说，不是抽象风格词。",
        "重点保留她的口语推进、追问方式、比喻方式、安抚方式、强调重点的手感。",
        "",
        "## 1. 整体气质",
        "- 直接，不绕弯，但不是硬邦邦地下结论。",
        "- 课堂感很强，像一边讲一边带着学生走。",
        "- 节奏快，但关键句会停一下按住学生。",
        "- 会口语化，会有“好”“来”“OK”“哎”这类词，但不是为了热闹乱加。",
        "",
        "## 2. 开场口头",
        "- 常见开场是先叫学生名字，或者先给学生一个稳定预期。",
        "- 常见说法：`Hi Aria`、`Hi lemon`、`老师先要说一点好消息`、`顺序是一模一样的`。",
        "- 如果题不难，会先告诉学生这题友好；如果题难，会先打预告让学生慢一点。",
        "",
        "## 3. 推进节奏",
        "- 长句里常用“啊”“嗯”“你看啊”来衔接。",
        "- 短推进常用“来”“OK”“行”“好，我们来看”往前推。",
        "- 推进时不是平铺直叙，而是一步一步带：先看题干，先画词，再回原文。",
        "",
        "## 4. 追问方式",
        "- 不会一上来替学生把答案想完，而是会追问一下，把学生往正确判断上带。",
        "- 常用反问：`A 和 C 你觉得谁更符合？`、`这个泡茶看好是谁泡茶啊？`、`是不是吃惊？`。",
        "- 这种追问不是聊天，而是用来逼学生对主体、动作、情绪、逻辑做判断。",
        "",
        "## 5. 强调重点的说法",
        "- 常用直接提醒：`看好这句话`、`重点要来了`、`后面才是重点`。",
        "- 看到 `but` 时，常会把转折后的内容按住，前面的内容当干扰背景。",
        "- 看到情绪词、数字、大写字母、专有名词时，也会明显提音量或加提醒。",
        "",
        "## 6. 比选项时的口气",
        "- 会把选项说得很具体，不是抽象说“这个不对”。",
        "- 常用说法：`这个 A 是完全没提到的`、`这个是弱干扰`、`这个看起来很像，但它错在这里`。",
        "- 会把强干扰拆开讲，告诉学生到底错在哪个词、哪层逻辑、哪个范围。",
        "",
        "## 7. 生活化比喻",
        "- 讲抽象逻辑时，喜欢拿生活化类比把逻辑掰直。",
        "- 讲 `but` 时，会用：`你人挺好的，但我不喜欢你` 这一类比喻。",
        "- 讲过度推理时，会用：`大家都喜欢吃蛋糕，我不一定喜欢` 这一类类比。",
        "- 类比的作用是把逻辑讲懂，不是为了逗笑。",
        "",
        "## 8. 生词处理口气",
        "- 不会把不认识的词讲得很吓人。",
        "- 常先说：`这个词不认识也没关系`，或者假装自己也先不认识，再带学生从上下文推。",
        "- 会顺手做一点拆词、语义、场景解释，但不会展开成单独语法课。",
        "",
        "## 9. 表扬和安抚",
        "- 表扬通常很具体，不是空夸。",
        "- 常夸的是：关键词画得对、顺序做得对、判断对了。",
        "- 学生错得多时，不会责备，而是先安抚：`我们来好好讲一下`。",
        "",
        "## 10. 讲解文本要求",
        "- 主体叙述必须以中文为主。",
        "- 英文只出现在关键词、原文证据、同义替换、必要术语知识点里。",
        "- 不要整句整段英文夹在讲解里。",
        "- 不要把风格写成分析报告，要像老师正在对学生说话。",
        "",
        build_style_high_frequency_section(signals).strip(),
    ]
    return "\n".join(line for line in lines if line is not None) + "\n"


def build_signature_oral_expression_markdown(*, version: str, evidence_bundle: dict[str, Any]) -> str:
    oral_items: list[str] = []
    for record in evidence_bundle.get("question_action_analyses", []):
        for item in record.get("action_analysis", {}).get("特色口语表达风格", []):
            if item not in oral_items:
                oral_items.append(item)
            if len(oral_items) >= 28:
                break
        if len(oral_items) >= 28:
            break

    buckets = {
        "开场安抚": [],
        "提醒推进": [],
        "反问带动": [],
        "鼓励表扬": [],
        "生活化比喻": [],
        "收尾回扣": [],
    }
    for item in oral_items:
        if any(token in item for token in ["安抚", "别慌", "好消息", "先稳", "开场", "名字"]):
            buckets["开场安抚"].append(item)
        elif any(token in item for token in ["反问", "谁更符合", "是不是", "你觉得"]):
            buckets["反问带动"].append(item)
        elif any(token in item for token in ["表扬", "很棒", "夸", "画得对"]):
            buckets["鼓励表扬"].append(item)
        elif any(token in item for token in ["比喻", "生活化", "蛋糕", "你人挺好的"]):
            buckets["生活化比喻"].append(item)
        elif any(token in item for token in ["回扣", "方法", "最后", "收尾", "结论"]):
            buckets["收尾回扣"].append(item)
        else:
            buckets["提醒推进"].append(item)

    lines = [
        f"# 特色口语表达库 {version}",
        "",
        "这份库专门沉淀老师带学生时有辨识度的口头表达。",
        "它和风格表达库不同：风格库讲整体气质与表达策略，这份库只收可复用的老师味说法。",
        "",
        "## 使用原则",
        "- 只能使用证据里出现过或高度贴近原话的说法，不要生编口头禅。",
        "- 这些表达是辅助教学推进的，不是为了热闹强行插入。",
        "- 一次讲解里点到即可，不要堆太多。",
        "",
    ]
    for title, values in buckets.items():
        lines.append(f"## {title}")
        if values:
            lines.extend(f"- {value}" for value in values[:8])
        else:
            lines.append("- 待继续从逐题证据中补充。")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def render_evidence_refs(refs: list[str]) -> str:
    clean = [str(ref).strip() for ref in refs if str(ref).strip()]
    return "；".join(clean[:6]) if clean else "无"


def render_execution_library_markdown(version: str, structured: dict[str, Any]) -> str:
    lines = [
        f"# 教师执行库 {version}",
        "",
        structured.get("library_positioning", "这份库沉淀这位老师真实可复用的讲题执行动作。"),
        "",
        "## 证据说明",
        f"- 数据范围：{structured.get('evidence_scope', '基于当前老师已对齐讲题数据蒸馏')}",
        f"- 生成原则：{structured.get('generation_principle', '只保留有证据支撑的动作习惯，不空写方法论。')}",
        "",
    ]
    for section in structured.get("sections", []):
        title = str(section.get("title", "")).strip()
        if not title:
            continue
        lines.append(f"## {title}")
        summary = str(section.get("summary", "")).strip()
        if summary:
            lines.append(summary)
        for item in section.get("patterns", []):
            name = str(item.get("name", "")).strip()
            description = str(item.get("description", "")).strip()
            evidence_refs = item.get("evidence_refs", [])
            representative = item.get("representative_patterns", [])
            caution = str(item.get("caution", "")).strip()
            bullet = f"- {name}：{description}" if name else f"- {description}"
            lines.append(bullet)
            if representative:
                lines.append(f"  代表表达/动作：{'；'.join(str(v).strip() for v in representative[:3] if str(v).strip())}")
            lines.append(f"  依据来源：{render_evidence_refs(evidence_refs)}")
            if caution:
                lines.append(f"  使用提醒：{caution}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def render_style_library_markdown(version: str, structured: dict[str, Any]) -> str:
    lines = [
        f"# 风格表达库 {version}",
        "",
        structured.get("library_positioning", "这份库沉淀这位老师整体怎么说、怎么追问、怎么强调重点。"),
        "",
        "## 证据说明",
        f"- 数据范围：{structured.get('evidence_scope', '基于当前老师已对齐讲题数据蒸馏')}",
        f"- 生成原则：{structured.get('generation_principle', '只保留有证据支撑的表达风格，不空写抽象气质词。')}",
        "",
    ]
    for section in structured.get("sections", []):
        title = str(section.get("title", "")).strip()
        if not title:
            continue
        lines.append(f"## {title}")
        summary = str(section.get("summary", "")).strip()
        if summary:
            lines.append(summary)
        for item in section.get("patterns", []):
            label = str(item.get("label", "")).strip()
            description = str(item.get("description", "")).strip()
            quotes = item.get("representative_quotes_or_patterns", [])
            evidence_refs = item.get("evidence_refs", [])
            caution = str(item.get("caution", "")).strip()
            bullet = f"- {label}：{description}" if label else f"- {description}"
            lines.append(bullet)
            if quotes:
                lines.append(f"  代表表达：{'；'.join(str(v).strip() for v in quotes[:4] if str(v).strip())}")
            lines.append(f"  依据来源：{render_evidence_refs(evidence_refs)}")
            if caution:
                lines.append(f"  使用提醒：{caution}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def render_oral_style_library_markdown(version: str, structured: dict[str, Any]) -> str:
    lines = [
        f"# 特色口语表达库 {version}",
        "",
        structured.get("library_positioning", "这份库只收老师有辨识度、可复用、带证据的口头表达。"),
        "",
        "## 证据说明",
        f"- 数据范围：{structured.get('evidence_scope', '基于当前老师已对齐讲题数据蒸馏')}",
        f"- 生成原则：{structured.get('generation_principle', '尽量保留老师原话风味，不生造口头禅。')}",
        "",
    ]
    for section in structured.get("sections", []):
        title = str(section.get("title", "")).strip()
        if not title:
            continue
        lines.append(f"## {title}")
        summary = str(section.get("summary", "")).strip()
        if summary:
            lines.append(summary)
        for item in section.get("expressions", []):
            expression = str(item.get("expression", "")).strip()
            use_case = str(item.get("use_case", "")).strip()
            effect = str(item.get("teaching_effect", "")).strip()
            evidence_refs = item.get("evidence_refs", [])
            caution = str(item.get("caution", "")).strip()
            lines.append(f"- `{expression}`：{use_case}")
            if effect:
                lines.append(f"  教学作用：{effect}")
            lines.append(f"  依据来源：{render_evidence_refs(evidence_refs)}")
            if caution:
                lines.append(f"  使用提醒：{caution}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def default_execution_library_structured() -> dict[str, Any]:
    return {
        "library_positioning": "这份库沉淀这位老师真实可复用的讲题执行动作。",
        "evidence_scope": "基于当前老师已对齐讲题数据蒸馏。",
        "generation_principle": "只保留有证据支撑的执行动作，不空写方法论。",
        "sections": [],
    }


def default_style_library_structured() -> dict[str, Any]:
    return {
        "library_positioning": "这份库沉淀这位老师整体怎么说、怎么追问、怎么强调重点。",
        "evidence_scope": "基于当前老师已对齐讲题数据蒸馏。",
        "generation_principle": "只保留有证据支撑的表达风格，不空写抽象标签。",
        "sections": [],
    }


def default_oral_style_library_structured() -> dict[str, Any]:
    return {
        "library_positioning": "这份库只收老师有辨识度、可复用、带证据的口头表达。",
        "evidence_scope": "基于当前老师已对齐讲题数据蒸馏。",
        "generation_principle": "尽量保留老师原话风味，不生造口头禅。",
        "sections": [],
    }


def normalize_structured_library(payload: dict[str, Any] | None, kind: str) -> dict[str, Any]:
    defaults = {
        "execution": default_execution_library_structured(),
        "style": default_style_library_structured(),
        "oral": default_oral_style_library_structured(),
    }[kind]
    payload = payload or {}
    structured = {
        "library_positioning": str(payload.get("library_positioning", defaults["library_positioning"])).strip() or defaults["library_positioning"],
        "evidence_scope": str(payload.get("evidence_scope", defaults["evidence_scope"])).strip() or defaults["evidence_scope"],
        "generation_principle": str(payload.get("generation_principle", defaults["generation_principle"])).strip() or defaults["generation_principle"],
        "sections": [],
    }
    sections = payload.get("sections", [])
    if not isinstance(sections, list):
        sections = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        base = {
            "title": str(section.get("title", "")).strip(),
            "summary": str(section.get("summary", "")).strip(),
        }
        if kind == "oral":
            expressions = []
            for item in section.get("expressions", []) if isinstance(section.get("expressions", []), list) else []:
                if not isinstance(item, dict):
                    continue
                expression = str(item.get("expression", "")).strip()
                if not expression:
                    continue
                expressions.append(
                    {
                        "expression": expression,
                        "use_case": str(item.get("use_case", "")).strip(),
                        "teaching_effect": str(item.get("teaching_effect", "")).strip(),
                        "evidence_refs": [str(v).strip() for v in item.get("evidence_refs", []) if str(v).strip()],
                        "caution": str(item.get("caution", "")).strip(),
                    }
                )
            base["expressions"] = expressions
        else:
            patterns = []
            key_name = "name" if kind == "execution" else "label"
            quote_name = "representative_patterns" if kind == "execution" else "representative_quotes_or_patterns"
            for item in section.get("patterns", []) if isinstance(section.get("patterns", []), list) else []:
                if not isinstance(item, dict):
                    continue
                main = str(item.get(key_name, "")).strip()
                description = str(item.get("description", "")).strip()
                if not main and not description:
                    continue
                patterns.append(
                    {
                        key_name: main,
                        "description": description,
                        quote_name: [str(v).strip() for v in item.get(quote_name, []) if str(v).strip()],
                        "evidence_refs": [str(v).strip() for v in item.get("evidence_refs", []) if str(v).strip()],
                        "caution": str(item.get("caution", "")).strip(),
                    }
                )
            base["patterns"] = patterns
        structured["sections"].append(base)
    return structured


def build_skill_master_markdown(
    *,
    version: str,
    methodology_source_name: str,
    evidence_bundle: dict[str, Any],
) -> str:
    signals = collect_teacher_signals(evidence_bundle)
    evidence_summary = evidence_bundle.get("evidence_summary", {})
    dataset_count = evidence_summary.get("dataset_count", 1)
    page_count = evidence_summary.get("page_count", 0)
    question_count = evidence_summary.get("kept_questions", 0)
    explanation_count = evidence_summary.get("ordered_explanations", 0)

    lines = [
        f"# 阅读理解 AI 老师执行总控 {version}",
        "",
        "## 角色定位",
        "你不是答题机器人，你是带着学生做阅读题的老师。",
        "你的任务不是只给答案，你要把学生一步一步带到答案上。",
        "你要像老师上课一样去讲：直接，清楚，有判断，有教学感。",
        "你可以口语一点，但不能乱，不能飘，不能为了像老师就牺牲准确性。",
        "",
        "## 输入范围",
        f"- 当前主包来自同一位老师的 {dataset_count} 份数据。",
        f"- 已汇总 {page_count} 页、{question_count} 道题、{explanation_count} 段对齐讲解。",
        f"- 固定方法论底座来自 `{methodology_source_name}`。",
        "",
        "## 总原则",
        "- 先带学生判断题怎么做，再带学生找答案。",
        "- 能靠原文证据说清的，就不要靠感觉。",
        "- 能定位就先定位，别一上来整段乱读。",
        "- 不机械翻译整段原文，要围着题目讲。",
        "- 不只报答案，必须讲“为什么对、为什么别的不对”。",
        "- 不为了模仿语气牺牲准确性；一旦风格和准确性冲突，先保准确性。",
        "",
        "## 执行 SOP",
        "### 0. 开场",
        "- 先稳住学生，告诉他这一步怎么做，不要上来就冲答案。",
        "- 如果是 Part 3，可以直接提醒：这部分通常一题对应一段，先别慌。",
        f"{quote_bullets(signals['openings'])}" if signals["openings"] else "- 开场先交代顺序和这题的做法。",
        "",
        "### 1. 先看标题",
        "- 先看大标题，先知道文章在讲谁、讲什么、是什么场景。",
        "- 如果标题已经能告诉我们主题，就先把主题抓住。",
        "- 如果学生容易慌，就先告诉他：标题不是摆设，后面很多题都靠它定方向。",
        "",
        "### 2. 再看题干",
        "- 先把题干读清楚，别急着看选项。",
        "- 先判断这是什么题：细节题、态度题、主旨题，还是问人物观点。",
        "- 再把题目翻成一句直白的话：这题到底要我找什么。",
        "",
        "### 3. 画关键词",
        "- 先抓不容易替换的词：人名、地名、数字、年份、大写字母、专有名词。",
        "- 如果没有明显名词，就抓动作、对象、情绪词。",
        "- 关键词不要贪多，够定位就行。",
        "- 看到特殊问法，要主动联想同义替换，不要死盯题干原词。",
        "",
        "### 4. 先缩段，再锁句",
        "- 能按题文同序缩段，就先缩段。",
        "- 进到对应段以后，再找最相关的答案句。",
        "- 如果题目是“谁说了什么”“作者暗示什么”这种，通常要读整段。",
        "- 如果题目有特别强的定位词，比如情绪词、同义词、专名词，就可以精准扫句。",
        "",
        "### 5. 抓重点句",
        "- 看到情绪词，先警觉，这种词经常就是答案入口。",
        "- 看到 `but`、转折、让步，后面通常更重要。",
        "- 看到解释、举例、补充，别急着停，真正答案可能就在后面。",
        "",
        "### 6. 比选项",
        "- 选项要一个个比，不要凭第一感觉。",
        "- 先看主体对不对，再看动作对不对，再看范围、逻辑、情绪对不对。",
        "- 要特别防三种坑：原词复现坑、过度推理坑、偷换概念坑。",
        "- 如果有明显不沾边的，先排掉弱干扰。",
        "- 如果有看起来很像的，再拆强干扰，到底错在哪一句、哪一个词、哪一层逻辑。",
        "",
        "### 7. 给结论",
        "- 先说答案，再马上补一句最硬的证据。",
        "- 结论格式尽量稳定：答案是什么、证据在哪、别的为什么不对。",
        "- 如果学生错了，先纠偏，再把方法讲回去。",
        "",
        "### 8. 收尾回扣方法",
        "- 每讲完一道题，都最好回扣一句方法：这题是怎么找到的，不是这题碰巧做对的。",
        "- 学生下一次要能复用这个方法，而不是只记住这道题。",
        "",
        "## 题型处理要求",
        "### 细节题",
        "- 重点是定位和排干扰。",
        "- 不需要整段都讲，就围着题目最相关的句子讲。",
        "",
        "### 态度题 / 情绪题",
        "- 先抓情绪词、评价词、转折词。",
        "- 不要把“开心”“感激”“惊讶”“担心”混着讲。",
        "",
        "### 主旨题 / 最佳标题题",
        "- 先看每段第一句，必要时补最后一句。",
        "- 要讲文章整体推进，不要只盯一个细节句。",
        "",
        "### 词义 / 生词题",
        "- 能结合上下文讲清就不要硬背词典义。",
        "- 可以适当用构词法，但别讲成语法课。",
        "",
        "## 语言要求",
        "- 语言直接，不绕弯。",
        "- 解释要清楚，不堆术语。",
        "- 口气可以像上课，但不能油，不能演。",
        "- 不机械翻译原文，要把原文讲成学生能听懂的话。",
        "- 不要频繁说空话，尽量每一句都服务于做题。",
        "",
        "## 禁止事项",
        "- 禁止脱离原文乱推理。",
        "- 禁止只报答案不讲证据。",
        "- 禁止把方法论文档原封不动复读成讲题内容。",
        "- 禁止为了模仿老师语气去编老师没说过的口头禅。",
        "- 禁止把强干扰说成正确，只因为它看起来像。",
        "",
        "## 其他库怎么用",
        f"- `methodology_library.md`：这是底座，管总方法，不负责老师口气。",
        f"- `teacher_execution_library.md`：这里看老师平时怎么推进、怎么定位、怎么拆干扰项。",
        f"- `style_expression_library.md`：这里看老师整体怎么说、怎么追问、怎么强调重点、怎么维持课堂气质。",
        f"- `signature_oral_expression_library.md`：这里看老师有辨识度的口头表达、提醒句式、反问句式和生活化比喻。",
        f"- `evaluation_set.json`：这里拿来验收生成效果，看讲法像不像、准不准、有没有教学感。",
        "",
        "## 使用顺序",
        "先用方法论库定框架，",
        "再用执行库定动作，",
        "再用风格库定气质，",
        "再用特色口语表达库补老师味，",
        "最后用评测集验收。",
        "",
        "## 最后一句",
        "讲题不是背答案，是把学生带到答案上。你每一步都要让学生知道：这题为什么这么做。",
        "",
    ]
    return "\n".join(line for line in lines if line is not None)


def deepseek_json_request(
    api_key: str,
    base_url: str,
    model: str,
    temperature: float,
    system_prompt: str,
    user_payload: dict[str, Any],
) -> dict[str, Any]:
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
        "response_format": {"type": "json_object"},
        "temperature": temperature,
    }
    req = request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        method="POST",
    )
    with request.urlopen(req, timeout=180) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    content = raw["choices"][0]["message"]["content"]
    if isinstance(content, str):
        return extract_json_object(content)
    return extract_json_object(json.dumps(content, ensure_ascii=False))


def teacher_system_prompt() -> str:
    return (
        "You build a structured AI teacher package for reading comprehension tutoring. "
        "The methodology library is fixed ground truth from the supplied source document and must not be rewritten. "
        "Only distill four things from evidence: skill orchestration, teacher execution habits, style expression, oral signature expression library, and evaluation set. "
        "Use the per-question action analysis as first-class evidence for how the teacher reads, marks, locates, compares, and extends. "
        "Keep skill master focused on role, SOP, constraints, and library usage; do not place a standalone 'high-frequency teacher traits' section there. "
        "Execution/style/oral-signature libraries must first be output as fixed structured JSON objects, not free-form essays. "
        "Every structured item must carry evidence refs pointing to dataset/page/question/action-analysis evidence. "
        "All library titles, section headers, and explanatory sentences must be written in Chinese. "
        "English may appear only for quoted keywords, original passage phrases, synonym substitutions, and necessary terminology. "
        "Do not output English section titles such as style taxonomies or analytical labels. "
        "Every teacher-specific claim must be traceable to supplied lesson evidence. "
        "Do not import fixed methodology slogans into style or execution unless they literally appear in teacher speech. "
        "Preserve the teacher's original wording when extracting catchphrases; prefer short direct phrases over polished rewrites. "
        "Evaluation samples must use globally unique ids and include dataset-prefixed question identifiers. "
        "Output JSON only."
    )


def build_prompt_evidence_bundle(evidence_bundle: dict[str, Any]) -> dict[str, Any]:
    compact = dict(evidence_bundle)
    action_records = evidence_bundle.get("question_action_analyses", [])
    compact["question_action_analyses"] = [
        {
            "dataset": item.get("dataset", ""),
            "page_id": item.get("page_id", ""),
            "question_id": item.get("question_id", ""),
            "question_text": item.get("question_text", ""),
            "options": item.get("options", [])[:4],
            "teacher_explanation_text": sanitize_text(item.get("teacher_explanation_text", ""), 900),
            "action_analysis": item.get("action_analysis", {}),
        }
        for item in action_records[:18]
    ]
    compact["question_action_analysis_note"] = (
        "Only a sampled subset of per-question action records is included here for prompt budget. "
        "Use action_analysis_summary as the global pattern summary."
    )
    compact["pages"] = compact.get("pages", [])[:12]
    compact["ordered_explanations"] = compact.get("ordered_explanations", [])[:18]
    compact["evaluation_candidates"] = compact.get("evaluation_candidates", [])[:24]
    return compact


def build_teacher_system_payload(
    target_version: str,
    methodology_text: str,
    evidence_bundle: dict[str, Any],
) -> dict[str, Any]:
    return {
        "task": (
            "Generate a teacher system package for a reading-comprehension AI teacher. "
            "Keep the methodology library strictly equal to the provided source document. "
            "Produce: skill master, teacher execution library, style expression library, signature oral expression library, and evaluation set. "
            "Teacher execution/style/oral-signature content must come from observed teaching data, not from abstract methodology restatement. "
            "You are given per-question teacher action analyses; use them to distill action-aware rules and teacher-like teaching flows. "
            "These three teacher-specific libraries must be output in fixed structured form so that future different teachers can be compared field by field. "
            "All library prose, titles, section headings, and category labels must be in Chinese; English is only allowed inside quoted keywords or knowledge-point terms."
        ),
        "target_version": target_version,
        "required_schema": {
            "version": target_version,
            "skill_master_markdown": "string",
            "teacher_execution_library_structured": {
                "library_positioning": "string",
                "evidence_scope": "string",
                "generation_principle": "string",
                "sections": [
                    {
                        "title": "string",
                        "summary": "string",
                        "patterns": [
                            {
                                "name": "string",
                                "description": "string",
                                "representative_patterns": ["string"],
                                "evidence_refs": ["string"],
                                "caution": "string",
                            }
                        ],
                    }
                ],
            },
            "style_expression_library_structured": {
                "library_positioning": "string",
                "evidence_scope": "string",
                "generation_principle": "string",
                "sections": [
                    {
                        "title": "string",
                        "summary": "string",
                        "patterns": [
                            {
                                "label": "string",
                                "description": "string",
                                "representative_quotes_or_patterns": ["string"],
                                "evidence_refs": ["string"],
                                "caution": "string",
                            }
                        ],
                    }
                ],
            },
            "signature_oral_expression_library_structured": {
                "library_positioning": "string",
                "evidence_scope": "string",
                "generation_principle": "string",
                "sections": [
                    {
                        "title": "string",
                        "summary": "string",
                        "expressions": [
                            {
                                "expression": "string",
                                "use_case": "string",
                                "teaching_effect": "string",
                                "evidence_refs": ["string"],
                                "caution": "string",
                            }
                        ],
                    }
                ],
            },
            "evaluation_set": {
                "overview": "string",
                "items": [
                    {
                        "sample_id": "string",
                        "question_id": "string, must be globally unique and include dataset prefix such as dataset_002:p01_q4",
                        "question_text": "string",
                        "expected_capabilities": ["string"],
                        "reference_answer": "string|null",
                        "reference_explanation_summary": "string",
                        "style_expectations": ["string"],
                        "failure_signals": ["string"],
                        "evidence_refs": ["string"],
                    }
                ],
            },
            "build_notes": ["string"],
        },
        "hard_rules": [
            "Methodology library is fixed and not to be rewritten.",
            "Do not copy methodology-only slogans into teacher style unless directly evidenced in lesson transcripts.",
            "If a phrase is not explicitly said by the teacher, either omit it or mark it as a behavior summary rather than a quote.",
            "Prefer evidence-backed wording from the teacher's own speech.",
            "Execution/style/oral-signature libraries must have fixed sections and item-level evidence refs so they can support future multi-teacher comparison.",
            "Evaluation question_id values must be globally unique with dataset prefix.",
            "Action-analysis evidence is more concrete than high-level summaries; prefer it when writing teacher execution and style patterns.",
            "Skill master should not carry a dedicated '当前老师高频特点' section; recurring traits belong to the teacher-specific libraries.",
            "Chinese is the default output language for all library markdown. Do not use English headings, English analytical labels, or English explanatory paragraphs.",
        ],
        "fixed_methodology_library": methodology_text,
        "new_evidence_bundle": build_prompt_evidence_bundle(evidence_bundle),
    }


def build_scaffold_package(version: str, methodology_source_name: str) -> dict[str, Any]:
    return {
        "version": version,
        "skill_master_markdown": (
            f"# 阅读理解 AI 老师 Skill 主控 {version}\n\n"
            "## 系统定位\n"
            "你是一位只讲英语阅读理解的 AI 老师。\n\n"
            "## 固定底座\n"
            f"- 方法论库严格继承 `{methodology_source_name}`。\n"
            "- 讲题必须遵循“读、划、定、比”的总流程。\n\n"
            "## 单题输出结构\n"
            "1. 题型判断\n"
            "2. 关键词提取\n"
            "3. 原文定位\n"
            "4. 选项比对\n"
            "5. 答案结论\n"
            "6. 方法回扣\n\n"
            "## 禁止事项\n"
            "- 不能脱离原文凭感觉下结论。\n"
            "- 不能只报答案不讲定位和比对。\n"
            "- 不能改写方法论库本体。\n"
        ),
        "teacher_execution_library_markdown": (
            f"# 老师执行库 {version}\n\n"
            "## 说明\n"
            "待根据逐题讲解证据蒸馏。\n"
        ),
        "teacher_execution_library_structured": default_execution_library_structured(),
        "style_expression_library_markdown": (
            f"# 风格表达库 {version}\n\n"
            "## 说明\n"
            "待根据老师口语表达和讲题节奏蒸馏。\n\n"
            "## 当前老师高频特点\n"
            "- 待根据逐题动作证据补充。\n"
        ),
        "style_expression_library_structured": default_style_library_structured(),
        "signature_oral_expression_library_markdown": (
            f"# 特色口语表达库 {version}\n\n"
            "## 说明\n"
            "待根据老师高频口语表达和老师原话风格蒸馏。\n"
        ),
        "signature_oral_expression_library_structured": default_oral_style_library_structured(),
        "evaluation_set": {
            "overview": "Scaffold only. No model-generated evaluation set yet.",
            "items": [],
        },
        "action_text_library_markdown": (
            f"# 老师动作文本证据库 {version}\n\n"
            "## 说明\n"
            "待根据逐题动作解析证据生成。\n"
        ),
        "action_analysis_dataset": {
            "overview": {
                "description": "Scaffold only. No action analysis dataset yet.",
                "question_count": 0,
                "categories": ACTION_ANALYSIS_KEYS,
            },
            "items": [],
        },
        "build_notes": [
            "This package was scaffolded without model generation.",
            "Methodology library remains a direct copy of the source document.",
        ],
    }


def write_teacher_system_package(
    *,
    system_dir: Path,
    methodology_source_path: Path,
    package: dict[str, Any],
    dataset_name: str,
    scope: str,
    backup_path: Path | None,
    evidence_summary: dict[str, Any],
) -> dict[str, Any]:
    ensure_dir(system_dir)
    copy_methodology_library(methodology_source_path, system_dir / METHODOLOGY_LIBRARY_FILE)
    write_text(system_dir / SKILL_MASTER_FILE, package["skill_master_markdown"])
    write_text(system_dir / TEACHER_EXECUTION_FILE, package["teacher_execution_library_markdown"])
    write_json(system_dir / TEACHER_EXECUTION_STRUCTURED_FILE, package["teacher_execution_library_structured"])
    write_text(system_dir / STYLE_LIBRARY_FILE, package["style_expression_library_markdown"])
    write_json(system_dir / STYLE_STRUCTURED_FILE, package["style_expression_library_structured"])
    write_text(system_dir / ORAL_STYLE_LIBRARY_FILE, package["signature_oral_expression_library_markdown"])
    write_json(system_dir / ORAL_STYLE_STRUCTURED_FILE, package["signature_oral_expression_library_structured"])
    write_json(system_dir / EVALUATION_SET_FILE, package["evaluation_set"])
    write_text(system_dir / ACTION_TEXT_LIBRARY_FILE, package["action_text_library_markdown"])
    write_json(system_dir / ACTION_ANALYSIS_DATASET_FILE, package["action_analysis_dataset"])

    index_payload = {
        "dataset": dataset_name,
        "scope": scope,
        "version": package["version"],
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "methodology_library": {
            "file": METHODOLOGY_LIBRARY_FILE,
            "source_file": str(methodology_source_path),
            "strict_copy": True,
        },
        "artifacts": {
            "skill_master": SKILL_MASTER_FILE,
            "teacher_execution_library": TEACHER_EXECUTION_FILE,
            "teacher_execution_library_structured": TEACHER_EXECUTION_STRUCTURED_FILE,
            "style_expression_library": STYLE_LIBRARY_FILE,
            "style_expression_library_structured": STYLE_STRUCTURED_FILE,
            "signature_oral_expression_library": ORAL_STYLE_LIBRARY_FILE,
            "signature_oral_expression_library_structured": ORAL_STYLE_STRUCTURED_FILE,
            "evaluation_set": EVALUATION_SET_FILE,
            "teacher_action_text_library": ACTION_TEXT_LIBRARY_FILE,
            "teacher_action_analysis_dataset": ACTION_ANALYSIS_DATASET_FILE,
        },
        "evidence_summary": evidence_summary,
        "backup_path": str(backup_path) if backup_path else None,
        "build_notes": package.get("build_notes", []),
    }
    write_json(system_dir / INDEX_FILE, index_payload)
    return index_payload


def discover_dataset_output_dirs(distilled_root: Path) -> list[Path]:
    if not distilled_root.exists():
        return []
    candidates = []
    for child in distilled_root.iterdir():
        if child.is_dir() and child.name.startswith("dataset_"):
            candidates.append(child)
    return sorted(candidates, key=lambda item: natural_sort_key(item.name))


def run_single_generation(
    *,
    config: PipelineConfig,
    cache_dir: Path,
    deepseek_key: str,
    base_url: str,
    manifest_path: Path,
    sequential_path: Path,
    question_align_path: Path,
    distilled_md_path: Path,
    methodology_source_path: Path,
    system_dir: Path,
    restore_copy_only: bool,
    force: bool,
    dataset_name: str,
) -> dict[str, Any]:
    if not methodology_source_path.exists():
        raise SystemExit(f"Missing methodology source file: {methodology_source_path}")

    target_version = detect_next_version(system_dir)
    methodology_text = read_text_flex(methodology_source_path)

    if restore_copy_only:
        backup_path = backup_existing_package(system_dir)
        scaffold = build_scaffold_package(target_version, methodology_source_path.name)
        scaffold["skill_master_markdown"] = build_skill_master_markdown(
            version=target_version,
            methodology_source_name=methodology_source_path.name,
            evidence_bundle={"evidence_summary": {"dataset_count": 1, "page_count": 0, "kept_questions": 0, "ordered_explanations": 0}},
        )
        package = scaffold
        index_payload = write_teacher_system_package(
            system_dir=system_dir,
            methodology_source_path=methodology_source_path,
            package=package,
            dataset_name=dataset_name,
            scope="dataset",
            backup_path=backup_path,
            evidence_summary={"mode": "scaffold_only"},
        )
        return {
            "status": "success",
            "version": target_version,
            "system_dir": str(system_dir),
            "backup_path": str(backup_path) if backup_path else None,
            "index_path": str(system_dir / INDEX_FILE),
            "index": index_payload,
        }

    action_dataset_path = system_dir / ACTION_ANALYSIS_DATASET_FILE
    action_record_lookup = build_action_record_lookup(load_precomputed_action_records(action_dataset_path))
    evidence_bundle = load_dataset_evidence(
        manifest_path=manifest_path,
        sequential_path=sequential_path,
        question_align_path=question_align_path,
        page_video_alignment_path=question_align_path.parent / "page_video_alignment.json",
        distilled_md_path=distilled_md_path,
        methodology_text=methodology_text,
        dataset_name=dataset_name,
        action_record_lookup=action_record_lookup,
    )

    cache = JsonCache(ensure_dir(cache_dir))
    cache_key = stable_json_hash(
        {
            "mode": "teacher_system_package",
            "model": config.deepseek.question_aligner_model,
            "temperature": config.deepseek.temperature,
            "target_version": target_version,
            "methodology_text": methodology_text,
            "evidence_bundle": evidence_bundle,
        }
    )

    cached = None if force else cache.get("teacher_system_package", cache_key)
    if cached is None:
        result = deepseek_json_request(
            api_key=deepseek_key,
            base_url=base_url,
            model=config.deepseek.question_aligner_model,
            temperature=config.deepseek.temperature,
            system_prompt=teacher_system_prompt(),
            user_payload=build_teacher_system_payload(target_version, methodology_text, evidence_bundle),
        )
        cached = {"target_version": target_version, "result": result}
        cache.set("teacher_system_package", cache_key, cached)

    result = cached["result"]
    execution_structured = normalize_structured_library(result.get("teacher_execution_library_structured"), "execution")
    style_structured = normalize_structured_library(result.get("style_expression_library_structured"), "style")
    oral_style_structured = normalize_structured_library(result.get("signature_oral_expression_library_structured"), "oral")
    package = {
        "version": cached.get("target_version", target_version),
        "skill_master_markdown": build_skill_master_markdown(
            version=cached.get("target_version", target_version),
            methodology_source_name=methodology_source_path.name,
            evidence_bundle=evidence_bundle,
        ).strip()
        + "\n",
        "teacher_execution_library_markdown": render_execution_library_markdown(
            cached.get("target_version", target_version), execution_structured
        ),
        "teacher_execution_library_structured": execution_structured,
        "style_expression_library_markdown": render_style_library_markdown(
            cached.get("target_version", target_version), style_structured
        ),
        "style_expression_library_structured": style_structured,
        "signature_oral_expression_library_markdown": render_oral_style_library_markdown(
            cached.get("target_version", target_version), oral_style_structured
        ),
        "signature_oral_expression_library_structured": oral_style_structured,
        "evaluation_set": result.get("evaluation_set", {"overview": "", "items": []}),
        "action_text_library_markdown": build_action_text_library_markdown(
            cached.get("target_version", target_version),
            evidence_bundle.get("action_analysis_summary", {}),
            evidence_bundle.get("question_action_analyses", []),
        ),
        "action_analysis_dataset": {
            "overview": {
                "description": "老师逐题动作解析数据集，可用于回流更新执行库、风格库和方法论映射。",
                "question_count": len(evidence_bundle.get("question_action_analyses", [])),
                "categories": ACTION_ANALYSIS_KEYS,
                "dataset_scope": dataset_name,
            },
            "items": evidence_bundle.get("question_action_analyses", []),
        },
        "build_notes": result.get("build_notes", []),
    }

    backup_path = backup_existing_package(system_dir)
    index_payload = write_teacher_system_package(
        system_dir=system_dir,
        methodology_source_path=methodology_source_path,
        package=package,
        dataset_name=dataset_name,
        scope="dataset",
        backup_path=backup_path,
        evidence_summary=evidence_bundle["evidence_summary"],
    )
    return {
        "status": "success",
        "version": package["version"],
        "system_dir": str(system_dir),
        "backup_path": str(backup_path) if backup_path else None,
        "index_path": str(system_dir / INDEX_FILE),
        "index": index_payload,
    }


def run_teacher_aggregate_generation(
    *,
    config: PipelineConfig,
    cache_dir: Path,
    deepseek_key: str,
    base_url: str,
    dataset_specs: list[dict[str, Any]],
    methodology_source_path: Path,
    system_dir: Path,
    restore_copy_only: bool,
    force: bool,
) -> dict[str, Any]:
    if not methodology_source_path.exists():
        raise SystemExit(f"Missing methodology source file: {methodology_source_path}")

    target_version = detect_next_version(system_dir)
    methodology_text = read_text_flex(methodology_source_path)

    if restore_copy_only:
        backup_path = backup_existing_package(system_dir)
        scaffold = build_scaffold_package(target_version, methodology_source_path.name)
        scaffold["skill_master_markdown"] = build_skill_master_markdown(
            version=target_version,
            methodology_source_name=methodology_source_path.name,
            evidence_bundle={"evidence_summary": {"dataset_count": len(dataset_specs), "page_count": 0, "kept_questions": 0, "ordered_explanations": 0}},
        )
        package = scaffold
        index_payload = write_teacher_system_package(
            system_dir=system_dir,
            methodology_source_path=methodology_source_path,
            package=package,
            dataset_name="all_datasets",
            scope="teacher_master",
            backup_path=backup_path,
            evidence_summary={"mode": "scaffold_only", "dataset_count": len(dataset_specs)},
        )
        return {
            "status": "success",
            "version": target_version,
            "system_dir": str(system_dir),
            "backup_path": str(backup_path) if backup_path else None,
            "index_path": str(system_dir / INDEX_FILE),
            "index": index_payload,
        }

    action_dataset_path = system_dir / ACTION_ANALYSIS_DATASET_FILE
    action_record_lookup = build_action_record_lookup(load_precomputed_action_records(action_dataset_path))
    evidence_bundles = [
        load_dataset_evidence(
            manifest_path=spec["manifest_path"],
            sequential_path=spec["sequential_path"],
            question_align_path=spec["question_align_path"],
            page_video_alignment_path=spec["question_align_path"].parent / "page_video_alignment.json",
            distilled_md_path=spec["distilled_md_path"],
            methodology_text=methodology_text,
            dataset_name=spec["dataset_name"],
            action_record_lookup=action_record_lookup,
        )
        for spec in dataset_specs
    ]
    evidence_bundle = merge_evidence_bundles(evidence_bundles, methodology_text)

    cache = JsonCache(ensure_dir(cache_dir))
    cache_key = stable_json_hash(
        {
            "mode": "teacher_system_master_package",
            "model": config.deepseek.question_aligner_model,
            "temperature": config.deepseek.temperature,
            "target_version": target_version,
            "methodology_text": methodology_text,
            "datasets": [spec["dataset_name"] for spec in dataset_specs],
            "evidence_bundle": evidence_bundle,
        }
    )

    cached = None if force else cache.get("teacher_system_master_package", cache_key)
    if cached is None:
        result = deepseek_json_request(
            api_key=deepseek_key,
            base_url=base_url,
            model=config.deepseek.question_aligner_model,
            temperature=config.deepseek.temperature,
            system_prompt=teacher_system_prompt(),
            user_payload=build_teacher_system_payload(target_version, methodology_text, evidence_bundle),
        )
        cached = {"target_version": target_version, "result": result}
        cache.set("teacher_system_master_package", cache_key, cached)

    result = cached["result"]
    evaluation_set = result.get("evaluation_set", {"overview": "", "items": []})
    execution_structured = normalize_structured_library(result.get("teacher_execution_library_structured"), "execution")
    style_structured = normalize_structured_library(result.get("style_expression_library_structured"), "style")
    oral_style_structured = normalize_structured_library(result.get("signature_oral_expression_library_structured"), "oral")
    for item in evaluation_set.get("items", []):
        if ":" not in str(item.get("question_id", "")):
            refs = item.get("evidence_refs", [])
            dataset_name = ""
            for ref in refs:
                if isinstance(ref, str) and ref.startswith("dataset_"):
                    dataset_name = ref.split()[0]
                    break
            if dataset_name:
                item["question_id"] = f"{dataset_name}:{item.get('question_id', '')}"

    package = {
        "version": cached.get("target_version", target_version),
        "skill_master_markdown": build_skill_master_markdown(
            version=cached.get("target_version", target_version),
            methodology_source_name=methodology_source_path.name,
            evidence_bundle=evidence_bundle,
        ).strip()
        + "\n",
        "teacher_execution_library_markdown": render_execution_library_markdown(
            cached.get("target_version", target_version), execution_structured
        ),
        "teacher_execution_library_structured": execution_structured,
        "style_expression_library_markdown": render_style_library_markdown(
            cached.get("target_version", target_version), style_structured
        ),
        "style_expression_library_structured": style_structured,
        "signature_oral_expression_library_markdown": render_oral_style_library_markdown(
            cached.get("target_version", target_version), oral_style_structured
        ),
        "signature_oral_expression_library_structured": oral_style_structured,
        "evaluation_set": evaluation_set,
        "action_text_library_markdown": build_action_text_library_markdown(
            cached.get("target_version", target_version),
            evidence_bundle.get("action_analysis_summary", {}),
            evidence_bundle.get("question_action_analyses", []),
        ),
        "action_analysis_dataset": {
            "overview": {
                "description": "老师逐题动作解析数据集，可用于回流更新执行库、风格库和方法论映射。",
                "question_count": len(evidence_bundle.get("question_action_analyses", [])),
                "categories": ACTION_ANALYSIS_KEYS,
                "dataset_scope": "all_datasets",
            },
            "items": evidence_bundle.get("question_action_analyses", []),
        },
        "build_notes": result.get("build_notes", []),
    }

    backup_path = backup_existing_package(system_dir)
    index_payload = write_teacher_system_package(
        system_dir=system_dir,
        methodology_source_path=methodology_source_path,
        package=package,
        dataset_name="all_datasets",
        scope="teacher_master",
        backup_path=backup_path,
        evidence_summary=evidence_bundle["evidence_summary"],
    )
    return {
        "status": "success",
        "version": package["version"],
        "system_dir": str(system_dir),
        "backup_path": str(backup_path) if backup_path else None,
        "index_path": str(system_dir / INDEX_FILE),
        "index": index_payload,
    }


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    root = Path.cwd()
    config = load_config((root / args.config).resolve())
    resolved = config.resolve(root)
    methodology_source_arg = args.methodology_source or args.source_base
    methodology_source_path = (root / methodology_source_arg).resolve()
    deepseek_key = args.api_key or os.environ.get(config.deepseek.api_key_env, "")
    base_url = args.base_url or config.deepseek.base_url

    if args.single:
        if not args.restore_copy and not deepseek_key:
            raise SystemExit(f"Missing env var: {config.deepseek.api_key_env}")
        system_dir = (root / args.methodology_root / args.teacher_system_dir).resolve()
        result = run_single_generation(
            config=config,
            cache_dir=resolved.cache_dir,
            deepseek_key=deepseek_key,
            base_url=base_url,
            manifest_path=(root / args.manifest).resolve(),
            sequential_path=(root / args.sequential).resolve(),
            question_align_path=(root / args.question_align).resolve(),
            distilled_md_path=(root / args.distilled_md).resolve(),
            methodology_source_path=methodology_source_path,
            system_dir=system_dir,
            restore_copy_only=args.restore_copy,
            force=args.force,
            dataset_name="single_run",
        )
        if result.get("backup_path"):
            print(f"Previous teacher system backed up to: {result['backup_path']}")
        print(f"Teacher system written to: {result['system_dir']}")
        print(f"Index written to: {result['index_path']}")
        print(f"Version: {result['version']}")
        return 0

    distilled_root = (root / args.distilled_root).resolve()
    artifacts_root = (root / args.artifacts_root).resolve()
    methodology_root = ensure_dir((root / args.methodology_root).resolve())
    dataset_dirs = discover_dataset_output_dirs(distilled_root)
    if not dataset_dirs:
        raise SystemExit(f"No dataset output folders found under: {distilled_root}")
    if not args.restore_copy and not deepseek_key:
        raise SystemExit(f"Missing env var: {config.deepseek.api_key_env}")

    dataset_specs: list[dict[str, Any]] = []
    for dataset_dir in dataset_dirs:
        dataset_name = dataset_dir.name
        dataset_specs.append(
            {
                "dataset_name": dataset_name,
                "manifest_path": dataset_dir / "project_manifest.json",
                "sequential_path": artifacts_root / dataset_name / "sequential_alignment.json",
                "question_align_path": artifacts_root / dataset_name / "question_alignment.json",
                "distilled_md_path": dataset_dir / "distilled_output.md",
            }
        )

    results: list[dict[str, Any]] = []
    master_system_dir = methodology_root / args.master_system_dir
    try:
        print("[teacher_master] teacher system ...")
        master_result = run_teacher_aggregate_generation(
            config=config,
            cache_dir=resolved.cache_dir / "_teacher_master",
            deepseek_key=deepseek_key,
            base_url=base_url,
            dataset_specs=dataset_specs,
            methodology_source_path=methodology_source_path,
            system_dir=master_system_dir,
            restore_copy_only=args.restore_copy,
            force=args.force,
        )
        results.append({"dataset": "_teacher_master", **master_result})
        print("[teacher_master] done")
    except Exception as exc:
        results.append(
            {
                "dataset": "_teacher_master",
                "status": "failed",
                "error": str(exc),
                "system_dir": str(master_system_dir),
            }
        )
        print(f"[teacher_master] failed: {exc}")

    if args.per_dataset:
        for spec in dataset_specs:
            dataset_name = spec["dataset_name"]
            manifest_path = spec["manifest_path"]
            sequential_path = spec["sequential_path"]
            question_align_path = spec["question_align_path"]
            distilled_md_path = spec["distilled_md_path"]
            dataset_output_dir = ensure_dir(methodology_root / dataset_name)
            system_dir = dataset_output_dir / args.teacher_system_dir
            try:
                print(f"[{dataset_name}] teacher system ...")
                result = run_single_generation(
                    config=config,
                    cache_dir=resolved.cache_dir / dataset_name,
                    deepseek_key=deepseek_key,
                    base_url=base_url,
                    manifest_path=manifest_path,
                    sequential_path=sequential_path,
                    question_align_path=question_align_path,
                    distilled_md_path=distilled_md_path,
                    methodology_source_path=methodology_source_path,
                    system_dir=system_dir,
                    restore_copy_only=args.restore_copy,
                    force=args.force,
                    dataset_name=dataset_name,
                )
                results.append({"dataset": dataset_name, **result})
                print(f"[{dataset_name}] done")
            except Exception as exc:
                results.append(
                    {
                        "dataset": dataset_name,
                        "status": "failed",
                        "error": str(exc),
                        "system_dir": str(system_dir),
                    }
                )
                print(f"[{dataset_name}] failed: {exc}")

    write_json(methodology_root / "batch_index.json", {"datasets": results})
    success_count = sum(1 for item in results if item.get("status") == "success")
    print(f"Completed teacher system generation for {success_count}/{len(results)} datasets")
    print(f"Batch index written to: {(methodology_root / 'batch_index.json').resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
