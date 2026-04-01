Your task is to implement a fixy system component (based on Pydantic AI or tied to the CLI infrastructure) based on the provided implementation plan. Your goal is to deliver a robust and well-organized Python 3.14+ implementation ensuring strict typing, complete environmental isolation, and adherence to all logical steps outlined in the plan.

First, carefully review the provided implementation plan, PRD definitions, and models:

<implementation_plan>
{{component-implementation-plan}} <- add a reference to the implementation plan (e.g. @.ai/planning/coder-agent-plan.md, @.ai/planning/orchestrator-agent-plan.md, etc.)
</implementation_plan>

<models>
{{pydantic-models}} <- add references to model definitions (e.g. @src/models.py)
</models>

<implementation_rules>
{{rules}} <- add references to project rules (e.g. @.ai/agent/rules.md)
</implementation_rules>

<implementation_approach>
Execute a maximum of 3 steps from the implementation plan, briefly summarize what you did, and describe your plan for the next 3 steps. Pause your work at this point and wait for my feedback.
</implementation_approach>

Now follow these steps to implement the requested fixy system component:

1. **Analyze the implementation plan and architecture:**
   - Determine the role of the component (e.g. Orchestrator, Sub-agent, Parser, GitManager, Offline Execution Manager) and its place in the Reasoning Loop.
   - Define correct data flows based on input and output Pydantic classes (e.g. look for TaskRequest, OrchestratorEvaluation, CodingAgentResult).
   - Identify security restrictions concerning this file (e.g., is the file allowed to read absolute paths? Is it allowed to spawn build processes with env={}?).

2. **Begin implementation and structure validation:**
   - Start with classes, signatures, and dependencies. Strictly type all arguments and return values utilizing warning configurations and static analysis.
   - If developing a model or agent (Pydantic AI), add proper logic decorators (@agent.system_prompt, @agent.tool) and account for context injection.
   - Ensure the logic does not automatically consume security keys from the system (os.environ). Everything must follow the authorization convention tied to a dedicated configuration file (e.g., .env.agent).
   - Implement rules protecting the user's repository (e.g., an absolute path traversal guard and verifying a clean Git tree).

3. **Fail-Safe Mechanisms (Budgets and Errors):**
   - Correctly handle model validation errors as key tools catching "formatting hallucinations". Treat pydantic.ValidationError with due diligence.
   - When building a business loop connected to sub-agents, enforce a hard budget (a variable linked to the number of refinement and failure cycles – e.g. task_budget_retries).
   - Responsibly record execution statuses in logging services to gather a complete snapshot for the audit trail (Execution Trace Log).

4. **Considerations and test isolation:**
   - Make sure to handle "Rainy-Day cases," especially regarding infinite tool invocations, unending formatting loops (black, prettier), and subprocess timeout violations.
   - Ensure environment isolation; modifications and formatting must always apply to temporary states only, preventing broken tests from leaking into the main structure.

5. **Documentation and code:**
   - Add very clear signature documentation regarding the planning output logic targeting the user's terminal and Human-in-The-Loop communication.
   - Leave structured notes explaining the implemented isolation mechanisms. Remember that every notation must be explainable and acceptable within the CLI.

At the end of your current coding session, verify that you haven't generated anything violating the autonomous restrictions, such as directly issuing a pull / commit to the "main" or "master" branch.

If you must make assumptions expanding beyond the PRD and defined rules, or if you have questions regarding Pydantic AI, detail them to me in the summary of the generated step. Always abide by the principle: Security and Invisibility of Changes Above All.