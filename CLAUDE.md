# timone

## Notes for agents
- Write code and comments in English.
- Never commit secrets or personal data; keep them in git-ignored files such as .env.
- Publish container ports on 127.0.0.1 only, never on 0.0.0.0.
- Before developing anything, always check whether it makes sense to split the work into subagents
  running in parallel, choosing the most suitable one for each part. Consider delegating to ryzen too
  (`delega-a-ryzen` skill, where available), especially for long, independent or heavy parts. If the
  work is small or its parts depend on each other, do not split it.
