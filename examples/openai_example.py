"""Minimal example: point the OpenAI SDK at llminspect.

Run llminspect first:
    pip install -e .
    llminspect start

Then run this script. Replace the upstream key in `.env` with your real
provider key — the proxy uses that to call upstream, the SDK key here is
ignored.
"""
from openai import OpenAI

client = OpenAI(
    api_key="dummy",
    base_url="http://localhost:4000/v1",
)

resp = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": "You are a terse assistant."},
        {"role": "user", "content": "List three uses of a Bunsen burner."},
    ],
)
print(resp.choices[0].message.content)


# Streaming example
stream = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[{"role": "user", "content": "Count to five."}],
    stream=True,
)
for chunk in stream:
    delta = chunk.choices[0].delta.content if chunk.choices else None
    if delta:
        print(delta, end="", flush=True)
print()
