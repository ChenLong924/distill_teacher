# 阅读蒸馏 Demo

这是一个本地 Demo 项目，用来验证“从老师讲题素材中蒸馏老师风格，并在网页里生成讲解、分镜、语音和视频”的完整概念链路。

当前项目不是生产级 SaaS，也不是最终商业版本。它更接近一个可运行的技术原型，重点验证下面这条主流程：

```text
输入题目 -> 生成老师讲解 -> 进入分镜工作台 -> 生成语音 -> 渲染视频
```

## 当前 Demo 范围

当前前端保留四个核心页面：

- `part3_teacher_web_prototype/static/index.html`
- `part3_teacher_web_prototype/static/prompt-editor.html`
- `part3_teacher_web_prototype/static/pre-plan-editor.html`
- `part3_teacher_web_prototype/static/storyboard-studio.html`

旧的预动作页、最终动作页、动作编辑页已经从主流程中下线。现在的业务入口是主页面，提示词和预计划拆成独立编辑界面，后续制作集中在分镜工作台。

## 适合用来验证什么

- 老师系统库能否被本地讲题智能体读取
- 上传题图后是否能补全题干、原文和选项
- 主页面是否能拼接多张上传图片形成组合画布
- 是否能生成带老师风格的讲解文本
- 是否能编辑并保存个性化 / 系统 / 用户提示词临时文档
- 是否能按逐字稿切片编辑预计划文本和动作
- 是否能把讲解拆成分镜
- 是否能在分镜工作台生成语音
- 是否能根据动作计划渲染视频
- 是否能用 Demo 页面向别人说明产品形态

## 不适合用来验证什么

- 多用户账号体系
- 权限管理
- 线上部署稳定性
- 生产级任务队列
- 大规模并发
- 完整计费和审计
- 商业化后台管理

这些都不在当前 Demo 范围内。

## 快速启动

在项目根目录运行：

```powershell
python .\part3_teacher_web_prototype\app.py
```

启动后打开：

```text
http://127.0.0.1:8899
```

## 环境变量

至少需要：

```powershell
$env:DEEPSEEK_API_KEY="你的 DeepSeek Key"
```

如果要启用图片 OCR：

```powershell
$env:DASHSCOPE_API_KEY="你的 DashScope Key"
```

可选语音相关配置：

```powershell
$env:PART3_TTS_MODEL="speech-2.8-hd"
$env:PART3_TTS_REUSE_VOICE_ID="已有 voice_id"
```

## 安装依赖

```powershell
python -m pip install -r .\requirements.txt
```

视频渲染依赖本机环境中的 `ffmpeg`。

## 项目结构

```text
.
├─ README.md
├─ PRD.md
├─ distillation_project.json
├─ reading_distillation_builder.py
├─ methodology_framework_builder.py
├─ build_teacher_showcase_html.py
├─ run_full_pipeline.py
├─ reading_distillation/
├─ methodology_output/
├─ artifacts/
├─ distilled_output/
├─ part3_teacher_web_prototype/
│  ├─ app.py
│  ├─ voice_pipeline.py
│  ├─ video_pipeline.py
│  ├─ README.md
│  └─ static/
│     ├─ index.html
│     ├─ app.js
│     ├─ prompt-editor.html
│     ├─ prompt-editor.js
│     ├─ pre-plan-editor.html
│     ├─ pre-plan-editor.js
│     ├─ storyboard-studio.html
│     ├─ storyboard-studio.js
│     ├─ action-canvas-editor.js
│     └─ styles.css
└─ web页面示意/
   ├─ index-demo.html
   ├─ storyboard-studio-demo.html
   └─ 界面原型说明.md
```

## 两段式能力

项目由两段能力组成。

### 1. 教学蒸馏流水线

入口：

- `reading_distillation_builder.py`

作用：

- 读取题图、视频、关键帧和音频
- 做 OCR、ASR、题目结构恢复
- 生成页级、题级和视频片段对齐结果
- 产出 `artifacts/` 和 `distilled_output/`

常用命令：

```powershell
python .\reading_distillation_builder.py extract-all
python .\reading_distillation_builder.py build-all
python .\reading_distillation_builder.py distill-all
```

### 2. 老师系统生成器

入口：

- `methodology_framework_builder.py`

作用：

- 汇总多个 dataset 的讲题证据
- 生成老师执行库、风格库、口语表达库、动作证据库和评测集
- 产出 `methodology_output/_teacher_system_master*/`

常用命令：

```powershell
python .\methodology_framework_builder.py
```

## 本地讲题 Demo

入口：

- `part3_teacher_web_prototype/app.py`

页面：

- 主页面：`/` 或 `/index.html`
- 提示词编辑器：`/prompt-editor.html?part=part3`
- 预计划编辑器：`/pre-plan-editor.html?session_id=...`
- 分镜工作台：`/storyboard-studio.html?session_id=...`

主页面负责：

- 上传题目图片
- 将多张上传图片拼成组合画布
- 选择题型
- 预留题库选择入口
- 进入提示词编辑器
- 调用 `/api/explain` 生成老师讲解
- 展示组合画布和可编辑老师讲解文本
- 拿到 `session_id` 后进入预计划或分镜工作台

提示词编辑器负责：

- 按题型读取默认提示词
- 分别编辑个性化、系统、用户提示词
- 保存本地临时文档
- 未保存离开时提醒
- 恢复项目默认版本

预计划编辑器负责：

- 基于老师讲解生成预动作计划
- 按逐字稿切片展示讲解文本
- 用自然语言编辑动作，例如 `{动作1：在 good runners 画圈}`
- 保存后同步到会话的 `pre_action_plan`
- 清空旧语音和旧最终动作计划，让后续流程基于新预计划重新生成

分镜工作台负责：

- 读取会话
- 读取预计划
- 展示分镜列表
- 在图片、逐字稿、视频三种模式间切换
- 编辑当前分镜字幕和画布动作标注
- 生成语音
- 生成最终动作时间计划
- 渲染视频

## 技术路线

```mermaid
flowchart LR
  A[题目图片 / 题干 / 原文 / 选项 / 学生信息] --> B[主页面 index.html]
  B --> P[提示词编辑器 prompt-editor.html]
  P --> B
  B --> C[/api/explain]
  C --> D[老师讲解 + session_id + 组合画布]
  D --> E[预计划编辑器 pre-plan-editor.html]
  E --> F[/api/pre-action-plan]
  F --> G[/api/save-pre-action-plan]
  G --> H[分镜工作台 storyboard-studio.html]
  H --> I[/api/generate-voice]
  I --> J[/api/video-plan]
  J --> K[/api/save-final-action-plan]
  K --> L[/api/render-video]
  L --> M[/api/video-status]
  M --> N[视频成品]
```

## 主要接口

- `GET /api/status`
- `GET /api/session?session_id=...`
- `GET /api/prompt-draft?part=...`
- `GET /api/question-bank-options`
- `GET /api/question-bank-item?id=...`
- `GET /api/video-status?job_id=...`
- `POST /api/explain`
- `POST /api/prompt-draft`
- `POST /api/prompt-draft/reset`
- `POST /api/update-explanation`
- `POST /api/pre-action-plan`
- `POST /api/save-pre-action-plan`
- `POST /api/generate-voice`
- `POST /api/video-plan`
- `POST /api/save-final-action-plan`
- `POST /api/render-video`

## Demo 页面说明

为了方便给别人看产品形态，根目录下保留了两份可直接打开的静态示意页：

- `web页面示意/index-demo.html`
- `web页面示意/storyboard-studio-demo.html`

这两份 HTML 不依赖后端服务，直接双击即可查看。

界面说明文档：

- `web页面示意/界面原型说明.md`

## PRD

详细产品需求文档见：

- `PRD.md`

## 已知限制

- 这是本地 Demo，默认运行在 `127.0.0.1:8899`
- 上传文件、会话文件和生成文件都在本地目录内流转
- 没有账号体系和多用户隔离
- 没有生产级任务队列
- 视频渲染依赖本机 `ffmpeg`
- 模型和语音服务依赖外部 API Key
- 页面当前主要服务 Part 3 讲题场景，其他 Part 仍需继续补齐规则和素材
