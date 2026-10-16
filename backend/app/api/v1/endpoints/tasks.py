from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from typing import List, Dict
from app.schemas.pipelines import (
    PipelineExecutionResult
)
from app.services.dataflow_engine import dataflow_engine
from app.core.container import container
from app.api.v1.envelope import ApiResponse
from app.api.v1.resp import ok
from app.api.v1.errors import *
from datetime import datetime
from app.core.logger_setup import get_logger
from app.services.task_outputs import resolve_output_file
import os

# 配置日志
logger = get_logger(__name__)

router = APIRouter(tags=["tasks"])


# CRUD操作API
@router.get("/executions", response_model=ApiResponse[List[PipelineExecutionResult]], operation_id="list_executions", summary="列出所有Pipeline执行记录")
def list_executions():
    try:
        executions = container.task_registry.list_executions()
        return ok(executions)
    except Exception as e:
        logger.error(f"Failed to list executions: {e}")
        raise HTTPException(500, f"Failed to list executions: {e}")

@router.get("/execution/{task_id}/status", response_model=ApiResponse[Dict], operation_id="get_execution_status", summary="查询Pipeline执行状态（算子粒度）")
def get_execution_status(task_id: str):
    """
    查询任务执行状态（包含算子粒度）
    
    Args:
        task_id: 任务 ID
    
    Returns:
        执行状态字典，包含每个算子的执行状态
    """
    try:
        logger.info(f"Request: GET /execution/{task_id}/status")
        
        status = container.task_registry.get_execution_status(task_id)
        if not status:
            raise HTTPException(404, f"Task with id {task_id} not found")
        
        return ok(status)
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get task status: {e}")
        raise HTTPException(500, f"Failed to get task status: {str(e)}")

@router.get("/execution/{task_id}/error_detail", response_model=ApiResponse[Dict], operation_id="get_execution_error_detail", summary="查询失败任务的详细错误信息，供 Agent 分析原因并修复 pipeline")
def get_execution_error_detail(task_id: str, input_sample_limit: int = 3):
    """
    获取失败任务的诊断信息，供 Agent 自愈流程使用。

    Args:
        task_id: 任务 ID
        input_sample_limit: 从失败算子的输入文件中读取的记录数（默认 3），用于判断是数据问题还是代码问题。

    Returns:
        {
            task_id, status,
            failed_operator: { node_id, name, index, error, error_context, available_columns, input_sample },
            pipeline_config,
            logs (最多 50 条全局日志)
        }

    注意：只在 status == 'failed' 时返回 failed_operator；其他状态下该字段为 null。
    """
    try:
        data = container.task_registry._read()
        execution_data = data.get("tasks", {}).get(task_id)
        if not execution_data:
            raise HTTPException(404, f"Task with id {task_id} not found")

        output = execution_data.get("output", {}) or {}
        status = execution_data.get("status", "unknown")
        operators_detail = output.get("operators_detail", {}) or {}

        failed_op = None
        if status == "failed":
            # Find the failed operator entry — may be in operators_detail or in output.error_context.
            failed_op_key = None
            failed_op_info = None
            for op_key, info in operators_detail.items():
                if info.get("status") == "failed":
                    failed_op_key = op_key
                    failed_op_info = info
                    break

            error = output.get("error")
            error_context = output.get("error_context", {}) or {}

            # If no operator-level failure was found, fall back to the pipeline-level error context.
            if not failed_op_key and error_context.get("operator"):
                for op_key, info in operators_detail.items():
                    if info.get("name") == error_context.get("operator"):
                        failed_op_key = op_key
                        failed_op_info = info
                        break

            available_columns = (failed_op_info or {}).get("available_columns") or error_context.get("available_columns", [])
            node_id = (failed_op_info or {}).get("node_id") or error_context.get("operator")
            op_name = (failed_op_info or {}).get("name") or error_context.get("operator")
            op_index = (failed_op_info or {}).get("index") or error_context.get("operator_index")

            # Try to read a small sample from the failing operator's input file.
            input_sample = []
            input_file = (failed_op_info or {}).get("input_file")
            if not input_file and node_id:
                # Fall back to trying to find it via task_outputs
                from app.core.config import settings
                from app.services.task_outputs import resolve_output_file
                _, _, prev_info = resolve_output_file(
                    settings.CACHE_DIR, task_id, output,
                    step=max((op_index or 1) - 1, 0) if op_index else None,
                    fallback_to_input=True,
                )
                if prev_info:
                    input_file = prev_info.get("output_file")
            if input_file and os.path.exists(input_file):
                import json as _json
                try:
                    with open(input_file, encoding="utf-8") as f:
                        for line in f:
                            if len(input_sample) >= input_sample_limit:
                                break
                            if line.strip():
                                input_sample.append(_json.loads(line))
                except Exception:
                    pass

            failed_op = {
                "op_key": failed_op_key,
                "node_id": node_id,
                "name": op_name,
                "index": op_index,
                "error": (failed_op_info or {}).get("error") or error,
                "error_context": error_context,
                "available_columns": available_columns,
                "input_sample": input_sample,
                "input_file": input_file,
            }

        return ok({
            "task_id": task_id,
            "status": status,
            "failed_operator": failed_op,
            "pipeline_config": execution_data.get("pipeline_config"),
            "logs": (execution_data.get("logs") or [])[-50:],
        })

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get error detail for task {task_id}: {e}")
        raise HTTPException(500, f"Failed to get error detail: {str(e)}")


@router.get("/execution/{task_id}/result", response_model=ApiResponse[Dict], operation_id="get_task_result", summary="查询任务执行结果")
def get_task_result(task_id: str, step: int = None, limit: int = 5, node: str = None):
    """
    查询任务执行结果

    Args:
        task_id: 任务 ID
        step: 步骤索引（可选，None 表示返回最后一个步骤的输出）
        limit: 返回的数据条数（默认5条）
        node: DAG 节点 ID（可选，优先于 step）

    Returns:
        执行结果字典
    """
    try:
        logger.info(f"Request: GET /execution/{task_id}/result, step={step}, node={node}, limit={limit}")

        result = container.task_registry.get_execution_result(task_id, step, limit, node=node)
        if not result:
            raise HTTPException(404, f"Task with id {task_id} not found")
        
        return ok(result)
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get task result: {e}")
        raise HTTPException(500, f"Failed to get task result: {str(e)}")


@router.get("/execution/{task_id}/log", response_model=ApiResponse[List[str]], operation_id="get_execution_log", summary="获取任务日志")
def get_execution_log(task_id: str, operator_name: str = Query(None, description="算子名称")):
    """
    获取任务日志
    
    Args:
        task_id: 任务 ID
        operator_name: 算子名称（可选，指定时返回该算子的日志）
    
    Returns:
        日志列表
    """
    try:
        logger.info(f"Request: GET /execution/{task_id}/log, operator_name={operator_name}")
        
        # 检查任务是否存在
        task = container.task_registry.get(task_id)
        if not task:
            raise HTTPException(404, f"Task with id {task_id} not found")

        logs = container.task_registry.get_execution_logs(task_id, operator_name)
        
        return ok(logs)
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get task logs: {e}")
        raise HTTPException(500, f"Failed to get task logs: {str(e)}")


@router.get("/execution/{task_id}/download", operation_id="download_task_result", summary="下载任务执行结果文件,step从0开始计数，想请求第一个算子传step=0")
def download_task_result(task_id: str, step: int = None, node: str = None):
    """
    下载任务执行结果文件
    
    Args:
        task_id: 任务 ID
        step: 步骤索引（可选，None 表示下载最后一个已完成的步骤）
    
    Returns:
        文件下载响应
    """
    try:
        logger.info(f"Request: GET /execution/{task_id}/download, step={step}")
        
        # 获取执行记录
        data = container.task_registry._read()
        execution_data = data.get("tasks", {}).get(task_id)
        
        if not execution_data:
            raise HTTPException(404, f"Task with id {task_id} not found")
        
        # 获取执行结果
        output = execution_data.get("output", {})
        execution_results = output.get("execution_results", [])

        if step is None and node is None:
            if not execution_results:
                raise HTTPException(400, "No completed operators found")
        elif node is None and (step < 0 or step >= len(output.get("operators_detail") or {}) ):
            raise HTTPException(400, f"Invalid step index: {step}")

        from app.core.config import settings
        cache_file, step, op_info = resolve_output_file(settings.CACHE_DIR, task_id, output, step=step, node=node)
        if not cache_file:
            raise HTTPException(404, f"Result file not found for step={step} node={node}")

        operator_name = (op_info or {}).get("name", f"step_{step}")
        label = (op_info or {}).get("node_id") or f"step{(step or 0) + 1}"
        filename = f"{task_id}_{operator_name}_{label}.jsonl"
        logger.info(f"Downloading file: {cache_file} as {filename}")
        
        return FileResponse(
            path=cache_file,
            filename=filename,
            media_type="application/jsonl",
            headers={
                "Content-Disposition": f"attachment; filename=\"{filename}\""
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to download execution result: {e}")
        raise HTTPException(500, f"Failed to download execution result: {str(e)}")


@router.get("/stats", response_model=ApiResponse[Dict], operation_id="get_task_stats", summary="获取任务统计信息（状态分布等）")
def get_task_stats():
    try:
        stats = container.task_registry.get_statistics()
        return ok(stats)
    except Exception as e:
        logger.error(f"Failed to get task stats: {e}")
        raise HTTPException(500, f"Failed to get task stats: {e}")


# Pipeline执行API
@router.post("/execute", response_model=ApiResponse[PipelineExecutionResult], operation_id="execute_pipeline", summary="执行Pipeline")
async def execute_pipeline(request: Request, pipeline_id):
    task_id = None
    try:
        logger.info(f"Request: {request.method} {request.url.path}")
        
        pipeline_config = container.pipeline_registry.get_pipeline(pipeline_id)
        if not pipeline_config:
            raise HTTPException(404, f"Pipeline {pipeline_id} not found")

        # 调用服务层开始执行
        task_id, _, initial_result = container.task_registry.start_execution(
            pipeline_id=pipeline_id, 
            config=pipeline_config
        )
        logger.info(f"Execution ID: {task_id}")
        
        # 执行 pipeline (run 方法内部已经处理所有异常，总是返回结果)
        result = dataflow_engine.run(pipeline_config["config"], task_id, execution_path=container.task_registry.path)
        
        # 更新执行记录到 registry
        data = container.task_registry._read()
        if task_id in data.get("tasks", {}):
            data["tasks"][task_id].update(result)
            container.task_registry._write(data)
        
        return ok(result, message=f"Pipeline execution {result['status']}")
        
    except HTTPException:
        raise
    except Exception as e:
        # 导入 DataFlowEngineError 来检查异常类型
        from app.services.dataflow_engine import DataFlowEngineError
        
        if isinstance(e, DataFlowEngineError):
            # 详细的错误信息
            error_detail = e.to_dict()
            logger.error(f"Pipeline execution failed: {e.message}")
            logger.error(f"Context: {e.context}")
            if e.traceback_str:
                logger.error(f"Traceback: {e.traceback_str}")
            
            # 如果有 task_id，更新执行状态为 failed
            if task_id:
                try:
                    data = container.task_registry._read()
                    if task_id in data.get("tasks", {}):
                        data["tasks"][task_id].update({
                            "status": "failed",
                            "output": {
                                "error": e.message,
                                "context": e.context,
                                "original_error": str(e.original_error) if e.original_error else None
                            },
                            "completed_at": datetime.now().isoformat()
                        })
                        container.pipeline_registry._write(data)
                except Exception as update_error:
                    logger.error(f"Failed to update execution status: {update_error}")
            
            # 返回详细的错误信息给客户端
            raise HTTPException(
                status_code=500,
                detail={
                    "message": f"Pipeline执行失败: {e.message}",
                    "error_details": error_detail
                }
            )
        else:
            # 普通异常
            logger.error(f"Failed to execute pipeline {pipeline_id}: {e}")
            import traceback
            logger.error(traceback.format_exc())
            raise HTTPException(500, f"Failed to execute pipeline: {str(e)}")


@router.post("/execute-async", response_model=ApiResponse[Dict], operation_id="execute_pipeline_async", summary="异步执行Pipeline（使用Ray）")
async def execute_pipeline_async(request: Request, pipeline_id: str):
    """
    异步执行 Pipeline
    
    使用 Ray 进行异步执行，立即返回 task_id 和 task_id
    客户端可以通过 GET /execution/{task_id}/status 轮询执行状态
    """
    try:
        logger.info(f"Request: {request.method} {request.url.path}")
        
        pipeline_config = container.pipeline_registry.get_pipeline(pipeline_id)
        if not pipeline_config:
            raise HTTPException(404, f"Pipeline {pipeline_id} not found")

        # 调用服务层开始异步执行
        result = await container.task_registry.start_execution_async(
            pipeline_id=pipeline_id
        )
        task_id = result["task_id"]
        logger.info(f"Async Execution ID: {task_id}, Task ID: {task_id}")
        
        return ok({
            "task_id": task_id,
            "status": "queued",
            "message": "Pipeline execution submitted to Ray"
        })
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to submit pipeline execution: {e}")
        import traceback
        logger.error(traceback.format_exc())
        raise HTTPException(500, f"Failed to submit pipeline execution: {str(e)}")


@router.post("/execution/{task_id}/kill", response_model=ApiResponse[Dict], operation_id="kill_execution", summary="终止Pipeline执行")
async def kill_execution(request: Request, task_id: str):
    """
    终止正在执行的 Pipeline 任务
    
    Args:
        task_id: 任务 ID
    
    Returns:
        操作结果
    """
    try:
        logger.info(f"Request: {request.method} {request.url.path}, task_id: {task_id}")
        
        # 调用服务层终止任务
        killed = container.task_registry.kill_execution(task_id)
        
        if not killed:
            raise HTTPException(404, f"Task {task_id} not found or cannot be killed")
        
        logger.info(f"Task {task_id} killed successfully")
        
        return ok({
            "task_id": task_id,
            "status": "cancelled",
            "message": "Task successfully killed"
        })
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to kill task {task_id}: {e}")
        import traceback
        logger.error(traceback.format_exc())
        raise HTTPException(500, f"Failed to kill task: {str(e)}")