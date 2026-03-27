import re


def chunk_message(text: str, max_len: int) -> list[str]:
    """Split text into chunks respecting paragraph and code fence boundaries.
    
    Args:
        text: The text to chunk
        max_len: Maximum length per chunk. 0 means unlimited.
        
    Returns:
        List of text chunks
    """
    if max_len == 0 or len(text) <= max_len:
        return [text]

    chunks = []
    remaining = text

    while remaining:
        if len(remaining) <= max_len:
            chunks.append(remaining)
            break

        chunk = remaining[:max_len]
        split_at = _find_split_point(chunk, max_len)
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()

    return [c for c in chunks if c]


def _find_split_point(chunk: str, max_len: int) -> int:
    """Find the best point to split a chunk.
    
    Priority:
    1. Avoid splitting inside code fences
    2. Split at paragraph boundaries
    3. Split at line breaks
    4. Fall back to max_len
    """
    fence_pattern = re.compile(r"```")
    fences_in_chunk = list(fence_pattern.finditer(chunk))

    if len(fences_in_chunk) % 2 == 1:
        last_fence = fences_in_chunk[-1].start()
        para_before = chunk.rfind("\n\n", 0, last_fence)
        if para_before >= max_len // 4:
            return para_before

    para_break = chunk.rfind("\n\n")
    if para_break > max_len // 4:
        return para_break + 2

    line_break = chunk.rfind("\n")
    if line_break > max_len // 4:
        return line_break + 1

    return max_len
