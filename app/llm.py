import os
from dotenv import load_dotenv
from anthropic import Anthropic

load_dotenv()

client = Anthropic()
MODEL = os.getenv("LLM_MODEL", "claude-haiku-5-5")

def call_llm(prompt : str, max_tokens : int = 200):
    resp = client.messages.create(model = MODEL, max_tokens = max_tokens, messages = [{"role" : "user", "content" : prompt}],)

    text = resp.content[0].text
    return text, resp.usage.input_tokens, resp.usage.output_tokens