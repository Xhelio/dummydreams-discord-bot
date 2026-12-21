"""Render Workflows starter: researchAgent — durable flow with steps, sleep, and task invocation.

Demo mode: deterministic zero-key data. Set OPENAI_API_KEY or ANTHROPIC_API_KEY
on the workflow to upgrade synthesize() to a real LLM call.
"""

import os

from render import FlowContext, Retry, TaskContext, Workflows
from render.workflows import StepError

app = Workflows()
RETRY = Retry(max_retries=2, wait_duration_ms=500, backoff_scaling=2.0)


def search_docs(topic: str) -> list[dict]:
    """Step 1: deterministic 'research' so the demo needs no API keys."""
    return [
        {"source": "docs", "note": f"Core concepts for {topic}"},
        {"source": "benchmarks", "note": f"Latency and replay profile for {topic}"},
    ]


@app.task(retry=RETRY)
def analyze_sources(ctx: TaskContext, topic: str, docs: list[dict]) -> list[str]:
    """Runs as an isolated task (separate compute, own retry policy); stateless."""
    return [f"[{d['source']}] {d['note']} ({topic})" for d in docs]


def synthesize(topic: str, points: list[str]) -> dict:
    """Final step: deterministic summary; swap the body for an LLM call once a key is set."""
    has_key = bool(os.environ.get("OPENAI_API_KEY") or os.environ.get("ANTHROPIC_API_KEY"))
    bullets = "\n".join(f"- {p}" for p in points)
    return {
        "topic": topic,
        "mode": "model-ready" if has_key else "zero-key-demo",
        "summary": f'Brief for "{topic}":\n{bullets}',
    }


@app.flow
async def research_agent(ctx: FlowContext, topic: str) -> dict:
    docs = await ctx.step("search_docs", search_docs, topic, retry=RETRY)
    # Durable sleep: if the process dies mid-flow, it resumes right here.
    await ctx.sleep("5s")
    try:
        points = await ctx.invoke(analyze_sources, topic, docs)
    except StepError:
        # Catchable fallback if the isolated analysis task fails after retries.
        points = await ctx.step("fallback_analysis", lambda t: [f"Fallback notes for {t}"], topic)
    return await ctx.step("synthesize", synthesize, topic, points)


if __name__ == "__main__":
    app.start()
