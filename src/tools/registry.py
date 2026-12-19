import json

from src.tools.builtin import get_weather, calculator

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询指定城市今天的天气。用户问到天气、气温、下雨、带伞时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "城市名称，例如：北京"}
                },
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "计算数学表达式。需要做算术运算时调用，参数是纯数字表达式。",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "例如：(37*89+12)/5",
                    }
                },
                "required": ["expression"],
            },
        },
    },
]

_HANDLERS = {"get_weather": get_weather, "calculator": calculator}


def run_tool(name: str, arguments: str) -> str:
    handler = _HANDLERS.get(name)
    if handler is None:
        return f"未知工具：{name}"
    try:
        return str(handler(**json.loads(arguments)))
    except Exception as e:
        return f"工具执行失败：{e}"