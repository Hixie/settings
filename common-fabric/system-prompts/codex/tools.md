# Codex-specific instructions

## Session titles

Use `codex_app__set_thread_title` to update this thread's title.

## request_user_input_async

Never use request_user_input_async to ask the user questions. Follow your global instructions regarding how to 
proceed when you are unsure.

## mcp__codex_app__list_threads

Do not trust this list, as it omits chats started with `codex exec`.
