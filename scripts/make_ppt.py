#!/usr/bin/env python3
"""生成答辩 PPT（可复现）。

运行：python scripts/make_ppt.py
产物：deliverables/视界VidScope-答辩.pptx
"""

from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "deliverables" / "视界VidScope-答辩.pptx"

INK = RGBColor(0x0F, 0x17, 0x2A)
INK2 = RGBColor(0x33, 0x41, 0x55)
MUTED = RGBColor(0x64, 0x74, 0x8B)
LINE = RGBColor(0xE2, 0xE8, 0xF0)
ACCENT = RGBColor(0x25, 0x63, 0xEB)
VIOLET = RGBColor(0x7C, 0x3A, 0xED)
GREEN = RGBColor(0x15, 0x80, 0x3D)
AMBER = RGBColor(0xB4, 0x53, 0x09)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
SOFT = RGBColor(0xF6, 0xF7, 0xF9)
SOFT_BLUE = RGBColor(0xEF, 0xF6, 0xFF)
DARK = RGBColor(0x0B, 0x11, 0x20)
FONT = "Microsoft YaHei"


def style_run(run, size, bold=False, color=INK, name=FONT):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = name
    run.font.color.rgb = color
    rpr = run._r.get_or_add_rPr()
    ea = rpr.find(qn("a:ea"))
    if ea is None:
        ea = rpr.makeelement(qn("a:ea"), {})
        rpr.append(ea)
    ea.set("typeface", name)


def text(slide, left, top, width, height, content, size=14, bold=False, color=INK,
         align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, spacing=4):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    frame = box.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = anchor
    frame.margin_left = 0
    frame.margin_right = 0
    frame.margin_top = 0
    frame.margin_bottom = 0
    lines = content if isinstance(content, list) else [content]
    for index, line in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = align
        paragraph.space_after = Pt(spacing)
        run = paragraph.add_run()
        run.text = line
        style_run(run, size, bold, color)
    return box


def box(slide, left, top, width, height, fill=WHITE, line_color=LINE, radius=True, line_width=1.0):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
    shape = slide.shapes.add_shape(shape_type, Inches(left), Inches(top), Inches(width), Inches(height))
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    shape.line.color.rgb = line_color
    shape.line.width = Pt(line_width)
    if radius:
        shape.adjustments[0] = 0.08
    shape.shadow.inherit = False
    return shape


def chip(slide, left, top, width, text_value, color=ACCENT, fill=SOFT_BLUE):
    shape = box(slide, left, top, width, 0.34, fill=fill, line_color=fill, radius=True)
    frame = shape.text_frame
    frame.margin_left = 0
    frame.margin_right = 0
    frame.margin_top = 0
    frame.margin_bottom = 0
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    paragraph = frame.paragraphs[0]
    paragraph.alignment = PP_ALIGN.CENTER
    run = paragraph.add_run()
    run.text = text_value
    style_run(run, 10.5, True, color)
    return shape


def title(slide, kicker, heading, sub=None):
    text(slide, 0.7, 0.42, 11.9, 0.3, kicker, 11, True, ACCENT)
    text(slide, 0.7, 0.72, 11.9, 0.72, heading, 30, True, INK)
    if sub:
        text(slide, 0.7, 1.42, 11.9, 0.5, sub, 13, False, MUTED)
    line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.7), Inches(1.98), Inches(1.1), Inches(0.05))
    line.fill.solid()
    line.fill.fore_color.rgb = ACCENT
    line.line.fill.background()


def bullet_block(slide, left, top, width, heading, items, color=INK, size=12.5, gap=0.34):
    text(slide, left, top, width, 0.35, heading, 14, True, color)
    for index, item in enumerate(items):
        y = top + 0.42 + index * gap
        dot = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(left), Inches(y + 0.07), Inches(0.07), Inches(0.07))
        dot.fill.solid()
        dot.fill.fore_color.rgb = ACCENT
        dot.line.fill.background()
        text(slide, left + 0.18, y, width - 0.2, gap, item, size, False, INK2)


def table(slide, left, top, width, rows, col_widths, header=True, size=10.5, row_height=0.34):
    shape = slide.shapes.add_table(len(rows), len(rows[0]), Inches(left), Inches(top), Inches(width), Inches(row_height * len(rows)))
    table_obj = shape.table
    for index, width_value in enumerate(col_widths):
        table_obj.columns[index].width = Inches(width_value)
    for r_index, row in enumerate(rows):
        for c_index, value in enumerate(row):
            cell = table_obj.cell(r_index, c_index)
            cell.text = ""
            cell.margin_left = Inches(0.08)
            cell.margin_right = Inches(0.06)
            cell.margin_top = Inches(0.03)
            cell.margin_bottom = Inches(0.03)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            paragraph = cell.text_frame.paragraphs[0]
            run = paragraph.add_run()
            run.text = str(value)
            if header and r_index == 0:
                style_run(run, size, True, WHITE)
                cell.fill.solid()
                cell.fill.fore_color.rgb = INK
            else:
                style_run(run, size, False, INK2)
                cell.fill.solid()
                cell.fill.fore_color.rgb = WHITE if r_index % 2 else SOFT
    return table_obj


def footer(slide, page):
    text(slide, 0.7, 7.08, 8.0, 0.25, "视界 VidScope · 软件体系架构课程大作业", 9, False, MUTED)
    text(slide, 11.9, 7.08, 0.8, 0.25, f"{page:02d}", 9, False, MUTED, PP_ALIGN.RIGHT)


def build() -> None:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # ---------------------------------------------------------------- 封面
    slide = prs.slides.add_slide(blank)
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height)
    bg.fill.solid()
    bg.fill.fore_color.rgb = DARK
    bg.line.fill.background()
    accent = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.7), Inches(1.65), Inches(0.12), Inches(2.2))
    accent.fill.solid()
    accent.fill.fore_color.rgb = ACCENT
    accent.line.fill.background()
    text(slide, 1.1, 1.5, 10.5, 0.4, "AI  VIDEO  SEMANTIC  RETRIEVAL", 12, True, RGBColor(0x93, 0xC5, 0xFD))
    text(slide, 1.1, 2.0, 10.8, 1.0, "视界 VidScope", 54, True, WHITE)
    text(slide, 1.1, 3.05, 10.8, 0.6, "轻量、可解释、无大模型依赖的视频语义检索系统", 20, False, RGBColor(0xCB, 0xD5, 0xE1))
    text(slide, 1.1, 3.95, 10.8, 0.4, "模块化单体  ·  两阶段检索  ·  十项质量属性战术", 13, False, RGBColor(0x94, 0xA3, 0xB8))
    for index, (label, color) in enumerate([("3.1 MB 本地模型", ACCENT), ("CPU 2 ms 检索", VIOLET), ("79 项测试通过", GREEN)]):
        chip(slide, 1.1 + index * 2.15, 5.1, 1.95, label, WHITE, RGBColor(0x1E, 0x29, 0x3B))
    text(slide, 1.1, 6.55, 10.8, 0.3, "软件体系架构课程大作业  ·  2026.12", 11, False, RGBColor(0x64, 0x74, 0x8B))

    # ---------------------------------------------------------------- 问题
    slide = prs.slides.add_slide(blank)
    title(slide, "01 / 问题", "视频检索，难在语义", "文件名与人工标签无法覆盖自然语言描述；语义需要跨模态对齐。")
    cards = [
        ("关键词匹配失效", "“a person playing badminton” 与 “badminton.mp4” 之间没有字面重叠。", ACCENT),
        ("人工标签昂贵", "每段视频逐条标注不可扩展；标签粒度也难以覆盖组合语义。", VIOLET),
        ("跨模态对齐", "文本与像素不在同一空间，必须先找到一个共同的语义表示。", GREEN),
    ]
    for index, (heading, body, color) in enumerate(cards):
        left = 0.7 + index * 4.05
        box(slide, left, 2.45, 3.75, 2.1, WHITE, LINE)
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(2.45), Inches(0.08), Inches(2.1))
        bar.fill.solid()
        bar.fill.fore_color.rgb = color
        bar.line.fill.background()
        text(slide, left + 0.25, 2.66, 3.3, 0.4, heading, 16, True, INK)
        text(slide, left + 0.25, 3.12, 3.3, 1.2, body, 11.5, False, MUTED)
    text(slide, 0.7, 4.95, 11.9, 0.35, "本项目的回答", 14, True, INK)
    text(slide, 0.7, 5.35, 11.9, 1.3,
         ["把“视频”和“查询”都映射到同一个 42 维双语概念空间；", "先按概念粗排，再用帧级证据精排；每个分数都能解释成概念贡献。"],
         13, False, INK2, spacing=6)
    footer(slide, 2)

    # ---------------------------------------------------------------- 约束
    slide = prs.slides.add_slide(blank)
    title(slide, "02 / 约束", "不把大模型当唯一路径：默认小模型，可选本地 CLIP", "课程方案建议 OpenCLIP；本次作业要求尽量不接入已有大模型。")
    box(slide, 0.7, 2.35, 5.7, 3.9, SOFT, LINE)
    text(slide, 1.0, 2.55, 5.1, 0.35, "如果我们接入 CLIP", 16, True, MUTED)
    bullet_block(slide, 1.0, 3.0, 5.1, "代价与风险", [
        "需要下载数百 MB 权重，演示依赖外网或预置缓存",
        "CPU 推理每帧数十毫秒，能耗与延迟高",
        "模型是黑盒，难以解释“为什么是这个结果”",
        "会把演示绑定到外网/预置缓存，且难以解释",
    ], MUTED, 11.5)
    box(slide, 6.95, 2.35, 5.7, 3.9, WHITE, ACCENT, line_width=1.5)
    text(slide, 7.25, 2.55, 5.1, 0.35, "本项目的选择", 16, True, ACCENT)
    bullet_block(slide, 7.25, 3.0, 5.1, "代价与收益", [
        "手工视觉特征 + 概念岭回归，纯 NumPy 训练",
        "模型 3.1 MB，CPU 单次检索约 2 ms，完全离线",
        "每个结果可解释为概念贡献，便于调试与答辩",
        "可选增强：本地 Chinese-CLIP 图像塔 + 概念投影，查询不跑 ONNX",
    ], INK2, 11.5)
    text(slide, 0.7, 6.45, 11.9, 0.4, "不隐藏代价：留出 42.3% → 77.5%（+标题）→ 81.6%（+CLIP），已见 100%，都写进报告。", 11.5, True, AMBER)
    footer(slide, 3)

    # ---------------------------------------------------------------- 架构
    slide = prs.slides.add_slide(blank)
    title(slide, "03 / 架构", "模块化单体 + 端口适配器", "分层清晰、单机可跑、零外部服务；每一层都能被替换与测试。")
    layers = [
        ("浏览器 / 服务端渲染页面", "Jinja2 + 原生 JS + CSS，无构建步骤", 0.7, 2.3, 11.9, 0.62, RGBColor(0xEE, 0xF2, 0xFF)),
        ("接入层：FastAPI", "路由 · 参数校验 · 限流 · 鉴权 · 安全响应头 · 统一错误信封", 0.7, 3.02, 11.9, 0.62, RGBColor(0xE0, 0xEA, 0xFF)),
        ("应用服务层", "检索 · 入库 · 任务队列 · 索引 · 媒体 · 系统", 0.7, 3.74, 11.9, 0.62, RGBColor(0xED, 0xE9, 0xFE)),
        ("领域层", "Video · Job · ConceptScore · SearchOutcome（不依赖框架）", 0.7, 4.46, 11.9, 0.62, RGBColor(0xF3, 0xF4, 0xF6)),
        ("适配器层", "SQLite 仓储 · NumPy 索引 · OpenCV 媒体 · 本地编码器", 0.7, 5.18, 11.9, 0.62, RGBColor(0xEC, 0xFD, 0xF3)),
    ]
    for heading, sub_text, left, top, width, height, fill in layers:
        box(slide, left, top, width, height, fill, LINE)
        text(slide, left + 0.25, top + 0.08, 3.6, 0.45, heading, 12.5, True, INK)
        text(slide, left + 3.9, top + 0.13, 7.7, 0.4, sub_text, 10.5, False, MUTED)
    for top in (2.92, 3.64, 4.36, 5.08):
        arrow = slide.shapes.add_shape(MSO_SHAPE.DOWN_ARROW, Inches(6.6), Inches(top), Inches(0.18), Inches(0.1))
        arrow.fill.solid()
        arrow.fill.fore_color.rgb = RGBColor(0xCB, 0xD5, 0xE1)
        arrow.line.fill.background()
    box(slide, 0.7, 6.05, 11.9, 0.62, SOFT_BLUE, RGBColor(0xBF, 0xDB, 0xFE))
    text(slide, 0.95, 6.15, 11.4, 0.4, "组合根 container.py 是唯一装配点：上层只依赖 Protocol，测试可注入假编码器 / 临时数据库。", 11, True, ACCENT)
    footer(slide, 4)

    # ---------------------------------------------------------------- 流水线
    slide = prs.slides.add_slide(blank)
    title(slide, "04 / 流水线", "两阶段检索：粗排召回，精排定序", "离线把视频变成向量；在线只做两次矩阵乘。")
    text(slide, 0.7, 2.25, 5.6, 0.3, "离线 · 入库一次", 12, True, VIOLET)
    offline = ["视频", "16 帧", "589 维特征", "PCA 128", "概念分布"]
    for index, label in enumerate(offline):
        left = 0.7 + index * 1.12
        box(slide, left, 2.65, 0.98, 0.55, WHITE, VIOLET)
        text(slide, left, 2.78, 0.98, 0.3, label, 9.5, True, INK, PP_ALIGN.CENTER)
        if index < len(offline) - 1:
            arrow = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(left + 1.0), Inches(2.85), Inches(0.1), Inches(0.14))
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = RGBColor(0xC4, 0xB5, 0xFD)
            arrow.line.fill.background()
    text(slide, 0.7, 3.3, 11.9, 0.25, "并行：标题 / OCR / ASR → 文本向量；Chinese-CLIP 图像塔 → 42 维概念投影（均离线）", 9.5, False, MUTED)
    text(slide, 0.7, 3.55, 11.9, 0.3, "在线 · 每次查询", 12, True, ACCENT)
    online = [("查询", 0.7, 1.35), ("概念编码", 2.25, 1.35), ("视频级内积\nTop-20", 3.8, 1.55), ("帧级最大相似度", 5.55, 1.75), ("α 融合", 7.6, 1.25), ("Top-K + 解释", 9.05, 1.8)]
    for label, left, width in online:
        box(slide, left, 3.95, width, 0.78, WHITE, ACCENT)
        text(slide, left + 0.05, 4.12, width - 0.1, 0.5, label, 10.5, True, INK, PP_ALIGN.CENTER)
    for left in (2.05, 3.6, 5.35, 7.35, 8.85):
        arrow = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(left), Inches(4.27), Inches(0.18), Inches(0.16))
        arrow.fill.solid()
        arrow.fill.fore_color.rgb = RGBColor(0x93, 0xC5, 0xFD)
        arrow.line.fill.background()
    box(slide, 0.7, 5.25, 5.6, 1.35, SOFT, LINE)
    text(slide, 0.95, 5.4, 5.1, 0.3, "融合公式", 11, True, MUTED)
    text(slide, 0.95, 5.72, 5.1, 0.7, "S = 视觉(α,帧) + γ_text·标题 + γ_tag·标签 + γ_clip·CLIP", 14, True, INK)
    text(slide, 0.95, 6.12, 5.1, 0.3, "默认 α = 0.55，可在线切换单阶段/两阶段", 10.5, False, MUTED)
    box(slide, 6.55, 5.25, 6.05, 1.35, SOFT, LINE)
    text(slide, 6.8, 5.4, 5.5, 0.3, "为什么能快", 11, True, MUTED)
    text(slide, 6.8, 5.72, 5.5, 0.7, "索引常驻内存；每查询两次矩阵乘 + 候选帧精排；P50 3.1 ms。", 11.5, False, INK2)
    footer(slide, 5)

    # ---------------------------------------------------------------- 模型
    slide = prs.slides.add_slide(blank)
    title(slide, "05 / 模型", "本地双编码器：小、快、可解释", "基础模型无预训练权重；可选 Chinese-CLIP 图像塔只做离线增强，缺失自动降级。")
    columns = [
        ("视觉侧 · 589 维/帧", ACCENT, [
            "颜色直方图 128：场景色调",
            "多尺度方向能量 384：场景结构",
            "纹理 / 显著性 / 人物 / 构图 48",
            "帧间运动 23：动作与车流",
            "每块独立归一化，防止维度主导",
        ]),
        ("共享空间 · 42 概念", VIOLET, [
            "28 个具体概念 + 14 个抽象父概念",
            "中英双语别名与同义词",
            "父概念传播：海边 → 水/自然/户外",
            "视频与查询都表示为概念分布",
            "余弦相似度即语义相关性",
        ]),
        ("文本侧 · 词典 + n-gram", GREEN, [
            "词典精确命中，权重含 IDF",
            "字符 n-gram 处理拼写与未登录词",
            "岭回归把文本投到概念空间",
            "未命中时自动降级并提示",
            "查询理解结果直接展示给用户",
        ]),
    ]
    for index, (heading, color, items) in enumerate(columns):
        left = 0.7 + index * 4.05
        box(slide, left, 2.3, 3.78, 3.55, WHITE, LINE)
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(2.3), Inches(3.78), Inches(0.07))
        bar.fill.solid()
        bar.fill.fore_color.rgb = color
        bar.line.fill.background()
        text(slide, left + 0.22, 2.52, 3.35, 0.4, heading, 13, True, color)
        bullet_block(slide, left + 0.22, 3.0, 3.35, "", items, INK2, 10.5, 0.44)
    metrics = [("3.1 MB", "基础模型"), ("0.816", "留出 Hit@1"), ("42", "概念维度"), ("2 ms", "单次检索")]
    for index, (value, label) in enumerate(metrics):
        left = 0.7 + index * 3.02
        box(slide, left, 6.0, 2.85, 0.72, SOFT_BLUE, RGBColor(0xDB, 0xEA, 0xFE))
        text(slide, left + 0.15, 6.06, 1.2, 0.55, value, 17, True, ACCENT)
        text(slide, left + 1.35, 6.16, 1.4, 0.3, label, 10, False, MUTED)
    footer(slide, 6)

    # ---------------------------------------------------------------- 战术表
    slide = prs.slides.add_slide(blank)
    title(slide, "06 / 战术", "十项质量属性，十组可验证的战术", "每条战术都能指向具体代码与测试，而不是停留在文档里。")
    rows = [
        ["质量属性", "关键战术", "代码 / 证据"],
        ["可用性", "心跳、条件监控、重试、回滚、降级", "jobs.py / index_store.py / 恢复测试"],
        ["可部署性", "单命令、配置外置、零外部服务、容器化", "run.sh / Dockerfile / healthcheck"],
        ["能源效率", "预计算、缓存、采样率、候选上限、空闲退避", "features 缓存 / TTL / 16 帧可调"],
        ["可集成性", "OpenAPI、错误信封、事件、编码器 SPI", "/api/docs / EventBus / EncoderPort"],
        ["可修改性", "封装、限制依赖、中介、延迟绑定", "container.py / concepts.json"],
        ["性能", "两阶段、向量化、缓存、标题/CLIP 预计算", "P50 3.1ms / 两个数量级加速"],
        ["安全性", "认证授权、限流、限制暴露面、审计", "API Key / CSP / audit"],
        ["防护性", "沙箱解析、完整性校验、原子写、隔离区", "allow_pickle=False / SHA-256"],
        ["可测试性", "端口注入、沙箱、确定性、记录回放", "79 项测试 / 临时目录"],
        ["易用性", "取消/重试/恢复、任务与系统模型、解释", "进度 / 示例 / 最佳时刻"],
    ]
    table(slide, 0.7, 2.25, 11.9, rows, [1.55, 6.25, 4.1], size=10.2, row_height=0.38)
    footer(slide, 7)

    # ---------------------------------------------------------------- 关键战术
    slide = prs.slides.add_slide(blank)
    title(slide, "07 / 落点", "三个最关键的战术落点", "可用性、性能与能耗、安全与防护——也是答辩最容易被追问的地方。")
    groups = [
        ("可用性", ACCENT, [
            ("心跳 + 超时回收", "worker 崩溃后 RUNNING 任务自动回队列"),
            ("原子替换 + 校验和", "半写索引永不生效，损坏即重建"),
            ("降级", "精排异常退回粗排，核心检索不中断"),
            ("自愈", "模型按 mtime 热加载，索引缺失自动重建"),
        ]),
        ("性能与能耗", VIOLET, [
            ("离线预计算", "入库存 589 维特征，检索不解码视频"),
            ("两阶段 + 候选上限", "只对 20 个候选做帧级计算"),
            ("查询缓存", "同查询 CPU≈0，反馈/索引变化自动失效"),
            ("增量索引", "上传后 O(N) 拼接，不重编码全库"),
        ]),
        ("安全与防护", GREEN, [
            ("输入三道闸", "扩展名、文件头魔数、解码探测"),
            ("资源上限", "200MB / 180s / 查询长度 / K"),
            ("隔离与审计", "问题文件隔离区，写操作全审计"),
            ("安全反序列化", "allow_pickle=False，杜绝代码执行"),
        ]),
    ]
    for index, (heading, color, items) in enumerate(groups):
        left = 0.7 + index * 4.05
        box(slide, left, 2.3, 3.78, 4.1, WHITE, LINE)
        text(slide, left + 0.22, 2.48, 3.3, 0.4, heading, 15, True, color)
        for item_index, (name, desc) in enumerate(items):
            top = 3.0 + item_index * 0.82
            text(slide, left + 0.22, top, 3.35, 0.28, name, 11, True, INK)
            text(slide, left + 0.22, top + 0.26, 3.35, 0.5, desc, 9.8, False, MUTED)
    footer(slide, 8)

    # ---------------------------------------------------------------- 评测
    slide = prs.slides.add_slide(blank)
    title(slide, "08 / 评测", "质量、延迟与代价，都有数字", "157 段视频 / 28 概念 / 56 条中英文查询 / 单机 CPU。")
    rows = [
        ["指标", "数值"],
        ["留出 Hit@1 · 纯视觉", "0.423"],
        ["留出 Hit@1 · +标题", "0.775"],
        ["留出 Hit@1 · +标题+CLIP", "0.816"],
        ["留出 Recall@5 · +CLIP", "0.900"],
        ["已见 Hit@1（上界）", "0.946 / 0.946 / 0.946"],
        ["两阶段 Recall@5", "0.838"],
        ["P50 / P95 延迟", "3.1 / 3.9 ms"],
        ["单段入库（16 帧）", "466 ms"],
        ["CLIP 建索引（157 段）", "126 s"],
        ["估算能耗 / 次", "0.047 J"],
        ["人工纠错（单条）", "21 → 3 名"],
    ]
    table(slide, 0.7, 2.3, 5.55, rows, [2.85, 2.7], size=10.0, row_height=0.31)
    image = ROOT / "experiments" / "figures" / "quality_by_mode.png"
    if image.exists():
        slide.shapes.add_picture(str(image), Inches(6.55), Inches(2.28), width=Inches(6.05))
    text(slide, 0.7, 5.85, 11.9, 0.5,
         "留出指标才是泛化能力；CLIP 只用图像塔离线建索引，查询不跑 ONNX，权重可一键归零。",
         11, False, MUTED)
    box(slide, 0.7, 6.4, 11.9, 0.42, SOFT, LINE)
    text(slide, 0.9, 6.47, 11.5, 0.3, "79 项测试通过  ·  伪造上传/路径穿越/索引篡改/心跳丢失 全部被正确处理", 10.5, True, GREEN)
    footer(slide, 9)

    # ---------------------------------------------------------------- 界面
    slide = prs.slides.add_slide(blank)
    title(slide, "09 / 界面", "三页，两分钟上手", "检索、视频库、系统面板；无前端构建步骤，深色模式自适应。")
    box(slide, 0.7, 2.3, 7.3, 4.1, SOFT, LINE)
    box(slide, 1.0, 2.55, 6.7, 0.62, WHITE, RGBColor(0xCB, 0xD5, 0xE1))
    text(slide, 1.2, 2.73, 4.8, 0.3, "🔍  海边日落", 12, False, MUTED)
    box(slide, 5.9, 2.62, 1.55, 0.48, ACCENT, ACCENT)
    text(slide, 5.9, 2.73, 1.55, 0.3, "检索", 10.5, True, WHITE, PP_ALIGN.CENTER)
    for index in range(3):
        left = 1.0 + index * 2.24
        box(slide, left, 3.45, 2.05, 1.6, WHITE, LINE)
        box(slide, left + 0.12, 3.57, 1.81, 0.72, RGBColor(0xE2, 0xE8, 0xF0), RGBColor(0xE2, 0xE8, 0xF0))
        text(slide, left + 0.12, 4.42, 1.8, 0.25, f"结果 {index + 1} · 0.{44 - index * 5}", 9, True, INK)
        text(slide, left + 0.12, 4.68, 1.8, 0.25, "日落 · 暖色 · 自然", 8.5, False, MUTED)
    text(slide, 1.0, 5.25, 6.7, 0.3, "查询理解：日落 60% · 海滩 59% · 自然 29%", 9.5, False, ACCENT)
    text(slide, 1.0, 5.6, 6.7, 0.5, "最佳匹配时刻 3.2s，一键跳转播放；👍/👎 反馈即时影响同查询排序。", 9.5, False, MUTED)
    bullet_block(slide, 8.35, 2.45, 4.2, "三个页面", [
        "检索：示例查询、概念解释、结果卡片、播放弹窗",
        "视频库：状态筛选、自动标注、人工纠错、进度、重试",
        "系统：健康、P50/P95、缓存、能耗、索引、审计",
    ], INK, 11, 0.72)
    text(slide, 8.35, 5.0, 4.2, 0.3, "易用性细节", 12.5, True, ACCENT)
    text(slide, 8.35, 5.35, 4.2, 1.2,
         "键盘 / 聚焦、aria-live 结果区、空状态引导、错误 hint、移动端单列、prefers-color-scheme 深色模式。",
         10.5, False, MUTED)
    footer(slide, 10)

    # ---------------------------------------------------------------- 局限
    slide = prs.slides.add_slide(blank)
    title(slide, "10 / 反思", "局限与下一步", "把“没做到什么”讲清楚，比只讲“做到了什么”更重要。")
    box(slide, 0.7, 2.3, 5.8, 4.15, WHITE, RGBColor(0xFE, 0xCA, 0xCA))
    text(slide, 0.95, 2.5, 5.2, 0.35, "已知局限", 15, True, RGBColor(0xB9, 0x1C, 0x1C))
    bullet_block(slide, 0.95, 2.98, 5.2, "", [
        "开放域能力有限：42 个概念之外的查询靠 n-gram 兜底",
        "纯视觉 42.3% → 标题 77.5% → CLIP 81.6%；后两者都依赖可选信号",
        "单机架构，不支持多实例与水平扩展",
        "语料标签来自抓取页面，未逐帧人工校验",
        "未做浏览器 E2E 与并发压力测试",
        "B 站 7 段复测：视觉 0.2、CLIP 0.8、标题 1.0；标题偏乐观",
    ], INK2, 10.8, 0.56)
    box(slide, 6.85, 2.3, 5.8, 4.15, WHITE, RGBColor(0xBB, 0xF7, 0xD0))
    text(slide, 7.1, 2.5, 5.2, 0.35, "下一步", 15, True, GREEN)
    bullet_block(slide, 7.1, 2.98, 5.2, "", [
        "扩充概念与语料；引入 BoVW/VLAD 提升视觉表征",
        "实现 EncoderPort 的可选 CLIP 适配器（仍本地/离线）",
        "ANN 索引（FAISS/HNSW）与多进程 worker",
        "主动学习：用反馈挑选值得标注的样本",
        "补浏览器 E2E、并发压测与真实功率计量",
    ], INK2, 10.8, 0.56)
    footer(slide, 11)

    # ---------------------------------------------------------------- 结论
    slide = prs.slides.add_slide(blank)
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height)
    bg.fill.solid()
    bg.fill.fore_color.rgb = DARK
    bg.line.fill.background()
    text(slide, 0.9, 1.5, 11.5, 0.4, "结论", 13, True, RGBColor(0x93, 0xC5, 0xFD))
    text(slide, 0.9, 2.0, 11.5, 0.8, "小而完整、可运行、可评估", 40, True, WHITE)
    text(slide, 0.9, 3.05, 11.5, 1.4,
         ["在不接入大模型的前提下，把语义检索做成一个真正可用的软件系统；",
          "十项质量属性都有场景、战术、代码与证据；",
          "每一个精度/性能结论都可复现，每一个代价都写进报告。"],
         16, False, RGBColor(0xCB, 0xD5, 0xE1), spacing=8)
    for index, (label, color) in enumerate([("架构", ACCENT), ("战术", VIOLET), ("评测", GREEN)]):
        chip(slide, 0.9 + index * 1.8, 5.0, 1.55, label, WHITE, RGBColor(0x1E, 0x29, 0x3B))
    text(slide, 0.9, 6.3, 11.5, 0.4, "谢谢 · Q&A", 18, True, WHITE)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    prs.save(OUT)
    print(f"saved {OUT} ({OUT.stat().st_size / 1024:.0f} KB, {len(prs.slides)} slides)")


if __name__ == "__main__":
    build()