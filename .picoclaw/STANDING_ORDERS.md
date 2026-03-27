# Standing Orders

Define what the agent is authorized to do proactively.

```yaml
orders:
  - name: morning-briefing
    scope: "Compile a brief summary of weather, calendar, and any overnight notifications"
    trigger: heartbeat
    approval: none
    escalation: never

  - name: end-of-day-review
    scope: "Summarize what was accomplished today and suggest tomorrow's priorities"
    trigger: heartbeat
    approval: none
    escalation: never
```

## Trigger Types

- `heartbeat` — evaluated each heartbeat cycle
- `event(type)` — fires when a matching event arrives (e.g., `event(github.ci_failed)`)
- `cron(expr)` — runs on a cron schedule (e.g., `cron(0 9 * * *)`)

## Approval Levels

- `none` — fully autonomous
- `confirm` — ask before acting
- `escalate` — flag to user immediately

## Escalation Levels

- `never` — only during normal heartbeat
- `on_error` — interrupt if action fails
- `immediate` — bypass quiet hours
