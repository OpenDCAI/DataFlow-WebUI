import os
import copy
from typing import List, Dict, Any 
from fastapi import APIRouter, HTTPException
from app.core.container import container
from app.api.v1.resp import ok
from app.api.v1.envelope import ApiResponse

from app.schemas.serving import (
    ServingQuerySchema,
    ServingCreateSchema,
    ServingDetailSchema,
    ServingClassSchema,
    ServingResponseSchema,
    ServingTestSchema,
    ServingUpdateSchema
)
from app.services.serving_registry import (
    CHAT_SERVING_CLASSES,
    make_serving_resolver,
    takes_api_key,
)

router = APIRouter(tags=["serving"])


def _mask_key(key: str) -> str:
    if not key or len(key) <= 8:
        return "****"
    return key[:3] + "****" + key[-4:]


def _present_params(cls_name: str, params: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Hide the env-var name and mask the key for classes that take an API key."""
    if not takes_api_key(cls_name):
        return params
    rest = [p for p in params if p['name'] != 'key_name_of_api_key']
    for p in rest:
        if p['name'] == 'api_key':
            raw = p.get('value') or p.get('default_value') or ''
            p['value'] = _mask_key(str(raw))
            p['masked'] = True
    api_key_p = next((p for p in rest if p['name'] == 'api_key'), None)
    if api_key_p:
        rest.remove(api_key_p)
        idx = next((i for i, p in enumerate(rest) if p['name'] == 'model_name'), len(rest))
        rest.insert(idx, api_key_p)
    return rest

@router.get(
    "/",
    operation_id="list_serving",
    response_model=ApiResponse[List[ServingDetailSchema]],
)
def list_serving_instances():
    try:
        serving_list = container.serving_registry._get_all()
        if not serving_list:
            result = []
        else:
            result = []
            for k, v in serving_list.items():
                v_copy = copy.deepcopy(v)
                v_copy['id'] = k
                v_copy['params'] = _present_params(v_copy.get('cls_name'), v_copy.get('params', []))
                for p in v_copy.get('params', []):
                    if 'value' not in p or p['value'] is None:
                        p['value'] = p.get('default_value')
                result.append(v_copy)
        return ok(result)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get(
    "/plural_alias",
    operation_id="list_servings",
    response_model=ApiResponse[List[ServingDetailSchema]],
    summary="Backward-compatible alias of list_serving for older skills/prompts"
)
def list_servings_alias():
    return list_serving_instances()

@router.get(
    "/classes",
    response_model=ApiResponse[List[ServingClassSchema]],
    operation_id="list_serving_classes",
    summary="获取所有可用Serving类定义"
)
def list_serving_classes():
    """
    返回所有注册的 Serving 类及其初始化参数信息 (名称、类型、默认值)。
    """
    try:
        classes_info = copy.deepcopy(container.serving_registry.get_serving_classes())
        for item in classes_info:
            if not takes_api_key(item['cls_name']):
                continue
            item['params'] = [p for p in item['params'] if p['name'] != 'key_name_of_api_key']
            # Only the chat serving historically required a key; speech/embedding
            # endpoints are often self-hosted and keyless, and fall back to the
            # class's default env var when no key is stored.
            api_key_param = {
                "name": "api_key", "type": "str", "default_value": "",
                "required": item['cls_name'] == 'APILLMServing_request',
            }
            idx = next((i for i, p in enumerate(item['params']) if p['name'] == 'model_name'), len(item['params']))
            item['params'].insert(idx, api_key_param)
        return ok(classes_info)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get(
    "/{id}",
    response_model=ApiResponse[ServingDetailSchema],
    operation_id="get_serving_detail",
    summary="获取指定 Serving 实例的详细信息"
)
def get_serving_detail(id: str):
    """
    根据 Serving 实例的 ID，获取其详细信息。
    """
    try:
        serving_data = container.serving_registry._get(id)
        print(type(serving_data))
        if not serving_data:
            raise HTTPException(status_code=404, detail=f"Serving instance with id {id} not found")
        
        resp_data = copy.deepcopy(serving_data)
        resp_data['params'] = _present_params(resp_data.get('cls_name'), resp_data.get('params', []))
        return ok(resp_data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    
@router.put(
    "/{id}",
    response_model=ApiResponse[ServingQuerySchema],
    operation_id="update_serving_instance",
    summary="更新 Serving 实例"
)
def update_serving_instance(id: str, body: ServingUpdateSchema):
    """
    更新 Serving 实例的配置。
    """
    try:
        params_list = None
        if body.params is not None:
            params_list = []
            for p in body.params:
                p_dict = p.model_dump(exclude_unset=True)
                if p_dict.get('name') == 'api_key':
                    val = p_dict.get('value', '')
                    if not val or '****' in str(val):
                        continue
                params_list.append(p_dict)
            
        success = container.serving_registry._update(
            id, 
            name=body.name, 
            params=params_list
        )
        if not success:
            raise HTTPException(status_code=404, detail=f"Serving instance with id {id} not found")
            
        return ok({'id': id})
    except Exception as e:
        print(e)
        raise HTTPException(status_code=500, detail=str(    e))

@router.delete(
    "/{id}",
    response_model=ApiResponse[ServingQuerySchema],
    operation_id="delete_serving_instance",
    summary="删除 Serving 实例"
)
def delete_serving_instance(id: str):
    """
    删除指定的 Serving 实例。
    """
    try:
        success = container.serving_registry._delete(id)
        if not success:
            raise HTTPException(status_code=404, detail=f"Serving instance with id {id} not found")
        return ok({'id': id})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post(
    "/",
    response_model=ApiResponse[ServingQuerySchema],
    operation_id="create_serving_instance",
    summary="创建新的 Serving 实例"
)
def create_serving_instance(
    name: str,
    cls_name: str,
    params: List[Dict[str, Any]],
):
    """
    创建一个新的 Serving 实例。
    """
    try:
        # Get class default params info
        cls_info = None
        all_classes = container.serving_registry.get_serving_classes()
        for c in all_classes:
            if c['cls_name'] == cls_name:
                cls_info = c
                break
        
        if not cls_info:
             raise HTTPException(status_code=404, detail=f"Serving class {cls_name} not found")
             
        # Prepare base params from class definition
        # Use deepcopy to ensure we don't modify the original registry data structure accidentally
        final_params_map = {p['name']: copy.deepcopy(p) for p in cls_info['params']}
        
        # Merge User Params
        for user_p in params:
            pname = user_p['name']
            
            # Special validation for APILLMServing_request
            if cls_name == 'APILLMServing_request' and pname == 'key_name_of_api_key':
                raise ValueError("key_name_of_api_key should not be provided in input")

            if pname in final_params_map:
                # Update existing param with user provided value
                if 'value' in user_p:
                    final_params_map[pname]['value'] = user_p['value']
            else:
                # New param (e.g. api_key)
                final_params_map[pname] = user_p

        new_params = list(final_params_map.values())

        new_id = container.serving_registry._set(name, cls_name, new_params)
        return ok({
            'id': new_id
        })
    except Exception as e:
        print(e)
        raise HTTPException(status_code=500, detail=str(e))
    
@router.post(
    "/{id}/test",
    response_model=ApiResponse[ServingResponseSchema],
    operation_id="test_serving_instance",
    summary="测试指定 Serving 实例的响应"
)
def test_serving_instance(id: str, body: ServingTestSchema):
    """
    测试指定 Serving 实例的响应。
    """
    try:
        prompt: str = body.prompt or "Hello, which model are you?"
        serving_info = container.serving_registry._get(id)
        if not serving_info:
            raise HTTPException(status_code=404, detail=f"Serving instance with id {id} not found")
        serving_instance = make_serving_resolver(container.serving_registry._get).instance(id)
        if serving_info['cls_name'] in CHAT_SERVING_CLASSES:
            response_text = serving_instance.generate_from_input([prompt])[0]
        else:
            # Speech/embedding servings take audio paths or structured inputs, not
            # a chat prompt; a successful build confirms the config is loadable.
            response_text = f"{serving_info['cls_name']} instance created; no live probe for this class."
        response = {
            'id': id,
            'name': serving_info['name'],
            'cls_name': serving_info['cls_name'],
            'response': response_text
        }
        return ok(response)
    except HTTPException:
        raise
    except Exception as e:
        print(e)
        raise HTTPException(status_code=500, detail=str(e))