import pytest
from unittest.mock import AsyncMock

from src.models import (
    CoderAgentInput, FileAction, ActionType, TaskRequest, CodingAgentResult
)
from src.agents.coder import CodingAgentService
from src.exceptions import SecurityError
from src.utils.path_validator import validate_file_path


@pytest.fixture
def mock_llm_service():
    service = AsyncMock()
    return service


@pytest.fixture
def coding_agent(mock_llm_service):
    return CodingAgentService(llm_service=mock_llm_service)


@pytest.fixture
def valid_coder_input():
    return CoderAgentInput(
        task_context=TaskRequest(
            problem_definition="Fix typo",
            expected_results="Typo is fixed"
        ),
        file_action=FileAction(
            action_type=ActionType.MODIFY,
            file_path="src/main.py",
            description="Fix typo in hello_world"
        ),
        current_file_content="def hello_world():\n    print('Helo')\n"
    )

@pytest.mark.asyncio
async def test_generate_code_success(coding_agent, valid_coder_input):
    expected_result = CodingAgentResult(
        file_path="src/main.py",
        file_content="def hello_world():\n    print('Hello')\n"
    )
    coding_agent._llm_service.generate_structured_response.return_value = expected_result
    
    result = await coding_agent.generate_code(valid_coder_input)
    assert result.file_path == "src/main.py"
    assert "Hello" in result.file_content

@pytest.mark.asyncio
async def test_generate_code_path_hallucination(coding_agent, valid_coder_input):
    # Setup LLM to return code for WRONG file path
    hallucinated_result = CodingAgentResult(
        file_path="src/other.py",
        file_content="def hello_world():\n    print('Hello')\n"
    )
    coding_agent._llm_service.generate_structured_response.return_value = hallucinated_result
    
    with pytest.raises(ValueError, match="Potential path hallucination"):
        await coding_agent.generate_code(valid_coder_input)

def test_validate_file_path_safe():
    project_root = "/app/fixy"
    trusted_path = "src/main.py"
    resolved = validate_file_path(trusted_path, project_root)
    assert "src/main.py" in resolved.replace("\\", "/")

def test_validate_file_path_traversal():
    project_root = "/app/fixy"
    malicious_path = "../../etc/passwd"
    with pytest.raises(SecurityError, match="Path traversal detected"):
        validate_file_path(malicious_path, project_root)
