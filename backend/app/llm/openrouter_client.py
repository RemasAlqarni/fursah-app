import json
import os
import urllib.request

def chat_with_openrouter(prompt: str, system_prompt: str = "", temperature: float = 0.2) -> str:
    api_key = os.getenv("OPENROUTER_API_KEY")
    model = os.getenv("FURSAH_MODEL", "thinkingmachines/inkling-2-mini")

    if not api_key:
        raise ValueError("OPENROUTER_API_KEY is not set.")

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }

    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]