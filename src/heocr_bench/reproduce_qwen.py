"""Qwen3.5-9B page reading as in our published runs: greedy, repetition penalty, a stop on a looping tail."""

MIN_REPEATS, MAX_PERIOD, CHECK_EVERY, MIN_SPAN = 4, 256, 16, 256


def periodic_tail(tokens):
    n = len(tokens)
    for p in range(1, MAX_PERIOD + 1):
        span = max(p * MIN_REPEATS, MIN_SPAN)
        if span > n:
            break
        tail = tokens[n - span:]
        if all(tail[i] == tail[i - p] for i in range(p, span)):
            return p
    return 0


def trim(tokens):
    p = periodic_tail(tokens)
    if not p:
        return tokens
    start = len(tokens) - p
    while start - 1 >= 0 and tokens[start - 1] == tokens[start - 1 + p]:
        start -= 1
    return tokens[:start + p]


def fit(image, max_pixels):
    w, h = image.size
    if w * h <= max_pixels:
        return image
    k = (max_pixels / (w * h)) ** 0.5
    return image.resize((max(28, int(w * k)), max(28, int(h * k))))


def transcribe(model, processor, image, prompt, max_tokens, repetition_penalty):
    import torch
    from transformers import StoppingCriteria, StoppingCriteriaList

    tok = processor.tokenizer
    eos = [tok.convert_tokens_to_ids(t) for t in ("<|im_end|>", "<|endoftext|>")]
    messages = [{"role": "user", "content": [{"type": "image", "image": image}, {"type": "text", "text": prompt}]}]
    feats = processor.apply_chat_template(messages, add_generation_prompt=True, tokenize=True, return_dict=True,
                                          return_tensors="pt", enable_thinking=False).to(model.device)
    prefix = feats["input_ids"].shape[1]
    flag = {"stopped": False}

    class LoopStop(StoppingCriteria):
        def __call__(self, input_ids, scores, **kwargs):
            hit = (input_ids.shape[1] - prefix) % CHECK_EVERY == 0 and periodic_tail(input_ids[0, prefix:].tolist()) > 0
            if hit:
                flag["stopped"] = True
            return torch.tensor([hit], device=input_ids.device)

    out = model.generate(**feats, do_sample=False, max_new_tokens=max_tokens, eos_token_id=eos,
                         repetition_penalty=repetition_penalty, stopping_criteria=StoppingCriteriaList([LoopStop()]))
    tokens = out[0, prefix:].tolist()
    complete = bool(tokens) and tokens[-1] in eos and len(tokens) < max_tokens
    if flag["stopped"]:
        tokens = trim(tokens)
    if complete:
        tokens = tokens[:-1]
    answer = tok.decode(tokens, skip_special_tokens=True, clean_up_tokenization_spaces=False)
    if flag["stopped"]:
        return "loop_stopped", answer
    if not complete:
        return "truncated", answer
    return ("ok" if answer.strip() else "empty"), answer
