user task
   │
   ▼
┌─────────────────────────────┐
│ call LLM(messages, tools)   │
└─────────────┬───────────────┘
              │
        tool_calls?
        ╱          ╲
      否            是
      │              │
   返回 content   逐个执行 run_tool
                     │
                  把 tool 结果 append 回 messages
                     │
                  回到 call LLM（step + 1，超 MAX_STEPS 退出）