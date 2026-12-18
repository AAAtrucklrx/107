"""Provider control syntax must not be interpreted as assistant prose."""
import re

TOOL_PROTOCOL = re.compile(
    r"</?[｜|]+(?:DSML|tool[_▁]calls?[_▁])|<invoke\s+name\s*=|<tool_calls?>\s*\S",
    re.IGNORECASE,
)
PROTOCOL_NOTICE = "整理回答时出现了格式错误。已取得的数据仍可在结果卡片中查看。"
