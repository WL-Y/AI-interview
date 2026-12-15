"""Development rubrics for turn-v3.1. Exact bank questions only, never holdout labels."""
from dataclasses import asdict, dataclass
from functools import lru_cache
import json

from app.agent.evidence import locate
from app.models.interview import AnswerIssue, EvaluatorOutput
from app.services.expansion import families
from app.services.question_bank import items


@dataclass(frozen=True)
class Rubric:
    required_points: tuple[str, ...]
    optional_points: str
    critical_errors: str
    acceptable_alternatives: str


RUBRICS = {
    "local:15ce1e7b24de1234": Rubric(
        ("有效期内直接复用", "过期后验证并决定是否复用", "区分两者适用场景"),
        "更新与回源代价", "把304当成返回完整新资源", "使用修改时间或实体标签验证均可"),
    "local:806238072713c300": Rubric(
        ("Flexbox适于单轴分布", "Grid适于同时组织行列"),
        "嵌套与响应式布局的选择", "把支持换行等同于跨行对齐能力", "用导航栏和二维卡片阵列等对应实例说明"),
    "local:f996cc34f7c1df09": Rubric(
        ("说明工程规范或质量门禁", "给出具体如何落地的例子"),
        "反馈与质量改善", "宣称格式检查保证运行时正确性", "自动化检查或人工评审均可"),
    "local:308c33e321fdbe7e": Rubric(
        ("说明多种Redis结构", "将结构与不同使用场景正确对应"),
        "更新或内存代价", "将无序集合当成有序排名", "不要求列全所有类型"),
    "local:eba5f22fdc47802f": Rubric(
        ("说明独立服务边界", "说明值得拆分的条件", "说明不宜拆分的条件"),
        "运维及一致性成本", "认为拆分必然提升性能", "从团队、部署或业务边界切入"),
    "local:160fe2c2f60b9969": Rubric(
        ("事件信号与原因定位", "具体止损动作", "复盘改进"),
        "验证恢复的指标", "将时间先后直接断定为因果", "从日志、监控或用户反馈切入"),
    "local:26627d94cd770e3e": Rubric(
        ("区分训练拟合与泛化表现", "给出可行的防过拟合方法"),
        "独立验证或取舍", "用测试集反复选超参数", "用现象解释定义或给出具体对策"),
    "local:6787681d1ebe377c": Rubric(
        ("说明Transformer主要结构及其关系", "说明注意力权重如何得到", "说明如何用权重汇总值向量"),
        "缩放、掩码、位置与残差", "只算相似度就当作完整的输出", "可说明编码器、解码器或仅解码器架构"),
    "local:ab2bee30cb559800": Rubric(
        ("分折轮换训练和验证", "说明多折评估的目的"),
        "折间隔离", "先用全量标签选特征再划分折，导致验证信息泄漏", "可举分层或分组交叉验证"),
    "local:6cc9fac0e8bff13b": Rubric(
        ("说明特征构造或选择方法", "说明具体难点以及如何处理或验证"),
        "时间边界或特征稳定性", "使用预测时不可见的未来信息", "可说明没有困难但给出实际验证和防错过程"),
    "local:4efe0f995e32ce82": Rubric(
        ("收集真实行为或代价证据", "说明如何据此决定是否满足需求"),
        "低成本验证", "把一次口头意愿等同于真实使用", "历史行为、替代方案或原型测试"),
    "local:c5076fc1fc5c3db4": Rubric(
        ("具体决策与取舍", "本人如何用证据推动共识"),
        "决策结果验证", "捏造未给出的因果结论", "接受失败案例或未达成共识的复盘"),
    "local:14a7285e69c3bde3": Rubric(
        ("区分源数据与清洗明细", "区分主题汇总和应用输出"),
        "统一粒度和复用口径", "混淆明细与聚合粒度", "层名不同但职责清晰即可"),
    "local:3c7e165244e518aa": Rubric(
        ("说明单机处理的适用条件", "说明分布式处理的适用条件"),
        "调度开销与资源权衡", "宣称小数据用集群一定更快", "可用数据规模、计算量或实际案例比较"),
    "local:f4e03a1ffa0dc67a": Rubric(
        ("明确业务决策目标", "说明如何对齐指标或验收条件", "举出实际沟通案例"),
        "反馈闭环", "把产出看板直接当成取得收益", "可用需求澄清或需求变更案例"),
    "local:a2e381d6878b7b61": Rubric(
        ("区分Pod与Deployment职责", "说明Service入口与Ingress路由的区别"),
        "举例说明访问链路", "认为Ingress无需控制器即可工作", "用发布与流量链路说明关系"),
    "local:18791d8f3625ebf5": Rubric(
        ("说明容器网络如何隔离或通信", "说明卷如何使数据持久化"),
        "比较其他网络模式和挂载方式", "认为删除容器自动销毁全部命名卷", "可从桥接或共享主机网络切入"),
    "local:adf1550b79311df2": Rubric(
        ("说明通过代码管理基础设施", "结合工具说明实际操作或明确使用边界"),
        "变更验证与回滚", "认为常规Terraform plan立即应用基础设施变更", "接受其他工具与合理的无实践说明"),
    "local:af0505b144f8c1d7": Rubric(
        ("负载与容量估算依据", "可执行的成本优化措施", "实际案例"),
        "可靠性与成本取舍", "把降低资源投入直接等同于效率提升", "可用峰值压测或历史数据说明"),
}

ANCHORS = {
    1: "未给出有效回答或核心结论完全错误",
    2: "有部分正确内容，但核心要点确实缺失或存在关键错误",
    3: "核心要求都成立，即使简短或未展开可选内容也已基本作答",
    4: "有充分的机制解释、应用依据或验证",
    5: "完整且说明关键约束、取舍和适用边界",
}

CALIBRATION = """
按以下锚点校准五项评分。不能用额外加分项取代核心要求。支持等价解法，不要求固定关键词。
请额外输出 covered 字典，键只能用 ownership、measurement、mechanism、example、boundary，
值必须是本轮已经充分说明该目标的原话。只提到名词或一般做法不能标记为机制或具体实例。
若要追问某一目标，不可同时标为已覆盖。确已覆盖的目标应选择其他缺口或换题。
核心要求全部覆盖且有具体说明时选 adequate 并换题。只达到基本要求时可以围绕未展开的具体对象追问。
有 required_points 时，额外输出 basis 数组，按原顺序逐项提供本轮的直接原话（唯一连续片段）。
各项须用独立证据，一句中的不同片段可以分开。明确缺失用 null，不能判断用 "?"。
禁止勉强套用部分相关的内容来补全缺失项。关键错误须在 problematic_evidence 引用明确的错误原话。
只有口号、没有具体证据的项目描述，实践和推理不能因表达通顺而给高分。五项分数须分别反映该维度表现。
"""


@lru_cache(maxsize=1)
def by_question():
    index = {q.text: RUBRICS[q.id] for q in items() if q.id in RUBRICS}
    for group in families():
        for m in (*group.questions, group.variant):
            index[m.text] = Rubric(m.points, m.bonus, m.mistake,
                                   m.alternative or "其他能解释依据并满足题目约束的正确方案亦可")
    return index


def calibration_prompt(rubric: Rubric | None) -> str:
    data = {"score_anchors": ANCHORS, **(asdict(rubric) if rubric else {})}
    return CALIBRATION + json.dumps(data, ensure_ascii=False)


def calibrate(ev: EvaluatorOutput, rubric: Rubric | None, basis, answer: str) -> None:
    """Only adjust the 2/3 boundary with a complete, grounded rubric assessment."""
    if not rubric or ev.is_estimate:
        return
    if ev.issue == AnswerIssue.INCORRECT and any(locate(answer, q) for q in ev.problematic_evidence):
        ev.boundary = "error"
        return
    if ev.issue not in (AnswerIssue.ADEQUATE, AnswerIssue.INCOMPLETE) or ev.problematic_evidence:
        return
    if not isinstance(basis, list) or len(basis) != len(rubric.required_points):
        return
    quotes = [q for q in basis if q is not None]
    if not quotes or not all(isinstance(q, str) and q != "?" and locate(answer, q) for q in quotes):
        return
    spans = sorted((locate(answer, q) for q in quotes), key=lambda s: s.start)
    if any(a.end > b.start for a,b in zip(spans, spans[1:])):
        return
    if len(quotes) == len(basis) and ev.correctness >= 2:
        ev.boundary = "meets"
    elif len(quotes) < len(basis) and ev.issue == AnswerIssue.INCOMPLETE:
        ev.boundary = "missing"
