"""生成 A/B 评测用的合成语料。

产出可直接被 `tools/ab_eval.py` 消费的语料：

* ``<out>/docs/*.md``  —— 12 篇主题相互重叠的文档（5 篇内嵌图表）
* ``<out>/queries.jsonl`` —— 带标注的查询（``{"query", "file", "contains"}``）

设计要点：

1. **图表里的事实不写进正文**，因此"看图才能答对"的查询能真正区分视觉能力；
2. **主题故意重叠**（3 篇性能、2 篇延迟/错误率折线图、3 篇账号权限、3 篇运维），
   避免退化成"按主题分类"这种两个模型都能满分的简单任务；
3. 每篇文档都有多个小节，长度超过分块阈值（512 字符），会切成多个块。

图表用 PIL 绘制后以 base64 内嵌进 markdown，因此能走通仓库的完整链路
（``FileTransformer`` → ``MarkdownExtractor`` 抽图 → 分块 → 嵌入）。

用法::

    python tools/make_eval_corpus.py --out eval_corpus
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw


# ---------------------------------------------------------------- 图表绘制
def _png_base64(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _canvas(title: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.text((16, 12), title, fill="black")
    draw.line([(60, 360), (600, 360)], fill="black", width=2)
    draw.line([(60, 40), (60, 360)], fill="black", width=2)
    return image, draw


def bar_chart(title: str, labels: list[str], values: list[int], highlight: int = -1) -> Image.Image:
    image, draw = _canvas(title)
    top = max(values)
    for index, (label, value) in enumerate(zip(labels, values)):
        x0 = 90 + index * 125
        height = int(value / top * 280)
        color = (230, 140, 20) if index == highlight else (70, 120, 190)
        draw.rectangle([x0, 360 - height, x0 + 80, 360], fill=color, outline="black")
        draw.text((x0 + 8, 368), label, fill="black")
        draw.text((x0 + 26, 348 - height), str(value), fill="black")
    return image


def line_chart(title: str, labels: list[str], values: list[int], color: tuple[int, int, int]) -> Image.Image:
    image, draw = _canvas(title)
    top, bottom = max(values), min(values)
    span = max(top - bottom, 1)
    points = []
    for index, value in enumerate(values):
        x = 90 + index * (470 / max(len(values) - 1, 1))
        y = 340 - (value - bottom) / span * 260
        points.append((x, y))
    draw.line(points, fill=color, width=3)
    for (x, y), label, value in zip(points, labels, values):
        draw.ellipse([x - 4, y - 4, x + 4, y + 4], fill=color)
        draw.text((x - 14, 368), label, fill="black")
        draw.text((x - 10, y - 20), str(value), fill="black")
    return image


def pie_chart(title: str, labels: list[str], values: list[int]) -> Image.Image:
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.text((16, 12), title, fill="black")
    colors = [(70, 120, 190), (230, 140, 20), (90, 170, 90), (190, 60, 60)]
    total = sum(values)
    start = 0.0
    for index, (label, value) in enumerate(zip(labels, values)):
        extent = value / total * 360
        draw.pieslice(
            [130, 60, 430, 360], start=start, end=start + extent,
            fill=colors[index % len(colors)], outline="black",
        )
        mid = math.radians((start + extent / 2) % 360)
        draw.text(
            (280 + 190 * math.cos(mid), 210 + 190 * math.sin(mid)),
            f"{label} {value}%", fill="black",
        )
        start += extent
    return image


# ---------------------------------------------------------------- 文档内容
def _doc(sections: list[tuple[str, str]], heading: str) -> str:
    parts = [f"# {heading}"]
    for title, body in sections:
        parts.append(f"## {title}\n\n{body}")
    return "\n\n".join(parts) + "\n"


def _with_image(text: str, image: Image.Image, caption: str) -> str:
    encoded = _png_base64(image)
    return f"{text}\n\n![{caption}](data:image/png;base64,{encoded})\n\n（图：{caption}）\n"


DOCS: dict[str, str] = {}

# —— 性能主题（三篇互相干扰）——
DOCS["perf_latency.md"] = _with_image(
    _doc(
        [
            ("观测口径", "本报告统计线上核心接口的服务端延迟，采样点为每日高峰时段的两小时窗口。"
                        "统计口径为服务端处理耗时，不含客户端网络往返，已剔除超时重试与健康检查请求。"
                        "若需了解吞吐能力请参考压测报告，容量阈值请参考扩容方案。"),
            ("结论", "整体延迟在观测期内持续改善，具体数值与逐月趋势以下方折线图为准。"
                    "改善主要来自索引优化与连接池参数调整，与机房迁移无关。"),
            ("后续动作", "继续保持每周一次的参数巡检，若出现回退需要联动查看错误率报告，"
                        "确认是否为同一批发布引入。"),
        ],
        "核心接口延迟观测报告",
    ),
    line_chart("P99 Latency (ms)", ["Jan", "Feb", "Mar", "Apr"], [320, 280, 210, 150], (190, 60, 60)),
    "核心接口 P99 延迟折线图",
)

DOCS["perf_error_rate.md"] = _with_image(
    _doc(
        [
            ("观测口径", "本报告统计核心接口的服务端错误率，包含 5xx 与业务失败码，"
                        "以分钟为粒度聚合后取当月峰值。客户端取消与限流拒绝不计入分子。"),
            ("结论", "错误率在观测期内逐月下降，具体量级与趋势以下方折线图为准。"
                    "下降主要来自依赖超时重试策略的调整。"),
            ("告警联动", "错误率连续五分钟超过阈值会触发告警，告警规则见监控配置说明。"
                        "排查时建议同时拉取延迟观测报告，两者常由同一批发布共同影响。"),
        ],
        "核心接口错误率月报",
    ),
    line_chart("Error Rate (bps)", ["Jan", "Feb", "Mar", "Apr"], [85, 62, 40, 18], (200, 120, 20)),
    "核心接口错误率折线图",
)

DOCS["perf_throughput.md"] = _doc(
    [
        ("压测方法", "压测在独立环境执行，使用固定长度的请求体与预热后的连接池，"
                    "每个档位持续施压十分钟并取稳定区间数据。结果的并发上限以不出现排队为准。"),
        ("结果", "单实例稳定承载的并发连接数远高于线上峰值，瓶颈出现在下游存储的写入路径，"
                "而非应用进程本身。详细曲线见压测附件。"),
        ("与延迟的关系", "压测结论只覆盖吞吐能力，不替代延迟观测。"
                        "当并发继续上升时，延迟会先于错误率劣化，因此扩容判断应同时参考两者。"),
    ],
    "单实例吞吐压测报告",
)

DOCS["perf_capacity.md"] = _doc(
    [
        ("扩容触发条件", "当实例平均 CPU 使用率连续十五分钟超过百分之六十五，"
                        "或下游存储写入队列持续积压时，触发扩容流程。"),
        ("磁盘水位", "磁盘使用率超过百分之七十进入预警，超过百分之八十必须在当日提交扩容工单。"
                    "日志盘与数据盘分别统计，不合并计算。"),
        ("审批与执行", "扩容工单由值班架构师审批，执行窗口默认安排在次日凌晨。"
                      "紧急扩容可跳过窗口限制，但需在事后补充变更记录。"),
    ],
    "容量规划与扩容阈值方案",
)

# —— 账号与权限主题（三篇互相干扰）——
DOCS["account_policy.md"] = _doc(
    [
        ("账号申请", "所有系统账号必须实名申请，由直属主管与信息安全部门双重审批。"
                    "外包人员账号默认绑定项目结束日期，到期自动停用。"),
        ("权限变更", "权限变更需提交工单，说明变更原因与预期有效期。临时权限最长有效期三十天，"
                    "到期自动回收；如需延期必须重新提交审批，不允许在原工单上续期。"),
        ("离职与转岗", "员工离职当天由人力资源部门发起账号停用流程，信息安全部门在四小时内完成回收。"
                      "转岗人员的权限按新岗位最小必要原则重新分配，历史权限不自动继承。"),
    ],
    "账号与权限管理制度",
)

DOCS["login_faq.md"] = _doc(
    [
        ("忘记密码", "在登录页点击「忘记密码」，输入注册邮箱即可收到重置链接，链接二十四小时内有效。"
                    "若邮箱已停用，需要走人工申诉流程。"),
        ("账号被锁定", "连续五次输入错误密码会触发临时锁定，等待十五分钟后可再次尝试，"
                      "或联系管理员手动解锁。锁定期间不会影响已登录的会话。"),
        ("双因素认证", "启用双因素认证后，登录需要额外输入动态验证码。"
                      "建议所有管理员账号开启，普通账号可自行选择。"),
    ],
    "登录与密码常见问题",
)

DOCS["access_review.md"] = _doc(
    [
        ("复核范围", "每季度对全部生产系统的账号权限做一次复核，覆盖数据库、堡垒机、"
                    "发布平台与云控制台四类系统。"),
        ("复核流程", "由系统负责人导出权限清单并逐条确认，确认结果提交信息安全部门归档。"
                    "存在争议的权限先冻结再讨论，不允许边用边议。"),
        ("异常处理", "复核中发现的高危权限由信息安全部门直接回收并通报，"
                    "确有必要保留的需补充书面说明与补偿控制措施。"),
    ],
    "季度权限复核流程",
)

# —— 财务主题（两篇图表）——
DOCS["revenue_quarterly.md"] = _with_image(
    _doc(
        [
            ("口径说明", "本页汇总各季度营收情况，财务口径为合并报表，不含内部交易抵销。"
                        "若需了解区域结构请参考区域占比页。"),
            ("结论", "各季度营收的绝对值与排名以下方柱状图为准。"
                    "增长最快的季度在图中以橙色标出。"),
            ("说明", "营收确认遵循权责发生制，跨期项目按完工百分比分摊到相应季度。"),
        ],
        "季度营收报告",
    ),
    bar_chart("Quarterly Revenue (10k CNY)", ["Q1", "Q2", "Q3", "Q4"], [120, 180, 260, 150], highlight=2),
    "各季度营收柱状图",
)

DOCS["revenue_region.md"] = _with_image(
    _doc(
        [
            ("口径说明", "本页说明各大区营收占比构成，统计范围为自营渠道，代理渠道单独核算。"
                        "如需季度合计请参考季度营收页。"),
            ("结论", "各大区的占比以下方饼图为准，占比最高的大区在图中位于右上方扇区。"),
            ("汇率处理", "境外大区的营收按季度平均汇率折算为人民币，不追溯调整历史季度。"),
        ],
        "区域营收占比说明",
    ),
    pie_chart("Regional Share (%)", ["East", "South", "North", "West"], [45, 25, 20, 10]),
    "大区营收占比饼图",
)

# —— 运维主题（三篇互相干扰）——
DOCS["ops_backup.md"] = _doc(
    [
        ("备份策略", "核心数据库每日全量备份一次，每小时增量备份一次。"
                    "全量备份保留三十天，增量备份保留七天，归档备份保留一年。"),
        ("恢复演练", "每季度做一次恢复演练，演练环境与生产隔离。"
                    "演练结果需记录实际恢复耗时，并与服务等级目标比对。"),
        ("异地副本", "归档备份同步到异地机房，同步延迟要求不超过四小时。"
                    "异地副本的访问权限仅限信息安全部门。"),
    ],
    "备份与恢复管理规范",
)

DOCS["ops_incident.md"] = _doc(
    [
        ("分级标准", "故障按影响面分为三级：一级为核心链路不可用，二级为部分功能降级，"
                    "三级为体验类问题。分级由值班人员初判，事后可调整。"),
        ("响应时限", "一级故障要求五分钟内响应，十五分钟内拉起应急群；"
                    "二级故障要求十五分钟内响应；三级故障按正常工单处理。"),
        ("升级机制", "一级故障超过三十分钟未恢复自动升级到技术负责人，"
                    "超过一小时升级到业务负责人。升级只提升协调级别，不改变处置责任人。"),
    ],
    "故障响应流程",
)

DOCS["ops_monitor.md"] = _doc(
    [
        ("告警规则", "告警规则按服务维度配置，阈值取自过去三十天的分位统计，"
                    "避免使用拍脑袋的固定值。新增规则需先在观察模式运行一周。"),
        ("静默与抑制", "发布窗口内自动静默相关告警，静默时长默认三十分钟，"
                      "可由发布人手动延长。同一根因的多条告警做抑制，只保留最高优先级一条。"),
        ("值班交接", "值班交接需确认未闭环告警的处理进展，交接记录在应急群里留痕。"
                    "交接不清晰的告警由接班方重新分派，不默认沿用上一班的责任人。"),
    ],
    "监控告警配置说明",
)


# ---------------------------------------------------------------- 查询标注
QUERIES: list[dict[str, str]] = [
    # —— 纯视觉：图表里的事实没有写进正文 ——
    {"query": "延迟逐月下降的折线趋势图", "file": "perf_latency.md", "contains": "折线图"},
    {"query": "错误率随月份变化的趋势图", "file": "perf_error_rate.md", "contains": "折线图"},
    {"query": "各季度营收的柱状图", "file": "revenue_quarterly.md", "contains": "柱状图"},
    {"query": "各大区营收占比的饼图", "file": "revenue_region.md", "contains": "饼图"},
    # —— 相似文档区分（都是有图/同主题）——
    {"query": "哪个季度营收最高", "file": "revenue_quarterly.md", "contains": "柱状图"},
    {"query": "占比最高的是哪个大区", "file": "revenue_region.md", "contains": "饼图"},
    {"query": "响应时间随月份改善的情况", "file": "perf_latency.md"},
    {"query": "失败请求比例的变化情况", "file": "perf_error_rate.md"},
    # —— 性能主题的三篇互相干扰 ——
    {"query": "服务端处理耗时怎么统计的", "file": "perf_latency.md"},
    {"query": "单实例能承载多少并发连接", "file": "perf_throughput.md"},
    {"query": "CPU 使用率到多少要扩容", "file": "perf_capacity.md"},
    {"query": "磁盘使用率超过多少必须提交工单", "file": "perf_capacity.md"},
    # —— 账号权限主题 ——
    {"query": "临时权限最长能开多久", "file": "account_policy.md"},
    {"query": "密码输错几次会被锁定", "file": "login_faq.md"},
    {"query": "权限多久复核一次", "file": "access_review.md"},
    {"query": "员工转岗后原有权限怎么处理", "file": "account_policy.md"},
    # —— 运维主题 ——
    {"query": "全量备份保留多久", "file": "ops_backup.md"},
    {"query": "一级故障多久内必须响应", "file": "ops_incident.md"},
    {"query": "发布期间告警静默多久", "file": "ops_monitor.md"},
    {"query": "异地副本同步延迟要求", "file": "ops_backup.md"},
]


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 A/B 评测合成语料")
    parser.add_argument("--out", default="eval_corpus", help="输出目录（默认 eval_corpus）")
    args = parser.parse_args()

    out = Path(args.out)
    docs_dir = out / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    for name, content in DOCS.items():
        (docs_dir / name).write_text(content, encoding="utf-8")

    queries_path = out / "queries.jsonl"
    with queries_path.open("w", encoding="utf-8") as handle:
        for item in QUERIES:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")

    total_chars = sum(len(content) for content in DOCS.values())
    image_count = sum(content.count("data:image/png;base64,") for content in DOCS.values())
    print(f"已生成 {len(DOCS)} 篇文档（{image_count} 个内嵌图表，合计 {total_chars} 字符）→ {docs_dir}")
    print(f"已生成 {len(QUERIES)} 条查询 → {queries_path}")


if __name__ == "__main__":
    main()
