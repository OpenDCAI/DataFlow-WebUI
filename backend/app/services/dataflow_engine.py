from dataflow.serving import APILLMServing_request
from dataflow.utils.text2sql.database_manager import DatabaseManager
from dataflow.utils.storage import FileStorage
from dataflow.pipeline import PipelineABC
from dataflow.utils.registry import PROMPT_REGISTRY, OPERATOR_REGISTRY
from dataclasses import dataclass
from app.services.serving_registry import SERVING_CLS_REGISTRY
from app.core.config import settings
from app.core.container import container
from app.core.logger_setup import get_logger
from typing import Dict, Any, List, Optional
import os
import json
import traceback
from datetime import datetime
import ray
import asyncio
import io
import sys
from contextlib import redirect_stdout, redirect_stderr

logger = get_logger(__name__)

import inspect

from app.services.param_coercion import coerce_param_value

class DataFlowEngineError(Exception):
    """DataFlow Engine 自定义异常类"""
    def __init__(self, message: str, context: Dict[str, Any] = None, original_error: Exception = None):
        self.message = message
        self.context = context or {}
        self.original_error = original_error
        self.traceback_str = traceback.format_exc() if original_error else None
        super().__init__(self.message)
    
    def to_dict(self):
        """转换为字典格式，方便序列化"""
        return {
            "error": self.message,
            "context": self.context,
            "original_error": str(self.original_error) if self.original_error else None,
            "traceback": self.traceback_str
        }

def extract_class_name(value: Any) -> Any:
    """
    从类字符串中提取类名，如果不是类字符串则返回原值
    
    Examples:
        "<class 'dataflow.prompts.GeneralQuestionFilterPrompt'>" -> "GeneralQuestionFilterPrompt"
        "some_string" -> "some_string"
        123 -> 123
    """
    if isinstance(value, str) and "<class '" in value and "'>" in value:
        try:
            # 提取引号中的完整路径
            class_path = value.split("'")[1]
            # 获取最后一个点后面的类名
            class_name = class_path.split(".")[-1]
            return class_name
        except (IndexError, AttributeError):
            return value
    return value


def _maybe_parse_json_container(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    if not stripped or stripped[0] not in "[{":
        return value
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return value


def _normalize_dynamic_code_param_value(value: Any, *, param_name: str) -> List[Any]:
    value = _maybe_parse_json_container(value)

    if callable(value):
        return [value]

    if isinstance(value, str):
        code = value.strip()
        if code.startswith("lambda ") or code.startswith("def "):
            return [code]
        raise DataFlowEngineError(
            f"动态代码参数格式非法: {param_name}",
            context={
                "param_name": param_name,
                "expected": "lambda/def string, object with code, or list of them",
                "received_preview": code[:120],
            },
        )

    if isinstance(value, dict):
        code = value.get("code")
        if isinstance(code, str) and code.strip():
            return _normalize_dynamic_code_param_value(code, param_name=param_name)
        raise DataFlowEngineError(
            f"动态代码参数缺少 code 字段: {param_name}",
            context={"param_name": param_name, "received_keys": sorted(value.keys())},
        )

    if isinstance(value, list):
        normalized: List[Any] = []
        for item in value:
            normalized.extend(_normalize_dynamic_code_param_value(item, param_name=param_name))
        if not normalized:
            raise DataFlowEngineError(
                f"动态代码参数为空: {param_name}",
                context={"param_name": param_name},
            )
        return normalized

    raise DataFlowEngineError(
        f"动态代码参数类型不支持: {param_name}",
        context={"param_name": param_name, "received_type": type(value).__name__},
    )


def _compile_dynamic_code_callable(value: Any, *, param_name: str):
    if callable(value):
        return value

    if not isinstance(value, str):
        raise DataFlowEngineError(
            f"动态代码参数无法编译: {param_name}",
            context={"param_name": param_name, "received_type": type(value).__name__},
        )

    source = value.strip()
    try:
        if source.startswith("lambda "):
            compiled = eval(source)  # noqa: S307
        elif source.startswith("def "):
            namespace: Dict[str, Any] = {}
            exec(source, {}, namespace)  # noqa: S102
            callables = [obj for obj in namespace.values() if callable(obj)]
            if len(callables) != 1:
                raise DataFlowEngineError(
                    f"动态代码 def 形式必须只定义一个函数: {param_name}",
                    context={"param_name": param_name, "defined_count": len(callables)},
                )
            compiled = callables[0]
        else:
            raise DataFlowEngineError(
                f"动态代码必须以 lambda 或 def 开头: {param_name}",
                context={"param_name": param_name, "received_preview": source[:120]},
            )
    except DataFlowEngineError:
        raise
    except Exception as exc:
        raise DataFlowEngineError(
            f"动态代码编译失败: {param_name}",
            context={"param_name": param_name, "received_preview": source[:200]},
            original_error=exc,
        ) from exc

    if not callable(compiled):
        raise DataFlowEngineError(
            f"动态代码编译结果不可调用: {param_name}",
            context={"param_name": param_name, "compiled_type": type(compiled).__name__},
        )
    return compiled

@dataclass
class ExecutionStatus:
    pid: str
    status: str
    start_time: str
    end_time: str

class DataFlowEngine:
    
    def __init__(self):
        self.execution_map : Dict[str, ExecutionStatus] = {}
        
    def init_serving_instance(self, serving_id: Any, is_embedding: bool = False) -> Any:
        """Build one serving from the registry (any class in SERVING_CLS_REGISTRY)."""
        from app.services.serving_params import ServingParamSpec
        from app.services.serving_registry import make_serving_resolver

        try:
            resolver = make_serving_resolver(
                container.serving_registry._get,
                container.serving_registry._get_all,
                default_filling=settings.DEFAULT_SERVING_FILLING,
            )
            name = "embedding_serving" if is_embedding else "llm_serving"
            return resolver.resolve(ServingParamSpec(name, multi=False, required=True), serving_id)
        except Exception as e:
            raise DataFlowEngineError(
                f"Failed to initialize Serving instance",
                context={"serving_id": serving_id},
                original_error=e
            )

    def init_database_manager(self, db_manager_id: str) -> DatabaseManager:
        db_manager_info = container.text2sql_database_manager_registry._get(db_manager_id)
        if not db_manager_info:
            raise ValueError(f"database_manager config not found: {db_manager_id}")

        db_type = db_manager_info.get("db_type") or "sqlite"
        config = db_manager_info.get("config")

        if config is None:
            if db_type == "sqlite":
                config = {"root_path": container.text2sql_database_registry.sqlite_root}
            else:
                raise KeyError("config")

        db_manager_instance = DatabaseManager(db_type=db_type, config=config)
        selected = db_manager_info.get("selected_db_ids") or []
        db_manager_instance.databases = {
            db_id: info for db_id, info in db_manager_instance.databases.items() if db_id in selected
        }
        return db_manager_instance

    @staticmethod
    def decode_hashed_arguments(pipeline_config: Dict[str, Any], task_id: str) -> Dict[str, Any]:
        """
        解码哈希化的参数
        """
        dataflow_runtime = {
            "storage": {},
            "serving_map" : {},
            "embedding_serving_map" : {},
            "db_manager_map" : {},
        }
        try:
            input_dataset = pipeline_config["input_dataset"]
            if isinstance(input_dataset, dict):
                input_dataset_id = input_dataset.get("id")
            else:
                input_dataset_id = input_dataset
                
            if not input_dataset_id:
                raise DataFlowEngineError(
                    "Pipeline configuration missing input_dataset",
                    context={"pipeline_config": pipeline_config}
                )
            
            dataset = container.dataset_registry.get(input_dataset_id)
            if not dataset:
                raise DataFlowEngineError(
                    f"Dataset not found",
                    context={"dataset_id": input_dataset_id}
                )
            
            from app.core.config import settings
            
            cache_path = settings.CACHE_DIR
            
            # 确保 cache 目录存在
            os.makedirs(cache_path, exist_ok=True)
            logger.info(f"Cache directory: {cache_path}, exists: {os.path.exists(cache_path)}")
            
            dataflow_runtime["storage"] = {
                "type": "file",
                "first_entry_file_name": os.path.abspath(dataset['root']),
                "cache_path": os.path.join(settings.BASE_DIR, "cache_local", f"{task_id}_output"),
                "file_name_prefix": "dataflow_cache_step",
                "cache_type": "jsonl",
            }

            logger.info(f"Storage initialized with dataset: {dataset['root']}")
            
        except DataFlowEngineError:
            raise
        except Exception as e:
            raise DataFlowEngineError(
                "Failed to initialize Storage",
                context={
                    "input_dataset": input_dataset_id if 'input_dataset_id' in locals() else None,
                    "dataset": dataset if 'dataset' in locals() else None
                },
                original_error=e
            )
            
        operators = pipeline_config.get("operators", [])
        from app.services.serving_params import collect_serving_ids, iter_serving_params
        from app.services.serving_registry import pick_default_serving_id

        dataflow_runtime["serving_defaults"] = {}
        registry = container.serving_registry

        for op_idx, op in enumerate(operators):
            op_name = op.get("name", f"Operator_{op_idx}")
            logger.info(f"[{op_idx+1}/{len(operators)}] Initializing operator: {op_name}")
            init_entries = op.get("params", {}).get("init", [])
            from app.services.operator_registry import operator_class
            op_cls = operator_class(extract_class_name(op_name))

            # Serving-typed params (llm_serving, vlm_serving, teacher_servings, ...):
            # copy every referenced registry entry, including servings nested in
            # other servings, so the Ray worker can build them without the registry.
            for spec, entry in iter_serving_params(op_cls, init_entries):
                value = entry.get("value")
                try:
                    if value in (None, "", []):
                        if not spec.required:
                            continue
                        if not settings.DEFAULT_SERVING_FILLING:
                            raise DataFlowEngineError(
                                "Serving configuration not found",
                                context={"operator": op_name, "param_name": spec.name},
                            )
                        value = pick_default_serving_id(registry._get_all(), spec.name, spec.owner)
                        if not value:
                            raise DataFlowEngineError(
                                "No available Serving configuration",
                                context={"operator": op_name, "param_name": spec.name},
                            )
                        dataflow_runtime["serving_defaults"][f"{spec.owner}.{spec.name}"] = value
                        logger.info(f"Operator {op_name}: {spec.name} defaults to serving {value}")
                    for serving_id in collect_serving_ids(value, registry._get, SERVING_CLS_REGISTRY):
                        info = registry._get(serving_id)
                        if not info:
                            raise DataFlowEngineError(
                                "Serving configuration not found",
                                context={"operator": op_name, "param_name": spec.name, "serving_id": serving_id},
                            )
                        dataflow_runtime["serving_map"][serving_id] = info
                        if spec.name == "embedding_serving":
                            dataflow_runtime["embedding_serving_map"][serving_id] = info
                except DataFlowEngineError:
                    raise
                except Exception as e:
                    raise DataFlowEngineError(
                        f"Failed to process parameter: {spec.name}",
                        context={"operator": op_name, "operator_index": op_idx,
                                 "param_name": spec.name, "param_value": str(value)[:100]},
                        original_error=e,
                    )

            for param in init_entries:
                param_name = param.get("name")
                param_value = param.get("value")

                try:
                    if param_name == "database_manager":
                        dm_val = param_value
                        if isinstance(dm_val, list) or dm_val is None:
                            cache_key = tuple(dm_val) if isinstance(dm_val, list) else None
                            if cache_key not in dataflow_runtime["db_manager_map"]:
                                pass
                                # dataflow_runtime["db_manager_map"][cache_key] = container.text2sql_database_registry.get_manager(dm_val)
                        else:
                            db_manager_id = dm_val
                            if db_manager_id not in dataflow_runtime["db_manager_map"]:
                                dataflow_runtime["db_manager_map"][db_manager_id] = container.text2sql_database_manager_registry._get(db_manager_id)
                        
                    
                except DataFlowEngineError:
                    raise
                except Exception as e:
                    raise DataFlowEngineError(
                        f"Failed to process parameter: {param_name}",
                        context={
                            "operator": op_name,
                            "operator_index": op_idx,
                            "param_name": param_name,
                            "param_value": str(param_value)[:100]  # 限制长度
                        },
                        original_error=e
                    )
        return dataflow_runtime
                            
    
    def run(self, pipeline_config: Dict[str, Any], task_id: str, execution_path: Optional[str] = None) -> Dict[str, Any]:
        """
        执行 Pipeline
        
        Args:
            pipeline_config: Pipeline 配置
            task_id: 任务 ID
            execution_path: 执行记录文件路径（可选，用于实时更新状态）
        
        Returns:
            Dict: 符合 PipelineExecutionResult 格式的执行结果
                - task_id: str
                - status: str (queued/running/completed/failed)
                - output: Dict[str, Any]
                - logs: List[str]
                - started_at: str
                - completed_at: str
        """
        started_at = datetime.now().isoformat()
        logs: List[str] = []
        output: Dict[str, Any] = {}
        # ✅ 新增：按算子分组的日志
        # ✅ 新增：stage -> operator -> logs
        operator_logs: Dict[str, List[str]] = {} # keyed by op_name_index
        
        # ✅ 新增：算子粒度运行结果详情
        operators_detail: Dict[str, Dict[str, Any]] = {}

        # ✅ 新增：实时更新执行状态到文件
        def update_execution_status(status: str = None, partial_output: Dict[str, Any] = None):
            """实时更新执行状态到文件"""
            if not execution_path:
                return
            try:
                import json
                with open(execution_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if task_id in data.get("tasks", {}):
                    if status:
                        data["tasks"][task_id]["status"] = status
                    if partial_output:
                        if "output" not in data["tasks"][task_id]:
                             data["tasks"][task_id]["output"] = {}
                        # 更新 output 中的内容
                        data["tasks"][task_id]["output"].update(partial_output)
                        
                    with open(execution_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2)
            except Exception as e:
                logger.error(f"Failed to update execution status: {e}")

        # ✅ 新增：统一写日志（同时写到全局 logs 和该算子的 logs）
        def add_log(stage: str, message: str, op_name: str = "__pipeline__"):
            """同时写入：全局流水 logs + 分operator日志"""
            # ts_msg = f"[{datetime.now().isoformat()}] {message}" # message already has timestamp mostly
            ts_msg = message
            logs.append(ts_msg)
            
            # 如果是具体的算子，记录到 operator_logs
            if op_name != "__pipeline__":
                operator_logs.setdefault(op_name, []).append(ts_msg)
        
        add_log("global", f"[{started_at}] Starting pipeline execution: {task_id}")
        logger.info(f"Starting pipeline execution: {task_id}")

        
        try:
            # Step 1: 初始化 Storage
            add_log("init", f"[{datetime.now().isoformat()}] Step 1: Initializing storage...")
            logs.append(f"[{datetime.now().isoformat()}] Step 1: Initializing storage...")
            logger.info(f"Step 1: Initializing storage...")
            try:
                input_dataset = pipeline_config["input_dataset"]
                if isinstance(input_dataset, dict):
                    input_dataset_id = input_dataset.get("id")
                else:
                    input_dataset_id = input_dataset
                    
                if not input_dataset_id:
                    raise DataFlowEngineError(
                        "Pipeline配置缺少input_dataset",
                        context={"pipeline_config": pipeline_config}
                    )
                
                dataset = container.dataset_registry.get(input_dataset_id)
                if not dataset:
                    raise DataFlowEngineError(
                        f"数据集未找到",
                        context={"dataset_id": input_dataset_id}
                    )
                
                from app.core.config import settings
                
                cache_path_output = os.path.join(settings.CACHE_DIR, f"{task_id}_output")
                
                # 确保 cache 目录存在
                os.makedirs(cache_path_output, exist_ok=True)
                logger.info(f"Cache directory: {cache_path_output}, exists: {os.path.exists(cache_path_output)}")
                
                storage = FileStorage(
                    first_entry_file_name=os.path.abspath(dataset['root']),
                    cache_path=cache_path_output,
                    file_name_prefix="dataflow_cache_step",
                    cache_type="jsonl",
                )
                add_log("init", f"Storage initialized with dataset: {dataset['root']}")
                logs.append(f"[{datetime.now().isoformat()}] Storage initialized with dataset: {dataset['root']}")
                logger.info(f"Storage initialized with dataset: {dataset['root']}")
                
            except DataFlowEngineError:
                raise
            except Exception as e:
                raise DataFlowEngineError(
                    "Failed to initialize Storage",
                    context={
                        "input_dataset": input_dataset_id if 'input_dataset_id' in locals() else None,
                        "dataset": dataset if 'dataset' in locals() else None
                    },
                    original_error=e
                )
            
            # Step 2: 初始化所有 Operators
            add_log("init", f"[{datetime.now().isoformat()}] Step 2: Initializing operators...")
            logs.append(f"[{datetime.now().isoformat()}] Step 2: Initializing operators...")
            logger.info(f"Step 2: Initializing operators...")
            
            serving_instance_map: Dict[str, Any] = {}
            embedding_serving_instance_map: Dict[str, Any] = {}
            from app.services.serving_registry import make_serving_resolver
            # One resolver per run: a serving shared by several operators is built
            # once.  Registry lookups are deferred so pipelines without serving
            # params do not need a serving registry at all.
            serving_resolver = make_serving_resolver(
                lambda sid: container.serving_registry._get(sid),
                lambda: container.serving_registry._get_all(),
                default_filling=settings.DEFAULT_SERVING_FILLING,
            )
            db_manager_instance_map: Dict[Any, DatabaseManager] = {}
            run_op = []
            _node_run_map: Dict[str, tuple] = {}  # node_id → (operator, run_params, op_name, op_key)
            from app.services.execution_graph import build_graph
            _graph = build_graph(pipeline_config)
            if _graph.explicit_edges and not _graph.valid:
                # A broken DAG must not silently run as a linear chain: the
                # failure would surface later as a confusing missing-field error.
                _graph_errors = [i.message for i in _graph.issues if i.level == "error"]
                raise DataFlowEngineError(
                    "Invalid pipeline DAG: " + "; ".join(_graph_errors),
                    context={"graph_issues": [i.__dict__ for i in _graph.issues]},
                )
            operators = pipeline_config.get("operators", [])
            
            add_log("init", f"[{datetime.now().isoformat()}] Found {len(operators)} operators to initialize")
            logs.append(f"[{datetime.now().isoformat()}] Found {len(operators)} operators to initialize")
            logger.info(f"Initializing {len(operators)} operators...")
            
            for op_idx, op in enumerate(operators):
                op_name = op.get("name", f"Operator_{op_idx}")
                op_key = f"{op_name}_{op_idx}"
                operators_detail[op_key] = {
                    "name": op_name,
                    "index": op_idx,
                    "status": "initializing"
                }
                
                add_log("init", f"[{datetime.now().isoformat()}] [{op_idx+1}/{len(operators)}] Initializing operator: {op_name}", op_key)
                logger.info(f"[{op_idx+1}/{len(operators)}] Initializing operator: {op_name}")
                try:
                    init_params = {}
                    run_params = {}
                    operator_cls_name = extract_class_name(op_name)
                    from app.services.operator_registry import operator_class
                    operator_cls = operator_class(operator_cls_name)
                    if not operator_cls:
                        raise DataFlowEngineError(
                            f"Operator类未找到: {operator_cls_name}",
                            context={"operator": op_name, "operator_index": op_idx}
                        )

                    init_sig = inspect.signature(getattr(operator_cls, "__init__", lambda: None))
                    run_sig = inspect.signature(getattr(operator_cls, "run", lambda: None))
                    from app.services.serving_params import serving_param_specs
                    from app.services.serving_params import serving_specs_for
                    serving_specs = serving_specs_for(operator_cls, op.get("params", {}).get("init", []))

                    # 处理 init 参数
                    init_accepts_var_kw = any(
                        p.kind == inspect.Parameter.VAR_KEYWORD
                        for p in init_sig.parameters.values()
                    )
                    for param in op.get("params", {}).get("init", []):
                        param_name = param.get("name")
                        param_value = param.get("value")
                        default_value = param.get("default_value")

                        try:
                            if param_name in serving_specs:
                                # Any serving-typed param: llm_serving, vlm_serving,
                                # tts_serving, teacher_servings (list), ...
                                spec = serving_specs[param_name]
                                logger.info(f"Operator {op_name}: initializing {param_name} -> {param_value}")
                                add_log("init", f"[{datetime.now().isoformat()}]   - Initializing {param_name}: {param_value}", op_key)
                                param_value = serving_resolver.resolve(spec, param_value)
                                if param_value is inspect.Parameter.empty:
                                    continue  # optional serving left empty: keep operator default

                            elif param_name == "database_manager":
                                dm_val = param_value
                                if isinstance(dm_val, list) or dm_val is None:
                                    cache_key = tuple(dm_val) if isinstance(dm_val, list) else None
                                    if cache_key not in db_manager_instance_map:
                                        db_manager_instance_map[cache_key] = container.text2sql_database_registry.get_manager(dm_val)
                                    param_value = db_manager_instance_map[cache_key]
                                else:
                                    db_manager_id = dm_val
                                    if db_manager_id not in db_manager_instance_map:
                                        db_manager_instance_map[db_manager_id] = self.init_database_manager(db_manager_id)
                                    param_value = db_manager_instance_map[db_manager_id]
                            
                            elif param_name == "prompt_template":
                                if isinstance(param_value, dict):
                                    cls_name = extract_class_name(param_value.get("cls_name", "FormatStrPrompt"))
                                    add_log("init", f"[{datetime.now().isoformat()}]   - Loading prompt template: {cls_name} (dict-form)", op_key)
                                    prompt_cls = PROMPT_REGISTRY.get(cls_name)
                                    if not prompt_cls:
                                        raise DataFlowEngineError(
                                            f"Prompt类未找到: {cls_name}",
                                            context={"operator": op_name, "param": param_name}
                                        )
                                    if "params" in param_value:
                                        ctor_kwargs = {}
                                        for p in param_value["params"]:
                                            ctor_kwargs[p["name"]] = p.get("value") if p.get("value") is not None else p.get("default_value")
                                    else:
                                        ctor_kwargs = {k: v for k, v in param_value.items() if k != "cls_name"}
                                    param_value = prompt_cls(**ctor_kwargs)
                                else:
                                    prompt_cls_name = extract_class_name(param_value)
                                    add_log("init", f"[{datetime.now().isoformat()}]   - Loading prompt template: {prompt_cls_name}", op_key)
                                    prompt_cls = PROMPT_REGISTRY.get(prompt_cls_name)
                                    if not prompt_cls:
                                        raise DataFlowEngineError(
                                            f"Prompt类未找到: {prompt_cls_name}",
                                            context={"operator": op_name, "param": param_name}
                                        )
                                    param_value = prompt_cls()
                            elif param_name in ("process_fn", "filter_rules"):
                                normalized_items = _normalize_dynamic_code_param_value(
                                    param_value,
                                    param_name=param_name,
                                )
                                compiled = [
                                    _compile_dynamic_code_callable(item, param_name=param_name)
                                    for item in normalized_items
                                ]
                                param_value = compiled
                                add_log("init", f"[{datetime.now().isoformat()}]   - Compiled {len(compiled)} code-string(s) for {param_name}", op_key)
                            else:
                                ann = init_sig.parameters.get(param_name).annotation if param_name in init_sig.parameters else inspect.Parameter.empty
                                param_value = coerce_param_value(param_value, annotation=ann, default_value=default_value)

                            # Skip params the operator's __init__ does not accept
                            # (and which would otherwise cause a TypeError below).
                            # Only the well-known special-cased names above are kept
                            # unconditionally because they are dereferenced before
                            # being passed to operator_cls(**init_params).
                            if (param_name not in init_sig.parameters
                                    and not init_accepts_var_kw
                                    and param_name not in (
                                        "database_manager", "prompt_template",
                                        "process_fn", "filter_rules",
                                    )):
                                logger.warning(
                                    f"Operator {op_name}.__init__ does not accept '{param_name}'"
                                    f"; dropping it to avoid TypeError."
                                )
                                continue

                            init_params[param_name] = param_value
                            
                        except DataFlowEngineError:
                            raise
                        except Exception as e:
                            raise DataFlowEngineError(
                                f"处理参数失败: {param_name}",
                                context={
                                    "operator": op_name,
                                    "operator_index": op_idx,
                                    "param_name": param_name,
                                    "param_value": str(param_value)[:100]  # 限制长度
                                },
                                original_error=e
                            )
                    
                    # 处理 run 参数
                    # Drop DYNAMIC params (e.g. agent-set system_prompt) when the
                    # operator's run() does NOT accept **kwargs — otherwise the
                    # final operator.run(**run_params) call raises
                    # `TypeError: run() got an unexpected keyword argument ...`.
                    run_accepts_var_kw = any(
                        p.kind == inspect.Parameter.VAR_KEYWORD
                        for p in run_sig.parameters.values()
                    )
                    for param in op.get("params", {}).get("run", []):
                        param_name = param.get("name")
                        param_value = param.get("value")
                        default_value = param.get("default_value")
                        param_kind = param.get("kind", "")
                        if param_kind == "VAR_KEYWORD" and param_value is None:
                            continue
                        # Skip DYNAMIC / unknown params the operator's run() can't accept.
                        if (param_name not in run_sig.parameters) and not run_accepts_var_kw:
                            logger.warning(
                                f"Operator {op_name}.run() does not accept '{param_name}'"
                                f" (kind={param_kind!r}); dropping it from run_params"
                                f" to avoid TypeError. Set this param on a prompt_template"
                                f" or operator init arg instead."
                            )
                            continue
                        ann = run_sig.parameters.get(param_name).annotation if param_name in run_sig.parameters else inspect.Parameter.empty
                        param_value = coerce_param_value(param_value, annotation=ann, default_value=default_value)
                        run_params[param_name] = param_value

                    # Unpack VAR_KEYWORD params: if a param maps to a **kwargs
                    # parameter and its value is a dict, merge it into run_params
                    # so the operator receives individual keyword arguments.
                    var_kw_names = [
                        p.name for p in run_sig.parameters.values()
                        if p.kind == inspect.Parameter.VAR_KEYWORD
                    ]
                    for vk_name in var_kw_names:
                        vk_val = run_params.pop(vk_name, None)
                        if isinstance(vk_val, dict):
                            run_params.update(vk_val)

                    # Anchor relative output dirs (save_dir, output_dir, ...) to this
                    # node's cache dir and input roots (image_root, ...) to the
                    # dataset dir; the operator runs with cwd switched to api_pipelines/.
                    _node = _graph.by_index(op_idx) if _graph.valid else None
                    from app.services.node_io import node_cache_dir as _node_cache_dir
                    from app.services.path_params import anchor_operator_params
                    _cache_dir = _node_cache_dir(settings.CACHE_DIR, task_id, _node.id if _node else f"op_{op_idx}")
                    _dataset_dir = os.path.dirname(os.path.abspath(dataset['root']))
                    init_params = anchor_operator_params(operator_cls.__init__, init_params, _cache_dir, _dataset_dir)
                    run_params = anchor_operator_params(operator_cls.run, run_params, _cache_dir, _dataset_dir)

                    # 实例化 Operator
                    operator_instance = operator_cls(**init_params)
                    run_op.append((operator_instance, run_params, op_name, op_key))
                    _node_run_map[_node.id if _node else f"op_{op_idx}"] = (
                        operator_instance, run_params, op_name, op_key
                    )
                    
                    operators_detail[op_key]["status"] = "initialized"
                    add_log("init", f"[{datetime.now().isoformat()}] [{op_idx+1}/{len(operators)}] {op_name} initialized successfully", op_key)
                    logger.info(f"Operator {op_name} initialized successfully")
                    
                except DataFlowEngineError:
                    operators_detail[op_key]["status"] = "failed"
                    raise
                except Exception as e:
                    operators_detail[op_key]["status"] = "failed"
                    raise DataFlowEngineError(
                        f"Failed to initialize Operator: {op_name}",
                        context={
                            "operator": op_name,
                            "operator_index": op_idx,
                            "init_params": {k: str(v)[:50] for k, v in init_params.items()} if 'init_params' in locals() else None
                        },
                        original_error=e
                    )
            
            # Step 3: 执行所有 Operators（图驱动拓扑序执行）
            add_log("run", f"[{datetime.now().isoformat()}] Step 3: Executing {len(run_op)} operators...")
            logger.info(f"Executing {len(run_op)} operators...")

            from app.services.node_io import node_input_file, build_node_storage, node_output_file
            from app.core.config import settings as _settings

            _dataset_root = os.path.abspath(dataset['root'])
            _dataset_base_dir = os.path.dirname(_dataset_root)
            # Infer media fields (checked once, cheaply)
            try:
                _sample_records = container.dataset_registry.preview(input_dataset_id, 10) or []
                from app.services import media_assets as _ma
                _media_fields = [col for col, mod in _ma.infer_field_modalities(_sample_records).items() if mod in _ma.MEDIA_MODALITIES]
            except Exception:
                _media_fields = []

            _done_outputs: Dict[str, str] = {}  # node_id -> absolute output file
            execution_results = []
            _exec_order = list(_graph.order) if _graph.valid else [f"op_{i}" for i in range(len(run_op))]
            for step_idx, node_id in enumerate(_exec_order):
                operator, run_params, op_name, op_key = _node_run_map[node_id]
                try:
                    _node = _graph.nodes.get(node_id) if _graph.valid else None
                    _node_id = node_id
                    operators_detail[op_key]["node_id"] = node_id
                    op_index = _node.index if _node else step_idx

                    # Resolve input file and build per-node storage
                    _input_file, _merge_logs = node_input_file(
                        _graph if _graph.valid else _graph,
                        _node if _node else type('N', (), {'preds': [], 'id': _node_id, 'merge_key': None})(),
                        _dataset_root,
                        _done_outputs,
                        _settings.CACHE_DIR,
                        task_id,
                        _media_fields,
                        _dataset_base_dir,
                    )
                    for _ml in _merge_logs:
                        add_log("run", _ml, op_key)
                        logger.info(_ml)
                    operators_detail[op_key]["input_file"] = _input_file
                    from app.services.node_io import count_jsonl_rows, skip_empty_input
                    if skip_empty_input(_input_file, _settings.CACHE_DIR, task_id, _node_id, operators_detail[op_key]):
                        _done_outputs[_node_id] = operators_detail[op_key]["output_file"]
                        add_log("run", f"Skipping {op_name}: input has 0 rows (filtered out upstream)", op_key)
                        logger.info(f"Skipping {op_name} ({_node_id}): empty input")
                        continue
                    _node_storage = build_node_storage(_input_file, _settings.CACHE_DIR, task_id, _node_id, type(operator).__module__)
                    run_params["storage"] = _node_storage.step()
                    add_log("run", f"[{datetime.now().isoformat()}] [{step_idx+1}/{len(run_op)}] Running operator: {op_name}", op_key)
                    logger.info(f"[{step_idx+1}/{len(run_op)}] Running {op_name}")
                    logger.debug(f"Run params: {list(run_params.keys())}")
                    
                    # ✅ 更新算子粒度状态：开始执行
                    operators_detail[op_key]["status"] = "running"
                    operators_detail[op_key]["started_at"] = datetime.now().isoformat()
                    
                    # ✅ 实时更新状态到文件
                    update_execution_status("running", {
                        "operators_detail": operators_detail,
                        "operator_logs": operator_logs # Sync logs to file
                    })
                    
                    api_pipeline_path = os.path.join(settings.DATAFLOW_CORE_DIR, "api_pipelines")
                    _previous_cwd = os.getcwd()
                    try:
                        os.chdir(api_pipeline_path)
                        # ✅ 捕获 stdout/stderr
                        f_stdout = io.StringIO()
                        f_stderr = io.StringIO()

                        try:
                            with redirect_stdout(f_stdout), redirect_stderr(f_stderr):
                                from app.services.operator_call import call_operator_run
                                call_operator_run(operator, **run_params)
                        finally:
                            stdout_str = f_stdout.getvalue()
                            stderr_str = f_stderr.getvalue()

                            if stdout_str:
                                for line in stdout_str.splitlines():
                                    if line.strip():
                                        add_log("run", f"[STDOUT] {line}", op_key)
                            if stderr_str:
                                for line in stderr_str.splitlines():
                                    if line.strip():
                                        add_log("run", f"[STDERR] {line}", op_key)
                    finally:
                        os.chdir(_previous_cwd)
                    
                    # ✅ 获取处理后的数据量
                    # 尝试从 output file 获取
                    sample_count = 0
                    storage_obj = run_params.get("storage")
                    
                    if storage_obj:
                         f_path = None
                         # 尝试使用 _get_cache_file_path 推断输出文件路径
                         if hasattr(storage_obj, "_get_cache_file_path") and hasattr(storage_obj, "operator_step"):
                             try:
                                 # operator_step 是输入 step，输出在 step + 1
                                 f_path = storage_obj._get_cache_file_path(storage_obj.operator_step + 1)
                             except Exception:
                                 pass
                         
                         if f_path and os.path.exists(f_path):
                             try:
                                 with open(f_path, 'r', encoding='utf-8') as f:
                                     sample_count = sum(1 for _line in f if _line.strip())
                             except Exception as e:
                                 logger.warning(f"Failed to count lines in {f_path}: {e}")
                                 add_log("run", f"WARN: Failed to read output file: {e}", op_key)
                    
                    operators_detail[op_key]["sample_count"] = sample_count
                    operators_detail[op_key]["node_id"] = _node_id
                    try:
                        operators_detail[op_key]["output_file"] = node_output_file(_settings.CACHE_DIR, task_id, _node_id)
                        _done_outputs[_node_id] = operators_detail[op_key]["output_file"]
                        _input_count = count_jsonl_rows(_input_file)
                        operators_detail[op_key]["input_count"] = _input_count
                        if _input_count:
                            operators_detail[op_key]["conversion_rate"] = round(sample_count / _input_count, 4)
                    except Exception as _e:
                        logger.warning(f"Failed to record node output metadata: {_e}")
                    add_log("run", f"Processed {sample_count} samples", op_key)

                    add_log("run", f"[{datetime.now().isoformat()}] [{step_idx+1}/{len(run_op)}] {op_name} completed successfully", op_key)
                    logger.info(f"[{step_idx+1}/{len(run_op)}] {op_name} completed")
                    
                    # ✅ 更新算子粒度状态：执行完成
                    operators_detail[op_key]["status"] = "completed"
                    operators_detail[op_key]["completed_at"] = datetime.now().isoformat()
                    update_execution_status("running", {
                        "operators_detail": operators_detail,
                        "operator_logs": operator_logs
                    })

                    
                    # ✅ 记录缓存文件信息
                    from app.core.config import settings
                    cache_file = os.path.join(settings.CACHE_DIR, f"dataflow_cache_step_{op_index}.jsonl")
                    cache_file_exists = os.path.exists(cache_file)
                    logger.info(f"[Pipeline] Operator {op_name} completed, cache_file: {cache_file}, exists: {cache_file_exists}")
                    if cache_file_exists:
                        try:
                            with open(cache_file, "r", encoding="utf-8") as f:
                                line_count = sum(1 for _ in f)
                            logger.info(f"[Pipeline] Cache file {cache_file} contains {line_count} lines")
                        except Exception as e:
                            logger.error(f"[Pipeline] Failed to read cache file: {e}")
                    
                    
                    execution_results.append({
                        "operator": op_name,
                        "status": "completed",
                        "index": op_index
                    })
                    
                except Exception as e:
                    operators_detail[op_key]["status"] = "failed"
                    operators_detail[op_key]["error"] = str(e)
                    storage_obj = run_params.get("storage")
                    available_columns = []
                    try:
                        if storage_obj and hasattr(storage_obj, "get_keys_from_dataframe"):
                            available_columns = list(storage_obj.get_keys_from_dataframe() or [])
                    except Exception as inspect_exc:
                        logger.warning(f"Failed to inspect available columns after operator error: {inspect_exc}")
                    update_execution_status("failed", {
                        "operators_detail": operators_detail,
                        "operator_logs": operator_logs
                    })
                    operators_detail[op_key]["available_columns"] = available_columns

                    raise DataFlowEngineError(
                        f"执行Operator失败: {op_name}",
                        context={
                            "operator": op_name,
                            "operator_index": op_index,
                            "node_id": node_id,
                            "total_operators": len(run_op),
                            "run_params": {k: str(v)[:50] for k, v in run_params.items() if k != "storage"},
                            "available_columns": available_columns,
                        },
                        original_error=e
                    )
            # os.chdir(settings.BASE_DIR)
            # 成功完成
            completed_at = datetime.now().isoformat()
            add_log("global", f"[{completed_at}] Pipeline execution completed successfully")
            logger.info(f"Pipeline execution completed successfully: {task_id}")
            
            output["operators_executed"] = len(run_op)
            output["operators_detail"] = operators_detail
            output["operator_logs"] = operator_logs
            output["execution_results"] = execution_results
            output["success"] = True
            
            return {
                "task_id": task_id,
                "status": "completed",
                "output": output,
                "logs": logs,
                "operator_logs": operator_logs, # Return structured logs
                "started_at": started_at,
                "completed_at": completed_at
            }
            
        except DataFlowEngineError as e:
            completed_at = datetime.now().isoformat()
            error_log = f"[{completed_at}] ERROR: {e.message}"
            error_op_name = e.context.get("operator")
            # Try to find the op_key if possible, or just log generally
            
            if error_op_name:
                # Find matching key in operators_detail or iterate
                target_key = None
                for k, v in operators_detail.items():
                    if v["name"] == error_op_name and (e.context.get("operator_index") is None or v.get("index") == e.context["operator_index"]):
                        target_key = k
                        break
                
                if target_key:
                    add_log("run", f"[{completed_at}] ERROR: {e.message}", target_key)
                    operators_detail[target_key]["status"] = "failed"
                    operators_detail[target_key]["error"] = str(e.original_error) if e.original_error else e.message
            
            logs.append(error_log)
            
            logger.error(f"Pipeline execution failed: {e.message}")
            logger.error(f"Context: {e.context}")
            
            # 返回失败结果
            output["error"] = e.message
            output["error_context"] = e.context
            output["original_error"] = str(e.original_error) if e.original_error else None
            output["operators_detail"] = operators_detail

            
            return {
                "task_id": task_id,
                "status": "failed",
                "output": output,
                "logs": logs,
                "operator_logs": operator_logs,
                "started_at": started_at,
                "completed_at": completed_at
            }
        
        except Exception as e:
            completed_at = datetime.now().isoformat()
            error_log = f"[{completed_at}] ERROR: Unexpected error - {str(e)}"
            logs.append(error_log)
            
            logger.error(f"Unexpected error during pipeline execution: {e}")
            logger.error(traceback.format_exc())
            
            # 返回失败结果
            output["error"] = "Pipeline执行过程中发生未预期的错误"
            output["error_message"] = str(e)
            output["operators_detail"] = operators_detail
            
            return {
                "task_id": task_id,
                "status": "failed",
                "output": output,
                "logs": logs,
                "started_at": started_at,
                "completed_at": completed_at
            }
            
dataflow_engine = DataFlowEngine()

