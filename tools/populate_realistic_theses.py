"""Populate six-page synthetic theses after build_realistic_30_demo.py.

Run with the project's Python environment. Both destinations are explicit.
"""

import argparse
import hashlib
import io
import json
import os
import random
import re
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from statistics import mean

from fastapi import FastAPI
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.lib.textsplit import wordSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from aqp.candidates import CandidateInput, register_candidates
from aqp.comparisons import ComparisonInput, register_comparisons
from aqp.cultivation_models import signal_discrimination
from aqp.store import connection
from aqp.thesis_review import (
    EXPERT_NOTICE,
    PARSER,
    _reverify_stored_items,
    rubric_for,
    thesis_portrait,
)


def dump(value):
    return json.dumps(value, ensure_ascii=False)


# Match the proposal first. Some departments host several distinct research groups.
# Each protocol specifies a sampling unit, an adverse condition, paired estimators,
# an error measure, and a methodological reference.
PROTOCOLS = [
    (
        "跨语言 检索",
        "平行查询簇",
        "低频语种",
        "双塔余弦检索",
        "局部邻域校准",
        "首条相关结果漏检率",
    ),
    (
        "长文本 注意力",
        "长文档",
        "跨段依赖",
        "固定滑窗注意力",
        "跨度自适应连接",
        "证据句漏检率",
    ),
    ("联邦", "客户端", "标签偏移", "样本数加权聚合", "分布偏差校正", "少数类误判率"),
    (
        "分割 影像",
        "受试者影像",
        "边界低对比",
        "阈值伪标签",
        "边界一致性筛选",
        "轮廓漏分率",
    ),
    ("文献 抽取", "论文摘要", "嵌套实体", "线性序列标注", "跨度联合解码", "实体漏识率"),
    (
        "交通 路网 车流 信号配时",
        "路段时窗",
        "高峰拥堵",
        "历史同期均值",
        "相邻路段时滞校正",
        "速度预测相对误差",
    ),
    (
        "桥梁 土木 桥墩 损伤 荷载",
        "振动时窗",
        "温度漂移",
        "静态模态阈值",
        "温度分层残差识别",
        "损伤告警误判率",
    ),
    (
        "控制 机器人 跟踪 伺服",
        "闭环轨迹",
        "负载跃变",
        "固定增益反馈",
        "扰动观测补偿",
        "归一化跟踪误差",
    ),
    (
        "建筑 能耗 暖通 围护 热舒适",
        "建筑运行日",
        "过渡季启停",
        "度日回归",
        "占用时段热惯性修正",
        "负荷预测相对误差",
    ),
    (
        "管理 供应链 调度 库存 决策 物流",
        "补货周期",
        "交付延迟",
        "固定安全库存",
        "滚动分位数补货",
        "订单缺货率",
    ),
    (
        "异常检测 故障诊断",
        "传感器时窗",
        "通道失配",
        "单通道残差阈值",
        "图邻域预测",
        "异常漏报率",
    ),
    (
        "视觉问答 跨模态",
        "互补图像对",
        "语言先验偏移",
        "问题单模态分类",
        "互补图像约束",
        "配对回答错误率",
    ),
    (
        "",
        "独立样本簇",
        "类别分布偏移",
        "经验风险最小化",
        "分层置信校准",
        "分箱校准误差",
    ),
]


# Benchmark, task in English, operational definition, primary paper and stable locator.
BENCHMARKS = {
    "平行查询簇": (
        "Tatoeba",
        "cross-lingual sentence retrieval",
        "以语种对为层。对归一化嵌入取余弦相似度，再减去邻域均值以抑制枢纽句：CSLS(x,y) = 2 cos(x,y) - r(x) - r(y)。",
        "Feng et al. Language-agnostic BERT Sentence Embedding. arXiv:2007.01852.",
        "Conneau et al. Word Translation Without Parallel Data. arXiv:1710.04087.",
    ),
    "长文档": (
        "WikiHop",
        "long-document evidence retrieval",
        "对角滑窗外仅保留全局查询位置。设序列长度为 L、窗口宽度为 w，全局标记数为 g，则注意力边数随 L(w+g) 增长。按证据所在段落距离分层。",
        "Beltagy et al. Longformer: The Long-Document Transformer. arXiv:2004.05150.",
        "Welbl et al. Constructing Datasets for Multi-hop Reading Comprehension Across Documents. TACL, 2018.",
    ),
    "客户端": (
        "LEAF / FEMNIST",
        "writer-partitioned federated classification",
        "客户端按书写者划分。FedAvg 更新 w = sum(n_k w_k) / sum(n_k)，其中 n_k 为第 k 个客户端的样本数；另报客户端宏平均，以显示大客户端权重的影响。",
        "Caldas et al. LEAF: A Benchmark for Federated Settings. arXiv:1812.01097.",
        "McMahan et al. Communication-Efficient Learning of Deep Networks from Decentralized Data. AISTATS, 2017.",
    ),
    "受试者影像": (
        "Medical Segmentation Decathlon",
        "segmentation under low boundary contrast",
        "体积重叠采用 Dice = 2|P ∩ G| / (|P| + |G|)，P 和 G 分别是预测掩膜与参考标注。以受试者隔离切片，另行记录边界带内的漏分比例。",
        "Antonelli et al. The Medical Segmentation Decathlon. Nat Commun, 2022. doi:10.1038/s41467-022-30695-9.",
        "Ronneberger et al. U-Net: Convolutional Networks for Biomedical Image Segmentation. MICCAI, 2015.",
    ),
    "论文摘要": (
        "SciERC",
        "scientific entity span extraction",
        "候选跨度表示由首尾位置向量拼接得到。精确匹配同时要求跨度边界和实体类型相同；按此口径计算漏识率 FN/(TP+FN)，嵌套实体分别计数。",
        "Luan et al. Multi-Task Identification of Entities, Relations, and Coreference for Scientific Knowledge Graph Construction. arXiv:1808.09602.",
        "Lee et al. End-to-end Neural Coreference Resolution. EMNLP, 2017.",
    ),
    "路段时窗": (
        "METR-LA / PEMS-BAY",
        "graph-based traffic speed forecasting",
        "将传感器视为有向图节点。令 P = D^(-1) A，其中 A 为邻接矩阵，D 为出度矩阵；P 的 k 次幂传播 k 跳速度信息。训练窗严格先于检验窗。",
        "Li et al. Diffusion Convolutional Recurrent Neural Network: Data-Driven Traffic Forecasting. arXiv:1707.01926.",
        "Wu et al. Graph WaveNet for Deep Spatial-Temporal Graph Modeling. IJCAI, 2019.",
    ),
    "振动时窗": (
        "Z24 Bridge",
        "temperature-conditioned modal monitoring",
        "以健康监测期拟合温度 T 与频率 f 的关系。对残差 e = f - f_hat(T) 设阈值，并在后续渐进损伤期核对异常；按时窗分组避免相邻记录泄漏。",
        "Peeters and De Roeck. One-year monitoring of the Z24-Bridge: environmental effects versus damage events. Earthquake Eng Struct Dyn, 2001.",
        "KU Leuven Structural Mechanics. Z24 Bridge benchmark. https://bwk.kuleuven.be/bwm/z24",
    ),
    "闭环轨迹": (
        "DeepMind Control Suite / cartpole",
        "disturbance rejection in cart-pole stabilization",
        "在摆杆平衡任务上保持控制周期相同，估计残余扰动后再更新输入。用 J = sum(q e_t^2 + r u_t^2) 权衡偏差和控制能量；负载变化是本例附加的扰动设定。",
        "Tassa et al. DeepMind Control Suite. arXiv:1801.00690.",
        "Astrom and Murray. Feedback Systems. Princeton University Press, 2008.",
    ),
    "建筑运行日": (
        "Building Data Genome 2",
        "weather-normalized building energy prediction",
        "将电表读数聚合到建筑日并匹配气象记录；用 HDD = max(0, Tb - Tmean) 表示供暖度日数，再加入前一日负荷刻画热惯性。仅在开发期确定平衡温度 Tb。",
        "Miller et al. The Building Data Genome Project 2, energy meter data from the ASHRAE Great Energy Predictor III competition. arXiv:2006.02273.",
        "Clarke. Energy Simulation in Building Design. Butterworth-Heinemann, 2001.",
    ),
    "补货周期": (
        "M5 Forecasting",
        "quantile-based retail replenishment",
        "商品门店日销量按滚动起点切分，缺货成本 Cu 与持有成本 Co 给出分位点 q = Cu/(Cu+Co)。用开发窗口估计需求分位数；库存和交付延迟均为另设模拟条件。",
        "Makridakis et al. M5 accuracy competition: Results, findings, and conclusions. doi:10.1016/j.ijforecast.2021.11.013.",
        "Makridakis et al. The M5 uncertainty competition: Results, findings and conclusions. Int J Forecasting, 2022.",
    ),
    "传感器时窗": (
        "SWaT",
        "multivariate sensor anomaly detection",
        "在正常期估计传感器间的依赖图，以邻域预测值与当前观测之差形成异常分数。对每个通道先以中位数和四分位距标准化残差，再比较同一告警预算下的漏检比例。",
        "Deng and Hooi. Graph Neural Network-Based Anomaly Detection in Multivariate Time Series. arXiv:2106.06947.",
        "Mathur and Tippenhauer. SWaT: A Water Treatment Testbed for Research and Training on ICS Security. CySWater, 2016.",
    ),
    "互补图像对": (
        "VQA v2",
        "language bias in visual question answering",
        "固定问题并替换互补图像，对两图均答对记一次成功。配对误差为 1 - N_both/N_pair，使仅依赖问题先验的预测暴露出来。",
        "Goyal et al. Making the V in VQA Matter. arXiv:1612.00837.",
        "Antol et al. VQA: Visual Question Answering. ICCV, 2015.",
    ),
    "独立样本簇": (
        "CIFAR-100",
        "confidence calibration under class shift",
        "校准概率 p = softmax(z/T)，在开发集上最小化负对数似然选择 T。温度缩放保持类别排序，评价量采用置信度与经验正确率间的分箱校准误差。",
        "Guo et al. On Calibration of Modern Neural Networks. arXiv:1706.04599.",
        "Krizhevsky. Learning Multiple Layers of Features from Tiny Images. University of Toronto, 2009.",
    ),
}


BENCHMARK_NOTES = {
    "平行查询簇": "Tatoeba 的双语互译句可作为已知相关项。将同一目标句的改写分到训练与检验两侧会夸大召回能力，因此按翻译簇隔离，并单列低频语种。",
    "长文档": "WikiHop 要求跨多个支撑文档推断答案。窗口截断会移除位于远段的证据，即使最终答案仍可猜中；因此把答案正确与证据可达视为两个不同问题。",
    "客户端": "FEMNIST 以书写者组织手写字符。个别书写者缺失某些类别，按字符随机混洗会消除客户端异质性。故客户端内先汇总误差，再与总体微平均对照。",
    "受试者影像": "Medical Segmentation Decathlon 同时包含多种器官与模态。这里限定到单项分割任务；同一体积的切片高度相关，不能作为独立受试者计数。",
    "论文摘要": "SciERC 提供科学摘要的实体、关系与共指标注。跨度错一词即可能改变关系的两个端点，故把边界偏移与实体类别判错分开登记。",
    "路段时窗": "METR-LA 与 PEMS-BAY 提供道路传感器速度序列。早晚峰值并非同时到达相邻路段；有向传播的时滞应由历史窗口估计，不能从检验时段反推。",
    "振动时窗": "Z24 长期监测把环境变化与后续渐进损伤联系起来。温度也会改变频率，因此一次频移不能直接解释为损伤；须先在健康期估计温度条件下的参考范围。",
    "闭环轨迹": "DeepMind Control Suite 的 cartpole 任务可重复设置状态与动作。只有初始偏角、采样周期和动作饱和界限一致，两条轨迹的控制代价才可直接配对。",
    "建筑运行日": "Building Data Genome 2 将建筑电表与天气记录配套提供。室外气温不能完全代理占用变化；节假日和过渡季宜单列，否则气象归一可能吸收运营策略的影响。",
    "补货周期": "M5 发布门店商品销量、价格与日历信息。销量不直接给出潜在需求或库存余额；本文额外设定交付周期，把销量预测误差传递到模拟补货决策。",
    "传感器时窗": "SWaT 的传感器记录存在跨通道时序关联。单变量越限与多通道关系失配对应不同故障形态；应在固定误报预算下比较两类检测器。",
    "互补图像对": "VQA v2 以互补图像削弱语言先验。同一问题可因图像不同而有不同答案；单图总体准确率无法直接显示模型是否真正依赖了视觉信息。",
    "独立样本簇": "CIFAR-100 提供细粒度类别。将类别条件分布作为压力测试时，应同时报告各组置信度与正确率，否则总体校准可能掩盖少数类的过度自信。",
}


def roster(db, *, submitted_pending=()):
    rows = db.execute("""
        SELECT s.*, e.stage,e.thesis_score,e.research_score,e.progress_score,r.cutoff,
               coalesce(u.version,r.version) AS stage_version,
               coalesce(u.thesis_weight,r.thesis_weight) AS thesis_weight,
               (SELECT json_extract(payload,'$.选题标题') FROM milestone_records m
                WHERE m.student_id=s.id AND category='topic' AND active=1
                ORDER BY json_extract(payload,'$.实际日期') DESC,m.id DESC LIMIT 1) AS topic,
               (SELECT g.name FROM mentor_group_relations m JOIN research_groups g ON g.id=m.group_id
                WHERE m.student_id=s.id AND m.start_date<=r.cutoff AND
                (m.end_date IS NULL OR m.end_date>=r.cutoff) ORDER BY m.start_date DESC LIMIT 1) AS team
        FROM stage_simulation_students e JOIN students s ON s.id=e.student_id
        JOIN stage_simulation_rules r USING(cycle,stage)
        LEFT JOIN stage_simulation_unified_weights u USING(cycle,stage)
        WHERE s.active=1 ORDER BY r.cutoff DESC,e.cycle DESC,s.student_number
    """)
    latest = {}
    for row in rows:
        latest.setdefault(row["id"], dict(row))
    students = list(latest.values())
    for s in students:
        scores = [
            s[k] for k in ("research_score", "progress_score") if s[k] is not None
        ]
        s["strength"] = sum(scores) / len(scores) if scores else 75
        base = s["strength"]
        s["score"] = (
            s["thesis_score"]
            if s["thesis_score"] is not None
            else (
                min(94, base)
                if base >= 90
                else max(54, min(62, base))
                if base < 65
                else max(78, min(87, base))
            )
        )
    # Include completed review-stage theses and the cross-group degree programme
    # shown on the first screen. Missing review evidence stays pending.
    first = min(students, key=lambda s: s["id"])
    core = (first["college"], first["major"])
    selected = [s for s in students if s["id"] in submitted_pending or
                (s["stage"] == "论文评阅期" and s["thesis_score"] is not None)
                or (s["stage"] == "培养中期" and (s["college"], s["major"]) == core)]
    if len(selected) < 12:
        raise ValueError("完整论文及核心专业样本不足十二篇")
    return selected


def manuscript(s):
    fields = (s["topic"] or "", s["team"] or "", s["major"])
    protocol = next(
        (
            p
            for field in fields
            for p in PROTOCOLS[:-1]
            if any(word in field for word in p[0].split())
        ),
        PROTOCOLS[-1],
    )
    _, unit, stress, baseline, method, metric = protocol
    dataset, task, formula, ref1, ref2 = BENCHMARKS[unit]
    title = (
        s["topic"] or f"面向{stress}的{method}及其验证"
    ) + f"——基于{dataset}的对照设计"
    seed = int(
        hashlib.sha256((s["student_number"] + title).encode()).hexdigest()[:10], 16
    )
    rng = random.Random(seed)
    score = s["score"]
    high, weak = score >= 90, score < 70
    n = (
        rng.randint(28, 44)
        if high
        else rng.randint(8, 12)
        if weak
        else rng.randint(16, 26)
    )
    ratio = (
        rng.uniform(0.63, 0.77)
        if high
        else rng.uniform(0.92, 1.07)
        if weak
        else rng.uniform(0.78, 0.92)
    )
    strata = ["常规条件", stress, "极端扰动"]
    rows = []
    for i, name in enumerate(strata[: 3 if high else 2]):
        baseline_errors = [rng.uniform(7, 15) + 4 * i for _ in range(n)]
        corrected_errors = [
            x * (ratio + 0.02 * i) + rng.uniform(-2, 2) for x in baseline_errors
        ]
        rows.append(
            (name, n, round(mean(baseline_errors), 2), round(mean(corrected_errors), 2))
        )
        if i == 1 and high:
            paired = [x - y for x, y in zip(baseline_errors, corrected_errors)]
            bootstrap = sorted(mean(rng.choices(paired, k=n)) for _ in range(1000))
    _, _, a, b = rows[1]
    diff = round(a - b, 2)
    quotes = [
        f"研究关注{stress}下的{metric}。",
        f"以{baseline}为基线检验组间差异。",
        f"以{unit}为单位锁定训练与检验边界。",
        f"扰动层的配对差为{diff:.2f}个百分点。",
        f"本文以{metric}作为误差口径。",
    ]
    comments = [
        f"将{stress}限定为主要风险，并用{metric}直接表述后果，问题边界可检验。",
        f"第1章借助 {dataset} 的抽样边界说明了{baseline}的局限。"
        + (
            "分层对照把该假设与误差变化联系起来。"
            if high
            else "尚需讨论替代假设及其适用条件。"
        ),
        f"按{unit}隔离检验集，{n}个独立单元构成每层分母。"
        + ("三层对照支持稳健性分析。" if high else "宜另设来源独立的复验集。"),
        f"{method}在{stress}层相对基线的差值为{diff:.2f}个百分点。"
        + (
            "极端扰动复验仍支持该增量。"
            if high
            else "增量较小，尚不足以确认可迁移性。"
            if weak
            else "应增加另一种强基线以界定贡献。"
        ),
        f"表中列明{metric}的分母及差值方向。"
        + (
            "建议将关键定义收入符号表。"
            if not weak
            else "建议在摘要中明确单批次样本的限制并统一图表编号。"
        ),
    ]
    limit = (
        "极端扰动层另行锁定，在模型选择完成后才解封。"
        if high
        else "仅在单批次内完成双层比较，未安排独立批次复验。"
        if weak
        else "分层检验覆盖两类状态，尚未验证极端扰动和跨来源迁移。"
    )
    chapters = [
        (
            "学位论文",
            [
                title,
                f"{s['level']}学位论文",
                f"作者　{s['name']}",
                f"学科专业　{s['major']}",
                f"培养单位　{s['college']}",
                f"研究团队　{s['team'] or s['major']}",
                s["cutoff"][:7],
            ],
        ),
        (
            "摘要与目录",
            [
                f"摘要　参照 {dataset} 的任务定义，针对《{title}》所涉及的观测偏差，本文选择{unit}作为抽样单元，比较{baseline}与{method}。传统评价往往合并不同工况，因而难以判断误差下降究竟来自方法改进，还是来自检验样本构成的变化。",
                f"在每层{n}个单元的配对试验中，{stress}条件下的{metric}由{a:.2f}%变为{b:.2f}%。{limit}",
                f"关键词　{method}；{stress}；配对检验",
                "Abstract",
                f"Using the {dataset} protocol for {task}, this synthetic case study evaluates a stratified correction against a fixed baseline on paired observations. Each stratum contains {n} independent units. Under the designated stress condition, the baseline error is {a:.2f}% and the corrected error is {b:.2f}%. The estimated effect is conditional on the sampling regime.",
                "目录",
                "第一章　绪论与相关工作 ................................ 3",
                "第二章　核心方法 ...................................... 4",
                "第三章　实验与分析 .................................... 5",
                "第四章　结论与参考文献 ................................ 6",
            ],
        ),
        (
            "第一章　绪论与相关工作",
            [
                "1.1 研究对象",
                quotes[0],
                f"{title}的实际困难在于同一测量值可能对应不同运行状态。若以总体均值决定模型优劣，占比更大的常规条件会掩盖少见条件中的失效。本文把问题收窄到一个可核对的差值，即同一{unit}上两种方法的成对误差。",
                BENCHMARK_NOTES[unit],
                "1.2 理论基础与研究缺口",
                quotes[1],
                "参照文献[1]的建模思路，先建立不含状态修正的预测，再考察条件分布改变时残差是否系统偏移。该假设要求观测口径一致，但不要求不同单元方差相等。",
                f"据此提出两个问题：在相同检验边界下，{method}能否降低{metric}？当状态转入{stress}时，这种改变量是否仍然存在？两个问题分别由表1的常规层和扰动层回答。",
            ],
        ),
        (
            "第二章　核心方法",
            [
                "2.1 抽样边界与预处理",
                quotes[2],
                f"先按{unit}建立索引，再登记所属状态；同一索引的重复片段始终保留在同一集合。校准参数只由开发集估计，检验端仅接收冻结后的预测。无有效观测的单元排除并登记原因，不以零误差替代。",
                "2.2 方法与配对估计",
                formula,
                f"第一步以{baseline}建立参照值。第二步采用{method}对状态相关偏差作修正，并在同一批单元上计算{metric}。设两法误差为 B 和 M，报告 D = B - M，正值表示修正方法误差较小。",
                f"各层分别计算配对均值，不按样本片段数加权，以免高频采样的{unit}主导结果。每层检验单元数预先设为{n}。{limit}",
                "2.3 复核路径",
                "文献[1-2]给出基准或方法背景；表1保留原始百分比，读者可从两列均值独立复核各层差值。",
            ],
        ),
        (
            "第三章　实验与分析",
            [
                "3.1 对照设置",
                f"以{baseline}为基线，仅替换{method}对应的估计步骤。保持观测窗口和评价口径一致，检验阶段不调整参数。各条件分别汇总，数值为模拟试验记录。",
                f"表1　{metric}的分层配对结果",
                "TABLE",
                "3.2 结果解释",
                quotes[3],
                f"表1中{stress}层的基线误差为{a:.2f}%，修正后为{b:.2f}%。两列均值之差仅描述本批次效果，样本量以独立{unit}计，同一单元内的重复记录不增加自由度。",
                f"误差分析须区别状态偏移与测量噪声。若部署端的{stress}出现频率改变，应按目标端频率重新汇总各层结果，不能直接搬用当前平均差。",
            ],
        ),
        (
            "第四章　结论与参考文献",
            [
                "4.1 主要发现",
                quotes[4],
                f"围绕《{title}》，本文把{baseline}与{method}置于相同的检验边界中。结论限于表1所列工况：在{stress}下，观测到的误差差值为{diff:.2f}个百分点。",
                "4.2 局限与后续研究",
                limit,
                f"下一步需从独立来源重新抽取{unit}，预先登记失败判据，并同时报告区间估计及失效样例。在验证前，不宜把当前阈值作为实际部署的统一阈值。",
                "参考文献",
                f"[1] {ref1}",
                f"[2] {ref2}",
                *(
                    [
                        "[3] Efron and Tibshirani. An Introduction to the Bootstrap. Chapman & Hall, 1993."
                    ]
                    if high
                    else []
                ),
            ],
        ),
    ]
    if high:
        chapters[4][1].append(
            f"按独立单元重采样 1000 次，扰动层平均差的 95% 百分位区间为 [{bootstrap[24]:.2f}, {bootstrap[974]:.2f}] 个百分点。区间仅反映模拟样本内部波动。"
        )
        chapters[3][1].extend(
            [
                "2.4 稳健性检查",
                f"以{unit}为块执行有放回重采样，每次同时抽取两法在该单元的观测。文献[3]给出自助法依据。区间针对条件均值，不对独立来源作外推。",
            ]
        )
    defense = (
        f"委员追问{stress}层为何按{unit}计数。答辩人据表1重算{a:.2f}与{b:.2f}之差，"
        + (
            "并说明极端扰动组如何独立封存，建议通过答辩。"
            if high
            else "未能说明外部复验和区间估计方案，建议重大修改后复核。"
            if weak
            else "能够解释误差方向；建议定稿时补交跨来源验证计划。"
        )
    )
    return title, chapters, rows, quotes, comments, defense


def pdf_font():
    font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/simsun.ttc"
    if font.is_file():
        pdfmetrics.registerFont(TTFont("ThesisSong", str(font), subfontIndex=0))
        return "ThesisSong"
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"


def render(title, chapters, rows, font):
    stream = io.BytesIO()
    c = Canvas(stream, pagesize=A4, invariant=1, pageCompression=1)
    c.setTitle(title)
    width, height = A4
    sections = []
    references = []
    for page, (heading, paragraphs) in enumerate(chapters, 1):
        c.setFillColorRGB(0.15, 0.22, 0.27)
        c.setFont(font, 9)
        c.drawString(56, height - 45, "研究生学位论文　 /　 合成研究样本")
        c.drawRightString(width - 56, height - 45, f"{page} / 6")
        c.line(56, height - 54, width - 56, height - 54)
        cover = page == 1
        y = height - (158 if cover else 105)
        c.setFont(font, 24 if cover else 20)
        c.drawString(56, y, heading)
        sections.append({"page": page, "text": heading})
        y -= 55 if cover else 38
        for index, paragraph in enumerate(paragraphs):
            if paragraph == "TABLE":
                for row in [
                    ("条件", "单元数", "基线 (%)", "修正 (%)", "差值 (pp)"),
                    *(
                        (label, str(n), f"{a:.2f}", f"{b:.2f}", f"{a - b:.2f}")
                        for label, n, a, b in rows
                    ),
                ]:
                    c.setFont(font, 11)
                    for x, value in zip((66, 185, 256, 348, 440), row):
                        c.drawString(x, y, value)
                    c.setStrokeColorRGB(0.76, 0.79, 0.80)
                    c.line(60, y - 6, width - 60, y - 6)
                    y -= 25
                y -= 12
                continue
            sub = bool(re.match(r"^\d\.\d ", paragraph)) or paragraph in (
                "Abstract",
                "目录",
                "参考文献",
            )
            if sub:
                sections.append({"page": page, "text": paragraph})
            size = (20 if index == 0 else 14) if cover else 14 if sub else 12.5
            if paragraph.isascii() and not sub:
                face = "Times-Roman"
            else:
                face = font
            c.setFont(face, size)
            lines = wordSplit(paragraph, width - 112, face, size)
            for _, line in lines:
                if y < 55:
                    raise ValueError(f"排版溢出：{title} 第 {page} 页")
                c.drawString(56, y, line)
                y -= size * 1.62
            y -= 19 if cover else 7
            if paragraph.startswith("["):
                references.append({"page": page, "text": paragraph})
        c.showPage()
    c.save()
    content = stream.getvalue()
    pages = [
        {"page": i, "text": page.extract_text()}
        for i, page in enumerate(PdfReader(io.BytesIO(content), strict=True).pages, 1)
    ]
    parsed = {
        "pages": pages,
        "sections": sections,
        "references": references,
        "page_count": len(pages),
        "character_count": sum(len(p["text"]) for p in pages),
        "section_count": len(sections),
        "reference_count": len(references),
        "semantic_features": "未提取",
        "method": "本地 PDF 逐页提取；章节按标题、参考文献按条目计数",
    }
    return content, parsed


def populate_paper(db, s, label, actor, rubric, folder, font, now):
    title, chapters, table, quotes, comments, defense = manuscript(s)
    content, parsed = render(title, chapters, table, font)
    digest = hashlib.sha256(content).hexdigest()
    sid, score = s["id"], s["score"]
    filename = f"realistic-thesis-{sid}-{digest[:20]}.pdf"
    target = folder / filename
    if not target.exists() or target.read_bytes() != content:
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as out:
            tmp = Path(out.name)
        try:
            tmp.write_bytes(content)
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)
    paper = db.execute(
        "SELECT * FROM paper_versions WHERE relative_path=?", (filename,)
    ).fetchone()
    if paper is None:
        version = db.execute(
            "SELECT coalesce(max(version),0)+1 FROM paper_versions WHERE student_id=?",
            (sid,),
        ).fetchone()[0]
        pid = db.execute(
            """INSERT INTO paper_versions(student_id,version,title,level,discipline,year,
            relative_path,sha256,original_filename,size,covered_student_ids,uploaded_by,created_at,status,result)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'succeeded',?)""",
            (
                sid,
                version,
                title,
                s["level"],
                s["major"],
                s["cutoff"][:4],
                filename,
                digest,
                re.sub(r'[<>:"/\\|?*]', "－", title) + ".pdf",
                len(content),
                dump([sid]),
                actor,
                now,
                dump(parsed),
            ),
        ).lastrowid
    else:
        pid, version = paper["id"], paper["version"]
    if s["stage"] == "论文评阅期" and s["thesis_score"] is None:
        # The manuscript and one anonymous response exist; the panel has not
        # issued a complete review, so do not create an official score or defense.
        db.execute(
            """INSERT OR IGNORE INTO external_assessments(category,paper_version_id,batch,
            anonymous_code,template_version,scores,comment,source,recorded_by)
            VALUES('blind_reviews',?,'学位考核模拟',?,'simulation-v1',?,?,?,?)""",
            (pid, digest[:12], dump({"quality": score}), comments[0], "学位论文合成样本", actor),
        )
        return pid
    items = []
    offsets = (2, -1, 1, -3, 1) if score < 70 else (1, -2, 2, 0, -1)
    for criterion, page, quote, comment, offset in zip(
        rubric, (3, 3, 4, 5, 6), quotes, comments, offsets, strict=True
    ):
        items.append(
            {
                "key": criterion["criterion_key"],
                "score": score + offset,
                "comment": comment,
                "status": "已核验",
                "evidence": {
                    "page": page,
                    "quote": quote,
                    "section": chapters[page - 1][0],
                },
            }
        )
    items, overall = _reverify_stored_items(
        items, rubric, parsed["pages"], parsed["sections"]
    )
    if overall != round(score, 2):
        raise ValueError(f"{title}：分项或引文未通过核验 {items}")
    summary = f"《{title}》模拟盲审。{comments[3]} {comments[2]}"
    review = {
        "mode": "simulation",
        "version_id": pid,
        "file_version": version,
        "sha256": digest,
        "rubric_version": "thesis-demo-v2",
        "status": "succeeded",
        "source": "simulated_model_review",
        "model": "合成五维盲审样本",
        "model_config_version": 0,
        "parser_config": PARSER,
        "overall_score": overall,
        "summary": summary,
        "expert_evaluation": EXPERT_NOTICE,
        "items": items,
    }
    db.execute(
        """INSERT INTO paper_thesis_reviews(version_id,rubric_version,actor_id,created_at,status,source,
        model,model_config_version,parser_config,overall_score,summary,result)
        SELECT ?,?,?,?,?,?,?,?,?,?,?,? WHERE NOT EXISTS(SELECT 1 FROM paper_thesis_reviews
        WHERE version_id=? AND model=? AND rubric_version=? AND result=?)""",
        (
            pid,
            review["rubric_version"],
            actor,
            now,
            "succeeded",
            review["source"],
            review["model"],
            0,
            PARSER,
            overall,
            summary,
            dump(review),
            pid,
            review["model"],
            review["rubric_version"],
            dump(review),
        ),
    )
    db.execute(
        """INSERT INTO paper_labels(paper_id,version,label,confirmed_by,basis,entered_by,created_at)
        SELECT ?,1,?,'模拟学位评议组',?,?,? WHERE NOT EXISTS(SELECT 1 FROM paper_labels WHERE paper_id=?)""",
        (
            pid,
            label,
            f"五维核验 {overall:g} 分；参照本批次论文和阶段表现分组。{comments[3]}",
            actor,
            now,
            pid,
        ),
    )
    blind = f"《{title}》：{comments[0]}{comments[3]}{comments[4]}"
    for category, comment, scores in [
        ("blind_reviews", blind, {"quality": overall}),
        (
            "defenses",
            defense,
            {i["name"]: score - offset for i, offset in zip(items, offsets)},
        ),
    ]:
        template = "simulation-v1" if category == "blind_reviews" else "realistic-thesis-assessment-v2"
        db.execute(
            """INSERT OR IGNORE INTO external_assessment_templates(version,simulation,items,state,
            confirmed_by,basis,created_by,activated_by,activated_at) VALUES(?,1,?,'active','模拟学位评议组',
            '各分项百分制，取算术均值',?,?,?)""",
            (template, dump(dict.fromkeys(scores, 100)), actor, actor, now),
        )
        db.execute(
            """INSERT INTO external_assessments(category,paper_version_id,batch,anonymous_code,
            template_version,scores,comment,source,recorded_by) VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(category,paper_version_id,batch,anonymous_code) DO UPDATE SET
            scores=excluded.scores,comment=excluded.comment WHERE source=excluded.source AND
            (scores<>excluded.scores OR comment<>excluded.comment)""",
            (
                category,
                pid,
                "学位考核模拟",
                digest[:12],
                template,
                dump(scores),
                comment,
                "学位论文合成样本",
                actor,
            ),
        )
    record = dict(s, version=s["stage_version"])
    portrait = thesis_portrait(db, actor, sid, record)
    if not portrait["thesis_paper"] or portrait["thesis_paper"]["version_id"] != pid:
        raise ValueError(f"{title} 不是该生在评价日期可见的最新版本")
    if not record["thesis_weight"]:
        # Mid-cycle portraits hide scoring by design. Exercise the same evidence
        # path using an in-memory review-stage weight; never change the stage row.
        portrait = thesis_portrait(db, actor, sid, dict(record, thesis_weight=1))
    if portrait["thesis_status"] != "已计分" or len(portrait["thesis_items"]) != 5:
        raise ValueError(f"{title}：画像核验失败 {portrait['thesis_summary']}")
    return pid


def populate(path, folder):
    if not path.is_file():
        raise FileNotFoundError(path)
    folder.mkdir(parents=True, exist_ok=True)
    font, now = pdf_font(), int(time.time())
    app = FastAPI()
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        students = roster(db)
        users = db.execute(
            "SELECT id FROM users WHERE active=1 AND school_full=1 ORDER BY id"
        ).fetchone()
        if not users:
            raise ValueError("演示库缺少有全校范围授权的启用账号")
        actor = users["id"]

        def current(db, request):
            return users, ""

        paper, snapshot, _ = register_comparisons(app, path, current)
        register_candidates(app, path, current, paper, snapshot)
        endpoints = {r.name: r.endpoint for r in app.routes if hasattr(r, "endpoint")}
        rubric_version, rubric = rubric_for(db, "stage-demo-v2")
        if rubric_version != "thesis-demo-v2":
            raise ValueError("目标库缺少 thesis-demo-v2 量表，请先完成应用迁移")
        ranked = sorted(
            students, key=lambda s: (s["score"], s["strength"]), reverse=True
        )
        first = min(students, key=lambda s: s["id"])
        core = [s for s in ranked if (s["college"], s["major"]) == (first["college"], first["major"])]
        # Synthetic expert labels are relative to the programme's paper sample.
        excellent = {s["id"] for s in core[:len(core)//2]}
        excellent.update(s["id"] for s in ranked if s not in core and s["score"] >= 90)
        db.execute("""DELETE FROM external_assessments WHERE batch='模拟评分批次' AND
            source='模拟演示数据（学位办）' AND comment LIKE '模拟评语：方法清晰，有创新点%'""")
        for s in students:
            s["label"] = "优秀" if s["id"] in excellent else "普通"
            s["paper_id"] = populate_paper(
                db, s, s["label"], actor, rubric, folder, font, now
            )
        pool = []
        for s in ranked:
            pid = s["paper_id"]
            target = db.execute(
                "SELECT * FROM paper_versions WHERE id=?", (pid,)
            ).fetchone()
            members, groups = snapshot(db, actor, target, "")
            peers = min(
                groups[k]["features"]["reference_count"]["denominator"]
                for k in ("优秀", "普通")
            )
            scope = (s["college"], s["major"], s["level"])
            pool.append((s, scope, peers, json.dumps(members, sort_keys=True)))
        sufficient = Counter(scope for _, scope, count, _ in pool if count)
        scopes = Counter(scope for _, scope, _, _ in pool)
        scope = max(scopes, key=lambda k: (sufficient[k], scopes[k]))
        # Within equally viable scopes, include strong, middle and warning cases.
        representative = [ranked[0], ranked[len(ranked) // 2], ranked[-1], *ranked]
        priority = {s["id"]: i for i, s in reversed(list(enumerate(representative)))}
        pool.sort(
            key=lambda x: (x[2] > 0, x[1] == scope, -priority[x[0]["id"]]), reverse=True
        )
        name = "同专业学位论文证据完整性初筛（合成）"
        config = {
            "name": name,
            "college": scope[0],
            "major": scope[1],
            "level": scope[2],
            "conditions": [
                {"feature": "reference_count", "operator": "gte", "value": 3}
            ],
            "required_evidence": ["pages"],
            "minimum_samples": 1,
            "missing_policy": "insufficient",
            "synthetic": True,
        }
        if not db.execute(
            "SELECT 1 FROM candidate_rules WHERE config=? AND enabled=1",
            (dump(config),),
        ).fetchone():
            family = db.execute(
                "SELECT coalesce(max(family_id),0)+1 FROM candidate_rules"
            ).fetchone()[0]
            db.execute(
                """INSERT INTO candidate_rules(family_id,version,config,confirmed_by,basis,enabled,
                enabled_by,enabled_at,created_by,created_at) VALUES(?,1,?,'模拟学位评议组',?,1,?,?,?,?)""",
                (
                    family,
                    dump(config),
                    "双组各有有效对照，且至少列出三条文献时，转人工核查引用质量。",
                    actor,
                    now,
                    actor,
                    now,
                ),
            )
    # Use the application's actual writers: stale detection and rule evaluation
    # then follow the same permission and sample boundaries as the quality page.
    results = []
    for s, _, _, serialized in pool[:5]:
        pid = s["paper_id"]
        with connection(path) as db:
            existing = db.execute(
                "SELECT id FROM paper_comparisons WHERE target_id=? AND year='' AND snapshot=? ORDER BY id DESC LIMIT 1",
                (pid, serialized),
            ).fetchone()
        cid = (
            existing[0]
            if existing
            else endpoints["compare"](pid, ComparisonInput(), None)["id"]
        )
        with connection(path) as db:
            existing = db.execute(
                "SELECT id FROM candidate_results WHERE comparison_id=? ORDER BY id DESC LIMIT 1",
                (cid,),
            ).fetchone()
        result = endpoints["result_history"](existing[0], None) if existing else None
        if not result or result["stale"]:
            result = endpoints["evaluate"](CandidateInput(comparison_id=cid), None)
        results.append(result)
    with connection(path) as db:
        scopes_for_auc = {(s["college"], s["major"]) for s in students}
        scopes_for_auc.update((s["college"], "") for s in students)
        auc = {
            college + " / " + (major or "全院"): signal_discrimination(
                db, actor, college, major
            )["items"]
            for college, major in sorted(scopes_for_auc)
        }
    return {
        "papers": len(students),
        "pages": 6 * len(students),
        "verified_dimensions": 5 * len(students),
        "labels": dict(Counter(s["label"] for s in students)),
        "stages": dict(Counter(s["stage"] for s in students)),
        "external_assessments": 2 * len(students),
        "comparisons": len(results),
        "sufficient_comparisons": sum(bool(count) for _, _, count, _ in pool[:5]),
        "candidate_results": len(results),
        "recommended": sum(r["recommended"] for r in results),
        "rule_scope": scope,
        "auc": auc,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--attachments", required=True, type=Path)
    args = parser.parse_args()
    print(dump(populate(args.db.resolve(), args.attachments.resolve())))
