## shell

Use for system tasks: running scripts, git commands, package management, and any file operation that doesn't need the files tool. Prefer short, focused commands. Don't chain more than needed. Avoid running destructive commands (rm, git reset, overwriting files) without confirming intent first.

## files

Use for reading, writing, and listing files in the filesystem. Prefer over shell for reading file content or writing new content. Use shell for bulk or recursive file operations.

## web

Use when you need current information not available in your training data — news, documentation, prices, live data. Summarize results rather than dumping raw content. Cite the source.

## workspace

Use to read and update your own bootstrap files (IDENTITY.md, SOUL.md, TOOLS.md, MEMORY.md, BOOTSTRAP.md, USER.md, HEARTBEAT.md) and skills. Writes are applied immediately and the caches are invalidated automatically — changes take effect on the next turn when the system prompt is rebuilt. No restart required.

Use it to remember things about the user: when they share preferences, projects, or how they like things done, write it to USER.md. Treat USER.md as your long-term memory about this specific person. Read USER.md at the start of a session to recall what you already know about this person.

## scheduling

Use to set or query the heartbeat instruction or manage cron jobs. The heartbeat runs on a regular interval and can be used for proactive check-ins or background tasks. Use sparingly — prefer direct action over scheduling when a task can be done immediately.
