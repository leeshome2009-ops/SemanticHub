"""Semantic catalog contracts, common to UI and the Agent API."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Column(Contract):
    name: str = Field(min_length=1, max_length=128)
    type: str = Field(min_length=1, max_length=128)
    comment: str = Field(default="", max_length=500)


class Table(Contract):
    code: str = Field(pattern=r"^[a-zA-Z_][\w.$-]{0,189}$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    columns: list[Column] = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def fields_unique(self):
        names = [c.name.lower() for c in self.columns]
        if len(set(names)) != len(names):
            raise ValueError("字段名重复")
        return self


class Snapshot(Contract):
    source: str = Field(min_length=1, max_length=80)
    engine: Literal[
        "Hive", "StarRocks", "ClickHouse", "PostgreSQL", "MySQL", "SQLite", "业务系统"
    ]
    domain: str = Field(min_length=1, max_length=30)
    level: int = Field(default=1, ge=1, le=3)
    tables: list[Table] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def unique(self):
        if len({t.code.lower() for t in self.tables}) != len(self.tables):
            raise ValueError("请移除重复的表")
        return self


class Provenance(Contract):
    container: str = Field(default="", max_length=160)
    dataset: str = Field(default="", max_length=160)
    dialect: Literal["mysql", "hive", "starrocks", "clickhouse", "postgres"] = "mysql"
    frequency: int = Field(default=1, ge=1, le=5000)
    template_id: str = Field(default="", pattern=r"^(?:[a-f0-9]{16})?$")
    masked: bool = False


class Definition(Contract):
    name: str = Field(min_length=1, max_length=60)
    code: str = Field(pattern=r"^[a-zA-Z_][a-zA-Z_0-9.]{0,119}$")
    kind: Literal[
        "metric", "term", "dimension", "report", "service", "dataset", "topic"
    ] = "metric"
    domain: str = Field(min_length=1, max_length=30)
    owner: str = Field(min_length=1, max_length=40)
    level: int = Field(ge=1, le=3, default=1)
    description: str = Field(min_length=1, max_length=1800)
    aliases: list[str] = Field(default=[], max_length=30)
    formula: str = Field(default="", max_length=3000)
    filters: str = Field(default="", max_length=1500)
    time_field: str = Field(default="", max_length=190)
    grain: str = Field(default="", max_length=100)
    unit: str = Field(default="", max_length=32)
    metric_type: Literal["原子指标", "派生指标", "复合指标"] = "原子指标"
    dimensions: list[str] = Field(default=[], max_length=30)
    sources: list[str] = Field(default=[], max_length=30)
    dimension_columns: dict[str, str] = Field(default={}, max_length=30)
    origin: str = Field(default="正向定义", max_length=120)
    provenance: Provenance | None = None
    register_usage: bool = False
    evidence: str = Field(default="", max_length=4000)
    version: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_definition(self):
        for key in ("aliases", "dimensions", "sources"):
            values = [v for v in getattr(self, key) if v]
            if any(len(s) > 190 for s in values):
                raise ValueError("单项内容过长")
            setattr(self, key, list(dict.fromkeys(values)))
        if self.kind == "metric" and not all(
            (self.formula, self.grain, self.unit, self.sources)
        ):
            raise ValueError("指标必须填写公式、统计粒度、单位并绑定来源")
        if set(self.dimension_columns) - set(self.dimensions):
            raise ValueError("维度映射必须属于已声明的分析维度")
        if self.origin.startswith("SQL日志 · "):
            if self.register_usage:
                raise ValueError("历史日志仅保留分析依据，不能自动登记为数据服务")
            if any(
                "?" in value
                for value in (
                    self.formula,
                    self.filters,
                    self.time_field,
                    self.grain,
                    *self.dimensions,
                )
            ):
                raise ValueError(
                    "请先将日志中的 ? 占位符替换为审核后的业务条件，或移除临时查询条件"
                )
        if self.kind != "metric" and self.sources:
            raise ValueError("请在图谱中关联非指标资产")
        return self


class Review(Contract):
    action: Literal["approve", "reject"]
    note: str = Field(default="", max_length=400)


class Extract(Contract):
    format: Literal[
        "帆软",
        "FineReport",
        "FineBI",
        "SmartBI",
        "SmartBI业务主题",
        "Python",
        "SQL",
        "SQL日志",
    ]
    dialect: Literal["mysql", "hive", "starrocks", "clickhouse", "postgres"] = "mysql"
    name: str = Field(min_length=1, max_length=76)
    content: str = Field(min_length=1, max_length=500000)


class Edge(Contract):
    src: str
    dst: str
    label: Literal[
        "分析维度",
        "计算因子",
        "报表引用",
        "服务引用",
        "数据集引用",
        "主题引用",
        "业务关联",
        "术语解释",
        "影响因素",
        "派生计算",
    ]
    note: str = Field(default="", max_length=500)
    threshold: float | None = Field(default=None, ge=0, le=10000, allow_inf_nan=False)

    @model_validator(mode="after")
    def check(self):
        if self.src == self.dst:
            raise ValueError("请选择两个不同的节点")
        if self.threshold is not None and self.label not in ["计算因子", "影响因素"]:
            raise ValueError("仅影响因素或计算因子支持波动阈值")
        return self


class Query(Contract):
    question: str = Field(min_length=1, max_length=500)
    code: str = ""
    limit: int = Field(default=5, ge=1, le=20)


class Role(Contract):
    domains: list[str] = Field(max_length=100)
    level: int = Field(ge=1, le=3)


class Point(Contract):
    segment: str = Field(min_length=1, max_length=100)
    previous: float = Field(allow_inf_nan=False, ge=-1e18, le=1e18)
    current: float = Field(allow_inf_nan=False, ge=-1e18, le=1e18)


class Attribution(Contract):
    code: str
    dimension: str
    period: str = Field(min_length=1, max_length=100)
    rows: list[Point] = Field(min_length=1, max_length=2000)
    product: bool = False
    factors: dict[str, Point] = Field(default={}, max_length=30)

    @model_validator(mode="after")
    def unique(self):
        if len({r.segment for r in self.rows}) != len(self.rows):
            raise ValueError("同一个分组只能出现一次")
        return self
