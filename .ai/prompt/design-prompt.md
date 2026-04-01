You are an experienced AI Systems Software Architect (AI Agent Architect) and a Python engineer. Your task is to create a detailed implementation plan for a new feature (or component/agent) for the "fixy" system. Your plan will guide the development team in executing a successful, secure, and architecturally correct implementation of this CLI application element.

Before we begin, review the following background information about the system:

1. Product Requirements Document (PRD):
<prd>
@[.ai/planning/prd.md]
</prd>

2. Tech stack:
<tech_stack>
@[.ai/planning/techstack.md]
</tech_stack>

3. LLM Integration Architecture:
<llm_architecture>
@[.ai/llm-service-implementation-plan.md]
</llm_architecture>

<context>
@[.ai/planning/parser-plan.md]
@[.ai/planning/git-offline-manager-plan.md]
</context>

Now, familiarize yourself with the details of the current task:

4. Definition and scope of the input task:
<task_definition>
{{task-definition}} <- paste here the description of the feature/agent the plan covers
</task_definition>

5. Existing models and data structures (Pydantic):
<type_definitions>
@models.py
</type_definitions>

6. Implementation rules (Rules for AI):
<implementation_rules>
@rules.py
</implementation_rules>

Your goal is to create a comprehensive plan for implementing the defined feature. Before delivering the final plan, use the `<analysis>` tags to analyze the information and outline your approach. In this analysis, ensure you:

1. Summarize the main goals of the feature within the "fixy" system (how it fits into the reasoning loop, whether it's the Orchestrator, Gatekeeper, or another sub-agent).
2. Identify necessary Pydantic data schemas (input DTOs, definition of structured LLM responses).
3. Plan interactions with the core `OpenRouterLLMService` component (including the use of `pydantic-ai`, system prompts, and context).
4. Consider applying AI-agent-specific security and environmental isolation mechanisms (Offline setup / no key leakage).
5. Plan the error handling structure: cost limits (Fail-safe / Retry limits), preventing hallucinations in formats, or logging for the "Execution Trace Log".
6. Specify how the "Human-in-the-loop" requirement will be met (if applicable to the feature) and how to enforce correct formatting (e.g., using Black/Prettier).

After the analysis, create a detailed implementation plan in markdown format. The plan should contain the following sections:

1. Feature Overview
2. Schema Definitions (Pydantic Models)
3. Agent Logic / Data Flow (Model interactions, event loop)
4. Prompt and Context Management (Avoiding hallucinations, pruning context)
5. Security and Isolation Considerations (Offline environment, key security)
6. Error Handling and Fail-Safe (Task budget management, process recovery)
7. Implementation Steps (Step-by-step)

Throughout the plan, make sure you:
- Utilize strict typing via the Pydantic library to minimize the risk of JSON response hallucinations.
- Maintain full architecture compliance with the asynchronous Python environment and separating logic from the CLI layer.
- Follow the provided implementation rules.

The final output should be a well-organized markdown implementation plan. Here is an example of how the output should be structured:

```markdown
# Implementation Plan: [Feature / Agent Name]

## 1. Feature Overview
[Short description of the goal, the component's role in the Pydantic AI loop, and the supported operations within the CLI environment]

## 2. Schema Definitions (Pydantic Models)
- [Model 1]: [Description of expected output / input JSON structure fields with `strict: true`]
- [Model 2]: [Optional nested structures]

## 3. Agent Logic and Data Flow
[Data flow description between the orchestrator, prompt, LLMService, and final responses. When do we delegate tasks?]

## 4. Prompt and Context Management
[Details on building system messages (`system_message`) and pruning excess AST-derived context]

## 5. Security and Isolation Considerations
[Isolation analysis - offline environment, `.env.agent` file, authentication checks, "Prompt Injection"]

## 6. Error Handling and Fail-Safe
[Solutions for rate limits, bad JSON validation by Pydantic, retry limits (Task Budget)]

## 7. Implementation Steps
1. [Step 1: Structure initialization...]
2. [Step 2: Connection logic...]
3. [Step 3: Human-in-the-loop setup...]
...
```
