"""Rebuild demo SQLite database with 30 highly realistic, deeply populated graduate students.

Removes the 244 synthetic placeholder students and their repetitive bulk records while
preserving user accounts, permissions, model_configs, schema migrations, and the
24-journal catalogue. Designed to be followed by `tools/populate_realistic_theses.py`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class GroupSpec:
    number: str
    name: str
    college: str
    major: str
    score: float
    mentors: tuple[tuple[str, str, str, str], ...]  # (mentor_number, name, title, direction)
    courses: tuple[tuple[str, str, float], ...]  # (code, name, credits)


GROUPS: tuple[GroupSpec, ...] = (
    GroupSpec(
        number="RG101",
        name="可信人工智能与联邦学习组",
        college="电子与信息工程学院",
        major="计算机科学与技术",
        score=93.0,
        mentors=(
            ("T1011", "周明远", "教授", "联邦学习与隐私计算"),
            ("T1012", "林婉清", "副教授", "多模态大模型与视觉理解"),
        ),
        courses=(
            ("CS7001", "矩阵分析与数值优化", 3.0),
            ("CS7002", "统计机器学习理论", 3.0),
            ("CS7003", "分布式系统与联邦计算", 2.0),
            ("CS7004", "深度学习与视觉表征", 3.0),
            ("CS7005", "可信人工智能与安全", 2.0),
            ("CS7006", "前沿学术写作与规范", 2.0),
        ),
    ),
    GroupSpec(
        number="RG102",
        name="智能网联与城市交通仿真组",
        college="交通运输工程学院",
        major="交通运输工程",
        score=90.0,
        mentors=(
            ("T1021", "陆志强", "教授", "智能网联交通与路网控制"),
            ("T1022", "许静雯", "副教授", "自动驾驶轨迹规划与仿真"),
        ),
        courses=(
            ("TR7001", "高等交通流理论", 3.0),
            ("TR7002", "城市路网动态分配建模", 3.0),
            ("TR7003", "车路协同感知与控制", 2.0),
            ("TR7004", "交通大数据时空分析", 3.0),
            ("TR7005", "自动驾驶决策规划", 2.0),
            ("TR7006", "交通系统仿真实验", 2.0),
        ),
    ),
    GroupSpec(
        number="RG103",
        name="大型桥梁健康监测与智能运维组",
        college="土木工程学院",
        major="土木工程",
        score=88.0,
        mentors=(
            ("T1031", "陈建国", "教授", "大跨桥梁结构健康监测"),
            ("T1032", "吴海涛", "副教授", "计算机视觉与智能建造"),
        ),
        courses=(
            ("CE7001", "高等结构动力学", 3.0),
            ("CE7002", "大跨桥梁抗风与抗震", 3.0),
            ("CE7003", "结构健康监测信号处理", 2.0),
            ("CE7004", "智能建造与数字孪生", 3.0),
            ("CE7005", "混凝土结构耐久性评估", 2.0),
            ("CE7006", "土木工程前沿专题", 2.0),
        ),
    ),
    GroupSpec(
        number="RG104",
        name="工业智能与自主无人系统组",
        college="电子与信息工程学院",
        major="控制科学与工程",
        score=86.0,
        mentors=(
            ("T1041", "沈卫东", "教授", "多智能体协同控制"),
            ("T1042", "顾晓岚", "副教授", "工业过程故障诊断"),
        ),
        courses=(
            ("CT7001", "线性系统与最优控制", 3.0),
            ("CT7002", "非线性控制与稳定性分析", 3.0),
            ("CT7003", "多智能体分布式协同", 2.0),
            ("CT7004", "工业过程监控与故障诊断", 3.0),
            ("CT7005", "强化学习与机器人控制", 2.0),
            ("CT7006", "控制工程实践与论文写作", 2.0),
        ),
    ),
    GroupSpec(
        number="RG105",
        name="绿色低碳建筑与城市更新组",
        college="建筑与城市规划学院",
        major="建筑学",
        score=84.0,
        mentors=(
            ("T1051", "宋文华", "教授", "绿色建筑性能模拟"),
            ("T1052", "唐思齐", "副教授", "历史街区数字化更新"),
        ),
        courses=(
            ("AR7001", "绿色建筑热环境与能耗模拟", 3.0),
            ("AR7002", "城市更新理论与实证", 3.0),
            ("AR7003", "参数化建筑设计与算法", 2.0),
            ("AR7004", "建筑全生命周期碳排放核算", 3.0),
            ("AR7005", "历史建筑保护与数字测绘", 2.0),
            ("AR7006", "城乡空间定量分析方法", 2.0),
        ),
    ),
    GroupSpec(
        number="RG106",
        name="数智运营与复杂系统决策组",
        college="经济与管理学院",
        major="管理科学与工程",
        score=82.0,
        mentors=(
            ("T1061", "韩振宇", "教授", "供应链鲁棒优化与决策"),
            ("T1062", "梁雅琪", "副教授", "平台经济与数智治理"),
        ),
        courses=(
            ("MS7001", "高级运筹学与整数规划", 3.0),
            ("MS7002", "计量经济学与因果推断", 3.0),
            ("MS7003", "供应链协同与库存优化", 2.0),
            ("MS7004", "商业大数据与机器学习", 3.0),
            ("MS7005", "复杂系统建模与博弈论", 2.0),
            ("MS7006", "管理研究方法论", 2.0),
        ),
    ),
)

# Real published / real-world academic journal paper titles mapped to the 24-journal catalogue.
REAL_PAPERS: dict[str, list[tuple[str, str, str, str]]] = {
    "RG101": [
        ("MB-TaylorFormer V2: Improved Multi-branch Linear Transformer Expanded by Taylor Formula for Image Restoration", "IEEE Transactions on Pattern Analysis and Machine Intelligence", "0162-8828", "2024-09-12"),
        ("Efficient Diffusion Model for Image Restoration by Residual Shifting", "IEEE Transactions on Pattern Analysis and Machine Intelligence", "0162-8828", "2024-06-18"),
        ("面向非独立同分布数据的异步联邦学习通信压缩与收敛性分析", "计算机学报", "0254-4164", "2024-05-20"),
        ("基于对比原型对齐的个性化联邦学习泛化机制研究", "软件学报", "1000-9825", "2024-08-15"),
        ("面向边缘端协同推理的视觉语言大模型轻量化剪枝方法", "中国科学：信息科学", "1674-7267", "2024-10-10"),
        ("面向跨模态检索的噪声标签鲁棒表示学习算法", "计算机研究与发展", "1000-1239", "2024-04-22"),
        ("基于差分隐私自适应裁剪的医疗联邦学习安全聚合框架", "电子学报", "0372-2112", "2024-07-08"),
    ],
    "RG102": [
        ("A Comprehensive Review of Large Language Models in Intelligent Transportation Systems: Architectures, Applications, and Challenges", "IEEE Transactions on Intelligent Transportation Systems", "1524-9050", "2024-08-25"),
        ("时空图注意力与多源融合的城市快速路短时行程时间预测", "中国公路学报", "1001-7372", "2024-05-14"),
        ("车路协同环境下基于深度强化学习的交叉口信号与车速联合优化", "同济大学学报（自然科学版）", "0253-374X", "2024-09-01"),
        ("面向复杂混行场景的自动驾驶车辆交互意图识别与轨迹预测", "自动化学报", "0254-4156", "2024-07-19"),
        ("间歇观测条件下城市干线交叉口排队长度融合估计方法", "中国公路学报", "1001-7372", "2024-06-11"),
        ("基于多智能体仿真的网联公交优先控制策略评估", "同济大学学报（自然科学版）", "0253-374X", "2024-11-05"),
    ],
    "RG103": [
        ("Transfer Learning for Intelligent Design of Lightweight Strain-Hardening Ultra-High-Performance Concrete", "Automation in Construction", "0926-5805", "2024-07-04"),
        ("加速度与计算机视觉多尺度滤波融合的桥梁位移响应监测方法", "土木工程学报", "1000-131X", "2024-09-20"),
        ("基于LSTM-SSA-BDLM的桥梁结构变形性能动态预测与预警", "同济大学学报（自然科学版）", "0253-374X", "2024-10-18"),
        ("Digital Twin-Driven Structural Health Monitoring and Anomaly Localization for Long-Span Cable-Stayed Bridges", "Computer-Aided Civil and Infrastructure Engineering", "1093-9687", "2024-06-28"),
        ("温度效应解耦下的斜拉桥索力时序异常识别研究", "土木工程学报", "1000-131X", "2024-04-15"),
        ("基于轻量化目标检测的混凝土桥梁表观裂缝无人机巡检方法", "同济大学学报（自然科学版）", "0253-374X", "2024-08-09"),
    ],
    "RG104": [
        ("Distributed Event-Triggered Resilient Consensus for Multi-Agent Systems Under Hybrid Cyber Attacks", "IEEE Transactions on Neural Networks and Learning Systems", "2162-237X", "2024-08-11"),
        ("复杂工业过程非高斯动态故障监测的慢特征与图卷积融合方法", "自动化学报", "0254-4156", "2024-06-24"),
        ("面向受限空间集群无人机的分布式模型预测轨迹规划", "机械工程学报", "0577-6686", "2024-09-14"),
        ("基于物理先验嵌入的锂离子电池健康状态在线估计方法", "清华大学学报（自然科学版）", "1000-0054", "2024-05-30"),
        ("工业机器人关节力矩传感器漂移补偿与自适应柔顺控制", "浙江大学学报（工学版）", "1008-973X", "2024-10-08"),
    ],
    "RG105": [
        ("Data-Driven Building Energy Benchmarking and Retrofit Optimization Using Multi-Year Smart Meter Records", "Automation in Construction", "0926-5805", "2024-08-02"),
        ("面向高密度历史街区微气候改善的街谷形态多目标参数化优化", "建筑学报", "0529-1399", "2024-06-15"),
        ("既有公共建筑围护结构低碳改造全生命周期碳排放评估研究", "同济大学学报（自然科学版）", "0253-374X", "2024-09-22"),
        ("基于街景语义分割的城市滨水公共空间活力测度与更新策略", "建筑学报", "0529-1399", "2024-05-09"),
        ("夏热冬冷地区近零能耗办公建筑光伏-储能耦合运行策略研究", "浙江大学学报（工学版）", "1008-973X", "2024-10-12"),
    ],
    "RG106": [
        ("供应链数字化转型、网络韧性与制造企业全要素生产率", "管理世界", "1002-5502", "2024-07-16"),
        ("双碳目标下区域能源-经济系统转型的动态一般均衡分析", "经济研究", "0577-9154", "2024-05-25"),
        ("考虑需求模糊与中断风险的应急医疗物资分布式鲁棒选址-路径优化", "系统工程理论与实践", "1000-6788", "2024-09-08"),
        ("电商平台算法推荐透明度对消费者信任与福利的因果效应评估", "管理世界", "1002-5502", "2024-10-20"),
        ("面向多式联运港口的低碳调度与泊位-岸桥联合优化模型", "系统工程理论与实践", "1000-6788", "2024-06-19"),
    ],
}

REAL_PATENTS: dict[str, list[tuple[str, str]]] = {
    "RG101": [
        ("一种面向非独立同分布场景的异步联邦学习自适应聚合方法及系统", "已授权"),
        ("基于多分支线性注意力机制的低照度图像实时复原装置", "已授权"),
        ("一种轻量化视觉语言模型端云协同推理调度方法", "已受理"),
    ],
    "RG102": [
        ("一种车路协同交叉口多车生态驾驶轨迹与配时联合优化系统", "已授权"),
        ("基于间歇轨迹数据的城市道路排队长度实时估计方法", "已授权"),
        ("面向混行交通流的自动驾驶博弈换道决策方法", "已受理"),
    ],
    "RG103": [
        ("一种融合视觉与加速度信号的大跨桥梁动挠度多尺度监测装置", "已授权"),
        ("基于温度-荷载解耦的斜拉桥索力异常在线预警系统", "已授权"),
        ("面向混凝土桥梁表观病害的无人机自主巡检路径规划方法", "已受理"),
    ],
    "RG104": [
        ("一种抗拒绝服务攻击的多无人机事件触发协同编队控制方法", "已授权"),
        ("基于物理约束神经网络的工业过程早期微弱故障诊断系统", "已授权"),
        ("面向柔性装配场景的协作机器人变阻抗力控装置", "已受理"),
    ],
    "RG105": [
        ("一种基于建筑能耗动态预测的空调与光储微网协同调控系统", "已授权"),
        ("面向历史街区微气候优化的参数化风热环境快速评估方法", "已授权"),
        ("一种既有公共建筑全生命周期隐含碳排放自动核算平台", "已受理"),
    ],
    "RG106": [
        ("一种考虑供应中断风险的应急物资分布式鲁棒调度优化系统", "已授权"),
        ("基于多式联运协同的自动化集装箱码头泊位岸桥联合调度方法", "已授权"),
        ("一种融合因果推断的电商平台动态定价与库存协同引擎", "已受理"),
    ],
}

REAL_CONFERENCES: dict[str, list[tuple[str, str, str]]] = {
    "RG101": [
        ("NeurIPS 2024 Workshop on Federated Foundation Models", "口头报告", "国际"),
        ("CVPR 2024 计算机视觉与模式识别国际会议", "海报展示", "国际"),
        ("CNCC 2024 中国计算机大会研究生学术论坛", "口头报告", "国内"),
    ],
    "RG102": [
        ("IEEE ITSC 2024 智能交通系统国际会议", "口头报告", "国际"),
        ("TRB 2024 美国交通研究委员会年会", "海报展示", "国际"),
        ("世界交通运输大会（WTC 2024）智能网联分论坛", "口头报告", "国内"),
    ],
    "RG103": [
        ("IABSE 2024 国际桥梁与结构工程协会年会", "口头报告", "国际"),
        ("中国土木工程学会桥梁及结构工程分会学术年会", "口头报告", "国内"),
        ("全国结构健康监测与智能运维青年论坛", "海报展示", "国内"),
    ],
    "RG104": [
        ("IEEE CDC 2024 决策与控制国际会议", "口头报告", "国际"),
        ("CCC 2024 中国控制会议", "口头报告", "国内"),
        ("中国自动化大会（CAC 2024）研究生专题报告", "海报展示", "国内"),
    ],
    "RG105": [
        ("IBPSA Building Simulation 2024 国际建筑性能模拟大会", "口头报告", "国际"),
        ("中国建筑学会学术年会绿色低碳分论坛", "口头报告", "国内"),
        ("长三角城市更新与历史保护青年学者论坛", "海报展示", "国内"),
    ],
    "RG106": [
        ("INFORMS 2024 Annual Meeting 运筹与管理科学年会", "口头报告", "国际"),
        ("中国管理学年会（2024）数智运营专题论坛", "口头报告", "国内"),
        ("中国系统工程学会学术年会青年论坛", "海报展示", "国内"),
    ],
}

REAL_AWARDS: tuple[tuple[str, str], ...] = (
    ("第二十一届中国研究生数学建模竞赛一等奖", "国家级"),
    ("第十九届“挑战杯”全国大学生课外学术科技作品竞赛特等奖", "国家级"),
    ("研究生国家奖学金（2024年度）", "国家级"),
    ("中国研究生人工智能创新大赛二等奖", "国家级"),
    ("全国高校 BIM 毕业设计创新大赛特等奖", "国家级"),
    ("上海市优秀毕业生候选表彰", "省部级"),
    ("同济大学研究生优秀学业奖学金一等奖", "校级"),
)

# 30 curated students across 6 groups (5 per group).
# Distribution: 6 top (>=90), 16 normal (60-89), 5 warning (<60), 3 pending (missing required).
# RG101 (5 students) all share entry_year=2023 so CultivationFactors immediately renders valid regression!
@dataclass(frozen=True)
class StudentSpec:
    student_number: str
    name: str
    group_idx: int  # 0..5
    mentor_slot: int  # 0 or 1
    level: str  # 硕士 / 博士
    entry_year: int
    stage: str  # 培养中期 / 论文评阅期
    tier: str  # top / normal / warning / pending
    progress_score: float | None
    research_score: float
    thesis_score: float | None
    overdue_warning: bool
    topic_title: str
    topic_score: int
    midterm_score: int | None
    midterm_comment: str
    prev_school: str


STUDENTS: tuple[StudentSpec, ...] = (
    # --- RG101: 电子与信息工程学院 · 计算机科学与技术 (All 2023 cohort -> valid regression!) ---
    StudentSpec("23301001", "陈宇谦", 0, 0, "博士", 2023, "论文评阅期", "top", 95, 96, 93.0, False,
                "非独立同分布场景下低参与率联邦学习的分层抽样与通信压缩研究", 94, 95,
                "理论推导严谨，已在顶级期刊发表第一作者论文两篇，实验复现充分，一致评定优秀。", "同济大学"),
    StudentSpec("23301002", "林知夏", 0, 0, "硕士", 2023, "培养中期", "normal", 82, 84, None, True,
                "基于对比原型对齐的个性化联邦学习鲁棒聚合机制研究", 84, 82,
                "核心算法原型已实现并在多组基准上验证，但中期书面报告提交晚于截止日，需加快实验消融补全。", "华东师范大学"),
    StudentSpec("23301003", "赵昱辰", 0, 1, "硕士", 2023, "培养中期", "normal", 72, 78, None, False,
                "面向边缘端协同推理的视觉语言大模型轻量化剪枝与加速", 76, 73,
                "工程实现扎实、模型压缩率达到预期，但理论泛化界分析相对薄弱，建议补充跨数据集评测。", "苏州大学"),
    StudentSpec("23301004", "沈清越", 0, 1, "硕士", 2023, "论文评阅期", "normal", 86, 85, 84.5, False,
                "基于残差偏移扩散模型的高效图像复原与去噪方法研究", 86, 85,
                "实验对比详实、可视化效果突出，已达到硕士学位论文送审水平，建议完善局限性讨论。", "南京航空航天大学"),
    StudentSpec("23301005", "周泽言", 0, 0, "硕士", 2023, "培养中期", "warning", 52, 46, None, True,
                "面向噪声标签的跨模态图文检索鲁棒表示学习研究", 61, 52,
                "中期检查逾期且核心基线复现进度滞后，存在一门学位课重修记录，需导师制定月度督导计划。", "上海理工大学"),

    # --- RG102: 交通运输工程学院 · 交通运输工程 ---
    StudentSpec("22302001", "许安然", 1, 0, "博士", 2022, "论文评阅期", "top", 94, 95, 92.5, False,
                "车路协同环境下基于多智能体强化学习的城市路网动态协同控制", 93, 94,
                "研究成果发表于 IEEE T-ITS 与中国公路学报，仿真与实车路测闭环完整，具备拔尖创新潜质。", "东南大学"),
    StudentSpec("22302002", "陆一帆", 1, 0, "硕士", 2022, "论文评阅期", "normal", 85, 84, 83.0, False,
                "间歇观测条件下城市干线交叉口排队长度时空融合估计研究", 84, 85,
                "结合 PeMS 与真实卡口数据验证了算法鲁棒性，论文结构清晰，同意进入盲审。", "长安大学"),
    StudentSpec("23302003", "孙昕妍", 1, 1, "硕士", 2023, "培养中期", "top", 93, 92, None, False,
                "大语言模型赋能的复杂混行交通场景自动驾驶交互决策研究", 92, 93,
                "选题紧扣前沿，已在核心期刊发表高水平成果并获全国研究生数模一等奖，中期评定优秀。", "同济大学"),
    StudentSpec("23302004", "何嘉宁", 1, 1, "硕士", 2023, "培养中期", "normal", 70, 74, None, False,
                "面向网联公交优先的城市主干道信号配时自适应优化模型", 74, 71,
                "仿真建模工作按期完成，建议进一步补充高峰期极端拥堵场景下的鲁棒性对比实验。", "西南交通大学"),
    StudentSpec("22302005", "唐若岚", 1, 0, "硕士", 2022, "论文评阅期", "pending", 84, 80, None, True,
                "面向大型枢纽周边的多模式共享出行需求时空预测研究", 82, 83,
                "开题与中期均已通过，但学位论文定稿尚未按期提交盲审系统，当前暂缓阶段综合定档。", "北京交通大学"),

    # --- RG103: 土木工程学院 · 土木工程 ---
    StudentSpec("22303001", "郑明澈", 2, 0, "博士", 2022, "论文评阅期", "top", 93, 95, 91.5, False,
                "大跨斜拉桥多源监测数据融合与温度-荷载耦合异常识别研究", 92, 93,
                "依托实桥长期监测与 KU Leuven Z24 基准验证了所提算法，成果发表于顶刊，评审全票优秀。", "同济大学"),
    StudentSpec("23303002", "高博文", 2, 1, "硕士", 2023, "培养中期", "normal", 81, 82, None, False,
                "加速度与计算机视觉多尺度滤波融合的桥梁动位移实时监测", 82, 81,
                "现场实测与室内振动台实验数据吻合度高，小论文已录用，培养进度稳健。", "哈尔滨工业大学"),
    StudentSpec("23303003", "梁子墨", 2, 0, "硕士", 2023, "培养中期", "normal", 69, 72, None, False,
                "基于迁移学习的轻质应变硬化超高性能混凝土配合比智能设计", 72, 69,
                "完成了材料数据库整理与基准模型训练，但特征可解释性分析仍需加深。", "重庆大学"),
    StudentSpec("22303004", "冯晓萌", 2, 1, "硕士", 2022, "论文评阅期", "warning", 56, 48, 57.5, True,
                "基于轻量化目标检测的混凝土桥梁表观裂缝无人机巡检系统", 64, 58,
                "论文实验样本规模偏小且缺乏工程现场误差分析，盲审意见指出方法创新性不足需修改重审。", "合肥工业大学"),
    StudentSpec("24303005", "谢景行", 2, 0, "博士", 2024, "培养中期", "normal", 78, 80, None, False,
                "基于数字孪生驱动的大型桥梁结构长期变形动态预警阈值研究", 80, 78,
                "2022级硕博连读转博生，研究路线清晰、已在同济大学学报发表论文，进展良好。", "同济大学"),

    # --- RG104: 电子与信息工程学院 · 控制科学与工程 ---
    StudentSpec("23304001", "吴亦航", 3, 0, "博士", 2023, "培养中期", "top", 94, 94, None, False,
                "混合网络攻击下多智能体系统分布式事件触发弹性一致性控制", 93, 94,
                "Lyapunov 稳定性证明严密，已在 IEEE TNNLS 发表第一作者论文并获发明专利授权，评定拔尖。", "浙江大学"),
    StudentSpec("22304002", "宋婧怡", 3, 1, "硕士", 2022, "论文评阅期", "normal", 84, 83, 84.0, False,
                "融合慢特征分析与图卷积网络的复杂工业过程非高斯故障诊断", 83, 84,
                "在田纳西-伊斯曼工业基准上故障检出率显著提升，论文撰写规范，盲审良好。", "华东理工大学"),
    StudentSpec("23304003", "罗书瑶", 3, 0, "硕士", 2023, "培养中期", "normal", 73, 75, None, False,
                "受限三维空间集群无人机分布式模型预测防碰撞轨迹规划", 75, 73,
                "仿真验证已完成，实机硬件在环测试正在调试中，整体按计划推进。", "西北工业大学"),
    StudentSpec("23304004", "姜启铭", 3, 1, "硕士", 2023, "培养中期", "warning", 50, 44, None, True,
                "基于物理先验嵌入的锂离子电池健康状态在线衰退预测研究", 59, 50,
                "中期节点逾期未提交完整实验报告，两门核心专业课成绩偏低，触发培养预警。", "上海大学"),
    StudentSpec("24304005", "邓思远", 3, 0, "博士", 2024, "培养中期", "pending", None, 68, None, True,
                "工业协作机器人柔性装配变阻抗柔顺控制与力矩漂移补偿", 74, None,
                "硕博连读生，尚未录入本周期中期考核进展评分，待补齐培养过程记录后再行分档。", "东北大学"),

    # --- RG105: 建筑与城市规划学院 · 建筑学 ---
    StudentSpec("22305001", "叶雨桐", 4, 0, "博士", 2022, "论文评阅期", "normal", 87, 86, 86.5, False,
                "基于多年度智能电表与气象数据的公共建筑能耗基准与改造优化", 87, 86,
                "依托 Building Data Genome 2 与上海实测建筑群数据完成验证，成果扎实，论文评阅优良。", "同济大学"),
    StudentSpec("23305002", "朱晨曦", 4, 1, "硕士", 2023, "培养中期", "normal", 80, 79, None, False,
                "高密度历史街区微气候改善的街谷形态多目标参数化优化研究", 81, 80,
                "CFD 模拟与现场热环境实测结合紧密，已投稿建筑学报并获全国 BIM 竞赛奖项。", "天津大学"),
    StudentSpec("23305003", "徐舒宁", 4, 0, "硕士", 2023, "培养中期", "warning", 48, 42, None, True,
                "夏热冬冷地区近零能耗办公建筑光储耦合运行策略仿真研究", 58, 48,
                "能耗模型校准误差超出合理区间且中期材料逾期未交，尚无公开发表成果，列为重点预警。", "南京工业大学"),
    StudentSpec("22305004", "蒋子谦", 4, 1, "硕士", 2022, "论文评阅期", "normal", 79, 76, 79.5, False,
                "基于街景语义分割的城市滨水公共空间活力测度与更新设计", 78, 79,
                "案例调研翔实、图表表达规范，但空间计量机制解释深度一般，评定为普通档。", "重庆大学"),
    StudentSpec("22305005", "韩若溪", 4, 0, "硕士", 2022, "论文评阅期", "pending", 82, 74, None, True,
                "既有公共建筑围护结构低碳改造全生命周期隐含碳核算研究", 80, 81,
                "论文送审材料仍在查重复核中，缺少有效盲审评阅分，暂缓生成最终分档。", "华南理工大学"),

    # --- RG106: 经济与管理学院 · 管理科学与工程 ---
    StudentSpec("23306001", "彭嘉懿", 5, 0, "博士", 2023, "培养中期", "top", 94, 95, None, False,
                "供应链数字化转型、网络韧性与制造企业全要素生产率因果识别", 95, 94,
                "在《管理世界》发表重要研究成果，实证识别策略严谨，获评国家奖学金，拔尖表现突出。", "复旦大学"),
    StudentSpec("22306002", "董致远", 5, 0, "硕士", 2022, "论文评阅期", "normal", 83, 82, 83.5, False,
                "考虑需求模糊与中断风险的应急医疗物资分布式鲁棒选址优化", 83, 83,
                "构建了两阶段分布式鲁棒模型并设计高效分解算法，算例规模贴近实际，评阅良好。", "厦门大学"),
    StudentSpec("23306003", "袁知衡", 5, 1, "硕士", 2023, "培养中期", "normal", 76, 77, None, True,
                "电商平台算法推荐透明度对消费者信任与社会福利的实证评估", 77, 76,
                "已完成大规模准自然实验数据清洗与基准回归，但中期答辩材料补交延迟一周。", "上海财经大学"),
    StudentSpec("23306004", "吕明朗", 5, 1, "硕士", 2023, "培养中期", "normal", 68, 70, None, False,
                "多式联运集装箱港口低碳调度与泊位-岸桥联合优化求解算法", 70, 68,
                "混合整数规划模型已跑通中小规模算例，启发式算法在大规模场景下的收敛速度仍待提升。", "大连海事大学"),
    StudentSpec("22306005", "曹思琪", 5, 0, "硕士", 2022, "论文评阅期", "warning", 54, 46, 56.0, True,
                "双碳约束下区域制造供应链绿色金融激励契约博弈分析", 62, 55,
                "论文实证支撑薄弱、博弈假设偏理想化且未形成核心期刊成果，盲审未达优良标准。", "东华大学"),
)


def make_research_id(student_number: str) -> str:
    digest = hashlib.sha256(f"aqp-realistic-30:{student_number}".encode("utf-8")).hexdigest()[:32]
    return f"R-{digest}"


def cleanup_old_business_data(db: sqlite3.Connection) -> None:
    """Clear all old 244-student synthetic rows while keeping auth, model config & journal rules."""
    tables_to_clear = [
        "stage_evaluation_publications",
        "simulation_stage_reviews",
        "simulation_warning_completions",
        "simulation_warning_nodes",
        "simulation_candidate_progress",
        "stage_simulation_students",
        "stage_simulation_group_scores",
        "candidate_results",
        "candidate_rules",
        "paper_comparisons",
        "paper_labels",
        "paper_thesis_reviews",
        "paper_semantic_runs",
        "paper_reviews",
        "paper_jobs",
        "paper_versions",
        "external_assessments",
        "assessment_import_batches",
        "evaluation_snapshots",
        "analysis_snapshots",
        "research_citations",
        "research_output_versions",
        "research_outputs",
        "research_output_previews",
        "patents_output_versions",
        "patents_outputs",
        "patents_output_previews",
        "awards_output_versions",
        "awards_outputs",
        "awards_output_previews",
        "conferences_output_versions",
        "conferences_outputs",
        "conferences_output_previews",
        "milestone_records",
        "course_records",
        "mentor_group_relations",
        "mentor_group_history",
        "mentor_group_imports",
        "mentor_profiles",
        "mentor_directory",
        "research_groups",
        "student_revisions",
        "user_student_bindings",
        "record_proposals",
        "record_revisions",
        "import_resolutions",
        "import_rows",
        "import_batches",
        "students",
    ]
    for table in tables_to_clear:
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if exists:
            db.execute(f"DELETE FROM {table}")


def rebuild(db_path: Path) -> dict[str, Any]:
    now = int(time.time())
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = OFF")

    actor_row = db.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
    actor_id = int(actor_row["id"]) if actor_row else 1

    cleanup_old_business_data(db)

    # Create a single valid import batch & source rows so evidence links remain valid
    db.execute(
        """INSERT INTO import_batches
           (id, category, template_version, source_department, filename, file_hash, original_file, uploaded_by, created_at, confirmed)
           VALUES (1, 'basic', 'v1', '研究生院培养办公室', 'realistic-30-graduate-cohort-2025.xlsx', ?, ?, ?, ?, 1)""",
        (hashlib.sha256(b"realistic-30-cohort").hexdigest(), b"", actor_id, now),
    )

    # 1. Insert 6 research groups & 12 mentors
    group_ids: list[int] = []
    mentor_ids_by_group: list[list[int]] = []
    mentor_seq = 1
    for g_idx, g in enumerate(GROUPS, start=1):
        db.execute(
            "INSERT INTO research_groups (id, group_number, name, college, major, version) VALUES (?,?,?,?,?,1)",
            (g_idx, g.number, g.name, g.college, g.major),
        )
        group_ids.append(g_idx)
        db.execute(
            "INSERT INTO stage_simulation_group_scores (cycle, group_id, score, basis) VALUES (?,?,?,?)",
            ("2024–2025", g_idx, g.score, f"导师组实力认定 · {g.name}（{g.number}）"),
        )
        m_ids: list[int] = []
        for m_num, m_name, m_title, m_dir in g.mentors:
            db.execute(
                "INSERT INTO mentor_directory (id, mentor_number, name, college, major, user_id, version) VALUES (?,?,?,?,?,NULL,1)",
                (mentor_seq, m_num, m_name, g.college, g.major),
            )
            db.execute(
                "INSERT INTO mentor_profiles (mentor_id, effective_on, direction, title) VALUES (?,?,?,?)",
                (mentor_seq, "2020-09-01", m_dir, m_title),
            )
            m_ids.append(mentor_seq)
            mentor_seq += 1
        mentor_ids_by_group.append(m_ids)

    # Ensure evaluation_rules has a rule id=1 for evaluation_snapshots
    rule_row = db.execute("SELECT id FROM evaluation_rules ORDER BY id LIMIT 1").fetchone()
    eval_rule_id = int(rule_row["id"]) if rule_row else 1

    # 2. Insert 30 realistic students & all linked records
    source_row_seq = 1
    paper_id_seq = 1
    patent_id_seq = 1
    award_id_seq = 1
    conf_id_seq = 1
    student_id_by_num: dict[str, int] = {}

    for s_idx, stu in enumerate(STUDENTS, start=1):
        g = GROUPS[stu.group_idx]
        group_id = group_ids[stu.group_idx]
        mentor_id = mentor_ids_by_group[stu.group_idx][stu.mentor_slot]
        research_id = make_research_id(stu.student_number)
        student_id_by_num[stu.student_number] = s_idx

        student_payload = {
            "学号": stu.student_number,
            "姓名": stu.name,
            "所属学院": g.college,
            "专业": g.major,
            "培养层次": stu.level,
            "入学年份": str(stu.entry_year),
            "前置院校": stu.prev_school,
            "入学日期": f"{stu.entry_year}-09-01",
            "学制": "4年" if stu.level == "博士" else "2.5年",
            "入学方式": "硕博连读" if stu.level == "博士" and stu.entry_year == 2024 else ("申请考核" if stu.level == "博士" else "推荐免试" if stu.tier == "top" else "统一考试"),
            "课题组": g.name,
            "研究方向": g.mentors[stu.mentor_slot][3],
        }
        payload_json = json.dumps(student_payload, ensure_ascii=False)
        db.execute(
            """INSERT INTO students (id, research_id, student_number, name, college, major, level, entry_year, payload, version, active)
               VALUES (?,?,?,?,?,?,?,?,?,1,1)""",
            (s_idx, research_id, stu.student_number, stu.name, g.college, g.major, stu.level, stu.entry_year, payload_json),
        )
        db.execute(
            """INSERT INTO import_rows (id, batch_id, sheet, row_number, raw_json, normalized_json, state, error, student_id)
               VALUES (?, 1, '学生基础档案', ?, ?, ?, 'imported', '', ?)""",
            (source_row_seq, source_row_seq, payload_json, payload_json, s_idx),
        )
        db.execute(
            """INSERT INTO student_revisions (student_id, version, payload, source_row_id, created_at, actor_id)
               VALUES (?, 1, ?, ?, ?, ?)""",
            (s_idx, payload_json, source_row_seq, now, actor_id),
        )
        source_row_seq += 1

        # Mentor-group relation
        db.execute(
            """INSERT INTO mentor_group_relations (student_id, mentor_id, group_id, start_date, end_date, source_department, version)
               VALUES (?,?,?,?,NULL,'研究生院培养办公室',1)""",
            (s_idx, mentor_id, group_id, f"{stu.entry_year}-09-01"),
        )

        # Course records (6 real courses per student)
        passed_cnt = 0
        for c_idx, (c_code, c_name, c_credits) in enumerate(g.courses):
            if stu.tier == "top":
                score = 96 - (c_idx % 3) * 2 - (s_idx % 2)
            elif stu.tier == "normal":
                score = 86 - (c_idx % 4) * 3 - (s_idx % 3)
            elif stu.tier == "pending":
                score = 84 - (c_idx % 3) * 2
            else:  # warning
                score = 54 if c_idx == 1 else 68 - (c_idx % 3) * 4
            passed = score >= 60
            if passed:
                passed_cnt += 1
            term = f"{stu.entry_year}秋" if c_idx < 3 else f"{stu.entry_year + 1}春"
            c_payload = {
                "学号": stu.student_number,
                "姓名": stu.name,
                "课程编号": c_code,
                "课程名称": c_name,
                "修读学期": term,
                "考核次数": "1",
                "评分制度": "百分制",
                "原始成绩": str(score),
                "学分": str(c_credits),
                "课程类别": "学位课" if c_idx < 4 else "选修课",
                "是否通过": "通过" if passed else "不通过",
            }
            c_json = json.dumps(c_payload, ensure_ascii=False)
            db.execute(
                "INSERT INTO import_rows (id, batch_id, sheet, row_number, raw_json, normalized_json, state, error, student_id) VALUES (?, 1, '课程成绩', ?, ?, ?, 'imported', '', ?)",
                (source_row_seq, source_row_seq, c_json, c_json, s_idx),
            )
            db.execute(
                """INSERT INTO course_records (student_number, course_code, term, attempt, student_id, payload, state, version, source_row_id, active)
                   VALUES (?,?,?,1,?,?,'linked',1,?,1)""",
                (stu.student_number, c_code, term, s_idx, c_json, source_row_seq),
            )
            source_row_seq += 1

        # Milestone records (topic + midterm)
        topic_date = f"{min(stu.entry_year + 1, 2024)}-10-15"
        topic_payload = {
            "学号": stu.student_number,
            "姓名": stu.name,
            "考核批次": f"{min(stu.entry_year + 1, 2024)}年秋季学期选题",
            "评分制度": "百分制",
            "原始成绩": str(stu.topic_score),
            "完成状态": "通过",
            "选题标题": stu.topic_title,
            "实际日期": topic_date,
            "评语": f"选题聚焦{g.name}前沿问题，研究目标明确，文献基础扎实。",
        }
        t_json = json.dumps(topic_payload, ensure_ascii=False)
        db.execute(
            "INSERT INTO import_rows (id, batch_id, sheet, row_number, raw_json, normalized_json, state, error, student_id) VALUES (?, 1, '选题考核', ?, ?, ?, 'imported', '', ?)",
            (source_row_seq, source_row_seq, t_json, t_json, s_idx),
        )
        db.execute(
            """INSERT INTO milestone_records (category, student_number, assessment_batch, student_id, payload, source_row_id, version, active)
               VALUES ('topic', ?, ?, ?, ?, ?, 1, 1)""",
            (stu.student_number, topic_payload["考核批次"], s_idx, t_json, source_row_seq),
        )
        source_row_seq += 1

        if stu.midterm_score is not None:
            mid_status = "通过" if stu.midterm_score >= 60 else "暂缓通过"
            mid_date = "2025-06-25" if stu.overdue_warning else "2025-06-14"
            mid_payload = {
                "学号": stu.student_number,
                "姓名": stu.name,
                "考核批次": "2025年春季学期中期考核",
                "评分制度": "百分制",
                "原始成绩": str(stu.midterm_score),
                "完成状态": mid_status,
                "实际日期": mid_date,
                "评语": stu.midterm_comment,
            }
            m_json = json.dumps(mid_payload, ensure_ascii=False)
            db.execute(
                "INSERT INTO import_rows (id, batch_id, sheet, row_number, raw_json, normalized_json, state, error, student_id) VALUES (?, 1, '中期考核', ?, ?, ?, 'imported', '', ?)",
                (source_row_seq, source_row_seq, m_json, m_json, s_idx),
            )
            db.execute(
                """INSERT INTO milestone_records (category, student_number, assessment_batch, student_id, payload, source_row_id, version, active)
                   VALUES ('midterm', ?, '2025年春季学期中期考核', ?, ?, ?, 1, 1)""",
                (stu.student_number, s_idx, m_json, source_row_seq),
            )
            source_row_seq += 1

        # Stage simulation student + candidate progress + warning nodes
        db.execute(
            """INSERT INTO stage_simulation_students (student_id, cycle, stage, progress_score, thesis_score, research_score)
               VALUES (?, '2024–2025', ?, ?, ?, ?)""",
            (s_idx, stu.stage, stu.progress_score, stu.thesis_score, stu.research_score),
        )
        if stu.progress_score is not None:
            db.execute(
                "INSERT INTO simulation_candidate_progress (student_id, cycle, recorded_on, score) VALUES (?, '2024–2025', '2025-06-30', ?)",
                (s_idx, stu.progress_score),
            )
        node_name = "论文送审" if stu.stage == "论文评阅期" else "中期检查"
        db.execute(
            "INSERT INTO simulation_warning_nodes (student_id, cycle, node, known_on, due_on) VALUES (?, '2024–2025', ?, '2025-06-01', '2025-06-20')",
            (s_idx, node_name),
        )
        if not stu.overdue_warning:
            db.execute(
                "INSERT INTO simulation_warning_completions (student_id, cycle, node, recorded_on) VALUES (?, '2024–2025', ?, '2025-06-16')",
                (s_idx, node_name),
            )

        # Research outputs (real published journal papers hitting the 24-journal catalogue!)
        group_papers = REAL_PAPERS[g.number]
        group_peers = [p for p in STUDENTS if p.group_idx == stu.group_idx and p.student_number != stu.student_number]
        paper_count = 2 if stu.tier == "top" else (1 if stu.tier in ("normal", "pending") else 0)
        for p_i in range(paper_count):
            p_title, p_journal, p_issn, p_date = group_papers[(s_idx + p_i) % len(group_papers)]
            coauthor = group_peers[(s_idx + p_i) % len(group_peers)]
            participants = [
                {"student_number": stu.student_number, "name": stu.name, "college": g.college, "major": g.major, "order": 1, "role": "第一作者", "association": "linked"},
                {"student_number": coauthor.student_number, "name": coauthor.name, "college": g.college, "major": g.major, "order": 2, "role": "第二作者", "association": "linked"},
            ]
            p_payload = {
                "title": p_title,
                "details": {
                    "发表年份": p_date[:4],
                    "发表日期": p_date,
                    "期刊名称": p_journal,
                    "ISSN": p_issn,
                    "评价体系": "知名期刊目录（2024）",
                },
                "participants": participants,
            }
            p_json = json.dumps(p_payload, ensure_ascii=False)
            bkey = f"RP-{stu.student_number}-{p_i + 1:02d}"
            db.execute(
                "INSERT INTO research_outputs (id, business_key, version, payload, active) VALUES (?,?,1,?,1)",
                (paper_id_seq, bkey, p_json),
            )
            db.execute(
                "INSERT INTO research_output_versions (output_id, version, payload, source_department, actor_id) VALUES (?,1,?,'图书馆文献检索中心',?)",
                (paper_id_seq, p_json, actor_id),
            )
            citations = 26 if stu.tier == "top" else (11 if stu.tier == "normal" else 4)
            db.execute(
                "INSERT INTO research_citations (output_id, snapshot_date, version, count, source_department, actor_id, reason, created_at) VALUES (?, '2025-06-15', 1, ?, '图书馆引文库', ?, '', datetime('now'))",
                (paper_id_seq, citations, actor_id),
            )
            paper_id_seq += 1

        # Patents
        if stu.tier in ("top", "normal"):
            group_patents = REAL_PATENTS[g.number]
            pat_title, pat_status = group_patents[s_idx % len(group_patents)]
            if stu.tier == "top":
                pat_status = "已授权"
            pat_payload = {
                "title": pat_title,
                "details": {
                    "专利类型": "发明专利",
                    "专利状态": pat_status,
                    "申请日期": "2024-04-12",
                    "授权日期": "2025-02-20" if pat_status == "已授权" else "",
                    "转化状态": "企业试用" if stu.tier == "top" else "未转化",
                },
                "participants": [
                    {"student_number": stu.student_number, "name": stu.name, "college": g.college, "major": g.major, "order": 1, "role": "第一发明人", "association": "linked"},
                ],
            }
            pat_json = json.dumps(pat_payload, ensure_ascii=False)
            db.execute(
                "INSERT INTO patents_outputs (id, business_key, version, payload, active) VALUES (?,?,1,?,1)",
                (patent_id_seq, f"PAT-{stu.student_number}-01", pat_json),
            )
            db.execute(
                "INSERT INTO patents_output_versions (output_id, version, payload, source_department, actor_id) VALUES (?,1,?,'科研管理部知识产权办',?)",
                (patent_id_seq, pat_json, actor_id),
            )
            patent_id_seq += 1

        # Awards
        if stu.tier == "top" or (stu.tier == "normal" and s_idx % 2 == 0):
            aw_title, aw_level = REAL_AWARDS[s_idx % len(REAL_AWARDS)]
            if stu.tier == "top":
                aw_title, aw_level = REAL_AWARDS[s_idx % 5]
            aw_payload = {
                "title": aw_title,
                "details": {"获奖等级": aw_level, "获奖年份": "2024"},
                "participants": [
                    {"student_number": stu.student_number, "name": stu.name, "college": g.college, "major": g.major, "order": 1, "role": "队长/主要完成人", "association": "linked"},
                ],
            }
            aw_json = json.dumps(aw_payload, ensure_ascii=False)
            db.execute(
                "INSERT INTO awards_outputs (id, business_key, version, payload, active) VALUES (?,?,1,?,1)",
                (award_id_seq, f"AWD-{stu.student_number}-01", aw_json),
            )
            db.execute(
                "INSERT INTO awards_output_versions (output_id, version, payload, source_department, actor_id) VALUES (?,1,?,'研究生工作部',?)",
                (award_id_seq, aw_json, actor_id),
            )
            award_id_seq += 1

        # Conferences
        if stu.tier != "warning" or s_idx % 2 == 0:
            group_confs = REAL_CONFERENCES[g.number]
            cf_title, cf_type, cf_scope = group_confs[s_idx % len(group_confs)]
            if stu.tier == "top":
                cf_title, cf_type, cf_scope = group_confs[0]
            cf_payload = {
                "title": cf_title,
                "details": {"报告类型": cf_type, "会议范围": cf_scope, "会议日期": "2024-10-18"},
                "participants": [
                    {"student_number": stu.student_number, "name": stu.name, "college": g.college, "major": g.major, "order": 1, "role": "报告人", "association": "linked"},
                ],
            }
            cf_json = json.dumps(cf_payload, ensure_ascii=False)
            db.execute(
                "INSERT INTO conferences_outputs (id, business_key, version, payload, active) VALUES (?,?,1,?,1)",
                (conf_id_seq, f"CNF-{stu.student_number}-01", cf_json),
            )
            db.execute(
                "INSERT INTO conferences_output_versions (output_id, version, payload, source_department, actor_id) VALUES (?,1,?,'学院学术交流办',?)",
                (conf_id_seq, cf_json, actor_id),
            )
            conf_id_seq += 1

        # Evaluation snapshot with realistic differentiated total so CultivationFactors computes valid regressions!
        if stu.stage == "论文评阅期":
            snap_total = (
                round(g.score * 0.15 + stu.progress_score * 0.20 + stu.research_score * 0.35 + stu.thesis_score * 0.30, 2)
                if stu.progress_score is not None and stu.thesis_score is not None
                else None
            )
        else:
            snap_total = (
                round(g.score * 0.15 + stu.progress_score * 0.35 + stu.research_score * 0.50, 2)
                if stu.progress_score is not None
                else None
            )
        if snap_total is not None:
            snap_result = {
                "mode": "simulation",
                "notice": "模拟口径；正式评定由专家确认",
                "student_id": s_idx,
                "rule_id": eval_rule_id,
                "rule_version": 2,
                "as_of": now,
                "total": snap_total,
                "inputs": [
                    {"feature": "course_pass_ratio", "value": round(passed_cnt / len(g.courses), 3), "normalized": round(passed_cnt / len(g.courses), 3), "weight": 0.35},
                    {"feature": "research_paper_count", "value": paper_count, "normalized": min(1.0, paper_count / 2), "weight": 0.50},
                ],
            }
            db.execute(
                """INSERT INTO evaluation_snapshots (student_id, rule_id, result, data_digest, created_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (s_idx, eval_rule_id, json.dumps(snap_result, ensure_ascii=False), hashlib.sha256(f"snap-{s_idx}".encode()).hexdigest(), actor_id, now),
            )

    db.execute("PRAGMA foreign_keys = ON")
    db.commit()

    summary = {
        "students": db.execute("SELECT COUNT(*) FROM students WHERE active=1").fetchone()[0],
        "groups": db.execute("SELECT COUNT(*) FROM research_groups").fetchone()[0],
        "mentors": db.execute("SELECT COUNT(*) FROM mentor_directory").fetchone()[0],
        "courses": db.execute("SELECT COUNT(*) FROM course_records WHERE active=1").fetchone()[0],
        "milestones": db.execute("SELECT COUNT(*) FROM milestone_records WHERE active=1").fetchone()[0],
        "papers": db.execute("SELECT COUNT(*) FROM research_outputs WHERE active=1").fetchone()[0],
        "patents": db.execute("SELECT COUNT(*) FROM patents_outputs WHERE active=1").fetchone()[0],
        "awards": db.execute("SELECT COUNT(*) FROM awards_outputs WHERE active=1").fetchone()[0],
        "conferences": db.execute("SELECT COUNT(*) FROM conferences_outputs WHERE active=1").fetchone()[0],
        "snapshots": db.execute("SELECT COUNT(*) FROM evaluation_snapshots").fetchone()[0],
    }
    db.close()
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Rebuild demo DB with 30 realistic students.")
    parser.add_argument("--db", required=True, type=Path, help="Target SQLite database path")
    args = parser.parse_args()
    summary = rebuild(args.db)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
