from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any

# 这个模型与 service 层的 get_op_list() 方法的返回值匹配


class OperatorSchema(BaseModel):
    name: str
    type: Dict[str, str]
    allowed_prompts: Optional[List[str]] = []
    description: Optional[str] = None


# 下面的模型严格定义了 service 层的 _gather_single_operator()
# 所创建的数据结构，也就是 ops.json 的内容。


class OperatorSummarySchema(BaseModel):
    """Compact operator entry returned by the MCP list_operators route."""

    name: str
    type: Dict[str, str]
    summary: Optional[str] = ""
    source: str = "builtin"  # builtin | custom
    allowed_prompts: Optional[List[str]] = []


class OperatorListSchema(BaseModel):
    """Self-describing category listing: totals make client-side truncation visible."""

    category: str
    query: Optional[str] = None
    total: int
    returned: int
    truncated: bool
    hint: str
    operators: List[OperatorSummarySchema]


class OperatorSourceSchema(BaseModel):
    name: str
    module: str
    file: str
    chars: int
    truncated: bool
    source: str


class OperatorParameterSchema(BaseModel):
    """
    定义一个算子（在 __init__ 或 run 中）的单个参数
    (对应 _param_to_dict 的输出)
    """

    name: str
    default_value: Any  # 默认值可以是任何类型，所以用 Any
    kind: str  # 例如 "POSITIONAL_OR_KEYWORD"


class ParameterGroupsSchema(BaseModel):
    """
    定义一个算子的 'init' 和 'run' 参数组
    """

    init: List[OperatorParameterSchema]
    run: List[OperatorParameterSchema]


class OperatorDetailSchema(BaseModel):
    """
    定义单个算子的 *详细* 信息
    (对应 _gather_single_operator 的输出)
    """

    node: int
    name: str
    # 公共字段：与 OperatorSchema 保持结构一致
    type: Dict[str, str]
    allowed_prompts: Optional[List[str]] = []
    description: str
    parameter: ParameterGroupsSchema
    required: str
    depends_on: List[Any]  # 或者 List[str]
    mode: str
    agent_tips: Optional[List[str]] = []
    field_binding_hint: Optional[str] = None
    mcp_context_hint: Optional[str] = None


class OperatorCategoryRecommendationItem(BaseModel):
    category: str
    score: int
    reason: str


class OperatorCategoryRecommendationRequest(BaseModel):
    task_description: str = Field(..., min_length=1)
    dataset_columns: Optional[List[str]] = []
    max_categories: int = Field(default=2, ge=1, le=3)


class OperatorCategoryRecommendationSchema(BaseModel):
    recommended_categories: List[OperatorCategoryRecommendationItem]
    avoid_categories: Optional[List[OperatorCategoryRecommendationItem]] = []
    next_action: str
    query_budget: Dict[str, Any]


# --- 3. 定义 GET /details 接口的最终响应数据类型 ---

# 这不是一个 BaseModel，而是一个类型别名 (Type Alias)
# 它表示响应数据是一个字典，Key 是类别名称 (str)，Value 是详细算子列表
OperatorDetailsResponseSchema = Dict[str, List[OperatorDetailSchema]]


class OperatorRegisterRequest(BaseModel):
    """请求体：把一段算子源码注册进扩展包并热加载。"""

    name: str = Field(..., min_length=1, description="算子类名，必须与代码中的 class 名一致")
    code: str = Field(..., min_length=1, description="完整的 Python 源码，含 @OPERATOR_REGISTRY.register()")
    extension_package: Optional[str] = Field(
        default=None,
        description="扩展包名（默认 user_ops）。写入 backend/dataflow_extensions/<package>/",
    )
    module_path: Optional[str] = Field(
        default=None,
        description="包内模块路径，至少两级，形如 'core_vision/generate'",
    )
    overwrite: bool = Field(default=False, description="目标文件已存在时是否覆盖")


class OperatorRegisterResult(BaseModel):
    status: str
    name: str
    file_path: str
    module_name: str
    operator_detail: Optional[Dict[str, Any]] = None
