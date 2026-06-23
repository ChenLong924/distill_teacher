from __future__ import annotations

import html
import json
import os
import re
from pathlib import Path
from urllib.parse import quote
from urllib import request


ROOT = Path(__file__).resolve().parent
DISTILLED_ROOT = ROOT / "distilled_output"
ARTIFACTS_ROOT = ROOT / "artifacts"
SOURCE_ROOT = ROOT / "source_materials"
TEACHER_ROOT = ROOT / "methodology_output" / "_teacher_system_master"
OUTPUT_HTML = ROOT / "teacher_showcase_report.html"
ACTION_CACHE_PATH = ROOT / ".cache" / "teacher_action_breakdown_cache.json"
ACTION_DATASET_PATH = TEACHER_ROOT / "teacher_action_analysis_dataset.json"
LEGACY_FLOW_STYLE_KEY = "老师讲解流程及风格表达摘要"
ACTION_ANALYSIS_KEYS = ["读", "划", "定", "比", "其他知识拓展", "老师讲解流程", "特色口语表达风格"]


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def read_json(path: Path):
    return json.loads(read_text(path))


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def rel_url(path: Path) -> str:
    rel = path.resolve().relative_to(ROOT.resolve())
    return quote(rel.as_posix(), safe="/:()_-")


def esc(value: str) -> str:
    return html.escape(value or "")


def nl2br(value: str) -> str:
    return "<br>".join(esc(value).splitlines())


def time_label(seconds: int | float | None) -> str:
    if seconds is None:
        return "-"
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def option_list(options: list[str]) -> str:
    if not options:
        return "<p class='muted'>无选项</p>"
    items = "".join(f"<li>{esc(opt)}</li>" for opt in options)
    return f"<ol class='option-list'>{items}</ol>"


def source_badges(entries: list[str], link_map: dict[str, str] | None = None) -> str:
    if not entries:
        return "<span class='badge muted'>无</span>"
    parts = []
    for item in entries:
        if link_map and item in link_map:
            parts.append(f"<a class='badge badge-link' href='#{esc(link_map[item])}'>{esc(item)}</a>")
        else:
            parts.append(f"<span class='badge'>{esc(item)}</span>")
    return "".join(parts)


def pre_block(title: str, content: str, element_id: str) -> str:
    return (
        f"<section class='library-card' id='{element_id}'>"
        f"<h3>{esc(title)}</h3>"
        f"<pre>{esc(content)}</pre>"
        f"</section>"
    )


def render_library_block(title: str, content: str, element_id: str, link_map: dict[str, str] | None = None) -> str:
    body = esc(content)
    if link_map:
        for ref, anchor in sorted(link_map.items(), key=lambda x: (-len(x[0]), x[0])):
            body = body.replace(
                esc(ref),
                f"<a class='inline-ref' href='#{esc(anchor)}'>{esc(ref)}</a>",
            )
    body = body.replace("\n", "<br>")
    return (
        f"<section class='library-card' id='{element_id}'>"
        f"<h3>{esc(title)}</h3>"
        f"<div class='library-rich'>{body}</div>"
        f"</section>"
    )


def linked_text(value: str, link_map: dict[str, str] | None = None) -> str:
    body = esc(value or "")
    if link_map:
        for ref, anchor in sorted(link_map.items(), key=lambda x: (-len(x[0]), x[0])):
            body = body.replace(
                esc(ref),
                f"<a class='inline-ref' href='#{esc(anchor)}'>{esc(ref)}</a>",
            )
    return body


def linked_badges(entries: list[str], link_map: dict[str, str] | None = None) -> str:
    if not entries:
        return "<span class='badge muted'>无</span>"
    parts = []
    for item in entries:
        text = str(item).strip()
        if not text:
            continue
        anchor = link_map.get(text) if link_map else None
        if anchor:
            parts.append(f"<a class='badge badge-link' href='#{esc(anchor)}'>{esc(text)}</a>")
        else:
            parts.append(f"<span class='badge'>{esc(text)}</span>")
    return "".join(parts) if parts else "<span class='badge muted'>无</span>"


def render_structured_execution_library(title: str, payload: dict, element_id: str, link_map: dict[str, str]) -> str:
    blocks = []
    for section in payload.get("sections", []):
        title_html = esc(section.get("title", ""))
        summary_html = linked_text(section.get("summary", ""), link_map)
        patterns_html = []
        for item in section.get("patterns", []):
            patterns_html.append(
                f"""
                <div class="struct-item">
                  <p><strong>{esc(item.get('name', ''))}</strong>：{linked_text(item.get('description', ''), link_map)}</p>
                  <p><strong>代表表达/动作：</strong>{'；'.join(linked_text(str(v), link_map) for v in item.get('representative_patterns', [])) or '无'}</p>
                  <div class="source-row"><strong>依据来源：</strong>{linked_badges(item.get('evidence_refs', []), link_map)}</div>
                  <p><strong>使用提醒：</strong>{linked_text(item.get('caution', ''), link_map) or '无'}</p>
                </div>
                """
            )
        blocks.append(
            f"""
            <div class="struct-section">
              <h4>{title_html}</h4>
              <p class="muted">{summary_html}</p>
              <div class="struct-list">{''.join(patterns_html)}</div>
            </div>
            """
        )
    return (
        f"<section class='library-card' id='{element_id}'>"
        f"<h3>{esc(title)}</h3>"
        f"<p class='muted'>{linked_text(payload.get('library_positioning', ''), link_map)}</p>"
        f"<p class='muted'>证据范围：{linked_text(payload.get('evidence_scope', ''), link_map)}</p>"
        f"<p class='muted'>生成原则：{linked_text(payload.get('generation_principle', ''), link_map)}</p>"
        f"<div class='library-rich'>{''.join(blocks)}</div>"
        f"</section>"
    )


def render_structured_style_library(title: str, payload: dict, element_id: str, link_map: dict[str, str]) -> str:
    blocks = []
    for section in payload.get("sections", []):
        items_html = []
        for item in section.get("patterns", []):
            items_html.append(
                f"""
                <div class="struct-item">
                  <p><strong>{esc(item.get('label', ''))}</strong>：{linked_text(item.get('description', ''), link_map)}</p>
                  <p><strong>代表表达：</strong>{'；'.join(linked_text(str(v), link_map) for v in item.get('representative_quotes_or_patterns', [])) or '无'}</p>
                  <div class="source-row"><strong>依据来源：</strong>{linked_badges(item.get('evidence_refs', []), link_map)}</div>
                  <p><strong>使用提醒：</strong>{linked_text(item.get('caution', ''), link_map) or '无'}</p>
                </div>
                """
            )
        blocks.append(
            f"""
            <div class="struct-section">
              <h4>{esc(section.get('title', ''))}</h4>
              <p class="muted">{linked_text(section.get('summary', ''), link_map)}</p>
              <div class="struct-list">{''.join(items_html)}</div>
            </div>
            """
        )
    return (
        f"<section class='library-card' id='{element_id}'>"
        f"<h3>{esc(title)}</h3>"
        f"<p class='muted'>{linked_text(payload.get('library_positioning', ''), link_map)}</p>"
        f"<p class='muted'>证据范围：{linked_text(payload.get('evidence_scope', ''), link_map)}</p>"
        f"<p class='muted'>生成原则：{linked_text(payload.get('generation_principle', ''), link_map)}</p>"
        f"<div class='library-rich'>{''.join(blocks)}</div>"
        f"</section>"
    )


def render_structured_oral_library(title: str, payload: dict, element_id: str, link_map: dict[str, str]) -> str:
    blocks = []
    for section in payload.get("sections", []):
        items_html = []
        for item in section.get("expressions", []):
            items_html.append(
                f"""
                <div class="struct-item">
                  <p><strong><code>{esc(item.get('expression', ''))}</code></strong>：{linked_text(item.get('use_case', ''), link_map)}</p>
                  <p><strong>教学作用：</strong>{linked_text(item.get('teaching_effect', ''), link_map) or '无'}</p>
                  <div class="source-row"><strong>依据来源：</strong>{linked_badges(item.get('evidence_refs', []), link_map)}</div>
                  <p><strong>使用提醒：</strong>{linked_text(item.get('caution', ''), link_map) or '无'}</p>
                </div>
                """
            )
        blocks.append(
            f"""
            <div class="struct-section">
              <h4>{esc(section.get('title', ''))}</h4>
              <p class="muted">{linked_text(section.get('summary', ''), link_map)}</p>
              <div class="struct-list">{''.join(items_html)}</div>
            </div>
            """
        )
    return (
        f"<section class='library-card' id='{element_id}'>"
        f"<h3>{esc(title)}</h3>"
        f"<p class='muted'>{linked_text(payload.get('library_positioning', ''), link_map)}</p>"
        f"<p class='muted'>证据范围：{linked_text(payload.get('evidence_scope', ''), link_map)}</p>"
        f"<p class='muted'>生成原则：{linked_text(payload.get('generation_principle', ''), link_map)}</p>"
        f"<div class='library-rich'>{''.join(blocks)}</div>"
        f"</section>"
    )


def extract_json_object(text: str) -> dict:
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.S)
    if fenced:
        return json.loads(fenced.group(1))
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return json.loads(text[start : end + 1])
    raise ValueError("No JSON object found in model response")


def deepseek_json(system_prompt: str, user_payload: dict, model: str = "deepseek-chat") -> dict:
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key:
        raise RuntimeError("Missing DEEPSEEK_API_KEY")
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.1,
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = request.Request(
        "https://api.deepseek.com/chat/completions",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        data=data,
        method="POST",
    )
    with request.urlopen(req, timeout=180) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    content = raw["choices"][0]["message"]["content"]
    if isinstance(content, str):
        return extract_json_object(content)
    return extract_json_object(json.dumps(content, ensure_ascii=False))


def load_action_cache() -> dict:
    if ACTION_CACHE_PATH.exists():
        return read_json(ACTION_CACHE_PATH)
    return {}


def build_action_record(
    dataset: str,
    page_id: str,
    q: dict,
    page: dict,
    qa: dict,
    clip: dict,
    action_map: dict,
    eval_item: dict | None,
) -> dict:
    return {
        "question_id": q.get("question_id", ""),
        "dataset": dataset,
        "page_id": page_id,
        "question_no": q.get("question_no", ""),
        "question_text": q.get("question_text", ""),
        "options": q.get("options", []),
        "page_image": page.get("page_image", ""),
        "page_text": page.get("page_text", ""),
        "teacher_explanation_text": qa.get("teacher_explanation_text") or q.get("teacher_explanation_text") or "",
        "clip_text": clip.get("audio_text", ""),
        "aligned_segment_refs": qa.get("aligned_segment_refs", []),
        "clip_segment_refs": clip.get("segment_refs", []),
        "clip_start_time": clip.get("start_time"),
        "clip_end_time": clip.get("end_time"),
        "evaluation_ref": eval_item.get("question_id", "") if eval_item else "",
        "evaluation_style_expectations": eval_item.get("style_expectations", []) if eval_item else [],
        "action_analysis": action_map,
    }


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


def normalize_action_analysis(payload: dict | None) -> dict:
    payload = payload or {}
    normalized = {}
    for key in ACTION_ANALYSIS_KEYS:
        value = payload.get(key, [])
        if isinstance(value, str):
            value = [value] if value.strip() else []
        if not isinstance(value, list):
            value = []
        cleaned = []
        for item in value:
            text = str(item).strip()
            if text and text not in cleaned:
                cleaned.append(text)
        normalized[key] = cleaned
    legacy_values = payload.get(LEGACY_FLOW_STYLE_KEY, [])
    if isinstance(legacy_values, str):
        legacy_values = [legacy_values] if legacy_values.strip() else []
    if isinstance(legacy_values, list) and legacy_values:
        flow_values, style_values = split_flow_and_style([str(item).strip() for item in legacy_values if str(item).strip()])
        for item in flow_values:
            if item and item not in normalized["老师讲解流程"]:
                normalized["老师讲解流程"].append(item)
        for item in style_values:
            if item and item not in normalized["特色口语表达风格"]:
                normalized["特色口语表达风格"].append(item)
    return normalized


def analyze_teacher_actions(
    dataset: str,
    page_id: str,
    qid: str,
    question_text: str,
    options: list[str],
    page_text: str,
    explanation: str,
    clip_text: str,
    methodology_text: str,
    execution_text: str,
    style_text: str,
    cache: dict,
) -> dict:
    cache_key = f"v2|{dataset}|{page_id}|{qid}|{hash(question_text)}|{hash(explanation)}|{hash(clip_text)}"
    if cache_key in cache:
        return normalize_action_analysis(cache[cache_key])

    if not explanation.strip():
        result = normalize_action_analysis({})
        cache[cache_key] = result
        return result

    system_prompt = (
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
        "1. 读、划、定、比、其他知识拓展 这五类必须结合老师动作和内容对象来写，不能只写抽象标签。"
        "2. 优先写成这种粒度：老师做了什么动作 + 对着什么内容/词/句/选项 + 起了什么作用。"
        "3. 如果老师明确提到了某个词、题干、段落、选项、转折词、句子，要尽量写出来。"
        "4. 每类返回字符串数组；"
        "5. 老师讲解流程 返回 1 到 4 条高度概括的流程总结；特色口语表达风格 返回 1 到 6 条老师确实说过或高度贴近原话的风格总结。"
        "6. 如果某类没有，就严格返回空数组；"
        "7. 不要把一句话重复分到多类，除非它本身同时明确完成两个动作；"
        "8. 输出必须是 JSON，只包含 读、划、定、比、其他知识拓展、老师讲解流程、特色口语表达风格 七个键。"
        "9. 不要虚构老师没有说过的具体词；如果无法确定老师具体画了哪个词，就不要编造。"
        "10. 允许根据题目文本、选项、页文、讲解切片来辅助判断老师当时看的是什么，但动作必须以老师讲解文本为主。"
    )
    user_payload = {
        "question_id": qid,
        "page_id": page_id,
        "dataset": dataset,
        "question_text": question_text,
        "options": options,
        "page_text": page_text,
        "teacher_explanation_text": explanation,
        "clip_text": clip_text,
        "methodology_reference": methodology_text,
        "teacher_execution_reference": execution_text,
        "style_expression_reference": style_text,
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
    result = normalize_action_analysis(deepseek_json(system_prompt, user_payload))
    cache[cache_key] = result
    return result


def render_action_analysis(action_map: dict) -> str:
    rows = []
    for key in ACTION_ANALYSIS_KEYS:
        values = action_map.get(key, [])
        content = "<p class='action-empty'>空</p>" if not values else "".join(
            f"<li>{esc(item)}</li>" for item in values
        )
        content_html = content if not values else f"<ul class='action-list'>{content}</ul>"
        rows.append(
            f"""
            <div class="action-row">
              <div class="action-label">{esc(key)}</div>
              <div class="action-content">{content_html}</div>
            </div>
            """
        )
    return f"""
    <div class="action-module">
      <h5>老师动作与讲解分析</h5>
      <div class="action-table">
        {''.join(rows)}
      </div>
    </div>
    """


def evaluation_card(item: dict, link_map: dict[str, str] | None = None) -> str:
    item_id = item["question_id"].replace(":", "-")
    expected = "".join(f"<li>{esc(x)}</li>" for x in item.get("expected_capabilities", []))
    style = "".join(f"<li>{esc(x)}</li>" for x in item.get("style_expectations", []))
    fail = "".join(f"<li>{esc(x)}</li>" for x in item.get("failure_signals", []))
    refs = linked_badges(item.get("evidence_refs", []), link_map)
    return f"""
    <article class="eval-card" id="eval-{esc(item_id)}">
      <div class="eval-head">
        <h4>{esc(item.get("question_id", ""))}</h4>
        <span class="badge">{esc(item.get("sample_id", ""))}</span>
      </div>
      <p class="question-line">{esc(item.get("question_text", ""))}</p>
      <p><strong>参考答案：</strong>{esc(item.get("reference_answer", ""))}</p>
      <p><strong>讲解摘要：</strong>{esc(item.get("reference_explanation_summary", ""))}</p>
      <div class="mini-grid">
        <div><strong>期望能力</strong><ul>{expected}</ul></div>
        <div><strong>风格要求</strong><ul>{style}</ul></div>
        <div><strong>失败信号</strong><ul>{fail}</ul></div>
      </div>
      <div class="source-row"><strong>证据来源：</strong>{refs}</div>
    </article>
    """


def build_dataset_video_map() -> dict[str, Path]:
    mapping: dict[str, Path] = {}
    for dataset_dir in SOURCE_ROOT.glob("dataset_*"):
        if not dataset_dir.is_dir():
            continue
        mp4s = sorted(dataset_dir.glob("*.mp4"))
        if mp4s:
            mapping[dataset_dir.name] = mp4s[0]
    return mapping


def build_question_cards() -> tuple[list[str], dict[str, int], dict[str, str]]:
    dataset_video_map = build_dataset_video_map()
    evaluation_set = read_json(TEACHER_ROOT / "evaluation_set.json")
    methodology_text = read_text(ROOT / "读划定比_通用方法论.md")
    execution_text = read_text(TEACHER_ROOT / "teacher_execution_library.md")
    style_text = read_text(TEACHER_ROOT / "style_expression_library.md")
    action_cache = load_action_cache()
    eval_map = {item["question_id"]: item for item in evaluation_set.get("items", [])}
    cards: list[str] = []
    counts: dict[str, int] = {}
    evidence_link_map: dict[str, str] = {}
    action_records: list[dict] = []

    for dataset_dir in sorted(DISTILLED_ROOT.glob("dataset_*")):
        dataset = dataset_dir.name
        manifest = read_json(dataset_dir / "project_manifest.json")
        question_alignment = read_json(ARTIFACTS_ROOT / dataset / "question_alignment.json")
        page_video_alignment = read_json(ARTIFACTS_ROOT / dataset / "page_video_alignment.json")

        qa_map: dict[str, dict] = {}
        page_conf_map: dict[str, dict] = {}
        for page in question_alignment.get("pages", []):
            page_conf_map[page["page_id"]] = page
            for item in page.get("question_alignments", []):
                qa_map[item["question_id"]] = item

        clip_map: dict[str, dict] = {}
        for page in page_video_alignment.get("pages", []):
            for clip in page.get("clips", []):
                qid = clip.get("question_id")
                if qid:
                    clip_map[qid] = clip

        dataset_cards: list[str] = []
        for page in manifest.get("pages", []):
            page_id = page["page_id"]
            page_image = ROOT / page["page_image"]
            page_image_url = rel_url(page_image)
            for q in page.get("questions", []):
                qid = q["question_id"]
                qa = qa_map.get(qid, {})
                clip = clip_map.get(qid, {})
                explanation = qa.get("teacher_explanation_text") or q.get("teacher_explanation_text") or ""
                clip_text = clip.get("audio_text", "")
                if not explanation and not clip_text:
                    continue
                action_map = analyze_teacher_actions(
                    dataset=dataset,
                    page_id=page_id,
                    qid=qid,
                    question_text=q.get("question_text", ""),
                    options=q.get("options", []),
                    page_text=page.get("page_text", ""),
                    explanation=explanation,
                    clip_text=clip_text,
                    methodology_text=methodology_text,
                    execution_text=execution_text,
                    style_text=style_text,
                    cache=action_cache,
                )
                action_html = render_action_analysis(action_map)

                counts[dataset] = counts.get(dataset, 0) + 1
                video_path = dataset_video_map.get(dataset)
                eval_item = eval_map.get(f"{dataset}:{qid}") or eval_map.get(qid)
                card_anchor = f"card-{dataset}-{page_id}-{qid}".replace(":", "-")
                base_ref = f"{dataset}:{qid}"
                evidence_link_map.setdefault(base_ref, card_anchor)
                evidence_link_map.setdefault(f"{dataset}:{page_id}_{qid}", card_anchor)
                for action_key in ACTION_ANALYSIS_KEYS:
                    evidence_link_map.setdefault(f"{base_ref} {action_key}", card_anchor)

                for seg in qa.get("aligned_segment_refs", []):
                    evidence_link_map.setdefault(f"{dataset}: {seg}", card_anchor)
                    evidence_link_map.setdefault(seg, card_anchor)
                for seg in clip.get("segment_refs", []):
                    evidence_link_map.setdefault(f"{dataset}: {seg}", card_anchor)
                    evidence_link_map.setdefault(seg, card_anchor)

                action_records.append(
                    build_action_record(
                        dataset=dataset,
                        page_id=page_id,
                        q=q,
                        page=page,
                        qa=qa,
                        clip=clip,
                        action_map=action_map,
                        eval_item=eval_item,
                    )
                )

                eval_html = ""
                if eval_item:
                    anchor = eval_item["question_id"].replace(":", "-")
                    eval_html = f"""
                    <div class="mapped-block">
                      <h5>老师系统中的对应评测项</h5>
                      <p><a href="#eval-{esc(anchor)}">{esc(eval_item["question_id"])}</a></p>
                      <p><strong>参考答案：</strong>{esc(eval_item.get("reference_answer", ""))}</p>
                      <p><strong>讲法要求：</strong>{esc("；".join(eval_item.get("style_expectations", [])))}</p>
                    </div>
                    """
                else:
                    eval_html = """
                    <div class="mapped-block">
                      <h5>老师系统中的对应评测项</h5>
                      <p class="muted">这道题没有单独进入评测集，但仍受执行库、风格库和方法论库约束。</p>
                    </div>
                    """

                video_html = "<p class='muted'>未找到对应视频文件。</p>"
                if video_path:
                    video_url = rel_url(video_path)
                    start = clip.get("start_time", 0) or 0
                    end = clip.get("end_time", 0) or 0
                    video_html = f"""
                    <div class="video-wrap">
                      <video controls preload="metadata" data-start="{int(start)}" class="clip-video">
                        <source src="{video_url}" type="video/mp4">
                      </video>
                      <div class="video-meta">
                        <button class="jump-btn" data-start="{int(start)}">跳到本题讲解</button>
                        <span>{time_label(start)} - {time_label(end)}</span>
                      </div>
                    </div>
                    """

                dataset_cards.append(
                    f"""
                    <article class="question-card" id="{esc(card_anchor)}" data-dataset="{esc(dataset)}">
                      <div class="card-head">
                        <div>
                          <h4>{esc(dataset)} / {esc(page_id)} / {esc(qid)}</h4>
                          <p class="muted">题号：{esc(str(q.get("question_no", "")))} ｜ 页图、讲解、视频、来源全部对齐展示</p>
                        </div>
                        <div class="badge-row">
                          <span class="badge">{esc(dataset)}</span>
                          <span class="badge">{esc(page_id)}</span>
                          <span class="badge">{esc(qid)}</span>
                        </div>
                      </div>
                      <div class="question-grid">
                        <section class="panel">
                          <h5>题目截图</h5>
                          <a href="{page_image_url}" target="_blank"><img class="page-shot" src="{page_image_url}" alt="{esc(qid)}"></a>
                          <p class="path-line"><strong>来源：</strong><code>{esc(page["page_image"])}</code></p>
                        </section>
                        <section class="panel">
                          <h5>题目文本</h5>
                          <p class="question-line">{esc(q.get("question_text", ""))}</p>
                          {option_list(q.get("options", []))}
                          <details>
                            <summary>展开看页级 OCR / 题页原文</summary>
                            <pre>{esc(page.get("page_text", ""))}</pre>
                          </details>
                        </section>
                      </div>
                      <div class="teach-grid">
                        <section class="panel">
                          <h5>老师讲解文本</h5>
                          <div class="rich-text">{nl2br(explanation)}</div>
                          <div class="source-row">
                             <strong>切片来源：</strong>{source_badges(qa.get("aligned_segment_refs", []), evidence_link_map)}
                          </div>
                          <p class="path-line"><strong>来源文件：</strong><code>artifacts/{esc(dataset)}/question_alignment.json</code></p>
                        </section>
                        <section class="panel">
                          <h5>讲解视频</h5>
                          {video_html}
                          <div class="source-row">
                             <strong>clip refs：</strong>{source_badges(clip.get("segment_refs", []), evidence_link_map)}
                          </div>
                          <p class="path-line"><strong>来源文件：</strong><code>artifacts/{esc(dataset)}/page_video_alignment.json</code></p>
                          <p class="path-line"><strong>原视频：</strong><code>{esc(str(video_path.relative_to(ROOT)) if video_path else "-")}</code></p>
                        </section>
                      </div>
                      <div class="analysis-row">
                        {action_html}
                      </div>
                      <div class="system-grid">
                        {eval_html}
                        <div class="mapped-block">
                          <h5>老师系统总库链接</h5>
                          <p><a href="#lib-skill">Skill Master</a> ｜ <a href="#lib-method">Methodology</a> ｜ <a href="#lib-exec">执行库</a> ｜ <a href="#lib-style">风格库</a> ｜ <a href="#lib-oral">口语库</a> ｜ <a href="#lib-eval">评测集</a></p>
                          <p class="muted">这些库是总控层；本题对应关系和来源以上面的题目、切片、视频、评测项为准。</p>
                        </div>
                      </div>
                      <div class="source-box">
                        <h5>来源对齐</h5>
                        <ul>
                          <li><strong>题目来源：</strong><code>distilled_output/{esc(dataset)}/project_manifest.json</code></li>
                          <li><strong>页图来源：</strong><code>{esc(page["page_image"])}</code></li>
                          <li><strong>题目讲解对齐：</strong><code>artifacts/{esc(dataset)}/question_alignment.json</code></li>
                          <li><strong>视频切片对齐：</strong><code>artifacts/{esc(dataset)}/page_video_alignment.json</code></li>
                          <li><strong>顺序讲解来源：</strong><code>artifacts/{esc(dataset)}/sequential_alignment.json</code></li>
                        </ul>
                      </div>
                    </article>
                    """
                )

        cards.append(
            f"""
            <section class="dataset-section" id="{esc(dataset)}">
              <div class="dataset-head">
                <h3>{esc(dataset)}</h3>
                <span class="badge">{counts.get(dataset, 0)} 道已对齐题目</span>
              </div>
              {''.join(dataset_cards)}
            </section>
            """
        )

    write_json(ACTION_CACHE_PATH, action_cache)
    write_json(
        ACTION_DATASET_PATH,
        {
            "overview": {
                "description": "老师讲解动作拆解数据集，可用于回流更新执行库、风格库和方法论映射。",
                "question_count": len(action_records),
                "categories": ACTION_ANALYSIS_KEYS,
                "source_methodology": "读划定比_通用方法论.md",
                "source_execution_library": "methodology_output/_teacher_system_master/teacher_execution_library.md",
                "source_style_library": "methodology_output/_teacher_system_master/style_expression_library.md",
            },
            "items": action_records,
        },
    )
    return cards, counts, evidence_link_map


def main() -> None:
    skill_text = read_text(TEACHER_ROOT / "skill_master.md")
    method_text = read_text(TEACHER_ROOT / "methodology_library.md")
    exec_structured = read_json(TEACHER_ROOT / "teacher_execution_library.json")
    style_structured = read_json(TEACHER_ROOT / "style_expression_library.json")
    oral_structured = read_json(TEACHER_ROOT / "signature_oral_expression_library.json")
    eval_json = read_json(TEACHER_ROOT / "evaluation_set.json")
    index_json = read_json(TEACHER_ROOT / "teacher_system_index.json")

    question_sections, counts, evidence_link_map = build_question_cards()
    total_questions = sum(counts.values())
    dataset_count = len(counts)
    page_count = index_json.get("evidence_summary", {}).get("page_count", "-")

    eval_cards = "".join(evaluation_card(item, evidence_link_map) for item in eval_json.get("items", []))

    html_doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>阅读蒸馏汇报展示</title>
  <style>
    :root {{
      --bg: #f4efe6;
      --paper: #fffdf8;
      --ink: #1f2328;
      --muted: #6b7280;
      --line: #d9cfbf;
      --accent: #9f3f2b;
      --accent-2: #235f5a;
      --shadow: 0 18px 40px rgba(57, 38, 18, 0.08);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
      color: var(--ink);
      background:
        radial-gradient(circle at top left, rgba(159,63,43,.12), transparent 30%),
        radial-gradient(circle at top right, rgba(35,95,90,.10), transparent 28%),
        var(--bg);
      line-height: 1.6;
    }}
    a {{ color: var(--accent); }}
    header {{
      padding: 8px 16px 8px;
      border-bottom: 1px solid var(--line);
      background: rgba(255,253,248,.94);
      backdrop-filter: blur(8px);
      position: sticky;
      top: 0;
      z-index: 20;
    }}
    h1,h2,h3,h4,h5,p {{ margin: 0; }}
    .hero {{
      max-width: 1400px;
      margin: 0 auto;
      display: grid;
      gap: 6px;
    }}
    .hero-top {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
    }}
    .hero-main {{
      display: grid;
      gap: 6px;
      min-width: 0;
    }}
    .hero p {{
      color: var(--muted);
      font-size: 12px;
      line-height: 1.5;
    }}
    .hero h1 {{
      font-size: 22px;
      line-height: 1.15;
    }}
    .summary {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .metric {{
      background: var(--paper);
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 6px 10px;
      box-shadow: var(--shadow);
      min-width: 96px;
    }}
    .metric strong {{
      display: block;
      font-size: 17px;
      color: var(--accent);
    }}
    .metric span {{
      font-size: 12px;
    }}
    .toolbar {{
      display: flex;
      gap: 5px;
      flex-wrap: wrap;
    }}
    .filter-btn {{
      border: 1px solid var(--line);
      background: var(--paper);
      color: var(--ink);
      border-radius: 999px;
      padding: 4px 10px;
      cursor: pointer;
      font-size: 12px;
    }}
    .filter-btn.active {{
      background: var(--accent);
      color: white;
      border-color: var(--accent);
    }}
    .toggle-btn {{
      border: 1px solid var(--line);
      background: var(--paper);
      color: var(--ink);
      border-radius: 999px;
      padding: 4px 10px;
      cursor: pointer;
      font-size: 12px;
      white-space: nowrap;
      flex-shrink: 0;
    }}
    .hero-collapsible {{
      display: grid;
      gap: 8px;
    }}
    header.collapsed .hero p,
    header.collapsed .hero-collapsible {{
      display: none;
    }}
    header.collapsed {{
      padding-bottom: 6px;
    }}
    main {{
      max-width: 1400px;
      margin: 0 auto;
      padding: 18px 20px 28px;
      display: grid;
      gap: 28px;
    }}
    section.block {{
      display: grid;
      gap: 16px;
    }}
    .section-title {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
    }}
    .library-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 16px;
    }}
    .library-card, .eval-card, .question-card, .dataset-section {{
      background: var(--paper);
      border: 1px solid var(--line);
      border-radius: 18px;
      box-shadow: var(--shadow);
    }}
    .library-card {{
      padding: 18px;
    }}
    .library-rich {{
      font-size: 14px;
      line-height: 1.7;
      word-break: break-word;
    }}
    .inline-ref {{
      color: var(--accent-2);
      text-decoration: underline;
      text-underline-offset: 2px;
      font-weight: 600;
    }}
    .library-card h3 {{
      margin-bottom: 10px;
      color: var(--accent-2);
    }}
    .struct-section {{
      display: grid;
      gap: 10px;
      padding-top: 10px;
      margin-top: 12px;
      border-top: 1px dashed #dccfb9;
    }}
    .struct-section h4 {{
      color: var(--accent);
      font-size: 16px;
    }}
    .struct-list {{
      display: grid;
      gap: 10px;
    }}
    .struct-item {{
      background: #fffaf0;
      border: 1px solid #eadfce;
      border-radius: 12px;
      padding: 12px;
      display: grid;
      gap: 6px;
    }}
    .struct-item p {{
      font-size: 13px;
      line-height: 1.65;
    }}
    pre {{
      margin: 0;
      white-space: pre-wrap;
      word-break: break-word;
      font-family: "Consolas", "Courier New", monospace;
      font-size: 13px;
      line-height: 1.65;
    }}
    .eval-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 16px;
    }}
    .eval-card {{
      padding: 18px;
      display: grid;
      gap: 12px;
    }}
    .eval-head, .card-head, .dataset-head {{
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: flex-start;
    }}
    .question-line {{
      font-size: 16px;
      font-weight: 600;
    }}
    .mini-grid, .question-grid, .teach-grid, .system-grid {{
      display: grid;
      gap: 16px;
    }}
    .mini-grid {{
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }}
    .question-grid, .teach-grid {{
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }}
    .analysis-row {{
      display: grid;
      grid-template-columns: 1fr;
    }}
    .system-grid {{
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }}
    .panel, .mapped-block, .source-box {{
      background: #fffaf0;
      border: 1px solid #eadfce;
      border-radius: 16px;
      padding: 16px;
      display: grid;
      gap: 12px;
    }}
    .panel h5, .mapped-block h5, .source-box h5 {{
      color: var(--accent-2);
      font-size: 15px;
    }}
    .badge-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      justify-content: flex-end;
    }}
    .badge {{
      display: inline-flex;
      align-items: center;
      background: #f5e4d8;
      color: #7d2d1f;
      border-radius: 999px;
      padding: 4px 10px;
      font-size: 12px;
      margin-right: 6px;
      margin-bottom: 6px;
    }}
    .badge.muted, .muted {{
      color: var(--muted);
    }}
    .badge-link {{
      text-decoration: none;
      border: 1px solid #e5cbbf;
    }}
    .page-shot {{
      width: 100%;
      max-height: 460px;
      object-fit: contain;
      border-radius: 12px;
      border: 1px solid var(--line);
      background: #fff;
    }}
    .option-list {{
      margin: 0;
      padding-left: 20px;
    }}
    .rich-text {{
      white-space: pre-wrap;
      word-break: break-word;
      font-size: 14px;
    }}
    .action-module {{
      display: grid;
      gap: 10px;
      margin-top: 2px;
      padding: 12px;
      border: 1px solid #eadfce;
      border-radius: 14px;
      background: #fffdf7;
    }}
    .action-module h5 {{
      color: var(--accent-2);
      font-size: 14px;
    }}
    .action-table {{
      display: grid;
      gap: 8px;
    }}
    .action-row {{
      display: grid;
      grid-template-columns: 220px minmax(0, 1fr);
      gap: 12px;
      align-items: start;
      border: 1px solid #eadfce;
      border-radius: 12px;
      background: #fff8ec;
      padding: 10px;
    }}
    .action-label {{
      font-size: 13px;
      font-weight: 700;
      color: var(--accent);
      line-height: 1.5;
    }}
    .action-content {{
      min-width: 0;
    }}
    .action-list {{
      margin: 0;
      padding-left: 18px;
      display: grid;
      gap: 6px;
      font-size: 13px;
      line-height: 1.6;
    }}
    .action-empty {{
      margin: 0;
      color: var(--muted);
      font-size: 13px;
    }}
    .video-wrap {{
      display: grid;
      gap: 8px;
    }}
    video {{
      width: 100%;
      border-radius: 12px;
      background: #000;
      max-height: 320px;
    }}
    .video-meta {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .jump-btn {{
      border: none;
      background: var(--accent-2);
      color: white;
      padding: 8px 14px;
      border-radius: 999px;
      cursor: pointer;
    }}
    .path-line code, .source-box code {{
      font-size: 12px;
      color: #6b4d1f;
    }}
    .source-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      align-items: center;
    }}
    .dataset-section {{
      padding: 18px;
      display: grid;
      gap: 16px;
    }}
    .question-card {{
      padding: 18px;
      display: grid;
      gap: 16px;
    }}
    details summary {{
      cursor: pointer;
      color: var(--accent);
    }}
    ul, ol {{
      margin: 0;
      padding-left: 20px;
    }}
    @media (max-width: 980px) {{
      .library-grid, .eval-grid, .question-grid, .teach-grid, .system-grid, .mini-grid {{
        grid-template-columns: 1fr;
      }}
      .action-row {{
        grid-template-columns: 1fr;
        gap: 8px;
      }}
      main {{
        padding: 14px;
      }}
      header {{
        padding: 8px 10px 8px;
      }}
      .hero h1 {{
        font-size: 20px;
      }}
      .hero-top {{
        align-items: center;
      }}
    }}
  </style>
</head>
<body>
  <header>
    <div class="hero">
      <div class="hero-top">
        <div class="hero-main">
          <h1>阅读蒸馏汇报展示</h1>
          <p>题目、截图、讲解、切片、视频、老师系统主包放在同一页里。上面的系统包证据可直接跳到下面对应题目。</p>
        </div>
        <button id="headerToggle" class="toggle-btn" aria-expanded="true">收起顶部</button>
      </div>
      <div class="hero-collapsible">
        <div class="summary">
          <div class="metric"><strong>{dataset_count}</strong><span>数据集</span></div>
          <div class="metric"><strong>{page_count}</strong><span>题页数量</span></div>
          <div class="metric"><strong>{total_questions}</strong><span>已对齐题目</span></div>
          <div class="metric"><strong>{len(eval_json.get("items", []))}</strong><span>评测样本</span></div>
        </div>
        <div class="toolbar">
          <button class="filter-btn active" data-filter="all">全部题目</button>
          {''.join(f'<button class="filter-btn" data-filter="{esc(dataset)}">{esc(dataset)}</button>' for dataset in sorted(counts))}
        </div>
      </div>
    </div>
  </header>
  <main>
    <section class="block" id="teacher-system">
      <div class="section-title">
        <h2>老师系统主包</h2>
        <p class="muted">来源：<code>methodology_output/_teacher_system_master/</code></p>
      </div>
      <div class="library-grid">
        {render_library_block("Skill Master", skill_text, "lib-skill", evidence_link_map)}
        {pre_block("Methodology Library", method_text, "lib-method")}
        {render_structured_execution_library("教师执行库", exec_structured, "lib-exec", evidence_link_map)}
        {render_structured_style_library("风格表达库", style_structured, "lib-style", evidence_link_map)}
        {render_structured_oral_library("特色口语表达库", oral_structured, "lib-oral", evidence_link_map)}
      </div>
      <section class="library-card" id="lib-eval">
        <h3>评测集</h3>
        <p class="muted">{esc(eval_json.get("overview", ""))}</p>
        <div class="eval-grid">
          {eval_cards}
        </div>
      </section>
      <section class="library-card" id="lib-index">
        <h3>主包索引</h3>
        <pre>{esc(json.dumps(index_json, ensure_ascii=False, indent=2))}</pre>
      </section>
    </section>

    <section class="block" id="alignment-showcase">
      <div class="section-title">
        <h2>题目 - 讲解 - 视频 - 来源 对齐展示</h2>
        <p class="muted">来源：<code>distilled_output/</code> + <code>artifacts/</code> + <code>source_materials/</code></p>
      </div>
      {''.join(question_sections)}
    </section>
  </main>
  <script>
    const pageHeader = document.querySelector('header');
    const headerToggle = document.getElementById('headerToggle');
    headerToggle.addEventListener('click', () => {{
      const collapsed = pageHeader.classList.toggle('collapsed');
      headerToggle.textContent = collapsed ? '展开顶部' : '收起顶部';
      headerToggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
    }});

    const filterButtons = document.querySelectorAll('.filter-btn');
    const cards = document.querySelectorAll('.question-card');
    const sections = document.querySelectorAll('.dataset-section');
    filterButtons.forEach(btn => {{
      btn.addEventListener('click', () => {{
        filterButtons.forEach(x => x.classList.remove('active'));
        btn.classList.add('active');
        const dataset = btn.dataset.filter;
        cards.forEach(card => {{
          card.style.display = dataset === 'all' || card.dataset.dataset === dataset ? '' : 'none';
        }});
        sections.forEach(section => {{
          const visible = [...section.querySelectorAll('.question-card')].some(card => card.style.display !== 'none');
          section.style.display = dataset === 'all' || visible ? '' : 'none';
        }});
      }});
    }});

    document.querySelectorAll('.jump-btn').forEach(btn => {{
      btn.addEventListener('click', () => {{
        const wrap = btn.closest('.video-wrap');
        const video = wrap.querySelector('video');
        const start = Number(btn.dataset.start || 0);
        video.currentTime = start;
        video.play();
      }});
    }});
  </script>
</body>
</html>
"""

    OUTPUT_HTML.write_text(html_doc, encoding="utf-8")
    print(f"HTML written to: {OUTPUT_HTML}")


if __name__ == "__main__":
    main()
