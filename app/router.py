CHEAP = {"model" : "claude-haiku-5-5", "max_tokens" : 500}
SMART = {"model" : "claude-sonnet-5-5", "max_tokens" : 2000}

HARD_WORDS = ["explain", "analyse", "analyze", "compare", "debug", "step by step", "write code"]

def pick_route(prompt):
    p = prompt.lower()
    if len(p) > 500 or any(word in p for word in HARD_WORDS):
        return SMART
    return CHEAP