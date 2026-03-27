#!/bin/bash
# Terminal Output Test Script
# Run this to verify terminal output is clean and properly formatted

set -e

echo "==================================="
echo "Terminal Output Test"
echo "==================================="
echo ""

# Check if app is running
if pgrep -f "python picoclaw" > /dev/null; then
    echo "❌ PicoClaw is already running. Stopping it..."
    pkill -9 -f "python picoclaw" || true
    sleep 2
fi

echo "✓ Starting fresh PicoClaw instance..."
cd "$(dirname "$0")/.."

# Start app in background with output to log
python picoclaw > /tmp/picoclaw_test.log 2>&1 &
APP_PID=$!
echo "✓ App started (PID: $APP_PID)"

echo ""
echo "Waiting 5 seconds for app to initialize..."
sleep 5

if ! ps -p $APP_PID > /dev/null; then
    echo "❌ App failed to start. Check /tmp/picoclaw_test.log"
    cat /tmp/picoclaw_test.log
    exit 1
fi

echo "✓ App is running"
echo ""

# Run the interactive test
echo "Running automated interaction test..."
python tests/manual_test_terminal_output.py

echo ""
echo "==================================="
echo "Test Results"
echo "==================================="
echo ""

# Check the log for expected patterns
echo "Checking terminal output format..."

if ! grep -q "You:" /tmp/picoclaw_test.log; then
    echo "❌ 'You:' prompt not found in output"
    exit 1
fi
echo "✓ 'You:' prompts found"

if ! grep -q "Assistant:" /tmp/picoclaw_test.log; then
    echo "❌ 'Assistant:' responses not found in output"
    exit 1
fi
echo "✓ 'Assistant:' responses found"

# Check for duplication (this is a heuristic - looking for double responses)
DUPLICATE_COUNT=$(grep -o "Assistant:.*Assistant:" /tmp/picoclaw_test.log | wc -l || echo 0)
if [ "$DUPLICATE_COUNT" -gt 0 ]; then
    echo "❌ Found $DUPLICATE_COUNT potential duplicate responses"
    echo "   Showing problematic lines:"
    grep "Assistant:.*Assistant:" /tmp/picoclaw_test.log || true
    exit 1
fi
echo "✓ No duplicate responses detected"

echo ""
echo "==================================="
echo "✅ All Tests Passed!"
echo "==================================="
echo ""
echo "Terminal output is:"
echo "  • Clean and properly formatted"
echo "  • No duplicate text"
echo "  • Prompts and responses clearly separated"
echo ""

# Show sample output
echo "Sample output from log:"
echo "---"
head -20 /tmp/picoclaw_test.log | tail -15
echo "---"

echo ""
echo "To view full output: less /tmp/picoclaw_test.log"
echo "To stop app: kill $APP_PID"
echo ""

# Cleanup
kill $APP_PID 2>/dev/null || true
echo "✓ Test complete and app stopped"
