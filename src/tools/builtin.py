import csv
from pathlib import Path

_ACTIVITY_FILE = Path(__file__).resolve().parents[2] / "data" / "activities.csv"

WEATHER = {
    "北京": "晴，18°C",
    "上海": "多云，22°C",
    "深圳": "阵雨，26°C",
}


def get_weather(city: str) -> str:
    return WEATHER.get(city, f"没有找到 {city} 的天气数据")

def calculator(expression: str) -> str:
    allowed = set("0123456789+-*/(). ")
    if not set(expression) <= allowed:
        return "错误：表达式只允许数字和 + - * / ( )"
    return str(eval(expression, {"__builtins__": {}}, {}))

def lookup_activity(weather: str) -> str:
    with _ACTIVITY_FILE.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["weather"] in weather:
                return row["activity"]
    return "没有对应的活动建议"