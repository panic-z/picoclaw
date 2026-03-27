# PicoClaw Logging Guide

## Overview

PicoClaw uses Python's standard `logging` module with automatic log rotation and multiple output destinations.

## Log Locations

### Application Logs

**Main log file:** `.picoclaw/logs/picoclaw.log`

Features:
- Automatic rotation (10MB max size)
- Keeps 5 backup files
- Timestamps with milliseconds
- Module names for easy filtering

### Structured Data Logs

These are JSONL files for structured events:

```
.picoclaw/
├── logs/
│   └── picoclaw.log              # Application log (rotated)
├── delivery/
│   ├── delivery.jsonl             # Delivery attempts
│   └── failed/*.json              # Failed deliveries
├── cron-runs.jsonl                # Cron job executions
├── sessions/
│   └── *.jsonl                    # Conversation history
└── memory/
    └── daily/*.jsonl              # Memory entries
```

## Log Levels

Configure via environment variable: `PICOCLAW_LOG_LEVEL`

```bash
# Available levels (default: INFO)
export PICOCLAW_LOG_LEVEL=DEBUG    # Everything
export PICOCLAW_LOG_LEVEL=INFO     # Normal operations
export PICOCLAW_LOG_LEVEL=WARNING  # Only warnings and errors
export PICOCLAW_LOG_LEVEL=ERROR    # Only errors
```

### What Each Level Logs

**DEBUG**: All operations, including:
- Every API call
- Every file operation
- Every queue operation
- Cache hits/misses

**INFO** (default): Important operations:
- Service start/stop
- Delivery attempts
- Cron job runs
- Session creation
- Tool executions

**WARNING**: Potential issues:
- Retry attempts
- Configuration warnings
- Deprecated usage
- Recoverable errors

**ERROR**: Actual failures:
- API failures
- File operation failures
- Unexpected exceptions

## Viewing Logs

### Tail the main log
```bash
tail -f .picoclaw/logs/picoclaw.log
```

### View with colors (using ccze)
```bash
tail -f .picoclaw/logs/picoclaw.log | ccze -A
```

### Search logs
```bash
# Find all errors
grep ERROR .picoclaw/logs/picoclaw.log

# Find delivery logs
grep delivery .picoclaw/logs/picoclaw.log

# Find logs from specific module
grep "picoclaw.scheduling.cron" .picoclaw/logs/picoclaw.log
```

### View structured logs
```bash
# Delivery attempts
cat .picoclaw/delivery/delivery.jsonl | jq .

# Cron runs
cat .picoclaw/cron-runs.jsonl | jq .

# Failed deliveries
ls -la .picoclaw/delivery/failed/

# Session history
cat .picoclaw/sessions/*.jsonl | jq .
```

### In-app commands
```bash
/delivery          # Show delivery stats
/delivery queue    # List pending
/delivery failed   # List failures
```

## Log Rotation

The main application log automatically rotates:
- **Max size**: 10MB per file
- **Backups**: 5 old files kept
- **Naming**: `picoclaw.log.1`, `picoclaw.log.2`, etc.

Old logs are automatically compressed and cleaned up.

## Debugging Tips

### 1. Enable debug logging for a single run
```bash
PICOCLAW_LOG_LEVEL=DEBUG python picoclaw
```

### 2. Watch logs in real-time
```bash
# Terminal 1: Run app
python picoclaw

# Terminal 2: Watch logs
tail -f .picoclaw/logs/picoclaw.log
```

### 3. Filter by module
```bash
# Only show delivery logs
grep "picoclaw.delivery" .picoclaw/logs/picoclaw.log

# Only show scheduling logs
grep "picoclaw.scheduling" .picoclaw/logs/picoclaw.log
```

### 4. Search for errors in last 100 lines
```bash
tail -100 .picoclaw/logs/picoclaw.log | grep ERROR
```

### 5. Monitor delivery failures
```bash
watch -n 5 'ls -l .picoclaw/delivery/failed/ | wc -l'
```

## Log Format

### Application Log Format
```
2026-03-24 18:30:45 - picoclaw.delivery.runner - INFO - Delivery a1b2c3 succeeded
│                     │                          │      │
│                     │                          │      └─ Message
│                     │                          └─ Level
│                     └─ Module name
└─ Timestamp
```

### Structured Log Format (JSONL)
```json
{
  "id": "a1b2c3d4",
  "channel": "cli",
  "to": "cli-user",
  "status": "ok",
  "duration": 0.234,
  "timestamp": "2026-03-24T18:30:45.123456"
}
```

## Performance Impact

Logging has minimal impact:
- File writes are buffered
- Console output only shows warnings+
- Rotation happens in background
- No impact on API latency

## Troubleshooting

### Log file not created
- Check `.picoclaw/logs/` directory exists
- Check write permissions
- Look for startup errors on console

### Log file too large
- Rotation should handle this automatically
- If not, manually clear: `> .picoclaw/logs/picoclaw.log`
- Or delete old backups: `rm .picoclaw/logs/picoclaw.log.*`

### Can't find logs
```bash
# Find all log-related files
find .picoclaw -name "*.log" -o -name "*.jsonl"
```

### Logs filling up disk
```bash
# Check total size
du -sh .picoclaw/logs/

# Clean old logs
find .picoclaw/logs/ -name "picoclaw.log.*" -mtime +7 -delete
```

## Best Practices

1. **Use INFO level by default** - Good balance of detail and noise
2. **Switch to DEBUG for troubleshooting** - Only when investigating issues
3. **Monitor `.picoclaw/logs/` directory size** - Should stay under 50MB
4. **Review logs after crashes** - Check last entries before shutdown
5. **Use `jq` for structured logs** - Much easier to read
6. **Archive logs periodically** - Keep last 30 days, archive older
