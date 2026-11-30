from app.core.logger_setup import get_logger
from dataflow.serving import APILLMServing_request
from dataflow.utils.text2sql.database_manager import DatabaseManager
from dataflow.utils.storage import FileStorage
from dataflow.pipeline import PipelineABC
from dataflow.utils.registry import PROMPT_REGISTRY, OPERATOR_REGISTRY
import ray
from typing import Dict, Any, Optional, List
from app.core.config import settings
import asyncio
import json
import inspect
import os
from datetime import datetime
import traceback
import io
import sys
import re
import time
from contextlib import redirect_stdout, redirect_stderr

from app.services.param_coercion import coerce_param_value
from app.services.pipeline_compile_check import compile_check

logger = get_logger(__name__)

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

class LogStream(io.StringIO):
    """
    Custom stream to capture stdout/stderr in real-time, 
    parse progress bars, and update execution status.
    """
    def __init__(self, op_key: str, operators_detail: Dict, operator_logs: Dict, update_func: callable, add_log_func: callable):
        super().__init__()
        self.op_key = op_key
        self.operators_detail = operators_detail
        self.operator_logs = operator_logs
        self.update_func = update_func
        self.add_log_func = add_log_func
        
        self.last_update_time = 0
        self.update_interval = 0.5 # Update at most every 0.5s
        
        # Regex reusing from parse_and_clean_logs, but adaptable for fragments
        self.progress_pattern = re.compile(r'(\d+%\|)|(it/s)|(s/it)')
        self.percentage_pattern = re.compile(r'(\d+(?:\.\d+)?)%')
        
    def write(self, s: str):
        # Write to internal buffer (standard StringIO behavior)
        super().write(s)
        
        if "\r" in s or self.progress_pattern.search(s):
            self._process_progress(s)
            
    def _process_progress(self, text: str): 
        match = self.percentage_pattern.search(text)
        if match:
            try:
                pct = float(match.group(1))
                # Update in-memory dict
                self.operators_detail[self.op_key]["progress_percentage"] = pct
                
                # Also try to capture the full progress line for "progress" field
                # If text contains "it/s" or "|", use it as description
                if "|" in text:
                   # Clean up CRs for clean storage
                   clean_text = text.replace('\r', '').strip()
                   if clean_text:
                       self.operators_detail[self.op_key]["progress"] = clean_text[-100:] # Keep last 100 chars to avoid huge strings
                
                # Throttle disk updates
                now = time.time()
                if now - self.last_update_time > self.update_interval:
                    self.update_func("running", {
                        "operators_detail": self.operators_detail,
                        "operators_detail": self.operators_detail
                    })
                    self.last_update_time = now
            except ValueError:
                pass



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


def parse_and_clean_logs(log_content: str) -> tuple[List[str], Optional[str], Optional[float]]:
    """
    Parse logs to extract last progress bar and remove repetitive progress lines.
    Returns: (cleaned_log_lines, last_progress_info, last_percentage)
    """
    if not log_content:
        return [], None, None
        
    lines = log_content.splitlines()
    cleaned_lines = []
    last_progress = None
    last_percentage = None
    
    # Regex for typical progress bars (including tqdm):
    # Matches lines with percentage start OR rate info, usually containing a pipe
    progress_pattern = re.compile(r'(\d+%\|)|(it/s)|(s/it)')
    # Regex to extract numeric percentage (e.g., 45% or 45.5%)
    percentage_pattern = re.compile(r'(\d+(?:\.\d+)?)%')
    
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
            
        # Heuristic: line contains progress indicators AND a pipe (common in tqdm)
        if progress_pattern.search(stripped) and "|" in stripped:
            last_progress = stripped
            # Try extract percentage
            match = percentage_pattern.search(stripped)
            if match:
                try:
                    last_percentage = float(match.group(1))
                except ValueError:
                    pass
        else:
            cleaned_lines.append(line)
            
    return cleaned_lines, last_progress, last_percentage


def dataflow_pipeline_execute(pipeline_config: Dict[str, Any], dataflow_runtime: Dict[str, Any], task_id: str, execution_path: str):
    """
    Execute a DataFlow pipeline
    
    Args:
        pipeline_config: Pipeline configuration
        dataflow_runtime: DataFlow runtime configuration
        task_id: Execution ID
        execution_path: Execution path
    """
    started_at = datetime.now().isoformat()
    logs: List[str] = []
    output: Dict[str, Any] = {}
    global settings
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
        ts_msg = message
        logs.append(ts_msg)
        
        # 如果是具体的算子，记录到 operator_logs
        if op_name != "__pipeline__":
            operator_logs.setdefault(op_name, []).append(ts_msg)
    
    logger.success(f"Input dataflow runtime: {dataflow_runtime}")
    
    
    add_log("global", f"[{started_at}] Starting pipeline execution: {task_id}")
    logs.append(f"[{started_at}] Starting pipeline execution: {task_id}")
    logger.info(f"Starting pipeline execution: {task_id}")
    try:
        # Step 1: 初始化 Storage
        add_log("init", f"[{datetime.now().isoformat()}] Step 1: Initializing storage...")
        logs.append(f"[{datetime.now().isoformat()}] Step 1: Initializing storage...")
        logger.info(f"Step 1: Initializing storage...")
        try:    
            storage = FileStorage(
                first_entry_file_name=dataflow_runtime['storage']['first_entry_file_name'],
                cache_path=dataflow_runtime['storage']['cache_path'],
                file_name_prefix=dataflow_runtime['storage']['file_name_prefix'],
                cache_type=dataflow_runtime['storage']['cache_type'],
            )
            add_log("init", f"Storage initialized with dataset: {dataflow_runtime['storage']['first_entry_file_name']}")
            logs.append(f"[{datetime.now().isoformat()}] Storage initialized with dataset: {dataflow_runtime['storage']['first_entry_file_name']}")
            logger.info(f"Storage initialized with dataset: {dataflow_runtime['storage']['first_entry_file_name']}")
            
        except Exception as e:
            raise Exception(f"Failed to initialize storage: {e}")
        
        # Step 2: 初始化所有 Operators
        add_log("init", f"[{datetime.now().isoformat()}] Step 2: Initializing operators...")
        logs.append(f"[{datetime.now().isoformat()}] Step 2: Initializing operators...")
        logger.info(f"Step 2: Initializing operators...")
        
        serving_instance_map: Dict[str, Any] = {}
        embedding_serving_instance_map: Dict[str, Any] = {}
        db_manager_instance_map: Dict[Any, DatabaseManager] = {}
        run_op = []
        _node_run_map: Dict[str, tuple] = {}  # node_id → (operator, run_params, op_name, op_key)
        operators = pipeline_config.get("operators", [])
        
        add_log("init", f"[{datetime.now().isoformat()}] Found {len(operators)} operators to initialize")
        logs.append(f"[{datetime.now().isoformat()}] Found {len(operators)} operators to initialize")
        logger.info(f"Initializing {len(operators)} operators...")
        OPERATOR_REGISTRY._get_all()
        from app.services.execution_graph import build_graph
        _graph = build_graph(pipeline_config)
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
                operator_cls = OPERATOR_REGISTRY.get(operator_cls_name)
                if not operator_cls:
                    raise DataFlowEngineError(
                        f"Operator class not found: {operator_cls_name}",
                        context={"operator": op_name, "operator_index": op_idx}
                    )
                init_sig = inspect.signature(getattr(operator_cls, "__init__", lambda: None))
                run_sig = inspect.signature(getattr(operator_cls, "run", lambda: None))
                # 该算子的 run() 是否接受 **kwargs（VAR_KEYWORD）。若不接受，
                # 则任何不在签名里的 run 参数都会导致 run(**run_params) 抛
                # "unexpected keyword argument"。Agent 有时会把 serving_name /
                # system_prompt / user_prompt 之类塞进 run 里（它们其实属于 init
                # 或根本不存在），这里直接跳过并记日志，避免整条 pipeline 崩掉。
                run_accepts_kwargs = any(
                    p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in run_sig.parameters.values()
                )

                # 处理 init 参数
                for param in op.get("params", {}).get("init", []):
                    param_name = param.get("name")
                    param_value = param.get("value")
                    default_value = param.get("default_value")
                    # 若前端/agent 把某个 init 参数存成了 None，但算子 __init__ 对
                    # 该参数有非 None 默认值（如 user_prompt=""），不要用 None 覆盖，
                    # 否则算子内部像 `self.user_prompt + str(x)` 会抛
                    # "unsupported operand type(s) for +: 'NoneType' and 'str'"。
                    # 让算子用自己的默认值即可。（llm_serving 等有专门分支，不受影响）
                    if (
                        param_value is None
                        and param_name not in ("llm_serving", "embedding_serving",
                                               "process_fn", "filter_rules")
                        and param_name in init_sig.parameters
                        and init_sig.parameters[param_name].default
                            not in (None, inspect.Parameter.empty)
                    ):
                        logger.info(
                            f"Operator {op_name}: init param '{param_name}' is None; "
                            f"keeping operator default "
                            f"{init_sig.parameters[param_name].default!r}"
                        )
                        continue
                    try:
                        if param_name == "llm_serving":
                            serving_id = param_value
                            logger.info(f"Operator {op_name}: initializing serving {serving_id}")
                            add_log("init", f"[{datetime.now().isoformat()}]   - Initializing LLM serving: {serving_id}", op_key)
                            if serving_id not in serving_instance_map:
                                serving_info = dataflow_runtime['serving_map'][serving_id]
                                params_dict = {}
                                if serving_info['cls_name'] == 'APILLMServing_request':
                                    api_key_val = None
                                    # Use the serving_id from serving_info (set by _get method)
                                    actual_serving_id = serving_info.get('id', serving_id)
                                    key_name_var = f"DF_API_KEY_{actual_serving_id}"
                                    
                                    # First pass: find values
                                    for params in serving_info['params']:
                                        # Check 'value' first, then fallback to 'default_value'
                                        current_val = params.get('value') if params.get('value') is not None else params.get('default_value')
                                        
                                        if params['name'] == 'api_key':
                                            api_key_val = current_val
                                        elif params['name'] == 'key_name_of_api_key':
                                            key_name_var = current_val
                                            params['value'] = key_name_var
                                        
                                    # Build params dict for init
                                    for params in serving_info['params']:
                                        if params['name'] != 'api_key':
                                            params_dict[params['name']] = params.get('value') if params.get('value') is not None else params.get('default_value')
                                    
                                    logger.info(f"Initializing serving with params: {params_dict}")
                                    os.environ[key_name_var] = api_key_val
                                    logger.info(f"Environment variable {key_name_var} set to {api_key_val}")
                                    serving_instance = APILLMServing_request(**params_dict)
                                else:
                                    raise DataFlowEngineError(f"Unsupported serving class: {serving_info['cls_name']}")
                                serving_instance_map[serving_id] = serving_instance
                            param_value = serving_instance_map[serving_id]

                        elif param_name == "embedding_serving":
                            serving_id = param_value
                            logger.info(f"Operator {op_name}: initializing embedding serving {serving_id}")
                            add_log("init", f"[{datetime.now().isoformat()}]   - Initializing embedding serving: {serving_id}", op_name)
                            logs.append(f"[{datetime.now().isoformat()}]   - Initializing embedding serving: {serving_id}")
                            if serving_id not in embedding_serving_instance_map:
                                serving_info = dataflow_runtime['embedding_serving_map'][serving_id]
                                params_dict = {}
                                if serving_info['cls_name'] == 'APILLMServing_request':
                                    api_key_val = None
                                    # Use the serving_id from serving_info (set by _get method)
                                    actual_serving_id = serving_info.get('id', serving_id)
                                    key_name_var = f"DF_API_KEY_{actual_serving_id}"
                                    
                                    # First pass: find values
                                    for params in serving_info['params']:
                                        # Check 'value' first, then fallback to 'default_value'
                                        current_val = params.get('value') if params.get('value') is not None else params.get('default_value')
                                        
                                        if params['name'] == 'api_key':
                                            api_key_val = current_val
                                        elif params['name'] == 'key_name_of_api_key':
                                            key_name_var = current_val
                                            params['value'] = key_name_var
                                        
                                    # Build params dict for init
                                    for params in serving_info['params']:
                                        if params['name'] != 'api_key':
                                            params_dict[params['name']] = params.get('value') if params.get('value') is not None else params.get('default_value')
                                    
                                    logger.info(f"Initializing serving with params: {params_dict}")
                                    os.environ[key_name_var] = api_key_val
                                    logger.info(f"Environment variable {key_name_var} set to {api_key_val}")
                                    serving_instance = APILLMServing_request(**params_dict)
                                else:
                                    raise DataFlowEngineError(f"Unsupported serving class: {serving_info['cls_name']}")
                                embedding_serving_instance_map[serving_id] = serving_instance
                            param_value = embedding_serving_instance_map[serving_id]

                        elif param_name == "database_manager":
                            dm_val = param_value
                            if isinstance(dm_val, list) or dm_val is None:
                                cache_key = tuple(dm_val) if isinstance(dm_val, list) else None
                                if cache_key not in db_manager_instance_map:
                                    BASE_DIR: str = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                                    SQLITE_DB_DIR: str = os.path.join(BASE_DIR, "data", "text2sql_dbs") # where sqlite database files are stored
                                    mgr = DatabaseManager(db_type="sqlite", config={"root_path": SQLITE_DB_DIR})
                                    if dm_val is not None:
                                        allow = set(dm_val)
                                        mgr.databases = {db_id: info for db_id, info in mgr.databases.items() if db_id in allow}
                                    db_manager_instance_map[cache_key] = mgr
                                param_value = db_manager_instance_map[cache_key]
                            else:
                                db_manager_id = dm_val
                                if db_manager_id not in db_manager_instance_map:
                                    db_manager_info = dataflow_runtime['db_manager_map'][db_manager_id]
                                    db_type = db_manager_info.get("db_type") or "sqlite"
                                    config = db_manager_info.get("config")

                                    if config is None:
                                        if db_type == "sqlite":
                                            BASE_DIR: str = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                                            SQLITE_DB_DIR: str = os.path.join(BASE_DIR, "data", "text2sql_dbs") # where sqlite database files are stored
                                            config = {"root_path": SQLITE_DB_DIR}
                                        else:
                                            raise KeyError("config")

                                    db_manager_instance = DatabaseManager(db_type=db_type, config=config)
                                    selected = db_manager_info.get("selected_db_ids") or []
                                    db_manager_instance.databases = {
                                        db_id: info for db_id, info in db_manager_instance.databases.items() if db_id in selected
                                    }
                                    db_manager_instance_map[db_manager_id] = db_manager_instance
                                param_value = db_manager_instance_map[db_manager_id]
                        
                        elif param_name == "prompt_template":
                            if isinstance(param_value, str):
                                prompt_cls_name = extract_class_name(param_value)
                                add_log("init", f"[{datetime.now().isoformat()}]   - Loading prompt template: {prompt_cls_name}", op_key)
                                prompt_cls = PROMPT_REGISTRY.get(prompt_cls_name)
                                if not prompt_cls:
                                    raise DataFlowEngineError(
                                        f"Prompt class not found: {prompt_cls_name}",
                                        context={"operator": op_name, "param": param_name}
                                    )
                                param_value = prompt_cls()
                            elif isinstance(param_value, dict):
                                prompt_cls_name = extract_class_name(param_value.get("cls_name", "FormatStrPrompt"))
                                add_log("init", f"[{datetime.now().isoformat()}]   - Loading prompt template: {prompt_cls_name} (dict-form)", op_key)
                                prompt_cls = PROMPT_REGISTRY.get(prompt_cls_name)
                                if not prompt_cls:
                                    raise DataFlowEngineError(
                                        f"Prompt class not found: {prompt_cls_name}",
                                        context={"operator": op_name, "param": param_name}
                                    )
                                if "params" in param_value:
                                    param_dict = {}
                                    for p in param_value["params"]:
                                        param_dict[p["name"]] = p.get("value") if p.get("value") is not None else p.get("default_value")
                                else:
                                    param_dict = {k: v for k, v in param_value.items() if k != "cls_name"}
                                param_value = prompt_cls(**param_dict)
                        elif param_name in ("process_fn", "filter_rules"):
                            if isinstance(param_value, list):
                                compiled = []
                                for item in param_value:
                                    if isinstance(item, str) and ("lambda " in item or "def " in item):
                                        compiled.append(eval(item))  # noqa: S307
                                    elif callable(item):
                                        compiled.append(item)
                                    else:
                                        compiled.append(item)
                                param_value = compiled
                                add_log("init", f"[{datetime.now().isoformat()}]   - Compiled {len(compiled)} code-string(s) for {param_name}", op_key)
                        else:
                            ann = init_sig.parameters.get(param_name).annotation if param_name in init_sig.parameters else inspect.Parameter.empty
                            param_value = coerce_param_value(param_value, annotation=ann, default_value=default_value)

                        # 若强制类型转换后得到 None（例如空字符串被 normalize 成
                        # None），但算子对该参数有非 None 默认值，则不要用 None
                        # 覆盖算子默认值，避免算子内部 `None + str` 之类崩溃。
                        if (
                            param_value is None
                            and param_name in init_sig.parameters
                            and init_sig.parameters[param_name].default
                                not in (None, inspect.Parameter.empty)
                        ):
                            logger.info(
                                f"Operator {op_name}: init param '{param_name}' resolved to "
                                f"None; keeping operator default "
                                f"{init_sig.parameters[param_name].default!r}"
                            )
                            continue

                        init_params[param_name] = param_value
                        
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
                
                # 处理 run 参数
                for param in op.get("params", {}).get("run", []):
                    param_name = param.get("name")
                    param_value = param.get("value")
                    default_value = param.get("default_value")
                    if param.get('kind') == "VAR_KEYWORD" and param_value is None:
                        continue
                    if param.get('kind') == "VAR_KEYWORD":
                        for item in param_value:
                            item_name = item.get("name")
                            item_val = item.get("value") if item.get("value") is not None else item.get("default_value")
                            item_default = item.get("default_value")
                            run_params[item_name] = coerce_param_value(item_val, annotation=inspect.Parameter.empty, default_value=item_default)
                    else:
                        # 跳过签名里不存在、且 run() 又不吃 **kwargs 的多余参数，
                        # 否则 operator.run(**run_params) 会因未知关键字参数直接失败。
                        if param_name not in run_sig.parameters and not run_accepts_kwargs:
                            logger.warning(
                                f"Operator {op_name}: dropping unknown run param "
                                f"'{param_name}' (not in run() signature)"
                            )
                            continue
                        ann = run_sig.parameters.get(param_name).annotation if param_name in run_sig.parameters else inspect.Parameter.empty
                        run_params[param_name] = coerce_param_value(param_value, annotation=ann, default_value=default_value)
                
                # 实例化 Operator
                operator_instance = operator_cls(**init_params)
                run_op.append((operator_instance, run_params, op_name, op_key))
                _node = _graph.by_index(op_idx) if _graph.valid else None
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

        # ── compile key 预检 ────────────────────────────────────────────
        # 用已实例化的算子 + storage 跑一遍 DataFlow 官方的 compile() key 校验
        # （与手写 pipeline 调 pipeline.compile() 完全等价）。任何算子的
        # input_* key 若不在「数据集列 + 上游 output_* 产出」的累积集合里，就在
        # 真正执行前拦下，给出精确的 key 错误——保证「能跑通的才跑」，而不是
        # 跑到某个算子中途才崩。compile 只登记 key 图、不会真正执行算子/调 LLM。
        try:
            compile_result = compile_check(run_op, storage, graph=_graph)
        except Exception as _ce:
            # 兜底:预检自身不该成为新的失败点
            logger.warning(f"[compile] pre-check raised, skipping: {_ce!r}", exc_info=True)
            compile_result = {"ok": True, "skipped": True, "detail": str(_ce), "errors": []}

        if compile_result.get("skipped"):
            add_log("init", f"[{datetime.now().isoformat()}] [compile] key check skipped: {compile_result.get('detail','')}")
            logger.warning(f"[compile] key check skipped: {compile_result.get('detail','')}")
        elif not compile_result["ok"]:
            detail = compile_result.get("detail", "key matching error")
            add_log("init", f"[{datetime.now().isoformat()}] [compile] key 校验未通过，已在执行前中止:\n{detail}")
            logger.error(f"[compile] key check FAILED, aborting before run:\n{detail}")
            raise DataFlowEngineError(
                "Pipeline key 校验未通过（compile）——上游算子的 output key 与下游 input key 不匹配，已在执行前中止。",
                context={
                    "compile_errors": compile_result.get("errors", []),
                    "detail": detail,
                },
            )
        else:
            add_log("init", f"[{datetime.now().isoformat()}] [compile] key check passed")
            logger.info("[compile] key check passed")

        add_log("run", f"[{datetime.now().isoformat()}] Step 3: Executing {len(run_op)} operators...")
        logger.info(f"Executing {len(run_op)} operators...")

        from app.services.node_io import node_input_file, build_node_storage, node_output_file

        _dataset_root = os.path.abspath(dataflow_runtime['storage']['first_entry_file_name'])
        _dataset_base_dir = os.path.dirname(_dataset_root)
        try:
            from app.services import media_assets as _ma
            import json as _json
            _sample_recs = []
            with open(_dataset_root, encoding='utf-8') as _f:
                for _line in _f:
                    if len(_sample_recs) >= 10: break
                    if _line.strip():
                        _sample_recs.append(_json.loads(_line))
            _media_fields = [col for col, mod in _ma.infer_field_modalities(_sample_recs).items() if mod in _ma.MEDIA_MODALITIES]
        except Exception:
            _media_fields = []

        _done_outputs: Dict[str, str] = {}
        execution_results = []
        _exec_order = list(_graph.order) if _graph.valid else [f"op_{i}" for i in range(len(run_op))]
        for step_idx, node_id in enumerate(_exec_order):
            operator, run_params, op_name, op_key = _node_run_map[node_id]
            try:
                _node = _graph.nodes.get(node_id) if _graph.valid else None
                _node_id = node_id
                operators_detail[op_key]["node_id"] = node_id
                op_index = _node.index if _node else step_idx

                _input_file, _merge_logs = node_input_file(
                    _graph if _graph.valid else _graph,
                    _node if _node else type('N', (), {'preds': [], 'id': _node_id, 'merge_key': None})(),
                    _dataset_root,
                    _done_outputs,
                    settings.CACHE_DIR,
                    task_id,
                    _media_fields,
                    _dataset_base_dir,
                )
                for _ml in _merge_logs:
                    add_log("run", _ml, op_key)
                    logger.info(_ml)
                operators_detail[op_key]["input_file"] = _input_file
                _node_storage = build_node_storage(_input_file, settings.CACHE_DIR, task_id, _node_id)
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
                    "operator_logs": operator_logs
                })
                
                api_pipeline_path = os.path.join(settings.DATAFLOW_CORE_DIR, "api_pipelines")
                print(api_pipeline_path)
                _previous_cwd = os.getcwd()
                try:
                    os.chdir(api_pipeline_path)

                    # ✅ 捕获 stdout/stderr
                    # 使用自定义 LogStream 以支持实时进度捕获
                    f_stdout = LogStream(op_key, operators_detail, operator_logs, update_execution_status, add_log)
                    f_stderr = LogStream(op_key, operators_detail, operator_logs, update_execution_status, add_log)

                    try:
                        with redirect_stdout(f_stdout), redirect_stderr(f_stderr):
                            operator.run(**run_params)
                    finally:
                        stdout_str = f_stdout.getvalue()
                        stderr_str = f_stderr.getvalue()

                        last_progress_info = None

                        if stdout_str:
                            cleaned_stdout, p_out, pct_out = parse_and_clean_logs(stdout_str)
                            if p_out:
                                last_progress_info = p_out
                                if pct_out is not None:
                                    operators_detail[op_key]["progress_percentage"] = pct_out
                            for line in cleaned_stdout:
                                add_log("run", f"[STDOUT] {line}", op_key)

                        if stderr_str:
                            cleaned_stderr, p_err, pct_err = parse_and_clean_logs(stderr_str)
                            if p_err:
                                last_progress_info = p_err
                                if pct_err is not None:
                                    operators_detail[op_key]["progress_percentage"] = pct_err
                            for line in cleaned_stderr:
                                add_log("run", f"[STDERR] {line}", op_key)

                        if last_progress_info:
                            operators_detail[op_key]["progress"] = last_progress_info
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
                                 sample_count = sum(1 for _ in f)
                         except Exception as e:
                             logger.warning(f"Failed to count lines in {f_path}: {e}")
                             add_log("run", f"WARN: Failed to read output file: {e}", op_key)
                
                operators_detail[op_key]["sample_count"] = sample_count
                operators_detail[op_key]["node_id"] = _node_id
                try:
                    operators_detail[op_key]["output_file"] = node_output_file(settings.CACHE_DIR, task_id, _node_id)
                    _done_outputs[_node_id] = operators_detail[op_key]["output_file"]
                    _input_count = sum(1 for _ in open(_input_file, encoding='utf-8')) if os.path.exists(_input_file) else 0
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
                
                # ✅ 实时更新状态到文件
                update_execution_status("running", {
                    "operators_detail": operators_detail,
                    "operator_logs": operator_logs
                })
                
                execution_results.append({
                    "operator": op_name,
                    "status": "completed",
                    "index": op_index
                })
                
            except Exception as e:
                operators_detail[op_key]["status"] = "failed"
                operators_detail[op_key]["error"] = str(e)
                # 记录真实异常的完整 traceback，否则只剩笼统的
                # "执行Operator失败: X"，无法定位根因（见 bug 诊断）。
                logger.error(
                    f"Operator {op_name} run failed with underlying error: {e!r}",
                    exc_info=True,
                )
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
    
class RayPipelineExecutor:
    """
    基于 Ray 的异步 Pipeline 执行器
    支持最大并行度为 1 的执行控制
    """
    
    def __init__(self, max_concurrency: int = 1):
        """
        初始化 Ray 执行器
        
        Args:
            max_concurrency: 最大并行度，默认为 1
        """
        self.max_concurrency = max_concurrency
        self._initialized = False
        self._semaphore = None
        self._task_refs: Dict[str, ray.ObjectRef] = {}
        logger.info(f"RayPipelineExecutor initialized with max_concurrency={max_concurrency}")
    
    def _ensure_initialized(self):
        """确保 Ray 已初始化"""
        if not self._initialized:
            if not ray.is_initialized():
                from app.core.config import settings
                
                # 获取项目根目录
                project_root = settings.BASE_DIR
                
                # 简化 Ray 初始化配置
                ray.init(
                    num_cpus=self.max_concurrency,
                    ignore_reinit_error=True,
                    log_to_driver=True,
                    logging_level="info"
                )
                logger.info("Ray initialized successfully")
                logger.info(f"Ray cluster resources: {ray.cluster_resources()}")
                logger.info(f"Ray working directory: {project_root}")
            self._initialized = True
    
    @staticmethod
    @ray.remote
    def _execute_pipeline_remote(
        pipeline_config: Dict[str, Any],
        dataflow_runtime: Dict[str, Any],
        task_id: str,
        pipeline_registry_path: str,
        pipeline_execution_path: str
    ) -> Dict[str, Any]:
        """
        Ray 远程执行函数
        在独立的 Ray worker 中执行 Pipeline
        
        Args:
            pipeline_config: Pipeline 配置
            dataflow_runtime: Dataflow 运行时
            task_id: 执行 ID
            pipeline_registry_path: Pipeline 注册表路径
            pipeline_execution_path: Pipeline 执行记录路径
        
        Returns:
            执行结果字典
        """
        # 立即输出日志，确认 Ray worker 启动
        print(f"[RAY WORKER] Starting execution: {task_id}")
        
        try:
            import json
            import os
            from datetime import datetime
            from app.core.logger_setup import get_logger
            from app.core.config import settings
            from app.services.dataflow_engine import DataFlowEngine
            from app.core.extension_loader import load_dataflow_extensions
            load_dataflow_extensions()

            # 设置环境变量，标识这是 Ray worker
            os.environ["RAY_WORKER"] = "1"
            
            logger = get_logger(__name__)
            logger.info(f"[Ray Worker] Starting pipeline execution: {task_id}")
            
            # 切换到正确的工作目录（与主进程一致）
            correct_dir = settings.BASE_DIR
            os.chdir(correct_dir)
            logger.info(f"[Ray Worker] Changed working directory to: {os.getcwd()}")
            
            logger.info(f"[Ray Worker] Starting pipeline execution: {task_id}")
            
            logger.info(f"[Ray Worker] Current working directory: {os.getcwd()}")
            logger.info(f"[Ray Worker] BASE_DIR: {settings.BASE_DIR}")
            logger.info(f"[Ray Worker] CACHE_DIR: {settings.CACHE_DIR}")
            logger.info(f"[Ray Worker] DATA_REGISTRY: {settings.DATA_REGISTRY}")
            logger.info(f"[Ray Worker] DATAFLOW_CORE_DIR: {settings.DATAFLOW_CORE_DIR}")
            logger.info(f"[Ray Worker] DATA_REGISTRY exists: {os.path.exists(settings.DATA_REGISTRY)}")
            logger.info(f"[Ray Worker] DATAFLOW_CORE_DIR exists: {os.path.exists(settings.DATAFLOW_CORE_DIR)}")
            logger.info(f"[Ray Worker] CACHE_DIR exists: {os.path.exists(settings.CACHE_DIR)}")
            
            # 列出当前目录下的文件
            try:
                logger.info(f"[Ray Worker] Files in current directory: {os.listdir('.')[:20]}")
                if os.path.exists('data'):
                    logger.info(f"[Ray Worker] Files in data directory: {os.listdir('data')[:20]}")
                if os.path.exists(settings.CACHE_DIR):
                    logger.info(f"[Ray Worker] Files in cache directory: {os.listdir(settings.CACHE_DIR)[:20]}")
                else:
                    logger.warning(f"[Ray Worker] Cache directory does not exist: {settings.CACHE_DIR}")
            except Exception as e:
                logger.error(f"[Ray Worker] Failed to list files: {e}")
                        
            # 检查数据集是否加载成功
            
            # 更新状态为 running
            try:
                with open(pipeline_execution_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if task_id in data.get("tasks", {}):
                    data["tasks"][task_id]["status"] = "running"
                    data["tasks"][task_id]["started_at"] = datetime.now().isoformat()
                    with open(pipeline_execution_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2)
            except Exception as e:
                logger.error(f"[Ray Worker] Failed to update execution status to running: {e}")
                        
            # 执行 Pipeline（传入 execution_path 以支持实时状态更新）
            result = dataflow_pipeline_execute(pipeline_config, dataflow_runtime, task_id, execution_path=pipeline_execution_path)
            
            # 更新执行记录
            try:
                with open(pipeline_execution_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if task_id in data.get("tasks", {}):
                    data["tasks"][task_id].update(result)
                    with open(pipeline_execution_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2)
            except Exception as e:
                logger.error(f"[Ray Worker] Failed to update execution result: {e}")
            
            logger.info(f"[Ray Worker] Pipeline execution completed: {task_id}")
            return result
            
        except Exception as e:
            import traceback
            logger.error(f"[Ray Worker] Pipeline execution failed: {e}")
            logger.error(traceback.format_exc())
            
            # 返回失败结果
            return {
                "task_id": task_id,
                "status": "failed",
                "output": {
                    "error": str(e),
                    "traceback": traceback.format_exc()
                },
                "logs": [f"ERROR: {str(e)}"],
                "started_at": datetime.now().isoformat(),
                "completed_at": datetime.now().isoformat()
            }
    
    async def submit_execution(
        self,
        pipeline_config: Dict[str, Any],
        dataflow_runtime: Dict[str, Any],
        task_id: str,
        pipeline_registry_path: str,
        pipeline_execution_path: str
    ) -> str:
        """
        提交 Pipeline 执行任务到 Ray
        
        Args:
            pipeline_config: Pipeline 配置
            task_id: 执行 ID
            pipeline_registry_path: Pipeline 注册表路径
            pipeline_execution_path: Pipeline 执行记录路径
        
        Returns:
            task_id
        """
        self._ensure_initialized()
        
        logger.info(f"Submitting pipeline execution to Ray: {task_id}")
        logger.info(f"Ray is initialized: {ray.is_initialized()}")
        
        # 提交远程任务
        try:
            future = self._execute_pipeline_remote.remote(
                pipeline_config,
                dataflow_runtime,
                task_id,
                pipeline_registry_path,
                pipeline_execution_path
            )
            
            # 保存任务引用，用于后续kill操作
            self._task_refs[task_id] = future
            
            logger.info(f"Pipeline execution submitted: {task_id}, future: {future}")
            logger.info(f"Ray cluster resources: {ray.cluster_resources()}")
            logger.info(f"Ray available resources: {ray.available_resources()}")
            
            # 异步接口，立即返回，不等待任务开始执行
            return task_id
            
        except Exception as e:
            logger.error(f"Failed to submit pipeline execution: {e}")
            import traceback
            logger.error(traceback.format_exc())
            raise
    
    async def get_execution_status(
        self,
        task_id: str,
        pipeline_execution_path: str
    ) -> Optional[Dict[str, Any]]:
        """
        获取执行状态
        
        Args:
            task_id: 执行 ID
            pipeline_execution_path: Pipeline 执行记录路径
        
        Returns:
            执行状态字典，如果不存在则返回 None
        """
        try:
            import json
            with open(pipeline_execution_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("tasks", {}).get(task_id)
        except Exception as e:
            logger.error(f"Failed to get execution status for {task_id}: {e}")
            return None
    
    def shutdown(self):
        """关闭 Ray"""
        if ray.is_initialized():
            ray.shutdown()
            self._initialized = False
            logger.info("Ray shutdown completed")

    def kill_execution(self, task_id: str) -> bool:
        """
        终止指定的 Pipeline 执行任务
        
        Args:
            task_id: 执行 ID
        
        Returns:
            是否成功终止
        """
        if task_id not in self._task_refs:
            logger.warning(f"Task {task_id} not found in tracked tasks")
            return False
        
        try:
            task_ref = self._task_refs[task_id]
            
            # force=True 确保即使任务已经在运行也会被强制终止
            # recursive=True 确保取消所有子任务
            ray.cancel(task_ref, force=True, recursive=True)
            
            # 从追踪字典中移除
            del self._task_refs[task_id]
            
            logger.info(f"Successfully cancelled task {task_id}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to cancel task {task_id}: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return False


# 创建全局 Ray 执行器实例
ray_executor = RayPipelineExecutor(max_concurrency=1)
