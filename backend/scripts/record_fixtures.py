"""录制离线夹具：把真实模型的响应按原文哈希存进 `tests/fixtures/`。

为什么要有这一步：
- 验收要求「稳定、可复现」，但模型每次输出都会飘；
- 录一次真响应，测试跑固定夹具，既真实又不烧 token。

用法（在 backend 目录下）：
    .\\.venv\\Scripts\\python.exe scripts\\record_fixtures.py
    .\\.venv\\Scripts\\python.exe scripts\\record_fixtures.py normal suggestion
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

from app.core.config import settings  # noqa: E402

# 录制必须走真实模型：.env 里通常是 mock（演示/测试用），这里显式覆盖
settings.llm_provider = "openai"

from app.services import fixtures, summary_service  # noqa: E402
from app.services.llm.client import LLMClient  # noqa: E402
from app.services.llm.prompts import PROMPT_VERSION  # noqa: E402
import cases  # noqa: E402


def main(keys: list[str]) -> int:
    if not settings.llm_api_key:
        print("缺少 LLM_API_KEY：先在 backend/.env 里填训练营给的 Key")
        return 1

    client = LLMClient()
    selected = [case for case in cases.CASES if not keys or case["key"] in keys]
    if not selected:
        print("没有匹配的用例")
        return 1

    for case in selected:
        print(f"→ 录制 {case['key']}：{case['title']}")
        reply = client.chat_json(
            title=case["title"],
            meeting_date=case["held_at"][:10],
            participants=case["participants"],
            content=case["transcript"],
            summary_limit=summary_service.char_budget(case["transcript"]),
        )
        path = fixtures.save(
            case["transcript"],
            reply.data,
            meta={
                "case": case["key"],
                "model": settings.llm_model,
                "prompt_version": PROMPT_VERSION,
                "prompt_tokens": reply.prompt_tokens,
                "completion_tokens": reply.completion_tokens,
                "duration_ms": reply.duration_ms,
            },
        )
        print(
            f"   已保存 {path.name}（{reply.duration_ms}ms，"
            f"token {reply.prompt_tokens}+{reply.completion_tokens}）"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
