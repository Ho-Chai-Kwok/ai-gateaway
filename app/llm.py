import os
from dotenv import load_dotenv
from anthropic import Anthropic

load_dotenv()

client = Anthropic()


def call_llm(prompt : str, model : str, max_tokens : int = 200):
    resp = client.messages.create(model = model, 
                                  max_tokens = max_tokens,
                                  output_config = {"effort" : "low"}, 
                                  messages = [{"role" : "user", "content" : prompt}],)

    text = "".join(b.text for b in resp.content if b.type == "text")
    used = resp.usage.input_tokens + resp.usage.output_tokens
    finished = resp.stop_reason == "end_turn"
    return text, used, finished