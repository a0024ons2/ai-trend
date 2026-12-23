# Deliberately bounded samples from publisher-owned repositories; not a latest-model ranking.
MODELS=(
    ("llama_scout","Meta Llama","meta-llama/Llama-4-Scout-17B-16E-Instruct"),
    ("llama_maverick","Meta Llama","meta-llama/Llama-4-Maverick-17B-128E-Instruct"),
    ("deepseek_flash","DeepSeek","deepseek-ai/DeepSeek-V4.1-Flash-1214"),
    ("qwen4","Qwen","Qwen/Qwen4-35B-A3B"),
    ("qwen38","Qwen","Qwen/Qwen3.8-27B"),
    ("mistral_nano","Mistral","mistralai/NemoChonk-Nano-95B-A7B-Preview"),
    ("mistral_large","Mistral","mistralai/Mistral-Large-4-1T-A52B"),
    ("gemma","Gemma","google/gemma-4-12B"),
)
# Only public informational pages, not inference endpoints. Marker lists are fixed.
DOCUMENTS=(
    ("muse","Meta Muse","https://ai.meta.com/tools/muse/",
     {"ai.meta.com":r"/(?:tools/)?muse/?"},
     ("Muse","Muse Wonder","Muse Wonder Full")),
    ("muse_download","Meta Muse","https://ai.meta.com/muse/download",
     {"ai.meta.com":r"/muse/download/?"},
     ("Muse","iPhone","Android","Mac")),
    ("grok","Grok","https://status.x.ai/grok-com",
     {"status.x.ai":r"/grok-com/?"},
     ("Grok","Grok API")),
    ("deepseek_api","DeepSeek","https://api-docs.deepseek.com/quick_start/pricing/",
     {"api-docs.deepseek.com":r"/quick_start/pricing/?"},
     ("DeepSeek-V4.1-Flash-1214","DeepSeek-V4-Pro-0813")),
    ("qwen_api","Qwen","https://www.alibabacloud.com/help/en/model-studio/model-pricing",
     {"www.alibabacloud.com":r"/help/en/model-studio/model-pricing/?"},
     ("qwen4-35b-a3b","qwen3.8-27b")),
    ("mistral_api","Mistral","https://docs.mistral.ai/models",
     {"docs.mistral.ai":r"/models/?"},
     ("Mistral 5 Nano","Mistral 5 Flash","Mistral Large 4")),
)
