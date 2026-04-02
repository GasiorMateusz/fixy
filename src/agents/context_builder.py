from typing import Optional
from src.models import FileAction, MinimizedContext

async def build_coder_file_context(
    file_path: str,
    file_action: FileAction,
    minimized_context: Optional[MinimizedContext],
    full_file_content: Optional[str],
) -> Optional[str]:
    """
    For MODIFY operations, builds a hybrid context:
    - AST signatures for unchanged code (token saving).
    - Full content in the editing zone (modification precision).
    
    For files < 500 lines, returns full content (token cost acceptable).
    """
    if file_action.action_type.value == "CREATE":
        return None
        
    if not full_file_content:
        return None

    line_count = full_file_content.count('\n')
    
    if line_count < 500:
        # Small file — full content, no "lost in the middle" risk
        return full_file_content
    
    # Large file — hybrid strategy
    if minimized_context:
        return minimized_context.minimized_content

    return full_file_content
